#!/usr/bin/python3
"""AE-V1.0: roda as suítes existentes de tools/test_*.py dentro do sandbox e grava o resultado por arquivo.
Comparar regressao_antes.json (produção) com regressao_depois.json (produção + staging). Falha preexistente não é atribuída à mudança."""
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
if os.geteuid() == 0 or not Path("/root/aev1/SANDBOX").exists():
    raise SystemExit("recusa: só dentro do sandbox")
arquivos = sys.argv[1:] or sorted(p.name for p in TOOLS.glob("test_*.py"))
res = {}
for f in arquivos:
    src = (TOOLS / f).read_text(errors="ignore")
    cmd = [sys.executable, "-m", "unittest", "-q", f[:-3]] if "unittest" in src else [sys.executable, f]
    t = time.time()
    try:
        p = subprocess.run(cmd, cwd=TOOLS, capture_output=True, text=True, timeout=90)
        rc, out = p.returncode, (p.stdout + p.stderr)
    except subprocess.TimeoutExpired:
        rc, out = "timeout", ""
    ran = re.search(r"Ran (\d+) tests?", out)
    fail = re.search(r"FAILED \(([^)]*)\)", out)
    res[f] = {"rc": rc, "ran": int(ran.group(1)) if ran else None, "falhas": fail.group(1) if fail else None, "seg": round(time.time() - t, 1),
              "cauda": out[-700:]}
    (OUT / f"regressao_{FASE}.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
(OUT / f"regressao_{FASE}.fim").write_text(time.strftime("%Y-%m-%dT%H:%M:%S"))
