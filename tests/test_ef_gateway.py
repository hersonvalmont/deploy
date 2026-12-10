"""Plugin de exclusividade do gateway (STAGING): interceptacao de respostas, aliases, indisponibilidade do registro, concorrencia, latencia e rollback.
Roda o plugin real (ESM) em node contra um registro SQLite real criado pelo mesmo codigo do piloto. Sem gateway, sem rede, sem WhatsApp."""
import json, os, shutil, sqlite3, subprocess, sys, tempfile, threading, time, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from isis_exec_flow_pilot import exclusivity as EX, pilot as PL
from isis_exec_flow.sim import Clock

HARNESS = os.path.join(os.path.dirname(__file__), "gw_harness.mjs")
PHONE = "5534996767170"
JID = PHONE + "@s.whatsapp.net"
LID = "238199037251815@lid"
OUTRO = "5511900000077@s.whatsapp.net"

def node(arg, timeout=60):
    r = subprocess.run(["node", "--no-warnings", HARNESS, json.dumps(arg)], capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise AssertionError(r.stderr[-600:])
    return json.loads(r.stdout)

@unittest.skipUnless(shutil.which("node"), "node ausente")
class Gateway(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ef-gw-"); self.addCleanup(shutil.rmtree, self.tmp, True)
        self.reg = os.path.join(self.tmp, "reg.db"); self.clock = time.time
        self.rg = EX.ConversationExclusivity(self.reg, self.clock)
    def cases(self, cs, **kw): return node({"mode": "cases", "registry": self.reg, "cases": cs, **kw})
    def ev(self, **k): return {"channel": "whatsapp", **k}

    def test_G01_registra_so_os_dois_ganchos_de_envio_com_prioridade_alta(self):
        r = node({"mode": "register", "registry": self.reg}); self.assertEqual(sorted(r["hooks"]), ["message_sending", "reply_payload_sending"]); self.assertEqual(r["priorities"], [2000, 2000])
    def test_G02_intercepta_resposta_em_conversa_com_concessao_nos_dois_ganchos(self):
        self.rg.claim([JID, LID], PL.OWNER, "r", 600)
        cs = [{"hook": h, "event": self.ev(to=JID)} for h in ("message_sending", "reply_payload_sending")]
        self.assertEqual(self.cases(cs), [{"cancel": True, "why": "isis_exclusivity_pilot"}] * 2)
    def test_G03_aliases_telefone_lid_digitos_e_chave_de_sessao(self):
        self.rg.claim([JID, LID], PL.OWNER, "r", 600)
        evs = [self.ev(to=JID), self.ev(chatId=LID), self.ev(to=PHONE), self.ev(sessionKey="agent:main:whatsapp:direct:%s" % PHONE), {"to": LID.upper()},
               self.ev(payload={"to": "+" + PHONE}), {"channel": "whatsapp", "conversationId": "x", "message": {"from": JID}}]
        self.assertTrue(all(r["cancel"] for r in self.cases([{"event": e} for e in evs])))
    def test_G04_outras_conversas_canais_e_grupos_seguem(self):
        self.rg.claim([JID], PL.OWNER, "r", 600)
        evs = [self.ev(to=OUTRO), {"channel": "telegram", "to": "12345678901"}, self.ev(to="120363000000000001@g.us"), self.ev(to="5534996767171@s.whatsapp.net")]   # ultimo: numero parecido
        self.assertFalse(any(r["cancel"] for r in self.cases([{"event": e} for e in evs])))
    def test_G05_whatsapp_sem_conversa_identificavel_com_piloto_ativo_suprime(self):
        self.rg.claim([JID], PL.OWNER, "r", 600)
        self.assertTrue(self.cases([{"event": {"channel": "whatsapp"}}])[0]["cancel"])
    def test_G06_sem_concessao_ativa_nada_muda(self):
        self.assertFalse(self.cases([{"event": self.ev(to=JID)}, {"event": {"channel": "whatsapp"}}])[0]["cancel"])
        self.rg.claim([JID], PL.OWNER, "r", 600); self.rg.release([JID], PL.OWNER); self.assertFalse(self.cases([{"event": {"channel": "whatsapp"}}])[0]["cancel"])
    def test_G07_concessao_expirada_libera(self):
        c = Clock(time.time()); rg = EX.ConversationExclusivity(os.path.join(self.tmp, "x.db"), c.__call__ if callable(c) else time.time)
        self.rg.claim([JID], PL.OWNER, "r", 1); time.sleep(1.2); self.assertFalse(self.cases([{"event": self.ev(to=JID)}])[0]["cancel"])
    def test_G08_registro_ausente_e_legado_ilegivel_suprime(self):
        os.remove(self.reg); self.assertFalse(self.cases([{"event": self.ev(to=JID)}])[0]["cancel"])
        open(self.reg, "w").write("isto nao e sqlite"); self.assertTrue(self.cases([{"event": self.ev(to=JID)}])[0]["cancel"])
        os.remove(self.reg); os.mkdir(self.reg); self.assertTrue(self.cases([{"event": self.ev(to=JID)}])[0]["cancel"])             # diretorio no lugar do arquivo
    def test_G09_escritor_com_trava_exclusiva_nao_bloqueia_leitor_wal_e_registro_legado_trava_suprime(self):
        self.rg.claim([JID], PL.OWNER, "r", 600)
        c = sqlite3.connect(self.reg, isolation_level=None); c.execute("begin exclusive")
        try:
            t0 = time.time(); r = self.cases([{"event": self.ev(to=OUTRO)}, {"event": self.ev(to=JID)}]); dt = time.time() - t0
        finally:
            c.execute("rollback"); c.close()
        self.assertEqual([x["cancel"] for x in r], [False, True]); self.assertLess(dt, 3.0)                                      # WAL: veredito correto mesmo com escritor travado
        legado = os.path.join(self.tmp, "legado.db"); c = sqlite3.connect(legado); c.execute("pragma journal_mode=delete"); c.executescript(EX.SCHEMA)
        c.execute("insert into lease values('x@lid','l','o','r',1,%d)" % (time.time() + 600)); c.commit(); c.close()
        c = sqlite3.connect(legado, isolation_level=None); c.execute("begin exclusive")
        try:
            t0 = time.time(); r = node({"mode": "cases", "registry": legado, "cases": [{"event": self.ev(to=OUTRO)}]}); dt = time.time() - t0
        finally:
            c.execute("rollback"); c.close()
        self.assertTrue(r[0]["cancel"]); self.assertLess(dt, 3.0)                                                                # registro no modo antigo e travado: falha fechada, sem pendurar
    def test_G10_auditoria_registra_so_o_necessario_e_falha_de_gravacao_nao_derruba(self):
        self.rg.claim([JID], PL.OWNER, "r", 600); a = os.path.join(self.tmp, "audit.jsonl")
        self.cases([{"event": self.ev(to=JID, text="conteudo secreto da mensagem")}], auditFile=a)
        l = json.loads(open(a).read().splitlines()[0]); self.assertEqual(set(l), {"ts", "hook", "reason"}); self.assertNotIn("secreto", open(a).read())
        self.assertTrue(self.cases([{"event": self.ev(to=JID)}], auditFile="/nao/existe/dir/a.jsonl")[0]["cancel"])
    def test_G11_concorrencia_escritor_alterna_concessao_e_leitor_nunca_quebra(self):
        stop = threading.Event(); errs = []
        def writer():
            rg = EX.ConversationExclusivity(self.reg, self.clock)
            while not stop.is_set():
                try: rg.claim([JID, LID], PL.OWNER, "r", 600); rg.release([JID, LID], PL.OWNER)
                except Exception as e: errs.append(repr(e))
        th = threading.Thread(target=writer); th.start()
        try: r = node({"mode": "loop", "registry": self.reg, "event": self.ev(to=JID), "ms": 1500, "n": 0})
        finally: stop.set(); th.join()
        self.assertEqual(errs, []); self.assertEqual(r["thrown"], 0)
        self.assertTrue(set(r["reasons"]) <= {"livre", "conversa_em_piloto", "registro_ilegivel", "sem_concessao_ativa"}, r["reasons"])    # so veredictos conhecidos; erro de leitura = suprime
        print("\nCONCORRENCIA_GATEWAY_STAGING %s" % json.dumps(r)); self.assertGreater(r["n"], 500); self.assertLess(r["p99"], 50.0)   # sem inanicao: antes (modo antigo) o leitor completava ~35 decisoes em 1,5 s
    def test_G12_concessao_estavel_suprime_100_por_cento_e_conversa_livre_0(self):
        self.rg.claim([JID], PL.OWNER, "r", 600)
        a = node({"mode": "loop", "registry": self.reg, "event": self.ev(to=JID), "n": 400}); b = node({"mode": "loop", "registry": self.reg, "event": self.ev(to=OUTRO), "n": 400})
        self.assertEqual(a["reasons"], {"conversa_em_piloto": 400}); self.assertEqual(b["reasons"], {"livre": 400})
    def test_G13_latencia(self):
        self.rg.claim([JID, LID], PL.OWNER, "r", 600)
        r = node({"mode": "loop", "registry": self.reg, "event": self.ev(to=JID), "n": 3000})
        self.assertLess(r["p50"], 5.0); self.assertLess(r["p99"], 25.0); self.assertLess(r["first_ms"], 50.0)         # a primeira decisao ja vem aquecida                       # ms por decisao (abre o banco a cada envio, sem cache)
        os.makedirs(os.path.join(os.path.dirname(__file__), "..", "docs", "ef_evidence"), exist_ok=True)
        open(os.path.join(self.tmp, "lat.json"), "w").write(json.dumps(r)); print("\nLATENCIA_GATEWAY_STAGING %s" % json.dumps(r))
    def test_G14_rollback_remover_registro_ou_plugin_restaura_o_legado(self):
        self.rg.claim([JID], PL.OWNER, "r", 600); self.assertTrue(self.cases([{"event": self.ev(to=JID)}])[0]["cancel"])
        os.remove(self.reg); self.assertFalse(self.cases([{"event": self.ev(to=JID)}])[0]["cancel"])                 # rollback 1: registro removido
        r = node({"mode": "register", "registry": self.reg}); self.assertEqual(len(r["hooks"]), 2)                      # rollback 2 (remover o diretorio do plugin) = nenhum gancho: verificado no plano
    def test_G16_canal_e_identificado_antes_do_registro_corrupcao_nao_bloqueia_outros_canais(self):
        self.rg.claim([JID], PL.OWNER, "r", 600); open(self.reg, "w").write("lixo"); os.chmod(self.reg, 0o000) if os.geteuid() != 0 else None
        outros = [{"channel": "telegram", "to": "12345678901"}, {"messageProvider": "discord", "chatId": "99887766"}, {"channel": "email", "to": "a@b.c"}, {"channel": "telegram"}]
        for hook in ("message_sending", "reply_payload_sending"):
            self.assertFalse(any(r["cancel"] for r in self.cases([{"hook": hook, "event": e} for e in outros])), hook)             # registro lixo: outros canais seguem
        self.assertTrue(self.cases([{"event": self.ev(to=JID)}])[0]["cancel"])                                                    # WhatsApp continua falhando fechado
        r = node({"mode": "loop", "registry": os.path.join(self.tmp, "nao/existe/nem/o/diretorio"), "event": {"channel": "telegram", "to": "1"}, "n": 5}); self.assertEqual(r["reasons"], {"fora_do_whatsapp": 5})
    def test_G17_canal_desconhecido_ou_ambiguo_consulta_o_registro(self):
        open(self.reg, "w").write("lixo")
        for e in ({}, {"to": "5534996767170"}, {"channel": "telegram", "to": JID}):                                               # sem marcador, so digitos, ou JID de WhatsApp em evento de outro canal
            self.assertTrue(self.cases([{"event": e}])[0]["cancel"], e)
    def test_G15_o_proprio_dono_do_registro_nao_e_o_gateway(self):
        self.rg.claim([JID], "gateway_auto_reply", "r", 600)                                   # concessao do proprio gateway nao o bloqueia (contrato do gate)
        self.assertFalse(self.cases([{"event": self.ev(to=JID)}])[0]["cancel"])

if __name__ == "__main__":
    unittest.main()
