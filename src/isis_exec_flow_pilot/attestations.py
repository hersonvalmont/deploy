"""Atestacoes AUTENTICAS de que um processador respeita o registro de exclusividade.
Cada atestacao e assinada (Ed25519, chave publica no diretorio do escopo, privada com a governanca/operacao, nunca com o agente) e VINCULADA ao
codigo: cita o sha256 do arquivo do processador (copia com o gancho). Mudou o codigo, a atestacao deixa de valer. Texto livre de evidencia
sozinho nao prova nada. Validade e protocolo sao conferidos; qualquer erro = nao atestado."""
import hashlib, json
from pathlib import Path
from .consent import canonical

PROTOCOL = "exclusivity-gate/1"

class AttestationSigner:
    """Staging/testes. Em producao a chave privada fica fora do agente."""
    def __init__(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        self._k = Ed25519PrivateKey.generate()
    def public_pem(self):
        from cryptography.hazmat.primitives import serialization
        return self._k.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    def attest(self, processor, code_sha256, valid_until, evidence_ref):
        payload = {"processor": processor, "honors_registry": True, "protocol": PROTOCOL, "code_sha256": code_sha256, "valid_until": valid_until, "evidence_ref": evidence_ref}
        return {"payload": payload, "sig": self._k.sign(canonical(payload)).hex()}

def file_sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def verify_attestations(att_path, pub_pem_path, code_hashes, until_epoch, now):
    """-> {processor: {"honors_registry": True, "evidence": ref}} so para as que passaram em TODAS as conferencias.
    code_hashes = sha256 do que o servico EXECUTA de fato (executed.effective_hashes), nao de um caminho declarado."""
    out = {}
    try:
        from cryptography.hazmat.primitives import serialization
        from cryptography.exceptions import InvalidSignature
        pub = serialization.load_pem_public_key(Path(pub_pem_path).read_bytes())
        items = json.loads(Path(att_path).read_text())
        for it in items if isinstance(items, list) else []:
            try:
                p, sig = it["payload"], it["sig"]
                pub.verify(bytes.fromhex(sig), canonical(p))
                name = p["processor"]
                h = (code_hashes or {}).get(name)
                if p.get("honors_registry") is not True or p.get("protocol") != PROTOCOL or not str(p.get("evidence_ref") or "").strip() or not h:
                    continue
                if not isinstance(p.get("valid_until"), (int, float)) or p["valid_until"] < max(now, until_epoch):
                    continue
                if p.get("code_sha256") != h:
                    continue
                out[name] = {"honors_registry": True, "evidence": p["evidence_ref"]}
            except (InvalidSignature, ValueError, KeyError, TypeError, OSError):
                continue
    except Exception:
        return {}
    return out
