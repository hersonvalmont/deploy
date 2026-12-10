"""Raiz de confianca externa (item 2 da candidata final): o root da VPS nao fabrica autorizacao; trocar chave, escopo, atestacoes, processadores ou codigo
invalida o token; a troca da raiz e detectada pela auditoria externa. Staging, sem rede, sem WhatsApp."""
import hashlib, json, os, shutil, subprocess, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src")); sys.path.insert(0, os.path.dirname(__file__))
import test_ef_pilot as TP
from test_ef_pilot import T0
from isis_exec_flow_pilot import pilot as PL, trustroot as TRR, attestations as AT, executed as XE

class Raiz(TP.Base):
    def setUp(self):
        super().setUp(); PL.REQUIRE_ROOT = True; self.root = TRR.RootSigner(); self.dir = self.tmp
    def cfg(self): return json.load(open(self.scope))
    def put(self, cfg): json.dump(cfg, open(self.scope, "w"))
    def authorize(self, signer=None, valid_until=T0 + 90000, pins=True, root_pem=True, **kw):
        cfg = self.cfg(); ex = cfg["exclusividade"]
        if pins: ex["key_pins"] = {"attestation_public.pem": hashlib.sha256(open(os.path.join(self.tmp, "attestation_public.pem"), "rb").read()).hexdigest()}
        self.put(cfg); s = signer or self.root
        if root_pem: open(os.path.join(self.tmp, TRR.ROOT_PEM), "wb").write(s.public_pem())
        tok = s.activation(cfg, self.tmp, valid_until, **kw); json.dump(tok, open(os.path.join(self.tmp, TRR.ACTIVATION), "w")); return tok
    def reasons(self): return PL.PilotAdmission(PL.PilotScope(self.scope, self.clock), self.clock, self.db).reasons()
    def test_R01_sem_raiz_ou_sem_token_fecha(self): self.assertIn("raiz_de_confianca_ausente", self.reasons())
    def test_R02_autorizado_admite(self): self.authorize(); self.assertEqual(self.reasons(), [])
    def test_R03_qualquer_alteracao_do_escopo_depois_da_assinatura_fecha(self):
        for campo, fn in (("rota", lambda c: c.update(route="5511900000099@s.whatsapp.net")), ("tarefa", lambda c: c.update(task_id=9002)), ("janela", lambda c: c.update(expires_epoch=c["expires_epoch"] - 1)),
                          ("alias", lambda c: c.update(inbound_chats=["99@lid"])), ("lembretes", lambda c: c.update(max_followups=1)), ("alcada", lambda c: c.update(alcada="ate_100")),
                          ("registro", lambda c: c["exclusividade"].update(registry="/outro/reg.db")), ("processadores", lambda c: c["exclusividade"]["processor_exec"]["delegation"].update(file="/outro.py")),
                          ("pins", lambda c: c["exclusividade"].update(key_pins={"attestation_public.pem": "0" * 64})), ("veto", lambda c: c.update(vetoed_routes=["x"]))):
            self.authorize(); c = self.cfg(); fn(c); self.put(c); self.assertIn("escopo_alterado_apos_a_autorizacao", self.reasons(), campo)
    def test_R04_trocar_o_conteudo_do_arquivo_de_atestacoes_fecha(self):
        self.authorize(); open(self.cfg()["exclusividade"]["attestations"], "a").write(" "); self.assertIn("escopo_alterado_apos_a_autorizacao", self.reasons())
    def test_R05_desligar_nao_exige_nova_assinatura(self):
        self.authorize(); c = self.cfg(); c["enabled"] = False; self.put(c); self.assertNotIn("escopo_alterado_apos_a_autorizacao", self.reasons())
    def test_R06_root_da_vps_com_chave_propria_passa_localmente_mas_a_auditoria_externa_pega(self):
        atacante = TRR.RootSigner(); self.authorize(signer=atacante)                       # troca a raiz e assina o proprio token
        self.assertEqual(self.reasons(), [])                                                # limite assumido: o verificador local confia no arquivo local
        pem = os.path.join(self.tmp, TRR.ROOT_PEM); legit = TRR.fingerprint(self.root.public_pem())
        r = TRR.activation_reasons(self.scope, self.cfg(), self.clock(), expected_root_fingerprint=legit); self.assertIn("raiz_diferente_da_esperada", r)
        out = subprocess.run([sys.executable, "-m", "isis_exec_flow_pilot.trustroot", "audit", "--scope", self.scope, "--root-fingerprint", legit], capture_output=True, text=True, cwd=os.path.join(os.path.dirname(__file__), "..", "src"))
        self.assertEqual(out.returncode, 3); self.assertIn("raiz_diferente_da_esperada", out.stdout)
    def test_R07_token_da_raiz_legitima_com_pem_trocado_e_assinatura_invalida(self):
        self.authorize(); open(os.path.join(self.tmp, TRR.ROOT_PEM), "wb").write(TRR.RootSigner().public_pem()); self.assertIn("ativacao_com_assinatura_invalida", self.reasons())
    def test_R08_token_adulterado_ou_de_outro_tipo(self):
        self.authorize(); p = os.path.join(self.tmp, TRR.ACTIVATION); t = json.load(open(p)); t["payload"]["scope_digest"] = "0" * 64; json.dump(t, open(p, "w")); self.assertIn("ativacao_com_assinatura_invalida", self.reasons())
        t = self.root.phase("C", "a" * 64, T0 + 9999); json.dump(t, open(p, "w")); self.assertIn("token_nao_e_de_ativacao", self.reasons())
    def test_R09_validade(self):
        self.authorize(valid_until=T0 + 100); self.assertIn("ativacao_vencida_ou_curta", self.reasons())                       # nao cobre a janela
        self.authorize(); self.clock.advance(100000); self.assertIn("ativacao_vencida_ou_curta", self.reasons())
    def test_R10_codigo_do_piloto_alterado_depois_da_autorizacao(self):
        d = tempfile.mkdtemp(prefix="ef-code-"); self.addCleanup(shutil.rmtree, d, True); src = os.path.join(os.path.dirname(__file__), "..", "src")
        for n in ("isis_exec_flow", "isis_exec_flow_pilot"): shutil.copytree(os.path.join(src, n), os.path.join(d, n), ignore=shutil.ignore_patterns("__pycache__"))
        dirs = [os.path.join(d, "isis_exec_flow"), os.path.join(d, "isis_exec_flow_pilot")]; self.authorize(code_dirs=dirs)
        self.assertEqual(TRR.activation_reasons(self.scope, self.cfg(), self.clock(), code_dirs=dirs), [])
        open(os.path.join(dirs[1], "pilot.py"), "a").write("\n# alterado\n"); self.assertIn("codigo_diferente_do_autorizado", TRR.activation_reasons(self.scope, self.cfg(), self.clock(), code_dirs=dirs))
        os.symlink("/etc/hostname", os.path.join(dirs[1], "x.py")); self.assertIn("erro_ao_verificar_ativacao:OSError", TRR.activation_reasons(self.scope, self.cfg(), self.clock(), code_dirs=dirs))
    def test_R11_fixacao_da_chave_de_atestacao_e_obrigatoria(self):
        self.authorize(pins=False); self.assertIn("fixacao_da_chave_de_atestacao_ausente", self.reasons())
    def test_R12_troca_da_chave_de_atestacao_por_outra_fecha_mesmo_com_atestacoes_proprias(self):
        self.authorize(); ata = AT.AttestationSigner(); open(os.path.join(self.tmp, "attestation_public.pem"), "wb").write(ata.public_pem())
        r = self.reasons(); self.assertTrue(any("fixacao_sha256_divergente" in x for x in r), r)
    def test_R13_raiz_gravavel_por_outros_nao_e_confiavel(self):
        self.authorize(); os.chmod(os.path.join(self.tmp, TRR.ROOT_PEM), 0o666); self.assertTrue(any(x.startswith("raiz_nao_confiavel") for x in self.reasons()))
    def test_R14_padrao_do_modulo_e_exigir_a_raiz(self):
        out = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0,'src'); from isis_exec_flow_pilot import pilot; print(pilot.REQUIRE_ROOT)"], capture_output=True, text=True, cwd=os.path.join(os.path.dirname(__file__), ".."))
        self.assertEqual(out.stdout.strip(), "True")
    def test_R15_tokens_de_fase(self):
        m = "b" * 64; tok = self.root.phase("C", m, T0 + 1000); pem = self.root.public_pem()
        self.assertEqual(TRR.verify_phase(tok, pem, "C", m, T0), [])
        self.assertIn("token_de_outra_fase", TRR.verify_phase(tok, pem, "D", m, T0)); self.assertIn("manifesto_de_artefatos_diferente_do_autorizado", TRR.verify_phase(tok, pem, "C", "c" * 64, T0))
        self.assertIn("token_de_fase_vencido", TRR.verify_phase(tok, pem, "C", m, T0 + 2000)); self.assertEqual(TRR.verify_phase(tok, TRR.RootSigner().public_pem(), "C", m, T0), ["token_de_fase_invalido"])
        tok["payload"]["phase"] = "D"; self.assertEqual(TRR.verify_phase(tok, pem, "D", m, T0), ["token_de_fase_invalido"])
    def test_R16_cli_ponta_a_ponta_keygen_assinar_e_auditar(self):
        d = tempfile.mkdtemp(prefix="ef-kg-"); self.addCleanup(shutil.rmtree, d, True)
        self.assertEqual(TRR.main(["keygen", "--out-dir", d]), 0); self.assertEqual(oct(os.stat(os.path.join(d, "trust_root_private.pem")).st_mode & 0o777), "0o600")
        self.authorize(root_pem=False); open(os.path.join(self.tmp, TRR.ROOT_PEM), "wb").write(open(os.path.join(d, TRR.ROOT_PEM), "rb").read())
        TRR.main(["sign-activation", "--private", os.path.join(d, "trust_root_private.pem"), "--scope", self.scope, "--valid-until", str(T0 + 90000), "--out", os.path.join(self.tmp, TRR.ACTIVATION)])
        self.assertEqual(self.reasons(), [])
        fpr = TRR.fingerprint(open(os.path.join(d, TRR.ROOT_PEM), "rb").read()); self.assertEqual(TRR.activation_reasons(self.scope, self.cfg(), self.clock(), expected_root_fingerprint=fpr), [])

if __name__ == "__main__":
    unittest.main()
