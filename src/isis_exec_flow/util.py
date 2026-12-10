import hashlib, json, re

def sha(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()

def digest(obj):
    return sha(json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")))

def route_canonical(dest):
    """Mesma regra do R1 (isis_r1_integridade_v1.route_canonical)."""
    d = str(dest or "").strip().lstrip("+")
    return d + "@s.whatsapp.net" if re.fullmatch(r"55\d{10,11}", d) else d

ROUTE_RE = re.compile(r"(?:55\d{10,11}@s\.whatsapp\.net|\d+@lid|[\d-]+@g\.us)")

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
