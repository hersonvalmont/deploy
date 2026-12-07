"""Regressão do patch do Supervisor Anti-Limbo (#2449). Executa o supervisor REAL (cópia) em ambiente isolado:
workspace temporário, banco de tarefas sintético, governor em arquivo temporário e `openclaw` falso. Nunca toca produção.

  SUPERVISOR_PATH=/caminho/isis_control_executive_supervisor.py [EXPECT=patched|original] python3 test_supervisor_fix.py
EXPECT=original documenta o comportamento defeituoso (evidência 'antes'); EXPECT=patched exige o comportamento correto.
"""
import importlib.util, json, os, sqlite3, stat, sys, tempfile, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

SUP = os.environ.get("SUPERVISOR_PATH")
EXPECT = os.environ.get("EXPECT", "patched")
N_ITEMS = 20

# TRAVA (incidentes de 06/12 e 07/12): um supervisor SEM o override ISIS_GOVERNOR_DB grava no governor de PRODUÇÃO.
# Para a evidência "antes" use a cópia com harness (apenas o override), nunca o arquivo original.
if SUP and os.path.exists(SUP) and "ISIS_GOVERNOR_DB" not in Path(SUP).read_text(encoding="utf-8"):
    raise SystemExit("RECUSADO: o supervisor informado não tem ISIS_GOVERNOR_DB e escreveria no governor de produção. "
                     "Use staging/supervisor_original_harness.py (original + só o override).")


def make_env(fake_oc_exit, fake_out='{"ok":true,"status":"sent","messageId":"m1"}', sleep=0, private=False):
    d = Path(tempfile.mkdtemp())
    (d / "ws/state").mkdir(parents=True)
    db = d / "tasks.sqlite3"
    c = sqlite3.connect(db)
    c.execute("""create table tasks(id integer primary key, title text, description text, area text, project text, status text, priority text,
                 owner text, waiting_for text, waiting_reason text, next_action text, context_summary text, due_at text, created_at text,
                 updated_at text, completed_at text, hidden_at text, contact_tag text, today_for_valmont text, valmont_action_type text)""")
    old = (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%d %H:%M:%S")
    for i in range(2 if private else 1, N_ITEMS + 1):  # com private=True a tarefa privada ocupa o id 1 (primeira do digest)
        c.execute("insert into tasks(id,title,status,priority,owner,next_action,created_at,updated_at) values(?,?,?,?,?,?,?,?)",
                  (i, f"Tarefa parada {i}", "em_acompanhamento", "alta", "Isis", "fazer algo", old, old))
    if private:
        c.execute("insert into tasks(id,title,status,priority,owner,next_action,created_at,updated_at,waiting_reason) values(?,?,?,?,?,?,?,?,?)",
                  (1, "SEGREDO-ZEBRA ligar para Ivaneide", "em_acompanhamento", "alta", "Isis", "ligar para Ivaneide", old, old, "Assunto privado: não comunicar"))
    c.commit(); c.close()
    oc = d / "fake_openclaw.sh"
    oc.write_text(f"#!/bin/sh\necho \"$@\" >> {d}/sent.log\nsleep {sleep}\necho '{fake_out}'\nexit {fake_oc_exit}\n"); oc.chmod(oc.stat().st_mode | stat.S_IEXEC)
    env = {"OPENCLAW_STATE_DIR": str(d), "OPENCLAW_WORKSPACE": str(d / "ws"), "ISIS_TASK_DB": str(db), "ISIS_WA_CONTEXT_DB": str(d / "none.sqlite3"),
           "ISIS_GOVERNOR_DB": str(d / "gov.sqlite3"), "OPENCLAW_BIN": str(oc), "ISIS_SUPERVISOR_TELEGRAM_TARGET": "000000"}
    return d, env


def load(env):
    os.environ.update(env)
    spec = importlib.util.spec_from_file_location("sup_" + str(abs(hash(env["ISIS_TASK_DB"]))), SUP)
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    if hasattr(m, "_in_quiet_hours"):  # V2: relógio fixo em horário comercial (12h BRT) para os testes não dependerem da hora real
        m.utcnow = lambda: datetime(2026, 12, 7, 15, 0, tzinfo=timezone.utc)
    return m


def run_once(m, **kw):
    import io, contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        m.run(**kw)
    return json.loads(buf.getvalue())


def counts(m):
    c = sqlite3.connect(m.SUP_DB)
    n_alerted = c.execute("select count(*) from task_watch where alert_count>0").fetchone()[0]
    total = c.execute("select count(*) from task_watch").fetchone()[0]
    c.close()
    return n_alerted, total


def gov_rows(env):
    p = env["ISIS_GOVERNOR_DB"]
    if not os.path.exists(p):
        return []
    c = sqlite3.connect(p)
    r = c.execute("select suppressed,reason from anti_limbo_delivery order by id").fetchall()
    c.close(); return r


def prefill_governor(env, n=4):
    c = sqlite3.connect(env["ISIS_GOVERNOR_DB"])
    c.execute("""create table if not exists anti_limbo_delivery(id integer primary key, sent_at text not null, fingerprint text not null,
                 suppressed integer not null default 0, reason text, preview text)""")
    now = datetime.now(timezone.utc)
    for k in range(n):
        c.execute("insert into anti_limbo_delivery(sent_at,fingerprint,suppressed,reason,preview) values(?,?,?,?,?)",
                  ((now - timedelta(hours=7 + k)).isoformat(), f"old{k}", 0, "delivered", "x"))
    c.commit(); c.close()


@unittest.skipUnless(SUP and os.path.exists(SUP), "defina SUPERVISOR_PATH")
class SupervisorGovernor(unittest.TestCase):
    def test_supressao_pelo_governor_nao_conta_como_alerta(self):
        d, env = make_env(0); prefill_governor(env, 4)          # teto de 4/24h já consumido: o governor vai suprimir
        m = load(env)
        r = run_once(m)
        alerted, total = counts(m)
        self.assertEqual(total, N_ITEMS)
        if EXPECT == "patched":
            self.assertEqual(r["alerts_sent"], 0, r)
            self.assertEqual(alerted, 0)                          # nenhum item marcado como alertado
            self.assertFalse(r["notification"]["delivered"])
            self.assertFalse((d / "sent.log").exists())           # nada saiu
        else:  # defeito original, documentado: supressão contada como alerta enviado para TODOS os itens
            self.assertEqual(r["alerts_sent"], 1, r)
            self.assertEqual(alerted, N_ITEMS)

    def test_so_o_que_foi_exibido_e_marcado(self):
        d, env = make_env(0)                                       # envio real (fake) bem-sucedido
        m = load(env)
        r = run_once(m)
        alerted, total = counts(m)
        self.assertEqual(r["alerts_sent"], 1, r)
        if EXPECT == "patched":
            self.assertEqual(alerted, 12)                          # só os 12 do digest
            self.assertEqual(r["alert_items"], N_ITEMS)
            r2 = run_once(m)                                       # 2ª passada: os 8 restantes seguem devidos (o governor pode suprimir, mas não perde)
            self.assertEqual(r2["alert_items"], N_ITEMS - 12)
            c = sqlite3.connect(m.SUP_DB)
            due_left = c.execute("select count(*) from task_watch where alert_count=0").fetchone()[0]
            c.close(); self.assertEqual(due_left, N_ITEMS - 12)
        else:
            self.assertEqual(alerted, N_ITEMS)                     # defeito: 20 marcados, 8 nunca vistos

    def test_falha_de_envio_nao_vira_entrega_nem_consome_teto(self):
        d, env = make_env(1)                                       # openclaw falso sai com erro
        m = load(env)
        r = run_once(m)
        alerted, _ = counts(m)
        rows = gov_rows(env)
        if EXPECT == "patched":
            self.assertEqual(r["alerts_sent"], 0, r)
            self.assertEqual(alerted, 0)
            self.assertEqual(rows, [(1, "send_failed")])           # registrada, mas NÃO como entrega
        else:
            self.assertEqual(rows, [(0, "delivered")])             # defeito: falha gravada como entregue (consome teto e intervalo de 6h)

    def test_no_notify_nao_envia(self):
        d, env = make_env(0)
        m = load(env)
        r = run_once(m, notify=False)
        self.assertEqual(r["alerts_sent"], 0); self.assertIsNone(r["notification"])
        self.assertFalse((d / "sent.log").exists())


@unittest.skipUnless(SUP and os.path.exists(SUP) and os.environ.get("SUPERVISOR_V2") == "1", "V2: defina SUPERVISOR_V2=1")
class SupervisorV2(unittest.TestCase):
    def test_tarefa_privada_e_mascarada_no_digest(self):
        d, env = make_env(0, private=True); m = load(env)
        run_once(m)
        sent = (d / "sent.log").read_text()
        self.assertNotIn("ZEBRA", sent); self.assertNotIn("Ivaneide", sent); self.assertIn("Tarefa privada", sent)
        self.assertNotIn("ZEBRA", m.ATT_MD.read_text())

    def test_silencio_vale_no_despacho_mesmo_com_force(self):
        d, env = make_env(0); m = load(env)
        m.utcnow = lambda: datetime(2026, 12, 7, 2, 0, tzinfo=timezone.utc)      # 23h BRT
        r = run_once(m, force=True)
        self.assertEqual(r["alerts_sent"], 0); self.assertEqual(r["notification"]["details"], "horario_de_silencio")
        self.assertFalse((d / "sent.log").exists()); self.assertEqual(counts(m)[0], 0)

    def test_sem_confirmacao_json_nao_marca_alertado(self):
        d, env = make_env(0, fake_out="ok"); m = load(env)
        r = run_once(m)
        self.assertEqual(r["alerts_sent"], 0); self.assertFalse(r["notification"]["delivered"]); self.assertEqual(counts(m)[0], 0)
        self.assertEqual(gov_rows(env), [(0, "unconfirmed")])    # rc=0 pode ter saído: conta no teto (fail-closed), mas NUNCA como delivered

    def test_veredito_conservador_casos_da_auditoria(self):
        d, env = make_env(0); m = load(env)
        V = m._delivery_verdict
        J = __import__("json").dumps
        S = {"status": "sent"}
        REAL = {"action": "send", "channel": "telegram", "dryRun": False, "handledBy": "plugin", "messageId": "55443", "payload": {"ok": True, "messageId": "55443", "chatId": "alvo-x", "receipt": {}}}
        casos = [(0, J({"ok": False, "id": "job-123"}), "UNCONFIRMED"), (0, J({"success": False, "messageId": "55", **S}), "UNCONFIRMED"),
                 (0, J({"ok": True, "status": "queued", "messageId": "55"}), "UNCONFIRMED"), (0, J({"ok": True, "status": "failed", "messageId": "55"}), "UNCONFIRMED"),
                 (0, J({"ok": True, **S}), "UNCONFIRMED"), (0, J({"id": "job-123"}), "UNCONFIRMED"), (0, J([{"ok": True, "messageId": "1", **S}]), "UNCONFIRMED"),
                 (0, J({"ok": True, "messageId": "55", "error": "x", **S}), "UNCONFIRMED"), (0, "ok", "UNCONFIRMED"), (1, J({"ok": True, "messageId": "55", **S}), "FAILED"),
                 (0, J({"ok": True, "messageId": "55", **S}), "CONFIRMED"), (0, J({"ok": True, "result": {"messageId": 77, "status": "sent"}}), "CONFIRMED"),
                 # salvaguarda 2 (auditoria final): recibo estrito
                 (0, J({"ok": True, "messageId": True, **S}), "UNCONFIRMED"),                 # booleano não é messageId
                 (0, J({"ok": True, "messageId": False, **S}), "UNCONFIRMED"),
                 (0, J({"ok": True, "messageId": 0, **S}), "UNCONFIRMED"),
                 (0, J({"ok": True, "messageId": "true", **S}), "UNCONFIRMED"),
                 (0, J({"ok": True, "messageId": "55"}), "UNCONFIRMED"),                      # sem status explícito
                 (0, J({"ok": True, "messageId": "55", "status": "accepted"}), "UNCONFIRMED"),  # status não reconhecido
                 (0, J({"ok": True, "messageId": "55", "status": ""}), "UNCONFIRMED"),
                 (0, J({"ok": True, "messageId": "55", "status": "sent", "target": "outro"}), "UNCONFIRMED"),   # destino divergente
                 (0, J({"ok": True, "result": {"messageId": "5", "status": "sent", "chatId": "outro"}}), "UNCONFIRMED"),
                 (0, J({"ok": True, "status": "sent", "result": {"messageId": "5"}}), "CONFIRMED"),
                 (0, J({"ok": True, "messageId": "55", "status": "sent", "target": "alvo-x"}), "CONFIRMED"),
                 (0, J({"ok": True, "messageId": "55", "status": "sent", "target": 123}), "UNCONFIRMED"),
                 # formato REAL capturado do openclaw (V2.4)
                 (0, J(REAL), "CONFIRMED"),
                 (0, J({**REAL, "dryRun": True}), "UNCONFIRMED"), (0, J({**REAL, "action": "edit"}), "UNCONFIRMED"),
                 (0, J({**REAL, "payload": {**REAL["payload"], "ok": False}}), "UNCONFIRMED"),
                 (0, J({**REAL, "payload": {**REAL["payload"], "messageId": True}}), "UNCONFIRMED"),
                 (0, J({**REAL, "payload": {**REAL["payload"], "messageId": ""}}), "UNCONFIRMED"),
                 (0, J({**REAL, "messageId": "999"}), "UNCONFIRMED"),                               # ids divergentes entre níveis
                 (0, J({**REAL, "payload": {**REAL["payload"], "chatId": "outro"}}), "UNCONFIRMED"),  # destino divergente
                 (0, J({**REAL, "payload": {k: v for k, v in REAL["payload"].items() if k != "chatId"}}), "UNCONFIRMED"),
                 (0, J({**REAL, "error": "x"}), "UNCONFIRMED"), (1, J(REAL), "FAILED"),
                 # V2.5 (parecer final do GPT): ambos os ids válidos e iguais; indicadores contraditórios de falha/pendência em QUALQUER nível
                 (0, J({k: v for k, v in REAL.items() if k != "messageId"}), "UNCONFIRMED"),          # sem messageId no topo
                 (0, J({**REAL, "messageId": True}), "UNCONFIRMED"), (0, J({**REAL, "messageId": ""}), "UNCONFIRMED"),
                 (0, J({**REAL, "ok": False}), "UNCONFIRMED"), (0, J({**REAL, "success": False}), "UNCONFIRMED"),
                 (0, J({**REAL, "status": "failed"}), "UNCONFIRMED"), (0, J({**REAL, "status": "queued"}), "UNCONFIRMED"),
                 (0, J({**REAL, "errors": ["x"]}), "UNCONFIRMED"), (0, J({**REAL, "pending": True}), "UNCONFIRMED"),
                 (0, J({**REAL, "delivered": False}), "UNCONFIRMED"),
                 (0, J({**REAL, "status": "sent"}), "CONFIRMED"),                                        # indicador coerente é aceito
                 (0, J({**REAL, "payload": {**REAL["payload"], "status": "queued"}}), "UNCONFIRMED"),
                 (0, J({**REAL, "payload": {**REAL["payload"], "status": "failed"}}), "UNCONFIRMED"),
                 (0, J({**REAL, "payload": {**REAL["payload"], "errors": ["boom"]}}), "UNCONFIRMED"),
                 (0, J({**REAL, "payload": {**REAL["payload"], "error": "boom"}}), "UNCONFIRMED"),
                 (0, J({**REAL, "payload": {**REAL["payload"], "queued": True}}), "UNCONFIRMED"),
                 (0, J({**REAL, "payload": {**REAL["payload"], "receipt": {"error": "x"}}}), "UNCONFIRMED"),
                 (0, J({**REAL, "payload": {**REAL["payload"], "receipt": {"status": "pending"}}}), "UNCONFIRMED"),
                 (0, J({**REAL, "payload": {**REAL["payload"], "success": False}}), "UNCONFIRMED"),
                 (0, J({**REAL, "payload": {k: v for k, v in REAL["payload"].items() if k != "messageId"}}), "UNCONFIRMED"),
                 (0, J({**REAL, "payload": {**REAL["payload"], "messageId": 55443}}), "CONFIRMED"),      # mesmo valor, tipo diferente (id numérico): igual
                 (0, J({**REAL, "payload": {**REAL["payload"], "messageId": "55444"}}), "UNCONFIRMED"),
                 ]
        for rc, out, esperado in casos:
            self.assertEqual(V(rc, out, "alvo-x"), esperado, (rc, out))
        self.assertEqual(V(0, J(REAL)), "UNCONFIRMED")                                  # sem destino conhecido não confirma

    def test_governor_nao_grava_unconfirmed_como_delivered(self):
        d, env = make_env(0, fake_out="ok"); m = load(env)
        m.SUP_DIR.mkdir(parents=True, exist_ok=True)
        m.send_telegram("texto qualquer do teste")
        self.assertEqual(gov_rows(env), [(0, "unconfirmed")])

    def test_governor_nao_grava_recibo_booleano_como_delivered(self):
        for out in ('{"ok":true,"messageId":true,"status":"sent"}', '{"ok":true,"messageId":"9"}', '{"ok":true,"messageId":"9","status":"sent","target":"outro"}'):
            d, env = make_env(0, fake_out=out); m = load(env)
            m.SUP_DIR.mkdir(parents=True, exist_ok=True)
            m.send_telegram("texto qualquer do teste")
            self.assertEqual(gov_rows(env), [(0, "unconfirmed")], out)

    def test_retorno_bruto_do_openclaw_fica_registrado(self):
        d, env = make_env(0, fake_out='{"ok":true,"status":"sent","messageId":"m7"}'); m = load(env)
        m.SUP_DIR.mkdir(parents=True, exist_ok=True)
        m.send_telegram("texto qualquer do teste")
        lg = m.SUP_DIR / "openclaw_receipts.log"
        self.assertTrue(lg.exists()); self.assertEqual(stat.S_IMODE(lg.stat().st_mode), 0o600)
        rec = json.loads(lg.read_text().splitlines()[-1]); self.assertEqual(rec["rc"], 0); self.assertIn("m7", rec["stdout"])

    def test_formato_real_do_openclaw_vira_delivered_so_com_destino_certo(self):
        ok = '{"action":"send","channel":"telegram","dryRun":false,"handledBy":"plugin","messageId":"55443","payload":{"ok":true,"messageId":"55443","chatId":"000000","receipt":{}}}'
        d, env = make_env(0, fake_out=ok); m = load(env); m.SUP_DIR.mkdir(parents=True, exist_ok=True)
        m.send_telegram("texto qualquer do teste"); self.assertEqual(gov_rows(env), [(0, "delivered")])
        d, env = make_env(0, fake_out=ok.replace('"chatId":"000000"', '"chatId":"999"')); m = load(env); m.SUP_DIR.mkdir(parents=True, exist_ok=True)
        m.send_telegram("texto qualquer do teste"); self.assertEqual(gov_rows(env), [(0, "unconfirmed")])

    def test_corrida_no_governor_so_um_envio(self):
        import threading
        d, env = make_env(0, sleep=1); m = load(env)
        m.SUP_DIR.mkdir(parents=True, exist_ok=True)
        res = []
        ths = [threading.Thread(target=lambda i=i: res.append(m.send_telegram(f"digest {i} com texto distinto"))) for i in range(4)]
        [t.start() for t in ths]; [t.join() for t in ths]
        self.assertEqual(len((d / "sent.log").read_text().strip().splitlines()), 1)
        self.assertEqual(sum(1 for r in res if isinstance(r, dict) and r.get("suppressed")), 3)
        self.assertEqual(sorted(r[0] for r in gov_rows(env)), [0, 1, 1, 1])


if __name__ == "__main__":
    unittest.main(verbosity=2)
