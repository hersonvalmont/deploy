"""Portao UNICO de admissao, linearizavel e de falha fechada. Roda dentro de UMA transacao IMMEDIATE (reentrante) imediatamente
antes de qualquer efeito externo (abertura e continuidade). Ordem entre portao e revogacao e decidida pelo commit do SQLite:
revogacao (cancelar, suspender, revisar briefing, desligar flag) COMMITADA antes do portao bloqueia o envio; depois do commit do
portao, o envio e considerado admitido e a revogacao so e registrada (LIMITE RESIDUAL: nao ha como recolher mensagem ja admitida)."""
from .util import Disabled, route_canonical, is_individual
from .store import TERMINAL
from . import matrix as MX, policy as P

SUSPENDED = ("AMBIGUOUS", "MANUAL_HOLD", "NEEDS_DECISION", "BLOCKED", "PARTIAL", "UNKNOWN", "FOLLOWUP_RECONCILE")

class Gate:
    def __init__(self, store, flags, guards, clock, task_view):
        self.s, self.flags, self.g, self.clock, self.task_view = store, flags, guards, clock, task_view
    def _flag(self, name):
        try:
            self.flags.require(name); return None
        except Disabled:
            return "flag_%s_desligada" % name
        except Exception:
            return "flag_%s_ilegivel" % name           # falha fechada
    def common(self, mid, ck, task_id_expected=None):
        """Revalida missao aprovada, autoridade selada, briefing, tarefa, prazo e travas COM O task_id REAL. Retorna lista de motivos."""
        r = []
        m, c = self.s.mission(mid), self.s.contact(mid, ck)
        if not m or not c:
            return ["missao_ou_contato_inexistente"]
        if m["state"] in TERMINAL or c["state"] in TERMINAL:
            return ["encerrado"]
        body, ap = m["body"], (m["body"].get("approved") or {})
        if not ap:
            r.append("sem_aprovacao_vigente")                    # revisao material limpa a aprovacao (A03)
        else:
            if P.authority_from(body.get("authority") or {}).envelope_hash != ap.get("authority_hash"):
                r.append("autoridade_diverge_do_aprovado")
            tv = self.task_view()
            if tv["basis_hash"] != ap.get("basis_hash") or body.get("basis_hash") != ap.get("basis_hash"):
                r.append("briefing_alterado")
            if tv["task_rev"] != ap.get("task_rev"):
                r.append("tarefa_revisada")
            if self.clock() > ap.get("expires", 0) and c["state"] == "APPROVED":
                r.append("aprovacao_expirada")                   # validade da APROVACAO (so afeta a abertura)
        dl = body.get("deadline_epoch")
        if dl is not None and self.clock() > dl:
            r.append("prazo_da_missao_vencido")                  # prazo da MISSAO: independente da validade da aprovacao (A12)
        if task_id_expected is not None and task_id_expected != m["task_id"]:
            r.append("tarefa_diverge_da_missao")
        if not is_individual(c["route"]):
            r.append("rota_nao_individual")
        r += list(self.g.check(c["route"], ck, m["task_id"]))    # task_id REAL (A08)
        if self.s.routes_in_other_missions(c["route"], mid) and not self.task_view().get("ambiguity_resolved"):
            r.append("contato_em_duas_tarefas")
        return sorted(set(r))
    def opening(self, plan, ck, expect, attempt=None, version=None):
        """Abertura. expect = estados aceitos do contato; version = versao exata que ESTE executor gravou por ultimo (pre-envio)."""
        r = []
        f = self._flag("matrix")
        if f:
            return [f]
        mid = plan["mission_id"]
        m, c = self.s.mission(mid), self.s.contact(mid, ck)
        if not m or not c:
            return ["missao_ou_contato_inexistente"]
        if c["state"] not in expect:
            return ["estado_inesperado:%s" % c["state"]]
        if version is not None and c["version"] != version:
            return ["contato_alterado_apos_reserva"]            # qualquer suspensao/cancelamento/revisao posterior muda a versao
        man = c["data"].get("manifest")
        stored = next((x for x in plan["manifests"] if x["ckey"] == ck), None)
        ap = m["body"].get("approved") or {}
        if plan["mission_id"] != mid or not man or stored != man or man["ckey"] != ck or not MX.plan_integrity(plan) \
           or c["data"].get("plan_hash") != plan["hash"] or (ap and ap.get("plan_hash") != plan["hash"]):
            r.append("plano_divergente")
        if not (plan.get("task_id") == man.get("task_id") == m["task_id"]) if man else True:
            r.append("tarefa_do_plano_diverge_da_missao")        # A10
        if man and route_canonical(c["route"]) != man["route"]:
            r.append("rota_divergente")
        tv = self.task_view()
        if tv["basis_hash"] != plan["basis_hash"]:
            r.append("briefing_alterado")
        if tv["task_rev"] != plan["task_rev"]:
            r.append("tarefa_revisada")
        if self.clock() > plan["expires"] and c["state"] == "APPROVED":
            r.append("aprovacao_expirada")
        if attempt is not None and c["data"].get("attempt") != attempt:
            r.append("tentativa_diverge")
        return sorted(set(r + self.common(mid, ck, man.get("task_id") if man else None)))
    def followup(self, mid, ck, owner, fence, action_key):
        """Continuidade: flag, lease/fence, estado, aprovacao/autoridade vigentes, travas, acao unica e nada pendente a reconciliar."""
        f = self._flag("handoff")
        if f:
            return [f]
        c = self.s.contact(mid, ck)
        if not c:
            return ["inexistente"]
        r = []
        if c["state"] not in ("FOLLOWUP_ACTIVE", "WAITING"):
            r.append("estado_inesperado:%s" % c["state"])
        if c["lease_owner"] != owner or c["fence"] != fence or (c["lease_exp"] or 0) < self.clock():
            r.append("fencing_invalido_ou_lease_expirado")
        m = self.s.mission(mid)
        if m and not m["body"].get("followup_enabled", True):
            r.append("continuidade_desabilitada")
        others = [k for k in self.s.actions_open(mid, ck, 'followup') if k != action_key]
        if others:
            r.append("acao_em_voo_ou_nao_reconciliada")          # A04/A06: uma por vez e so depois de reconciliada
        return sorted(set(r + self.common(mid, ck)))
