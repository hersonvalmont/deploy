"""M01: custo de CPU/tempo do caminho candidato (medido, simulado, sem rede) com 30 repeticoes por tamanho de lote.
NAO mede LLM, tokens, quota Codex nem latencia de WhatsApp. Os tempos aqui sao do codigo local, nunca de producao."""
import json, os, statistics as st, sys, time, tracemalloc, platform
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tests")); sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from ef_harness import World
from isis_exec_flow import briefing as BR

def q(v, p):
    v = sorted(v); return v[min(len(v) - 1, int(len(v) * p))]

def one(n):
    t = {}; w = World(); c0 = time.perf_counter()
    BR.assess({"complexity": "complexa", "provided": {"objetivo": "x"}}); t["briefing"] = time.perf_counter() - c0
    c0 = time.perf_counter(); w.mission(n); t["persistencia"] = time.perf_counter() - c0
    c0 = time.perf_counter(); w.plan(); t["previas_R1"] = time.perf_counter() - c0
    c0 = time.perf_counter(); w.approve(); t["aprovacao"] = time.perf_counter() - c0
    c0 = time.perf_counter(); [w.disp.dispatch(w.p, c["ckey"]) for c in w.contacts]; t["despacho_reconciliacao"] = time.perf_counter() - c0
    c0 = time.perf_counter(); [w.ho.claim(w.mid, c["ckey"], "f") for c in w.contacts]; t["handoff"] = time.perf_counter() - c0
    t["total"] = sum(t.values()); return t

out = {"ambiente": {"python": platform.python_version(), "so": platform.platform(), "nota": "sandbox de desenvolvimento, nao a VPS"}, "repeticoes": 30, "lotes": {}}
for n in (1, 3, 5):
    runs = [one(n) for _ in range(30)]
    tracemalloc.start(); one(n); pico = tracemalloc.get_traced_memory()[1]; tracemalloc.stop()
    out["lotes"][str(n)] = {"destinos": n, "pico_memoria_KiB": round(pico / 1024, 1),
        **{k: {"p50_ms": round(q([r[k] for r in runs], .5) * 1000, 2), "p95_ms": round(q([r[k] for r in runs], .95) * 1000, 2)} for k in runs[0]}}
out["nao_medido"] = ["tokens por modelo", "cota Codex", "latencia real de WhatsApp/recibo", "tempo humano de aprovacao", "custo em moeda"]
print(json.dumps(out, ensure_ascii=False, indent=1))
