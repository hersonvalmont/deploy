"""Protecao das chaves publicas de confianca e vinculacao das atestacoes ao arquivo EFETIVAMENTE executado pelo servico (staging, /proc e systemd simulados)."""
import hashlib, json, os, shutil, stat, sys, tempfile, time, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src")); sys.path.insert(0, os.path.dirname(__file__))
import test_ef_pilot as TP
from test_ef_pilot import T0, ROUTE
from isis_exec_flow_pilot import pilot as PL, trust as TR, executed as XE, attestations as AT

class Chaves(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="ef-trust-"); self.addCleanup(shutil.rmtree, self.d, True)
        os.chmod(self.d, 0o755); self.k = os.path.join(self.d, "k.pem"); open(self.k, "w").write("pem"); os.chmod(self.k, 0o644)
    def test_T01_arquivo_protegido_passa(self): self.assertEqual(TR.check_trusted_file(self.k), [])
    def test_T02_gravavel_por_grupo_ou_outros_falha(self):
        for m in (0o664, 0o666, 0o622):
            os.chmod(self.k, m); self.assertIn("gravavel_por_grupo_ou_outros", TR.check_trusted_file(self.k), oct(m))
    def test_T03_link_simbolico_falha(self):
        l = os.path.join(self.d, "l.pem"); os.symlink(self.k, l); self.assertIn("link_simbolico", TR.check_trusted_file(l))
    def test_T04_dono_de_outro_usuario_falha(self):
        if os.geteuid() != 0: self.skipTest("precisa de root para trocar o dono")
        os.chown(self.k, 12345, 12345); self.assertIn("dono_nao_confiavel", TR.check_trusted_file(self.k))
    def test_T05_diretorio_gravavel_por_outros_falha_mas_sticky_e_aceito(self):
        sub = os.path.join(self.d, "s"); os.mkdir(sub); k = os.path.join(sub, "k.pem"); open(k, "w").write("p"); os.chmod(k, 0o644)
        os.chmod(sub, 0o777); self.assertTrue(any(x.startswith("diretorio_gravavel_por_outros") for x in TR.check_trusted_file(k)))
        os.chmod(sub, 0o777 | stat.S_ISVTX); self.assertEqual(TR.check_trusted_file(k), [])
    def test_T06_fixacao_sha256_troca_de_chave_falha(self):
        pin = hashlib.sha256(b"pem").hexdigest(); self.assertEqual(TR.check_trusted_file(self.k, pin), [])
        open(self.k, "w").write("outra chave"); self.assertEqual(TR.check_trusted_file(self.k, pin), ["fixacao_sha256_divergente"])
    def test_T07_ausente_falha(self): self.assertEqual(TR.check_trusted_file(os.path.join(self.d, "x")), ["ausente"])

class Admissao(TP.Base):
    def adm(self): return PL.PilotAdmission(PL.PilotScope(self.scope, self.clock), self.clock, self.db)
    def cfg(self): return json.load(open(self.scope))
    def pem(self): return os.path.join(self.tmp, "attestation_public.pem")
    def test_T08_chave_publica_gravavel_por_outros_fecha_tudo(self):
        os.chmod(self.pem(), 0o666); r = self.adm().reasons(); self.assertIn("chave_de_atestacao_nao_confiavel:gravavel_por_grupo_ou_outros", r); self.assertIn("delegation_nao_contido", r)
    def test_T09_chave_trocada_pelo_atacante_com_atestacoes_proprias_nao_passa_com_fixacao(self):
        f = self.cfg()["exclusividade"]["processor_exec"]["delegation"]["file"]; ata = AT.AttestationSigner()
        cfg = self.cfg(); cfg["exclusividade"]["key_pins"] = {"attestation_public.pem": hashlib.sha256(open(self.pem(), "rb").read()).hexdigest()}; json.dump(cfg, open(self.scope, "w"))
        self.assertEqual(self.adm().reasons(), [])
        open(self.pem(), "wb").write(ata.public_pem()); json.dump([ata.attest(p, "x", T0 + 90000, "e") for p in ("delegation",)], open(cfg["exclusividade"]["attestations"], "w"))
        self.assertIn("chave_de_atestacao_nao_confiavel:fixacao_sha256_divergente", self.adm().reasons())
    def test_T10_escopo_gravavel_por_outros_fecha(self):
        os.chmod(self.scope, 0o666); self.assertTrue(any(x.startswith("escopo_nao_confiavel") for x in self.adm().reasons()))

class Executado(TP.Base):
    def ex(self): return json.load(open(self.scope))["exclusividade"]
    def adm(self): return PL.PilotAdmission(PL.PilotScope(self.scope, self.clock), self.clock, self.db)
    def att(self):
        ex = self.ex(); return PL.verified_attestations(ex, os.path.join(self.tmp, "attestation_public.pem"), T0 + 1790, T0)[0]
    def eff(self, p): return XE.effective(self.ex()["processor_exec"][p], XE.default_runner, PL.PROC_ROOT)
    def test_T12_hash_e_do_arquivo_executado(self):
        f = self.ex()["processor_exec"]["delegation"]["file"]; h, w = self.eff("delegation"); self.assertEqual((h, w), (AT.file_sha256(f), []))
    def test_T13_processo_executa_outro_arquivo_que_o_declarado(self):
        e = self.ex()["processor_exec"]["delegation"]; outro = e["file"] + ".copia.py"; shutil.copy(e["file"], outro)
        pid = self.units[e["unit"]][0]; open(os.path.join(PL.PROC_ROOT, str(pid), "cmdline"), "wb").write(("/usr/bin/python3\0%s\0" % outro).encode())
        h, w = self.eff("delegation"); self.assertIsNone(h); self.assertIn("processo_executa_outro_arquivo", w); self.assertIn("delegation_nao_contido", self.adm().reasons())
    def test_T14_unidade_systemd_aponta_para_outro_arquivo(self):
        e = self.ex()["processor_exec"]["delegation"]; pid = self.units[e["unit"]][0]; self.units[e["unit"]] = (pid, "ExecStart=/usr/bin/python3 /opt/outro.py\n")
        h, w = self.eff("delegation"); self.assertIsNone(h); self.assertIn("unidade_aponta_para_outro_arquivo", w)
    def test_T15_arquivo_alterado_depois_do_inicio_do_processo(self):
        e = self.ex()["processor_exec"]["delegation"]; t = time.time() + 5000; os.utime(e["file"], (t, t))
        h, w = self.eff("delegation"); self.assertIsNone(h); self.assertIn("arquivo_modificado_apos_o_inicio_do_processo", w); self.assertIn("delegation_nao_contido", self.adm().reasons())
    def test_T16_servico_parado_nao_conta_como_contido(self):
        e = self.ex()["processor_exec"]["delegation"]; self.units[e["unit"]] = (0, "ExecStart=/usr/bin/python3 %s\n" % e["file"])
        self.assertEqual(self.eff("delegation"), (None, ["servico_nao_esta_em_execucao"])); self.assertIn("delegation_nao_contido", self.adm().reasons())
    def test_T17_script_relativo_resolvido_contra_o_cwd_do_processo(self):
        e = self.ex()["processor_exec"]["delegation"]; pid = self.units[e["unit"]][0]; base = os.path.dirname(e["file"]); proc = os.path.join(PL.PROC_ROOT, str(pid))
        open(os.path.join(proc, "cmdline"), "wb").write(("/usr/bin/python3\0%s\0" % os.path.basename(e["file"])).encode()); os.symlink(base, os.path.join(proc, "cwd"))
        self.assertEqual(self.eff("delegation")[1], [])
    def test_T18_plugin_do_gateway_hash_da_arvore_e_alteracao_posterior(self):
        e = self.ex()["processor_exec"]["gateway_auto_reply"]; h, w = self.eff("gateway_auto_reply"); self.assertEqual((h, w), (XE.tree_sha(e["plugin_dir"])[0], []))
        open(os.path.join(e["plugin_dir"], "index.js"), "a").write("// trocado\n"); self.assertNotIn("gateway_auto_reply", self.att())      # hash mudou: atestacao nao cobre
    def test_T19_plugin_novo_arquivo_ou_link_simbolico_nao_passa(self):
        e = self.ex()["processor_exec"]["gateway_auto_reply"]; open(os.path.join(e["plugin_dir"], "extra.mjs"), "w").write("x"); self.assertNotIn("gateway_auto_reply", self.att())
        os.remove(os.path.join(e["plugin_dir"], "extra.mjs")); os.symlink("/etc/hostname", os.path.join(e["plugin_dir"], "l.js")); h, w = self.eff("gateway_auto_reply"); self.assertIsNone(h)
    def test_T20_plugin_modificado_depois_do_inicio_do_gateway(self):
        e = self.ex()["processor_exec"]["gateway_auto_reply"]; t = time.time() + 5000; os.utime(os.path.join(e["plugin_dir"], "logic.mjs"), (t, t))
        self.assertIn("plugin_modificado_apos_o_inicio_do_gateway", self.eff("gateway_auto_reply")[1])
    def test_T21_systemctl_indisponivel_ou_erro_nao_atesta(self):
        def boom(argv): raise OSError("sem systemctl")
        XE.default_runner = boom; r = self.adm().reasons(); self.assertIn("delegation_nao_contido", r); self.assertEqual(self.att(), {})

if __name__ == "__main__":
    unittest.main()
