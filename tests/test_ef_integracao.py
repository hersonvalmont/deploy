"""Integracao em staging (sem rede externa, sem efeito real): rota oficial (stub com a CLI real), Control HTTP local, outbox de memoria,
aprovacao Ed25519. Contrato do script REAL e conferido estaticamente (so --help / AST) quando existe na VPS."""
import ast, http.server, json, os, sys, tempfile, threading, unittest
from ef_harness import World, route, KEY
from isis_exec_flow.ports import ScriptRoutePort, PROD_SCRIPT
from isis_exec_flow.control_adapter import ControlHttp
from isis_exec_flow.memory_adapter import OutboxMemory
from isis_exec_flow import approval_channel as AC, matrix as MX
from isis_exec_flow.dispatch import Dispatcher
from isis_exec_flow.util import Blocked, EFError
HERE = os.path.dirname(os.path.abspath(__file__)); STUB = os.path.join(HERE, "stub_enviar_whatsapp.py")

def world_with_route(mode=None):
    w = World(); st = os.path.join(w.tmp, "stub.json"); env = {"STUB_STATE": st}
    if mode: env["STUB_MODE"] = mode
    port = ScriptRoutePort(STUB, env=env); w.r1 = w.transport = port; w.reopen(); return w, port, st

class Rota(unittest.TestCase):
    def test_R1_fluxo_completo_pela_rota_oficial_com_um_unico_executor(self):
        w, port, st = world_with_route(); w.mission(1); w.plan(); w.approve(); r = w.disp.dispatch(w.p, "c1")
        self.assertEqual(r["state"], "FOLLOWUP_READY"); S = json.load(open(st)); self.assertEqual(len(S["sent"]), 2)
        self.assertTrue(all("--r1-direto" in c for c in port.calls)); f = w.ho.claim(w.mid, "c1", "fixer")["fence"]
        w.ho.ingest_inbound(route(1), "i1", 1, "Sim"); o = w.executor().step(w.mid, "c1", "fixer", f, lambda _: {"type": "ask_question", "template": "pedir_prazo", "slots": {}})
        self.assertTrue(o[0]["sent"]); self.assertEqual(len(json.load(open(st))["sent"]), 3)
    def test_R2_ack500_vira_unknown_sem_reenvio(self):
        w, port, st = world_with_route("ack500"); w.mission(1); w.plan(); w.approve(); r = w.disp.dispatch(w.p, "c1")
        self.assertEqual(r["state"], "UNKNOWN"); n = len(port.calls)
        with self.assertRaises(Blocked): w.disp.dispatch(w.p, "c1")
        self.assertEqual(len(port.calls), n)
    def test_R3_rota_de_producao_e_recusada_em_staging(self):
        with self.assertRaises(EFError) as cm: ScriptRoutePort(PROD_SCRIPT)
        self.assertEqual(cm.exception.code, "EF_ROTA_PRODUCAO_RECUSADA")
    def test_R4_previa_de_uso_unico_na_rota(self):
        w, port, st = world_with_route(); aid = port.save_preview(route(1), 5, ["Oi"]); c = port.reserve(5, route(1), ["Oi"], aid)
        self.assertEqual(port.send(route(1), ["Oi"], c)["ids"], ["STUB0001"]); c2 = port.reserve(5, route(1), ["Oi"], aid)
        self.assertEqual(port.send(route(1), ["Oi"], c2)["ids"], [])                      # previa ja consumida: nada sai
    def test_R5_contrato_do_script_real(self):
        if not os.path.exists(PROD_SCRIPT): self.skipTest("script real so na VPS")
        src = open(PROD_SCRIPT).read(); tree = ast.parse(src); flags = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.startswith("--")}
        for f in ("--para", "--texto-stdin", "--dry-run", "--tarefa", "--r1-direto", "--r1-aprovacao-id", "--esperado"): self.assertIn(f, flags)

class FakeControl(http.server.BaseHTTPRequestHandler):
    seen = []
    def log_message(self, *a): pass
    def do_POST(self):
        n = int(self.headers.get("content-length", 0)); body = json.loads(self.rfile.read(n)); FakeControl.seen.append((self.path, self.headers.get("idempotency-key"), body))
        mode = self.server.mode
        if mode == "500": self.send_response(500); self.end_headers(); return
        ack = {"ok": mode != "naoack", "idempotency_key": self.headers.get("idempotency-key") if mode != "eco_errado" else "outro"}
        self.send_response(200); self.send_header("content-type", "application/json"); self.end_headers(); self.wfile.write(json.dumps(ack).encode())

class Control(unittest.TestCase):
    def _srv(self, mode):
        s = http.server.HTTPServer(("127.0.0.1", 0), FakeControl); s.mode = mode; threading.Thread(target=s.serve_forever, daemon=True).start(); self.addCleanup(s.shutdown)
        return ControlHttp("http://127.0.0.1:%d" % s.server_port, lambda: "tok-sintetico")
    def test_C1_ack_verificado(self):
        c = self._srv("ok"); c.save_briefing(7, 1, {"hash": "h"}); self.assertEqual(FakeControl.seen[-1][0], "/tasks/7/context")
    def test_C2_sem_ack_ou_eco_errado_ou_500_bloqueia_abertura(self):
        for m in ("naoack", "eco_errado", "500"):
            with self.subTest(m):
                c = self._srv(m); w = World(); base = w.control
                class Comp:                                   # tarefas simuladas (staging); persistencia do briefing pelo adaptador HTTP real
                    find_by_key, create_task, save_briefing = base.find_by_key, base.create_task, c.save_briefing
                w.control = Comp()
                with self.assertRaises(Blocked) as cm: w.mission(1)
                self.assertEqual(cm.exception.code, "EF_PERSISTENCIA")
    def test_C3_url_externa_http_recusada(self):
        with self.assertRaises(ValueError): ControlHttp("http://exemplo.invalid", lambda: "t")

class Memoria(unittest.TestCase):
    def test_M1_outbox_sobrevive_a_indisponibilidade_e_e_idempotente(self):
        got = []; fail = [True]
        def sink(k, f):
            if fail[0]: raise RuntimeError("fora")
            got.append(k)
        m = OutboxMemory(os.path.join(tempfile.mkdtemp(), "o.db"), sink); m.save({"fact": "x"}); m.save({"fact": "x"})
        self.assertEqual((m.pending(), got), (1, [])); fail[0] = False; self.assertEqual(m.flush(), 1); self.assertEqual((m.pending(), len(got)), (0, 1))

class Aprovacao(unittest.TestCase):
    def test_P1_ed25519_agente_so_tem_chave_publica(self):
        w = World(); w.mission(1); w.plan(); signer = AC.ChannelSigner(); w.approvals.verifier = AC.verifier_from_pem(signer.public_pem())
        a = {"actor": "valmont", "authenticated": True, "channel": "authenticated_ui", "nonce": "n1", "plan_hash": w.p["hash"]}
        forged = {**a, "sig": "00" * 64}
        with self.assertRaises(Blocked): w.approvals.approve(w.p, forged)
        with self.assertRaises(Blocked): w.approvals.approve(w.p, {**a, "sig": w.auth()["sig"]})                # HMAC antigo nao vale com verificador publico
        a["sig"] = signer.sign(a); self.assertEqual(w.approvals.approve(w.p, a)["human_actions"], 1)
        self.assertFalse(hasattr(w.approvals.verifier, "_k"))
if __name__ == "__main__": unittest.main()
