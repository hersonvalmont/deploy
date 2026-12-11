"""Homologação do Attention Center V1.0. Sem rede: AC._post é simulado; todo estado em diretório temporário.
Uso (na VPS, staging): ISIS_TOOLS=<dir com isis_alerta_critico.py+patched> python3 -m unittest test_atencao_v1"""
import hashlib, importlib, json, os, shutil, subprocess, sys, tempfile, time, unittest
from pathlib import Path
AQUI = Path(__file__).resolve().parent
TOOLS = Path(os.environ.get("ISIS_TOOLS", AQUI.parent / "staging/tools"))
SRC = Path(os.environ.get("ISIS_SRC", AQUI.parent / "src"))
PATCH = Path(os.environ.get("ISIS_PATCH", AQUI.parent / "patches/aplicar_atencao_v1.py"))
os.environ["ISIS_SEM_ENVIO"] = "1"

# chaves reais observadas no log de produção (prioridade 2 aparece sem prioridade no log)
CHAVES_P2 = ["comunicado-grupo", "engelinhas-mencao", "cobranca-20261201", "porta:123", "despertar-1", "bloqueio-x", "sair-1", "daize-1"]
CHAVES_P1 = ["sistema-queda", "pix-preparado", "contato-1-a", "dec-vencida:1", "dec-pac:1", "radar-sem-resposta", "wa-socket-queda1", "maratoninha-1", "wa-sla-1"]
CHAVES_P0 = ["tarefa:2256", "amanha-1", "atrasadas-1", "hub-doc-9", "sistema-volta", "treino:1-1", "das-mei1", "tv:1"]


def carregar(patch=False):
    d = Path(tempfile.mkdtemp()); (d / "tools").mkdir()
    for f in ("isis_alerta_critico.py", "isis_politica_alertas.py"): shutil.copy(TOOLS / f, d / "tools" / f)
    shutil.copy(SRC / "isis_atencao.py", d / "tools" / "isis_atencao.py")
    if patch:
        r = subprocess.run([sys.executable, str(PATCH), str(d / "tools/isis_alerta_critico.py")], capture_output=True, text=True); assert "aplicado" in r.stdout, r.stdout
    for m in ("isis_alerta_critico", "isis_politica_alertas", "isis_atencao"): sys.modules.pop(m, None)
    sys.path.insert(0, str(d / "tools")); os.environ["ISIS_WS"] = str(d / "ws")
    import isis_alerta_critico as AC, isis_atencao as AT
    AC.ST = d / "st"; AC.ST.mkdir(); AC.CFG = AC.ST / "config.json"; AC.PEND = AC.ST / "pend.json"; AC.LOG = AC.ST / "log.jsonl"
    AC.CFG.write_text(json.dumps({"user_key": "U", "app_token": "GERAL"}))
    enviados = []
    def post(rota, dados): enviados.append((rota, dict(dados))); return {"status": 1, "receipt": "REC" + str(len(enviados)), "request": "RQ"}
    AC._post = post
    return d, AC, AT, enviados


def cfg(d, **k):
    p = d / "st/config.json"; c = json.loads(p.read_text()); c.update(k); p.write_text(json.dumps(c))


class Base(unittest.TestCase):
    patch = True
    def setUp(self):
        self.d, self.AC, self.AT, self.env = carregar(self.patch); os.environ.pop("ISIS_ATENCAO_MODO", None)
        self.AT.ST = self.d / "ws/state/isis_atencao"
    def modo(self, m): os.environ["ISIS_ATENCAO_MODO"] = m
    def tearDown(self): os.environ.pop("ISIS_ATENCAO_MODO", None); shutil.rmtree(self.d, ignore_errors=True)


class T01_Regressao_modo_off(Base):
    def test_payload_identico_com_e_sem_patch(self):
        ok, _ = self.AC.enviar("T", "x", "tarefa:1", url="https://u", prioridade=0, url_titulo="Abrir", app="tarefas")
        pat = self.env[-1][1]
        d2, AC2, _, env2 = carregar(patch=False)
        AC2.enviar("T", "x", "tarefa:1", url="https://u", prioridade=0, url_titulo="Abrir", app="tarefas")
        self.assertEqual(pat, env2[-1][1]); shutil.rmtree(d2, ignore_errors=True)
    def test_prio2_mantem_retry_expire_som(self):
        self.AC.enviar("C", "x", "porta:1", prioridade=2, retry=60, expire=3600)
        p = self.env[-1][1]; self.assertEqual((p["priority"], p["retry"], p["expire"]), (2, 60, 3600))
    def test_tecnico_continua_sem_envio(self):
        ok, r = self.AC.enviar("T", "x", "wa-sla-1"); self.assertFalse(ok); self.assertEqual(self.env, [])


class T02_Classificacao(Base):
    def test_prio2_nunca_rebaixada(self):
        for k in CHAVES_P2: self.assertEqual(self.AT.classificar(k, 2)[0], "critico", k)
    def test_alta_nunca_vira_info(self):
        for k in CHAVES_P1 + CHAVES_P0: self.assertNotEqual(self.AT.classificar(k, 1)[0], "info", k)
    def test_so_tres_niveis(self):
        for k in CHAVES_P2 + CHAVES_P1 + CHAVES_P0:
            for p in (2, 1, 0, -1, None): self.assertIn(self.AT.classificar(k, p)[0], self.AT.NIVEIS)
    def test_tarefas_rotina_sao_info(self):
        for k in CHAVES_P0: self.assertEqual(self.AT.classificar(k, 0)[0], "info", k)
    def test_decisoes_sao_preciso(self):
        for k in ("dec-vencida:1", "dec-pac:2", "contato-1-a", "pix-preparado", "radar-sem-resposta"): self.assertEqual(self.AT.classificar(k, 1)[0], "preciso", k)
    def test_queda_do_sistema_e_critico_mesmo_prio1(self):
        self.assertEqual(self.AT.classificar("sistema-queda", 1)[0], "critico")


class T03_Modos(Base):
    def test_observar_nao_altera_payload_e_loga(self):
        self.modo("observar"); self.AC.enviar("T", "x", "tarefa:1", url="https://u", prioridade=0, app="tarefas")
        p = self.env[-1][1]; self.assertEqual((p["priority"], p["url"], p["title"]), (0, "https://u", "T"))
        self.assertIn("classificado", (self.AT.ST / "log.jsonl").read_text())
    def test_ativo_info_fica_silencioso(self):
        self.modo("ativo"); self.AC.enviar("T", "x", "tarefa:1", url="https://u", prioridade=0, app="tarefas")
        self.assertEqual(self.env[-1][1]["priority"], -1)
    def test_ativo_info_pode_desligar_silencio(self):
        self.modo("ativo"); cfg(self.d, info_silencioso=False); self.AC.enviar("T", "x", "tarefa:1", prioridade=0)
        self.assertEqual(self.env[-1][1]["priority"], 0)
    def test_ativo_critico_preservado(self):
        self.modo("ativo"); self.AC.enviar("C", "x", "porta:1", prioridade=2, retry=60, expire=3600)
        p = self.env[-1][1]; self.assertEqual((p["priority"], p["retry"], p["expire"]), (2, 60, 3600))
    def test_ativo_usa_token_do_app_novo_se_existir_senao_geral(self):
        self.modo("ativo"); self.AC.enviar("C", "x", "porta:1", prioridade=2)
        self.assertEqual(self.env[-1][1]["token"], "GERAL"); self.assertTrue(self.env[-1][1]["title"].startswith("🔴"))
        cfg(self.d, apps={"critico": "TOK_CRIT"}); self.AC.enviar("C", "x", "porta:2", prioridade=2)
        self.assertEqual(self.env[-1][1]["token"], "TOK_CRIT"); self.assertEqual(self.env[-1][1]["title"], "C")
    def test_modo_invalido_vira_off(self):
        os.environ["ISIS_ATENCAO_MODO"] = "xyz"; self.assertEqual(self.AT.modo(), "off")
    def test_falha_do_modulo_nao_derruba_envio(self):
        self.modo("ativo"); self.AT.preparar = lambda *a, **k: 1 / 0
        ok, _ = self.AC.enviar("C", "x", "porta:1", prioridade=2); self.assertTrue(ok)


class T04_Acao_GPT_e_privacidade(Base):
    def test_url_so_referencia_opaca(self):
        self.modo("ativo"); cfg(self.d, acao_gpt=True)
        self.AC.enviar("Pagar Maria R$ 1500", "segredo-corpo 123", "tarefa:77", url="https://isis.x/tarefas/?tarefa=77", prioridade=0, url_titulo="Abrir no Ísis Control")
        p = self.env[-1][1]; self.assertTrue(p["url"].startswith("https://chatgpt.com/?q="))
        import re as _re; sem_ref = _re.sub(r"AT-[0-9A-F]{8}", "", p["url"])
        for tabu in ("Maria", "1500", "segredo", "77"): self.assertNotIn(tabu, sem_ref)
        self.assertIn("AT-", p["url"]); self.assertEqual(p["url_title"], "Resolver com Ísis")
        self.assertIn("Control: https://isis.x/tarefas/?tarefa=77", p["message"])      # fallback preservado
    def test_acao_gpt_desligada_mantem_control(self):
        self.modo("ativo"); self.AC.enviar("T", "x", "tarefa:7", url="https://c", prioridade=0, url_titulo="Abrir")
        p = self.env[-1][1]; self.assertEqual((p["url"], p["url_title"]), ("https://c", "Abrir"))
    def test_mensagem_nunca_passa_de_1000(self):
        self.modo("ativo"); cfg(self.d, acao_gpt=True); self.AC.enviar("T", "z" * 2000, "tarefa:7", url="https://c", prioridade=0)
        self.assertLessEqual(len(self.env[-1][1]["message"]), 1000)


class T05_Referencias_e_estados(Base):
    def test_dedup_mesma_chave_mesmo_dia(self):
        a = self.AT.criar_ref("tarefa:1", "info", "x"); b = self.AT.criar_ref("tarefa:1", "info", "x"); c = self.AT.criar_ref("tarefa:2", "info", "x")
        self.assertEqual(a, b); self.assertNotEqual(a, c)
    def test_resolver_somente_leitura_sem_texto_da_mensagem(self):
        r = self.AT.criar_ref("tarefa:9", "info", "Resolver com Ísis", 9); v = self.AT.resolver(r)
        self.assertTrue(v["ok"]); self.assertEqual(v["tarefa"], 9); self.assertIn("confirmação", v["regra"])
    def test_ref_invalida_e_expirada(self):
        self.assertFalse(self.AT.resolver("AT-ZZZZZZZZ")["ok"])
        r = self.AT.criar_ref("k", "info", "x"); self.assertFalse(self.AT.resolver(r, agora=time.time() + 8 * 86400)["ok"])
    def test_estados_enviado_ciente_decidido_delegado_resolvido(self):
        r = self.AT.criar_ref("k", "preciso", "x")
        self.assertFalse(self.AT.marcar(r, "resolvido"))                 # sem evidência
        self.assertTrue(self.AT.marcar(r, "ciente")); self.assertTrue(self.AT.marcar(r, "decidido")); self.assertTrue(self.AT.marcar(r, "delegado"))
        self.assertFalse(self.AT.marcar(r, "ciente"))                    # não retrocede
        self.assertTrue(self.AT.marcar(r, "resolvido", "recibo ENTREGUE #123")); self.assertEqual(self.AT.resolver(r)["estado"], "resolvido")


class T06_Patch(Base):
    patch = False
    def test_ancoras_idempotencia_e_rollback(self):
        alvo = self.d / "tools/isis_alerta_critico.py"; h0 = hashlib.sha256(alvo.read_bytes()).hexdigest()
        run = lambda *a: subprocess.run([sys.executable, str(PATCH), str(alvo), *a], capture_output=True, text=True).stdout
        self.assertIn("aplicado", run()); h1 = hashlib.sha256(alvo.read_bytes()).hexdigest(); self.assertNotEqual(h0, h1)
        self.assertIn("já aplicado", run()); self.assertEqual(h1, hashlib.sha256(alvo.read_bytes()).hexdigest())
        run("--reverter"); self.assertEqual(h0, hashlib.sha256(alvo.read_bytes()).hexdigest())
    def test_aborta_sem_alterar_se_ancora_mudou(self):
        alvo = self.d / "tools/isis_alerta_critico.py"; alvo.write_text(alvo.read_text().replace('"title": titulo[:250]', '"title": titulo[:240]'))
        h = hashlib.sha256(alvo.read_bytes()).hexdigest()
        out = subprocess.run([sys.executable, str(PATCH), str(alvo)], capture_output=True, text=True).stdout
        self.assertIn("ABORTADO", out); self.assertEqual(h, hashlib.sha256(alvo.read_bytes()).hexdigest())


class T07_Ciente_por_app(Base):
    def test_recibo_conferido_com_token_do_app_do_envio(self):
        self.modo("ativo"); cfg(self.d, apps={"critico": "TOK_CRIT"})
        self.AC.enviar("C", "x", "porta:1", prioridade=2)
        usados = []
        self.AC._post_get = lambda rota: (usados.append(rota), {"acknowledged": 1})[1]
        self.AC.conferir_ciente()
        self.assertIn("token=TOK_CRIT", usados[0]); self.assertEqual(json.loads(self.AC.PEND.read_text()), {})
    def test_recibo_sem_app_usa_token_geral(self):
        self.AC.enviar("C", "x", "porta:1", prioridade=2); usados = []
        self.AC._post_get = lambda rota: (usados.append(rota), {"acknowledged": 1})[1]; self.AC.conferir_ciente()
        self.assertIn("token=GERAL", usados[0])

if __name__ == "__main__": unittest.main()
