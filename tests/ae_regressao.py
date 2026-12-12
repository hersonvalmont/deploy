#!/usr/bin/python3
"""AE-V1.0: roda as suítes existentes de tools/test_*.py dentro do sandbox e grava o resultado por arquivo.
Comparar regressao_antes.json (produção) com regressao_depois.json (produção + staging). Falha preexistente não é atribuída à mudança.

Rodada 3 (infraestrutura, os testes não mudam):
- interpretador por suíte: o venv do painel quando a suíte o pede na docstring ou importa fastapi; senão o python do sistema;
- modo de execução: como script (forma documentada "python3 tools/test_X.py") quando há bloco __main__ ou unittest.main no
  nível do módulo; senão "python -m unittest";
- saída inteira (até 30 mil caracteres) com telefones e e-mails mascarados, e todas as linhas FAIL:/ERROR:;
- categoria: ok, falha, nenhum_teste (rc 5), timeout.
Uso: ae_regressao.py [arquivos...]   (grava regressao_<AE_FASE>.json em AE_OUT; limite por suíte em AE_TIMEOUT, padrão 90 s)"""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

TOOLS = Path("/root/.openclaw/workspace/tools")
OUT = Path(os.environ.get("AE_OUT", "/tmp/out"))
FASE = os.environ.get("AE_FASE", "x")
VENV = Path("/root/isis-task-panel/venv/bin/python")
LIMITE = int(os.environ.get("AE_TIMEOUT", "90"))
if os.geteuid() == 0 or not Path("/root/aev1/SANDBOX").exists():
    raise SystemExit("recusa: só dentro do sandbox")


def mascarar(t):
    t = re.sub(r"[\w.+-]+@[\w-]+\.[\w.-]+", "<email>", t)
    return re.sub(r"\d{10,}", lambda m: m.group(0)[:4] + "X" * (len(m.group(0)) - 4), t)


def interpretador(src):
    if VENV.exists() and ("isis-task-panel/venv" in src or re.search(r"^\s*(?:from|import)\s+fastapi\b", src, re.M)):
        return str(VENV)
    return sys.executable


def comando(f, src, py):
    script = re.search(r"^if\s+__name__\s*==", src, re.M) or re.search(r"^unittest\.main\(", src, re.M)
    if script or "unittest" not in src:
        return [py, f], "script"
    return [py, "-m", "unittest", "-q", f[:-3]], "unittest"


def categoria(rc):
    return {0: "ok", 5: "nenhum_teste", "timeout": "timeout"}.get(rc, "falha")


arquivos = sys.argv[1:] or sorted(p.name for p in TOOLS.glob("test_*.py"))
res = {}
for f in arquivos:
    src = (TOOLS / f).read_text(errors="ignore")
    py = interpretador(src)
    cmd, modo = comando(f, src, py)
    t = time.time()
    try:
        p = subprocess.run(cmd, cwd=TOOLS, capture_output=True, text=True, timeout=LIMITE)
        rc, out = p.returncode, (p.stdout + p.stderr)
    except subprocess.TimeoutExpired as e:
        rc, out = "timeout", ((e.stdout or b"").decode(errors="ignore") if isinstance(e.stdout, bytes) else (e.stdout or ""))
    ran = re.search(r"Ran (\d+) tests?", out)
    fail = re.search(r"FAILED \(([^)]*)\)", out)
    out_m = mascarar(out)
    res[f] = {"rc": rc, "categoria": categoria(rc), "ran": int(ran.group(1)) if ran else None, "falhas": fail.group(1) if fail else None,
              "seg": round(time.time() - t, 1), "interpretador": "venv_painel" if py == str(VENV) else "sistema", "modo": modo,
              "linhas_falha": [ln for ln in out_m.splitlines() if ln.startswith(("FAIL:", "ERROR:"))][:60],
              "cauda": out_m[-700:], "saida": out_m[-30000:]}
    (OUT / f"regressao_{FASE}.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
(OUT / f"regressao_{FASE}.fim").write_text(time.strftime("%Y-%m-%dT%H:%M:%S"))
