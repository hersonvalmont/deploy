"""Canal de aprovacao autenticado com ASSINATURA ASSIMETRICA (Ed25519). A chave PRIVADA fica so no canal autenticado (UI/painel do titular);
o agente e a biblioteca guardam apenas a chave PUBLICA: nenhum segredo no agente, impossivel forjar aprovacao (spec F4/parecer)."""
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives import serialization
from cryptography.exceptions import InvalidSignature

def canonical(auth):
    return "|".join(str(auth.get(k, "")) for k in ("actor", "channel", "nonce", "plan_hash")).encode()

class ChannelSigner:
    """Vive SO no canal autenticado. Em staging e gerada em memoria para teste; nunca persistida no repositorio."""
    def __init__(self):
        self._k = Ed25519PrivateKey.generate()
    def public_pem(self):
        return self._k.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    def sign(self, auth):
        return self._k.sign(canonical(auth)).hex()

def verifier_from_pem(pem):
    pub = serialization.load_pem_public_key(pem)
    assert isinstance(pub, Ed25519PublicKey)
    def verify(auth):
        try:
            pub.verify(bytes.fromhex(str(auth.get("sig", ""))), canonical(auth)); return True
        except (InvalidSignature, ValueError):
            return False
    return verify
