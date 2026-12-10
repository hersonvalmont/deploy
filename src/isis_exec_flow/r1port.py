"""Porta R1. SimR1 espelha a semantica observada em isis_r1_integridade_v1 (previa de uso unico, validade 1800 s,
guard_parts, reserva que recusa tentativa anterior nao conciliada, estados de evidencia).
RealR1Adapter delega as MESMAS primitivas reais (caminhos de ledger/previas injetados; nunca producao por padrao)."""
import time, uuid
from .util import sha, route_canonical, EFError

TTL = 1800
DELIVERED = "INTEGRO_ENTREGUE"
OWN = "INTEGRO_CONVERSA_PROPRIA"
OK_STATES = (DELIVERED, OWN)

def guard_parts(parts):
    if not isinstance(parts, list) or not parts or not all(isinstance(p, str) and p.strip() for p in parts):
        raise EFError("R1: baloes invalidos", "R1_BALOES")
    for p in parts:
        if any(x in p for x in ("—", "–", "\\n", "\\t", "\r")) or "R1_APROVADO_JSON" in p:
            raise EFError("R1: instrucao interna ou formato exige nova previa", "R1_FORMATO")
    return parts

class SimR1:
    def __init__(self, clock=time.time):
        self.clock = clock
        self.previews = {}   # key -> dict(meta, expires, consumed, approval_id)
        self.attempts = {}   # cid -> dict
        self.evidence = {}   # mid -> dict(receipt, device, raw_hash)  (preenchido pelo SimTransport)
    @staticmethod
    def _key(dest, task, text):
        return sha("%s|%s|%s" % (route_canonical(dest), int(task or 0), text))
    def save_preview(self, dest, task, parts):
        guard_parts(parts)
        key, now = self._key(dest, task, "\n".join(parts)), self.clock()
        row = self.previews.get(key)
        if row and row["expires"] >= now:
            if row["consumed"]:
                raise EFError("R1: aprovacao anterior consumida; nao substituir a versao", "R1_PREVIA")
            return row["approval_id"]
        aid = uuid.uuid4().hex
        self.previews[key] = {"expires": now + TTL, "consumed": False, "approval_id": aid, "parts": list(parts)}
        return aid
    def consume_preview(self, dest, task, parts, approval_id):
        guard_parts(parts)
        row = self.previews.get(self._key(dest, task, "\n".join(parts)))
        if not row or row["expires"] < self.clock() or row["consumed"] or row["approval_id"] != approval_id:
            raise EFError("R1: previa ausente, expirada, divergente ou ja utilizada", "R1_PREVIA")
        row["consumed"] = True
    def reserve(self, task, dest, parts, approval_id):
        hashes = [sha(p) for p in parts]
        for a in self.attempts.values():
            if a["hashes"] == hashes and route_canonical(a["dest"]) == route_canonical(dest) and \
               (a["state"].startswith("PENDENTE_") or a["state"].startswith("DIVERGENCIA_")):
                raise EFError("R1: tentativa anterior nao conciliada; revisar sem repetir", "R1_RESERVA")
        cid = uuid.uuid4().hex[:12]
        self.attempts[cid] = {"task": task, "dest": dest, "hashes": hashes, "ids": [], "state": "PENDENTE_TRANSPORTE",
                              "approval": approval_id, "claimed": False}
        return cid
    def claim(self, cid, task, dest, parts):
        a = self.attempts.get(cid)
        if not a or int(a["task"] or 0) != int(task or 0) or route_canonical(a["dest"]) != route_canonical(dest) \
           or a["hashes"] != [sha(p) for p in parts] or a["state"] != "PENDENTE_TRANSPORTE":
            return "INVALID"
        if a["claimed"]:
            return "CLAIMED"
        a["claimed"] = True
        return "OK"
    def attach(self, cid, ids):
        a = self.attempts[cid]
        if len(set(ids)) != len(ids) or len(ids) != len(a["hashes"]):
            a["state"] = "PENDENTE_IDS"
            return
        if any(i in {m for x in self.attempts.values() if x is not a for m in x["ids"]} for i in ids):
            a["state"] = "DIVERGENCIA_IDS"
            return
        a["ids"] = list(ids)
        a["state"] = "PENDENTE_RECIBO"
    def verify(self, cid):
        a = self.attempts[cid]
        if not a["ids"]:
            return a["state"]
        states = []
        for h, mid in zip(a["hashes"], a["ids"]):
            ev = self.evidence.get(mid)
            if not ev:
                states.append("PENDENTE_COLETA")
            elif ev["raw_hash"] != h:
                states.append("DIVERGENCIA_CONTEUDO")
            elif ev["receipt"] != "ENTREGUE" or ev["device"] is not True:
                states.append("PENDENTE_RECIBO")
            else:
                states.append(DELIVERED)
        order = ("DIVERGENCIA_CONTEUDO", "PENDENTE_COLETA", "PENDENTE_RECIBO")
        a["state"] = next((x for x in order if x in states), DELIVERED)
        return a["state"]
    def state(self, cid):
        return self.attempts[cid]["state"] if cid in self.attempts else None
    def mark_not_sent(self, cid):
        self.attempts[cid]["state"] = "NAO_ENVIADO"

class RealR1Adapter:
    """Delegacao as primitivas reais (tools/isis_r1_integridade_v1.py). Uso: F3 na VPS com ledger/previas TEMPORARIOS; producao so em
    F5 com autorizacao. Mesma interface de SimR1. Excecoes nativas do R1 viram EFError (nunca vazam e deixam estado orfao)."""
    def __init__(self, ledger_path, previews_path, module=None, provider=None):
        if module is None:
            import isis_r1_integridade_v1 as module  # presente so na VPS
        self.R, self.ledger, self.previews, self.provider = module, ledger_path, previews_path, provider
    def _w(self, fn, *a, **k):
        try:
            return fn(*a, **k)
        except EFError:
            raise
        except (ValueError, RuntimeError, OSError) as e:
            raise EFError("R1 real recusou: %s" % str(e)[:120], "R1_RECUSOU") from e
        except Exception as e:
            if type(e).__name__ == "IntegrityError" and type(e).__module__.startswith("sqlite3"):
                raise EFError("R1 real recusou: vinculo ja existente", "R1_RECUSOU") from e   # ex.: attach repetido (recibo ja vinculado)
            if type(e).__module__.startswith("sqlite3"):
                raise EFError("R1 real: banco indisponivel", "R1_BANCO") from e
            raise
    def save_preview(self, dest, task, parts):
        return self._w(self.R.save_preview, dest, task, parts, path=self.previews)
    def consume_preview(self, dest, task, parts, approval_id):
        self._w(self.R.load_preview, dest, task, "\n".join(parts), path=self.previews, consume=True, expected_id=approval_id)
    def reserve(self, task, dest, parts, approval_id):
        cid = uuid.uuid4().hex[:12]
        self._w(self.R.reserve, cid, task, dest, parts, path=self.ledger, approval_id=approval_id)
        return cid
    def claim(self, cid, task, dest, parts):
        return self._w(self.R.claim_transport, cid, task, dest, parts, path=self.ledger)
    def attach(self, cid, ids):
        self._w(self.R.attach, cid, ids, path=self.ledger)
    def verify(self, cid, provider=None):
        provider = provider or self.provider            # F3: provedor sintetico; sem ele o R1 consulta o coletor real (somente leitura)
        kw = {"provider": provider} if provider else {}
        return self._w(self.R.verify, cid, path=self.ledger, **kw)["state"]
    def state(self, cid):
        return self._w(self.R.state_for, cid, path=self.ledger)
    def mark_not_sent(self, cid):
        self._w(self.R.attach, cid, [], not_sent=True, path=self.ledger)
