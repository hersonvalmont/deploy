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

    def _wa(self, chat, direcao="inbound", ts_ms=None):
        # Revisão da rodada 3 (DR-1): por padrão a mensagem é de AGORA (posterior à criação da tarefa e ao vínculo do contato).
        # A versão anterior usava 1765500000000 (dez/2025), anterior à tarefa, e o teste aceitava essa mensagem como prova.
        with sqlite3.connect(COL) as c:
            return _ins(c, "messages", {"ts_ms": int(time.time() * 1000) if ts_ms is None else ts_ms, "direction": direcao, "chat_jid": chat,
                                        "message_id": "P11" + os.urandom(4).hex(),
                                        "content": "Entregue, obrigado", "source": "messages.upsert:notify", "dedupe_key": os.urandom(8).hex(),
                                        "raw_json": "{}", "observed_at": "", "created_at": ""})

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
            r = self._concluir(PATCHED, tid, PONTE, f"whatsapp:{self._wa(FORN + '@s.whatsapp.net')}")
        finally:
            po.block_close = orig
        r["fonte_nos_portoes"] = visto
        bom = r["status_final"] == "concluida" and visto == [PONTE + ":declarada"]
        registrar("P11-3b", "patch, ponte, whatsapp recente do contato da tarefa", "conclui; portões rodam com a fonte marcada como declarada", r, bom)
        self.assertTrue(bom, r)

    def test_3c_whatsapp_antigo_reusado_ou_anterior_ao_vinculo(self):
        chat = FORN + "@s.whatsapp.net"
        t_antigo = self._tarefa()
        antigo = self._concluir(PATCHED, t_antigo, PONTE, f"whatsapp:{self._wa(chat, ts_ms=1765500000000)}")
        t_vinc = self._tarefa(vinculo=time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(time.time() + 3600)))
        antes_vinculo = self._concluir(PATCHED, t_vinc, PONTE, f"whatsapp:{self._wa(chat)}")
        mid = self._wa(chat)
        t1, t2 = self._tarefa(), self._tarefa()
        primeira = self._concluir(PATCHED, t1, PONTE, f"whatsapp:{mid}")
        reuso = self._concluir(PATCHED, t2, PONTE, f"whatsapp:{mid}")
        with sqlite3.connect(TASKS) as c:
            _ins(c, "task_events", {"task_id": (t3 := self._tarefa()), "event_type": "status_changed", "old_status": "em_andamento",
                                    "new_status": "aguardando_valmont", "source": "openclaw-agent",
                                    "created_at": time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(time.time() + 3600))})
        antes_status = self._concluir(PATCHED, t3, PONTE, f"whatsapp:{self._wa(chat)}")
        bom = (antigo["http"] == 409 and antes_vinculo["http"] == 409 and primeira["status_final"] == "concluida"
               and reuso["http"] == 409 and antes_status["http"] == 409)
        registrar("P11-3c", "whatsapp anterior à tarefa; anterior ao vínculo; reuso em 2a tarefa; anterior à última mudança de status (DR-1)",
                  "409; 409; 1a conclui e reuso 409; 409",
                  {"anterior_a_tarefa": antigo, "anterior_ao_vinculo": antes_vinculo, "primeira": primeira, "reuso": reuso,
                   "anterior_a_mudanca_de_status": antes_status}, bom)
        self.assertTrue(bom, (antigo, antes_vinculo, primeira, reuso, antes_status))

    def test_4_anexo_alheio_ou_corrompido_recusa(self):
        t1, t2 = self._tarefa(), self._tarefa()
        alheio = self._anexo(t1)
        r1 = self._concluir(PATCHED, t2, PONTE, f"attachment:{alheio}")
        t3 = self._tarefa()
        r2 = self._concluir(PATCHED, t3, PONTE, f"attachment:{self._anexo(t3, corromper=True)}")
        bom = r1["http"] == r2["http"] == 409 and r1["status_final"] == r2["status_final"] == "aguardando_valmont"
        registrar("P11-4", "anexo de outra tarefa; anexo com sha divergente", "409 nos dois", {"alheio": r1, "corrompido": r2}, bom)
        self.assertTrue(bom, (r1, r2))

    def test_5_whatsapp(self):
        t1 = self._tarefa()
        ok = self._concluir(PATCHED, t1, PONTE, f"whatsapp:{self._wa(FORN + '@s.whatsapp.net')}")
        t2 = self._tarefa()
        outro = self._concluir(PATCHED, t2, PONTE, f"whatsapp:{self._wa('5534993334444@s.whatsapp.net')}")
        t3 = self._tarefa()
        saida = self._concluir(PATCHED, t3, PONTE, f"whatsapp:{self._wa(FORN + '@s.whatsapp.net', 'outbound')}")
        bom = ok["status_final"] == "concluida" and outro["http"] == 409 and saida["http"] == 409
        registrar("P11-5", "whatsapp recebido (agora) do contato da tarefa; de outro contato; mensagem enviada", "conclui; 409; 409",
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
