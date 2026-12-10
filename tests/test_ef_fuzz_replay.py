"""F3: fuzz com invariantes, replay anonimizado do caso #2451 e provas de isolamento. Sintetico; nenhum contato real."""
import ast, os, random, socket, unittest
import ef_harness as H
from ef_harness import World, route
from isis_exec_flow import briefing as BR, matrix as MX
from isis_exec_flow.util import Blocked, EFError, SimulatedCrash, Disabled, Conflict

SRC = os.path.join(os.path.dirname(__file__), "..", "src", "isis_exec_flow")

class Fuzz(unittest.TestCase):
    def test_invariantes_sob_falhas_aleatorias(self):
        """300 execucoes: modo de transporte, evidencia, queda em ponto aleatorio, trava surgindo apos o OK, relogio.
        Invariantes: (1) so rotas do plano aprovado recebem; (2) no maximo uma tentativa R1 por contato;
        (3) nunca mais baloes que o aprovado por contato; (4) pronto para handoff so com evidencia R1 integra;
        (5) reconciliar/redespachar nunca aumenta o numero de envios."""
        rnd = random.Random(20261210)
        modes = ["ok"] * 5 + ["ack500_sent", "ack500_notsent", "partial", "dup_ids", "raise_before", "raise_after"]
        evs = ["delivered"] * 4 + ["server_only", "wrong_hash", "none"]
        points = [None] * 3 + ["after_handoff_prepare", "after_reserve", "after_send", "after_ledger"]
        for i in range(300):
            w = World(); n = rnd.randint(1, 4); w.mission(n); w.transport.mode, w.transport.evidence = rnd.choice(modes), rnd.choice(evs)
            sel = {c["ckey"] for c in w.contacts if rnd.random() > 0.2} or {"c1"}
            p = w.plan(selected=sel); w.approve(); aprovadas = {m["route"] for m in p["manifests"]}
            if rnd.random() < 0.3: w.guards.set(route(rnd.randint(1, n)), "veto")
            for c in w.contacts:
                pt = rnd.choice(points)
                if pt: w.faults.arm(pt)
                try: w.disp.dispatch(p, c["ckey"])
                except (SimulatedCrash, Blocked, Disabled, Conflict, EFError): w.reopen()
                w.faults.armed.clear()
            sent0 = w.transport.count()
            for _ in range(rnd.randint(0, 3)):
                w.clock.advance(rnd.choice([0, 30, 121, 2000]))
                for c in w.contacts:
                    w.disp.reconcile(w.mid, c["ckey"])
                    try: w.disp.dispatch(p, c["ckey"])
                    except (Blocked, Disabled): pass
            self.assertEqual(w.transport.count(), sent0, "iter %d: reconciliar/redespachar enviou de novo" % i)
            self.assertTrue({s["route"] for s in w.transport.sent} <= aprovadas, "iter %d: rota nao aprovada" % i)
            for r in aprovadas:
                self.assertLessEqual(w.transport.count(r), 2, "iter %d: baloes a mais" % i)
            self.assertLessEqual(len(w.r1.attempts), len(aprovadas))
            for c in w.store.contacts(w.mid):
                if c["state"] in ("FOLLOWUP_READY", "FOLLOWUP_ACTIVE"):
                    self.assertIn(w.r1.state(c["data"]["attempt"]), ("INTEGRO_ENTREGUE", "INTEGRO_CONVERSA_PROPRIA"), "iter %d" % i)
    def test_fuzz_texto_de_balao(self):
        """Caracteres proibidos pelo R1 nunca passam a matriz, em qualquer posicao."""
        rnd = random.Random(7); w = World(); w.mission(1)
        for _ in range(120):
            bad = rnd.choice(["—", "–", "\\n", "\r", "R1_APROVADO_JSON"]); base = list("Ola tudo bem com voce")
            base.insert(rnd.randint(0, len(base)), bad)
            with self.assertRaises(EFError): w.plan(template=["".join(base)])
    def test_fuzz_aprovacao_ruidosa_nunca_aprova(self):
        rnd = random.Random(11); w = World(); w.mission(1); p = w.plan(); ok = w.auth()
        for _ in range(200):
            a = dict(ok); k = rnd.choice(["authenticated", "actor", "channel", "nonce", "plan_hash"])
            a[k] = rnd.choice([None, False, "", 0] if k == "nonce" else [None, False, "", "x", 0, "gpt", "chat", "0" * 64])
            with self.assertRaises(Blocked): w.approvals.approve(p, a)
        self.assertEqual(w.store.contact(w.mid, "c1")["state"], "AWAITING_APPROVAL")

class Replay2451(unittest.TestCase):
    """Replay ANONIMIZADO e sintetico dos fatos da especificacao (nenhum fornecedor, telefone ou tarefa real)."""
    def test_correcao_de_pedra_e_confirmacao_para_contato_nao_verificado(self):
        w = World(); w.mission(2, objetivo="Orcamento de anel (Loja A e Loja B)", extra={"escopo": "diamante", "restricoes": "unidade A"})
        w.plan(); w.approve()
        # 07/12: correcao para moissanita = revisao material; a aprovacao anterior deixa de valer
        rev2 = w.revise(escopo="moissanita"); self.assertTrue(rev2.material_change)
        r = w.disp.dispatch(w.p, "c1"); self.assertEqual((r["state"], "briefing_alterado" in r["reasons"]), ("BLOCKED", True))
        # revisao material: plano anterior substituido na MESMA missao, nova previa e nova aprovacao
        self.assertEqual(MX.supersede(w.store, w.mid, "correcao para moissanita"), 2)
        w.plan(template=["Oi {nome}, tudo bem?", "Preciso de orcamento de anel com moissanita."]); w.approve(nonce="n2")
        # 08/12: reconfirmacao iria para destinatario diferente do contato verificado da unidade: trava de identidade prevalece
        w.guards.set(route(1), "identidade_ambigua")
        r = w.disp.dispatch(w.p, "c1"); self.assertEqual((r["state"], r["reasons"]), ("BLOCKED", ["identidade_ambigua"]))
        self.assertEqual(w.transport.count(route(1)), 0)
        self.assertEqual(w.disp.dispatch(w.p, "c2")["state"], "FOLLOWUP_READY")
        self.assertTrue(all(s["route"] != route(1) for s in w.transport.sent))

class Isolamento(unittest.TestCase):
    def test_pacote_nao_importa_transporte_real(self):
        proibidos = {"socket", "requests", "urllib", "http", "subprocess", "smtplib", "ftplib", "ssl", "asyncio", "aiohttp", "httpx", "os.system"}
        achados = []
        ADAPTADORES = {"ports.py": {"subprocess"}, "control_adapter.py": {"urllib"}}      # allowlist NOMEADA: so as portas de integracao, so esses modulos
        for fn in os.listdir(SRC):
            if fn.endswith(".py"):
                for n in ast.walk(ast.parse(open(os.path.join(SRC, fn)).read())):
                    mods = [a.name for a in n.names] if isinstance(n, ast.Import) else ([n.module or ""] if isinstance(n, ast.ImportFrom) else [])
                    achados += [(fn, m) for m in mods if m.split(".")[0] in proibidos and m.split(".")[0] not in ADAPTADORES.get(fn, ())]
        self.assertEqual(achados, [])
    def test_rede_bloqueada_no_harness(self):
        orig = socket.socket.connect
        socket.socket.connect = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("rede bloqueada no harness"))
        try:
            with self.assertRaises(RuntimeError): socket.create_connection(("127.0.0.1", 9), timeout=1)
            w = World(); w.ready(2)                                                 # fluxo completo funciona sem rede
            self.assertEqual(w.transport.count(), 4)
        finally:
            socket.socket.connect = orig
    def test_aprovar_plano_novo_nao_reabre_contato_ja_despachado(self):
        w = World(); w.ready(1); n = w.transport.count()
        w.plan(template=["Outro texto", "Segundo balao"])
        with self.assertRaises(Blocked) as cm: w.approve(nonce="n9")
        self.assertEqual(cm.exception.code, "EF_CONTATO_NAO_AGUARDA")
        self.assertEqual(MX.supersede(w.store, w.mid, "tentativa"), 0)               # com tentativa R1: nunca reabre
        self.assertEqual(w.transport.count(), n)
    def test_nada_aponta_para_producao(self):
        for fn in os.listdir(SRC):
            if fn.endswith(".py") and fn != "flags.py":
                self.assertNotIn("/root/.openclaw", open(os.path.join(SRC, fn)).read(), fn)
        w = World(); self.assertTrue(w.path.startswith("/tmp") or "ef-" in w.path)
    def test_flags_padrao_desligadas(self):
        from isis_exec_flow.flags import Flags, DEFAULT_PATH
        self.assertFalse(DEFAULT_PATH.exists() and any(Flags().on(n) for n in ("briefing", "matrix", "handoff")))

if __name__ == "__main__":
    unittest.main()
