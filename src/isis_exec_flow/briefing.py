"""Briefing Consultivo Adaptativo V2.1: regras deterministicas (orcamento de perguntas, lacunas relevantes,
revisao versionada, prioridade P0..P3). O julgamento semantico (complexidade/risco) vem do GPT/Claude como ENTRADA;
este modulo garante o contrato, nao interpreta linguagem natural."""
from dataclasses import dataclass, field
from .util import digest

DIMS = ("objetivo", "investigacao_previa", "preferencias_restricoes", "riscos_oportunidades",
        "autonomia", "plano_b", "criterio_conclusao", "prioridade")
ISIS_DECIDE = "ISIS_DECIDE"
# dimensoes relevantes por complexidade (investigacao_previa e tarefa da assessora, nunca pergunta ao titular)
RELEVANT = {
    "casual": (),
    "simples": ("objetivo",),
    "moderada": ("objetivo", "preferencias_restricoes", "criterio_conclusao", "autonomia"),
    "complexa": ("objetivo", "preferencias_restricoes", "riscos_oportunidades", "autonomia", "plano_b", "criterio_conclusao", "prioridade"),
}
CAP = {"casual": 0, "simples": 1, "moderada": 3, "complexa": 5}
PRIORITY_MAP = {"P0": "urgente", "P1": "alta", "P2": "normal", "P3": "baixa"}  # legado; P0..P3 literais ja existem no Control
PRIORITY_LABEL = {"P0": "imediato", "P1": "hoje", "P2": "normal", "P3": "flexivel"}
MATERIAL = ("objetivo", "escopo", "destinatarios", "alcada", "orcamento", "restricoes", "autoria", "midia", "acoes_permitidas", "acoes_proibidas",
            "prazo", "prioridade", "criterio_conclusao", "followup_enabled")

@dataclass
class Assessment:
    complexity: str
    needs_task: bool
    research: list
    gaps: list
    questions: list
    assumptions: list
    deep_followup_allowed: bool = False
    warnings: list = field(default_factory=list)
    deferred: list = field(default_factory=list)
    reclassified: str = None
    @property
    def n_questions(self):
        return len(self.questions)

JUNK = {"", "n/a", "na", "-", "--", "?", "??", "nao sei", "tbd", "a definir", "null", "none", "nada"}
ORDER = ("casual", "simples", "moderada", "complexa")

def _empty(v):
    if v is None or v is False or v == 0:
        return True
    if isinstance(v, str):
        import unicodedata
        t = "".join(c for c in unicodedata.normalize("NFKD", v.strip().lower()) if not unicodedata.combining(c))
        return t in JUNK
    if isinstance(v, (list, tuple, dict, set)):
        return len(v) == 0
    return False

def _is_decide(v):
    return isinstance(v, str) and v.strip().upper() == ISIS_DECIDE

def assess(req):
    """req: complexity(casual|simples|moderada|complexa), risk(bool), provided{dim:valor}, inferred{dim:(valor,fonte)},
    already_answered[dim], recipients_resolved(bool), indispensable[dim] (aprofundamento de risco elevado)."""
    from .util import EFError
    if not isinstance(req, dict) or not isinstance(req.get("provided") or {}, dict) or not isinstance(req.get("inferred") or {}, dict):
        raise EFError("entrada do briefing invalida (provided/inferred devem ser objetos)", "EF_BRIEFING_ENTRADA")
    cx = req.get("complexity", "simples")
    if cx not in RELEVANT:
        raise EFError("complexidade invalida", "EF_BRIEFING_ENTRADA")
    warnings, reclass = [], None
    if req.get("risk") and ORDER.index(cx) < ORDER.index("moderada"):
        cx, reclass = "moderada", "risco elevado nao pode ser casual/simples"      # salvaguarda risco x complexidade
    if cx == "casual":
        return Assessment(cx, False, [], [], [], [], False, warnings, [], reclass)
    provided = dict(req.get("provided") or {})
    inferred = {}
    for k, v in (req.get("inferred") or {}).items():
        if isinstance(v, (tuple, list)) and len(v) == 2 and not _empty(v[0]):
            inferred[k] = (v[0], v[1])
        else:
            warnings.append("inferido '%s' ignorado: formato invalido" % k)
    answered = set(req.get("already_answered") or ())
    research = []
    if not req.get("recipients_resolved", True):
        research.append("resolver destinatario (Pessoas/WhatsApp/Control)")
    if _empty(provided.get("investigacao_previa")):
        research.append("historico, duplicidade e restricoes do destinatario")
    prio = provided.get("prioridade")
    if not _empty(prio) and not _is_decide(prio) and str(prio).strip().upper() not in PRIORITY_MAP:
        warnings.append("prioridade '%s' invalida: tratada como lacuna" % prio); provided.pop("prioridade")
    gaps, assumptions = [], []
    for d in RELEVANT[cx]:
        v = provided.get(d)
        if _is_decide(v):
            assumptions.append((d, "Isis decide dentro das alcadas"))
        elif not _empty(v) or d in answered:
            continue
        elif d in inferred:
            assumptions.append((d, "inferido de %s: %s" % (inferred[d][1], inferred[d][0])))
        else:
            gaps.append(d)
    if "prioridade" in gaps and (not _empty(provided.get("prazo")) or not _empty(provided.get("deadline"))):
        gaps.remove("prioridade")  # prazo informado define prioridade; nao perguntar de novo
    cap = CAP[cx]
    deep = bool(req.get("risk"))
    questions = gaps[:cap]
    if deep:
        extra = []
        for d in (req.get("indispensable") or ()):
            if d not in DIMS:
                warnings.append("indispensavel '%s' desconhecido" % d)
            elif d in gaps and d not in questions:
                extra.append(d)
        questions = questions + extra
    deferred = [d for d in gaps if d not in questions]                 # alem do teto: decisao explicita da Isis, registrada
    for d in deferred:
        assumptions.append((d, "Isis decide dentro das alcadas (nao perguntado: teto de perguntas)"))
    return Assessment(cx, cx != "simples" or bool(req.get("persistent")), research, gaps, questions, assumptions, deep, warnings, deferred, reclass)

@dataclass
class Briefing:
    mission_key: str
    fields: dict
    revision: int = 1
    history: list = field(default_factory=list)
    @property
    def basis_hash(self):
        d = {k: self.fields.get(k) for k in MATERIAL}
        try:
            from .mission import normalize_deadline
            d["prazo"] = normalize_deadline(d.get("prazo"))[1]          # mesmo instante = mesmo hash (sem reaprovacao desnecessaria)
        except Exception:
            pass
        return digest(d)
    @property
    def hash(self):
        return digest({"rev": self.revision, "f": self.fields})
    def revise(self, **changes):
        nb = Briefing(self.mission_key, {**self.fields, **changes}, self.revision + 1,
                      self.history + [{"rev": self.revision, "hash": self.hash, "basis": self.basis_hash}])
        nb.material_change = nb.basis_hash != self.basis_hash
        return nb

def control_priority(p, known_values):
    """Mapeia P0..P3 sem alterar esquema: usa o literal se o Control ja o conhece; senao o valor legado."""
    p = str(p).strip().upper()
    if p == ISIS_DECIDE:
        p = "P2"
    if p not in PRIORITY_MAP:
        raise ValueError("prioridade invalida")
    return p if p in known_values else PRIORITY_MAP[p]

def priority_grants():
    """Urgencia nao autoriza gasto, horario proibido nem violacao de trava."""
    return {"gasto": False, "horario_proibido": False, "violar_trava": False}
