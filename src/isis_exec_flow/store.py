"""Armazenamento minimo da missao (SQLite, CAS por versao, ledger de eventos, entrada deduplicada).
Em F5 o esquema deve ser estendido sobre o Control; aqui e um arquivo isolado de staging."""
import json, sqlite3, time
from .util import Conflict, EFError, SimulatedCrash, digest

STATES = ("BRIEFING", "PERSISTED", "AWAITING_APPROVAL", "APPROVED", "OPENING_RESERVED", "OPENING_RECONCILE",
          "FOLLOWUP_READY", "FOLLOWUP_ACTIVE", "WAITING", "NEEDS_DECISION", "DONE",
          "BLOCKED", "PARTIAL", "UNKNOWN", "CANCELLED", "EXPIRED", "MANUAL_HOLD", "AMBIGUOUS")
TERMINAL = ("DONE", "CANCELLED", "EXPIRED")

class Faults:
    """Injecao de falha: arm('ponto') faz o proximo hit('ponto') levantar SimulatedCrash."""
    def __init__(self):
        self.armed = set()
        self.hits = []
    def arm(self, point):
        self.armed.add(point)
    def hit(self, point):
        self.hits.append(point)
        if point in self.armed:
            self.armed.discard(point)
            raise SimulatedCrash(point)

class Store:
    def __init__(self, path=":memory:", faults=None, clock=time.time):
        self.path, self.faults, self.clock = path, faults or Faults(), clock
        self.c = sqlite3.connect(path, timeout=5, isolation_level=None)
        self.c.execute("pragma journal_mode=wal") if path != ":memory:" else None
        for ddl in (
            "create table if not exists missions(mission_id text primary key, task_id int not null, idem text unique not null,"
            " version int not null, state text not null, body text not null, created real not null)",
            "create table if not exists contacts(mission_id text not null, ckey text not null, route text not null,"
            " state text not null, version int not null, fence int not null default 0, lease_owner text, lease_exp real,"
            " cursor int not null default 0, data text not null default '{}', primary key(mission_id,ckey))",
            "create table if not exists events(id integer primary key autoincrement, mission_id text, ckey text,"
            " kind text not null, payload text not null, ts real not null)",
            "create table if not exists inbound(msg_id text primary key, mission_id text, ckey text, seq int not null,"
            " ts real not null, body text not null, status text not null)",
            "create table if not exists route_claims(route text not null, mission_id text not null, ckey text not null,"
            " primary key(route,mission_id))"):
            self.c.execute(ddl)
    def close(self):
        self.c.close()
    # ---- eventos
    def event(self, mission_id, ckey, kind, **payload):
        self.c.execute("insert into events(mission_id,ckey,kind,payload,ts) values(?,?,?,?,?)",
                       (mission_id, ckey, kind, json.dumps(payload, ensure_ascii=False, sort_keys=True), self.clock()))
    def events(self, mission_id, ckey=None, kind=None):
        q, a = "select kind,ckey,payload from events where mission_id=?", [mission_id]
        if ckey is not None:
            q += " and ckey=?"; a.append(ckey)
        if kind:
            q += " and kind=?"; a.append(kind)
        return [(k, c, json.loads(p)) for k, c, p in self.c.execute(q + " order by id", a)]
    # ---- missao
    def create_mission(self, mission_id, task_id, idem, body, state="PERSISTED"):
        """Idempotente por chave: repetir devolve a missao existente (nao duplica)."""
        self.faults.hit("persist_mission")
        row = self.c.execute("select mission_id from missions where idem=?", (idem,)).fetchone()
        if row:
            return row[0], False
        self.c.execute("insert into missions values(?,?,?,?,?,?,?)",
                       (mission_id, task_id, idem, 1, state, json.dumps(body, ensure_ascii=False, sort_keys=True), self.clock()))
        self.event(mission_id, None, "mission_created", task=task_id, body_hash=digest(body))
        return mission_id, True
    def mission(self, mission_id):
        r = self.c.execute("select mission_id,task_id,idem,version,state,body from missions where mission_id=?", (mission_id,)).fetchone()
        if not r:
            return None
        return {"mission_id": r[0], "task_id": r[1], "idem": r[2], "version": r[3], "state": r[4], "body": json.loads(r[5])}
    def update_mission(self, mission_id, expected_version, state=None, body=None):
        sets, args = ["version=version+1"], []
        if state:
            sets.append("state=?"); args.append(state)
        if body is not None:
            sets.append("body=?"); args.append(json.dumps(body, ensure_ascii=False, sort_keys=True))
        cur = self.c.execute("update missions set %s where mission_id=? and version=?" % ",".join(sets),
                             args + [mission_id, expected_version])
        if cur.rowcount != 1:
            raise Conflict("missao %s: versao divergente" % mission_id)
    # ---- contato
    def add_contact(self, mission_id, ckey, route, state="AWAITING_APPROVAL"):
        self.c.execute("insert or ignore into contacts(mission_id,ckey,route,state,version) values(?,?,?,?,0)", (mission_id, ckey, route, state))
        self.c.execute("insert or ignore into route_claims values(?,?,?)", (route, mission_id, ckey))
    def contact(self, mission_id, ckey):
        r = self.c.execute("select mission_id,ckey,route,state,version,fence,lease_owner,lease_exp,cursor,data from contacts where mission_id=? and ckey=?",
                           (mission_id, ckey)).fetchone()
        if not r:
            return None
        return dict(zip(("mission_id", "ckey", "route", "state", "version", "fence", "lease_owner", "lease_exp", "cursor", "data"), r)) | {"data": json.loads(r[9])}
    def contacts(self, mission_id):
        return [self.contact(mission_id, k) for (k,) in self.c.execute("select ckey from contacts where mission_id=? order by ckey", (mission_id,))]
    def update_contact(self, mission_id, ckey, expected_version, **f):
        cols = []
        args = []
        for k, v in f.items():
            if k == "data":
                v = json.dumps(v, ensure_ascii=False, sort_keys=True)
            cols.append("%s=?" % k); args.append(v)
        cur = self.c.execute("update contacts set %s,version=version+1 where mission_id=? and ckey=? and version=?" % ",".join(cols),
                             args + [mission_id, ckey, expected_version])
        if cur.rowcount != 1:
            raise Conflict("contato %s/%s: versao divergente" % (mission_id, ckey))
    def routes_in_other_missions(self, route, mission_id):
        return [m for (m,) in self.c.execute("select distinct mission_id from route_claims rc join missions m using(mission_id) "
                                              "where route=? and mission_id<>? and m.state not in ('DONE','CANCELLED','EXPIRED')", (route, mission_id))]
    # ---- entrada (deduplicada, fora de ordem preservada)
    def add_inbound(self, msg_id, mission_id, ckey, seq, body):
        try:
            self.c.execute("insert into inbound values(?,?,?,?,?,?,?)", (msg_id, mission_id, ckey, seq, self.clock(), body, "stored"))
            return True
        except sqlite3.IntegrityError:
            return False
    def inbound(self, mission_id, ckey, status=None):
        q, a = "select msg_id,seq,body,status from inbound where mission_id=? and ckey=?", [mission_id, ckey]
        if status:
            q += " and status=?"; a.append(status)
        return [dict(zip(("msg_id", "seq", "body", "status"), r)) for r in self.c.execute(q + " order by seq,msg_id", a)]
    def set_inbound_status(self, msg_id, status):
        self.c.execute("update inbound set status=? where msg_id=?", (status, msg_id))
