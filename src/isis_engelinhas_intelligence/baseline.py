#!/usr/bin/env python3
"""Baseline somente leitura (Fase 0 / regressão).

Registra hash dos arquivos adjacentes que NÃO podem ser alterados, estado dos
serviços systemd isis-*/openclaw/claude-* e recursos do host. Não lê
credenciais: arquivos .env/segredos são listados apenas por existência.

Uso: python3 -m isis_engelinhas_intelligence.baseline --out <arquivo.json>
     python3 -m isis_engelinhas_intelligence.baseline --compare a.json b.json
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import time

WS = "/root/.openclaw/workspace"
ARQUIVOS = [
    "tools/isis_documental_v1.py", "tools/isis_documental_cumulativo.py", "tools/isis_contexto_documental.py",
    "tools/isis_atencao.py", "tools/isis_atencao_executivo.py", "tools/engelinhas_mention_watch.py",
    "tools/isis_strategic_company_radar.py", "tools/wa_audio_transcriber.py", "tools/isis_llm.py",
    "tools/isis_alerta_critico.py", "tools/isis_executive_ops.py", "tools/isis_executive_audit_runner.py",
    "tools/isis_memory_intelligence.py", "AGENTS.md", "config/isis_atalhos.json",
]
# bancos: só tamanho e mtime (hash de banco vivo muda a cada escrita do dono)
BANCOS = [
    "state/isis_whatsapp_memory/whatsapp-memory.sqlite3",
    "state/memory_intelligence/memory_intelligence.sqlite3",
    "state/isis_executive_operations_intelligence/executive_ops.sqlite3",
    "state/isis_atencao/atencao.sqlite3",
]


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def servicos():
    out = subprocess.run(
        ["systemctl", "list-units", "--all", "--no-legend", "--plain",
         "isis*", "openclaw*", "claude-*"],
        capture_output=True, text=True, timeout=30).stdout
    res = {}
    for ln in out.splitlines():
        p = ln.split()
        if len(p) >= 4:
            res[p[0]] = {"load": p[1], "active": p[2], "sub": p[3]}
    for u in list(res):
        if res[u]["active"] == "failed":
            sh = subprocess.run(["systemctl", "show", u, "-p", "Result", "-p", "ExecMainStatus",
                                 "-p", "ExecMainExitTimestamp"], capture_output=True, text=True).stdout
            res[u]["detalhe"] = dict(l.split("=", 1) for l in sh.splitlines() if "=" in l)
    return res


def pm2():
    try:
        out = subprocess.run(["pm2", "jlist"], capture_output=True, text=True, timeout=20).stdout
        return {p.get("name"): (p.get("pm2_env") or {}).get("status") for p in json.loads(out or "[]")}
    except Exception as e:  # pm2 ausente não é erro do motor
        return {"erro": type(e).__name__}


def coletar():
    r = {"gerado_em": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "arquivos": {}, "bancos": {}}
    for a in ARQUIVOS:
        p = os.path.join(WS, a)
        r["arquivos"][a] = sha256(p) if os.path.exists(p) else None
    for b in BANCOS:
        p = os.path.join(WS, b)
        r["bancos"][b] = {"bytes": os.path.getsize(p), "mtime": int(os.path.getmtime(p))} if os.path.exists(p) else None
    r["servicos"] = servicos()
    r["pm2"] = pm2()
    try:
        r["loadavg"] = os.getloadavg()
        with open("/proc/meminfo") as f:
            mi = dict((l.split(":")[0], l.split(":")[1].strip()) for l in f)
        r["mem"] = {k: mi.get(k) for k in ("MemTotal", "MemAvailable")}
    except Exception:
        pass
    return r


def comparar(a, b):
    A, B = json.load(open(a)), json.load(open(b))
    dif = {"arquivos_alterados": [], "servicos_mudaram": [], "servicos_novos": [], "servicos_sumiram": []}
    for k, v in A["arquivos"].items():
        if B["arquivos"].get(k) != v:
            dif["arquivos_alterados"].append(k)
    for u, s in A["servicos"].items():
        if u not in B["servicos"]:
            dif["servicos_sumiram"].append(u)
        elif (s["active"], s["sub"]) != (B["servicos"][u]["active"], B["servicos"][u]["sub"]):
            dif["servicos_mudaram"].append({"unit": u, "antes": s["active"] + "/" + s["sub"],
                                            "depois": B["servicos"][u]["active"] + "/" + B["servicos"][u]["sub"]})
    dif["servicos_novos"] = [u for u in B["servicos"] if u not in A["servicos"]]
    dif["pm2_mudou"] = {k: [A["pm2"].get(k), B["pm2"].get(k)] for k in set(A["pm2"]) | set(B["pm2"])
                        if A["pm2"].get(k) != B["pm2"].get(k)}
    return dif


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out")
    ap.add_argument("--compare", nargs=2)
    a = ap.parse_args()
    if a.compare:
        print(json.dumps(comparar(*a.compare), ensure_ascii=False, indent=1))
        sys.exit(0)
    r = coletar()
    s = json.dumps(r, ensure_ascii=False, indent=1)
    if a.out:
        with open(a.out, "w") as f:
            f.write(s)
    print(json.dumps({"arquivos": len(r["arquivos"]), "servicos": len(r["servicos"]),
                      "falhos": [u for u, v in r["servicos"].items() if v["active"] == "failed"]},
                     ensure_ascii=False))
