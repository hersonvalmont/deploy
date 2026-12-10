"""Mede a latencia da decisao do gateway com um ESCRITOR CONCORRENTE em outro processo (claim/release em laco) e o leitor (plugin real, node) em laco.
Uso: python tests/medir_latencia_concorrente.py [rodadas] [segundos] [wal|delete|ambos]. Staging: usa so um registro temporario. Imprime JSON."""
import json, os, subprocess, sys, tempfile, time, sqlite3
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.join(HERE, "..", "src"))
JID = "5534996767170@s.whatsapp.net"; LID = "238199037251815@lid"
WRITER = """
import sys, time
sys.path.insert(0, %r)
from isis_exec_flow_pilot import exclusivity as EX
r = EX.ConversationExclusivity(sys.argv[1], time.time); end = time.time() + float(sys.argv[2]); n = 0
while time.time() < end:
    try: r.claim([%r, %r], "p", "r", 600); r.release([%r, %r], "p"); n += 1
    except Exception: pass
print(n)
""" % (os.path.join(HERE, "..", "src"), JID, LID, JID, LID)

def rodada(mode, secs):
    from isis_exec_flow_pilot import exclusivity as EX
    d = tempfile.mkdtemp(prefix="lat-"); reg = os.path.join(d, "r.db"); EX.ConversationExclusivity(reg, time.time)
    c = sqlite3.connect(reg); c.execute("pragma journal_mode=%s" % mode); c.close()
    w = subprocess.Popen([sys.executable, "-c", WRITER, reg, str(secs + 1)], stdout=subprocess.PIPE, text=True)
    time.sleep(0.2)
    arg = {"mode": "loop", "registry": reg, "event": {"channel": "whatsapp", "to": JID}, "ms": int(secs * 1000), "n": 0}
    out = json.loads(subprocess.run(["node", "--no-warnings", os.path.join(HERE, "gw_harness.mjs"), json.dumps(arg)], capture_output=True, text=True).stdout)
    out["escritas"] = int((w.communicate()[0] or "0").strip() or 0); return out

def main():
    rod = int(sys.argv[1]) if len(sys.argv) > 1 else 5; secs = float(sys.argv[2]) if len(sys.argv) > 2 else 3
    modes = ["wal", "delete"] if (len(sys.argv) < 4 or sys.argv[3] == "ambos") else [sys.argv[3]]
    res = {}
    for m in modes:
        runs = [rodada(m, secs) for _ in range(rod)]
        p99 = sorted(r["p99"] for r in runs); mx = max(r["max"] for r in runs)
        res[m] = {"rodadas": rod, "segundos": secs, "decisoes": sum(r["n"] for r in runs), "p50_ms_mediana": sorted(r["p50"] for r in runs)[rod // 2],
                  "p99_ms_min": p99[0], "p99_ms_mediana": p99[rod // 2], "p99_ms_max": p99[-1], "max_ms": mx, "excecoes": sum(r["thrown"] for r in runs),
                  "negadas_por_registro_ilegivel": sum(r["reasons"].get("registro_ilegivel", 0) for r in runs), "escritas_por_rodada": [r["escritas"] for r in runs]}
    print(json.dumps(res, indent=1, sort_keys=True))
if __name__ == "__main__":
    main()
