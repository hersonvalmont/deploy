#!/usr/bin/env python3
"""Aplica o PIAD-V1.0 (idempotente, com âncoras verificadas e backup .bak-piad-v1 ao lado de cada alvo).
Uso: aplicar_piad_v1.py --delegation PATH/isis_delegation.py [--main PATH/main.py] [--reverter]
Falha SEM alterar nada se a âncora não existir exatamente uma vez (arquivo de produção mudou)."""
import argparse
import hashlib
import shutil
import sys

MARCA = "PIAD-V1.0"

HOOK = '''    # AUTORIA (PIAD-V1.0, 30/11/2026, caso #2213 Heverson): a Ísis não fala como o Valmont. Texto na voz dele só em D (@conducao) ou C (literal identificado).
    try:
        import isis_autoria as _au
        _va = _au.verificar_envio(text, phone, task_id=task_id, como_valmont=como_valmont, baloes=baloes_aprovados, provider=_au.contexto_producao)
        if not _va.get("ok"):
            return False, {"bloqueado": f"AUTORIA ({_va.get('codigo')}): {'; '.join(_va.get('motivos', []))[:200]}", "guarda": "autoria",
                           "codigo": _va.get("codigo"), "nada_enviado": True}
    except ImportError:
        pass
'''
ANCORA_DELEG = '    # TRATAMENTO PELA ÍSIS (Valmont, 10/10/2026, "Dona Ivaneide" em vez de "Vovó")'

FUNC = '''def _autoria_bloco():
    """PIAD-V1.0: contrato de autoria injetado no prompt do agente (prevenção; a verificação dura fica em send_whatsapp)."""
    try:
        import sys as _s
        _p = "/root/.openclaw/workspace/tools"
        if _p not in _s.path:
            _s.path.insert(0, _p)
        import isis_autoria as _au
        return _au.BLOCO_PROMPT + "\\n"
    except Exception:
        return ""


'''
ANCORA_FUNC = "def _run_task_delegation_impl("
ANCORA_PROMPT = "AÇÃO DELEGADA POR VALMONT:\n{action}\n{destino_bloco}"
NOVO_PROMPT = "AÇÃO DELEGADA POR VALMONT:\n{action}\n\n{_autoria_bloco()}{destino_bloco}"


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def aplicar(path, pares):
    t = open(path, encoding="utf-8").read()
    if MARCA in t:
        print(f"[ok] {path}: já aplicado"); return
    for ancora, novo in pares:
        if t.count(ancora) != 1:
            sys.exit(f"[ERRO] {path}: âncora encontrada {t.count(ancora)}x (esperado 1); nada alterado:\n{ancora[:80]!r}")
    shutil.copy2(path, path + ".bak-piad-v1")
    for ancora, novo in pares:
        t = t.replace(ancora, novo)
    open(path, "w", encoding="utf-8").write(t)
    compile(t, path, "exec")
    print(f"[ok] {path}: aplicado; sha256 antes={sha(path + '.bak-piad-v1')} depois={sha(path)}")


def reverter(path):
    shutil.copy2(path + ".bak-piad-v1", path)
    print(f"[ok] {path}: revertido; sha256={sha(path)}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--delegation", required=True)
    ap.add_argument("--main")
    ap.add_argument("--reverter", action="store_true")
    a = ap.parse_args()
    if a.reverter:
        reverter(a.delegation)
        if a.main:
            reverter(a.main)
        sys.exit(0)
    aplicar(a.delegation, [(ANCORA_DELEG, HOOK + ANCORA_DELEG)])
    if a.main:
        aplicar(a.main, [(ANCORA_FUNC, FUNC + ANCORA_FUNC), (ANCORA_PROMPT, NOVO_PROMPT)])
