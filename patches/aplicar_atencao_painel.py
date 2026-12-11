#!/usr/bin/env python3
"""Inclui a rota GET /atencao/{ref} (somente leitura) no painel: copia atencao_mod.py ao lado de main.py e insere o include (try/except, igual aos demais módulos).
Uso: aplicar_atencao_painel.py APP_DIR [--reverter]. Aborta sem alterar se a âncora mudou. Exige reinício do painel (ferramenta `servico`), NÃO feito aqui."""
import shutil, sys
from pathlib import Path
A = 'try:\n    from atividade_mod import router as _atividade_router'
N = ('try:\n    from atencao_mod import router as _atencao_router  # ATENCAO-V1.0: GET /atencao/{ref}, somente leitura\n'
     '    app.include_router(_atencao_router)\nexcept Exception as _e_atencao:\n    print(f"[atencao] módulo não carregado: {_e_atencao}", flush=True)\n\n') + A
d = Path(sys.argv[1]); m = d / "main.py"; bak = Path(str(m) + ".bak-atencao-v1")
if "--reverter" in sys.argv:
    shutil.copy2(bak, m); (d / "atencao_mod.py").unlink(missing_ok=True); print("revertido"); sys.exit(0)
s = m.read_text()
if "ATENCAO-V1.0" in s: print("já aplicado"); sys.exit(0)
if s.count(A) != 1: print("ABORTADO: âncora"); sys.exit(2)
shutil.copy2(m, bak); shutil.copy2(Path(__file__).resolve().parent.parent / "src/atencao_mod.py", d / "atencao_mod.py")
m.write_text(s.replace(A, N, 1)); compile(m.read_text(), str(m), "exec"); print("aplicado")
