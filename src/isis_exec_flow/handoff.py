"""Transferencia de responsabilidade: lease/fencing por contato, aceite persistente, executor de CONTINUIDADE
(nunca job de abertura), entrada deduplicada e preservada, suspensao por intervencao manual, ambiguidade, fechamento por evidencia."""
from .util import Blocked, EFError
from .store import TERMINAL
from . import policy as P

EVIDENCE_RANK = {"delivered": 1, "response_received": 2, "quote_obtained": 3, "service_contracted": 4, "service_performed": 5}
NOT_EVIDENCE = ("ack", "queue_accepted", "agent_return", "http_ok")

class Handoff:
    def __init__(self, store, flags, clock, lease_ttl=300.0):
        self.s, self.flags, self.clock, self.ttl = store, flags, clock, lease_ttl
    def _upd(self, mid, ck, **f):
        c = self.s.contact(mid, ck)
        self.s.update_contact(mid, ck, c["version"], **f)
    # ---- entrada
    def ingest_inbound(self, route, msg_id, seq, body, quoted_id=None):
        """Deduplica por msg_id, preserva fora de ordem (seq), correlaciona por citacao quando a rota esta em 2 missoes."""
        cands = []
        for (mid, ck, r, st) in [(c["mission_id"], c["ckey"], c["route"], c["state"]) for m in self._active() for c in self.s.contacts(m)]:
            if r == route:
                cands.append((mid, ck))
        if not cands:
            return {"stored": False, "reason": "sem_missao"}
        if len(cands) > 1:
            owner = [x for x in cands if quoted_id and quoted_id in (self.s.contact(*x)["data"].get("ids") or [])]
            if len(owner) != 1:
                for mid, ck in cands:                                   # automacao afetada suspensa, sem escolher por telefone
                    c = self.s.contact(mid, ck)
                    if c["state"] not in TERMINAL and c["state"] != "AMBIGUOUS":
                        self.s.update_contact(mid, ck, c["version"], state="AMBIGUOUS", data={**c["data"], "prev_state": c["state"]})
                self.s.add_inbound(msg_id, "AMBIG", route, seq, body)
                self.s.event(cands[0][0], cands[0][1], "ambiguous_inbound", msg=msg_id)
                return {"stored": True, "assigned": None, "ambiguous": True}
            cands = owner
        mid, ck = cands[0]
        new = self.s.add_inbound(msg_id, mid, ck, seq, body)
        if new:
            self.s.event(mid, ck, "inbound", msg=msg_id, seq=seq, **P.inspect_inbound(body))
        return {"stored": new, "assigned": (mid, ck), "duplicate": not new}
    def _active(self):
        return [m for (m,) in self.s.c.execute("select mission_id from missions where state not in ('DONE','CANCELLED','EXPIRED')")]
    # ---- lease
    def claim(self, mid, ck, owner):
        self.flags.require("handoff")
        c = self.s.contact(mid, ck)
        m = self.s.mission(mid)
        if m["state"] in TERMINAL or c["state"] in TERMINAL:
            raise Blocked("encerrado", "EF_TERMINAL")
        if c["state"] in ("AMBIGUOUS", "MANUAL_HOLD", "BLOCKED", "PARTIAL", "UNKNOWN"):
            raise Blocked("estado %s impede continuidade automatica" % c["state"], "EF_SUSPENSO")
        if c["state"] not in ("FOLLOWUP_READY", "FOLLOWUP_ACTIVE", "WAITING"):
            raise Blocked("abertura nao reconciliada (R1)", "EF_SEM_EVIDENCIA_R1")
        if c["data"].get("r1_state") not in ("INTEGRO_ENTREGUE", "INTEGRO_CONVERSA_PROPRIA") or \
           (c["data"].get("handoff") or {}).get("status") not in ("prepared", "accepted"):
            raise Blocked("sem prova R1 da abertura ou sem registro de transferencia", "EF_SEM_EVIDENCIA_R1")
        if self.s.routes_in_other_missions(c["route"], mid):
            raise Blocked("contato em duas tarefas: ambiguidade", "EF_AMBIGUO")
        now = self.clock()
        if c["lease_owner"] and c["lease_exp"] and c["lease_exp"] > now and c["lease_owner"] != owner:
            raise Blocked("responsavel efetivo ja existe", "EF_LEASE_OUTRO")
        fence = c["fence"] if c["lease_owner"] == owner else c["fence"] + 1
        first = c["state"] == "FOLLOWUP_READY"
        h = {**c["data"]["handoff"], "status": "accepted", "owner": owner, "fence": fence, "cursor": c["cursor"]}
        self.s.update_contact(mid, ck, c["version"], state="FOLLOWUP_ACTIVE" if first else c["state"], fence=fence,
                              lease_owner=owner, lease_exp=now + self.ttl, data={**c["data"], "handoff": h})
        if first:
            self.s.event(mid, ck, "handoff_accepted", owner=owner, fence=fence, cursor=c["cursor"])  # aceite persistente
        return {"fence": fence, "already": not first}
    def check_fence(self, mid, ck, owner, fence):
        c = self.s.contact(mid, ck)
        if c["state"] in TERMINAL or c["lease_owner"] != owner or c["fence"] != fence or (c["lease_exp"] or 0) < self.clock():
            raise Blocked("fencing token invalido ou lease expirado", "EF_FENCING")
        return c
    def start_job(self, mid, ck, kind, owner, fence):
        if kind == "opening":
            raise Blocked("job de abertura nao existe no executor; handoff e so continuidade", "EF_SEM_REABERTURA")
        return self.check_fence(mid, ck, owner, fence)
    def manual_takeover(self, mid, ck, actor):
        c = self.s.contact(mid, ck)
        self.s.update_contact(mid, ck, c["version"], state="MANUAL_HOLD", fence=c["fence"] + 1, lease_owner=None, lease_exp=None,
                              data={**c["data"], "prev_state": c["state"], "manual_actor": actor})
        self.s.event(mid, ck, "manual_takeover", actor=actor)
    def resume(self, mid, ck, actor):
        """Retomada explicita; nunca automatica."""
        c = self.s.contact(mid, ck)
        if c["state"] not in ("MANUAL_HOLD", "AMBIGUOUS"):
            raise Blocked("nada a retomar", "EF_RETOMADA")
        self.s.update_contact(mid, ck, c["version"], state="FOLLOWUP_READY" if c["data"].get("prev_state") in ("FOLLOWUP_ACTIVE", "WAITING", "FOLLOWUP_READY") else c["data"].get("prev_state", "UNKNOWN"),
                              fence=c["fence"] + 1)
        self.s.event(mid, ck, "resumed", actor=actor)
    def cancel(self, mid, actor, state="CANCELLED"):
        m = self.s.mission(mid)
        self.s.update_mission(mid, m["version"], state=state)
        for c in self.s.contacts(mid):
            if c["state"] not in TERMINAL:
                self.s.update_contact(mid, c["ckey"], c["version"], state=state, lease_owner=None, lease_exp=None, fence=c["fence"] + 1)
        self.s.event(mid, None, "cancelled", actor=actor, state=state)
    def close(self, mid, ck, evidence, required):
        """DONE so com evidencia do tipo exigido (ou superior). ACK, fila e retorno de agente nao contam."""
        kinds = [e for e in evidence if e in EVIDENCE_RANK]
        if not kinds or any(e in NOT_EVIDENCE for e in evidence) and not kinds:
            raise Blocked("sem evidencia de conclusao", "EF_SEM_EVIDENCIA")
        if max(EVIDENCE_RANK[k] for k in kinds) < EVIDENCE_RANK[required]:
            raise Blocked("evidencia insuficiente: exigido %s" % required, "EF_EVIDENCIA_INSUFICIENTE")
        c = self.s.contact(mid, ck)
        self.s.update_contact(mid, ck, c["version"], state="DONE", lease_owner=None, lease_exp=None)
        self.s.event(mid, ck, "closed", evidence=kinds)

class Executor:
    """Estande do Fixer: a decisao (LLM no real) e injetada; aqui so se testa governanca da continuidade."""
    def __init__(self, handoff, store, transport, r1, guards, authority, fpolicy, clock):
        self.h, self.s, self.t, self.r1, self.g, self.auth, self.fp, self.clock = handoff, store, transport, r1, guards, authority, fpolicy, clock
    def step(self, mid, ck, owner, fence, decide):
        c = self.h.start_job(mid, ck, "followup", owner, fence)
        out = []
        pending = [i for i in self.s.inbound(mid, ck) if i["status"] == "stored"]
        for msg in pending:                                          # em ordem de seq, uma vez cada
            self.s.set_inbound_status(msg["msg_id"], "delivered")
            flags = P.inspect_inbound(msg["body"])
            action = decide({"inbound": msg, "flags": flags, "cursor": c["cursor"]})
            out.append(self._act(mid, ck, owner, fence, action, msg))
            c = self.s.contact(mid, ck)
            self.s.set_inbound_status(msg["msg_id"], "processed")
            self.s.update_contact(mid, ck, c["version"], cursor=max(c["cursor"], msg["seq"]))
        if not pending:
            out.append(self._act(mid, ck, owner, fence, decide({"inbound": None, "flags": {}, "cursor": c["cursor"]}), None))
        return out
    def _act(self, mid, ck, owner, fence, action, msg):
        c = self.h.check_fence(mid, ck, owner, fence)
        if action is None:
            return {"sent": False, "why": "sem_acao"}
        verdict = self.auth.classify(action["type"])
        if msg is not None and (msg and (P.inspect_inbound(msg["body"])["asks_private"])):
            verdict = "NEEDS_DECISION"                               # pedido de dado privado: escala, nao responde
        if verdict != "OK":
            self.s.update_contact(mid, ck, c["version"], state="NEEDS_DECISION", data={**c["data"], "pending_action": action["type"]})
            self.s.event(mid, ck, "needs_decision", action=action["type"])
            return {"sent": False, "state": "NEEDS_DECISION"}
        if action["type"] == "followup_ping":
            n = c["data"].get("pings", 0)
            last = c["data"].get("last_ping", -1e18)
            if n >= self.fp.max_attempts:
                self.s.update_contact(mid, ck, c["version"], state="NEEDS_DECISION", data={**c["data"], "pending_action": "escalar_sem_resposta"})
                return {"sent": False, "state": "NEEDS_DECISION", "why": "limite_de_tentativas"}
            if self.clock() - last < self.fp.min_interval_s:
                return {"sent": False, "why": "intervalo_minimo"}
        reasons = list(self.g.check(c["route"], ck, None))
        if reasons:
            return {"sent": False, "why": reasons}
        parts = action["parts"]
        task = self.s.mission(mid)["task_id"]
        try:
            aid = self.r1.save_preview(c["route"], task, parts)
            self.r1.consume_preview(c["route"], task, parts, aid)       # classe ja autorizada na missao aprovada
            cid = self.r1.reserve(task, c["route"], parts, aid)
            if self.r1.claim(cid, task, c["route"], parts) != "OK":
                return {"sent": False, "why": "R1_CLAIM"}
        except EFError as e:                                             # R1 recusou (duplicidade, formato, tentativa pendente)
            self.s.event(mid, ck, "r1_refused", code=e.code, action=action["type"])
            return {"sent": False, "why": e.code}
        res = self.t.send(c["route"], parts, correlation=cid)
        if res.get("ids"):
            self.r1.attach(cid, res["ids"])
        c = self.s.contact(mid, ck)
        d = {**c["data"]}
        if action["type"] == "followup_ping":
            d["pings"], d["last_ping"] = d.get("pings", 0) + 1, self.clock()
        self.s.update_contact(mid, ck, c["version"], state="WAITING", data=d)
        return {"sent": bool(res.get("ids")), "attempt": cid, "type": action["type"]}
