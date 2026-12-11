#!/usr/bin/env python3
"""Aplica o Attention Center V1.0 em isis_alerta_critico.py (idempotente, âncoras exatas, backup .bak-atencao-v1).
Uso: aplicar_atencao_v1.py ALVO/isis_alerta_critico.py [--reverter]. Aborta SEM alterar se alguma âncora não ocorrer exatamente uma vez."""
import shutil, sys
MARCA = "ATENCAO-V1.0"
A1 = '    try:\n        d = {"token": token(c, app), "user": c["user_key"], "title": titulo[:250]'
N1 = ('    try:  # ATENCAO-V1.0: classificação por necessidade de atenção (modo off = nada muda)\n'
      '        import isis_atencao as _at\n'
      '        _o = _at.preparar(titulo, texto, chave, url, url_titulo, prioridade, app, c)\n'
      '        if _o: titulo, texto, url, url_titulo, prioridade, app = _o["titulo"], _o["texto"], _o["url"], _o["url_titulo"], _o["prioridade"], _o["app"]\n'
      '    except Exception:\n        pass\n') + A1
A2 = 'pend[r["receipt"]] = {"titulo": titulo, "chave": chave, "em": time.time()}'
N2 = 'pend[r["receipt"]] = {"titulo": titulo, "chave": chave, "em": time.time(), "app": app}'
A3 = 'r = _post_get(f"receipts/{rec}.json?token={c[\'app_token\']}")'
N3 = 'r = _post_get(f"receipts/{rec}.json?token={token(c, p.get(\'app\'))}")'
PARES = [(A1, N1), (A2, N2), (A3, N3)]
def main():
    alvo = sys.argv[1]; bak = alvo + ".bak-atencao-v1"
    if "--reverter" in sys.argv:
        shutil.copy2(bak, alvo); print("revertido"); return 0
    s = open(alvo).read()
    if MARCA in s: print("já aplicado"); return 0
    for a, _ in PARES:
        if s.count(a) != 1: print("ABORTADO: âncora não encontrada exatamente uma vez:", a[:60]); return 2
    shutil.copy2(alvo, bak)
    for a, n in PARES: s = s.replace(a, n)
    open(alvo, "w").write(s); print("aplicado"); return 0
sys.exit(main())
