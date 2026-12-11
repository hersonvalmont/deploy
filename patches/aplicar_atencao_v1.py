#!/usr/bin/env python3
"""Aplica o Attention Center no isis_alerta_critico.py (idempotente, âncoras exatas, backup .bak-atencao-v1).
Uso: aplicar_atencao_v1.py ALVO/isis_alerta_critico.py [--reverter]. Aborta SEM alterar se alguma âncora não ocorrer exatamente uma vez.
O enviar original vira _enviar_base (corpo intocado); o novo enviar é um invólucro que, em modo off, chama _enviar_base com os mesmos argumentos."""
import shutil, sys
MARCA = "ATENCAO-V1.0"
DEF = 'def enviar(titulo, texto, chave="", url=None, prioridade=2, url_titulo=None, retry=300, expire=3600, app=None, html=False):'
BLOCO = '''# ATENCAO-V1.0 (11/12/2026): invólucro do Attention Center. Modo off = _enviar_base com os mesmos argumentos (comportamento anterior).
def _at_cands(c, receipt, legado):
    try:
        import isis_atencao as _at
        return _at.candidatos_token(c, receipt, legado)
    except Exception:
        return [legado]


def _at_get_receipt(c, rec, legado):
    """Consulta o recibo com a credencial efetivamente usada no envio; sem registro, só o token legado (comportamento anterior, inclusive a exceção)."""
    primeiro, erro = None, None
    for t in _at_cands(c, rec, legado):
        try:
            r = _post_get(f"receipts/{rec}.json?token={t}")
            if r.get("status") == 1: return r
            primeiro = primeiro or r
        except Exception as e:
            erro = e
    if primeiro is not None: return primeiro
    raise erro


def enviar(titulo, texto, chave="", url=None, prioridade=2, url_titulo=None, retry=300, expire=3600, app=None, html=False):
    """Invólucro ATENCAO-V1.0 sobre _enviar_base. Devolve exatamente o que _enviar_base devolve."""
    _orig = (titulo, texto, chave, url, prioridade, url_titulo, retry, expire, app, html)
    try:
        import isis_atencao as _at
        _m = _at.modo()
    except Exception:
        return _enviar_base(*_orig)
    if _m == "off": return _enviar_base(*_orig)
    _o = None
    try: _o = _at.preparar(titulo, texto, chave, url, url_titulo, prioridade, app, config())
    except Exception: _o = None
    if not _o: return _enviar_base(*_orig)
    if _o.get("consolidado"): return True, "consolidado"      # mesma demanda já avisada (histórico no log): não duplica
    if _o.get("bloquear"): return False, _o["motivo"]     # envio anterior incerto ou outro envio em curso do mesmo assunto: não repete sozinho
    try:
        ok, info = _enviar_base(_o["titulo"], _o["texto"], chave, _o["url"], _o["prioridade"], _o["url_titulo"], retry, expire, _o["app"], html)
    except BaseException:
        try: _at.pos_envio(_o, False, "ExcecaoInesperada", config())
        except Exception: pass
        raise
    try: _at.pos_envio(_o, ok, info, config())
    except Exception: pass
    return ok, info


def conferir_ciente():'''
C1 = '    try: return _post(f"receipts/{receipt}/cancel.json", {"token": token(c, app)}).get("status") == 1\n    except Exception: return False\n'
N1 = ('    for _t in _at_cands(c, receipt, token(c, app)):\n        try:\n'
      '            if _post(f"receipts/{receipt}/cancel.json", {"token": _t}).get("status") == 1: return True\n        except Exception: pass\n    return False\n')
R1 = '    try: return _post_get(f"receipts/{receipt}.json?token={token(c, app)}")\n    except Exception: return {}\n'
M1 = ('    try: _lg = token(c, app)\n    except Exception: return {}\n    _p = None\n    for _t in _at_cands(c, receipt, _lg):\n        try:\n            _r = _post_get(f"receipts/{receipt}.json?token={_t}")\n'
      '            if _r.get("status") == 1: return _r\n            _p = _p or _r\n        except Exception: pass\n    return _p or {}\n')
G1 = 'r = _post_get(f"receipts/{rec}.json?token={c[\'app_token\']}")'
H1 = 'r = _at_get_receipt(c, rec, c[\'app_token\'])'
PARES = [(DEF, DEF.replace("def enviar(", "def _enviar_base(")), ("def conferir_ciente():", BLOCO), (C1, N1), (R1, M1), (G1, H1)]
def main():
    alvo = sys.argv[1]; bak = alvo + ".bak-atencao-v1"
    if "--reverter" in sys.argv: shutil.copy2(bak, alvo); print("revertido"); return 0
    s = open(alvo).read()
    if MARCA in s: print("já aplicado"); return 0
    for a, _ in PARES:
        if s.count(a) != 1: print("ABORTADO: âncora não encontrada exatamente uma vez:", a[:70]); return 2
    shutil.copy2(alvo, bak)
    for a, n in PARES: s = s.replace(a, n, 1)
    compile(s, alvo, "exec"); open(alvo, "w").write(s); print("aplicado"); return 0
sys.exit(main())
