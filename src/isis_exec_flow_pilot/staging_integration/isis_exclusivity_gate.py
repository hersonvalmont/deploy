"""Gancho de exclusividade por conversa para PROCESSADORES (somente stdlib, para ser copiado ao lado de cada servico; aqui: staging).
Consulta SOMENTE LEITURA do registro de concessoes. Regras:
 - registro inexistente = nenhum piloto ativo = comportamento legado (permite);
 - registro existente mas ilegivel/erro = NEGA (nao se sabe se a conversa esta em piloto);
 - conversa com concessao ativa de OUTRO dono = NEGA; do proprio dono ou sem concessao = permite.
A conversa e casada por QUALQUER alias (JID de telefone, @lid ou apenas os digitos do telefone).
CLI: python isis_exclusivity_gate.py --registry R --chat X --processor P   (saida 0 permite, 3 nega, 4 erro = nega)."""
import os, re, sqlite3, sys, time

DEFAULT_REGISTRY = os.environ.get("ISIS_EXCLUSIVITY_REGISTRY", "/root/.openclaw/workspace/state/isis_exclusivity/registry.sqlite3")

def _digits(x):
    return re.sub(r"\D", "", str(x).split("@")[0])

def allowed(chat, processor, registry=None, now=None):
    reg = registry or DEFAULT_REGISTRY
    if not os.path.exists(reg):
        return True, "sem_registro"
    try:
        t = time.time() if now is None else now
        c = sqlite3.connect("file:%s?mode=ro" % reg, uri=True, timeout=3)
        try:
            rows = c.execute("select chat, owner from lease where expires>=?", (t,)).fetchall()
        finally:
            c.close()
    except Exception as e:
        return False, "registro_ilegivel:" + type(e).__name__
    key, d = str(chat), _digits(chat)
    for ch, owner in rows:
        if (ch == key or (d and len(d) >= 8 and _digits(ch) == d)) and owner != processor:
            return False, "conversa_em_piloto:" + owner
    return True, "livre"

if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(); ap.add_argument("--registry"); ap.add_argument("--chat", required=True); ap.add_argument("--processor", required=True)
    a = ap.parse_args()
    try:
        ok, why = allowed(a.chat, a.processor, a.registry)
    except Exception as e:
        print("erro:" + type(e).__name__); sys.exit(4)
    print(why); sys.exit(0 if ok else 3)
