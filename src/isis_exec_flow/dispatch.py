"""Despacho por destinatario com R1 preservado: revalida, prepara handoff ANTES do envio, consome a previa individual, reserva,
reivindica o transporte, envia UMA vez, anexa IDs e concilia. Nunca reenvia; incerteza vira estado de revisao. Transicoes so
ocorrem a partir dos estados esperados: uma suspensao (manual, ambiguidade, cancelamento) nunca e sobrescrita."""
from .util import Blocked, Conflict, EFError, digest, route_canonical, sha
from .store import TERMINAL
from . import matrix as MX, r1port, mission as MS
from .gate import Gate

RECOVER_AFTER_S = 120.0   # espelha R1.recover_ids: so recupera IDs de tentativa com mais de 120 s
# estados predecessores aceitos para cada transicao (nunca atropela MANUAL_HOLD/AMBIGUOUS/CANCELLED/NEEDS_DECISION)
FROM = {"OPENING_RESERVED": {"APPROVED", "OPENING_RESERVED"},
        "OPENING_RECONCILE": {"OPENING_RESERVED", "OPENING_RECONCILE", "UNKNOWN"},
        "FOLLOWUP_READY": {"OPENING_RESERVED", "OPENING_RECONCILE", "UNKNOWN"},
        "UNKNOWN": {"OPENING_RESERVED", "OPENING_RECONCILE", "UNKNOWN"},
        "PARTIAL": {"OPENING_RESERVED", "OPENING_RECONCILE", "UNKNOWN"},
        "BLOCKED": {"APPROVED", "OPENING_RESERVED", "OPENING_RECONCILE", "UNKNOWN"}}
AUDIT = ("motivo", "attempt", "ids", "r1_state", "http", "manifest_id", "approval_id")

class Dispatcher:
    def __init__(self, store, r1, transport, guards, flags, clock, task_view, recover=None):
        self.s, self.r1, self.t, self.g, self.flags, self.clock, self.task_view = store, r1, transport, guards, flags, clock, task_view
        self.gate = Gate(store, flags, guards, clock, task_view)
        self.recover = recover  # leitura do log do remetente por correlacao (espelha R1.recover_ids); nunca envia
    def _set(self, mid, ck, state, **data):
        """Transicao com CAS, a partir de estados esperados; estado e evento na mesma transacao. False = recusada (nao atropela)."""
        for _ in range(2):
            c = self.s.contact(mid, ck)
            if c["state"] not in FROM.get(state, {state}):
                self.s.event(mid, ck, "transition_refused", wanted=state, current=c["state"])
                return False
            try:
                fam = ("OPENING_RESERVED", "OPENING_RECONCILE", "UNKNOWN")      # permanencia na familia de abertura nao reinicia o relogio de alerta
                self.s.update_contact(mid, ck, c["version"], state=state, data={**c["data"], **data},
                                      keep_since=(c["state"] in fam and state in fam),
                                      event=("state", {"state": state, **{k: v for k, v in data.items() if k in AUDIT}}))
                return True
            except Conflict:
                continue
        return False
    def _abort(self, mid, ckey, cid, reasons, akey):
        """Admissao negada apos reserva/claim: nada saiu. Marca nao enviado no R1 e registra; nunca sobrescreve suspensao."""
        try:
            if cid:
                self.r1.mark_not_sent(cid)
        finally:
            with self.s.tx():
                self.s.action_set(akey, "ABORTED", cid)
                c = self.s.contact(mid, ckey)
                self.s.event(mid, ckey, "dispatch_aborted_at_gate", reasons=reasons, state=c["state"], attempt=cid)
                if c["state"] == "OPENING_RESERVED":
                    self.s.update_contact(mid, ckey, c["version"], state="BLOCKED", data={**c["data"], "motivo": reasons, "not_sent_proved": True},
                                          event=("state", {"state": "BLOCKED", "motivo": reasons}))
        return {"ckey": ckey, "state": self.s.contact(mid, ckey)["state"], "reasons": reasons, "sent": False}
    def dispatch(self, plan, ckey):
        self.flags.require("matrix")                       # flag desligada = nada e liberado (rollback)
        mid = plan["mission_id"]
        m = self.s.mission(mid)
        c0 = self.s.contact(mid, ckey)
        if not c0 or not m or m["state"] in TERMINAL or c0["state"] in TERMINAL:
            raise Blocked("missao/contato encerrado", "EF_TERMINAL")
        MS.ensure_can_open(self.s, mid)                    # portao de persistencia (C01) imposto no despacho
        if c0["state"] != "APPROVED":                      # ja despachado, bloqueado ou nao aprovado: nunca segundo envio
            raise Blocked("contato nao esta em APPROVED (%s)" % c0["state"], "EF_JA_DESPACHADO")
        # PORTAO 1 + reserva do contato + acao unica: UMA transacao (linearizacao da abertura)
        reasons, adulterado, rota, final, akey, man = [], False, False, None, None, {}
        with self.s.tx():
            reasons = self.gate.opening(plan, ckey, {"APPROVED"})
            c = self.s.contact(mid, ckey)
            man = c["data"].get("manifest") or {}
            if reasons and any(x.startswith("estado_inesperado") for x in reasons):
                final = "dup"                                    # outro executor ja reservou/suspendeu: nunca segundo envio
            elif reasons:
                if c["state"] == "APPROVED":
                    self._set(mid, ckey, "BLOCKED", motivo=reasons)
                adulterado = any(x in reasons for x in ("plano_divergente", "tarefa_do_plano_diverge_da_missao", "rota_divergente", "rota_nao_individual"))
                rota = "rota_divergente" in reasons and "plano_divergente" not in reasons
                final = {"ckey": ckey, "state": self.s.contact(mid, ckey)["state"], "reasons": reasons}
            else:
                akey = digest(["open", mid, ckey, man["manifest_id"]])
                if not self.s.action_begin(akey, mid, ckey, "opening"):
                    final = "dup"
                else:
                    hkey = digest([mid, man["task_rev"], man["route"], man["manifest_id"]])
                    try:
                        self.s.update_contact(mid, ckey, c["version"], state="OPENING_RESERVED",
                                              data={**c["data"], "handoff": {"key": hkey, "status": "prepared", "opening_ids": []}, "action_key": akey},
                                              event=("state", {"state": "OPENING_RESERVED", "manifest_id": man["manifest_id"], "approval_id": man["approval_id"]}))
                    except Conflict:
                        final = "conc"
        if final == "dup":
            raise Blocked("abertura ja admitida para este manifesto", "EF_JA_DESPACHADO")
        if final == "conc":
            raise Blocked("despacho concorrente no mesmo contato", "EF_CONCORRENTE")
        if reasons:
            if adulterado and rota:
                raise Blocked("rota do manifesto diverge da rota do contato", "EF_ROTA_DIVERGENTE")
            if adulterado:
                raise Blocked("plano/manifesto divergente do aprovado: %s" % ",".join(reasons), "EF_PLANO_ADULTERADO")
            return final
        self.s.faults.hit("after_handoff_prepare")
        # 2) consome previa individual + reserva (R1); a tentativa e persistida (CAS verificado) ANTES de claim/envio
        try:
            self.r1.consume_preview(man["route"], man["task_id"], man["parts"], man["approval_id"])
            cid = self.r1.reserve(man["task_id"], man["route"], man["parts"], man["approval_id"])
        except EFError as e:
            self._set(mid, ckey, "BLOCKED", motivo=e.code)
            self.s.action_set(akey, "ABORTED")
            return {"ckey": ckey, "state": self.s.contact(mid, ckey)["state"], "reasons": [e.code]}
        if not self._set(mid, ckey, "OPENING_RESERVED", attempt=cid, reserved_at=self.clock()):
            return self._abort(mid, ckey, cid, ["suspenso_antes_da_reserva"], akey)   # A01: nada sai
        self.s.faults.hit("after_reserve")
        if self.r1.claim(cid, man["task_id"], man["route"], man["parts"]) != "OK":
            self._set(mid, ckey, "UNKNOWN", motivo="claim_invalido")
            self.s.action_set(akey, "UNKNOWN", cid)
            return {"ckey": ckey, "state": "UNKNOWN"}
        # PORTAO 2 (admissao final): revalida TUDO no instante anterior ao envio; versao do contato = a que este executor gravou
        with self.s.tx():
            cur = self.s.contact(mid, ckey)
            reasons = self.gate.opening(plan, ckey, {"OPENING_RESERVED"}, attempt=cid, version=cur["version"] if self._mine(cur, cid) else -1)
            if reasons:
                pass
            else:
                self.s.update_contact(mid, ckey, cur["version"], data={**cur["data"], "send_admitted": True},
                                      event=("send_admitted", {"attempt": cid, "version": cur["version"] + 1}))
                self.s.action_set(akey, "SENT", cid)
        if reasons:
            return self._abort(mid, ckey, cid, reasons, akey)
        # 3) envio unico
        try:
            res = self.t.send(man["route"], man["parts"], correlation=cid)
        except Exception:
            self._set(mid, ckey, "UNKNOWN", motivo="transporte_incerto")   # sem retry cego
            self.s.action_set(akey, "UNKNOWN", cid)
            return {"ckey": ckey, "state": "UNKNOWN"}
        self.s.faults.hit("after_send")
        return self._after_send(mid, ckey, cid, res)
    def _mine(self, c, cid):
        """Contato ainda guarda a MINHA tentativa e nenhuma suspensao entrou depois (suspensao troca o estado; revisao troca a aprovacao)."""
        return c["state"] == "OPENING_RESERVED" and c["data"].get("attempt") == cid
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
        """Nunca chama o transporte. Decide so por evidencia R1 (ledger + coletor). So age em estados de abertura."""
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
            if self._set(mid, ckey, "FOLLOWUP_READY", r1_state=st):
                ak = c["data"].get("action_key")
                if ak:
                    self.s.action_set(ak, "RECONCILED", cid)
                self.s.event(mid, ckey, "opening_reconciled", r1_state=st, attempt=cid)
                return {"ckey": ckey, "state": "FOLLOWUP_READY", "r1": st}
            return {"ckey": ckey, "state": self.s.contact(mid, ckey)["state"]}
        if st.startswith("DIVERGENCIA_"):
            self._set(mid, ckey, "PARTIAL", r1_state=st)
            return {"ckey": ckey, "state": "PARTIAL", "r1": st}
        if st in ("PENDENTE_TRANSPORTE", "PENDENTE_IDS"):
            self._set(mid, ckey, "UNKNOWN", r1_state=st)      # crash entre reserva e IDs: revisao humana, sem reenvio
            return {"ckey": ckey, "state": "UNKNOWN", "r1": st}
        self._set(mid, ckey, "OPENING_RECONCILE", r1_state=st)
        return {"ckey": ckey, "state": "OPENING_RECONCILE", "r1": st}
