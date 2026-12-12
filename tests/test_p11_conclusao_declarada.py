#!/root/isis-task-panel/venv/bin/python
"""P11 (preexistente, AE-V1 rodada 3): conclusão por fonte declarada sem evidência. Só roda no sandbox (tests/ae_sandbox.sh),
com o interpretador do venv do painel. Usa CÓPIAS do app do painel em /tmp (original e com o patch), banco de tarefas e coletor
SINTÉTICOS (esquemas reais, sem dados). Chama update_status direto (sem HTTP; o venv não tem httpx para o TestClient) e confere a
injeção do Request pelo próprio analisador do FastAPI. A sessão do painel é substituída por um verificador falso
(sessoes_mod.sessao_da_requisicao): cookie "valida" = sessão válida. Cada caso grava entrada, esperado e observado em
/tmp/out/p11.jsonl."""
import hashlib
import importlib.util
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
import unittest
from pathlib import Path

if not Path("/root/aev1/SANDBOX").exists():
    sys.exit("recusado: só roda dentro do sandbox (tests/ae_sandbox.sh)")

os.environ["ISIS_CONTROL_NOTIFICATIONS_ENABLED"] = "0"
AEV1 = Path("/root/aev1")
OUT = Path(os.environ.get("AE_OUT", "/tmp/out"))
APP = Path("/root/isis-task-panel/app")
TASKS = Path("/root/isis-task-panel/data/tasks.sqlite3")
WS = Path("/root/.openclaw/workspace")
COL = WS / "state/isis_whatsapp_memory/whatsapp-memory.sqlite3"
ANEXOS = WS / "isis-control-attachments"
R1_LEDGER = WS / "state/isis_r1_integridade_v1/attempts.sqlite3"
PONTE, PAINEL = "chatgpt-isis-context-bridge", "painel-web"
FORN = "5534991112222"
SUBSTITUIDOS = ["sessoes_mod.sessao_da_requisicao (cookie 'valida')", "HTTP (chamada direta de update_status)"]


def registrar(caso, entrada, esperado, observado, ok):
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / "p11.jsonl").open("a") as f:
        f.write(json.dumps({"caso": caso, "entrada": entrada, "esperado": esperado, "observado": observado, "ok": ok,
                            "substituidos": SUBSTITUIDOS}, ensure_ascii=False, default=str) + "\n")


def _bases():
    TASKS.unlink(missing_ok=True)
    TASKS.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(TASKS) as c:
        c.executescript((AEV1 / "tasks_schema.sql").read_text())
    COL.unlink(missing_ok=True)
    COL.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(COL) as c:
        c.executescript((AEV1 / "collector_schema.sql").read_text())
    # Livro R1 sintético (mesmo esquema de attempts/receipt_owner do isis_r1_integridade_v1): envios da Ísis por tarefa.
    R1_LEDGER.unlink(missing_ok=True)
    R1_LEDGER.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(R1_LEDGER) as c:
        c.execute("create table if not exists attempts (id text primary key, task_id integer, dest text not null, hashes text not null, ids text not null, "
                  "state text not null, evidence text not null, created real not null, updated real not null)")
        c.execute("create table if not exists receipt_owner (mid text primary key, attempt_id text not null)")


def _ins(c, tabela, valores):
    cols = c.execute(f"pragma table_info({tabela})").fetchall()
    row = dict(valores)
    for _cid, nome, tipo, notnull, padrao, pk in cols:
        if nome in row or pk or not notnull or padrao is not None:
            continue
        row[nome] = 0 if "INT" in (tipo or "").upper() or "REAL" in (tipo or "").upper() else ""
    cur = c.execute(f"insert into {tabela}({','.join(row)}) values({','.join('?' * len(row))})", list(row.values()))
    return cur.lastrowid


def _app(nome, patch):
    d = Path("/tmp") / nome
    shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(APP, d / "app")
    if patch:
        r = subprocess.run([sys.executable, str(AEV1 / "patches/p11_conclusao_fonte_declarada.py"), "--dir", str(d / "app")], capture_output=True, text=True)
        assert json.loads(r.stdout)["estado"] == "aplicado", r.stdout + r.stderr
    return d / "app"


def _carregar(app_dir, nome):
    sys.path.insert(0, str(app_dir))
    try:
        spec = importlib.util.spec_from_file_location(nome, app_dir / "main.py")
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
    finally:
        sys.path.remove(str(app_dir))
    return m


class Req:
    def __init__(self, cookie):
        self.cookies = {"isis_sessao": cookie} if cookie else {}
        self.headers, self.client = {}, None


_bases()
ORIGINAL = _carregar(_app("p11-original", False), "main_p11_original")
PATCHED = _carregar(_app("p11-patch", True), "main_p11_patch")
import sessoes_mod  # noqa: E402  (vem do app copiado, já no sys.modules)
sessoes_mod.sessao_da_requisicao = lambda req: {"id": 1} if getattr(req, "cookies", {}).get("isis_sessao") == "valida" else None


class P11(unittest.TestCase):
    def _tarefa(self, contato=True, criada="2026-12-11 22:00:00", vinculo="2026-12-11 22:00:00"):
        with sqlite3.connect(TASKS) as c:
            tid = _ins(c, "tasks", {"title": "Tarefa sintética P11", "status": "aguardando_valmont", "owner": "isis", "priority": "media",
                                    "due_at": "2026-12-31 23:00:00", "created_at": criada, "updated_at": criada})
            if contato:
                _ins(c, "task_context_refs", {"task_id": tid, "ref_type": "whatsapp", "ref_value": FORN + "@s.whatsapp.net", "created_at": vinculo})
        return tid

    def _anexo(self, tid, corromper=False):
        ANEXOS.mkdir(parents=True, exist_ok=True)
        f = ANEXOS / f"p11-{tid}.txt"
        f.write_text("comprovante sintético")
        h = hashlib.sha256(f.read_bytes()).hexdigest()
        with sqlite3.connect(TASKS) as c:
            return _ins(c, "task_attachments", {"task_id": tid, "filename": f.name, "stored_path": str(f), "sha256": "0" * 64 if corromper else h,
                                                "created_at": "2026-12-11 22:00:00"})

    def _envio_r1(self, tid, chat):
        """Envio da Ísis NESTA tarefa registrado no livro R1 (attempts + receipt_owner) e a mensagem enviada no coletor. Devolve o id."""
        mid = "3EB0" + os.urandom(8).hex().upper()
        aid = os.urandom(6).hex()
        with sqlite3.connect(R1_LEDGER) as c:
            c.execute("insert into attempts values(?,?,?,?,?,?,?,?,?)", (aid, int(tid), chat.split("@")[0], "[]", json.dumps([mid]), "INTEGRO_ENTREGUE", "{}",
                                                                        time.time(), time.time()))
            c.execute("insert into receipt_owner values(?,?)", (mid, aid))
        with sqlite3.connect(COL) as c:
            _ins(c, "messages", {"ts_ms": int(time.time() * 1000) - 60000, "direction": "outbound", "chat_jid": chat, "message_id": mid,
                                 "content": "Oi! Aqui é a Ísis. Pode confirmar a entrega?", "source": "messages.upsert:append", "dedupe_key": os.urandom(8).hex(),
                                 "raw_json": "{}", "observed_at": "", "created_at": ""})
        return mid

    def _wa(self, chat, direcao="inbound", ts_ms=None, texto="Entregue, obrigado", cita=None):
        # Revisão da rodada 3 (DR-1): por padrão a mensagem é de AGORA (posterior à criação da tarefa e ao vínculo do contato).
        # A versão anterior usava 1765500000000 (dez/2025), anterior à tarefa, e o teste aceitava essa mensagem como prova.
        # Segunda verificação (DR-1, TI-1): `cita` = id da mensagem respondida (contextInfo.stanzaId no raw do coletor).
        raw = {"key": {"remoteJid": chat}}
        if cita:
            raw["message"] = {"extendedTextMessage": {"text": texto, "contextInfo": {"stanzaId": cita}}}
        with sqlite3.connect(COL) as c:
            return _ins(c, "messages", {"ts_ms": int(time.time() * 1000) if ts_ms is None else ts_ms, "direction": direcao, "chat_jid": chat,
                                        "message_id": "P11" + os.urandom(4).hex(),
                                        "content": texto, "source": "messages.upsert:notify", "dedupe_key": os.urandom(8).hex(),
                                        "raw_json": json.dumps(raw), "observed_at": "", "created_at": ""})

    def _resposta(self, tid, chat=FORN + "@s.whatsapp.net", **kw):
        """Resposta do contato que cita um envio R1 desta tarefa (o caminho que ainda conclui)."""
        return self._wa(chat, cita=self._envio_r1(tid, chat), **kw)

    def _concluir(self, m, tid, fonte, ref=None, req=None):
        p = m.TaskStatusUpdate(status="concluida", source=fonte, source_ref=ref, note="Encerramento administrativo autorizado (sintético).")
        try:
            r = m.update_status(tid, p, req) if req is not None else m.update_status(tid, p)
            res = {"http": 200, "status": r["status"]}
        except m.HTTPException as e:
            res = {"http": e.status_code, "detalhe": str(e.detail)[:120]}
        with sqlite3.connect(TASKS) as c:
            res["status_final"] = c.execute("select status from tasks where id=?", (tid,)).fetchone()[0]
            res["revisoes"] = c.execute("select count(*) from task_events where task_id=? and event_type='completion_review_required'", (tid,)).fetchone()[0]
        return res

    def test_1_original_reproduz(self):
        tid = self._tarefa()
        r = self._concluir(ORIGINAL, tid, PONTE)
        registrar("P11-1", "main ORIGINAL, ponte, sem source_ref", "reproduz: conclui sem evidência", r, r["status_final"] == "concluida")
        self.assertEqual(r["status_final"], "concluida", r)

    def test_2_ponte_sem_ref_vai_para_revisao(self):
        casos = {}
        for nome, ref in {"sem_ref": None, "texto_livre": "consolidacao-lote-1", "task_event": "task_event:1", "formato_invalido": "attachment:abc"}.items():
            tid = self._tarefa()
            casos[nome] = self._concluir(PATCHED, tid, PONTE, ref)
        bom = all(r["http"] == 409 and r["status_final"] == "aguardando_valmont" and r["revisoes"] == 1 for r in casos.values())
        registrar("P11-2", "patch, ponte, refs não verificáveis", "409; status preservado; 1 evento completion_review_required", casos, bom)
        self.assertTrue(bom, casos)

    def test_3_ponte_com_anexo_integro_nao_conclui(self):
        # Revisão da rodada 3 (DR-1): a expectativa MUDOU. Antes: anexo íntegro da tarefa concluía. Agora: anexo não prova conclusão
        # de fonte declarada, porque a mesma API sem autenticação grava o anexo e o evento dele (a prova seria fabricável).
        tid = self._tarefa()
        aid = self._anexo(tid)
        r = self._concluir(PATCHED, tid, PONTE, f"attachment:{aid}")
        bom = r["http"] == 409 and r["status_final"] == "aguardando_valmont" and r["revisoes"] == 1
        registrar("P11-3", "patch, ponte, attachment da própria tarefa íntegro (DR-1)", "409; anexo gravável pela API não prova conclusão de fonte declarada", r, bom)
        self.assertTrue(bom, r)

    def test_3b_whatsapp_conclui_com_portoes_marcados(self):
        tid = self._tarefa()
        import isis_prontidao_operacional as po
        visto, orig = [], po.block_close
        po.block_close = lambda con, t, src, *a, **k: visto.append(src) or orig(con, t, src, *a, **k)
        try:
            r = self._concluir(PATCHED, tid, PONTE, f"whatsapp:{self._resposta(tid)}")
        finally:
            po.block_close = orig
        r["fonte_nos_portoes"] = visto
        bom = r["status_final"] == "concluida" and visto == [PONTE + ":declarada"]
        registrar("P11-3b", "patch, ponte, whatsapp recente do contato da tarefa que responde citando um envio R1 desta tarefa e afirma a conclusão",
                  "conclui; portões rodam com a fonte marcada como declarada", r, bom)
        self.assertTrue(bom, r)

    def test_3c_whatsapp_antigo_reusado_ou_anterior_ao_vinculo(self):
        chat = FORN + "@s.whatsapp.net"
        # Segunda verificação: todas as mensagens citam um envio R1 da própria tarefa, para a recusa vir só da condição testada.
        t_antigo = self._tarefa()
        antigo = self._concluir(PATCHED, t_antigo, PONTE, f"whatsapp:{self._resposta(t_antigo, ts_ms=1765500000000)}")
        t_vinc = self._tarefa(vinculo=time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(time.time() + 3600)))
        antes_vinculo = self._concluir(PATCHED, t_vinc, PONTE, f"whatsapp:{self._resposta(t_vinc)}")
        t1, t2 = self._tarefa(), self._tarefa()
        mid = self._resposta(t1)
        primeira = self._concluir(PATCHED, t1, PONTE, f"whatsapp:{mid}")
        reuso = self._concluir(PATCHED, t2, PONTE, f"whatsapp:{mid}")
        # DR-2: a mesma prova com zero à esquerda e com espaços não vale de novo
        t2b, t2c = self._tarefa(), self._tarefa()
        reuso_zero = self._concluir(PATCHED, t2b, PONTE, f"whatsapp:0{mid}")
        reuso_espaco = self._concluir(PATCHED, t2c, PONTE, f"  whatsapp:{mid} ")
        # Terceira verificação (TESTES_INFRA-N1): os três reusos acima são recusados também porque a mensagem cita o envio R1 de t1.
        # Aqui a mensagem cita o envio R1 da tarefa ALVO, e a primeira conclusão foi gravada em OUTRA tarefa por fonte isenta (evento
        # status_changed do painel-web com sessão, como o painel grava), com a referência em forma não canônica: a recusa só pode vir
        # do uso único pelo número. Controle: a mesma montagem sem uso anterior conclui. Forma não canônica sem uso anterior: 409.
        uso_unico = {}
        for nome, forma in (("zero_e_espacos", " whatsapp:0{n} "), ("espaco_depois_dos_dois_pontos", "whatsapp: {n}"), ("igual", "whatsapp:{n}")):
            t_alvo, t_outra = self._tarefa(), self._tarefa()
            n = self._resposta(t_alvo)
            with sqlite3.connect(TASKS) as c:
                _ins(c, "task_events", {"task_id": t_outra, "event_type": "status_changed", "old_status": "aguardando_valmont", "new_status": "concluida",
                                        "source": PAINEL, "source_ref": forma.format(n=n), "created_at": time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime())})
            uso_unico[nome] = self._concluir(PATCHED, t_alvo, PONTE, f"whatsapp:{n}")
        t_ctl = self._tarefa()
        controle = self._concluir(PATCHED, t_ctl, PONTE, f"whatsapp:{self._resposta(t_ctl)}")
        t_can = self._tarefa()
        nao_canonica = self._concluir(PATCHED, t_can, PONTE, f"whatsapp:0{self._resposta(t_can)}")
        with sqlite3.connect(TASKS) as c:
            _ins(c, "task_events", {"task_id": (t3 := self._tarefa()), "event_type": "status_changed", "old_status": "em_andamento",
                                    "new_status": "aguardando_valmont", "source": "openclaw-agent",
                                    "created_at": time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(time.time() + 3600))})
        antes_status = self._concluir(PATCHED, t3, PONTE, f"whatsapp:{self._resposta(t3)}")
        bom = (antigo["http"] == 409 and antes_vinculo["http"] == 409 and primeira["status_final"] == "concluida"
               and reuso["http"] == 409 and reuso_zero["http"] == 409 and reuso_espaco["http"] == 409 and antes_status["http"] == 409
               and all(r["http"] == 409 and r["status_final"] == "aguardando_valmont" for r in uso_unico.values())
               and controle["status_final"] == "concluida" and nao_canonica["http"] == 409)
        registrar("P11-3c", "whatsapp anterior à tarefa; anterior ao vínculo; reuso em 2a tarefa (igual, com zero à esquerda e com espaços); anterior à "
                  "última mudança de status (DR-1, DR-2); uso único isolado: mensagem que cita o envio da tarefa alvo, já usada por fonte isenta em "
                  "outra tarefa com referência não canônica (TESTES_INFRA-N1); controle sem uso anterior; referência não canônica sem uso anterior",
                  "409; 409; 1a conclui e os três reusos 409; 409; uso único 409 nas três formas; controle conclui; não canônica 409",
                  {"anterior_a_tarefa": antigo, "anterior_ao_vinculo": antes_vinculo, "primeira": primeira, "reuso": reuso, "reuso_zero_a_esquerda": reuso_zero,
                   "reuso_com_espacos": reuso_espaco, "anterior_a_mudanca_de_status": antes_status, "uso_unico_isolado": uso_unico,
                   "controle_sem_uso_anterior": controle, "referencia_nao_canonica": nao_canonica}, bom)
        self.assertTrue(bom, (antigo, antes_vinculo, primeira, reuso, reuso_zero, reuso_espaco, antes_status, uso_unico, controle, nao_canonica))

    def test_3d_vinculo_e_conteudo_da_prova(self):
        # Segunda verificação (DADOS_ROLLBACK-1, TESTES_INFRA-1): o vínculo pode ter sido gravado pela própria fonte declarada; a
        # mensagem precisa responder a um envio R1 DESTA tarefa e afirmar a conclusão; grupo não vale.
        chat = FORN + "@s.whatsapp.net"
        agora_utc = lambda delta_s=0: time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(time.time() + delta_s))
        casos = {}
        # vínculo gravado DEPOIS da criação da tarefa (pela API sem autenticação) e mensagem nova do contato, sem citação
        t_v = self._tarefa(criada=agora_utc(-600), vinculo=agora_utc(-300))
        casos["vinculo_posterior_e_mensagem_sem_citacao"] = self._concluir(PATCHED, t_v, PONTE, f"whatsapp:{self._wa(chat)}")
        # vínculo de grupo e mensagem de um membro, mesmo citando um envio R1 da tarefa no grupo
        grupo = "120363000000000001@g.us"
        t_g = self._tarefa(contato=False)
        with sqlite3.connect(TASKS) as c:
            _ins(c, "task_context_refs", {"task_id": t_g, "ref_type": "whatsapp_group", "ref_value": grupo, "created_at": "2026-12-11 22:00:00"})
            _ins(c, "task_context_refs", {"task_id": t_g, "ref_type": "whatsapp", "ref_value": grupo, "created_at": "2026-12-11 22:00:00"})
        casos["grupo"] = self._concluir(PATCHED, t_g, PONTE, f"whatsapp:{self._resposta(t_g, chat=grupo)}")
        # texto que não prova conclusão, citando um envio R1 da tarefa
        t_i = self._tarefa()
        casos["texto_irrelevante"] = self._concluir(PATCHED, t_i, PONTE, f"whatsapp:{self._resposta(t_i, texto='Ainda não recebi o pagamento')}")
        t_q = self._tarefa()
        casos["pergunta"] = self._concluir(PATCHED, t_q, PONTE, f"whatsapp:{self._resposta(t_q, texto='Entregue?')}")
        # Terceira verificação (TESTES_INFRA-1, DADOS_ROLLBACK-1): reconhecimento, promessa e negação abreviada não afirmam a conclusão
        for nome, texto in (("recebido_vou_verificar", "Recebido, vou verificar e te retorno"), ("pago_amanha", "Pago amanhã"),
                            ("tudo_certo_amanha_entrego", "Tudo certo, amanhã eu entrego"), ("n_recebi", "N recebi o pagamento"),
                            ("n_til_chegou", "ñ chegou"), ("nunca_chegou", "Nunca chegou")):
            t_n = self._tarefa()
            casos["texto_" + nome] = self._concluir(PATCHED, t_n, PONTE, f"whatsapp:{self._resposta(t_n, texto=texto)}")
        # cita um envio R1 de OUTRA tarefa
        t_a, t_b = self._tarefa(), self._tarefa()
        casos["cita_envio_de_outra_tarefa"] = self._concluir(PATCHED, t_b, PONTE, f"whatsapp:{self._wa(chat, cita=self._envio_r1(t_a, chat))}")
        # cita um envio R1 desta tarefa e afirma a conclusão: conclui
        t_ok = self._tarefa()
        casos["cita_envio_desta_tarefa_e_afirma"] = self._concluir(PATCHED, t_ok, PONTE, f"whatsapp:{self._resposta(t_ok)}")
        bom = all(casos[k]["http"] == 409 and casos[k]["status_final"] == "aguardando_valmont" for k in casos if k != "cita_envio_desta_tarefa_e_afirma") \
            and casos["cita_envio_desta_tarefa_e_afirma"]["status_final"] == "concluida"
        registrar("P11-3d", "vínculo posterior + mensagem sem citação; grupo; texto irrelevante; pergunta; reconhecimento, promessa e negação "
                  "abreviada (terceira verificação); citação de envio de outra tarefa; citação de envio desta tarefa com afirmação",
                  "409 em todos, menos o último, que conclui", casos, bom)
        self.assertTrue(bom, casos)

    def test_4_anexo_alheio_ou_corrompido_recusa(self):
        t1, t2 = self._tarefa(), self._tarefa()
        alheio = self._anexo(t1)
        r1 = self._concluir(PATCHED, t2, PONTE, f"attachment:{alheio}")
        t3 = self._tarefa()
        r2 = self._concluir(PATCHED, t3, PONTE, f"attachment:{self._anexo(t3, corromper=True)}")
        bom = r1["http"] == r2["http"] == 409 and r1["status_final"] == r2["status_final"] == "aguardando_valmont"
        # Segunda verificação (TESTES_INFRA-5): desde o DR-1 nenhum attachment vale para fonte declarada; a recusa vem do formato da
        # referência, não das conferências de tarefa e sha (que só valiam quando o anexo era aceito). Fica como redundância do P11-3.
        registrar("P11-4", "anexo de outra tarefa; anexo com sha divergente (fonte declarada)", "409 nos dois, pelo formato: attachment nunca prova "
                  "conclusão de fonte declarada (mesma regra do P11-3)", {"alheio": r1, "corrompido": r2}, bom)
        self.assertTrue(bom, (r1, r2))

    def test_5_whatsapp(self):
        t1 = self._tarefa()
        ok = self._concluir(PATCHED, t1, PONTE, f"whatsapp:{self._resposta(t1)}")
        t2 = self._tarefa()
        outro = self._concluir(PATCHED, t2, PONTE, f"whatsapp:{self._resposta(t2, chat='5534993334444@s.whatsapp.net')}")
        t3 = self._tarefa()
        saida = self._concluir(PATCHED, t3, PONTE, f"whatsapp:{self._resposta(t3, direcao='outbound')}")
        bom = ok["status_final"] == "concluida" and outro["http"] == 409 and saida["http"] == 409
        registrar("P11-5", "whatsapp recebido (agora) do contato da tarefa, citando envio R1 da tarefa; de outro contato; mensagem enviada", "conclui; 409; 409",
                  {"contato_da_tarefa": ok, "outro_contato": outro, "mensagem_enviada": saida}, bom)
        self.assertTrue(bom, (ok, outro, saida))

    def test_6_painel_com_e_sem_sessao(self):
        r_sessao = self._concluir(PATCHED, self._tarefa(), PAINEL, req=Req("valida"))
        r_invalida = self._concluir(PATCHED, self._tarefa(), PAINEL, req=Req("forjada"))
        r_sem_req = self._concluir(PATCHED, self._tarefa(), PAINEL)
        bom = r_sessao["status_final"] == "concluida" and r_invalida["http"] == 409 and r_sem_req["http"] == 409
        registrar("P11-6", "painel-web com sessão; com cookie inválido; sem requisição (processo local)", "conclui; 409; 409",
                  {"com_sessao": r_sessao, "cookie_invalido": r_invalida, "sem_requisicao": r_sem_req}, bom)
        self.assertTrue(bom, (r_sessao, r_invalida, r_sem_req))

    def test_7_outras_fontes_inalteradas(self):
        r = {}
        for fonte in ("openclaw-agent", "isis-control-reevaluation-leve", "painel-web-chat-unificado:x"):
            r[fonte] = (self._concluir(ORIGINAL, self._tarefa(), fonte), self._concluir(PATCHED, self._tarefa(), fonte))
        bom = all(a["status_final"] == b["status_final"] and a["http"] == b["http"] for a, b in r.values())
        registrar("P11-7", "fontes não declaradas, original x patch", "mesmo resultado", r, bom)
        self.assertTrue(bom, r)

    def test_8_fastapi_injeta_request(self):
        from fastapi.dependencies.utils import get_dependant
        dep = get_dependant(path="/tasks/{task_id}/status", call=PATCHED.update_status)
        obs = {"request_param_name": dep.request_param_name, "query_params": [p.name for p in dep.query_params]}
        bom = dep.request_param_name == "request" and "request" not in obs["query_params"]
        registrar("P11-8", "assinatura com request: Request = None", "FastAPI injeta o Request (não vira parâmetro de consulta)", obs, bom)
        self.assertTrue(bom, obs)

    def test_9_idempotencia_e_reversao(self):
        d = _app("p11-rev", False)
        run = lambda *e: json.loads(subprocess.run([sys.executable, str(AEV1 / "patches/p11_conclusao_fonte_declarada.py"), "--dir", str(d), *e],
                                                   capture_output=True, text=True).stdout)
        seq = [run()["estado"], run()["estado"]]
        rv = run("--reverter")
        obs = {"aplicar_reaplicar": seq, "reverter": rv.get("estado"), "confere_original": rv.get("confere_original")}
        bom = seq == ["aplicado", "ja_aplicado"] and rv.get("confere_original") is True
        registrar("P11-9", "aplicar, reaplicar, reverter", "idempotente; volta ao sha original", obs, bom)
        self.assertTrue(bom, obs)


if __name__ == "__main__":
    unittest.main(verbosity=2)
