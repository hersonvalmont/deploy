"""Rodada corretiva do commit 6d0e6f7 (auditoria GPT, tarefa 2534): atestacoes autenticas, fence obrigatoria, consentimento vinculado
criptograficamente, limite estrito de 1800 s e integracao da exclusividade nos processadores (somente staging, com stand-ins sinteticos).
Nada de rede, WhatsApp, LLM nem servico real."""
import json, os, shutil, subprocess, sys, tempfile, threading, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src")); sys.path.insert(0, os.path.dirname(__file__))
import test_ef_pilot as TP
from test_ef_pilot import T0, ROUTE, EXT, OTHER, CONSENT_TXT
from isis_exec_flow_pilot import pilot as PL, exclusivity as EX, consent as CS, attestations as AT, cli as CLI
from isis_exec_flow_pilot.staging_integration import patcher as PT, isis_exclusivity_gate as GATE
from isis_exec_flow.util import EFError

GATE_DIR = os.path.join(os.path.dirname(__file__), "..", "src", "isis_exec_flow_pilot", "staging_integration")

class Atestacoes(TP.Base):
    """Item 1: atestacao so vale assinada, citando o hash do codigo do processador, valida ate o fim da janela."""
    def adm(self): return PL.PilotAdmission(PL.PilotScope(self.scope, self.clock), self.clock, self.db)
    def cfg(self): return json.load(open(self.scope))
    def items(self): return json.load(open(self.cfg()["exclusividade"]["attestations"]))
    def save(self, items): json.dump(items, open(self.cfg()["exclusividade"]["attestations"], "w"))
    def test_C01_assinadas_e_vinculadas_ao_codigo_admitem(self): self.assertEqual(self.adm().reasons(), [])
    def test_C02_formato_antigo_texto_livre_sem_assinatura_nao_vale(self):
        self.save({p: {"honors_registry": True, "evidence": "juro que honra"} for p in EX.PROCESSORS})
        self.assertIn("delegation_nao_contido", self.adm().reasons())
    def test_C03_assinatura_forjada_ou_de_outra_chave_nao_vale(self):
        it = self.items()
        for i, x in enumerate(it):
            if x["payload"]["processor"] == "delegation": it[i] = {"payload": x["payload"], "sig": "00" * 64}
        self.save(it); self.assertIn("delegation_nao_contido", self.adm().reasons())
        forjador = AT.AttestationSigner(); f = self.cfg()["exclusividade"]["processor_exec"]["delegation"]["file"]
        it = self.items(); it = [x for x in it if x["payload"]["processor"] != "delegation"] + [forjador.attest("delegation", AT.file_sha256(f), T0 + 90000, "ev")]
        self.save(it); self.assertIn("delegation_nao_contido", self.adm().reasons())
    def test_C04_payload_adulterado_invalida(self):
        for campo, novo in (("honors_registry", False), ("evidence_ref", "outra"), ("valid_until", T0 + 999999), ("protocol", "x/9"), ("processor", "delegation")):
            self.save(self.items()); it = self.items()
            for x in it:
                if x["payload"]["processor"] == "delegation": x["payload"][campo] = novo
            self.save(it); self.assertIn("delegation_nao_contido", self.adm().reasons(), campo)
    def test_C05_codigo_do_processador_mudou_depois_da_atestacao(self):
        f = self.cfg()["exclusividade"]["processor_exec"]["delegation"]["file"]; open(f, "a").write("# alteracao posterior\n")
        self.assertIn("delegation_nao_contido", self.adm().reasons())
    def test_C06_atestacao_vencida_ou_que_nao_cobre_a_janela(self):
        it = self.items()
        for x in it: x["payload"]["valid_until"] = T0 + 100                       # termina antes do fim da janela (T0+1790)
        # reassina com a mesma chave para provar que o problema e a validade e nao a assinatura
        it = [self.att_signer.attest(x["payload"]["processor"], x["payload"]["code_sha256"], T0 + 100, "ev") for x in it]
        self.save(it); r = self.adm().reasons(); self.assertIn("delegation_nao_contido", r)
    def test_C07_sem_arquivo_de_codigo_configurado_ou_chave_publica_ausente(self):
        cfg = self.cfg(); del cfg["exclusividade"]["processor_exec"]; json.dump(cfg, open(self.scope, "w")); self.assertIn("delegation_nao_contido", self.adm().reasons())
        self.set_scope(); os.remove(os.path.join(self.tmp, "attestation_public.pem")); self.assertIn("chave_de_atestacao_nao_confiavel:ausente", self.adm().reasons())
    def test_C08_arquivo_de_atestacoes_corrompido_nao_admite(self):
        open(self.cfg()["exclusividade"]["attestations"], "w").write("{nao json"); self.assertIn("delegation_nao_contido", self.adm().reasons())
    def test_C09_atestacao_de_um_processador_nao_serve_para_outro(self):
        fs = self.cfg()["exclusividade"]["processor_files"]
        it = [x for x in self.items() if x["payload"]["processor"] != "delegation"]
        for x in self.items():
            if x["payload"]["processor"] == "gateway_auto_reply": it.append({"payload": {**x["payload"], "processor": "delegation"}, "sig": x["sig"]})   # reaproveita assinatura de outro processador
        self.save(it); self.assertIn("delegation_nao_contido", self.adm().reasons())

class Fence(TP.Base):
    """Item 2: concessao so vale com a fence recebida; perdeu e readquiriu = outra fence = piloto antigo fechado."""
    def adm(self): return PL.PilotAdmission(PL.PilotScope(self.scope, self.clock), self.clock, self.db)
    def ex(self): return json.load(open(self.scope))["exclusividade"]
    def test_C10_holds_exige_fence_exata(self):
        reg = EX.ConversationExclusivity(self.ex()["registry"], self.clock); f = json.load(open(str(PL.fence_path(self.ex()))))
        self.assertTrue(reg.holds([ROUTE], PL.OWNER, f))
        for bad in (None, {}, {ROUTE: f[ROUTE] + 1}, {ROUTE: f[ROUTE] - 1}, {ROUTE: str(f[ROUTE])}, {ROUTE: f[ROUTE], "x@lid": 1}, [f[ROUTE]]):
            self.assertFalse(reg.holds([ROUTE], PL.OWNER, bad), bad)
    def test_C11_sem_arquivo_de_fence_fecha(self):
        os.remove(str(PL.fence_path(self.ex()))); self.assertIn("exclusividade_sem_concessao_ou_fence", self.adm().reasons())
    def test_C12_fence_antiga_com_posse_readquirida_fecha(self):
        reg = EX.ConversationExclusivity(self.ex()["registry"], self.clock)
        reg.release([ROUTE], PL.OWNER); reg.claim([ROUTE], "outro", "r", 60); self.clock.advance(61)
        reg.claim([ROUTE], PL.OWNER, "ref", 600)                                   # mesmo dono, mas fence nova (3)
        self.assertIn("exclusividade_sem_concessao_ou_fence", self.adm().reasons())
    def test_C13_fence_adulterada_no_arquivo_nao_adianta(self):
        reg = EX.ConversationExclusivity(self.ex()["registry"], self.clock); json.dump({ROUTE: 999}, open(str(PL.fence_path(self.ex())), "w"))
        self.assertIn("exclusividade_sem_concessao_ou_fence", self.adm().reasons())
    def test_C14_guarda_de_envio_confere_a_fence_a_cada_chamada(self):
        sc = PL.PilotScope(self.scope, self.clock); g = PL.PilotGuards(None, sc, PL.PilotAdmission(sc, self.clock, self.db))
        self.assertEqual(g.check(ROUTE, "c", 9001), [])
        reg = EX.ConversationExclusivity(self.ex()["registry"], self.clock); reg.release([ROUTE], PL.OWNER); reg.claim([ROUTE], PL.OWNER, "ref", 600)
        self.assertTrue(any("exclusividade" in x for x in g.check(ROUTE, "c", 9001)))
    def test_C15_liberar_e_rollback_removem_a_fence_e_a_concessao(self):
        cfg = json.load(open(self.scope)); self.assertTrue(os.path.exists(str(PL.fence_path(self.ex()))))
        import argparse
        a = argparse.Namespace(scope=self.scope, cmd="liberar"); CLI._exclusivity(a, self.clock, release=True)
        self.assertFalse(os.path.exists(str(PL.fence_path(self.ex())))); self.assertIsNone(EX.ConversationExclusivity(self.ex()["registry"], self.clock).holder(ROUTE))
    def test_C16_isolar_grava_a_fence_e_a_admissao_aceita(self):
        import argparse
        EX.ConversationExclusivity(self.ex()["registry"], self.clock).release([ROUTE], PL.OWNER); os.remove(str(PL.fence_path(self.ex())))
        self.assertIn("exclusividade_sem_concessao_ou_fence", self.adm().reasons())
        r = CLI._exclusivity(argparse.Namespace(scope=self.scope, cmd="isolar"), self.clock)
        self.assertEqual(json.load(open(str(PL.fence_path(self.ex())))), r["fences"]); self.assertEqual(self.adm().reasons(), [])
    def test_C17_ttl_maximo_1800(self):
        reg = EX.ConversationExclusivity(os.path.join(self.tmp, "t.db"), self.clock); self.assertEqual(EX.MAX_TTL_S, 1800.0)
        reg.claim([OTHER], "a", "r", 1800)
        for ttl in (1801, 1810, 3600):
            with self.assertRaises(EFError): reg.claim([ROUTE], "a", "r", ttl)

class Concorrencia(TP.Base):
    def test_C18_muitos_disputando_a_mesma_conversa_um_vence_e_fence_monotonica(self):
        reg = os.path.join(self.tmp, "c.db"); EX.ConversationExclusivity(reg, self.clock); ok, err = [], []
        def go(i):
            try: ok.append(EX.ConversationExclusivity(reg, self.clock).claim([EXT, "9@lid"], "p%d" % i, "r", 600)["fences"][EXT])
            except EX.Occupied: err.append(i)
        ts = [threading.Thread(target=go, args=(i,)) for i in range(16)]; [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual((len(ok), len(err)), (1, 15))
    def test_C19_fences_sempre_crescem_em_ciclos_concorrentes(self):
        reg = EX.ConversationExclusivity(os.path.join(self.tmp, "f.db"), self.clock); seen = []
        for i in range(6):
            seen.append(reg.claim([EXT], "p", "r", 60)["fences"][EXT]); reg.release([EXT], "p")
        self.assertEqual(seen, sorted(set(seen))); self.assertEqual(len(seen), 6)

class ConsentimentoVinculado(TP.Externo):
    """Itens 3 e 4: a assinatura cobre aliases, id da evidencia, momento do aceite e janela absoluta; 1800 s exatos."""
    def test_C20_alias_acrescentado_ou_trocado_invalida(self):
        for i, over in enumerate(({"inbound_chats": ["99@lid"]}, {"inbound_chats": [OTHER]})):
            self.assertIn("consentimento:atestado_de_governanca_invalido", self.ext(cfg_over=over, msg=(i == 0)).reasons(), over)
    def test_C21_id_da_evidencia_trocado_invalida(self):
        a = self.ext(); cfg = json.load(open(self.scope)); cfg["externo"]["consent"]["evidence_msg_id"] = "OUTRA"; json.dump(cfg, open(self.scope, "w"))
        self.add_msg("OUTRA", CONSENT_TXT, chat=EXT, ts=T0 - 600); self.assertIn("consentimento:atestado_de_governanca_invalido", a.reasons())
    def test_C22_aceite_com_momento_alterado_invalida(self):
        a = self.ext(); cfg = json.load(open(self.scope)); cfg["externo"]["consent"]["given_epoch"] = T0 - 599; json.dump(cfg, open(self.scope, "w"))
        self.assertIn("consentimento:atestado_de_governanca_invalido", a.reasons())
    def test_C23_janela_deslizada_mesmo_com_30_min_invalida(self):
        self.assertIn("consentimento:atestado_de_governanca_invalido", self.ext(cfg_over={"starts_epoch": T0 - 5 + 60, "expires_epoch": T0 + 1790 + 60}).reasons())
        self.assertIn("consentimento:atestado_de_governanca_invalido", self.ext(cfg_over={"expires_epoch": T0 + 1000}, msg=False).reasons())
    def test_C24_limite_estrito_de_1800_s(self):
        # janela de exatamente 1800 s com assinatura correta admite; 1801 e 1810 nao
        base = {"starts_epoch": T0 - 5}
        for fim, ok in ((T0 + 1795, True), (T0 + 1796, False), (T0 + 1805, False)):
            cfg = {**base, "expires_epoch": fim}
            self.setUp_ext_with(cfg); r = PL.PilotAdmission(PL.PilotScope(self.scope, self.clock), self.clock, self.db).reasons()
            self.assertEqual("consentimento:janela_acima_de_30_min" in r, not ok, (fim, r))
    def setUp_ext_with(self, win):
        """escopo externo valido com janela personalizada ja ASSINADA (para isolar o limite do problema de assinatura)"""
        base = {"enabled": True, "route": EXT, "task_id": 9001, "authorization_ref": "valmont-ok", "silence_s": 600, "max_followups": 1, "min_interval_s": 300.0, "alcada": "sem_gasto", **win}
        c = {"recipient": EXT, "task_id": 9001, "consent_sha": CS.consent_sha(CONSENT_TXT), "review_ref": "gov-1", "valid_until_epoch": T0 + 3600, "evidence_msg_id": "CONS1", "given_epoch": T0 - 600}
        cfg = {**base, "externo": {"consent": c}}; c["attestation"] = {"sig": self.gov.sign(CS.attestation_body(c, cfg))}
        self.add_msg("CONS1", CONSENT_TXT, chat=EXT, ts=T0 - 600) if not self._tem("CONS1") else None
        self.make_compliant(cfg); open(self.scope, "w").write(json.dumps(cfg))
    def _tem(self, mid):
        import sqlite3; c = sqlite3.connect(self.db); n = c.execute("select count(*) from messages where message_id=?", (mid,)).fetchone()[0]; c.close(); return n
    def test_C25_escopo_do_titular_tambem_nao_passa_de_1800(self):
        self.set_scope(starts_epoch=T0 - 10, expires_epoch=T0 + 1791); self.assertEqual(PL.PilotScope(self.scope, self.clock).closed_reason(), "janela_acima_de_1800s")
        self.set_scope(starts_epoch=T0 - 10, expires_epoch=T0 + 1790); self.assertIsNone(PL.PilotScope(self.scope, self.clock).closed_reason())
        self.set_scope(starts_epoch=T0 - 10, expires_epoch=T0 + 86400); self.assertEqual(PL.PilotScope(self.scope, self.clock).closed_reason(), "janela_acima_de_1800s")
    def test_C26_consentimento_posterior_ao_inicio_da_janela_recusado(self):
        self.assertIn("consentimento:consentimento_vencido_ou_curto", self.ext(mut={"given_epoch": T0 + 5}).reasons())

# ---------------- integracao nos processadores (staging, stand-ins sinteticos com as mesmas ancoras dos originais) ----------------
ACK = '''import sys
LOG = []
def log(**kw): LOG.append(kw)
def ciclo(conv, enviar):
    for chat in conv:
        enviar(chat)
'''
DM = '''LOG = []
def log(**d): LOG.append(d)
class C:
    def execute(self, q): return [{"x": 1}]
def tick(chats, enviar):
    c = C()
    for chat in chats:
        rows = list(c.execute("select"))
        enviar(chat)
'''
DEL = '''SENT = []
def _send_whatsapp_impl(phone, text):
    SENT.append((phone, text)); return True, {"ok": True}
def send_whatsapp(phone, text, key):
    # Approved ordinary text must be registered even when called outside the official CLI.
    return _send_whatsapp_impl(phone, text)
'''
class IntegracaoProcessadores(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ef-int-"); self.addCleanup(shutil.rmtree, self.tmp, True); self.clock = TP.Clock(T0)
        self.src, self.out = os.path.join(self.tmp, "src"), os.path.join(self.tmp, "out"); os.makedirs(self.src)
        for n, t in (("isis_ack_rapido.py", ACK), ("isis_dm_complement.py", DM), ("isis_delegation.py", DEL)): open(os.path.join(self.src, n), "w").write(t)
        self.reg = os.path.join(self.tmp, "reg.db"); self.rg = EX.ConversationExclusivity(self.reg, self.clock)
        self.man = PT.build(self.src, self.out); self.env = dict(os.environ, ISIS_EXCLUSIVITY_REGISTRY=self.reg)
        sys.path.insert(0, self.out); self.addCleanup(sys.path.remove, self.out)
        for m in ("isis_ack_rapido", "isis_dm_complement", "isis_delegation", "isis_exclusivity_gate"): sys.modules.pop(m, None)
        os.environ["ISIS_EXCLUSIVITY_REGISTRY"] = self.reg; self.addCleanup(os.environ.pop, "ISIS_EXCLUSIVITY_REGISTRY", None)
        for m in ("isis_ack_rapido", "isis_dm_complement", "isis_delegation", "isis_exclusivity_gate"): self.addCleanup(sys.modules.pop, m, None)
    def test_C27_originais_intocados_e_copias_so_com_adicoes(self):
        for p, m in self.man.items():
            if m["original_sha256"]: self.assertNotEqual(m["original_sha256"], m["patched_sha256"])
        for n, t in (("isis_ack_rapido.py", ACK), ("isis_dm_complement.py", DM), ("isis_delegation.py", DEL)):
            self.assertEqual(open(os.path.join(self.src, n)).read(), t)                       # o original nao foi alterado
        self.assertEqual(set(self.man), {"ack_rapido", "dm_complement", "delegation", "gateway_auto_reply"})
    def test_C28_ancora_ausente_ou_duplicada_recusa(self):
        with self.assertRaises(ValueError): PT.patch("isis_ack_rapido.py", "x = 1\n")
        with self.assertRaises(ValueError): PT.patch("isis_ack_rapido.py", ACK + ACK)
    def test_C29_verificacao_rejeita_remocao_e_adicao_extra(self):
        p = PT.patch("isis_ack_rapido.py", ACK); self.assertTrue(PT.verify("isis_ack_rapido.py", ACK, p))
        with self.assertRaises(ValueError): PT.verify("isis_ack_rapido.py", ACK, p.replace("enviar(chat)", "pass"))
        with self.assertRaises(ValueError): PT.verify("isis_ack_rapido.py", ACK, p + "import os\n")
    def test_C30_ack_rapido_pula_conversa_em_piloto_e_atende_as_demais(self):
        import isis_ack_rapido as A; self.rg.claim([ROUTE, "7@lid"], PL.OWNER, "r", 600); got = []
        A.ciclo([ROUTE, "7@lid", OTHER], got.append); self.assertEqual(got, [OTHER]); self.assertEqual(len([l for l in A.LOG if l.get("evento") == "pulou_exclusividade_piloto"]), 2)
    def test_C31_dm_complement_pula_conversa_em_piloto(self):
        import isis_dm_complement as D; self.rg.claim([EXT], PL.OWNER, "r", 600); got = []
        D.tick([EXT, OTHER], got.append); self.assertEqual(got, [OTHER]); self.assertEqual(D.LOG[0]["action"], "pulou_exclusividade_piloto")
    def test_C32_delegation_recusa_envio_sem_enviar(self):
        import isis_delegation as G; self.rg.claim([ROUTE], PL.OWNER, "r", 600)
        ok, r = G.send_whatsapp("5534996767170", "oi", "k"); self.assertFalse(ok); self.assertEqual(r["codigo"], "EXCLUSIVIDADE_PILOTO"); self.assertTrue(r["nada_enviado"]); self.assertEqual(G.SENT, [])
        ok, r = G.send_whatsapp("5511900000000", "oi", "k"); self.assertTrue(ok); self.assertEqual(len(G.SENT), 1)               # outra conversa segue normal
    def test_C33_sem_concessao_ou_sem_registro_comportamento_legado(self):
        import isis_ack_rapido as A; got = []; A.ciclo([ROUTE], got.append); self.assertEqual(got, [ROUTE])
        os.remove(self.reg); self.assertEqual(GATE.allowed(ROUTE, "ack_rapido", self.reg), (True, "sem_registro"))
    def test_C34_registro_ilegivel_nega(self):
        open(self.reg, "w").write("isto nao e sqlite"); ok, why = GATE.allowed(ROUTE, "ack_rapido", self.reg); self.assertFalse(ok); self.assertTrue(why.startswith("registro_ilegivel"))
    def test_C35_alias_por_digitos_e_expiracao(self):
        self.rg.claim(["5534996767170@s.whatsapp.net"], PL.OWNER, "r", 100)
        self.assertFalse(GATE.allowed("5534996767170", "ack_rapido", self.reg)[0]); self.assertFalse(GATE.allowed("5534996767170@lid", "dm_complement", self.reg)[0])
        self.assertTrue(GATE.allowed("5599000000000@s.whatsapp.net", "ack_rapido", self.reg)[0]); self.assertTrue(GATE.allowed("123", "ack_rapido", self.reg)[0])    # curto demais: nao casa por digitos
        self.assertTrue(GATE.allowed(ROUTE, "ack_rapido", self.reg, now=T0 + 10_000)[0])                                       # expirada
        self.assertTrue(GATE.allowed(ROUTE, PL.OWNER, self.reg)[0])                                                              # o dono nao se bloqueia
    def test_C36_cli_do_gate_codigos_de_saida(self):
        g = os.path.join(self.out, "isis_exclusivity_gate.py"); self.rg.claim([ROUTE], PL.OWNER, "r", 600)
        run = lambda chat: subprocess.run([sys.executable, g, "--registry", self.reg, "--chat", chat, "--processor", "ack_rapido"], capture_output=True, text=True).returncode
        self.assertEqual(run(ROUTE), 3); self.assertEqual(run("5599000000000@s.whatsapp.net"), 0)
    @unittest.skipUnless(shutil.which("node"), "node ausente")
    def test_C37_adaptador_do_gateway_falha_fechado(self):
        self.rg.claim([ROUTE], PL.OWNER, "r", 600)
        js = "const h=require(%r);const o={gate:%r,registry:%r};console.log(JSON.stringify([h.shouldSuppress({chat:%r},o),h.shouldSuppress({chat:'5599000000000@s.whatsapp.net'},o),h.shouldSuppress({},o),h.shouldSuppress({chat:%r},{...o,python:'/nao/existe'}),h.shouldSuppress({chat:%r},{...o,registry:%r})]))" % (
            os.path.join(self.out, "gateway_exclusivity_hook.js"), os.path.join(self.out, "isis_exclusivity_gate.py"), self.reg, ROUTE, "5599000000000@s.whatsapp.net", ROUTE, os.path.join(self.tmp, "nao_existe.db"))
        r = subprocess.run(["node", "-e", js], capture_output=True, text=True); self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), [True, False, True, True, False])             # em piloto=suprime; livre=segue; sem chat=suprime; verificador quebrado=suprime; sem registro=legado
    def test_C38_hash_da_copia_corrigida_e_o_que_a_atestacao_cita_integracao_ponta_a_ponta(self):
        """Atestacao assinada cita o hash da copia COM gancho; se alguem trocar pelo original, a admissao nao aceita."""
        t = TP.Base("setUp"); t.setUp(); self.addCleanup(t.restore_sys); self.addCleanup(shutil.rmtree, t.tmp, True)
        cfg = json.load(open(t.scope)); ex = cfg["exclusividade"]; proc = os.path.join(t.tmp, "proc")
        for p in ("ack_rapido", "dm_complement", "delegation"):
            f = os.path.join(self.out, self.man[p]["file"]); ex["processor_exec"][p]["file"] = f
            unit = ex["processor_exec"][p]["unit"]; pid = t.units[unit][0]; t.units[unit] = (pid, "ExecStart=/usr/bin/python3 %s\n" % f)
            open(os.path.join(proc, str(pid), "cmdline"), "wb").write(("/usr/bin/python3\0%s\0" % f).encode())
        items = [x for x in json.load(open(ex["attestations"])) if x["payload"]["processor"] not in self.man]
        items += [t.att_signer.attest(p, self.man[p]["patched_sha256"], T0 + 90000, "staging-ev-" + p) for p in ("ack_rapido", "dm_complement", "delegation")]
        json.dump(items, open(ex["attestations"], "w")); json.dump(cfg, open(t.scope, "w"))
        adm = PL.PilotAdmission(PL.PilotScope(t.scope, t.clock), t.clock, t.db); self.assertEqual(adm.reasons(), [])
        for p in ("delegation",):                                                                  # servico passa a executar o ORIGINAL sem gancho
            f = os.path.join(self.src, "isis_delegation.py"); ex["processor_exec"][p]["file"] = f
            pid = t.units["u-%s.service" % p][0]; open(os.path.join(proc, str(pid), "cmdline"), "wb").write(("/usr/bin/python3\0%s\0" % f).encode())
        json.dump(cfg, open(t.scope, "w")); self.assertIn("delegation_nao_contido", adm.reasons())

if __name__ == "__main__":
    unittest.main()
