"""Conformidade do adaptador com o R1 REAL (somente VPS, F3). Usa ledger/previas TEMPORARIOS; transporte e provedor sinteticos.
Nao toca estado de producao: o chamador compara hashes de producao antes/depois. Saida: JSON com cada verificacao."""
import hashlib, json, os, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src")); sys.path.insert(0, "/root/.openclaw/workspace/tools")
import isis_r1_integridade_v1 as R
from isis_exec_flow.r1port import RealR1Adapter
from isis_exec_flow.sim import SimTransport, real_r1_provider, Clock
from isis_exec_flow.util import EFError, Blocked
from isis_exec_flow.store import Store
from isis_exec_flow.flags import Flags
from isis_exec_flow.dispatch import Dispatcher
from isis_exec_flow import mission as MS, matrix as MX
from ef_harness import World, KEY, route

out, tmp = [], tempfile.mkdtemp(prefix="ef-r1-")
assert not R.LEDGER.as_posix().startswith(tmp)
def chk(name, cond, detail=""):
    out.append({"check": name, "ok": bool(cond), "detail": str(detail)[:200]})
def raises(fn, code):
    try:
        fn(); return False
    except EFError as e:
        return e.code == code

L, P = os.path.join(tmp, "attempts.sqlite3"), os.path.join(tmp, "previews.sqlite3")
tr = SimTransport(None)
a = RealR1Adapter(L, P, module=R, provider=real_r1_provider(tr))
D, T, parts = "5534999000001@s.whatsapp.net", 910001, ["Ola, tudo bem?", "Segue a pergunta."]
chk("assinaturas_R1", all(hasattr(R, n) for n in ("save_preview", "load_preview", "reserve", "attach", "verify", "claim_transport", "state_for", "guard_parts")))
chk("guard_recusa_travessao", raises(lambda: a.save_preview(D, T, ["a — b"]), "R1_RECUSOU"))
aid = a.save_preview(D, T, parts); chk("save_preview", isinstance(aid, str) and len(aid) == 32)
chk("consume_com_id_errado_recusa", raises(lambda: a.consume_preview(D, T, parts, "x" * 32), "R1_RECUSOU"))
a.consume_preview(D, T, parts, aid); chk("consume_ok", True)
chk("consume_segunda_vez_recusa", raises(lambda: a.consume_preview(D, T, parts, aid), "R1_RECUSOU"))
cid = a.reserve(T, D, parts, aid); chk("reserve", a.state(cid) == "PENDENTE_TRANSPORTE")
chk("reserve_repetido_recusa", raises(lambda: a.reserve(T, D, parts, "z" * 32), "R1_RECUSOU"))
chk("claim_ok_e_depois_CLAIMED", (a.claim(cid, T, D, parts), a.claim(cid, T, D, parts)) == ("OK", "CLAIMED"))
chk("claim_destino_errado_INVALID", a.claim(cid, T, "5534999000099@s.whatsapp.net", parts) == "INVALID")
r = tr.send(D, parts, correlation=cid)
a.attach(cid, r["ids"]); chk("attach", a.state(cid) == "PENDENTE_COLETA")
chk("attach_duplicado_recusa", raises(lambda: a.attach(cid, r["ids"]), "R1_RECUSOU"))
chk("verify_INTEGRO_ENTREGUE", a.verify(cid) == "INTEGRO_ENTREGUE", a.state(cid))
# conteudo divergente
tr2 = SimTransport(None, id_base=1000); tr2.evidence = "wrong_hash"; a2 = RealR1Adapter(L, P, module=R, provider=real_r1_provider(tr2))
p2 = ["Outra mensagem"]; id2 = a2.save_preview(D, T + 1, p2); a2.consume_preview(D, T + 1, p2, id2); c2 = a2.reserve(T + 1, D, p2, id2)
a2.claim(c2, T + 1, D, p2); a2.attach(c2, tr2.send(D, p2)["ids"]); st2 = a2.verify(c2); chk("verify_divergencia_conteudo", st2 == "DIVERGENCIA_CONTEUDO", st2)
chk("reserve_apos_divergencia_recusa", raises(lambda: a2.reserve(T + 1, D, p2, "y" * 32), "R1_RECUSOU"))
# so servidor
tr3 = SimTransport(None, id_base=2000); tr3.evidence = "server_only"; a3 = RealR1Adapter(L, P, module=R, provider=real_r1_provider(tr3))
p3 = ["Terceira"]; id3 = a3.save_preview(D, T + 2, p3); a3.consume_preview(D, T + 2, p3, id3); c3 = a3.reserve(T + 2, D, p3, id3)
a3.claim(c3, T + 2, D, p3); a3.attach(c3, tr3.send(D, p3)["ids"]); st3 = a3.verify(c3); chk("verify_so_servidor_nao_e_integro", st3 == "PENDENTE_RECIBO", st3)
# nao enviado
p4 = ["Quarta"]; id4 = a.save_preview(D, T + 3, p4); a.consume_preview(D, T + 3, p4, id4); c4 = a.reserve(T + 3, D, p4, id4); a.mark_not_sent(c4)
chk("mark_not_sent", a.state(c4) == "NAO_ENVIADO" and a.verify(c4) == "NAO_ENVIADO")
# fluxo completo Dispatcher + R1 real (transporte sintetico)
w = World(); tr5 = SimTransport(None, id_base=3000); w.r1 = RealR1Adapter(os.path.join(tmp, "l5.sqlite3"), os.path.join(tmp, "p5.sqlite3"), module=R, provider=real_r1_provider(tr5))
w.transport = tr5; w.reopen(); w.mission(2); p = w.plan(); w.approve()
res = [w.disp.dispatch(p, c["ckey"]) for c in w.contacts]
chk("dispatcher_com_R1_real", [x["state"] for x in res] == ["FOLLOWUP_READY"] * 2 and tr5.calls == 2, [x["state"] for x in res])
try:
    w.disp.dispatch(p, "c1"); dup = False
except Blocked:
    dup = True
chk("reenvio_bloqueado", dup and tr5.calls == 2)
print(json.dumps({"tmp": tmp, "total": len(out), "falhas": [o for o in out if not o["ok"]], "checks": out}, indent=1, ensure_ascii=False))
sys.exit(0 if all(o["ok"] for o in out) else 1)
