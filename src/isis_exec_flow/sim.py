"""Simuladores deterministas e isolados (nenhuma rede, nenhum LLM, nenhuma credencial): relogio, transporte com
injecao de falhas, travas, Control e Memoria. Tudo aqui e SINTETICO."""
import itertools
from .util import sha, route_canonical

class Clock:
    def __init__(self, t=1_800_000_000.0):
        self.t = t
    def __call__(self):
        return self.t
    def advance(self, s):
        self.t += s

class SimTransport:
    """Registra o que 'saiu'. modes: ok | ack500_sent | ack500_notsent | partial | dup_ids | raise_before | raise_after.
    evidence: delivered | server_only | wrong_hash | none."""
    def __init__(self, r1=None, id_base=0):
        self.r1, self.sent, self.calls, self.log = r1, [], 0, {}
        self.mode, self.evidence = "ok", "delivered"
        self._ids = itertools.count(1 + id_base)       # id_base: faixas disjuntas quando varios transportes compartilham um ledger R1
    def _emit(self, route, part, mid):
        self.sent.append({"route": route_canonical(route), "part": part, "mid": mid})
        if self.r1 is None or self.evidence == "none":
            return
        raw = sha(part) if self.evidence != "wrong_hash" else sha(part + "x")
        self.r1.evidence[mid] = {"raw_hash": raw, "receipt": "ENTREGUE" if self.evidence != "server_only" else "ENVIADA_SO_NO_SERVIDOR",
                                 "device": self.evidence != "server_only"}
    def send(self, route, parts, correlation=None):
        self.calls += 1
        m = self.mode
        if m == "raise_before":
            raise RuntimeError("falha antes de enviar")
        if m == "ack500_notsent":
            return {"ids": [], "http": 500, "uncertain": False, "nada_enviado": True}
        ids = []
        todo = parts[:1] if m == "partial" else parts
        for p in todo:
            mid = "MID%04d" % next(self._ids)
            self._emit(route, p, mid)
            ids.append(mid)
        if correlation:
            self.log[correlation] = list(ids)       # log do remetente (fonte do recover por correlacao)
        if m == "ack500_sent":
            return {"ids": [], "http": 500, "uncertain": True}
        if m == "raise_after":
            raise RuntimeError("falha depois de enviar")
        if m == "dup_ids" and len(ids) > 1:
            ids = [ids[0]] * len(ids)
        return {"ids": ids, "http": 200}
    def count(self, route=None):
        return len([s for s in self.sent if route is None or s["route"] == route_canonical(route)])

class SimGuards:
    """Porta das travas existentes (veto, vinculo, silencio, horario, agenda, exclusao, identidade ambigua).
    Em F5 e substituida pelo motor real; aqui so declara que as travas PREVALECEM."""
    def __init__(self):
        self.block = {}      # route -> [motivos]
    def check(self, route, ckey, task_id):
        return list(self.block.get(route_canonical(route), ()))
    def set(self, route, *reasons):
        self.block[route_canonical(route)] = list(reasons)

class SimControl:
    def __init__(self):
        self.tasks, self.by_key, self.briefings, self.fail, self._n = {}, {}, {}, False, itertools.count(9000)
    def find_by_key(self, key):
        return self.by_key.get(key)
    def create_task(self, key, title):
        tid = next(self._n)
        self.tasks[tid] = {"title": title}
        self.by_key[key] = tid
        return tid
    def save_briefing(self, task_id, rev, payload):
        if self.fail:
            raise RuntimeError("Control indisponivel")
        self.briefings[(task_id, rev)] = payload

class SimMemory:
    def __init__(self):
        self.items, self.fail = [], False
    def save(self, d):
        if self.fail:
            raise RuntimeError("Memoria Governada indisponivel")
        self.items.append(d)

def real_r1_provider(transport):
    """Provedor SINTETICO no formato que o R1 real espera de observe(dest, mid). Deriva so do SimTransport; nunca toca coletor/WhatsApp."""
    import time as _t
    from .util import sha as _sha
    def provider(dest, mid):
        row = next((s for s in transport.sent if s["mid"] == mid), None)
        if row is None or transport.evidence == "none":
            return {"observed": False, "receipt": None}
        h = _sha(row["part"] + ("x" if transport.evidence == "wrong_hash" else ""))
        now = int(_t.time() * 1000)
        srv = transport.evidence == "server_only"
        return {"literal_raw_hash": h, "literal_content_hash": h, "literal_from_me": True,
                "native": {"kind": "extendedTextMessage", "file_hash": None, "quote_id": None, "mentions": [], "unexpected": None},
                "receipt": "ENVIADA_SO_NO_SERVIDOR" if srv else "ENTREGUE", "device": not srv, "own": False, "observed": True,
                "ts_ms": now, "accepted_ms": now, "raw_hash": h, "content_hash": h}
    return provider
