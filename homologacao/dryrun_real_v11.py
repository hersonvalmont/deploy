"""Dry-run com dados REAIS (cópia consistente e SOMENTE LEITURA do tasks.sqlite3), ledger de staging, remetente FALSO (sem rede).
Prova também que a produção não mudou (supervisor, governor, tasks, ledger de produção). Rode na VPS:
  python3 homologacao/dryrun_real_v11.py /root/.openclaw/homologacao/commitment-control-v1-20261207
"""
import sys, json, os, sqlite3, hashlib, re, copy
from datetime import datetime, timedelta, timezone
from pathlib import Path
H = sys.argv[1] if len(sys.argv) > 1 else "/root/.openclaw/homologacao/commitment-control-v1-20261207"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import isis_commitment_control as cc
PROD_SUP = "/root/.openclaw/workspace/tools/isis_control_executive_supervisor.py"
GOV = "/root/.openclaw/workspace/state/isis_notification_governor/governor.sqlite3"
FIELDS = ("title", "description", "waiting_for", "waiting_reason", "next_action", "context_summary", "contact_tag")


def prod_state():
    g = sqlite3.connect("file:" + GOV + "?mode=ro", uri=True)
    r = {"supervisor_sha": hashlib.sha256(open(PROD_SUP, 'rb').read()).hexdigest()[:16],
         "governor": g.execute("select count(*),max(id) from anti_limbo_delivery").fetchone(),
         "ledger_prod_existe": os.path.exists(cc.DEFAULT_LEDGER)}
    t = sqlite3.connect("file:/root/isis-task-panel/data/tasks.sqlite3?mode=ro", uri=True)
    r["tasks_rows"] = t.execute("select count(*),max(id) from tasks").fetchone()
    return r


antes = prod_state()
src = sqlite3.connect("file:/root/isis-task-panel/data/tasks.sqlite3?mode=ro", uri=True)
cp = H + "/staging/data/tasks_copy_v11.sqlite3"
if os.path.exists(cp): os.rename(cp, cp + ".prev")
d = sqlite3.connect(cp); src.backup(d); d.close(); src.close()
tasks = cc._tasks_for_cli(cp)
led_path = H + "/staging/data/ledger_v11.sqlite3"
if os.path.exists(led_path): os.rename(led_path, led_path + ".prev")
led = cc.Ledger(led_path)
NOW = datetime(2026, 12, 7, 13, 0, tzinfo=timezone.utc)   # 10h BRT, janela permitida
r1 = cc.sync_from_tasks(led, tasks, NOW)
n1 = led.c.execute("select count(*) from commitments").fetchone()[0]
cc.sync_from_tasks(led, tasks, NOW + timedelta(minutes=1))
n2 = led.c.execute("select count(*) from commitments").fetchone()[0]
out = {"antes": antes, "tarefas_lidas": len(tasks), "rodada1": {"canonicos": len(r1["canonical"]), "fundidos": len(r1["merged"])},
       "idempotente": n1 == n2, "compromissos": n2}
cov = set(cc.covered_task_ids(led))
av = [t for t in tasks if t["status"] == "aguardando_valmont" and not t["completed_at"] and not t["hidden_at"]]
out["aguardando_valmont"] = {"total": len(av), "cobertas": sum(1 for t in av if t["id"] in cov)}
out["acao_ilegivel"] = led.c.execute("select count(*) from commitments where length(action)<12 or lower(action) in ('nenhum','valmont','-')").fetchone()[0]
# privacidade: termos presentes SÓ em tarefas confidenciais (em qualquer campo) não podem aparecer no ledger
conf = [t for t in tasks if cc.is_confidential(*(t.get(k) for k in FIELDS)) and not t["completed_at"] and not t["hidden_at"]]
conf_ids = {t["id"] for t in conf}
words = lambda t: {w for k in FIELDS for w in re.findall(r"[a-z]{6,}", cc.norm(str(t.get(k) or "")))}
nao_conf = set().union(*[words(t) for t in tasks if t["id"] not in conf_ids])
exclusivos = set().union(*[words(t) for t in conf]) - nao_conf
dump = cc.norm(json.dumps([dict(x) for x in led.c.execute("select * from commitments")], ensure_ascii=False) +
                json.dumps([dict(x) for x in led.c.execute("select * from events")], ensure_ascii=False))
out["privacidade"] = {"tarefas_confidenciais": len(conf), "termos_exclusivos_testados": len(exclusivos),
                      "vazamentos_no_ledger": sorted(w for w in exclusivos if re.search(r"\b" + re.escape(w) + r"\b", dump))}
# reconciliação com tarefas simuladas como concluídas (só em memória)
alvo = []
for c in led.live():
    ids = [r[0] for r in led.c.execute("select task_id from task_refs where cid=?", (c["id"],))]
    if len(ids) == 1 and not c["requires_proof"] and c["responsible"] == "valmont": alvo.append((c["id"], ids[0]))
    if len(alvo) == 3: break
tasks2 = copy.deepcopy(tasks)
for _, tid in alvo:
    for t in tasks2:
        if t["id"] == tid: t["status"] = "concluida"; t["completed_at"] = "2026-12-07 09:00:00"
r3 = cc.sync_from_tasks(led, tasks2, NOW + timedelta(hours=1))
out["reconciliacao"] = {"tarefas_simuladas_concluidas": [t for _, t in alvo], "fechados": r3.get("closed", []),
                        "ainda_cobertas": [t for _, t in alvo if t in set(cc.covered_task_ids(led))]}
dup = {}
for c in led.live():
    if c["person"] and c["verb"] and c["responsible"] == "valmont": dup.setdefault((c["verb"], c["person"].lower()), []).append(c["id"])
out["mesmo_verbo_e_pessoa_vivos"] = {f"{k[0]}|{k[1]}": v for k, v in dup.items() if len(v) > 1}
enviados, vistos = [], {}
def sender(ch, entry): enviados.append((ch, len(entry["shown"]))); return {"ok": True, "delivered": True}
t0 = datetime(2026, 12, 8, 13, 0, tzinfo=timezone.utc)
for dia in range(14):
    for h in (0, 4, 8):
        for rep in cc.dispatch_once(led, sender, t0 + timedelta(days=dia, hours=h)):
            for cid in rep["shown"]: vistos.setdefault(cid, dia + 1)
alvo_ids = {c["id"] for c in led.live() if c["responsible"] == "valmont"}
out["despacho_simulado_14d"] = {"mensagens": len(enviados), "por_canal": {c: sum(1 for x in enviados if x[0] == c) for c in {x[0] for x in enviados}},
                                "compromissos_vivos_valmont": len(alvo_ids), "mostrados_ao_menos_1x": len(set(vistos) & alvo_ids)}
out["depois"] = prod_state()
out["producao_intacta"] = out["antes"] == out["depois"]
json.dump(out, open(H + "/evidencias/05_dryrun_v11.json", "w"), ensure_ascii=False, indent=1, default=str)
print(json.dumps(out, ensure_ascii=False, indent=1, default=str))
