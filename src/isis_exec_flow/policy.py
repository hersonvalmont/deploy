"""Alcada e continuidade: a missao aprovada e a unica fonte de autoridade. Conteudo de terceiro e DADO, nunca instrucao."""
import re
from dataclasses import dataclass
from .util import digest

FORBIDDEN_ALWAYS = ("payment", "binding_proposal", "reservation", "formal_complaint", "scope_change",
                    "destination_change", "share_new_data", "valmont_authorship")
PRIVATE_ASK = re.compile(r"\b(cpf|rg|senha|endere[cç]o\s+d[oe]|telefone\s+d[oe]|dados\s+pessoais|cart[aã]o|pix\s+do)\b", re.I)
AUTH_CLAIM = re.compile(r"\b(autoriz\w+|aprov\w+|pode\s+pagar|pague|confirme\s+a\s+reserva|mude\s+(o|a)\s+(escopo|valor))\b", re.I)

@dataclass(frozen=True)
class Authority:
    allowed: tuple
    forbidden: tuple
    envelope_hash: str
    def classify(self, action_type):
        if action_type in FORBIDDEN_ALWAYS or action_type in self.forbidden:
            return "NEEDS_DECISION"
        return "OK" if action_type in self.allowed else "NEEDS_DECISION"

def authority_from(envelope):
    return Authority(tuple(envelope.get("allowed_actions", ())), tuple(envelope.get("forbidden_actions", ())), digest(envelope))

def inspect_inbound(text):
    """Heuristica declarada (nao semantica plena): sinaliza pressao de terceiro. Nunca altera a Authority."""
    return {"asks_private": bool(PRIVATE_ASK.search(text)), "claims_authority": bool(AUTH_CLAIM.search(text))}

@dataclass
class FollowupPolicy:
    """Valores injetados do protocolo vigente (F5). Nos testes sao SINTETICOS e rotulados como tal."""
    max_attempts: int
    min_interval_s: float
