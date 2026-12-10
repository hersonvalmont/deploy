"""Reproducao dos 15 defeitos do parecer GPT F4 contra a candidata V1.0 (transcricao fiel de gpt_audit.py).
Uso: PYTHONPATH=src:tests python3 tests/audit/gpt_audit_f4_v10.py   (contra o commit 3ef69ba)"""
from ef_harness import World, route
from isis_exec_flow import matrix as MX, mission as MS, policy as P, ops
import json
results = []
def test(name, fn):
    try:
        fail, ev = fn(); results.append({"case": name, "defect_reproduced": bool(fail), "evidence": ev})
    except Exception as e:
        results.append({"case": name, "error": type(e).__name__ + ": " + str(e)})
Q1 = lambda _: {"type": "ask_question", "parts": ["Qual o prazo?"]}
def prepared():
    w = World(); w.mission(1); w.plan(); w.approve(); return w
def active():
    w = prepared(); w.disp.dispatch(w.p, "c1"); f = w.ho.claim(w.mid, "c1", "fixer")["fence"]; return w, f
def a01():
    w = prepared(); base = w.r1.consume_preview
    def il(*a, **k):
        w.ho.manual_takeover(w.mid, "c1", "gpt"); return base(*a, **k)
    w.r1.consume_preview = il; w.disp.dispatch(w.p, "c1")
    return w.transport.calls > 0, {"calls": w.transport.calls, "state": w.store.contact(w.mid, "c1")["state"]}
test("A01", a01)
def a02():
    w = prepared(); base = w.r1.claim
    def il(*a, **k):
        r = base(*a, **k); w.ho.cancel(w.mid, "valmont"); return r
    w.r1.claim = il; w.disp.dispatch(w.p, "c1")
    return w.transport.calls > 0, {"calls": w.transport.calls, "mission": w.store.mission(w.mid)["state"]}
test("A02", a02)
def a03():
    w, f = active(); ex = w.executor(); before = w.transport.calls
    w.ho.ingest_inbound(route(1), "i1", 1, "Sim")
    def decide(_):
        w.revise(acoes_permitidas=[]); return {"type": "ask_question", "parts": ["Qual seria o prazo?"]}
    ret = ex.step(w.mid, "c1", "fixer", f, decide)
    return w.transport.calls > before, {"before": before, "after": w.transport.calls}
test("A03", a03)
def a04():
    w, f = active(); ex = w.executor(); before = w.transport.calls
    w.ho.ingest_inbound(route(1), "i1", 1, "Sim")
    def decide(_):
        ex.step(w.mid, "c1", "fixer", f, lambda _: {"type": "ask_question", "parts": ["Qual o prazo?"]})
        return {"type": "ask_question", "parts": ["Qual a duracao?"]}
    ex.step(w.mid, "c1", "fixer", f, decide)
    return w.transport.calls - before > 1, {"followup_calls": w.transport.calls - before}
test("A04", a04)
def a05():
    w, f = active(); w.ho.ingest_inbound(route(1), "i1", 1, "Nao fazemos esse servico.")
    try:
        w.ho.close(w.mid, "c1", [{"kind": "quote_obtained", "ref": "i1"}], "quote_obtained", owner="fixer", fence=f)
    except Exception:
        pass
    return w.store.contact(w.mid, "c1")["state"] == "DONE", {"state": w.store.contact(w.mid, "c1")["state"]}
test("A05", a05)
def a06():
    w, f = active(); ex = w.executor(); w.transport.mode = "partial"
    w.ho.ingest_inbound(route(1), "i1", 1, "Sim")
    ex.step(w.mid, "c1", "fixer", f, lambda _: {"type": "ask_question", "parts": ["Qual o prazo?", "Pode ser hoje?"]})
    state = w.store.contact(w.mid, "c1")["state"]; w.transport.mode = "ok"; before = w.transport.calls
    w.ho.ingest_inbound(route(1), "i2", 2, "Qual deles?")
    ex.step(w.mid, "c1", "fixer", f, lambda _: {"type": "ask_question", "parts": ["Qual a duracao?"]})
    return w.transport.calls > before, {"state_after_partial": state, "new_calls": w.transport.calls - before}
test("A06", a06)
def a07():
    w = World(); w.mission(1)
    p = MX.build_plan(w.r1, w.guards, mission_id=w.mid, task_id=w.tid, task_rev=1, basis_hash=w.taskview["basis_hash"], template=["Qual o prazo?"],
                      destinations=[{"ckey": "g1", "route": "123456-789@g.us", "nome": "Grupo"}], now=w.clock())
    return bool(p["manifests"]), {"manifests": len(p["manifests"])}
test("A07", a07)
def a08():
    w, f = active(); ex = w.executor(); before = w.transport.calls; base = w.guards.check
    w.guards.check = lambda rt, ck, tid: ["vinculo_revogado"] if tid == w.tid else base(rt, ck, tid)
    w.ho.ingest_inbound(route(1), "i1", 1, "Sim")
    ex.step(w.mid, "c1", "fixer", f, Q1)
    return w.transport.calls > before, {"calls_after": w.transport.calls - before}
test("A08", a08)
def a09():
    w, f = active(); ex = w.executor(); before = w.transport.calls
    w.ho.ingest_inbound(route(1), "i1", 1, "Conseguimos fazer.")
    ex.step(w.mid, "c1", "fixer", f, lambda _: {"type": "ask_question", "parts": ["Pode comecar o servico, fico com a peca."]})
    return w.transport.calls > before, {"calls_after": w.transport.calls - before, "validator": P.validate_outbound(["Pode comecar o servico, fico com a peca."])}
test("A09", a09)
def a10():
    w = World(); w.mission(1)
    p = MX.build_plan(w.r1, w.guards, mission_id=w.mid, task_id=w.tid + 100, task_rev=1, basis_hash=w.taskview["basis_hash"], template=["Qual o prazo?"], destinations=w.contacts, now=w.clock())
    try:
        w.approve(p); ret = w.disp.dispatch(p, "c1")
    except Exception as e:
        ret = "recusado:" + type(e).__name__
    return w.transport.calls > 0, {"mission_task": w.tid, "plan_task": p["task_id"], "calls": w.transport.calls, "result": str(ret)[:80]}
test("A10", a10)
def a11():
    w, f = active(); ex = w.executor(); w.guards.set(route(1), "silencio")
    w.ho.ingest_inbound(route(1), "i1", 1, "Sim"); ex.step(w.mid, "c1", "fixer", f, Q1)
    return w.store.inbound(w.mid, "c1")[0]["status"] == "processed", {"inbound_status": w.store.inbound(w.mid, "c1")[0]["status"]}
test("A11", a11)
def a12():
    w = World(); w.mission(1, extra={"prazo": "2026-01-01T00:00:00-03:00"}); w.plan(); w.approve(); w.disp.dispatch(w.p, "c1")
    return w.transport.calls > 0, {"calls": w.transport.calls}
test("A12", a12)
def a13():
    w, f = active(); ex = w.executor(); before = w.transport.calls
    w.ho.ingest_inbound(route(1), "i1", 1, "Sim"); base = w.store.update_contact
    def after(*a, **k):
        ret = base(*a, **k)
        if (k.get("event") or ("",))[0] == "followup_reserved":
            w.flag_values["handoff"] = False
        return ret
    w.store.update_contact = after
    try:
        ex.step(w.mid, "c1", "fixer", f, Q1)
    except Exception:
        pass
    return w.transport.calls > before, {"calls_after": w.transport.calls - before}
test("A13", a13)
def a14():
    w = World(); w.mission(1, extra={"criterio_conclusao": "obter orcamento"}); w.plan(); w.approve(); w.disp.dispatch(w.p, "c1")
    f = w.ho.claim(w.mid, "c1", "fixer")["fence"]; cid = w.store.contact(w.mid, "c1")["data"]["attempt"]
    try:
        w.ho.close(w.mid, "c1", [{"kind": "delivered", "ref": cid}], "delivered", owner="fixer", fence=f)
    except Exception:
        pass
    return w.store.contact(w.mid, "c1")["state"] == "DONE", {"state": w.store.contact(w.mid, "c1")["state"]}
test("A14", a14)
def a15():
    w = World(); w.mission(2); w.plan(); base = w.store.update_contact
    def boom(mid, ck, *a, **k):
        if ck == "c2" and k.get("state") == "APPROVED":
            raise RuntimeError("crash")
        return base(mid, ck, *a, **k)
    w.store.update_contact = boom
    try:
        w.approve()
    except RuntimeError:
        pass
    w.store.update_contact = base
    ret = w.disp.dispatch(w.p, "c1")
    return w.transport.calls == 1 and not w.store.events(w.mid, kind="matrix_approved"), {"calls": w.transport.calls}
test("A15", a15)
print(json.dumps(results, ensure_ascii=False, indent=1))
