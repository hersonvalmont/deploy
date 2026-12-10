"""STUB da rota oficial isis_enviar_whatsapp.py: mesma CLI e mesmo formato de saida; NENHUMA rede, NENHUM WhatsApp, estado em arquivo temporario."""
import argparse, json, os, sys, uuid
ap = argparse.ArgumentParser()
for a in ("--para", "--tarefa", "--esperado", "--r1-direto", "--r1-aprovacao-id"): ap.add_argument(a)
ap.add_argument("--texto-stdin", action="store_true"); ap.add_argument("--dry-run", action="store_true")
a = ap.parse_args(); st = os.environ["STUB_STATE"]; parts = sys.stdin.read().split("\n")
S = json.load(open(st)) if os.path.exists(st) else {"prev": {}, "n": 0, "sent": []}
def out(d, rc=0): json.dump(S, open(st, "w")); print(json.dumps(d)); sys.exit(rc)
if any(("—" in p or "–" in p) for p in parts): out({"erro": "R1: formato exige nova previa"}, 2)
if a.r1_direto == "previa" and a.dry_run and os.environ.get("STUB_MODE") == "bloqueio_teste_terceiros":
    out({"erro": "R1: bloqueio de mensagens de teste a terceiros", "codigo": "BLOQUEIO_TESTE_TERCEIROS"}, 2)       # o bloqueio vigente na rota oficial: NUNCA contornado
if a.r1_direto == "previa" and a.dry_run:
    aid = uuid.uuid4().hex; S["prev"][aid] = {"para": a.para, "tarefa": a.tarefa, "parts": parts}; out({"r1_previa": True, "r1_aprovacao_id": aid, "baloes": parts})
if a.r1_direto == "confirmado":
    p = S["prev"].pop(a.r1_aprovacao_id or "", None)
    if not p or p["para"] != a.para or p["parts"] != parts or p["tarefa"] != a.tarefa: out({"erro": "previa invalida ou ja consumida"}, 2)
    if os.environ.get("STUB_MODE") == "ack500": out({"http": 500, "codigo": "ACK500"}, 3)
    ids = []
    for x in parts: S["n"] += 1; ids.append("STUB%04d" % S["n"]); S["sent"].append({"para": a.para, "parte": x, "id": ids[-1]})
    out({"message_ids": ids, "r1_integridade": "INTEGRO_ENTREGUE", "codigo": "ENTREGUE"})
out({"erro": "uso invalido"}, 2)
