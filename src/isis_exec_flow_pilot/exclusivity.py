"""Exclusividade de processamento por conversa durante o piloto (staging; nada aqui reinicia servico ou altera producao por conta propria).

Registro de concessoes por conversa (SQLite proprio, com auditoria): um piloto so age numa conversa se detem a concessao ATIVA de todos os seus
aliases de JID (telefone e @lid), com fencing monotonico e expiracao automatica. Alem do registro, a exclusividade so e considerada GARANTIDA
quando todos os processadores conhecidos que poderiam responder naquela conversa estao contidos:
  - por ESTADO proprio (intake worker: processed_until no futuro, escrito por IntakeSuppressor com copia de seguranca e so-aumenta), ou
  - por ATESTACAO de que consultam o registro (arquivo de atestacoes; ausente = nao contido), ou
  - por natureza (so reage a etiqueta explicita, ou ignora conversas do titular).
Sem garantia, o piloto NAO abre (falha fechada): este modulo nunca contorna um processador que nao possa conter."""
import json, os, shutil, sqlite3, time, uuid
from contextlib import contextmanager
from pathlib import Path
from isis_exec_flow.util import EFError

MAX_TTL_S = 1800.0
SCHEMA = """create table if not exists lease(chat text primary key, lease_id text not null, owner text not null, ref text not null, fence integer not null, expires real not null);
create table if not exists fences(chat text primary key, fence integer not null);
create table if not exists audit(id integer primary key autoincrement, ts real not null, chat text, owner text, event text not null, detail text);"""

class Occupied(EFError):
    code = "EF_CONVERSA_OCUPADA"

class ConversationExclusivity:
    def __init__(self, path, clock=time.time):
        self.path, self.clock = str(path), clock
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        c = sqlite3.connect(self.path, timeout=5)
        c.execute("pragma journal_mode=wal")          # leitores (gateway, processadores) nao bloqueiam nem sao bloqueados pelo escritor; persistente no arquivo
        c.executescript(SCHEMA); c.commit(); c.close()
    @contextmanager
    def _tx(self):
        c = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        try:
            c.execute("begin immediate"); yield c; c.execute("commit")
        except BaseException:
            try: c.execute("rollback")
            except sqlite3.Error: pass
            raise
        finally:
            c.close()
    def _audit(self, c, chat, owner, event, detail=""):
        c.execute("insert into audit(ts,chat,owner,event,detail) values(?,?,?,?,?)", (self.clock(), chat, owner, event, str(detail)[:300]))
    def _expire(self, c):
        now = self.clock()
        for chat, owner, lid in c.execute("select chat,owner,lease_id from lease where expires<?", (now,)).fetchall():
            c.execute("delete from lease where chat=?", (chat,)); self._audit(c, chat, owner, "expired", lid)
    def claim(self, chats, owner, ref, ttl_s):
        """Tudo ou nada para todos os aliases. Concessao de outro dono ativa em QUALQUER alias = ocupada. Mesmo dono = renova (mesma fence)."""
        chats = sorted({str(x) for x in chats if x})
        if not chats or not owner or not str(ref or "").strip():
            raise EFError("concessao exige conversas, dono e referencia de autorizacao", "EF_EXCLUSIVIDADE_ARGS")
        ttl = float(ttl_s)
        if not (0 < ttl <= MAX_TTL_S):
            raise EFError("ttl fora do limite (max %d s)" % MAX_TTL_S, "EF_EXCLUSIVIDADE_TTL")
        with self._tx() as c:
            self._expire(c)
            rows = {r[0]: r for r in c.execute("select chat,owner,lease_id,fence,expires from lease where chat in (%s)" % ",".join("?" * len(chats)), chats)}
            for r in rows.values():
                if r[1] != owner:
                    self._audit(c, r[0], owner, "recusada", "ocupada por " + r[1]); c.execute("commit"); c.execute("begin immediate")
                    raise Occupied("conversa %s em exclusividade de outro dono" % r[0])
            lid, exp, out = uuid.uuid4().hex[:12], self.clock() + ttl, {}
            for ch in chats:
                if ch in rows:
                    f = rows[ch][3]; lid_ch = rows[ch][2]
                else:
                    f = (c.execute("select fence from fences where chat=?", (ch,)).fetchone() or (0,))[0] + 1; lid_ch = lid
                    c.execute("insert into fences(chat,fence) values(?,?) on conflict(chat) do update set fence=excluded.fence", (ch, f))
                c.execute("insert into lease(chat,lease_id,owner,ref,fence,expires) values(?,?,?,?,?,?) on conflict(chat) do update set expires=excluded.expires,ref=excluded.ref", (ch, lid_ch, owner, ref, f, exp))
                self._audit(c, ch, owner, "renovada" if ch in rows else "concedida", "ref=%s ttl=%d fence=%d" % (ref, ttl, f)); out[ch] = f
        return {"fences": out, "expires": exp}
    def holder(self, chat):
        """Dono ATIVO (leitura; expirada nao conta). Nao escreve: seguro para qualquer processador consultar."""
        c = sqlite3.connect("file:%s?mode=ro" % self.path, uri=True, timeout=5)
        try:
            r = c.execute("select owner,fence,expires,ref from lease where chat=? and expires>=?", (str(chat), self.clock())).fetchone()
        finally:
            c.close()
        return {"owner": r[0], "fence": r[1], "expires": r[2], "ref": r[3]} if r else None
    def may_process(self, chat, processor):
        h = self.holder(chat)
        if h is None or h["owner"] == processor:
            return True, "livre" if h is None else "dono"
        return False, "conversa_em_piloto:" + h["owner"]
    def holds(self, chats, owner, fences):
        """Concessao ativa do dono em TODOS os aliases E com a fence esperada (a que o dono recebeu ao conceder). Fence obrigatoria: concessao
        perdida e readquirida (por qualquer dono) muda a fence e o piloto antigo deixa de valer."""
        if not isinstance(fences, dict) or set(fences) != {str(c) for c in chats}:
            return False
        for ch in chats:
            h = self.holder(ch)
            if not h or h["owner"] != owner or h["fence"] != fences.get(str(ch)):
                return False
        return True
    def release(self, chats, owner, fences=None):
        with self._tx() as c:
            for ch in sorted({str(x) for x in chats}):
                r = c.execute("select owner,fence from lease where chat=?", (ch,)).fetchone()
                if not r or r[0] != owner or (fences is not None and fences.get(ch) != r[1]):
                    self._audit(c, ch, owner, "liberacao_recusada", "nao e dono ou fence antiga"); continue
                c.execute("delete from lease where chat=?", (ch,)); self._audit(c, ch, owner, "liberada", "fence=%d" % r[1])
    def audit_trail(self):
        c = sqlite3.connect("file:%s?mode=ro" % self.path, uri=True, timeout=5)
        try:
            return c.execute("select ts,chat,owner,event,detail from audit order by id").fetchall()
        finally:
            c.close()

class IntakeSuppressor:
    """Contem o intake worker pelo MECANISMO QUE ELE JA TEM: processed_until no futuro ignora o chat (so aumenta, nunca reduz; expira sozinho).
    Copia de seguranca do estado antes da primeira escrita; escrita atomica. Em staging aponta para arquivo temporario."""
    def __init__(self, state_path, backup_dir):
        self.state, self.backup = Path(state_path), Path(backup_dir)
    def apply(self, chats, until_epoch):
        st = json.loads(self.state.read_text())
        self.backup.mkdir(parents=True, exist_ok=True)
        b = self.backup / ("intake-state.%d.bak" % int(time.time()))
        if not b.exists():
            shutil.copy2(self.state, b)
        for ch in chats:
            cur = (st.setdefault("chats", {}).get(ch) or {}).get("processed_until") or 0
            st["chats"][ch] = {**(st["chats"].get(ch) or {}), "processed_until": max(cur, int(until_epoch * 1000))}
        tmp = self.state.with_suffix(".tmp"); tmp.write_text(json.dumps(st)); os.replace(tmp, self.state)
    def contained(self, chats, until_epoch):
        try:
            st = json.loads(self.state.read_text())
        except (OSError, ValueError):
            return False
        return all(((st.get("chats") or {}).get(ch) or {}).get("processed_until", 0) >= int(until_epoch * 1000) for ch in chats)

# Inventario de processadores que podem responder numa conversa (levantado na VPS em 10/12/2026, somente leitura).
PROCESSORS = {
    "intake_worker": "estado",          # processed_until
    "gateway_auto_reply": "gateway",    # selfChatMode / dmPolicy da conta
    "ack_rapido": "atestacao",          # envia "Recebi, estou vendo com o Valmont" a terceiros sem resposta em 2 min (ignora o titular)
    "dm_complement": "atestacao",       # complementa fala do Valmont em privado (ignora o titular)
    "delegation": "atestacao",          # delegacao com acompanhamento por tarefa/contato
    "self_mention": "etiqueta",         # so reage a @isis/#isis do proprio Valmont
}
OWNER_SKIP = {"ack_rapido", "dm_complement"}   # ignoram a conversa do titular consigo mesmo

def assess(chats, is_owner_chat, intake_contained, gateway, attestations, until_epoch):
    """Veredito por processador: lista de motivos de NAO garantia (vazia = exclusividade garantida).
    gateway = {"dm_policy","self_chat_mode","allow_from":[...],"recipient": digitos} lido (somente leitura) da configuracao da conta;
    attestations = {"gateway_auto_reply": {"honors_registry": True, "evidence": ...}, ...} (ausente = nao contido)."""
    why = []
    for p, kind in PROCESSORS.items():
        att = bool((attestations.get(p) or {}).get("honors_registry") is True and str((attestations.get(p) or {}).get("evidence") or "").strip())
        if kind == "estado" and not intake_contained:
            why.append("%s_nao_contido" % p)
        elif kind == "gateway":
            if is_owner_chat:                       # conversa do titular consigo mesmo: o gateway responde sempre quando selfChatMode esta ligado
                gated = att or gateway.get("self_chat_mode") is False
            else:                                   # terceiro: so fica contido se a allowlist o exclui
                gated = att or (gateway.get("dm_policy") == "allowlist" and gateway.get("recipient") not in set(gateway.get("allow_from") or []))
            if not gated:
                why.append("%s_nao_contido" % p)
        elif kind == "atestacao" and not att and not (is_owner_chat and p in OWNER_SKIP):
            why.append("%s_nao_contido" % p)
    return why
