"""Homologação do resolver contra o painel/conector REAIS (staging): sobe um FastAPI mínimo em loopback com o router de produção e roda
as funções reais do conector (painel.js: achar, PROIBIDO, precisaConfirmar) sobre o OpenAPI vivo. Não toca o painel de produção.
Uso (VPS): ISIS_PAINEL_JS=/root/isis-mcp-bridge/painel.js /root/isis-task-panel/venv/bin/python -m unittest test_atencao_painel"""
import json, os, re, shutil, socket, sqlite3, subprocess, sys, tempfile, time, unittest, urllib.error, urllib.request
from pathlib import Path

AQUI = Path(__file__).resolve().parent; SRC = Path(os.environ.get("ISIS_SRC", AQUI.parent / "src")); PAINEL_JS = Path(os.environ.get("ISIS_PAINEL_JS", "/root/isis-mcp-bridge/painel.js"))


@unittest.skipUnless(PAINEL_JS.exists() and shutil.which("node"), "conector real indisponível neste ambiente")
class Resolver_no_painel_e_conector(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = Path(tempfile.mkdtemp()); (cls.d / "state/isis_atencao").mkdir(parents=True)
        db = cls.d / "t.sqlite3"; c = sqlite3.connect(db)
        c.execute("create table tasks(id integer, title text, status text, next_action text, due_at text, waiting_for text, priority text, owner text, hidden_at text, completed_at text)")
        c.execute("insert into tasks values(5,'Pagar fornecedor','aguardando_valmont','ligar e fechar o pagamento',null,'Valmont','alta','isis',null,null)"); c.commit(); c.close()
        s = socket.socket(); s.bind(("127.0.0.1", 0)); cls.porta = s.getsockname()[1]; s.close()
        cls.env = dict(os.environ, ISIS_WS=str(cls.d), ISIS_TASKDB=str(db), ISIS_TOOLS_DIR=str(SRC), PYTHONPATH=f"{SRC}:{AQUI}")
        app = cls.d / "app.py"; app.write_text("from fastapi import FastAPI\nimport atencao_mod\napp = FastAPI()\n@app.get('/tasks')\ndef tasks(): return []\napp.include_router(atencao_mod.router)\n")
        cls.srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", str(cls.porta), "--log-level", "warning"], cwd=cls.d, env=cls.env)
        for _ in range(50):
            try: urllib.request.urlopen(cls.url("/openapi.json"), timeout=1); break
            except Exception: time.sleep(0.2)
        r = subprocess.run([sys.executable, "-c", "import isis_atencao as a; r=a.preparar_ref('tarefa:5','preciso','Pagar fornecedor'); print(r)"], env=cls.env, capture_output=True, text=True, cwd=cls.d)
        cls.ref = r.stdout.strip().splitlines()[-1] if r.returncode == 0 else None
    @classmethod
    def tearDownClass(cls): cls.srv.terminate(); cls.srv.wait(5); shutil.rmtree(cls.d, ignore_errors=True)
    @classmethod
    def url(cls, p): return f"http://127.0.0.1:{cls.porta}{p}"
    def get(self, p):
        try:
            with urllib.request.urlopen(self.url(p), timeout=5) as r: return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e: return e.code, json.loads(e.read() or b"{}")
    def conector(self, metodo, caminho):
        src = PAINEL_JS.read_text().splitlines(); trecho = "\n".join(src[26:61])        # PROIBIDO, CONFIRMAR, modelo, achar, precisaConfirmar (funções reais)
        js = trecho + f"""
const sp = JSON.parse(process.argv[1]); const a = achar(sp, {json.dumps(metodo)}, {json.dumps(caminho)});
console.log(JSON.stringify({{modelo: a && a.modelo, proibido: PROIBIDO.some(r => r.test({json.dumps(caminho)})), confirmar: precisaConfirmar({json.dumps(metodo)}, {json.dumps(caminho)})}}));"""
        spec = urllib.request.urlopen(self.url("/openapi.json")).read().decode()
        o = subprocess.run(["node", "-e", js, spec], capture_output=True, text=True); self.assertEqual(o.returncode, 0, o.stderr); return json.loads(o.stdout)
    def test_ref_foi_criada(self): self.assertRegex(self.ref or "", r"^AT-[0-9A-F]{8}$")
    def test_conector_encontra_as_rotas_sem_pedir_confirmacao(self):
        r = self.conector("GET", f"/atencao/{self.ref}"); self.assertEqual((r["modelo"], r["proibido"], r["confirmar"]), ("/atencao/{ref}", False, False))
        r = self.conector("GET", "/atencao/plano"); self.assertEqual((r["modelo"], r["proibido"], r["confirmar"]), ("/atencao/plano", False, False))     # a mais específica vence a {ref}
    def test_resolver_devolve_contexto_atual_e_ferramentas(self):
        st, j = self.get(f"/atencao/{self.ref}"); self.assertEqual(st, 200); self.assertEqual((j["origem"], j["origem_id"]), ("tarefa", "5")); self.assertEqual(j["resumo_atual"]["status"], "aguardando_valmont")
        self.assertTrue(j["recuperar_com"])
    def test_privacidade_sem_texto_da_notificacao_segredos_ou_jids(self):
        st, j = self.get(f"/atencao/{self.ref}"); txt = json.dumps(j, ensure_ascii=False)
        for proib in ("app_token", "user_key", "@lid", "@s.whatsapp.net", "token"): self.assertNotIn(proib, txt)
    def test_entradas_invalidas_e_somente_leitura(self):
        self.assertEqual(self.get("/atencao/AT-ZZZZZZZZ")[0], 400); self.assertEqual(self.get("/atencao/AT-00000000")[0], 404); self.assertEqual(self.get("/atencao/..%2Fetc")[0], 404)
        for m in ("POST", "PUT", "DELETE"):
            rq = urllib.request.Request(self.url(f"/atencao/{self.ref}"), method=m, data=b"{}" if m != "DELETE" else None, headers={"content-type": "application/json"})
            try: urllib.request.urlopen(rq, timeout=5); self.fail(m)
            except urllib.error.HTTPError as e: self.assertEqual(e.code, 405)
    def test_plano_somente_leitura(self):
        st, j = self.get("/atencao/plano"); self.assertEqual(st, 200); self.assertTrue(j["somente_leitura"])
