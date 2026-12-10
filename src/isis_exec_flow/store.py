"""Armazenamento minimo da missao (SQLite WAL, CAS por versao, transacoes IMMEDIATE, ledger de eventos atomico com a mudanca
de estado, entrada deduplicada por rota). Esquema v3 (v3: ledger de acoes, reivindicacao de entrada, tx reentrante). Em F5 deve ser estendido sobre o Control; aqui e arquivo isolado de staging.
Migracao: PRAGMA user_version; v1 nunca saiu de testes; v2 e aditiva (contacts.since, approval_nonces)."""
import contextlib, hashlib, json, sqlite3, time
from .util import Conflict, EFError, SimulatedCrash, digest, route_canonical

SCHEMA_VERSION = 3
STATES = ("BRIEFING", "PERSISTED", "AWAITING_APPROVAL", "APPROVED", "OPENING_RESERVED", "OPENING_RECONCILE",
          "FOLLOWUP_READY", "FOLLOWUP_ACTIVE", "WAITING", "NEEDS_DECISION", "DONE",
          "BLOCKED", "PARTIAL", "UNKNOWN", "FOLLOWUP_RECONCILE", "CANCELLED", "EXPIRED", "MANUAL_HOLD", "AMBIGUOUS")
TERMINAL = ("DONE", "CANCELLED", "EXPIRED")
# mapeamento para os status JA existentes no Control (nenhum status novo): demandada, em_andamento, aguardando_valmont,
# aguardando_terceiro, em_acompanhamento, concluida, cancelada
CONTROL_STATUS = {"BRIEFING": "demandada", "PERSISTED": "demandada", "AWAITING_APPROVAL": "aguardando_valmont",
                  "APPROVED": "em_andamento", "OPENING_RESERVED": "em_andamento", "OPENING_RECONCILE": "em_andamento",
                  "FOLLOWUP_READY": "em_acompanhamento", "FOLLOWUP_ACTIVE": "em_acompanhamento", "WAITING": "aguardando_terceiro",
                  "NEEDS_DECISION": "aguardando_valmont", "MANUAL_HOLD": "aguardando_valmont", "AMBIGUOUS": "aguardando_valmont",
                  "BLOCKED": "aguardando_valmont", "PARTIAL": "aguardando_valmont", "UNKNOWN": "aguardando_valmont", "FOLLOWUP_RECONCILE": "em_acompanhamento",
                  "DONE": "concluida", "CANCELLED": "cancelada", "EXPIRED": "cancelada"}

class Faults:
    """Injecao de falha: arm('ponto') faz o proximo hit('ponto') levantar SimulatedCrash."""
    def __init__(self):
        self.armed, self.hits = set(), []
    def arm(self, point):
        self.armed.add(point)
    def hit(self, point):
        self.hits.append(point)
        if point in self.armed:
            self.armed.discard(point)
            raise SimulatedCrash(point)

class Store:
    def __init__(self, path=":memory:", faults=None, clock=time.time, busy_retries=3, busy_timeout=10.0):
        self.path, self.faults, self.clock, self.busy_retries = path, faults or Faults(), clock, busy_retries
        self._depth = 0
        self.c = sqlite3.connect(path, timeout=busy_timeout, isolation_level=None)
        if path != ":memory:":
            self.c.execute("pragma journal_mode=wal")
        self.c.execute("pragma synchronous=full"); self.c.execute("pragma foreign_keys=on")
        self._migrate()
    def _migrate(self):
        v = self.c.execute("pragma user_version").fetchone()[0]
        if v > SCHEMA_VERSION:
            raise EFError("esquema do banco (v%d) mais novo que o codigo (v%d)" % (v, SCHEMA_VERSION), "EF_ESQUEMA")
        for ddl in (
            "create table if not exists missions(mission_id text primary key, task_id int not null, idem text unique not null,"
            " version int not null, state text not null, body text not null, created real not null)",
            "create table if not exists contacts(mission_id text not null, ckey text not null, route text not null,"
            " state text not null, version int not null, fence int not null default 0, lease_owner text, lease_exp real,"
            " cursor int not null default 0, data text not null default '{}', since real not null default 0, primary key(mission_id,ckey))",
            "create table if not exists events(id integer primary key autoincrement, mission_id text, ckey text,"
            " kind text not null, payload text not null, ts real not null)",
            "create table if not exists inbound(msg_id text not null, scope text not null, mission_id text, ckey text, seq int not null,"
            " ts real not null, body text not null, body_sha text not null, status text not null, primary key(scope,msg_id))",
            "create table if not exists route_claims(route text not null, mission_id text not null, ckey text not null, primary key(route,mission_id))",
            "create table if not exists approval_nonces(nonce_hash text primary key, mission_id text not null, ts real not null)",
            "create table if not exists actions(action_key text primary key, mission_id text not null, ckey text not null, kind text not null,"
            " state text not null, attempt text, ts real not null, ts_end real)"):
            self.c.execute(ddl)
        if "since" not in {r[1] for r in self.c.execute("pragma table_info(contacts)")}:      # migracao aditiva
            self.c.execute("alter table contacts add column since real not null default 0")
        icols = {r[1] for r in self.c.execute("pragma table_info(inbound)")}
        for col, ddl in (("claim_owner", "text"), ("claim_exp", "real")):
            if col not in icols:
                self.c.execute("alter table inbound add column %s %s" % (col, ddl))
        self.c.execute("pragma user_version=%d" % SCHEMA_VERSION)
    def close(self):
        self.c.close()
    @contextlib.contextmanager
    def tx(self):
        """Transacao IMMEDIATE REENTRANTE: o nivel externo abre/fecha; os internos participam (tudo ou nada). Nova tentativa so no BEGIN."""
        if self._depth > 0:
            self._depth += 1
            try:
                yield
            finally:
                self._depth -= 1
            return
        for i in range(self.busy_retries + 1):
            try:
                self.c.execute("begin immediate"); break
            except sqlite3.OperationalError as e:
                if "locked" not in str(e) or i == self.busy_retries:
                    raise EFError("banco ocupado: %s" % e, "EF_BANCO_OCUPADO") from e
                time.sleep(0.05 * (2 ** i))
        self._depth = 1
        try:
            yield
            self.c.execute("commit")
        except BaseException:
            self.c.execute("rollback"); raise
        finally:
            self._depth = 0
    # ---- eventos
    def _ev(self, mission_id, ckey, kind, payload):
        self.c.execute("insert into events(mission_id,ckey,kind,payload,ts) values(?,?,?,?,?)",
                       (mission_id, ckey, kind, json.dumps(payload, ensure_ascii=False, sort_keys=True), self.clock()))
    def event(self, mission_id, ckey, kind, **payload):
        self._ev(mission_id, ckey, kind, payload)
    def events(self, mission_id, ckey=None, kind=None):
        q, a = "select kind,ckey,payload from events where mission_id=?", [mission_id]
        if ckey is not None:
            q += " and ckey=?"; a.append(ckey)
        if kind:
            q += " and kind=?"; a.append(kind)
        return [(k, c, json.loads(p)) for k, c, p in self.c.execute(q + " order by id", a)]
    # ---- missao
    def create_mission(self, mission_id, task_id, idem, body, state="PERSISTED"):
        """Idempotente por chave, tambem sob concorrencia (UNIQUE tratado)."""
        self.faults.hit("persist_mission")
        with self.tx():
            row = self.c.execute("select mission_id from missions where idem=?", (idem,)).fetchone()
            if row:
                return row[0], False
            self.c.execute("insert into missions values(?,?,?,?,?,?,?)",
                           (mission_id, task_id, idem, 1, state, json.dumps(body, ensure_ascii=False, sort_keys=True), self.clock()))
            self._ev(mission_id, None, "mission_created", {"task": task_id, "body_hash": digest(body)})
        return mission_id, True
    def mission(self, mission_id):
        r = self.c.execute("select mission_id,task_id,idem,version,state,body from missions where mission_id=?", (mission_id,)).fetchone()
        return None if not r else {"mission_id": r[0], "task_id": r[1], "idem": r[2], "version": r[3], "state": r[4], "body": json.loads(r[5])}
    def update_mission(self, mission_id, expected_version, state=None, body=None, event=None):
        sets, args = ["version=version+1"], []
        if state:
            sets.append("state=?"); args.append(state)
        if body is not None:
            sets.append("body=?"); args.append(json.dumps(body, ensure_ascii=False, sort_keys=True))
        with self.tx():
            cur = self.c.execute("update missions set %s where mission_id=? and version=?" % ",".join(sets), args + [mission_id, expected_version])
            if cur.rowcount != 1:
                raise Conflict("missao %s: versao divergente" % mission_id)
            if event:
                self._ev(mission_id, None, event[0], event[1])
    # ---- contato
    def add_contact(self, mission_id, ckey, route, state="AWAITING_APPROVAL"):
        route = route_canonical(route)
        self.c.execute("insert or ignore into contacts(mission_id,ckey,route,state,version,since) values(?,?,?,?,0,?)", (mission_id, ckey, route, state, self.clock()))
        self.c.execute("insert or ignore into route_claims values(?,?,?)", (route, mission_id, ckey))
    _COLS = ("mission_id", "ckey", "route", "state", "version", "fence", "lease_owner", "lease_exp", "cursor", "data", "since")
    def contact(self, mission_id, ckey):
        r = self.c.execute("select %s from contacts where mission_id=? and ckey=?" % ",".join(self._COLS), (mission_id, ckey)).fetchone()
        if not r:
            return None
        d = dict(zip(self._COLS, r)); d["data"] = json.loads(d["data"]); return d
    def contacts(self, mission_id):
        return [self.contact(mission_id, k) for (k,) in self.c.execute("select ckey from contacts where mission_id=? order by ckey", (mission_id,))]
    def all_contacts(self, states=None):
        q = "select mission_id,ckey from contacts"
        rows = self.c.execute(q).fetchall()
        out = [self.contact(m, k) for m, k in rows]
        return [c for c in out if states is None or c["state"] in states]
    def update_contact(self, mission_id, ckey, expected_version, event=None, keep_since=False, **f):
        """CAS por versao. Mudanca de estado e evento de auditoria na MESMA transacao."""
        cols, args = [], []
        if "state" in f and not keep_since:
            cols.append("since=?"); args.append(self.clock())
        for k, v in f.items():
            if k == "data":
                v = json.dumps(v, ensure_ascii=False, sort_keys=True)
            cols.append("%s=?" % k); args.append(v)
        with self.tx():
            cur = self.c.execute("update contacts set %s,version=version+1 where mission_id=? and ckey=? and version=?" % ",".join(cols),
                                 args + [mission_id, ckey, expected_version])
            if cur.rowcount != 1:
                raise Conflict("contato %s/%s: versao divergente" % (mission_id, ckey))
            if event:
                self._ev(mission_id, ckey, event[0], event[1])
    def routes_in_other_missions(self, route, mission_id):
        return [m for (m,) in self.c.execute("select distinct rc.mission_id from route_claims rc join missions m on m.mission_id=rc.mission_id "
                                              "where rc.route=? and rc.mission_id<>? and m.state not in ('DONE','CANCELLED','EXPIRED')", (route_canonical(route), mission_id))]
    # ---- aprovacao: nonce persistido e de uso unico
    def use_nonce(self, nonce, mission_id):
        try:
            self.c.execute("insert into approval_nonces values(?,?,?)", (hashlib.sha256(nonce.encode()).hexdigest(), mission_id, self.clock()))
            return True
        except sqlite3.IntegrityError:
            return False
    # ---- entrada (deduplicada POR ROTA, fora de ordem preservada)
    def claim_inbound(self, mission_id, ckey, owner, ttl=300.0, limit=None):
        """Reivindica atomicamente as entradas 'stored' (ou com claim expirado) do contato. Retorna so as que ESTE chamador ganhou."""
        now = self.clock()
        with self.tx():
            rows = self.c.execute("select msg_id,scope from inbound where mission_id=? and ckey=? and (status='stored' or (status='claimed' and claim_exp<?)) "
                                  "order by seq,msg_id", (mission_id, ckey, now)).fetchall()
            if limit:
                rows = rows[:limit]
            for mid_, scope in rows:
                self.c.execute("update inbound set status='claimed', claim_owner=?, claim_exp=? where msg_id=? and scope=?", (owner, now + ttl, mid_, scope))
        return [i for i in self.inbound(mission_id, ckey, "claimed") if (i["msg_id"], i["scope"]) in set(rows)]
    def release_inbound(self, msg_id, scope, owner):
        self.c.execute("update inbound set status='stored', claim_owner=null, claim_exp=null where msg_id=? and scope=? and status='claimed' and claim_owner=?",
                       (msg_id, route_canonical(scope), owner))
    def finish_inbound(self, msg_id, scope, owner, status="processed"):
        self.c.execute("update inbound set status=?, claim_owner=null, claim_exp=null where msg_id=? and scope=? and claim_owner=?", (status, msg_id, route_canonical(scope), owner))
    # ---- ledger de acoes: UMA acao por chave (entrada, contato, tipo); sobrevive a queda e a processos concorrentes
    def action_begin(self, action_key, mission_id, ckey, kind):
        try:
            self.c.execute("insert into actions(action_key,mission_id,ckey,kind,state,ts) values(?,?,?,?,'ADMITTED',?)", (action_key, mission_id, ckey, kind, self.clock()))
            return True
        except sqlite3.IntegrityError:
            return False
    def action_set(self, action_key, state, attempt=None):
        self.c.execute("update actions set state=?, attempt=coalesce(?,attempt), ts_end=? where action_key=?", (state, attempt, self.clock(), action_key))
    def action(self, action_key):
        r = self.c.execute("select state,attempt,kind,ckey,ts from actions where action_key=?", (action_key,)).fetchone()
        return None if not r else dict(zip(("state", "attempt", "kind", "ckey", "ts"), r))
    def actions_open(self, mission_id, ckey, kind=None):
        return [r[0] for r in self.c.execute("select action_key from actions where mission_id=? and ckey=? and state in ('ADMITTED','SENT','UNKNOWN') and (? is null or kind=?)", (mission_id, ckey, kind, kind))]
    def add_inbound(self, msg_id, scope, mission_id, ckey, seq, body):
        try:
            self.c.execute("insert into inbound(msg_id,scope,mission_id,ckey,seq,ts,body,body_sha,status) values(?,?,?,?,?,?,?,?,?)", (msg_id, route_canonical(scope), mission_id, ckey, seq, self.clock(),
                                                                         body, hashlib.sha256(body.encode()).hexdigest(), "stored"))
            return True
        except sqlite3.IntegrityError:
            return False
    def inbound(self, mission_id, ckey, status=None):
        q, a = "select msg_id,seq,body,status,scope from inbound where mission_id=? and ckey=?", [mission_id, ckey]
        if status:
            q += " and status=?"; a.append(status)
        return [dict(zip(("msg_id", "seq", "body", "status", "scope"), r)) for r in self.c.execute(q + " order by seq,msg_id", a)]
    def set_inbound_status(self, msg_id, scope, status):
        self.c.execute("update inbound set status=? where msg_id=? and scope=?", (status, msg_id, route_canonical(scope)))
    def reassign_ambiguous(self, route, mission_id, ckey):
        cur = self.c.execute("update inbound set mission_id=?, ckey=?, status='stored' where mission_id='AMBIG' and scope=?", (mission_id, ckey, route_canonical(route)))
        return cur.rowcount
    def purge_inbound(self, older_than_s):
        """Minimizacao: corpo de mensagens ja processadas vira marcador (o hash permanece para deduplicar/auditar)."""
        cur = self.c.execute("update inbound set body='[redigido]' where status='processed' and body<>'[redigido]' and ts<?", (self.clock() - older_than_s,))
        return cur.rowcount
