"""Attention Center V1.1 - testes dos pontos da auditoria independente (1..8). Sem rede, sem envio real; estado em diretórios temporários.
Uso: ISIS_TOOLS=<dir com isis_alerta_critico.py original> python3 -m unittest test_atencao_auditoria"""
import json, multiprocessing, os, re, shutil, sqlite3, subprocess, sys, tempfile, threading, time, unittest
from datetime import datetime
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_atencao_v1 import Base, carregar, cfg, SRC, PATCH, TOOLS, AQUI
PAINEL_REAL = Path(os.environ.get("ISIS_PANEL_APP", "/root/isis-task-panel/app"))
TOOLS_REAIS = Path(os.environ.get("ISIS_TOOLS_REAIS", "/root/.openclaw/workspace/tools"))


class Prov:
    """Pushover simulado: recibo só responde/cancela com o MESMO token usado no envio (como o Pushover real)."""
    def __init__(s): s.calls = []; s.rec = {}; s.n = 0
    def post(s, rota, dados):
        s.calls.append(("POST", rota, dict(dados)))
        if rota == "messages.json":
            if "EXC" in dados["title"]: raise TimeoutError("t")
            if "REJ" in dados["title"]: return {"status": 0, "errors": ["application token is invalid"]}
            s.n += 1; r = f"REC{s.n:03d}"
            if dados.get("priority") == 2: s.rec[r] = dados["token"]
            return {"status": 1, "receipt": r, "request": "RQ%d" % s.n}
        m = re.match(r"receipts/(.+)/cancel.json", rota)
        return {"status": 1 if s.rec.get(m.group(1)) == dados["token"] else 0}
    def get(s, rota):
        s.calls.append(("GET", rota))
        m = re.match(r"receipts/(.+)\.json\?token=(.+)", rota)
        return {"status": 1, "acknowledged": 1} if s.rec.get(m.group(1)) == m.group(2) else {"status": 0, "errors": ["invalid"]}


class B2(Base):
    def setUp(self):
        super().setUp(); self.prov = Prov(); self.AC._post = self.prov.post; self.AC._post_get = self.prov.get


class I_Observar_paridade(B2):           # ajuste da auditoria: observar decide EXATAMENTE como o ativo
    def decide(self, modo, chave, prio, texto="x"):
        self.modo(modo); self.AT.preparar("t", texto, chave, "https://c", "Abrir", prio, "tarefas", {"user_key": "U", "app_token": "G", "apps": {"preciso": "TP"}})
        return json.loads((self.AT.ST / "log.jsonl").read_text().splitlines()[-1])
    def test_mesma_decisao_e_mesma_leitura_de_tarefas_em_observar_e_ativo(self):
        tdb = self.d / "t.sqlite3"; c = sqlite3.connect(tdb)
        c.execute("create table tasks(id integer, title text, status text, next_action text, due_at text, waiting_for text, priority text, hidden_at text, completed_at text)")
        c.execute("insert into tasks values(2,'b','aguardando_valmont','x',null,'V','urgente',null,null)"); c.execute("insert into tasks values(1,'a','aguardando_valmont','x',null,'V','normal',null,null)")
        c.execute("insert into tasks values(11,'c','aguardando_valmont','x',null,'V','normal',null,null)"); c.commit(); c.close(); self.AT.TASKDB = tdb
        casos = [("tarefa:1", 0, "x"), ("tarefa:2", 0, "x"), ("cobranca-1", 2, "#11 (4 d) x"), ("cobranca-2", 2, "#11 (1 d) x"), ("porta:1", 2, "x"), ("pessoas-confirmar", 0, "x"), ("amanha-1", 0, "x")]
        for ch, p, tx in casos:
            a = self.decide("observar", ch, p, tx); b = self.decide("ativo", ch, p, tx)
            for k in ("nivel", "prio_final", "app_final", "motivo", "fonte"): self.assertEqual(a[k], b[k], (ch, k))
        self.assertEqual(self.decide("observar", "tarefa:2", 0)["fonte"], "tasks"); self.assertEqual(self.decide("observar", "tarefa:2", 0)["nivel"], "preciso")
    def fixture_tasks(self):
        tdb = self.d / "t.sqlite3"; c = sqlite3.connect(tdb); c.execute("create table tasks(id,title,status,next_action,due_at,waiting_for,priority)"); c.commit(); c.close(); self.AT.TASKDB = tdb
    def test_observar_nao_cria_referencia_nem_altera_payload(self):
        self.fixture_tasks(); self.modo("observar"); self.AC.enviar("T", "x", "tarefa:1", url="https://u", prioridade=0, app="tarefas")
        p = self.prov.calls[0][2]; self.assertEqual((p["priority"], p["url"], p["title"], p["token"]), (0, "https://u", "T", "GERAL"))
        self.assertEqual(sorted(x.name for x in self.AT.ST.glob("*")), ["log.jsonl"])
    def test_resumo_da_observacao(self):
        self.modo("observar")
        for i in range(3): self.AC.enviar("T", "x", f"tarefa:{i}", prioridade=0)
        self.AC.enviar("C", "x", "porta:1", prioridade=2); r = self.AT.resumo(1)
        self.assertEqual((r["total"], r["por_nivel"]), (4, {"info": 3, "critico": 1})); self.assertEqual(r["prioridade_que_o_ativo_mudaria"], {"tarefa 0->-1": 3})


class J_Disjuntor_de_latencia(B2):
    def test_leitura_lenta_ou_com_erro_abre_disjuntor_e_envio_segue_identico(self):
        self.modo("observar"); self.AT.TASKDB = self.d / "nao-existe.sqlite3"            # erro de leitura
        ok, _ = self.AC.enviar("T", "x", "tarefa:1", url="https://u", prioridade=0, app="tarefas"); self.assertTrue(ok)
        self.assertEqual(self.prov.calls[0][2]["priority"], 0); self.assertTrue(self.AT._disjuntor_aberto())
        self.assertIn("disjuntor", (self.AT.ST / "log.jsonl").read_text())
        self.AT.contexto_tarefa(1)                                                          # aberto: nem tenta ler
    def test_lento_abre_e_fecha_apos_pausa(self):
        tdb = self.d / "t.sqlite3"; c = sqlite3.connect(tdb); c.execute("create table tasks(id,title,status,next_action,due_at,waiting_for,priority)"); c.commit(); c.close(); self.AT.TASKDB = tdb
        self.AT.LIMITE_MS = -1; self.AT.contexto_tarefa(1); self.assertTrue(self.AT._disjuntor_aberto())
        (self.AT.ST / "disjuntor").write_text(str(time.time() - 1)); self.assertFalse(self.AT._disjuntor_aberto())
    def test_resumo_inclui_latencia_acumulada(self):
        self.modo("observar"); self.AC.enviar("T", "x", "porta:1", prioridade=2); r = self.AT.resumo(1)
        self.assertIn("ms_soma", r); self.assertIn("ms_p95", r); self.assertIn("disjuntor_aberturas", r)


class K_Incerto_nao_repete(B2):
    def test_envio_incerto_nao_e_repetido_e_nao_chama_o_provedor(self):
        self.modo("ativo"); self.AC.enviar("EXC", "x", "porta:1", prioridade=2); n = len(self.prov.calls)
        ok, info = self.AC.enviar("C", "x", "porta:1", prioridade=2); self.assertEqual((ok, info), (False, "incerto_nao_repetido")); self.assertEqual(len(self.prov.calls), n)
        self.assertIn("incerto_nao_repetido", (self.AT.ST / "log.jsonl").read_text())
    def test_outra_chave_nao_e_afetada_e_politica_repetir_libera(self):
        self.modo("ativo"); self.AC.enviar("EXC", "x", "porta:1", prioridade=2)
        self.assertTrue(self.AC.enviar("C", "x", "porta:2", prioridade=2)[0])
        cfg(self.d, incerto_politica="repetir"); self.assertTrue(self.AC.enviar("C", "x", "porta:1", prioridade=2)[0])
    def test_reconciliado_por_evidencia_libera(self):
        self.modo("ativo"); self.AC.enviar("EXC", "x", "porta:1", prioridade=2)
        c = self.AT._db(); ref = c.execute("select ref from refs").fetchone()[0]; c.close()
        self.assertTrue(self.AT.marcar(ref, "ciente")); self.assertTrue(self.AC.enviar("C", "x", "porta:1", prioridade=2)[0])
    def test_observar_e_off_nunca_bloqueiam(self):
        for m in ("observar", "off"):
            self.modo(m); self.assertTrue(self.AC.enviar("C", "x", "porta:1", prioridade=2)[0])
            self.assertNotEqual(self.AC.enviar("EXC", "x", "porta:1", prioridade=2), (False, "incerto_nao_repetido"))


class A_Recibos_e_credenciais(B2):          # ponto 2
    def envia(self, chave="porta:1", **k):
        ok, rec = self.AC.enviar("C", "x", chave, prioridade=2, **k); self.assertTrue(ok); return rec
    def test_cancelar_e_recibo_usam_o_token_do_envio(self):
        self.modo("ativo"); cfg(self.d, apps={"critico": "TOK_CRIT"}); rec = self.envia()
        self.assertEqual(self.prov.rec[rec], "TOK_CRIT")
        self.assertEqual(self.AC.recibo(rec)["status"], 1); self.assertTrue(self.AC.cancelar(rec)); self.assertTrue(self.AC.cancelar(rec, "tarefas"))
        self.assertEqual(self.AC.recibo(rec, "agenda")["status"], 1)       # app explícito do chamador (despertar, delegação) não atrapalha
    def test_rollback_modo_off_continua_valido(self):
        self.modo("ativo"); cfg(self.d, apps={"critico": "TOK_CRIT"}); rec = self.envia(); self.modo("off")
        self.assertTrue(self.AC.cancelar(rec)); self.assertEqual(self.AC.recibo(rec)["status"], 1)
    def test_migracao_recibo_antigo_token_geral(self):
        self.modo("ativo"); rec = self.envia("porta:2"); self.assertEqual(self.prov.rec[rec], "GERAL")
        cfg(self.d, apps={"critico": "TOK_CRIT"}); self.assertTrue(self.AC.cancelar(rec))
    def test_rotacao_ou_remocao_do_token_falha_honesto_sem_excecao(self):
        self.modo("ativo"); cfg(self.d, apps={"critico": "TOK_CRIT"}); rec = self.envia(); cfg(self.d, apps={})
        self.assertFalse(self.AC.cancelar(rec)); self.assertEqual(self.AC.recibo(rec)["status"], 0)
    def test_sem_registro_comportamento_anterior_uma_unica_tentativa(self):
        self.AC.cancelar("BOGUS"); self.AC.recibo("BOGUS"); self.assertEqual(len([c for c in self.prov.calls]), 2)
    def test_conferir_ciente_usa_credencial_efetiva(self):
        self.modo("ativo"); cfg(self.d, apps={"critico": "TOK_CRIT"}); self.envia(); self.AC.conferir_ciente()
        self.assertEqual(json.loads(self.AC.PEND.read_text()), {}); self.assertIn("ciente", self.AC.LOG.read_text())
    def test_conferir_ciente_legado_sem_registro_igual_ao_anterior(self):
        rec = self.envia("porta:9"); self.AC.conferir_ciente(); self.assertEqual(json.loads(self.AC.PEND.read_text()), {})


class B_Observar_nao_muda_operacao(unittest.TestCase):   # ponto 5
    def roda(self, patch, modo):
        d, AC, AT, _ = carregar(patch=patch); AT.ST = d / "ws/state/isis_atencao"; AT.TASKDB = d / "t.sqlite3"
        c = sqlite3.connect(AT.TASKDB); c.execute("create table tasks(id,title,status,next_action,due_at,waiting_for,priority)"); c.commit(); c.close()
        if modo: os.environ["ISIS_ATENCAO_MODO"] = modo
        else: os.environ.pop("ISIS_ATENCAO_MODO", None)
        pv = Prov(); AC._post = pv.post; AC._post_get = pv.get; res = []
        for args in [("T", "x", "tarefa:1", "https://u", 0), ("C", "x", "porta:1", None, 2), ("P", "x", "pix-preparado", "https://p", 1), ("REJ", "x", "tarefa:2", None, 0),
                     ("EXC", "x", "porta:2", None, 2), ("W", "x", "wa-sla-1", None, 1), ("N", "x", "tarefa:3", None, 0)]:
            res.append(AC.enviar(args[0], args[1], args[2], url=args[3], prioridade=args[4], url_titulo="Abrir", app="tarefas"))
        rec = res[1][1]
        res += [AC.recibo(rec), AC.cancelar(rec), AC.recibo("BOGUS"), AC.cancelar("BOGUS"), AC.conferir_ciente()]
        cfg(d, user_key="", app_token=""); res.append(AC.enviar("S", "x", "tarefa:9", prioridade=0))
        pend = json.loads(AC.PEND.read_text()) if AC.PEND.exists() else {}
        for v in pend.values(): v.pop("em", None)
        logs = [re.sub(r'"ts": "[^"]+", ?', "", l) for l in AC.LOG.read_text().splitlines()] if AC.LOG.exists() else []
        arquivos = sorted(p.name for p in AT.ST.glob("*")) if AT.ST.exists() else []
        os.environ.pop("ISIS_ATENCAO_MODO", None); shutil.rmtree(d, ignore_errors=True)
        return res, pv.calls, pend, logs, arquivos
    def test_observar_identico_ao_original_em_resultados_chamadas_pendentes_logs(self):
        a = self.roda(False, None); b = self.roda(True, "observar")
        self.assertEqual(a[0], b[0], "retornos (inclui falha, recusa, incerto, sem chaves, recibo, cancelar)")
        self.assertEqual(a[1], b[1], "chamadas ao provedor"); self.assertEqual(a[2], b[2], "pendentes.json"); self.assertEqual(a[3], b[3], "log do AC")
        self.assertEqual(b[4], ["log.jsonl"], "único efeito: log de classificação (sem sqlite, sem refs)")
    def test_off_identico_ao_original(self):
        a = self.roda(False, None); b = self.roda(True, "off"); self.assertEqual(a[:4], b[:4]); self.assertEqual(b[4], [])


class C_Estados_do_envio(B2):               # ponto 4
    def estado(self):
        c = self.AT._db()
        try: return [r[0] for r in c.execute("select estado from refs")]
        finally: c.close()
    def test_preparada_antes_do_provedor_e_aceito_depois(self):
        self.modo("ativo"); visto = []
        orig = self.AC._post
        def espia(rota, dados):
            if rota == "messages.json": visto.append(self.estado())
            return orig(rota, dados)
        self.AC._post = espia; self.AC.enviar("T", "x", "tarefa:1", prioridade=0)
        self.assertEqual(visto, [["preparada"]]); self.assertEqual(self.estado(), ["aceito"])
    def test_p2_aceito_com_recibo_registrado(self):
        self.modo("ativo"); ok, rec = self.AC.enviar("C", "x", "porta:1", prioridade=2); c = self.AT._db()
        try: self.assertEqual(c.execute("select count(*) from recibos where receipt=?", (rec,)).fetchone()[0], 1)
        finally: c.close()
        self.assertEqual(self.estado(), ["aceito"])
    def test_rejeitado_incerto_nao_enviado(self):
        self.modo("ativo")
        self.AC.enviar("REJ", "x", "tarefa:1", prioridade=0); self.AC.enviar("EXC", "x", "porta:1", prioridade=2)
        cfg(self.d, user_key="", app_token=""); self.AC.enviar("S", "x", "tarefa:3", prioridade=0)
        self.assertEqual(sorted(self.estado()), ["incerto", "nao_enviado", "rejeitado"])
    def test_tecnico_nao_gera_referencia(self):
        self.modo("ativo"); self.AC.enviar("W", "x", "wa-sla-1", prioridade=1); self.assertEqual(self.estado(), [])
    def test_novo_envio_apos_rejeicao_reaproveita_a_mesma_referencia(self):
        self.modo("ativo"); self.AC.enviar("REJ", "x", "tarefa:1", prioridade=0); self.AC.enviar("T", "x", "tarefa:1", prioridade=0)
        self.assertEqual(self.estado(), ["aceito"])
    def test_transicoes_e_evidencia(self):
        AT = self.AT; r = AT.preparar_ref("k", "preciso", "x")
        self.assertFalse(AT.marcar(r, "ciente")); self.assertTrue(AT.marcar(r, "incerto"))
        self.assertFalse(AT.marcar(r, "aceito")); self.assertTrue(AT.marcar(r, "aceito", "recibo consultado"))
        self.assertFalse(AT.marcar(r, "resolvido")); self.assertTrue(AT.marcar(r, "ciente")); self.assertTrue(AT.marcar(r, "decidido"))
        self.assertTrue(AT.marcar(r, "delegado")); self.assertFalse(AT.marcar(r, "ciente")); self.assertTrue(AT.marcar(r, "resolvido", "ENTREGUE #1"))
        self.assertFalse(AT.marcar(r, "aceito")); self.assertFalse(AT.marcar("AT-NAOEXISTE", "aceito"))
    def test_incerto_reconciliado_por_ciente(self):
        r = self.AT.preparar_ref("k2", "critico", "x"); self.AT.marcar(r, "incerto"); self.assertTrue(self.AT.marcar(r, "ciente"))


def _worker(args):
    ws, i = args; os.environ["ISIS_WS"] = ws
    sys.path.insert(0, str(SRC)); import isis_atencao as AT; AT.ST = Path(ws) / "st"
    for j in range(25): AT.preparar_ref(f"chave-{i}-{j}", "info", "x")
    return True


class D_Concorrencia(B2):                    # ponto 3
    def roda(self, alvo, n):
        erros = []
        def w(*a):
            try: alvo(*a)
            except Exception as e: erros.append(repr(e))
        ts = [threading.Thread(target=w, args=(i,)) for i in range(n)]; [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual(erros, [], "nenhuma thread pode falhar")
    def n(self):
        c = self.AT._db()
        try: return c.execute("select count(*) from refs").fetchone()[0]
        finally: c.close()
    def test_threads_chaves_distintas_sem_perda(self):
        def w(i):
            for j in range(25): self.AT.preparar_ref(f"c-{i}-{j}", "info", "x")
        self.roda(w, 8); self.assertEqual(self.n(), 200)
    def test_mesma_chave_uma_unica_referencia(self):
        out = []; self.roda(lambda i: out.append(self.AT.preparar_ref("igual", "info", "x")), 16)
        self.assertEqual(len(out), 16); self.assertEqual(len(set(out)), 1); self.assertEqual(self.n(), 1)
    def test_marcar_concorrente_so_uma_transicao_vence(self):
        r = self.AT.preparar_ref("m", "info", "x"); res = []
        self.roda(lambda i: res.append(self.AT.marcar(r, "aceito")), 8); self.assertEqual(len(res), 8); self.assertEqual(sum(res), 1)
        c = self.AT._db(); h = json.loads(c.execute("select hist from refs where ref=?", (r,)).fetchone()[0]); c.close(); self.assertEqual([x[0] for x in h], ["preparada", "aceito"])
    def test_abertura_concorrente_do_banco_novo(self):
        for k in range(5):
            self.AT.ST = self.d / f"novo{k}"; self.roda(lambda i: self.AT.preparar_ref(f"a{i}", "info", "x"), 12); self.assertEqual(self.n(), 12)
    def test_processos_distintos_sem_perda(self):
        ws = str(self.d / "wsp"); (Path(ws) / "st").mkdir(parents=True)
        with multiprocessing.get_context("fork").Pool(4) as p: p.map(_worker, [(ws, i) for i in range(4)])
        c = sqlite3.connect(Path(ws) / "st/atencao.sqlite3"); n = c.execute("select count(*) from refs").fetchone()[0]; c.close(); self.assertEqual(n, 100)


SCHEMAS = {   # ferramenta -> (propriedades aceitas, obrigatórias), conforme o conector real
    "read_task": ({"id"}, {"id"}), "painel_consultar": ({"caminho", "query", "campos", "max_caracteres"}, {"caminho"}), "agenda_consultar": ({"de", "ate"}, {"de"}),
    "buscar_em_tudo": ({"consulta", "entidade", "fontes"}, {"consulta"}), "aguardando_resposta": ({"dias", "horas", "limite", "tipo"}, set()),
    "conversas_recentes": ({"cursor", "horas", "limite", "so_sem_resposta", "tipo"}, set()), "financeiro_ler": ({"cofre_id"}, set()),
    "vigia_whatsapp": ({"acao"}, {"acao"}), "whatsapp_painel": ({"caminho", "confirmado", "corpo", "metodo"}, {"caminho", "metodo"}),
}
FERR_REAIS = {"read_task", "search_tasks", "painel_consultar", "agenda_consultar", "hub_ler", "aguardando_resposta", "conversas_recentes", "financeiro_ler",
              "vigia_whatsapp", "whatsapp_painel", "buscar_em_tudo"}


class E_Resolver_origens(B2):                # ponto 6
    def setUp(self):
        super().setUp(); self.tdb = self.d / "t.sqlite3"; c = sqlite3.connect(self.tdb)
        c.execute("create table tasks(id integer, title text, status text, next_action text, due_at text, waiting_for text, priority text, hidden_at text, completed_at text)")
        c.execute("insert into tasks values(5,'Renovar seguro','aguardando_valmont','Escolher proposta','2026-12-12T10:00:00-03:00','Valmont','alta',null,null)")
        c.commit(); c.close(); self.AT.TASKDB = self.tdb; self.modo("ativo")
    def ref(self, chave, prio=1):
        self.AC.enviar("SEGREDO-TITULO", "SEGREDO-CORPO R$ 9999", chave, prioridade=prio)
        c = self.AT._db()
        try: return c.execute("select ref from refs where chave=?", (chave,)).fetchone()[0]
        finally: c.close()
    def test_cada_origem_devolve_ferramentas_reais(self):
        casos = {"tarefa:5": "tarefa", "contato-5-a": "tarefa", "dec-vencida:5": "decisao", "agenda-pendencia:2026-12-11": "agenda", "hub-doc-77": "documento",
                 "porta:123": "whatsapp", "radar-sem-resposta": "whatsapp", "pix-preparado": "pagamento", "sistema-queda": "sistema",
                 "pessoas-confirmar": "pessoas", "chave-desconhecida": "outro", "sair-1": "agenda"}
        for ch, org in casos.items():
            v = self.AT.resolver(self.ref(ch)); self.assertTrue(v["ok"], ch); self.assertEqual(v["origem"], org, ch)
            if org == "outro": self.assertEqual(v["recuperar_com"], []); self.assertIn("buscar_em_tudo", v["dica"]); continue
            self.assertTrue(v["recuperar_com"] and all(t["ferramenta"] in FERR_REAIS for t in v["recuperar_com"]), ch)
            for t in v["recuperar_com"]:
                props, obrig = SCHEMAS[t["ferramenta"]]; self.assertTrue(set(t["args"]) <= props, (ch, t)); self.assertTrue(obrig <= set(t["args"]), (ch, t))
            if org == "agenda": self.assertRegex(v["recuperar_com"][0]["args"]["de"], r"^\d{4}-\d{2}-\d{2}$")
    def test_ids_corretos_nas_ferramentas(self):
        self.assertEqual(self.AT.resolver(self.ref("tarefa:5"))["recuperar_com"][0], {"ferramenta": "read_task", "args": {"id": 5}})
        self.assertEqual(self.AT.resolver(self.ref("hub-doc-77"))["recuperar_com"][0]["ferramenta"], "buscar_em_tudo")   # id numérico do doc != id hex do hub_ler
        self.assertEqual(self.AT.resolver(self.ref("agenda-pendencia:2026-12-11"))["recuperar_com"][0]["args"], {"de": "2026-12-11"})
    def test_resumo_atual_reflete_a_fonte_sem_reenviar(self):
        r = self.ref("tarefa:5"); self.assertEqual(self.AT.resolver(r)["resumo_atual"]["status"], "aguardando_valmont")
        c = sqlite3.connect(self.tdb); c.execute("update tasks set status='concluida' where id=5"); c.commit(); c.close()
        self.assertEqual(self.AT.resolver(r)["resumo_atual"]["status"], "concluida")
    def test_link_gpt_autoexplicativo_sem_dados(self):
        u = self.AT.url_gpt("AT-0A1B2C3D", "Resolver com Ísis"); from urllib.parse import unquote
        t = unquote(u); self.assertIn("painel_consultar em /atencao/AT-0A1B2C3D", t); self.assertIn("sem a minha confirmação", t); self.assertLess(len(u), 600)
    def test_nao_vaza_texto_da_notificacao_nem_segredos(self):
        s = json.dumps(self.AT.resolver(self.ref("tarefa:5")), ensure_ascii=False)
        for t in ("SEGREDO", "9999", "TOK", "GERAL"): self.assertNotIn(t, s)
    def test_invalida_e_expirada(self):
        self.assertFalse(self.AT.resolver("AT-00000000")["ok"]); self.assertFalse(self.AT.resolver(self.ref("tarefa:5"), agora=time.time() + 8 * 86400)["ok"])
    def test_resolver_nao_altera_estado(self):
        r = self.ref("tarefa:5"); c = self.AT._db(); a = c.execute("select estado,atualizado,hist from refs").fetchall(); c.close(); self.AT.resolver(r)
        c = self.AT._db(); b = c.execute("select estado,atualizado,hist from refs").fetchall(); c.close(); self.assertEqual(a, b)
    @unittest.skipUnless(PAINEL_REAL.exists(), "sem painel")
    def test_patch_do_painel_idempotente_reversivel_e_ancora(self):
        d = Path(tempfile.mkdtemp()); fonte = PAINEL_REAL / "main.py"; fonte = PAINEL_REAL / "main.py.bak-atencao-v1" if "atencao_mod" in fonte.read_text() else fonte; shutil.copy(fonte, d / "main.py"); h0 = (d / "main.py").read_bytes()
        pp = PATCH.parent / "aplicar_atencao_painel.py"; run = lambda *a: subprocess.run([sys.executable, str(pp), str(d), *a], capture_output=True, text=True).stdout
        self.assertIn("aplicado", run()); self.assertIn("atencao_mod", (d / "main.py").read_text()); self.assertTrue((d / "atencao_mod.py").exists())
        self.assertIn("já aplicado", run()); run("--reverter"); self.assertEqual(h0, (d / "main.py").read_bytes()); self.assertFalse((d / "atencao_mod.py").exists())
        (d / "main.py").write_text(h0.decode().replace("from atividade_mod import router", "from atividade2_mod import router")); self.assertIn("ABORTADO", run())
        shutil.rmtree(d, ignore_errors=True)
    def test_rota_get_somente_leitura_no_openapi_e_codigos(self):
        try:
            from fastapi import FastAPI, HTTPException
        except ImportError:
            self.skipTest("fastapi ausente neste interpretador (rodar com a venv do painel)")
        sys.path.insert(0, str(SRC)); import importlib, atencao_mod; importlib.reload(atencao_mod)
        app = FastAPI(); app.include_router(atencao_mod.router); ops = app.openapi()["paths"]["/atencao/{ref}"]
        self.assertEqual(list(ops), ["get"])
        self.assertIn("/atencao/plano", app.openapi()["paths"]); self.assertEqual(list(app.openapi()["paths"]["/atencao/plano"]), ["get"])
        paths = [r.path for r in atencao_mod.router.routes]; self.assertLess(paths.index("/atencao/plano"), paths.index("/atencao/{ref}"))   # plano antes de {ref}
        r = self.ref("tarefa:5"); self.assertTrue(atencao_mod.atencao(r)["ok"])
        for ref, code in (("lixo", 400), ("AT-00000000", 404)):
            with self.assertRaises(HTTPException) as e: atencao_mod.atencao(ref)
            self.assertEqual(e.exception.status_code, code)


class F_Emissores_diretos(unittest.TestCase):   # ponto 1
    @unittest.skipUnless(TOOLS_REAIS.exists(), "sem tools reais")
    def test_contratos_preservados_e_independentes_do_AC(self):
        sys.path.insert(0, str(SRC)); import isis_atencao as AT
        for f, (nivel, _) in AT.EMISSORES_DIRETOS.items():
            s = (TOOLS_REAIS / f).read_text()
            self.assertIn('c["app_token"]', s, f); self.assertNotIn("AC.enviar", s, f); self.assertNotIn('["apps"]', s, f)
            self.assertIn("api.pushover.net", s, f); self.assertIn(nivel, ("critico", "preciso"))
    @unittest.skipUnless(TOOLS_REAIS.exists(), "sem tools reais")
    def test_nenhum_emissor_direto_novo_fora_do_inventario(self):
        sys.path.insert(0, str(SRC)); import isis_atencao as AT
        achados = {p.name for p in TOOLS_REAIS.glob("*.py") if "api.pushover.net" in p.read_text() and not p.name.startswith("test_")}
        self.assertEqual(achados - set(AT.EMISSORES_DIRETOS) - {"isis_alerta_critico.py"}, set())


class G_Executivo(unittest.TestCase):         # ponto 7: seleção por impacto, risco, prazo, responsabilidade e resolubilidade
    def setUp(self):
        sys.path.insert(0, str(SRC)); import isis_atencao_executivo as X; self.X = X; self.d = Path(tempfile.mkdtemp())
        self.agora = datetime(2026, 12, 11, 14, 0, tzinfo=X.TZ).timestamp(); w = self.d
        (w / "state/proactive_followup_orchestrator").mkdir(parents=True); (w / "state/isis_executive_foresight").mkdir(parents=True); (w / "state/executive").mkdir(parents=True); (w / "state/isis_alerta").mkdir(parents=True)
        c = sqlite3.connect(w / "state/proactive_followup_orchestrator/followup.sqlite3")
        c.execute("create table followups(pending_id integer primary key, conversation_key text, category text, ask_summary text, attempts integer, next_due_at text, last_attempt_at text, status text, escalated integer)")
        c.execute("insert into followups values(1,'conv-a','quote','orçamento',2,'2026-12-11T10:00:00-03:00',null,'tracking',1)")
        c.execute("insert into followups values(2,'conv-b','quote','x',2,'2026-12-11T10:00:00-03:00',null,'tracking',0)")
        c.execute("insert into followups values(3,'conv-c','quote','y',0,'2026-12-20T10:00:00-03:00',null,'closed',0)"); c.commit(); c.close()
        c = sqlite3.connect(w / "state/isis_executive_foresight/foresight.sqlite3")
        c.execute("create table milestones(task_id integer, horizon_hours integer, category text, due_at text, trigger_at text, state text, last_alert_at text)")
        c.execute("insert into milestones values(7,24,'PAYMENT','2026-12-12T09:00:00-03:00','2026-12-11T09:00:00-03:00','due',null)")
        c.execute("insert into milestones values(8,24,'PAYMENT','2026-12-12T09:00:00-03:00','2026-12-11T09:00:00-03:00','due',null)"); c.commit(); c.close()
        c = sqlite3.connect(w / "t.sqlite3")
        c.execute("create table tasks(id integer, title text, due_at text, priority text, next_action text, status text, owner text, waiting_for text, hidden_at text, completed_at text)")
        NA = "ligar para o fornecedor e fechar"
        for r in ((7, "Pagar boleto", "2026-12-12T09:00:00-03:00", "alta", NA, "aguardando_valmont", "isis", "Valmont decidir"),
                  (8, "Fechada", "2026-12-12T09:00:00-03:00", "media", NA, "concluida", "isis", "", ),
                  (9, "Sem prazo", None, "media", NA, "aguardando_valmont", "isis", "Valmont decidir"),
                  (10, "Muito antiga", "2026-10-01T09:00:00-03:00", "urgente", NA, "aguardando_valmont", "isis", "Valmont decidir"),
                  (12, "Sem proxima acao", "2026-12-10T09:00:00-03:00", "urgente", "", "aguardando_valmont", "isis", "Valmont decidir"),
                  (13, "Bola com terceiro", "2026-12-10T09:00:00-03:00", "urgente", NA, "aguardando_valmont", "isis", "Fornecedor X"),
                  (14, "Vencida ontem", "2026-12-10T09:00:00-03:00", "urgente", NA, "aguardando_valmont", "isis", "Valmont decidir")):
            c.execute("insert into tasks values(?,?,?,?,?,?,?,?,null,?)", (*r[:8], "2026-12-01" if r[5] == "concluida" else None))
        c.commit(); c.close(); (w / "state/proactive_followup_orchestrator/config.json").write_text('{"mode":"ACTIVE_GOVERNED"}')
    def tearDown(self): shutil.rmtree(self.d, ignore_errors=True)
    def cands(self): return self.X.candidatos(self.d, str(self.d / "t.sqlite3"), self.agora)
    def plano(self, hist=None, agora=None): return {p["demanda"]: p for p in self.X.planejar(self.cands(), hist, agora or self.agora)}
    def test_mesma_demanda_em_varias_fontes_vira_um_item(self):
        c = {x["demanda"]: x for x in self.cands()}
        self.assertEqual(sorted(c["t7"]["fontes"]), ["foresight", "tarefas"]); self.assertEqual(sorted(c["t7"]["chaves"]), ["foresight:7:24", "tarefa:7"])
        self.assertNotIn("t8", c)                                   # milestone de tarefa concluída não é compromisso aberto
        self.assertEqual({k for k in c if k.startswith("p")}, {"p1", "p2"})         # follow-up fechado fora; P04 não referencia tarefa, então não funde
    def test_leitura_nao_altera_fontes(self):
        antes = {p: p.stat().st_mtime_ns for p in self.d.rglob("*.sqlite3")}; self.cands(); self.assertEqual(antes, {p: p.stat().st_mtime_ns for p in self.d.rglob("*.sqlite3")})
        a = sorted(p.name for p in self.d.rglob("*")); self.plano(); self.assertEqual(a, sorted(p.name for p in self.d.rglob("*")))
    def test_bloqueios_sao_reportados_nao_contornados(self):
        (self.d / "state/executive/WAKE_DESLIGADO").write_text("x"); self.assertIn("wake_executivo_desligado", self.X.bloqueios(self.d))
        (self.d / "state/proactive_followup_orchestrator/config.json").write_text('{"mode":"OFF"}'); self.assertIn("p04_fora_de_active_governed", self.X.bloqueios(self.d))
    def test_selecao_por_impacto_risco_prazo_responsabilidade_resolubilidade(self):
        p = self.plano()
        self.assertEqual((p["t7"]["nivel"], p["t14"]["nivel"], p["p1"]["nivel"]), ("preciso", "preciso", "preciso"))      # prazo vivo, bola com o Valmont (ou P04 escalado)
        self.assertEqual(p["t9"]["nivel"], "info")                                   # sem prazo
        self.assertEqual(p["t10"]["nivel"], "info"); self.assertFalse(p["t10"]["enviar"])        # vencida há >14 dias: backlog/limbo, não urgência
        self.assertEqual(p["t12"]["acao"], "investigar"); self.assertFalse(p["t12"]["enviar"])   # sem próxima ação: investiga antes de cobrar
        self.assertEqual(p["t13"]["nivel"], "info"); self.assertEqual(p["p2"]["nivel"], "info")  # bola com terceiro / P04 cuidando e não escalado
    def test_tarefa_ilegivel_nao_gera_candidato(self):
        self.assertIsNone(self.X._tarefas_abertas(str(self.d / "nao-existe.sqlite3")))
        self.assertEqual([c for c in self.X.candidatos(self.d, str(self.d / "nao-existe.sqlite3"), self.agora) if c["demanda"].startswith("t")], [])
    def test_historico_reaproveitado_evita_cobranca_repetida(self):
        h = {"t14": {"ts": self.agora - 3600, "n7": 1, "preciso12": 1}}
        self.assertFalse(self.plano(h)["t14"]["enviar"]); self.assertIn("cooldown", self.plano(h)["t14"]["motivo"])
        h["t14"]["ts"] = self.agora - 7 * 3600; self.assertTrue(self.plano(h)["t14"]["enviar"])
        h["t14"]["n7"] = 3; self.assertFalse(self.plano(h)["t14"]["enviar"])          # cobrado 3x em 7d sem risco crescente: resumo
    def test_historico_le_o_log_real_do_ac(self):
        ts = datetime.fromtimestamp(self.agora - 1800, self.X.TZ).isoformat()
        (self.d / "state/isis_alerta/log.jsonl").write_text(json.dumps({"ev": "enviado", "chave": "tarefa:14", "prioridade": 0, "ts": ts}) + "\n")
        h = self.X.historico_existente(self.d, self.agora); self.assertEqual(h["t14"]["n7"], 1); self.assertFalse(self.plano(h)["t14"]["enviar"])
    def test_teto_de_preciso_vira_digest(self):
        h = {f"x{i}": {"ts": self.agora - 600, "preciso12": 1} for i in range(3)}; p = self.plano(h)
        self.assertFalse(p["t14"]["enviar"]); self.assertTrue(p["t14"]["agrupar"])
    def test_retencao_noturna_ate_07h(self):
        for q0 in (datetime(2026, 12, 11, 23, 30, tzinfo=self.X.TZ), datetime(2026, 12, 12, 3, 0, tzinfo=self.X.TZ)):
            q = self.plano(None, q0.timestamp())["t14"]["quando"]; self.assertEqual(datetime.fromtimestamp(q, self.X.TZ).strftime("%d %H:%M"), "12 07:00")
    def test_plano_atual_somente_leitura_e_consistente(self):
        antes = {p: p.stat().st_mtime_ns for p in self.d.rglob("*.sqlite3")}; r = self.X.plano_atual(self.d, str(self.d / "t.sqlite3"), self.agora); c = r["contagens"]
        self.assertTrue(r["somente_leitura"]); self.assertTrue(all(i["nivel"] == "preciso" for i in r["itens"]))
        self.assertEqual(c["demandas"], len(self.cands())); self.assertEqual(c["preciso_enviar"] + c["preciso_digest"] + c["preciso_cooldown"], len(r["itens"]))
        self.assertGreaterEqual(c["investigar"], 1); self.assertEqual(antes, {p: p.stat().st_mtime_ns for p in self.d.rglob("*.sqlite3")})



class H_Calibracao(B2):                       # ponto 8
    RANK = {"info": 0, "preciso": 1, "critico": 2}
    def test_autorizados_prio2_seguem_criticos_exceto_as_regras_deliberadas(self):
        for ch in ("porta:1", "comunicado-grupo", "sair-1", "despertar-1", "engelinhas-mencao", "pessoas-confirmar", "cobranca-20261201"):
            self.assertEqual(self.AT.calibrar(ch, 2)["nivel"], "critico", ch)        # sem contexto legível: conservador, permanece crítico
        self.assertEqual(self.AT.RECOMENDACOES, {})
    def test_pessoas_confirmar_ordinaria_e_preciso_e_com_trava_segue_critica(self):
        self.assertEqual(self.AT.calibrar("pessoas-confirmar", 0)["nivel"], "preciso"); self.assertEqual(self.AT.calibrar("pessoas-confirmar", 2)["nivel"], "critico")
    def cob(self, texto, fixas=(), prio="normal"):
        c = sqlite3.connect(self.d / "cb.sqlite3"); c.execute("create table if not exists tasks(id integer, title text, status text, next_action text, due_at text, waiting_for text, priority text, hidden_at text, completed_at text)")
        c.execute("delete from tasks"); c.execute("insert into tasks values(11,'a','aguardando_valmont','x',null,'V',?,null,null)", (prio,)); c.commit(); c.close(); self.AT.TASKDB = self.d / "cb.sqlite3"
        ctx = self.AT.contexto_cobranca(texto, {"cobranca_fixas": list(fixas)}); return self.AT.calibrar("cobranca-20261211", 2, ctx)["nivel"] if ctx else "sem-ctx"
    def test_cobranca_por_risco_impacto_prazo(self):
        self.assertEqual(self.cob("#11 (1 d) Algo\n#12 (2 d) Outro"), "preciso")                 # rotina 1-2 dias
        self.assertEqual(self.cob("#11 (3 d) Algo"), "critico")                                    # 3º dia
        self.assertEqual(self.cob("#11 (1 d) Algo", fixas=(11,)), "critico")                       # fixada pelo Valmont
        self.assertEqual(self.cob("#11 (1 d) Algo", prio="urgente"), "critico")                    # impacto
        self.assertEqual(self.cob("texto ilegivel"), "sem-ctx"); self.assertEqual(self.AT.calibrar("cobranca-1", 2, None)["nivel"], "critico")
    def test_cobranca_preciso_preserva_prioridade_2_retry_expire(self):
        self.modo("ativo"); self.cob("x")
        self.AC.enviar("2 coisas", "#11 (1 d) Algo", "cobranca-20261211", prioridade=2, retry=1800, expire=7200, app="tarefas")
        p = self.prov.calls[0][2]; self.assertEqual((p["priority"], p["retry"], p["expire"]), (2, 1800, 7200))
        self.assertEqual(self.AT._db().execute("select nivel from refs").fetchone()[0], "preciso")
    def test_calibrar_so_sobe_nunca_desce(self):
        ctx = {"due_at": "2026-12-12T10:00:00-03:00", "priority": "urgente"}
        for ch in ("tarefa:1", "porta:1", "dec-pac:1", "amanha-1", "pix-preparado", "x"):
            for p in (2, 1, 0, -1, None):
                self.assertGreaterEqual(self.RANK[self.AT.calibrar(ch, p, ctx)["nivel"]], self.RANK[self.AT.classificar(ch, p)[0]], (ch, p))
    def test_urgencia_operacional_separada_da_atencao(self):
        a = self.AT.calibrar("tarefa:1", 0); b = self.AT.calibrar("sair-1", 2)
        self.assertEqual((a["urgencia"], a["atencao"]), ("rotina", "ciencia")); self.assertEqual((b["urgencia"], b["atencao"]), ("imediata", "agir"))
    def test_tarefa_com_prazo_proximo_ou_prioridade_alta_vira_preciso_sem_virar_silenciosa(self):
        self.modo("ativo"); tdb = self.d / "t.sqlite3"; c = sqlite3.connect(tdb)
        c.execute("create table tasks(id integer, title text, status text, next_action text, due_at text, waiting_for text, priority text, hidden_at text, completed_at text)")
        c.execute("insert into tasks values(1,'a','aguardando_valmont','x','2026-12-30T10:00:00-03:00','V','media',null,null)")
        c.execute("insert into tasks values(2,'b','aguardando_valmont','x',null,'V','urgente',null,null)")
        c.execute("insert into tasks values(3,'c','aguardando_valmont','x','2026-01-01T10:00:00-03:00','V','alta',null,null)")      # vencida + alta: NÃO sobe
        c.execute("insert into tasks values(4,'d','aguardando_valmont','x',?,'V','normal',null,null)", (datetime.fromtimestamp(time.time() + 3600 * 10, self.AT.TZ).isoformat(),))
        c.commit(); c.close(); self.AT.TASKDB = tdb
        for i in (1, 2, 3, 4): self.AC.enviar("t", "x", f"tarefa:{i}", prioridade=0)
        pr = [c[2]["priority"] for c in self.prov.calls]
        self.assertEqual(pr, [-1, 0, -1, 0])                              # sem sinal: informativo silencioso; com sinal: sobe de nível, prioridade original preservada
        niveis = dict(self.AT._db().execute("select chave,nivel from refs").fetchall())
        self.assertEqual(niveis, {"tarefa:1": "info", "tarefa:2": "preciso", "tarefa:3": "info", "tarefa:4": "preciso"})

if __name__ == "__main__": unittest.main()


class L_Dedup_efetiva(B2):                   # item 2: concorrência, reinício, virada de dia, contingência crítica
    def setUp(self):
        super().setUp(); self.modo("ativo"); self.cont = []; self.AT.DELIVER = lambda t, key=None: (self.cont.append((t, key)) or True)
    def envios(self):
        c = self.AT._db()
        try: return c.execute("select estado, reconc, contingencia is not null from envios order by id").fetchall()
        finally: c.close()
    def test_concorrencia_um_unico_envio_ao_provedor(self):
        ini = threading.Event(); orig = self.prov.post
        def lento(rota, dados):
            if rota == "messages.json": time.sleep(0.4)
            return orig(rota, dados)
        self.AC._post = lento; res = []; erros = []
        def w():
            try: ini.wait(); res.append(self.AC.enviar("C", "x", "porta:1", prioridade=1))
            except Exception as e: erros.append(repr(e))
        ts = [threading.Thread(target=w) for _ in range(8)]; [t.start() for t in ts]; ini.set(); [t.join() for t in ts]
        self.assertEqual(erros, []); self.assertEqual(sum(1 for c in self.prov.calls if c[1] == "messages.json"), 1)
        self.assertEqual(sorted(r[1] for r in res if not r[0]), ["em_envio_concorrente"] * 7)
    def test_queda_no_meio_do_envio_vira_incerto_e_nao_repete(self):
        a = self.AT.preparar_ref("r1", "critico", "x"); sit, eid = self.AT.abrir_envio(a, "porta:1", agora=1000.0); self.assertEqual(sit, "ok")        # processo "morreu": ficou enviando
        self.assertEqual(self.AT.abrir_envio(a, "porta:1", agora=1010.0)[0], "em_envio")                                                               # ainda dentro do TTL
        self.assertEqual(self.AT.abrir_envio(a, "porta:1", agora=1000.0 + self.AT.TTL_ENVIO + 5)[0], "incerto"); self.assertEqual(self.envios()[0][0], "incerto")
    def test_virada_do_dia_continua_bloqueado_ate_24h(self):
        a = self.AT.preparar_ref("r1", "critico", "x"); t0 = datetime(2026, 12, 11, 23, 59).timestamp(); _, eid = self.AT.abrir_envio(a, "porta:1", agora=t0); self.AT.fechar_envio(eid, False, "TimeoutError")
        self.assertEqual(self.AT.abrir_envio(a, "porta:1", agora=t0 + 31 * 60)[0], "incerto")             # 00:30 do dia seguinte
        self.assertEqual(self.AT.abrir_envio(a, "porta:1", agora=t0 + 86400 + 60)[0], "ok")              # depois da janela de 24h libera
    def test_critico_incerto_avisa_uma_vez_pelo_canal_existente_sem_reenviar_pushover(self):
        self.AC.enviar("EXC", "x", "porta:1", prioridade=2); n = len(self.prov.calls)
        for _ in range(3): self.assertEqual(self.AC.enviar("C", "x", "porta:1", prioridade=2), (False, "incerto_nao_repetido"))
        self.assertEqual(len(self.prov.calls), n); self.assertEqual(len(self.cont), 1); self.assertTrue(self.cont[0][1].startswith("incerto-"))
    def test_nao_critico_incerto_nao_dispara_contingencia(self):
        self.AC.enviar("EXC", "x", "porta:1", prioridade=1); self.AC.enviar("C", "x", "porta:1", prioridade=1); self.assertEqual(self.cont, [])
    def test_contingencia_que_falha_tenta_de_novo_no_proximo_ciclo(self):
        self.AT.DELIVER = lambda t, key=None: False; self.AC.enviar("EXC", "x", "porta:1", prioridade=2); self.AC.enviar("C", "x", "porta:1", prioridade=2)
        self.assertEqual(self.envios()[0][2], 0); self.AT.DELIVER = lambda t, key=None: (self.cont.append(t) or True); self.AC.enviar("C", "x", "porta:1", prioridade=2); self.assertEqual(len(self.cont), 1)
    def test_evidencia_reconcilia_e_libera(self):
        self.AC.enviar("EXC", "x", "porta:1", prioridade=2); c = self.AT._db(); ref = c.execute("select ref from refs").fetchone()[0]; c.close()
        self.AT.marcar(ref, "ciente"); self.assertEqual(self.envios()[0][1], 1); self.assertTrue(self.AC.enviar("C", "x", "porta:1", prioridade=2)[0])
    def test_excecao_inesperada_no_provedor_nao_deixa_enviando_preso(self):
        def boom(*a, **k): raise KeyboardInterrupt()
        self.AC._post = boom
        with self.assertRaises(KeyboardInterrupt): self.AC.enviar("C", "x", "porta:1", prioridade=2)
        self.assertEqual(self.envios()[0][0], "incerto")
    def test_politica_repetir_ignora_bloqueio(self):
        self.AC.enviar("EXC", "x", "porta:1", prioridade=2); cfg(self.d, incerto_politica="repetir"); self.assertTrue(self.AC.enviar("C", "x", "porta:1", prioridade=2)[0]); self.assertEqual(self.cont, [])


class M_Configurar_apps(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, str(PATCH.parent)); import configurar_apps_pushover as C; self.C = C; self.d = Path(tempfile.mkdtemp())
        self.cfg = self.d / "config.json"; self.orig = {"user_key": "U" * 30, "app_token": "G" * 30, "apps": {}, "cobranca_fixas": [1695], "tarefas": {"x": 1}}
        self.cfg.write_text(json.dumps(self.orig)); os.chmod(self.cfg, 0o600); self.tok = {"critico": "A" * 30, "preciso": "B" * 30, "info": "C" * 30}
    def tearDown(self): shutil.rmtree(self.d, ignore_errors=True)
    def test_formato_repeticao_e_app_geral(self):
        self.assertEqual(self.C.checar(self.tok, self.orig), [])
        self.assertTrue(self.C.checar({**self.tok, "info": "A" * 30}, self.orig)); self.assertTrue(self.C.checar({**self.tok, "info": "G" * 30}, self.orig)); self.assertTrue(self.C.checar({**self.tok, "info": "curto"}, self.orig))
    def test_aplicar_so_muda_apps_com_backup_e_permissao_e_reverte(self):
        bak = self.d / "bak"; self.C.aplicar(self.tok, self.cfg, bak); novo = json.loads(self.cfg.read_text())
        self.assertEqual({k: v for k, v in novo.items() if k != "apps"}, {k: v for k, v in self.orig.items() if k != "apps"}); self.assertEqual(novo["apps"], self.tok)
        self.assertEqual(oct(self.cfg.stat().st_mode & 0o777), "0o600"); self.assertEqual(json.loads(bak.read_text()), self.orig)
    def test_arquivo_de_tokens_exige_permissao_600(self):
        p = self.d / "t.json"; p.write_text(json.dumps(self.tok)); os.chmod(p, 0o644)
        with self.assertRaises(SystemExit): self.C.ler_entrada({"ISIS_PUSHOVER_APPS_ARQUIVO": str(p)})
        os.chmod(p, 0o600); self.assertEqual(self.C.ler_entrada({"ISIS_PUSHOVER_APPS_ARQUIVO": str(p)}), self.tok)
    def test_validacao_nao_envia_mensagem_e_falha_bloqueia(self):
        rotas = []
        def post(d): rotas.append(d["token"]); return {"status": 1, "devices": ["iphone"]} if d["token"] != self.tok["info"] else {"status": 0}
        r = self.C.validar_no_pushover(self.tok, "U", post); self.assertEqual(r, {"critico": True, "preciso": True, "info": False})


class N_Comunicados(B2):
    def nv(self, texto, prio=2): return self.AT.calibrar("comunicado-grupo", prio, {"texto": texto} if texto else None)["nivel"]
    def test_classifica_pela_necessidade_real_nao_pela_origem(self):
        self.assertEqual(self.nv("Acidente no pátio, aluno machucado. Venha buscar imediatamente."), "critico")
        self.assertEqual(self.nv("Evacuação por incêndio na escola agora."), "critico")
        self.assertEqual(self.nv("Aula de terça cancelada. Reposição em outra data."), "preciso")
        self.assertEqual(self.nv("Prazo da mensalidade até dia 15; levar o uniforme novo."), "preciso")
        self.assertEqual(self.nv("Obrigado a todos pela participação no evento de ontem."), "info")
    def test_sem_texto_legivel_permanece_critico_e_so_prio2_e_calibrado(self):
        self.assertEqual(self.nv(""), "critico"); self.assertEqual(self.AT.calibrar("comunicado-grupo", 1, {"texto": "obrigado"})["nivel"], self.AT.calibrar("comunicado-grupo", 1)["nivel"])      # só a prioridade 2 é reclassificada
    def test_prioridade_e_app_operacionais_preservados_ate_homologar(self):
        for tx, esperado, pf, af in (("Obrigado a todos.", "info", -1, "info"), ("Prazo da matrícula até dia 10.", "preciso", 1, "preciso"), ("Emergência: incêndio, evacuar.", "critico", 2, "critico")):
            cal, p, app, fonte = self.AT._decidir(tx, "comunicado-grupo", 2, "grupos", {"apps": {"critico": "critico", "preciso": "preciso", "info": "info"}})
            self.assertEqual((cal["nivel"], p, app, fonte), (esperado, pf, af, "texto"))
    def test_observar_loga_nivel_sem_mudar_payload(self):
        self.modo("observar"); self.AC.enviar("📣 G", "Prazo da matrícula até dia 10.", "comunicado-grupo", prioridade=2, retry=60, expire=10800, app="grupos")
        p = self.prov.calls[0][2]; self.assertEqual((p["priority"], p["retry"], p["expire"], p["token"]), (2, 60, 10800, "GERAL"))
        d = json.loads((self.AT.ST / "log.jsonl").read_text().splitlines()[-1]); self.assertEqual((d["nivel"], d["prio_final"], d["app_final"]), ("preciso", 1, "grupos"))


class O_Assessora_executiva(G_Executivo):      # V1.3: o que uma assessora humana faria (consultivo; reaproveita fontes e mecanismos existentes)
    def mk(self, titulo="Assunto", h=None, cats=(), prio="media", na="levar o documento e confirmar a entrega", status="aguardando_valmont", aguardando="Valmont decidir", fontes=("tarefas",), tid=900, **kw):
        t = {"id": tid, "titulo": titulo, "status": status, "prioridade": prio, "dono": "isis", "aguardando": aguardando, "proxima_acao": na, "prazo": None}
        return {"demanda": f"t{tid}", "fontes": list(fontes), "chaves": [f"tarefa:{tid}"], "tentativas": kw.get("tentativas", 0), "escalado": kw.get("escalado", False), "vence_em_h": h, "categorias": set(cats), "ultimo_aviso": 0, "resumo": titulo, "tarefa": t}
    def dec(self, c, hist=None, bloq=()): return self.X.decidir(c, hist, self.agora, list(bloq))
    def test_criticidade_dinamica_pagamento_sobe_e_desce_com_o_tempo(self):
        self.assertEqual(self.dec(self.mk("Pagar fornecedor", 3, ("PAYMENT",)))["nivel"], "critico")           # ligaria: vence em 3h e só o titular resolve
        self.assertEqual(self.dec(self.mk("Pagar fornecedor", -3, ("PAYMENT",)))["nivel"], "critico")          # venceu há pouco, consequência concreta (juros)
        self.assertNotEqual(self.dec(self.mk("Pagar fornecedor", 40, ("PAYMENT",)))["nivel"], "critico")       # a tempo: mensagem, não ligação
        self.assertNotEqual(self.dec(self.mk("Pagar fornecedor", -200, ("PAYMENT",)))["nivel"], "critico")     # vencido há dias: backlog, não chamada
    def test_nenhum_assunto_e_critico_so_pela_categoria(self):
        for cat in ("PAYMENT", "MEETING", "quote", "DOCUMENT"): self.assertNotEqual(self.dec(self.mk("X", 200, (cat,), prio="urgente"))["nivel"], "critico")
        self.assertNotEqual(self.dec(self.mk("Confirmar almoço", -10, (), prio="urgente"))["nivel"], "critico")        # urgente vencido sem consequência concreta não liga
        self.assertNotEqual(self.dec(self.mk("Confirmar almoço", 1, (), prio="urgente"))["nivel"], "critico")
        self.assertEqual(self.dec(self.mk("Reunião hoje com cliente", 3, ()))["nivel"], "critico")                  # categoria inferida do texto: compromisso a 3h
        self.assertEqual(self.dec(self.mk("Pagar DARF", 4, ()))["nivel"], "critico")
        for tx in ("Revisar NFS-e de R$780", "Contestar débito de 30/11", "Verificar cobrança recebida de número desconhecido"): self.assertNotEqual(self.dec(self.mk(tx, 1, ()))["nivel"], "critico")      # mencionar dinheiro não é pagar
    def test_terceiro_ou_sem_dependencia_do_titular_nao_liga(self):
        self.assertNotEqual(self.dec(self.mk("Pagar", 3, ("PAYMENT",), aguardando="Fornecedor X"))["nivel"], "critico")
    def test_emergencia_familiar_e_critica_mas_nome_de_empresa_nao(self):
        self.assertEqual(self.dec(self.mk("Gabriel passou mal na escola, ir buscar", 1))["nivel"], "critico")
        self.assertEqual(self.dec(self.mk("Acidente com a Jade na escola", None))["nivel"], "critico")
        self.assertNotEqual(self.dec(self.mk("Levar óculos ao Hospital dos Óculos", 5, na="levar três óculos ao conserto e confirmar entrega"))["nivel"], "critico")
        self.assertNotEqual(self.dec(self.mk("Acidente com a Jade na escola", -200))["nivel"], "critico")      # emergência antiga e aberta é pendência esquecida
    def test_oportunidade_expirada_avalia_recuperacao_antes_de_cobrar(self):
        r = self.dec(self.mk("Orçamento do evento", -120, ("quote",), na="reagendar com o fornecedor para nova data"))
        self.assertEqual((r["acao"], r["enviar"], r["nivel"]), ("recuperar", False, "info"))
        r = self.dec(self.mk("Orçamento do evento", -120, ("quote",), na="aguardar"));  self.assertEqual((r["acao"], r["nivel"]), ("avaliar_encerramento", "preciso")); self.assertTrue(r["enviar"])
        self.assertIn("encerrar ou reabrir", r["mensagem"]["texto"]); self.assertTrue(r["mensagem"]["titulo"].startswith("Oportunidade expirada"))
        self.assertFalse(self.dec(self.mk("Orçamento do evento", -120, ("quote",), na="aguardar"), {"ts": self.agora - 3600, "n7": 1})["enviar"])    # não cobra de novo em 24h
    def test_redacao_executiva_completa_e_confidencial(self):
        m = self.dec(self.mk("Aprovar proposta do cliente", 5, ("PAYMENT",), prio="alta", na="aprovar a proposta de R$ 3.000 até sexta"))["mensagem"]
        for campo in ("Assunto:", "Prazo: vence em 5h", "Prioridade: alta", "Consequência:", "Recomendação:", "Ação esperada:"): self.assertIn(campo, m["texto"])
        r = self.dec(self.mk("Consulta médica do Gabriel: exame de sangue", 5, ("appointment",), na="ligar para a Unimed e confirmar o exame"))["mensagem"]
        self.assertNotIn("Gabriel", r["texto"] + r["titulo"]); self.assertNotIn("Unimed", r["texto"]); self.assertIn("#900", r["titulo"])
    def test_autonomia_antes_da_interrupcao_simulada_e_respeitando_bloqueios(self):
        c = self.mk("Conferir saldo do extrato", 20, ("PAYMENT",), prio="alta", na="conferir o extrato e reconciliar o saldo da conta")
        livre = self.dec(c); self.assertEqual((livre["acao"], livre["enviar"], livre["nivel"]), ("historico", False, "info")); self.assertTrue(livre["autonomia"]["simulado"]); self.assertIsNone(livre["mensagem"])
        bl = self.dec(c, bloq=["wake_executivo_desligado"]); self.assertEqual(bl["nivel"], "preciso"); self.assertIn("bloqueada por", bl["motivo"])          # WAKE_DESLIGADO não é contornado
        dec = self.dec(self.mk("Pagar boleto", 20, ("PAYMENT",), na="pagar o boleto de R$ 900")); self.assertFalse(dec["autonomia"]["tentaria"]); self.assertEqual(dec["nivel"], "preciso")   # decisão indelegável
    def test_revalidacao_antes_da_intervencao(self):
        self.assertIsNotNone(self.X.revalidar("t14", self.d, str(self.d / "t.sqlite3"), self.agora))
        c = sqlite3.connect(self.d / "t.sqlite3"); c.execute("update tasks set status='concluida', completed_at='2026-12-11' where id=14"); c.commit(); c.close()
        self.assertIsNone(self.X.revalidar("t14", self.d, str(self.d / "t.sqlite3"), self.agora))                  # já resolvida: não interrompe
    def test_tendencia_escalou_desescalou(self):
        c = self.mk("Pagar", 3, ("PAYMENT",)); self.assertEqual(self.dec(c, {"nivel_anterior": "preciso"})["tendencia"], "escalou")
        self.assertEqual(self.dec(self.mk("X", 200), {"nivel_anterior": "preciso"})["tendencia"], "desescalou"); self.assertEqual(self.dec(c)["tendencia"], "nova")
    def test_critico_nunca_e_suprimido_por_volume_mas_respeita_cooldown(self):
        h = {f"x{i}": {"ts": self.agora - 600, "preciso12": 1} for i in range(5)}; c = self.mk("Pagar", 3, ("PAYMENT",))
        r = {p["demanda"]: p for p in self.X.planejar([c], h, self.agora)}; self.assertTrue(r["t900"]["enviar"]); self.assertFalse(r["t900"]["agrupar"])
        self.assertFalse(self.dec(c, {"ts": self.agora - 3600, "n7": 1})["enviar"]); self.assertTrue(self.dec(c, {"ts": self.agora - 3 * 3600, "n7": 1})["enviar"])
    def test_prestacao_de_contas_so_realizacoes_comprovadas_agrupadas(self):
        q = datetime.fromtimestamp(self.agora - 3600, self.X.TZ).astimezone().astimezone(self.X.ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%SZ")
        itens = [{"quando": q, "nivel": "normal", "tipo": "tarefas", "titulo": "Tarefa #1 concluída", "descricao": "Enviar recibo", "alvo": {"id": 1}},
                 {"quando": q, "nivel": "normal", "tipo": "tarefas", "titulo": "Tarefa #2 concluída", "descricao": "Consulta médica da Maitê", "alvo": {"id": 2}},
                 {"quando": q, "nivel": "normal", "tipo": "agenda", "titulo": "Agenda atualizada", "descricao": "Compromisso terminou: de Em reunião para Disponível"},
                 {"quando": q, "nivel": "normal", "tipo": "tarefas", "titulo": "Contexto adicionado", "descricao": "ruído", "alvo": {"id": 3}},
                 {"quando": q, "nivel": "normal", "tipo": "tarefas", "titulo": "Auditoria de Integridade", "descricao": "x"},
                 {"quando": "2026-11-01T00:00:00Z", "nivel": "normal", "tipo": "tarefas", "titulo": "Tarefa #9 concluída", "descricao": "antiga", "alvo": {"id": 9}}]
        r = self.X.prestacao(itens, self.agora); self.assertEqual(r["n"], 2); self.assertTrue(r["silencioso"]); self.assertIn("#1", r["texto"]); self.assertIn("assunto reservado", r["texto"]); self.assertNotIn("Maitê", r["texto"])
        self.assertNotIn("ruído", r["texto"]); self.assertIsNone(self.X.prestacao(itens[2:5], self.agora)); self.assertIsNone(self.X.prestacao([], self.agora))
    def test_compatibilidade_p04_commitment_sem_estados_paralelos(self):
        c = sqlite3.connect(self.d / "state/proactive_followup_orchestrator/followup.sqlite3")
        for i, st in ((7, "blocked_control"), (8, "delivery_unknown_hold"), (9, "closed_x")): c.execute("insert into followups values(?,?,?,?,?,?,?,?,?)", (i, "k", "quote", "x", 0, "2026-12-11T10:00:00-03:00", None, st, 0))
        c.commit(); c.close(); ids = {x["demanda"] for x in self.cands()}; self.assertFalse(ids & {"p7", "p8", "p9"})        # só 'tracking'; bloqueados/em hold não viram candidatos
        antes = sorted((p.name, p.stat().st_mtime_ns) for p in self.d.rglob("*.sqlite3")); self.X.plano_atual(self.d, str(self.d / "t.sqlite3"), self.agora)
        self.assertEqual(antes, sorted((p.name, p.stat().st_mtime_ns) for p in self.d.rglob("*.sqlite3")))             # nenhuma escrita em P04/Foresight/Commitment
        (self.d / "state/proactive_followup_orchestrator/config.json").write_text('{"mode":"OFF"}'); p1 = self.cands(); b = self.X.bloqueios(self.d)
        r = self.X.decidir([x for x in p1 if x["demanda"] == "p1"][0], None, self.agora, b); self.assertNotEqual(r["acao"], "historico")
    def test_log_de_observacao_nao_carrega_texto_do_assunto(self):
        v = self.X.decidir(self.mk("Consulta médica do Gabriel", 5, ("appointment",)), None, self.agora, []); self.assertNotIn("Gabriel", json.dumps({k: v[k] for k in ("nivel", "score", "enviar", "acao", "tendencia")}))


class P_Caso_real_TV(unittest.TestCase):
    """Alerta real de 11/12/2026 00:27 ('TV: risco de interrupção', prioridade 2 fixa): leitura dos painéis falhando desde 04/12 e 3 contas ativas vencendo em 12/12 00:02-00:45."""
    def setUp(self):
        sys.path.insert(0, str(SRC)); import isis_atencao_executivo as X; self.X = X; self.TZ = X.TZ
        self.est = {"monitor": {"falhas_ciclo": 319, "tipos": {"iptv": {"falhas": 319, "ultimo_ok": "2026-12-04T08:51:03-03:00"}, "p2p": {"falhas": 319, "ultimo_ok": "2026-12-04T08:51:03-03:00"}},
                                "contas": {"a": {"vencimento": "12/12/2026 00:02:13", "status": "ativo"}, "b": {"vencimento": "12/12/2026 00:02:33", "status": "ativo"}, "c": {"vencimento": "12/12/2026 00:45:10", "status": "ativo"},
                                           "d": {"vencimento": "17/12/2026 20:08:21", "status": "ativo"}, "e": {"vencimento": "28/12/2026 08:24:08", "status": "ativo"}}}}
    def em(self, d, h, m=0): return datetime(2026, 12, d, h, m, tzinfo=self.TZ).timestamp()
    def r(self, *a): return self.X.iptv_risco(self.est, self.em(*a))
    def test_linha_do_tempo_escala_e_desescala(self):
        self.assertEqual(self.r(5, 12)["nivel"], "info")                 # 6,5 dias de prazo, 1 dia de falha: segue no resumo
        self.assertEqual(self.r(8, 12)["acao"], "investigar")            # falha há 4 dias e 3,5 dias de prazo, sem diagnóstico: a Ísis investiga antes de interromper
        self.assertEqual(self.r(10, 12)["acao"], "investigar")           # ~36h sem diagnóstico: ainda investigando (a janela final é crítica)
        c = self.r(11, 0, 27); self.assertEqual((c["nivel"], c["acao"], c["enviar"], c["contas_na_janela"]), ("critico", "ligar", True, 2))   # o alerta real: ligaria (2 contas dentro de 24h; a 3ª vence 43 min depois, fora da janela por horas)
        self.assertEqual(self.r(12, 0, 30)["nivel"], "critico")          # acabou de vencer: ainda é janela de ação
        self.assertEqual(self.r(13, 12)["acao"], "avaliar_recuperacao")  # vencida há >24h: avaliar recuperação, não cobrar às cegas
        self.est["monitor"]["falhas_ciclo"] = 0; self.assertIsNone(self.r(11, 0, 27)["mensagem"]); self.assertEqual(self.r(11, 0, 27)["nivel"], "info")    # leitura voltou: encerra
    def test_mensagem_completa_sem_dados_de_clientes_e_autonomia_bloqueada(self):
        c = self.r(11, 0, 27); t = c["mensagem"]["texto"]
        for campo in ("Prazo: vence em 23h", "Causa:", "há 6 dia(s)", "Consequência:", "Recomendação:", "Ação esperada:"): self.assertIn(campo, t)
        self.assertNotIn("9519318", t + c["mensagem"]["titulo"]); self.assertEqual(c["autonomia"]["bloqueado_por"], ["leitura_painel_falhando"]); self.assertTrue(c["autonomia"]["simulado"])
    def test_sem_conta_ativa_ou_estado_vazio_nao_gera_alerta(self):
        self.assertFalse(self.X.iptv_risco({}, 1.0)["enviar"]); self.est["monitor"]["contas"] = {}; self.assertFalse(self.r(11, 0, 27)["enviar"])


class Q_Urgencias_e_TV_causa(P_Caso_real_TV):
    """V1.4: urgência operacional (Ísis) x urgência de interrupção (Valmont). Falha persistente investiga e tenta resolver antes de interromper."""
    VAZIO = {"causa": "fornecedor_painel_vazio", "recuperavel_pela_isis": False, "acao": "contatar o fornecedor"}
    def test_diagnostico_classifica_a_causa_real_do_caso(self):
        d = self.X.diagnosticar_painel(http_status=200, bytes_home=0, tem_login=False, linhas=0); self.assertEqual((d["causa"], d["recuperavel_pela_isis"]), ("fornecedor_painel_vazio", False))
        self.assertEqual(self.X.diagnosticar_painel(200, 5000, True, 0)["causa"], "sessao_expirada"); self.assertFalse(self.X.diagnosticar_painel(200, 5000, True, 0)["recuperavel_pela_isis"])      # login com captcha = gasto: não é autônomo
        self.assertEqual(self.X.diagnosticar_painel(200, 5000, False, 0)["causa"], "layout_mudou_ou_lista_vazia"); self.assertEqual(self.X.diagnosticar_painel(cdp_ok=False)["causa"], "chrome_indisponivel"); self.assertEqual(self.X.diagnosticar_painel(503, 10)["causa"], "fornecedor_fora_do_ar")
    def test_falha_recuperavel_investiga_antes_de_interromper(self):
        u = self.X.urgencias(None, 20, True, True, investigada=False); self.assertEqual((u["interrupcao"], u["acao"], u["operacional"]), ("nenhuma", "investigar", "alta"))
        self.assertEqual(self.X.urgencias(None, 20, True, True, investigada=True)["interrupcao"], "critico")           # investigou, não resolveu e falta <24h
        self.assertEqual(self.X.urgencias(None, 60, True, False, True)["interrupcao"], "preciso"); self.assertEqual(self.X.urgencias(None, 400, True, False, True)["interrupcao"], "nenhuma")
    def test_tv_com_diagnostico_vira_mensagem_com_causa_externa_e_sem_renovacao_ambigua(self):
        c = self.X.iptv_risco(self.est, self.em(11, 0, 27), self.VAZIO); self.assertEqual(c["nivel"], "critico"); t = c["mensagem"]["texto"]
        self.assertIn("devolve página vazia", t); self.assertIn("há 6 dia(s)", t); self.assertNotIn("renovou", t.lower()); self.assertEqual(c["urgencia"], {"operacional": "alta", "interrupcao": "critico"})
        self.assertIn("renovar manualmente ou autorizar", t)                                                              # nenhuma renovação/pagamento sem autorização
    def test_tv_sem_diagnostico_primeiro_investiga_e_a_janela_final_nao_se_perde(self):
        a = self.X.iptv_risco(self.est, self.em(8, 12)); self.assertEqual((a["nivel"], a["acao"], a["urgencia"]["interrupcao"]), ("info", "investigar", "nenhuma"))        # 3,5 dias de prazo: investiga, não interrompe
        self.assertEqual(self.X.iptv_risco(self.est, self.em(11, 0, 27))["nivel"], "critico")                             # janela de investigação acabou
        self.assertEqual(self.X.iptv_risco(self.est, self.em(8, 12), self.VAZIO)["nivel"], "preciso")                     # investigada e fora da alçada: pede decisão com tempo de sobra


CKPT_SRC = Path(os.environ.get("ISIS_CKPT_SRC", "/root/.openclaw/workspace/tools/isis_delegacao_checkpoints.py"))


@unittest.skipUnless(CKPT_SRC.exists(), "isis_delegacao_checkpoints.py real indisponível neste ambiente")
class R_Checkpoints_via_AC(B2):
    def mod(self, patched):
        import importlib.util
        dst = self.d / "tools" / ("ckpt_patched.py" if patched else "ckpt_legacy.py"); shutil.copy(CKPT_SRC, dst)
        # o arquivo real pode já estar patchado em produção: parte sempre do original (backup) quando existir
        bak = Path(str(CKPT_SRC) + ".bak-atencao-ckpt"); 
        if bak.exists(): shutil.copy(bak, dst)
        if patched: r = subprocess.run([sys.executable, str(PATCH.parent / "aplicar_checkpoints_ac.py"), str(dst)], capture_output=True, text=True); self.assertIn("aplicado", r.stdout, r.stdout)
        sp = importlib.util.spec_from_file_location(dst.stem, dst); m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m); return m
    def envio(self, patched, modo):
        self.prov.calls.clear(); self.modo(modo); m = self.mod(patched); r = m.pushover_send("Atualizar disponibilidade", "Corpo", "k1")
        return m, r, [c[2] for c in self.prov.calls if c[1] == "messages.json"]
    def test_payload_e_retorno_identicos_em_off_e_observar(self):
        for modo in ("off", "observar"):
            _, rl, pl = self.envio(False, modo); _, rp, pp = self.envio(True, modo)
            self.assertEqual(rl[0], rp[0]); self.assertTrue(rp[0]); self.assertEqual(len(pl), 1); self.assertEqual(len(pp), 1)
            for k in ("priority", "retry", "expire", "sound", "url", "url_title", "title", "message", "token", "user"): self.assertEqual(pl[0][k], pp[0][k], (modo, k))
    def test_recibo_e_cancelamento_do_modulo_continuam_funcionando_inclusive_em_ativo_com_apps(self):
        cfg(self.d, apps={"critico": "TC", "preciso": "TP", "info": "TI"}); m, r, p = self.envio(True, "ativo"); self.assertTrue(r[0]); rid = r[1]
        self.assertEqual(p[0]["priority"], 2); self.assertEqual(p[0]["url"], m.URL)                                  # prioridade 2 e URL de ação preservadas; app pode mudar
        self.assertTrue(m.receipt(rid)); self.assertTrue(m.cancel(rid))       # o módulo continua dono do recibo (token registrado no envio)
    def test_nao_duplica_contingencia_do_ac_e_alerta_comum_continua_pendente(self):
        m, r, _ = self.envio(True, "off"); pend = json.loads(self.AC.PEND.read_text()) if self.AC.PEND.exists() else {}; self.assertNotIn(r[1], pend)
        self.AC.enviar("X", "y", "porta:1", prioridade=2); pend = json.loads(self.AC.PEND.read_text()); self.assertEqual(len(pend), 1)
    def test_envio_incerto_nao_repete_e_falhas_mantem_os_motivos(self):
        self.modo("ativo"); m = self.mod(True); self.AC._post = lambda *a, **k: (_ for _ in ()).throw(TimeoutError("t"))
        r1 = m.pushover_send("T", "b", "k"); self.assertFalse(r1[0]); self.AC._post = self.prov.post; n = len(self.prov.calls)
        r2 = m.pushover_send("T", "b", "k"); self.assertEqual(r2, (False, "incerto_nao_repetido")); self.assertEqual(len(self.prov.calls), n)      # a garantia de não repetir incerto vale também aqui
        m2 = self.mod(True); self.AC._post = lambda r, d: {"status": 0}; self.modo("off"); self.assertEqual(m2.pushover_send("T", "b", "k2")[1], "pushover_recusou")
    def test_patch_idempotente_reversivel_e_aborta_se_a_ancora_mudar(self):
        dst = self.d / "x.py"; shutil.copy(CKPT_SRC, dst); bak = Path(str(CKPT_SRC) + ".bak-atencao-ckpt")
        if bak.exists(): shutil.copy(bak, dst)
        h0 = dst.read_bytes(); pp = PATCH.parent / "aplicar_checkpoints_ac.py"; run = lambda *a: subprocess.run([sys.executable, str(pp), str(dst), *a], capture_output=True, text=True).stdout
        self.assertIn("aplicado", run()); self.assertIn("já aplicado", run()); run("--reverter"); self.assertEqual(h0, dst.read_bytes())
        dst.write_text(h0.decode().replace('"priority":2', '"priority":1')); self.assertIn("ABORTADO", run())
    def test_url_propria_nao_e_substituida_pelo_botao_contextual(self):
        cfg(self.d, acao_gpt=True, apps={"preciso": "TP"}); self.modo("ativo"); m = self.mod(True); m.pushover_send("T", "b", "k"); p = [c[2] for c in self.prov.calls if c[1] == "messages.json"][-1]
        self.assertEqual(p["url"], m.URL)


class S_Emissores_legados_contextuais(B2):      # V1.5: criticidade pela consequência da espera, sem classe fixa; salvaguardas intactas
    def nv(self, chave, prio, texto, titulo=""):
        return self.AT.calibrar(chave, prio, {"texto": texto, "titulo": titulo} if texto else None)["nivel"]
    def test_porta_entrega_vira_preciso_e_visitante_de_risco_continua_critico(self):
        self.assertEqual(self.nv("porta:123@lid", 1, "Entrega ou prestador a caminho"), "preciso")
        self.assertEqual(self.nv("porta:123@lid", 2, "Entrega ou prestador a caminho"), "critico")       # prio 2 = salvaguarda
        self.assertEqual(self.nv("porta:123@lid", 2, "Pessoa desconhecida insistindo no portão"), "critico")
    def test_hora_de_sair_considera_importancia_e_consequencia(self):
        tx = lambda n: f"Começa às 10:00 (daqui a {n} min).\nLocal"
        self.assertEqual(self.nv("sair", 2, tx(40), "🚗 Hora de sair: Consulta médica"), "critico")
        self.assertEqual(self.nv("sair", 2, tx(60), "🚗 Hora de sair: Consulta médica"), "preciso")
        self.assertEqual(self.nv("sair", 2, tx(20), "🚗 Hora de sair: Kawasaki - reservar horário para revisão"), "preciso")
        self.assertEqual(self.nv("sair", 2, tx(45), "🚗 Hora de sair: Almoço com amigos"), "preciso")      # nunca silencioso
    def test_financeiro_vencimento_no_dia_nao_implica_criticidade(self):
        self.assertEqual(self.nv("daize-sispar-captcha-manual", 2, "Captcha do SISPAR te esperando"), "preciso")
        self.assertEqual(self.nv("daize-sispar-x", 2, "Parcela vence hoje"), "preciso")
        self.assertEqual(self.nv("daize-sispar-x", 2, "Parcela vence hoje, será refeita automaticamente"), "info")
        self.assertEqual(self.nv("daize-sispar-x", 2, "Parcela vence hoje; multa e bloqueio se não houver sua aprovação"), "critico")
        self.assertEqual(self.nv("daize-sispar-x", 2, "Consulta concluída com sucesso"), "info")
    def test_lynnx(self):
        self.assertEqual(self.nv("vps-lynnx-gestao-1", 2, "Gestão LYNNX implementada"), "info")
        self.assertEqual(self.nv("lynnx-2026-12-01-data_uncertain", 2, "Jogo hoje sem data confirmada"), "preciso")
        self.assertEqual(self.nv("lynnx-2026-12-01-data_uncertain", 2, "Última chamada hoje: confirme sua presença ou perde a vaga"), "critico")
        self.assertEqual(self.nv("lynnx-lista", 2, "Última chamada hoje: confirme; reprocessada automaticamente"), "preciso")
    def test_pagou_a_tv_confirmado_sem_residual_e_informativo(self):
        ok = "Comprovante de R$ 50 conferido: Pix para você, valor e data certos. Confira o vencimento atual antes de qualquer extensão."
        self.assertEqual(self.nv("push-x", 2, ok), "info")
        self.assertEqual(self.nv("push-x", 2, "Comprovante com valor diferente do combinado. Confira o vencimento atual"), "preciso")
        self.assertEqual(self.nv("push-x", 2, "Comprovante duplicado e a conta vence hoje. Confira o vencimento atual"), "critico")
    def test_sem_texto_legivel_permanece_como_antes_e_salvaguardas_nao_sao_tocadas(self):
        self.assertEqual(self.nv("sair", 2, ""), "critico"); self.assertEqual(self.nv("daize-x", 2, ""), "critico")
        for ch in ("despertar-1", "sistema-queda", "wa-socket-queda"): self.assertEqual(self.nv(ch, 2, "obrigado, concluído com sucesso"), "critico")
    def test_prioridade_e_app_operacionais_preservados_e_titulo_chega_ao_gancho(self):
        for ch, tx, esp, pr in (("sair", "(daqui a 45 min)", "preciso", 2), ("daize-x", "concluída", "info", -1), ("porta:1", "Entrega a caminho", "preciso", 1)):
            cal, p, app, fonte = self.AT._decidir(tx, ch, pr, "agenda", {"apps": {"critico": "A", "preciso": "B", "info": "C"}}, "Almoço")
            self.assertEqual((cal["nivel"], p, app, fonte), (esp, pr, esp, "texto"))


class U_Aceite_ocorrencia_2566(B2):      # V1.6: ocorrência real de 11/12 07:36 (bloqueio + tarefa para o mesmo pedido)
    TITULO_B = "🔒 Lili ferreira pediu dado e a Ísis travou"
    CORPO_B = ("Lili ferreira (+55 34 9xxxx) pediu:\n“Herson , bom dia! O ETIRA 252.00 , vc consegue mandar agora de manhã?”\nA Ísis respondeu: “O adiantamento depende da aprovação do Valmont.”\n"
               "Se você autorizar, ela envia: Pix de R$ 252,00.\nTarefa #2566\nToque em “Decidir agora”: Autorizo ou Não autorizo.")
    def setUp(self):
        super().setUp(); tdb = self.d / "t.sqlite3"; c = sqlite3.connect(tdb)
        c.execute("create table tasks(id,title,status,next_action,due_at,waiting_for,priority,description,waiting_reason)")
        c.execute("insert into tasks values(2566,'Lili ferreira pediu: Herson , bom dia! O ETIRA 252.00 , vc consegue mandar agora de manhã?','aguardando_valmont','Valmont decidir se autoriza o envio antecipado de R$ 252,00','2026-12-15T17:00:00-03:00','Valmont decidir o pedido','normal','Pedido no privado às 07:36','Lili pediu o envio antecipado ainda pela manhã')")
        c.commit(); c.close(); self.AT.TASKDB = tdb; cfg(self.d, apps={"critico": "TOK_CRIT", "preciso": "TOK_PREC", "info": "TOK_INFO"})
    def env_b(self, corpo=None, chave="bloqueio-98765949"):
        return self.AC.enviar(self.TITULO_B, corpo or self.CORPO_B, chave, url="https://decisao/rapida/abc", url_titulo="Decidir agora (1 toque)", prioridade=2, retry=600, expire=7200, app="tarefas")
    def env_t(self): return self.AC.enviar("Nova tarefa #2566: Lili pediu o ETIRA", "Pedido de Lili", "tarefa:2566", url="https://painel/t/2566", prioridade=0, app="tarefas")
    def ult(self): return json.loads((self.AT.ST / "log.jsonl").read_text().splitlines()[-1]) if False else [json.loads(l) for l in (self.AT.ST / "log.jsonl").read_text().splitlines() if '"classificado"' in l][-1]
    def test_ativo_um_unico_aviso_preciso_com_link_de_decisao_e_sem_duplicidade_silenciosa(self):
        self.modo("ativo"); r1 = self.env_b(); r2 = self.env_t()
        self.assertEqual(len(self.prov.calls), 1); p = self.prov.calls[0][2]
        self.assertEqual((p["token"], p["priority"], p["url"], p["url_title"]), ("TOK_PREC", 1, "https://decisao/rapida/abc", "Decidir agora (1 toque)"))
        self.assertEqual(r2, (True, "consolidado")); self.assertNotIn("receipt", p)
        d = self.ult(); self.assertEqual((d["nivel"], d["prazo_tipo"], d["demanda"], d["consolidado"]["em"]), ("preciso", "janela", "t2566", "bloqueio-98765949"))
    def test_observar_loga_o_mesmo_e_nao_envia_diferente(self):
        self.modo("observar"); self.env_b(); self.env_t(); self.assertEqual(len(self.prov.calls), 2)       # observar nunca suprime nem muda payload
        self.assertEqual([c[2]["priority"] for c in self.prov.calls], [2, 0]); d = self.ult(); self.assertEqual(d["nivel"], "preciso"); self.assertIsNotNone(d["consolidado"])
    def test_tarefa_sozinha_recebe_urgencia_expressa_sem_inventar_horario(self):
        self.modo("ativo"); self.env_t(); p = self.prov.calls[0][2]; self.assertEqual((p["token"], p["priority"]), ("TOK_PREC", 0))
        d = self.ult(); self.assertEqual((d["nivel"], d["motivo"], d["prazo_tipo"]), ("preciso", "prazo-janela-na-mensagem", "janela"))
    def test_tipos_de_prazo(self):
        pe = self.AT.prazo_expresso
        self.assertEqual(pe("pode mandar até as 15h?")["tipo"], "explicito"); self.assertEqual(pe("Pedido no privado às 07:36")["tipo"] if pe("Pedido no privado às 07:36") else None, None); self.assertEqual(pe("preciso até sexta")["tipo"], "explicito")
        self.assertEqual(pe("consegue agora de manhã?")["tipo"], "janela"); self.assertIsNone(pe("mande quando puder"))
        self.assertNotIn("hora", pe("agora de manhã"))          # janela não ganha hora inventada
    def test_prazo_inferido_nao_sobe_sozinho(self):
        c = self.AT.calibrar("tarefa:2566", 0, {"due_at": "2026-12-15T17:00:00-03:00", "status": "aguardando_valmont", "waiting_for": "Valmont", "mensagem": "Pedido do cliente"})
        self.assertEqual((c["nivel"], c["prazo_tipo"]), ("info", "inferido"))
    def test_bloqueio_calibrado_por_consequencia_nao_por_valor_ou_contato(self):
        nb = lambda tx, ti="🔒 X pediu dado e a Ísis travou": self.AT.calibrar("bloqueio-1", 2, {"texto": tx, "titulo": ti})["nivel"]
        self.assertEqual(nb("X pediu: “manda R$ 252”\nA Ísis respondeu: depende do Valmont.\nTarefa #9"), "preciso")
        self.assertEqual(nb("X pediu: “manda R$ 90.000 agora”\nTarefa #9"), "preciso")                           # valor sozinho não muda o nível (nem sobe nem desce)
        self.assertEqual(nb("X pediu: “mudei o número e a chave pix é nova, manda o código”\nTarefa #9"), "critico")  # sinal de fraude
        self.assertEqual(nb("X pediu: “faz hoje, senão há multa e bloqueio da conta”\nTarefa #9"), "critico")      # consequência + prazo curto
        self.assertEqual(nb("X avisou que a Maria passou mal e foi internada. Tarefa #9"), "critico")
        self.assertEqual(self.AT.calibrar("bloqueio-1", 2)["nivel"], "critico")                                 # sem texto legível: crítico
    def test_golpe_de_numero_desconhecido_segue_critico_e_trava_financeira_intacta(self):
        self.modo("ativo"); self.AC.enviar("🚨 Possível golpe", "Número desconhecido pede chave pix", "golpe-123", url="https://d", prioridade=2, retry=900, expire=3600, app="tarefas")
        p = self.prov.calls[0][2]; self.assertEqual(p["priority"], 2); self.assertEqual(p["url"], "https://d")
        import re as _r; src = (Path(self.AT.__file__)).read_text()
        for proibido in ("financeiro_alterar", "pix_preparar", "boleto_preparar", "enviar_mensagem"): self.assertNotIn(proibido, src)      # o Attention Center não autoriza nem paga
    def test_escalada_e_criticos_nunca_sao_consolidados(self):
        self.modo("ativo"); self.env_t(); n = len(self.prov.calls)      # tarefa informativa/preciso primeiro
        self.env_b("X pediu: “mudei o número, manda o código”\nTarefa #2566", chave="bloqueio-777"); self.assertEqual(len(self.prov.calls), n + 1)
        self.assertEqual(self.prov.calls[-1][2]["priority"], 2)         # sobe de nível: passa
    def test_outras_demandas_e_mesmo_emissor_repetido_nao_sao_consolidados(self):
        self.modo("ativo"); self.env_b(); self.env_b(); self.assertEqual(len(self.prov.calls), 2)   # repetição do mesmo emissor segue a contenção do próprio emissor
        self.AC.enviar("T", "x", "tarefa:999", prioridade=0, app="tarefas"); self.assertEqual(len(self.prov.calls), 3)
    def test_matriz_nivel_app_prioridade(self):
        cfgm = {"apps": {"critico": "critico", "preciso": "preciso", "info": "info"}}
        casos = (("comunicado-grupo", 2, "Evacuação por incêndio agora.", "critico", 2), ("comunicado-grupo", 2, "Prazo da mensalidade dia 10.", "preciso", 1),
                 ("comunicado-grupo", 2, "Obrigado a todos.", "info", -1), ("sair", 2, "(daqui a 20 min)", "preciso", 2), ("porta:1", 2, "Pessoa desconhecida", "critico", 2),
                 ("bloqueio-1", 2, "X pediu manda código", "critico", 2), ("delegacao-checkpoint", 2, "x", "critico", 2))
        for ch, pr, tx, nv, pf in casos:
            cal, p, app, _ = self.AT._decidir(tx, ch, pr, "tarefas", cfgm, "T")
            self.assertEqual((cal["nivel"], p, app), (nv, pf, nv), ch)

    def test_anterior_rejeitado_falho_ou_incerto_nao_e_entrega_confirmada(self):
        for marca in ("REJ", "EXC"):
            import shutil; shutil.rmtree(self.AT.ST, ignore_errors=True); self.AC.LOG.write_text("") if self.AC.LOG.exists() else None
            self.prov.calls.clear(); self.modo("ativo")
            try: self.AC.enviar(marca + " " + self.TITULO_B, self.CORPO_B, "bloqueio-98765949", url="https://d", prioridade=2, retry=600, expire=7200, app="tarefas")
            except Exception: pass
            n = len(self.prov.calls); r = self.env_t()
            self.assertNotEqual(r, (True, "consolidado"), marca)             # a tarefa NÃO é engolida: o anterior não chegou
            self.assertGreater(len(self.prov.calls), n, marca)
            self.assertIsNone(self.ult()["consolidado"], marca)
    def test_anterior_confirmado_continua_consolidando_e_observar_usa_o_mesmo_criterio(self):
        self.modo("observar"); self.env_b(); self.env_t(); self.assertIsNotNone(self.ult()["consolidado"])

    def test_acao_gpt_nao_substitui_links_operacionais_obrigatorios(self):
        cfg(self.d, acao_gpt=True); self.modo("ativo")
        for ch, pr, url in (("golpe-1", 2, "https://decisao/g"), ("sair", 2, "https://maps/x"), ("porta:1", 2, "https://porta/x"), ("bloqueio-1", 2, "https://decisao/b"),
                            ("pix-preparado:1", 1, "https://picpay/x"), ("delegacao-checkpoint", 2, "https://disp/x"), ("dec-vencida:1", 1, "https://dec/x")):
            self.prov.calls.clear(); self.AC.enviar("T", "texto", ch, url=url, prioridade=pr, retry=60, expire=600, app="tarefas")
            self.assertEqual(self.prov.calls[0][2]["url"], url, ch)
        self.prov.calls.clear(); self.AC.enviar("Comunicado", "Prazo da matrícula até dia 10.", "comunicado-grupo", url="https://painel/x", prioridade=2, retry=60, expire=600, app="grupos")
        self.assertIn("chatgpt.com", self.prov.calls[0][2]["url"])      # sem link operacional próprio: recebe o Resolver com Ísis
