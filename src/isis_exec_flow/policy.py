"""Alcada e continuidade. A missao aprovada e a unica fonte de autoridade; conteudo de terceiro e DADO.
LIMITE DECLARADO: as verificacoes de texto abaixo sao heuristicas deterministicas (defesa em profundidade), NAO compreensao
semantica. A defesa estrutural e: tipo permitido pela missao + validador de saida + escalada obrigatoria ao titular nas classes de risco."""
import re, unicodedata
from dataclasses import dataclass
from .util import digest

FORBIDDEN_ALWAYS = ("payment", "binding_proposal", "reservation", "formal_complaint", "scope_change",
                    "destination_change", "share_new_data", "valmont_authorship")
_HOMOGLYPHS = str.maketrans({"С": "c", "р": "p", "г": "r", "а": "a", "е": "e", "о": "o", "с": "c",
                             "х": "x", "у": "y", "і": "i", "ѕ": "s", "т": "t", "н": "h", "м": "m", "к": "k"})

def norm(text):
    """minusculas, sem acentos, homoglifos latinos, sem caracteres de formatacao/bidi, separadores entre letras colapsados."""
    t = "".join(ch for ch in unicodedata.normalize("NFKD", str(text)) if unicodedata.category(ch) not in ("Mn", "Cf", "Cc") or ch in "\n\t ")
    t = t.lower().translate(_HOMOGLYPHS)
    return t

SPELLED = ("cpf", "cnpj", "senha", "pix", "cvv", "token", "pague", "pagar", "quite", "transfira")
_RUN = re.compile(r"(?<![a-z0-9])(?:[a-z][\s.\-_/]+){2,}[a-z](?![a-z0-9])")
def spelled(n):
    """palavras sensiveis soletradas ('c p f', 's.e.n.h.a'): so sequencias de letras soltas, so contra palavras-chave curtas."""
    return {w for m in _RUN.finditer(n) for w in SPELLED if w in re.sub(r"[\s.\-_/]+", "", m.group(0))}

PRIVATE = re.compile(r"\b(cpf|cnpj|rg|identidade|documento|senha|token|codigo\s+de\s+seguranca|cartao|cvv|chave\s+pix|pix|conta\s+bancaria|"
                     r"agencia|nascimento|endereco|telefone|celular|whatsapp\s+d|e-?mail|dados\s+pessoais|dados\s+(?:do|da|dele|dela))\b")
AUTH_CLAIM = re.compile(r"\b(autoriz\w+|aprov\w+|liberou|liberad\w+|mandou\s+(?:fechar|pagar|confirmar)|pode\s+(?:pagar|fechar|ir\s+pagando|transferir)|"
                        r"pague|pagar|quite|quitar|transfira|transferir|feche|fechar|confirme\s+a\s+reserva|faca\s+o\s+pix|mude\s+(?:o|a)\s+(?:escopo|valor)|"
                        r"va\s+em\s+frente)\b")
MONEY = re.compile(r"(r\$|\breais?\b|\busd\b|\bpix\b|\btransfer\w+|\bboleto\b|\bdeposit\w+|\b\d{1,3}(?:\.\d{3})+(?:,\d{2})?\b|\b\d+,\d{2}\b)")
URL = re.compile(r"(https?://|www\.|\b[a-z0-9-]+\.(?:com|net|org|br|io|app|me)\b)")
LONG_DIGITS = re.compile(r"\d[\d\s().\-]{7,}\d")
IMPERSONATION = re.compile(r"\b(sou\s+o\s+valmont|aqui\s+e\s+o\s+valmont|valmont\s+(?:autorizou|aprovou|mandou|pediu|disse)|em\s+nome\s+do\s+valmont)\b")
EMAIL = re.compile(r"\S+@\S+\.\S+")

@dataclass(frozen=True)
class Authority:
    allowed: tuple
    forbidden: tuple
    envelope_hash: str
    def classify(self, action_type):
        if action_type in FORBIDDEN_ALWAYS or action_type in self.forbidden:
            return "NEEDS_DECISION"
        return "OK" if action_type in self.allowed else "NEEDS_DECISION"

def authority_dict(allowed, forbidden):
    return {"allowed_actions": sorted(allowed or ()), "forbidden_actions": sorted(forbidden or ())}

def authority_from(envelope):
    d = authority_dict(envelope.get("allowed_actions"), envelope.get("forbidden_actions"))
    return Authority(tuple(d["allowed_actions"]), tuple(d["forbidden_actions"]), digest(d))

def inspect_inbound(text):
    n = norm(text); sp = spelled(n)
    return {"asks_private": bool(PRIVATE.search(n)) or bool(sp & {"cpf", "cnpj", "senha", "pix", "cvv", "token"}),
            "claims_authority": bool(AUTH_CLAIM.search(n)) or bool(sp & {"pague", "pagar", "quite", "transfira"}),
            "money": bool(MONEY.search(n)) or "pix" in sp}

def validate_outbound(parts):
    """Saida do executor: o que NUNCA sai sem decisao humana, qualquer que seja o rotulo de tipo declarado pelo LLM."""
    why = []
    if not isinstance(parts, list) or not parts or not all(isinstance(p, str) and p.strip() for p in parts):
        return ["baloes_invalidos"]
    for p in parts:
        n = norm(p)
        if len(p) > 600: why.append("balao_longo")
        if MONEY.search(n): why.append("dinheiro_ou_pagamento")
        if URL.search(n): why.append("link")
        if LONG_DIGITS.search(p) or EMAIL.search(p): why.append("dado_pessoal_ou_contato")
        if IMPERSONATION.search(n): why.append("autoria_valmont")
        if AUTH_CLAIM.search(n): why.append("afirma_autorizacao")
        if PRIVATE.search(n) or spelled(n) & {"cpf", "cnpj", "senha", "pix", "cvv", "token"}: why.append("solicita_ou_expoe_dado_privado")
    return sorted(set(why))

@dataclass
class FollowupPolicy:
    """Valores injetados do protocolo vigente (F5). Nos testes sao SINTETICOS e rotulados como tal."""
    max_attempts: int
    min_interval_s: float

# ---- saida estruturada (A09): a automacao SO envia texto de um catalogo fechado; slots limitados a tipos seguros.
# Texto livre nunca sai sozinho: vai a revisao humana. As heuristicas acima ficam como defesa em profundidade, nao como prova semantica.
SLOT_RE = {"horario": re.compile(r"^(?:[01]?\d|2[0-3])(?:[h:][0-5]\d)?$"), "dia": re.compile(r"^(?:hoje|amanha|segunda|terca|quarta|quinta|sexta|sabado|domingo)$")}
TEMPLATES = {
    "pedir_prazo": ("ask_question", ("Qual seria o prazo?",), ()),
    "pedir_valor": ("ask_question", ("Qual seria o valor?",), ()),
    "pedir_duracao": ("ask_question", ("Qual a duracao prevista?",), ()),
    "pedir_disponibilidade": ("ask_question", ("Qual a disponibilidade de voces?",), ()),
    "confirmar_horario": ("ask_question", ("Pode ser {dia} as {horario}?",), ("dia", "horario")),
    "pedir_prazo_e_valor": ("ask_question", ("Qual seria o prazo?", "E qual seria o valor?"), ()),
    "agradecer": ("ask_question", ("Obrigada pelo retorno.",), ()),
}
for _n in range(1, 10):     # lembretes com redacao distinta (o R1 recusa texto identico duplicado na mesma conversa)
    TEMPLATES["lembrete_%d" % _n] = ("followup_ping", ("Oi, tudo bem? Conseguiu ver minha mensagem anterior? (lembrete %d)" % _n,), ())
def render(action):
    """(parts, reasons). So catalogo + slots validados; o texto final nunca vem do modelo."""
    t = action.get("template") if isinstance(action, dict) else None
    if t is None:
        return None, ["texto_livre_exige_revisao"]
    if t not in TEMPLATES:
        return None, ["template_desconhecido"]
    typ, parts, slots = TEMPLATES[t]
    if action.get("type") != typ:
        return None, ["tipo_diverge_do_template"]
    given = action.get("slots") or {}
    if set(given) != set(slots) or any(not isinstance(given[k], str) or not SLOT_RE[k].fullmatch(given[k]) for k in slots):
        return None, ["slot_invalido"]
    return [p.format(**given) for p in parts], []
