"""Raiz de confianca FORA da VPS e fora do agente.

Premissa honesta: quem tem root na VPS pode alterar qualquer arquivo e qualquer verificador que rode nela. Portanto a confianca nao se apoia em
permissao de arquivo, e sim em uma ASSINATURA que o root da VPS nao consegue produzir: uma chave Ed25519 "raiz" gerada e guardada pelo Valmont fora da
VPS (a privada nunca entra aqui). O piloto so e admitido com um TOKEN DE ATIVACAO assinado por essa raiz que amarra:
  - o digest do escopo inteiro (rota, tarefa, janela, aliases, exclusividade, fixacao das chaves, hash das atestacoes e do consentimento),
  - o hash do codigo do piloto e do nucleo (arvore de arquivos),
  - a impressao digital da propria raiz e a validade.
Trocar chave, escopo, atestacoes, processadores ou o codigo invalida o token; o root da VPS nao mintira um token novo sem a privada. O que o root da VPS
AINDA pode: trocar a chave publica da raiz E o verificador local. Isso e DETECTAVEL por quem esta fora: `audit` roda a partir de um checkout limpo do
repositorio auditado, recebe a impressao digital da raiz por canal independente (Valmont no chat) e recalcula tudo. Tokens de FASE autorizam cada passo
da implantacao do mesmo modo (o kit recusa aplicar sem token valido para a fase e para o manifesto de artefatos)."""
import argparse, hashlib, json, os, sys, time
from pathlib import Path
from .consent import canonical

ROOT_PEM = "trust_root_public.pem"
ACTIVATION = "activation.json"
SKEW_S = 120

def fingerprint(pem_bytes):
    from cryptography.hazmat.primitives import serialization
    pub = serialization.load_pem_public_key(pem_bytes)
    return hashlib.sha256(pub.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)).hexdigest()

def _sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def tree_hash(*dirs):
    """hash da arvore de codigo (.py/.mjs/.js/.json/.sh), ordenado, sem __pycache__, sem links."""
    items = []
    for d in dirs:
        root = Path(d)
        for p in sorted(root.rglob("*")):
            if "__pycache__" in p.parts or not p.is_file() or p.suffix not in (".py", ".mjs", ".js", ".json", ".sh"):
                continue
            if p.is_symlink():
                raise OSError("link simbolico no codigo: %s" % p)
            items.append("%s/%s\0%s\n" % (root.name, p.relative_to(root).as_posix(), _sha(p)))
    return hashlib.sha256("".join(items).encode()).hexdigest()

def default_code_dirs():
    here = Path(__file__).resolve().parent
    return [here.parent / "isis_exec_flow", here]

def scope_digest(cfg, scope_dir):
    """Tudo que decide o que o piloto pode fazer, menos 'enabled' (desligar sempre pode) e o que muda a cada passo."""
    ex = dict(cfg.get("exclusividade") or {})
    att = ex.get("attestations")
    att_sha = _sha(att) if att and Path(att).exists() else None
    body = {"route": cfg.get("route"), "task_id": cfg.get("task_id"), "authorization_ref": cfg.get("authorization_ref"), "starts": cfg.get("starts_epoch"), "expires": cfg.get("expires_epoch"),
            "inbound_chats": sorted(cfg.get("inbound_chats") or []), "self_chats": sorted(cfg.get("self_chats") or []), "max_followups": cfg.get("max_followups"), "alcada": cfg.get("alcada"),
            "silence_s": cfg.get("silence_s"), "min_interval_s": cfg.get("min_interval_s"), "vetoed": sorted(cfg.get("vetoed_routes") or []),
            "exclusividade": {k: ex.get(k) for k in ("registry", "intake_state", "gateway_config", "fence_file", "processor_exec", "key_pins")}, "attestations_sha256": att_sha,
            "externo": (cfg.get("externo") or {}).get("consent")}
    return hashlib.sha256(canonical(body)).hexdigest()

class RootSigner:
    """Roda no computador do Valmont (ou no cofre dele), NUNCA na VPS."""
    def __init__(self, private_pem=None):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives import serialization
        self._k = serialization.load_pem_private_key(private_pem, None) if private_pem else Ed25519PrivateKey.generate()
    def private_pem(self):
        from cryptography.hazmat.primitives import serialization
        return self._k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    def public_pem(self):
        from cryptography.hazmat.primitives import serialization
        return self._k.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    def _sign(self, payload):
        payload = {**payload, "root_fingerprint": fingerprint(self.public_pem())}
        return {"payload": payload, "sig": self._k.sign(canonical(payload)).hex()}
    def activation(self, cfg, scope_dir, valid_until, code_dirs=None, operator="valmont"):
        return self._sign({"kind": "ativacao", "scope_digest": scope_digest(cfg, scope_dir), "code_sha256": tree_hash(*(code_dirs or default_code_dirs())),
                           "issued_epoch": time.time(), "valid_until": valid_until, "operator": operator, "ref": cfg.get("authorization_ref")})
    def phase(self, phase, manifest_sha256, valid_until, operator="valmont"):
        return self._sign({"kind": "fase", "phase": phase, "manifest_sha256": manifest_sha256, "issued_epoch": time.time(), "valid_until": valid_until, "operator": operator})

def _verify_sig(tok, pem_bytes):
    from cryptography.hazmat.primitives import serialization
    from cryptography.exceptions import InvalidSignature
    pub = serialization.load_pem_public_key(pem_bytes)
    try:
        pub.verify(bytes.fromhex(tok["sig"]), canonical(tok["payload"]))
    except (InvalidSignature, ValueError, KeyError, TypeError):
        return False
    return tok["payload"].get("root_fingerprint") == fingerprint(pem_bytes)

def verify_phase(tok, root_pem_bytes, phase, manifest_sha256, now):
    p = (tok or {}).get("payload") or {}
    try:
        if not _verify_sig(tok, root_pem_bytes):
            return ["token_de_fase_invalido"]
    except Exception:
        return ["token_de_fase_invalido"]
    r = []
    if p.get("kind") != "fase" or p.get("phase") != phase:
        r.append("token_de_outra_fase")
    if p.get("manifest_sha256") != manifest_sha256:
        r.append("manifesto_de_artefatos_diferente_do_autorizado")
    if not isinstance(p.get("valid_until"), (int, float)) or p["valid_until"] < now:
        r.append("token_de_fase_vencido")
    return r

def activation_reasons(scope_path, cfg, now, uids=None, code_dirs=None, expected_root_fingerprint=None):
    """Motivos de fechamento da admissao por falta de autorizacao assinada pela raiz. Vazio = autorizado."""
    from .trust import check_trusted_file
    d = Path(scope_path).parent; root, tokp = d / ROOT_PEM, d / ACTIVATION
    if not root.exists() or not tokp.exists():
        return ["raiz_de_confianca_ausente"]
    r = ["raiz_nao_confiavel:" + x for x in check_trusted_file(root, None, uids)] + ["ativacao_nao_confiavel:" + x for x in check_trusted_file(tokp, None, uids)]
    try:
        pem = root.read_bytes(); tok = json.loads(tokp.read_text()); p = tok["payload"]
        fpr = fingerprint(pem)
        if expected_root_fingerprint and fpr != expected_root_fingerprint:
            r.append("raiz_diferente_da_esperada")
        if not _verify_sig(tok, pem):
            return sorted(set(r + ["ativacao_com_assinatura_invalida"]))
        if p.get("kind") != "ativacao":
            r.append("token_nao_e_de_ativacao")
        if p.get("scope_digest") != scope_digest(cfg, d):
            r.append("escopo_alterado_apos_a_autorizacao")
        if p.get("code_sha256") != tree_hash(*(code_dirs or default_code_dirs())):
            r.append("codigo_diferente_do_autorizado")
        if not isinstance(p.get("valid_until"), (int, float)) or p["valid_until"] < now or p["valid_until"] < (cfg.get("expires_epoch") or 0):
            r.append("ativacao_vencida_ou_curta")
        if not isinstance(p.get("issued_epoch"), (int, float)) or p["issued_epoch"] > now + SKEW_S:
            r.append("ativacao_emitida_no_futuro")
        pins = (cfg.get("exclusividade") or {}).get("key_pins") or {}
        if not pins.get("attestation_public.pem"):
            r.append("fixacao_da_chave_de_atestacao_ausente")
        if cfg.get("externo") and not pins.get("governance_public.pem"):
            r.append("fixacao_da_chave_de_governanca_ausente")
    except Exception as e:
        r.append("erro_ao_verificar_ativacao:" + type(e).__name__)
    return sorted(set(r))

def main(argv=None):
    ap = argparse.ArgumentParser(prog="trustroot")
    sub = ap.add_subparsers(dest="cmd", required=True)
    k = sub.add_parser("keygen"); k.add_argument("--out-dir", required=True)
    f = sub.add_parser("fingerprint"); f.add_argument("pem")
    a_ = sub.add_parser("sign-activation"); a_.add_argument("--private", required=True); a_.add_argument("--scope", required=True); a_.add_argument("--valid-until", type=float, required=True); a_.add_argument("--out", required=True)
    p_ = sub.add_parser("sign-phase"); p_.add_argument("--private", required=True); p_.add_argument("--phase", required=True); p_.add_argument("--manifest-sha256", required=True); p_.add_argument("--valid-until", type=float, required=True); p_.add_argument("--out", required=True)
    au = sub.add_parser("audit"); au.add_argument("--scope", required=True); au.add_argument("--root-fingerprint", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "keygen":
        s = RootSigner(); d = Path(a.out_dir); d.mkdir(parents=True, exist_ok=True)
        (d / "trust_root_private.pem").write_bytes(s.private_pem()); os.chmod(d / "trust_root_private.pem", 0o600); (d / ROOT_PEM).write_bytes(s.public_pem())
        print(json.dumps({"root_fingerprint": fingerprint(s.public_pem()), "aviso": "guarde a privada FORA da VPS; envie so a publica e a impressao digital"})); return 0
    if a.cmd == "fingerprint":
        print(fingerprint(Path(a.pem).read_bytes())); return 0
    if a.cmd == "sign-activation":
        cfg = json.loads(Path(a.scope).read_text()); s = RootSigner(Path(a.private).read_bytes())
        Path(a.out).write_text(json.dumps(s.activation(cfg, Path(a.scope).parent, a.valid_until), sort_keys=True)); return 0
    if a.cmd == "sign-phase":
        Path(a.out).write_text(json.dumps(RootSigner(Path(a.private).read_bytes()).phase(a.phase, a.manifest_sha256, a.valid_until), sort_keys=True)); return 0
    if a.cmd == "audit":
        cfg = json.loads(Path(a.scope).read_text()); why = activation_reasons(a.scope, cfg, time.time(), expected_root_fingerprint=a.root_fingerprint)
        print(json.dumps({"ok": not why, "motivos": why, "code_sha256": tree_hash(*default_code_dirs()), "scope_digest": scope_digest(cfg, Path(a.scope).parent)}, indent=1)); return 0 if not why else 3

if __name__ == "__main__":
    sys.exit(main())
