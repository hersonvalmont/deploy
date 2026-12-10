"""Despacho por destinatario com R1 preservado: revalida, prepara handoff ANTES do envio, consome a previa individual,
reserva, reivindica o transporte, envia UMA vez, anexa IDs e concilia. Nunca reenvia; incerteza vira estado de revisao."""
from .util import Blocked, Conflict, EFError, digest, route_canonical
from .store import TERMINAL
from . import matrix as MX, r1port

RECOVER_AFTER_S = 120.0   # espelha R1.recover_ids: so recupera IDs de tentativa com mais de 120 s

class Dispatcher:
    def __init__(self, store, r1, transport, guards, flags, clock, task_view, recover=None):
        self.s, self.r1, self.t, self.g, self.flags, self.clock, self.task_view = store, r1, transport, guards, flags, clock, task_view
        self.recover = recover  # leitura do log do remetente por correlacao (espelha R1.recover_ids); nunca envia
    def _set(self, mid, ck, state, **data):
        c = self.s.contact(mid, ck)
        self.s.update_contact(mid, ck, c["version"], state=state, data={**c["data"], **data})
        self.s.event(mid, ck, "state", state=state)
    def dispatch(self, plan, ckey):
        self.flags.require("matrix")                       # flag desligada = nada e liberado (rollback)
        mid = plan["mission_id"]
        c = self.s.contact(mid, ckey)
        m = self.s.mission(mid)
        if not c or not m or m["state"] in TERMINAL or c["state"] in TERMINAL:
            raise Blocked("missao/contato encerrado", "EF_TERMINAL")
        if c["state"] != "APPROVED":                      # ja despachado, bloqueado ou nao aprovado: nunca segundo envio
            raise Blocked("contato nao esta em APPROVED (%s)" % c["state"], "EF_JA_DESPACHADO")
        man = c["data"].get("manifest")
        if not man or MX.plan_hash(plan) != plan["hash"] or c["data"].get("plan_hash") != plan["hash"] or \
           next((x for x in plan["manifests"] if x["ckey"] == ckey), None) != man:
            self._set(mid, ckey, "BLOCKED", motivo="plano_divergente")
            raise Blocked("plano/manifesto divergente do aprovado", "EF_PLANO_ADULTERADO")
        # revalidacao imediatamente antes do despacho
        reasons = list(self.g.check(man["route"], ckey, man["task_id"]))
        tv = self.task_view()
        if tv["task_rev"] != man["task_rev"]:
            reasons.append("tarefa_revisada")
        if tv["basis_hash"] != plan["basis_hash"]:
            reasons.append("briefing_alterado")
        if self.clock() > plan["expires"]:
            reasons.append("aprovacao_expirada")
        if self.s.routes_in_other_missions(man["route"], mid) and not tv.get("ambiguity_resolved"):
            reasons.append("contato_em_duas_tarefas")
        if reasons:
            self._set(mid, ckey, "BLOCKED", motivo=reasons)
            return {"ckey": ckey, "state": "BLOCKED", "reasons": reasons}
        # 1) CAS: reivindica o contato e grava o registro de transferencia ANTES de qualquer efeito externo
        hkey = digest([mid, man["task_rev"], man["route"], man["manifest_id"]])
        try:
            self.s.update_contact(mid, ckey, c["version"], state="OPENING_RESERVED",
                                  data={**c["data"], "handoff": {"key": hkey, "status": "prepared", "opening_ids": []}})
        except Conflict:
            raise Blocked("despacho concorrente no mesmo contato", "EF_CONCORRENTE")
        self.s.event(mid, ckey, "state", state="OPENING_RESERVED")
        self.s.faults.hit("after_handoff_prepare")
        # 2) consome previa individual + reserva (R1) e persiste a reserva ANTES de enviar
        try:
            self.r1.consume_preview(man["route"], man["task_id"], man["parts"], man["approval_id"])
            cid = self.r1.reserve(man["task_id"], man["route"], man["parts"], man["approval_id"])
        except EFError as e:
            self._set(mid, ckey, "BLOCKED", motivo=e.code)
            return {"ckey": ckey, "state": "BLOCKED", "reasons": [e.code]}
        self._set(mid, ckey, "OPENING_RESERVED", attempt=cid, reserved_at=self.clock())
        self.s.faults.hit("after_reserve")
        if self.r1.claim(cid, man["task_id"], man["route"], man["parts"]) != "OK":
            self._set(mid, ckey, "UNKNOWN", motivo="claim_invalido")
            return {"ckey": ckey, "state": "UNKNOWN"}
        # 3) envio unico
        try:
            res = self.t.send(man["route"], man["parts"], correlation=cid)
        except Exception:
            self._set(mid, ckey, "UNKNOWN", motivo="transporte_incerto")   # sem retry cego
            return {"ckey": ckey, "state": "UNKNOWN"}
        self.s.faults.hit("after_send")
        return self._after_send(mid, ckey, cid, res)
    def _after_send(self, mid, ckey, cid, res):
        ids = list(res.get("ids") or [])
        if not ids and res.get("nada_enviado") is True and not res.get("uncertain"):
            self.r1.mark_not_sent(cid)
            self._set(mid, ckey, "BLOCKED", motivo="nao_enviado_provado")
            return {"ckey": ckey, "state": "BLOCKED", "reasons": ["nao_enviado_provado"]}
        if not ids:
            self._set(mid, ckey, "UNKNOWN", motivo="sem_ids", http=res.get("http"))   # ACK 500 / timeout: nao reenviar
            return {"ckey": ckey, "state": "UNKNOWN"}
        self.r1.attach(cid, ids)
        self.s.faults.hit("after_ledger")
        self._set(mid, ckey, "OPENING_RECONCILE", ids=ids)
        return self.reconcile(mid, ckey)
    def reconcile(self, mid, ckey):
        """Nunca chama o transporte. Decide so por evidencia R1 (ledger + coletor)."""
        c = self.s.contact(mid, ckey)
        if c["state"] not in ("OPENING_RESERVED", "OPENING_RECONCILE", "UNKNOWN"):
            return {"ckey": ckey, "state": c["state"]}      # nunca mexe em BLOCKED/PARTIAL/MANUAL_HOLD/AMBIGUOUS/terminais
        cid = c["data"].get("attempt")
        if not cid:
            if c["state"] == "OPENING_RESERVED":              # interrompido antes da reserva: nada saiu; exige nova aprovacao
                self._set(mid, ckey, "BLOCKED", motivo="interrompido_antes_da_reserva")
                return {"ckey": ckey, "state": "BLOCKED"}
            return {"ckey": ckey, "state": c["state"]}
        st = self.r1.verify(cid)
        if st == "NAO_ENVIADO":
            return {"ckey": ckey, "state": c["state"], "r1": st}
        if st in ("PENDENTE_TRANSPORTE", "PENDENTE_IDS") and self.recover and self.clock() - c["data"].get("reserved_at", self.clock()) >= RECOVER_AFTER_S:
            ids = self.recover(cid)                              # recupera IDs do log por correlacao, sem reenviar
            if ids:
                self.r1.attach(cid, ids)
                self._set(mid, ckey, "OPENING_RECONCILE", ids=ids)
                st = self.r1.verify(cid)
        if st in r1port.OK_STATES:
            self._set(mid, ckey, "FOLLOWUP_READY", r1_state=st)
            self.s.event(mid, ckey, "opening_reconciled", r1_state=st)
            return {"ckey": ckey, "state": "FOLLOWUP_READY", "r1": st}
        if st.startswith("DIVERGENCIA_"):
            self._set(mid, ckey, "PARTIAL", r1_state=st)
            return {"ckey": ckey, "state": "PARTIAL", "r1": st}
        if st in ("PENDENTE_TRANSPORTE", "PENDENTE_IDS"):
            self._set(mid, ckey, "UNKNOWN", r1_state=st)      # crash entre reserva e IDs: revisao humana, sem reenvio
            return {"ckey": ckey, "state": "UNKNOWN", "r1": st}
        self._set(mid, ckey, "OPENING_RECONCILE", r1_state=st)
        return {"ckey": ckey, "state": "OPENING_RECONCILE", "r1": st}
