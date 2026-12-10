"""Transferencia de responsabilidade: lease/fencing por contato, aceite persistente, executor de CONTINUIDADE (nunca job de
abertura), entrada deduplicada e preservada, suspensao por intervencao manual/ambiguidade/decisao pendente que NUNCA e
sobrescrita, autoridade lida da missao aprovada, fechamento por evidencia, atores autenticados."""
from .util import Blocked, Conflict, EFError, route_canonical, digest, TAKEOVER_ACTORS, CONTROL_ACTORS
from .store import TERMINAL
from . import policy as P

EVIDENCE_RANK = {"delivered": 1, "response_received": 2, "quote_obtained": 3, "service_contracted": 4, "service_performed": 5}
NOT_EVIDENCE = ("ack", "queue_accepted", "agent_return", "http_ok")
ACTIVE = ("FOLLOWUP_ACTIVE", "WAITING")
CLAIMABLE = ("FOLLOWUP_READY", "FOLLOWUP_ACTIVE", "WAITING")
SUSPENDED = ("AMBIGUOUS", "MANUAL_HOLD", "NEEDS_DECISION", "BLOCKED", "PARTIAL", "UNKNOWN")

class Handoff:
    def __init__(self, store, flags, clock, lease_ttl=300.0):
        self.s, self.flags, self.clock, self.ttl = store, flags, clock, lease_ttl
    def _active_missions(self):
        return [m for (m,) in self.s.c.execute("select mission_id from missions where state not in ('DONE','CANCELLED','EXPIRED')")]
    def _suspend(self, mid, ck, state, why, **extra):
        """Suspensao: limpa o lease e invalida o fencing token; nunca e desfeita sem acao humana explicita."""
        for _ in range(3):
            c = self.s.contact(mid, ck)
            if c["state"] in TERMINAL or c["state"] == state:
                return False
            try:
                self.s.update_contact(mid, ck, c["version"], state=state, fence=c["fence"] + 1, lease_owner=None, lease_exp=None,
                                      data={**c["data"], "prev_state": c["state"], **extra}, event=("suspended", {"state": state, "why": why, "prev": c["state"]}))
                return True
            except Conflict:
                continue
        return False
    # ---- entrada
    def ingest_inbound(self, route, msg_id, seq, body, quoted_id=None):
        """Deduplica por (rota, msg_id), preserva fora de ordem (seq), correlaciona por citacao quando a rota esta em 2 missoes."""
        route = route_canonical(route)
        cands = [(c["mission_id"], c["ckey"]) for m in self._active_missions() for c in self.s.contacts(m)
                 if route_canonical(c["route"]) == route and c["state"] not in TERMINAL]
        if not cands:
            return {"stored": False, "reason": "sem_missao"}
        if len(cands) > 1:
            owner = [x for x in cands if quoted_id and quoted_id in (self.s.contact(*x)["data"].get("ids") or [])]
            if len(owner) != 1:
                for mid, ck in cands:                                   # automacao afetada suspensa, sem escolher por telefone
                    self._suspend(mid, ck, "AMBIGUOUS", "mesmo_contato_em_duas_tarefas")
                new = self.s.add_inbound(msg_id, route, "AMBIG", route, seq, body)
                self.s.event(cands[0][0], cands[0][1], "ambiguous_inbound", msg=msg_id, stored=new)
                return {"stored": new, "assigned": None, "ambiguous": True}
            cands = owner
        mid, ck = cands[0]
        new = self.s.add_inbound(msg_id, route, mid, ck, seq, body)
        if new:
            self.s.event(mid, ck, "inbound", msg=msg_id, seq=seq, **P.inspect_inbound(body))
        return {"stored": new, "assigned": (mid, ck), "duplicate": not new}
    # ---- autoridade e lease
    def authority(self, mid):
        """A autoridade vem SOMENTE da missao aprovada: o envelope atual tem de bater com o hash selado na aprovacao."""
        m = self.s.mission(mid)
        approved = (m["body"].get("approved") or {})
        auth = P.authority_from(m["body"].get("authority") or {})
        if not approved or auth.envelope_hash != approved.get("authority_hash"):
            raise Blocked("autoridade da missao nao corresponde ao aprovado", "EF_AUTORIDADE")
        return auth
    def claim(self, mid, ck, owner):
        self.flags.require("handoff")
        c = self.s.contact(mid, ck)
        m = self.s.mission(mid)
        if m["state"] in TERMINAL or c["state"] in TERMINAL:
            raise Blocked("encerrado", "EF_TERMINAL")
        if c["state"] in SUSPENDED:
            raise Blocked("estado %s impede continuidade automatica" % c["state"], "EF_SUSPENSO")
        if c["state"] not in CLAIMABLE:
            raise Blocked("abertura nao reconciliada (R1)", "EF_SEM_EVIDENCIA_R1")
        if c["data"].get("r1_state") not in ("INTEGRO_ENTREGUE", "INTEGRO_CONVERSA_PROPRIA") or \
           (c["data"].get("handoff") or {}).get("status") not in ("prepared", "accepted"):
            raise Blocked("sem prova R1 da abertura ou sem registro de transferencia", "EF_SEM_EVIDENCIA_R1")
        if not m["body"].get("followup_enabled", True):
            raise Blocked("continuidade desabilitada na missao", "EF_FOLLOWUP_OFF")
        if self.s.routes_in_other_missions(c["route"], mid):
            raise Blocked("contato em duas tarefas: ambiguidade", "EF_AMBIGUO")
        now = self.clock()
        valid = bool(c["lease_owner"] and c["lease_exp"] and c["lease_exp"] > now)
        if valid and c["lease_owner"] != owner:
            raise Blocked("responsavel efetivo ja existe", "EF_LEASE_OUTRO")
        renew = valid and c["lease_owner"] == owner
        fence = c["fence"] if renew else c["fence"] + 1                 # lease novo/expirado = nova epoca de fencing
        first = c["state"] == "FOLLOWUP_READY"
        h = {**c["data"]["handoff"], "status": "accepted", "owner": owner, "fence": fence, "cursor": c["cursor"]}
        self.s.update_contact(mid, ck, c["version"], state="FOLLOWUP_ACTIVE" if first else c["state"], fence=fence, lease_owner=owner, lease_exp=now + self.ttl,
                              data={**c["data"], "handoff": h}, event=("handoff_accepted" if first else "lease_renewed", {"owner": owner, "fence": fence, "cursor": c["cursor"]}))
        return {"fence": fence, "already": not first}
    def check_fence(self, mid, ck, owner, fence):
        self.flags.require("handoff")                                   # rollback por flag alcanca o executor ja ativo
        c = self.s.contact(mid, ck)
        m = self.s.mission(mid)
        if m["state"] in TERMINAL or c["state"] in TERMINAL:
            raise Blocked("encerrado", "EF_TERMINAL")
        if c["state"] not in ACTIVE:
            raise Blocked("contato suspenso ou fora de acompanhamento (%s)" % c["state"], "EF_SUSPENSO")
        if c["lease_owner"] != owner or c["fence"] != fence or (c["lease_exp"] or 0) < self.clock():
            raise Blocked("fencing token invalido ou lease expirado", "EF_FENCING")
        return c
    def start_job(self, mid, ck, kind, owner, fence):
        if kind == "opening":
            raise Blocked("job de abertura nao existe no executor; handoff e so continuidade", "EF_SEM_REABERTURA")
        return self.check_fence(mid, ck, owner, fence)
    # ---- atores humanos
    @staticmethod
    def _actor(actor, allowed):
        if actor not in allowed:
            raise Blocked("ator '%s' nao autorizado para esta acao" % actor, "EF_ATOR")
    def manual_takeover(self, mid, ck, actor):
        self._actor(actor, TAKEOVER_ACTORS)
        if not self._suspend(mid, ck, "MANUAL_HOLD", "intervencao_manual", manual_actor=actor):
            raise Blocked("nada a suspender", "EF_RETOMADA")
        self.s.event(mid, ck, "manual_takeover", actor=actor)
    def resume(self, mid, ck, actor, assign_orphans=False):
        """Retomada explicita e autenticada; nunca automatica. De AMBIGUOUS exige confirmar a que missao a conversa pertence."""
        self._actor(actor, CONTROL_ACTORS)
        c = self.s.contact(mid, ck)
        if c["state"] not in ("MANUAL_HOLD", "AMBIGUOUS"):
            raise Blocked("nada a retomar", "EF_RETOMADA")
        if c["state"] == "AMBIGUOUS" and not assign_orphans:
            raise Blocked("ambiguidade so se resolve confirmando a missao da conversa", "EF_AMBIGUO")
        prev = c["data"].get("prev_state")
        target = "FOLLOWUP_READY" if prev in ("FOLLOWUP_ACTIVE", "WAITING", "FOLLOWUP_READY") else "UNKNOWN"
        self.s.update_contact(mid, ck, c["version"], state=target, fence=c["fence"] + 1, lease_owner=None, lease_exp=None,
                              event=("resumed", {"actor": actor, "to": target}))
        if c["state"] == "AMBIGUOUS" and assign_orphans:
            n = self.s.reassign_ambiguous(c["route"], mid, ck)
            self.s.event(mid, ck, "orphans_assigned", n=n)
    def resolve_decision(self, mid, ck, actor, decision):
        self._actor(actor, CONTROL_ACTORS)
        c = self.s.contact(mid, ck)
        if c["state"] != "NEEDS_DECISION":
            raise Blocked("nao ha decisao pendente", "EF_RETOMADA")
        if decision not in ("continue", "cancel"):
            raise Blocked("decisao invalida", "EF_RETOMADA")
        to = "WAITING" if decision == "continue" else "CANCELLED"
        self.s.update_contact(mid, ck, c["version"], state=to, fence=c["fence"] + 1, lease_owner=None if to == "CANCELLED" else c["lease_owner"],
                              lease_exp=None if to == "CANCELLED" else c["lease_exp"], event=("decision_resolved", {"actor": actor, "decision": decision}))
    def cancel(self, mid, actor, state="CANCELLED"):
        self._actor(actor, CONTROL_ACTORS)
        m = self.s.mission(mid)
        self.s.update_mission(mid, m["version"], state=state, event=("cancelled", {"actor": actor, "state": state}))
        for c in self.s.contacts(mid):
            if c["state"] not in TERMINAL:
                self.s.update_contact(mid, c["ckey"], c["version"], state=state, lease_owner=None, lease_exp=None, fence=c["fence"] + 1)
    def close(self, mid, ck, evidence, required, actor=None, owner=None, fence=None):
        """DONE so com evidencia VERIFICAVEL do tipo exigido: cada item {kind, ref}. 'delivered' exige a tentativa R1 integra do contato;
        'response_received'/'quote_obtained' exigem uma mensagem recebida DESTE contato; 'service_*' exigem decisao humana."""
        if required not in EVIDENCE_RANK:
            raise Blocked("evidencia exigida invalida", "EF_EVIDENCIA_INSUFICIENTE")
        c = self.s.contact(mid, ck)
        if c["state"] not in ACTIVE + ("NEEDS_DECISION",):
            raise Blocked("contato nao esta em acompanhamento (%s)" % c["state"], "EF_SUSPENSO")
        human = actor in CONTROL_ACTORS
        if not human:
            self.check_fence(mid, ck, owner, fence)
        got = []
        inbound = {i["msg_id"] for i in self.s.inbound(mid, ck)}
        for e in evidence:
            if not isinstance(e, dict) or e.get("kind") not in EVIDENCE_RANK or not e.get("ref"):
                continue                                              # ack/fila/retorno de agente/ref ausente: nao conta
            k, ref = e["kind"], e["ref"]
            if k == "delivered" and ref == c["data"].get("attempt") and c["data"].get("r1_state") in ("INTEGRO_ENTREGUE", "INTEGRO_CONVERSA_PROPRIA"):
                got.append(k)
            elif k in ("response_received", "quote_obtained") and ref in inbound:
                got.append(k)
            elif k in ("service_contracted", "service_performed") and human:
                got.append(k)
        if not got or max(EVIDENCE_RANK[k] for k in got) < EVIDENCE_RANK[required]:
            raise Blocked("evidencia insuficiente ou nao verificavel: exigido %s" % required, "EF_EVIDENCIA_INSUFICIENTE")
        if EVIDENCE_RANK[required] >= EVIDENCE_RANK["service_contracted"] and not human:
            raise Blocked("contratacao/realizacao exige decisao do titular", "EF_ATOR")
        self.s.update_contact(mid, ck, c["version"], state="DONE", lease_owner=None, lease_exp=None, fence=c["fence"] + 1,
                              event=("closed", {"evidence": got, "required": required, "by": actor or owner}))

class Executor:
    """Estande do Fixer: a decisao (LLM no real) e injetada. Aqui se testa a governanca da continuidade: a autoridade e lida da
    missao aprovada, cada saida e validada, suspensoes nao sao atropeladas, nada sai com flag desligada."""
    def __init__(self, handoff, store, transport, r1, guards, fpolicy, clock, task_view):
        self.h, self.s, self.t, self.r1, self.g, self.fp, self.clock, self.task_view = handoff, store, transport, r1, guards, fpolicy, clock, task_view
    def _requeue(self, mid, ck, c):
        """Entrada 'delivered' sem envio registrado (queda no meio do decide) volta a 'stored': nem perdida nem duplicada."""
        sent_for = set(c["data"].get("sent_for", []))
        for i in self.s.inbound(mid, ck, "delivered"):
            if i["msg_id"] not in sent_for:
                self.s.set_inbound_status(i["msg_id"], i["scope"], "stored")
    def _to_decision(self, mid, ck, why):
        for _ in range(3):
            c = self.s.contact(mid, ck)
            if c["state"] not in ACTIVE:
                return
            try:
                self.s.update_contact(mid, ck, c["version"], state="NEEDS_DECISION", data={**c["data"], "pending": why}, event=("needs_decision", {"why": why}))
                return
            except Conflict:
                continue
    def step(self, mid, ck, owner, fence, decide):
        c = self.h.start_job(mid, ck, "followup", owner, fence)
        auth = self.h.authority(mid)                                    # autoridade = missao aprovada (hash selado)
        body = self.s.mission(mid)["body"]
        tv = self.task_view()
        if tv["basis_hash"] != body["basis_hash"] or tv["task_rev"] != body["task_rev"]:
            self._to_decision(mid, ck, "briefing_ou_tarefa_alterados")
            return [{"sent": False, "state": "NEEDS_DECISION", "why": "briefing_alterado"}]
        self._requeue(mid, ck, c)
        out = []
        pending = [i for i in self.s.inbound(mid, ck, "stored")]
        for msg in pending:                                          # em ordem de seq, uma vez cada
            self.s.set_inbound_status(msg["msg_id"], msg["scope"], "delivered")
            r = self._act(mid, ck, owner, fence, auth, decide({"inbound": msg, "flags": P.inspect_inbound(msg["body"]), "cursor": c["cursor"]}), msg)
            out.append(r)
            self.s.set_inbound_status(msg["msg_id"], msg["scope"], "processed")
            for _ in range(3):
                c = self.s.contact(mid, ck)
                try:
                    self.s.update_contact(mid, ck, c["version"], cursor=max(c["cursor"], msg["seq"])); break
                except Conflict:
                    continue
            try:
                self.h.check_fence(mid, ck, owner, fence)            # se suspenso no meio, para de processar o restante
            except Blocked:
                break
        if not pending:
            out.append(self._act(mid, ck, owner, fence, auth, decide({"inbound": None, "flags": {}, "cursor": c["cursor"]}), None))
        return out
    def _act(self, mid, ck, owner, fence, auth, action, msg):
        c = self.h.check_fence(mid, ck, owner, fence)
        if action is None:
            return {"sent": False, "why": "sem_acao"}
        flags = P.inspect_inbound(msg["body"]) if msg else {}
        reasons = []
        if auth.classify(action["type"]) != "OK":
            reasons.append("tipo_fora_da_alcada")
        if flags.get("asks_private"): reasons.append("terceiro_pede_dado_privado")
        if flags.get("claims_authority"): reasons.append("terceiro_reivindica_autoridade")
        reasons += P.validate_outbound(action.get("parts"))              # o RESULTADO e validado, nao so o rotulo de tipo
        if reasons:
            self._to_decision(mid, ck, ",".join(sorted(set(reasons))))
            return {"sent": False, "state": "NEEDS_DECISION", "why": sorted(set(reasons))}
        d0 = c["data"]
        if action["type"] == "followup_ping":
            if d0.get("pings", 0) >= self.fp.max_attempts:
                self._to_decision(mid, ck, "limite_de_tentativas")
                return {"sent": False, "state": "NEEDS_DECISION", "why": "limite_de_tentativas"}
            if self.clock() - d0.get("last_ping", -1e18) < self.fp.min_interval_s:
                return {"sent": False, "why": "intervalo_minimo"}
        reasons = list(self.g.check(c["route"], ck, None))
        if reasons:
            return {"sent": False, "why": reasons}
        parts, task = action["parts"], self.s.mission(mid)["task_id"]
        try:
            aid = self.r1.save_preview(c["route"], task, parts)
            self.r1.consume_preview(c["route"], task, parts, aid)        # classe ja autorizada na missao aprovada
            cid = self.r1.reserve(task, c["route"], parts, aid)
            if self.r1.claim(cid, task, c["route"], parts) != "OK":
                return {"sent": False, "why": "R1_CLAIM"}
        except EFError as e:                                             # R1 recusou (duplicidade, formato, tentativa pendente)
            self.s.event(mid, ck, "r1_refused", code=e.code, action=action["type"])
            return {"sent": False, "why": e.code}
        # registra a reserva ANTES de enviar (recuperacao de entrada e contagem de tentativas sobrevivem a queda)
        c = self.h.check_fence(mid, ck, owner, fence)
        d = {**c["data"], "sent_for": list(c["data"].get("sent_for", [])) + ([msg["msg_id"]] if msg else []),
             "followups": list(c["data"].get("followups", [])) + [{"attempt": cid, "type": action["type"], "ids": []}]}
        if action["type"] == "followup_ping":
            d["pings"], d["last_ping"] = d.get("pings", 0) + 1, self.clock()
        self.s.update_contact(mid, ck, c["version"], data=d, event=("followup_reserved", {"attempt": cid, "type": action["type"], "approval_id": aid, "fence": fence}))
        try:
            res = self.t.send(c["route"], parts, correlation=cid)
        except Exception:
            self._post(mid, ck, owner, fence, "UNKNOWN", {"motivo": "transporte_incerto", "attempt": cid})
            return {"sent": False, "attempt": cid, "state": "UNKNOWN", "why": "transporte_incerto"}
        if not res.get("ids"):
            self._post(mid, ck, owner, fence, "UNKNOWN", {"motivo": "sem_ids", "attempt": cid})
            return {"sent": False, "attempt": cid, "state": "UNKNOWN", "why": "sem_ids"}
        self.r1.attach(cid, res["ids"])
        st = self.r1.verify(cid)
        target = "NEEDS_DECISION" if st.startswith("DIVERGENCIA_") else "WAITING"
        self._post(mid, ck, owner, fence, target, {"attempt": cid, "r1_state": st, "ids": res["ids"], "type": action["type"]})
        return {"sent": True, "attempt": cid, "type": action["type"], "r1": st}
    def _post(self, mid, ck, owner, fence, state, info):
        """Pos-envio: so grava se o contato AINDA e deste executor/fence e nao foi suspenso no meio; senao preserva a suspensao."""
        for _ in range(3):
            c = self.s.contact(mid, ck)
            if c["state"] not in ACTIVE or c["fence"] != fence or c["lease_owner"] != owner:
                self.s.event(mid, ck, "post_send_suspended", state=c["state"], **{k: v for k, v in info.items() if k in ("attempt", "ids", "motivo")})
                return False
            fl = [dict(f, ids=info.get("ids", f["ids"]), r1=info.get("r1_state")) if f["attempt"] == info.get("attempt") else f for f in c["data"].get("followups", [])]
            try:
                self.s.update_contact(mid, ck, c["version"], state=state, data={**c["data"], "followups": fl},
                                      event=("state", {"state": state, **{k: v for k, v in info.items() if k in ("attempt", "ids", "r1_state", "motivo")}}))
                return True
            except Conflict:
                continue
        return False
