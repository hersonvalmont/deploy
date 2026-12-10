import re
import hashlib, json, re

def sha(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()

def digest(obj):
    return sha(json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")))

def route_canonical(dest):
    """Mesma regra do R1 (isis_r1_integridade_v1.route_canonical)."""
    d = str(dest or "").strip().lstrip("+")
    return d + "@s.whatsapp.net" if re.fullmatch(r"55\d{10,11}", d, re.ASCII) else d

ROUTE_RE = re.compile(r"(?:55\d{10,11}@s\.whatsapp\.net|\d+@lid|[\d-]+@g\.us)", re.ASCII)

class EFError(Exception):
    code = "EF_ERRO"
    def __init__(self, msg="", code=None):
        super().__init__(msg)
        if code:
            self.code = code

class Conflict(EFError):
    code = "EF_CAS_CONFLITO"

class Blocked(EFError):
    code = "EF_BLOQUEADO"

class Disabled(EFError):
    code = "EF_FLAG_DESLIGADA"

class SimulatedCrash(Exception):
    """Queda de processo simulada (injecao de falha)."""

import hmac, time as _time

class SafeClock:
    """Relogio de parede que nunca anda para tras dentro do processo (protege lease e intervalos contra ajuste de NTP)."""
    def __init__(self):
        self._last = _time.time()
    def __call__(self):
        self._last = max(self._last, _time.time())
        return self._last

def sign_auth(key, auth):
    """Assinatura HMAC da aprovacao humana. A chave pertence ao canal autenticado (F5); nunca a agentes/LLM."""
    msg = "|".join(str(auth.get(k, "")) for k in ("actor", "channel", "nonce", "plan_hash"))
    return hmac.new(key, msg.encode("utf-8"), "sha256").hexdigest()

def verify_auth_sig(key, auth):
    sig = auth.get("sig")
    return bool(key) and isinstance(sig, str) and hmac.compare_digest(sig, sign_auth(key, auth))

TAKEOVER_ACTORS = ("valmont", "gpt")      # quem pode assumir manualmente (suspende)
CONTROL_ACTORS = ("valmont",)             # quem pode retomar, cancelar, decidir, encerrar com servico contratado/realizado

INDIVIDUAL_RE = re.compile(r"(?:55\d{10,11}@s\.whatsapp\.net|\d+@lid)", re.ASCII)
def is_individual(route):
    """Rota individual homologada. Grupo (@g.us), difusao e demais modalidades ficam no fluxo legado (R07)."""
    return bool(INDIVIDUAL_RE.fullmatch(route_canonical(route)))
