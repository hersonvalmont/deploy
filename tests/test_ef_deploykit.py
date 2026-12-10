"""Kit de implantacao A-F (item 4): plano sem efeito, token de fase assinado pela raiz, backup, aceite medido, rollback automatico e manual.
Tudo contra uma arvore SINTETICA com systemd e /proc simulados. Nada toca a VPS, nenhuma mensagem, nenhum servico real."""
import hashlib, json, os, shutil, sys, tempfile, time, unittest, io, contextlib
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src")); sys.path.insert(0, os.path.dirname(__file__))
from test_ef_corretiva import ACK, DM, DEL
from isis_exec_flow_pilot import deploykit as DK, trustroot as RT, attestations as AT, executed as XE
from isis_exec_flow_pilot.staging_integration import patcher as PT

def tree_state(root):
    out = {}
    for p in sorted(Path(root).rglob("*")) if (Path := __import__("pathlib").Path) else []:
        if p.is_file() and "state.json" not in p.name:
            out[str(p.relative_to(root))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out

class FakeSystem:
    """systemd + /proc de mentira: restart troca o PID e recria /proc/<pid> (cmdline = script da unidade; inicio = agora+100)."""
    def __init__(self, proc_root, tools, gateway_file=None):
        self.proc, self.units, self.next_pid, self.fail_active, self.no_port, self.calls = proc_root, {}, 4000, set(), False, []
        for k, (fn, unit) in DK.PROCS.items(): self.units[unit] = {"pid": 0, "script": os.path.join(tools, fn), "user": False}
        self.units[DK.GATEWAY_UNIT] = {"pid": 0, "script": None, "user": True}
        for u in self.units: self._start(u)
    def _start(self, unit):
        self.next_pid += 1; u = self.units[unit]; u["pid"] = self.next_pid; d = os.path.join(self.proc, str(u["pid"])); os.makedirs(d, exist_ok=True)
        if u["script"]: open(os.path.join(d, "cmdline"), "wb").write(("/usr/bin/python3\0%s\0" % u["script"]).encode())
        t = time.time() + 100; os.utime(d, (t, t))
    def __call__(self, argv):
        self.calls.append(list(argv)); a = [x for x in argv if x != "--user"]
        if a[0] == "ss": return "LISTEN 0 511 127.0.0.1:%d 0.0.0.0:*\n" % 18789 if not self.no_port else ""
        cmd, unit = a[1], a[-1]
        if cmd == "restart": self._start(unit); return ""
        if cmd == "is-active": return "failed\n" if unit in self.fail_active else "active\n"
        if cmd == "show": return "%d\n" % self.units[unit]["pid"]
        if cmd == "cat":
            s = self.units[unit]["script"]; return "ExecStart=/usr/bin/python3 %s\n" % s if s else "ExecStart=/usr/bin/node /x/dist/index.js gateway\n"
        raise OSError("comando nao previsto " + " ".join(argv))

class Mundo(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ef-kit-"); self.addCleanup(shutil.rmtree, self.tmp, True); t = self.tmp
        self.tools, self.ext, self.bk, self.sd, self.proc = [os.path.join(t, n) for n in ("tools", "ext", "bk", "scope", "proc")]
        for d in (self.tools, self.ext, self.proc): os.makedirs(d)
        os.makedirs(os.path.join(self.ext, "plugin-existente")); open(os.path.join(self.ext, "plugin-existente", "index.js"), "w").write("// existente\n")
        for n, txt in (("isis_ack_rapido.py", ACK), ("isis_dm_complement.py", DM), ("isis_delegation.py", DEL)): open(os.path.join(self.tools, n), "w").write(txt)
        self.cfg = os.path.join(t, "openclaw.json"); open(self.cfg, "w").write("{}")
        self.art = os.path.join(t, "art"); PT.build(self.tools, self.art); os.makedirs(os.path.join(self.art, "chaves"))
        self.root, self.att = RT.RootSigner(), AT.AttestationSigner()
        open(os.path.join(self.art, "chaves", RT.ROOT_PEM), "wb").write(self.root.public_pem()); open(os.path.join(self.art, "chaves", "attestation_public.pem"), "wb").write(self.att.public_pem())
        self.sys = FakeSystem(self.proc, self.tools)
        self.P = DK.Paths(tools=self.tools, extensions=self.ext, config=self.cfg, backups=self.bk, scope_dir=self.sd, state_dir=os.path.join(t, "state"), proc_root=self.proc)
        self.now = [time.time()]; self.kit = DK.Kit(self.art, self.P, self.sys, lambda: self.now[0], self.root.public_pem(), tag="t", sleep=lambda s: None)
        self.originais = {n: open(os.path.join(self.tools, n), "rb").read() for n in ("isis_ack_rapido.py", "isis_dm_complement.py", "isis_delegation.py")}
    def tok(self, phase, signer=None, msha=None, valid=3600):
        return (signer or self.root).phase(phase, msha or self.kit.msha, self.now[0] + valid)
    def go(self, phase, **kw): return self.kit.apply(phase, self.tok(phase, **kw))
    def seq(self, upto):
        for p in DK.PHASES[:DK.PHASES.index(upto) + 1]:
            if p == "E": continue
            r = self.go(p); self.assertTrue(r["aplicado"], r)
    def sign_attestations(self, valid=None):
        hs, _ = XE.effective_hashes({"processor_exec": {k: {"unit": u, "file": os.path.join(self.tools, f)} for k, (f, u) in DK.PROCS.items()} | {"gateway_auto_reply": {"unit": DK.GATEWAY_UNIT, "user": True, "plugin_dir": os.path.join(self.ext, DK.PLUGIN)}}}, self.sys, self.proc)
        items = [self.att.attest(k, h, self.now[0] + 90000, "ev-" + k) for k, h in hs.items()]; json.dump(items, open(os.path.join(self.sd, "attestations.json"), "w"))
    def raw(self): return {n: open(os.path.join(self.tools, n), "rb").read() for n in self.originais}

class Kit(Mundo):
    def test_K01_plano_nao_muda_nada(self):
        antes = (tree_state(self.tmp), len(self.sys.calls))
        for p in DK.PHASES: self.assertTrue(self.kit.plan(p)["steps"])
        self.assertEqual((tree_state(self.tmp), len(self.sys.calls)), antes)
    def test_K02_sem_token_valido_nada_e_aplicado(self):
        antes = tree_state(self.tmp)
        for tok in (None, self.tok("A", signer=RT.RootSigner()), self.tok("B"), self.tok("A", msha="f" * 64), self.tok("A", valid=-5)):
            r = self.kit.apply("A", tok); self.assertFalse(r["aplicado"]); self.assertTrue(r["recusado"])
        self.assertEqual(tree_state(self.tmp), antes)
        k2 = DK.Kit(self.art, self.P, self.sys, lambda: self.now[0], None, tag="t"); self.assertEqual(k2.apply("A", self.tok("A"))["recusado"], ["raiz_publica_nao_informada"])
    def test_K03_token_de_artefatos_alterados_apos_a_assinatura_e_recusado(self):
        tok = self.tok("A"); open(os.path.join(self.art, "isis_ack_rapido.py"), "a").write("# adulterado\n")
        k = DK.Kit(self.art, self.P, self.sys, lambda: self.now[0], self.root.public_pem(), tag="t"); self.assertIn("manifesto_de_artefatos_diferente_do_autorizado", k.apply("A", tok)["recusado"])
    def test_K04_fase_A_backup_verificavel_e_nada_alterado(self):
        r = self.go("A"); self.assertTrue(r["aplicado"]); self.assertEqual(self.raw(), self.originais)
        sums = open(os.path.join(self.bk, "t", "SHA256SUMS")).read().splitlines(); self.assertEqual(len(sums), 4)
        for ln in sums: h, f = ln.split("  "); self.assertEqual(hashlib.sha256(open(os.path.join(self.bk, "t", f), "rb").read()).hexdigest(), h)
    def test_K05_fase_B_chaves_protegidas_e_raiz_conferida(self):
        self.go("A"); r = self.go("B"); self.assertTrue(r["aplicado"], r); self.assertEqual(r["root_fingerprint"], RT.fingerprint(self.root.public_pem()))
        for n in (RT.ROOT_PEM, "attestation_public.pem"): self.assertEqual(oct(os.stat(os.path.join(self.sd, n)).st_mode & 0o777), "0o444")
    def test_K06_fase_B_raiz_que_autorizou_diferente_da_instalada_reverte(self):
        self.go("A"); s = RT.RootSigner(); self.kit.root_pem = s.public_pem(); r = self.kit.apply("B", s.phase("B", self.kit.msha, self.now[0] + 99))
        self.assertFalse(r["aplicado"]); self.assertIn("raiz_instalada_difere_da_raiz_que_autorizou", r["problemas"]); self.assertFalse(os.path.exists(os.path.join(self.sd, RT.ROOT_PEM)))
    def test_K07_fase_C_exige_A_instala_um_a_um_e_mede_o_hash_executado(self):
        r = self.go("C"); self.assertEqual(r["problemas"], ["fase_A_nao_aplicada"]); self.assertEqual(self.raw(), self.originais)
        self.go("A"); r = self.go("C"); self.assertTrue(r["aplicado"], r); self.assertEqual(r["servicos"], ["ack_rapido", "dm_complement", "delegation"])
        for k, (fn, unit) in DK.PROCS.items():
            h, why = XE.effective({"unit": unit, "file": os.path.join(self.tools, fn)}, self.sys, self.proc); self.assertEqual((h, why), (self.kit.man_meta[k]["patched_sha256"], []))
        self.assertTrue(os.path.exists(os.path.join(self.tools, "isis_exclusivity_gate.py")))
    def test_K08_fase_C_falha_no_terceiro_servico_reverte_todos_para_o_original(self):
        self.go("A"); self.sys.fail_active.add("isis-delegation.service"); r = self.go("C")
        self.assertFalse(r["aplicado"]); self.assertEqual(self.raw(), self.originais); self.assertFalse(os.path.exists(os.path.join(self.tools, "isis_exclusivity_gate.py")))
        self.sys.fail_active.clear()
        for k, (fn, unit) in DK.PROCS.items(): self.assertEqual(XE.effective({"unit": unit, "file": os.path.join(self.tools, fn)}, self.sys, self.proc)[0], hashlib.sha256(self.originais[fn]).hexdigest())
    def test_K09_fase_C_recusa_se_a_producao_mudou_desde_o_build(self):
        self.go("A"); open(os.path.join(self.tools, "isis_delegation.py"), "a").write("# mudou em producao\n"); mudou = self.raw(); n0 = len(self.sys.calls); r = self.go("C")
        self.assertFalse(r["aplicado"]); self.assertIn("arquivo_em_producao_mudou_desde_o_build:isis_delegation.py", r["problemas"])
        self.assertEqual(self.raw(), mudou); self.assertFalse(any(c[1:2] == ["restart"] for c in self.sys.calls[n0:]))          # nada trocado, nada reiniciado, mudanca legitima preservada
        self.assertFalse(os.path.exists(os.path.join(self.tools, "isis_exclusivity_gate.py")))
    def test_K10_fase_D_plugin_novo_trava_de_uma_hora_e_aceite(self):
        self.go("A"); r = self.go("D"); self.assertTrue(r["aplicado"], r); self.assertTrue(os.path.isdir(os.path.join(self.ext, DK.PLUGIN))); self.assertTrue(os.path.isdir(os.path.join(self.ext, "plugin-existente")))
        self.assertEqual(self.go("D")["problemas"], ["plugin_ja_existe_no_destino"])
        self.kit.rollback("D"); self.assertFalse(os.path.exists(os.path.join(self.ext, DK.PLUGIN)))                                 # a reversao passa pela trava
        r = self.go("D"); self.assertFalse(r["aplicado"]); self.assertTrue(any("trava de 1 reinicio por hora" in x for x in r["problemas"])); self.assertFalse(os.path.exists(os.path.join(self.ext, DK.PLUGIN)))
        self.now[0] += 3700; self.assertTrue(self.go("D")["aplicado"])
    def test_K11_fase_D_aceite_falho_porta_ausente_reverte_o_plugin(self):
        self.go("A"); self.sys.no_port = True; r = self.go("D"); self.assertFalse(r["aplicado"]); self.assertTrue(r["revertido"]); self.assertFalse(os.path.exists(os.path.join(self.ext, DK.PLUGIN)))
    def test_K12_fase_D_arvore_do_plugin_fora_do_manifesto_recusa(self):
        self.go("A"); self.kit.man_meta["gateway_auto_reply"]["patched_sha256"] = "0" * 64; r = self.go("D"); self.assertEqual(r["problemas"], ["arvore_do_plugin_nao_confere_com_o_manifesto"]); self.assertFalse(os.path.exists(os.path.join(self.ext, DK.PLUGIN)))
    def test_K13_fase_E_pedido_com_hash_efetivo_e_atestacoes_assinadas(self):
        self.seq("D"); r = self.go("E"); self.assertFalse(r["aplicado"]); self.assertIn("aguardando_atestacoes_assinadas_fora_da_vps", r["problemas"])
        self.assertEqual(sorted(r["pedido"]), ["ack_rapido", "delegation", "dm_complement", "gateway_auto_reply"]); self.assertTrue(all(r["pedido"].values()))
        self.sign_attestations(); self.assertTrue(self.go("E")["aplicado"])
        json.dump([self.att.attest(k, "0" * 64, self.now[0] + 90000, "e") for k in r["pedido"]], open(os.path.join(self.sd, "attestations.json"), "w")); self.assertEqual(len(self.go("E")["problemas"]), 4)
    def test_K14_fase_F_canario_sem_mensagem_e_sem_residuos(self):
        self.seq("D"); antes = tree_state(self.tools); r = self.go("F"); self.assertTrue(r["aplicado"], r); self.assertEqual(r["mensagens_enviadas"], 0); self.assertEqual(tree_state(self.tools), antes)
        self.assertEqual([f for f in os.listdir(self.sd) if f.startswith("canario")], [])
    def test_K15b_rollback_nao_sobrescreve_mudanca_feita_depois(self):
        self.go("A"); self.assertTrue(self.go("C")["aplicado"]); p = os.path.join(self.tools, "isis_ack_rapido.py"); open(p, "a").write("# ajuste legitimo posterior\n"); depois = open(p, "rb").read()
        r = self.kit.rollback("C"); self.assertFalse(r["ok"]); self.assertEqual(r["avisos"], ["alterado_depois_nao_restaurado:isis_ack_rapido.py"]); self.assertEqual(open(p, "rb").read(), depois)
        self.assertEqual(open(os.path.join(self.tools, "isis_delegation.py"), "rb").read(), self.originais["isis_delegation.py"])
    def test_K15_rollback_completo_restaura_o_estado_original_byte_a_byte(self):
        antes = {k: v for k, v in tree_state(self.tmp).items() if not k.startswith(("bk/", "proc/"))}; self.seq("D"); self.sign_attestations(); self.assertTrue(self.go("E")["aplicado"]); self.assertTrue(self.go("F")["aplicado"])
        for p in reversed("BCDE"): self.kit.rollback(p)
        depois = {k: v for k, v in tree_state(self.tmp).items() if not k.startswith(("bk/", "proc/"))}
        extra = {k for k in depois if k not in antes}; self.assertEqual(extra, set()); self.assertEqual({k: depois[k] for k in antes}, antes)
        self.assertEqual(sorted(os.listdir(self.ext)), ["plugin-existente"])
    def test_K16_cli_plano_e_apply_sem_token(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf): rc = DK.main(["plan", "--phase", "C", "--artifacts", self.art])
        self.assertEqual(rc, 0); self.assertEqual(json.loads(buf.getvalue())["phase"], "C")
        with contextlib.redirect_stdout(io.StringIO()): rc = DK.main(["apply", "--phase", "A", "--artifacts", self.art, "--root-pem", os.path.join(self.art, "chaves", RT.ROOT_PEM)])
        self.assertEqual(rc, 3); self.assertEqual(self.raw(), self.originais)
        with contextlib.redirect_stdout(io.StringIO()): rc = DK.main(["apply", "--phase", "A", "--artifacts", self.art, "--root-pem", os.path.join(self.art, "chaves", RT.ROOT_PEM), "--root-fingerprint", "0" * 64])
        self.assertEqual(rc, 3)

if __name__ == "__main__":
    unittest.main()
