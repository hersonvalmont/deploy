"""Politica FORMAL de piloto externo consentido (proposta para auditoria; staging).

Principio: este modulo NUNCA levanta nem contorna o bloqueio vigente de mensagens de teste a terceiros (ele continua na rota oficial/R1). Ele so
define quando um piloto externo seria ELEGIVEL, para que a governanca decida levantar o bloqueio por registro proprio. Sem todas as provas, o
veredito e fechado.

Provas exigidas (todas, verificaveis, nenhuma declarada pelo agente):
 1. Revisao de governanca: atestado ASSINADO (Ed25519, chave publica da governanca fora do alcance do agente) sobre
    {recipient, task_id, consent_sha, scope, valid_until, review_ref}. O agente nao assina.
 2. Prova de consentimento do destinatario no coletor (somente leitura): mensagem RECEBIDA do proprio destinatario (chat do escopo), id e
    horario conferidos, texto cujo hash bate com o consentimento registrado e recente (ate 24 h antes da abertura).
 3. Escopo fixo: janela <= 30 min, 1 abertura, no maximo 1 lembrete, sem gasto, so textos do catalogo; valido ate depois da janela.
 4. Destinatario especifico, individual, diferente do titular, fora da lista de vetos, sem missao ativa em outra tarefa (nao interferir nas
    demais tarefas dele).
Aprovacao R1 da previa continua obrigatoria e e feita pelo Valmont no fluxo oficial."""
import hashlib, json, sqlite3, time
from pathlib import Path
from isis_exec_flow.util import route_canonical, is_individual

WINDOW_MAX_S = 1800
FRESH_S = 24 * 3600

def consent_sha(text):
    return hashlib.sha256(" ".join(str(text or "").split()).lower().encode()).hexdigest()

def canonical(d):
    return json.dumps(d, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()

class GovernanceSigner:
    """Vive SO com a governanca (staging: gerada em memoria nos testes; a chave privada nunca esta no agente nem no repositorio)."""
    def __init__(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        self._k = Ed25519PrivateKey.generate()
    def public_pem(self):
        from cryptography.hazmat.primitives import serialization
        return self._k.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    def sign(self, body):
        return self._k.sign(canonical(body)).hex()

def governance_verifier_from_pem(pem):
    from cryptography.hazmat.primitives import serialization
    from cryptography.exceptions import InvalidSignature
    pub = serialization.load_pem_public_key(pem)
    def verify(body):
        b = {k: v for k, v in body.items() if k != "sig"}
        try:
            pub.verify(bytes.fromhex(str(body.get("sig", ""))), canonical(b)); return True
        except (InvalidSignature, ValueError):
            return False
    return verify

def aliases_of(scope_cfg):
    return sorted({route_canonical(scope_cfg.get("route", ""))} | {route_canonical(x) for x in (scope_cfg.get("inbound_chats") or [])})

def attestation_body(c, scope_cfg):
    """TUDO que o consentimento autoriza e que o agente nao pode alterar depois: destinatario, tarefa, ALIASES, id da evidencia, texto (hash), momento
    do aceite, revisao, validade, janela ABSOLUTA (inicio e fim) e limites do escopo."""
    s, e = scope_cfg.get("starts_epoch"), scope_cfg.get("expires_epoch")
    return {"recipient": route_canonical(scope_cfg.get("route", "")), "task_id": scope_cfg.get("task_id"), "aliases": aliases_of(scope_cfg), "evidence_msg_id": c.get("evidence_msg_id"),
            "consent_sha": c.get("consent_sha"), "given_epoch": c.get("given_epoch"), "review_ref": c.get("review_ref"), "valid_until": c.get("valid_until_epoch"),
            "window": {"start": s, "end": e}, "scope": {"openings": 1, "followups": scope_cfg.get("max_followups"), "window_max_s": WINDOW_MAX_S}}

def evaluate(scope_cfg, now, owner_routes, vetoed_routes, governance_verifier, wa_db, other_missions=lambda route: False):
    """-> {"admitted": bool, "reasons": [...]}. Qualquer excecao ao verificar = fechado."""
    r = []
    try:
        route = route_canonical(scope_cfg.get("route", ""))
        c = (scope_cfg.get("externo") or {}).get("consent") or {}
        if route in {route_canonical(x) for x in owner_routes}:
            return {"admitted": True, "reasons": [], "tipo": "titular"}
        if not is_individual(route):
            r.append("destinatario_nao_individual")
        if route in {route_canonical(x) for x in vetoed_routes}:
            r.append("destinatario_vetado")
        if other_missions(route):
            r.append("destinatario_com_missao_em_outra_tarefa")
        win = (scope_cfg.get("expires_epoch") or 0) - (scope_cfg.get("starts_epoch") or 0)
        if not (0 < win <= WINDOW_MAX_S):
            r.append("janela_acima_de_30_min")
        if not isinstance(scope_cfg.get("max_followups"), int) or scope_cfg.get("max_followups") > 1:
            r.append("mais_de_um_lembrete")
        if scope_cfg.get("alcada") not in (None, "sem_gasto"):
            r.append("alcada_com_gasto")
        if not c:
            r.append("sem_consentimento")
        else:
            if c.get("recipient") != route or c.get("task_id") != scope_cfg.get("task_id"):
                r.append("consentimento_de_outro_destinatario_ou_tarefa")
            if not isinstance(c.get("valid_until_epoch"), (int, float)) or c["valid_until_epoch"] < scope_cfg.get("expires_epoch", 0) or c["valid_until_epoch"] < now \
               or not isinstance(c.get("given_epoch"), (int, float)) or c["given_epoch"] > scope_cfg.get("starts_epoch", 0):
                r.append("consentimento_vencido_ou_curto")
            if not str(c.get("review_ref") or "").strip():
                r.append("sem_revisao_de_governanca")
            att = c.get("attestation") or {}
            ok_sig = False
            try:
                ok_sig = bool(governance_verifier and governance_verifier({**attestation_body(c, scope_cfg), "sig": att.get("sig", "")}))
            except Exception:
                ok_sig = False
            if not ok_sig:
                r.append("atestado_de_governanca_invalido")
            if not _proof_in_collector(c, route, scope_cfg, now, wa_db):
                r.append("prova_de_consentimento_ausente_no_coletor")
    except Exception as e:                                         # nunca admite por erro
        r.append("erro_ao_verificar:" + type(e).__name__)
    return {"admitted": not r, "reasons": sorted(set(r)), "tipo": "externo"}

def _proof_in_collector(c, route, scope_cfg, now, wa_db):
    mid, sha, given = c.get("evidence_msg_id"), c.get("consent_sha"), c.get("given_epoch")
    if not (mid and sha and isinstance(given, (int, float))) or now - given > FRESH_S or given > now:
        return False
    cn = sqlite3.connect("file:%s?mode=ro" % wa_db, uri=True, timeout=3)
    try:
        chats = set(aliases_of(scope_cfg))                          # os mesmos aliases que a assinatura cobre
        rows = cn.execute("select content, ts_ms, chat_jid from messages where message_id=? and direction='inbound' and source in ('messages.upsert:notify','messages.upsert:append')", (mid,)).fetchall()
    finally:
        cn.close()
    return any(ch in chats and abs(ts / 1000.0 - given) <= 120 and consent_sha(txt) == sha for txt, ts, ch in rows)
