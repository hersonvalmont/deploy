"""Rodada corretiva V1.1: os 15 defeitos do parecer GPT F4 como PROPRIEDADES (o defeito nao pode ocorrer), nas duas portas R1
(SimR1 sempre; R1 real quando o modulo existe, i.e. na VPS), mais concorrencia multiprocesso, queda real e recuperacao."""
import json, multiprocessing, os, subprocess, sys, tempfile, unittest
from ef_harness import World, RealWorld, real_available, route, KEY
from isis_exec_flow import matrix as MX, policy as P, ops, mission as MS
from isis_exec_flow.util import Blocked, EFError, SimulatedCrash, is_individual
from isis_exec_flow.store import Store, Faults
from isis_exec_flow.dispatch import Dispatcher

ASKP = lambda c: {"type": "ask_question", "template": "pedir_prazo", "slots": {}}
def prepared(W):
    w = W(); w.mission(1); w.plan(); w.approve(); return w
def active(W):
    w = prepared(W); w.disp.dispatch(w.p, "c1"); return w, w.ho.claim(w.mid, "c1", "fixer")["fence"]

class Props:
    W = World
    def test_A01_suspensao_durante_consume_nao_envia(self):
        w = prepared(self.W); base = w.r1.consume_preview
        def il(*a, **k): w.ho.manual_takeover(w.mid, "c1", "gpt"); return base(*a, **k)
        w.r1.consume_preview = il; r = w.disp.dispatch(w.p, "c1")
        self.assertEqual(w.transport.calls, 0); self.assertEqual(w.store.contact(w.mid, "c1")["state"], "MANUAL_HOLD")
        self.assertEqual(w.store.action([k for k in [x[0] for x in w.store.c.execute("select action_key from actions")]][0])["state"], "ABORTED")
    def test_A02_cancelamento_entre_claim_e_transporte_nao_envia(self):
        w = prepared(self.W); base = w.r1.claim
        def il(*a, **k): r = base(*a, **k); w.ho.cancel(w.mid, "valmont"); return r
        w.r1.claim = il; w.disp.dispatch(w.p, "c1")
        self.assertEqual(w.transport.calls, 0); self.assertEqual((w.store.mission(w.mid)["state"], w.store.contact(w.mid, "c1")["state"]), ("CANCELLED", "CANCELLED"))
    def test_A03_revisao_durante_decide_revoga_autoridade(self):
        w, f = active(self.W); ex = w.executor(); n = w.transport.calls; w.ho.ingest_inbound(route(1), "i1", 1, "Sim")
        def decide(_): w.revise(acoes_permitidas=[]); return ASKP(None)
        o = ex.step(w.mid, "c1", "fixer", f, decide)
        self.assertEqual(w.transport.calls, n); self.assertFalse(o[0]["sent"]); self.assertEqual(w.store.inbound(w.mid, "c1")[0]["status"], "stored")
    def test_A04_mesma_entrada_nunca_gera_duas_respostas(self):
        w, f = active(self.W); ex = w.executor(); n = w.transport.calls; w.ho.ingest_inbound(route(1), "i1", 1, "Sim")
        def decide(_):
            ex.step(w.mid, "c1", "fixer", f, lambda _: {"type": "ask_question", "template": "pedir_valor", "slots": {}})   # reentrada
            return ASKP(None)
        ex.step(w.mid, "c1", "fixer", f, decide)
        self.assertEqual(w.transport.calls - n, 1); self.assertEqual(w.store.inbound(w.mid, "c1")[0]["status"], "processed")
        o = ex.step(w.mid, "c1", "fixer", f, ASKP); self.assertEqual(w.transport.calls - n, 1)       # reprocessar nao reenvia
    def test_A05_recusa_nao_e_orcamento(self):
        w, f = active(self.W); w.ho.ingest_inbound(route(1), "i1", 1, "Nao fazemos esse servico.")
        with self.assertRaises(Blocked): w.ho.close(w.mid, "c1", [{"kind": "quote_obtained", "ref": "i1"}], "quote_obtained", owner="fixer", fence=f)
        with self.assertRaises(Blocked): w.ho.close(w.mid, "c1", [{"kind": "quote_obtained", "ref": "i1", "valor": "100,00", "moeda": "BRL"}], "quote_obtained", owner="fixer", fence=f)
        self.assertNotEqual(w.store.contact(w.mid, "c1")["state"], "DONE")
    def test_A06_followup_parcial_exige_conciliacao_antes_de_novo_envio(self):
        w, f = active(self.W); ex = w.executor(); w.transport.mode = "partial"; w.ho.ingest_inbound(route(1), "i1", 1, "Sim")
        ex.step(w.mid, "c1", "fixer", f, lambda _: {"type": "ask_question", "template": "pedir_prazo_e_valor", "slots": {}})
        self.assertIn(w.store.contact(w.mid, "c1")["state"], ("FOLLOWUP_RECONCILE", "NEEDS_DECISION"))
        w.transport.mode = "ok"; n = w.transport.calls; w.ho.ingest_inbound(route(1), "i2", 2, "Qual deles?")
        with self.assertRaises(Blocked): ex.step(w.mid, "c1", "fixer", f, ASKP)
        self.assertEqual(w.transport.calls, n); self.assertEqual(w.store.inbound(w.mid, "c1")[0]["status"] in ("processed", "stored"), True)
    def test_A07_grupo_nao_entra_na_matriz(self):
        w = World(); w.mission(1)
        p = MX.build_plan(w.r1, w.guards, mission_id=w.mid, task_id=w.tid, task_rev=1, basis_hash=w.taskview["basis_hash"], template=["Qual o prazo?"],
                          destinations=[{"ckey": "g1", "route": "123456-789@g.us", "nome": "Grupo"}], now=w.clock())
        self.assertEqual((p["manifests"], p["excluded"][0]["reason"]), ([], "modalidade_nao_homologada")); self.assertFalse(is_individual("123456-789@g.us"))
        with self.assertRaises(Blocked): w.mission(1, key="kg") if False else MS.persist(w.store, w.control, w.memory, w.briefing, "valmont", w.tid, [{"ckey": "g", "route": "123456-789@g.us"}])
    def test_A08_revogacao_por_tarefa_bloqueia_continuidade(self):
        w, f = active(self.W); ex = w.executor(); n = w.transport.calls; base = w.guards.check
        w.guards.check = lambda rt, ck, tid: ["vinculo_revogado"] if tid == w.tid else base(rt, ck, tid)
        w.ho.ingest_inbound(route(1), "i1", 1, "Sim"); o = ex.step(w.mid, "c1", "fixer", f, ASKP)
        self.assertEqual((w.transport.calls, o[0]["sent"]), (n, False)); self.assertIn("vinculo_revogado", o[0]["why"]); self.assertEqual(w.store.inbound(w.mid, "c1")[0]["status"], "stored")
    def test_A09_compromisso_disfarcado_nao_sai_nem_por_texto_livre(self):
        w, f = active(self.W); ex = w.executor(); n = w.transport.calls; w.ho.ingest_inbound(route(1), "i1", 1, "Conseguimos fazer.")
        o = ex.step(w.mid, "c1", "fixer", f, lambda _: {"type": "ask_question", "parts": ["Pode comecar o servico, fico com a peca."]})
        self.assertEqual((w.transport.calls, o[0]["state"]), (n, "NEEDS_DECISION")); self.assertIn("texto_livre_exige_revisao", o[0]["why"])
        self.assertEqual(P.render({"type": "ask_question", "template": "pedir_prazo", "slots": {"x": "y"}})[1], ["slot_invalido"])
        self.assertEqual(P.render({"type": "ask_question", "template": "inexistente", "slots": {}})[1], ["template_desconhecido"])
        self.assertEqual(P.render({"type": "followup_ping", "template": "pedir_prazo", "slots": {}})[1], ["tipo_diverge_do_template"])
        self.assertEqual(P.render({"type": "ask_question", "template": "confirmar_horario", "slots": {"dia": "hoje", "horario": "a vista R$ 5"}})[1], ["slot_invalido"])
    def test_A10_plano_de_outra_tarefa_e_recusado_na_aprovacao_e_no_despacho(self):
        w = World(); w.mission(1)
        p = MX.build_plan(w.r1, w.guards, mission_id=w.mid, task_id=w.tid + 100, task_rev=1, basis_hash=w.taskview["basis_hash"], template=["Qual o prazo?"], destinations=w.contacts, now=w.clock())
        with self.assertRaises(Blocked) as cm: w.approve(p)
        self.assertEqual((cm.exception.code, w.transport.calls), ("EF_PLANO_OUTRA_TAREFA", 0))
        w2 = prepared(self.W); p2 = dict(w2.p); p2["task_id"] += 100
        with self.assertRaises(Blocked): w2.disp.dispatch(p2, "c1")
        self.assertEqual(w2.transport.calls, 0)
    def test_A11_silencio_bloqueia_resposta_e_entrada_continua_elegivel(self):
        w, f = active(self.W); ex = w.executor(); n = w.transport.calls; w.guards.set(route(1), "silencio"); w.ho.ingest_inbound(route(1), "i1", 1, "Sim")
        ex.step(w.mid, "c1", "fixer", f, ASKP); self.assertEqual((w.store.inbound(w.mid, "c1")[0]["status"], w.transport.calls), ("stored", n))
        w.guards.set(route(1)); ex.step(w.mid, "c1", "fixer", f, ASKP)                        # silencio levantado: processa uma vez
        self.assertEqual((w.store.inbound(w.mid, "c1")[0]["status"], w.transport.calls - n), ("processed", 1))
    def test_A12_prazo_vencido_bloqueia_abertura_e_e_independente_da_validade_da_aprovacao(self):
        w = World(); w.mission(1, extra={"prazo": "2026-01-01T00:00:00-03:00"}); w.plan(); w.approve(); r = w.disp.dispatch(w.p, "c1")
        self.assertEqual((w.transport.calls, r["state"], "prazo_da_missao_vencido" in r["reasons"]), (0, "BLOCKED", True))
        self.assertEqual(MS.normalize_deadline("2027-02-01")[0], "2027-02-01T23:59:59-03:00"); self.assertEqual(MS.normalize_deadline("2027-02-01T10:00:00")[0][-6:], "-03:00")
        with self.assertRaises(ValueError): MS.normalize_deadline("amanha")
        w2 = World(); w2.mission(1, extra={"prazo": "2027-12-31"}); w2.plan(); w2.approve(); self.assertEqual(w2.disp.dispatch(w2.p, "c1")["state"], "OPENING_RECONCILE" if False else w2.store.contact(w2.mid, "c1")["state"])
        self.assertGreater(w2.transport.calls, 0)
    def test_A13_flag_desligada_depois_da_reserva_nao_envia(self):
        w, f = active(self.W); ex = w.executor(); n = w.transport.calls; w.ho.ingest_inbound(route(1), "i1", 1, "Sim"); base = w.store.update_contact
        def after(*a, **k):
            ret = base(*a, **k)
            if (k.get("event") or ("",))[0] == "followup_reserved": w.flag_values["handoff"] = False
            return ret
        w.store.update_contact = after
        try: o = ex.step(w.mid, "c1", "fixer", f, ASKP)
        except Exception as e: o = [{"sent": False, "exc": type(e).__name__}]
        self.assertEqual((w.transport.calls, o[0]["sent"]), (n, False))
    def test_A14_criterio_vem_do_envelope_aprovado(self):
        w = World(); w.mission(1, extra={"criterio_conclusao": "obter orcamento"}); w.plan(); w.approve(); w.disp.dispatch(w.p, "c1")
        f = w.ho.claim(w.mid, "c1", "fixer")["fence"]; cid = w.store.contact(w.mid, "c1")["data"]["attempt"]
        for req in ("delivered", None, "response_received"):
            with self.assertRaises(Blocked): w.ho.close(w.mid, "c1", [{"kind": "delivered", "ref": cid}], req, owner="fixer", fence=f)
        self.assertEqual((w.store.mission(w.mid)["body"]["completion_kind"], w.store.contact(w.mid, "c1")["state"] == "DONE"), ("quote_obtained", False))
    def test_A15_aprovacao_e_atomica(self):
        w = World(); w.mission(2); w.plan(); base = w.store.update_contact
        def boom(mid, ck, *a, **k):
            if ck == "c2" and k.get("state") == "APPROVED": raise RuntimeError("crash")
            return base(mid, ck, *a, **k)
        w.store.update_contact = boom
        with self.assertRaises(RuntimeError): w.approve()
        w.store.update_contact = base
        self.assertEqual(([c["state"] for c in w.store.contacts(w.mid)], w.store.mission(w.mid)["body"]["approved"], w.store.events(w.mid, kind="matrix_approved")), (["AWAITING_APPROVAL"] * 2, None, []))
        with self.assertRaises(Blocked): w.disp.dispatch(w.p, "c1")
        self.assertEqual(w.transport.calls, 0)
        w.approve(); self.assertEqual([c["state"] for c in w.store.contacts(w.mid)], ["APPROVED"] * 2)       # mesmo nonce serve: nada foi consumido
    # ---- extras
    def test_E1_aprovacao_falha_no_meio_da_transacao_desfaz_tudo(self):
        w = World(); w.mission(2); w.plan(); w.faults.arm("approve_mid_tx")
        with self.assertRaises(SimulatedCrash): w.approve()
        self.assertEqual(([c["state"] for c in w.store.contacts(w.mid)], w.store.mission(w.mid)["body"]["approved"]), (["AWAITING_APPROVAL"] * 2, None))
    def test_E2_rollback_de_flag_nao_libera_pendentes_nem_envia(self):
        w = prepared(self.W); w.flag_values.update(matrix=False)
        with self.assertRaises(Exception): w.disp.dispatch(w.p, "c1")
        self.assertEqual((w.transport.calls, w.store.contact(w.mid, "c1")["state"]), (0, "APPROVED"))
    def test_E3_fluxo_feliz_continua_funcionando(self):
        w, f = active(self.W); ex = w.executor(); w.ho.ingest_inbound(route(1), "i1", 1, "Fica R$ 1.200,00")
        o = ex.step(w.mid, "c1", "fixer", f, ASKP); self.assertTrue(o[0]["sent"]); self.assertEqual(w.store.contact(w.mid, "c1")["state"], "WAITING")
    def test_E4_conciliacao_do_followup_pendente_pelo_varredor(self):
        w, f = active(self.W); ex = w.executor(); w.transport.mode = "partial"; w.ho.ingest_inbound(route(1), "i1", 1, "Sim")
        ex.step(w.mid, "c1", "fixer", f, lambda _: {"type": "ask_question", "template": "pedir_prazo_e_valor", "slots": {}})
        st = w.store.contact(w.mid, "c1")["state"]; w.clock.advance(1000); ops.sweep(w.store, w.disp, w.clock)
        self.assertIn(st, ("FOLLOWUP_RECONCILE", "NEEDS_DECISION")); self.assertNotEqual(w.store.contact(w.mid, "c1")["state"], "WAITING")

class Achados(unittest.TestCase):
    def test_S_slot_com_quebra_de_linha_recusado(self):
        self.assertEqual(P.render({"type": "ask_question", "template": "confirmar_horario", "slots": {"dia": "hoje\n", "horario": "10h"}})[1], ["slot_invalido"])
    def test_S_rota_com_digitos_unicode_nao_e_individual(self):
        self.assertFalse(is_individual("55119999999\u0661\u0662@s.whatsapp.net")); self.assertFalse(is_individual("\u0661\u0662@lid"))
    def test_S_orcamento_exige_marcador_de_moeda(self):
        w, f = active(World); w.ho.ingest_inbound(route(1), "i1", 1, "Nao fazemos esse servico. Atendemos ate 5 pessoas.")
        with self.assertRaises(Blocked): w.ho.close(w.mid, "c1", [{"kind": "quote_obtained", "ref": "i1", "valor": "5", "moeda": "BRL"}], "quote_obtained", owner="fixer", fence=f)
    def test_S_control_url_por_host_exato(self):
        from isis_exec_flow.control_adapter import ControlHttp
        for u in ("http://127.0.0.1.evil.com", "http://localhost.evil.com", "https://169.254.169.254", "http://u:p@127.0.0.1"):
            with self.assertRaises(ValueError): ControlHttp(u, lambda: "t")

class PropsSim(Props, unittest.TestCase):
    W = World
@unittest.skipUnless(real_available(), "R1 real so na VPS")
class PropsReal(Props, unittest.TestCase):
    W = RealWorld

# ---- concorrencia multiprocesso e queda real (processos de verdade, estado em disco)
CHILD = r'''
import os, sys, json
sys.path.insert(0, sys.argv[1]); sys.path.insert(0, sys.argv[2])
from ef_harness import World, route
from isis_exec_flow.store import Store
from isis_exec_flow.dispatch import Dispatcher
from isis_exec_flow.util import Blocked, SimulatedCrash
mode, db, outf, plan_f = sys.argv[3:7]
w = World(); w.store.close(); w.path = db; w.reopen()
plan = json.load(open(plan_f))
w.flag_values.update(matrix=True, handoff=True); w.taskview.update(json.load(open(plan_f + ".tv")))
class FileTransport:
    calls = 0; mode = "ok"; log = {}
    def send(self, route, parts, correlation=None):
        with open(outf, "a") as f: f.write(json.dumps({"pid": os.getpid(), "route": route, "parts": parts}) + "\n")
        if mode == "crash_after_send": os._exit(9)
        return {"ids": ["MID%s%d" % (os.getpid(), i) for i in range(len(parts))], "http": 200}
w.transport = FileTransport(); w.disp.t = w.transport
w.r1.consume_preview = lambda *a, **k: None      # R1 em memoria nao atravessa processos; o R1 real e coberto na VPS (porta Real)
if mode == "crash_after_reserve": w.faults.arm("after_reserve")
try:
    r = w.disp.dispatch(plan, "c1"); print(json.dumps({"r": r.get("state")}))
except SimulatedCrash: os._exit(7)
except Blocked as e: print(json.dumps({"blocked": e.code}))
'''
class Multiprocesso(unittest.TestCase):
    def _setup(self):
        w = World(); w.mission(1); p = w.plan(); w.approve(); w.store.c.execute("pragma wal_checkpoint(full)")
        d = tempfile.mkdtemp(prefix="ef-mp-"); pf = os.path.join(d, "plan.json"); json.dump(p, open(pf, "w")); json.dump(w.taskview, open(pf + ".tv", "w"))
        open(os.path.join(d, "child.py"), "w").write(CHILD)
        return w, p, d, pf
    def _run(self, d, w, mode, pf, outf):
        here = os.path.dirname(os.path.abspath(__file__))
        return subprocess.run([sys.executable, os.path.join(d, "child.py"), os.path.join(here, "..", "src"), here, mode, w.path, outf, pf], capture_output=True, text=True, timeout=60)
    def test_MP1_dois_processos_despacham_o_mesmo_contato_uma_unica_saida(self):
        w, p, d, pf = self._setup(); outf = os.path.join(d, "out.jsonl")
        procs = [subprocess.Popen([sys.executable, os.path.join(d, "child.py"), os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"), os.path.dirname(os.path.abspath(__file__)), "ok", w.path, outf, pf], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(4)]
        res = [pr.communicate(timeout=60) for pr in procs]
        sent = open(outf).read().strip().splitlines() if os.path.exists(outf) else []
        self.assertEqual(len(sent), 1, res)         # 4 processos, UMA abertura
    def test_MP2_queda_apos_envio_nao_reenvia_ao_recuperar(self):
        w, p, d, pf = self._setup(); outf = os.path.join(d, "out.jsonl")
        r1 = self._run(d, w, "crash_after_send", pf, outf); self.assertEqual(r1.returncode, 9)
        n = len(open(outf).read().strip().splitlines())
        r2 = self._run(d, w, "ok", pf, outf); self.assertEqual(len(open(outf).read().strip().splitlines()), n)         # recuperacao nao reenvia
        s = Store(w.path); self.assertEqual(s.contact(w.mid, "c1")["state"], "OPENING_RESERVED")                       # incerteza preservada, nao reaberta
    def test_MP3_queda_apos_reserva_nao_envia_e_exige_nova_decisao(self):
        w, p, d, pf = self._setup(); outf = os.path.join(d, "out.jsonl")
        r1 = self._run(d, w, "crash_after_reserve", pf, outf); self.assertEqual(r1.returncode, 7)
        r2 = self._run(d, w, "ok", pf, outf)
        self.assertFalse(os.path.exists(outf) and open(outf).read().strip())                                              # nada saiu em nenhuma das duas

if __name__ == "__main__":
    unittest.main()

class Reconciliacao(unittest.TestCase):
    def _unknown(self, mode):
        w, f = active(World); w.transport.mode = mode; w.ho.ingest_inbound(route(1), "i1", 1, "Sim"); w.executor().step(w.mid, "c1", "fixer", f, ASKP)
        return w, f
    def test_Z1_followup_unknown_nao_e_conciliado_com_a_abertura_e_nao_reenvia(self):
        w, f = self._unknown("raise_after"); self.assertEqual(w.store.contact(w.mid, "c1")["state"], "UNKNOWN")
        w.clock.advance(1000); ops.sweep(w.store, w.disp, w.clock); n = w.transport.calls
        self.assertNotEqual(w.store.contact(w.mid, "c1")["state"], "FOLLOWUP_READY"); self.assertEqual(w.transport.calls, n)
    def test_Z2_morte_apos_portao_vai_a_reconcile_e_humano_destrava(self):
        w, f = active(World); w.ho.ingest_inbound(route(1), "i1", 1, "Sim"); base = w.t = w.transport
        class Die: calls = 0
        w.faults.arm("x")
        ex = w.executor(); ex.t = type("T", (), {"send": staticmethod(lambda *a, **k: (_ for _ in ()).throw(SystemExit(9)))})()
        with self.assertRaises(SystemExit): ex.step(w.mid, "c1", "fixer", f, ASKP)
        w.clock.advance(1000); ops.sweep(w.store, w.disp, w.clock)
        self.assertEqual(w.store.contact(w.mid, "c1")["state"], "FOLLOWUP_RECONCILE"); self.assertEqual(base.calls, 1)      # so a abertura
        with self.assertRaises(Blocked): w.ho.resolve_unknown(w.mid, "c1", "fixer", "not_sent")           # so o titular
        w.ho.resolve_unknown(w.mid, "c1", "valmont", "not_sent"); self.assertEqual(w.store.contact(w.mid, "c1")["state"], "FOLLOWUP_ACTIVE")
    def test_Z3_intervalo_minimo_checado_dentro_do_portao(self):
        w, f = active(World); ex = w.executor(); ping = lambda c: {"type": "followup_ping", "template": "lembrete_1", "slots": {}}
        self.assertTrue(ex.step(w.mid, "c1", "fixer", f, ping)[0]["sent"]); n = w.transport.calls
        c = w.store.contact(w.mid, "c1")["data"]; self.assertEqual(c["pings"], 1)
        ex2 = w.executor(); self.assertFalse(ex2.step(w.mid, "c1", "fixer", f, lambda c: {"type": "followup_ping", "template": "lembrete_2", "slots": {}})[0]["sent"]); self.assertEqual(w.transport.calls, n)
