"""Piloto mínimo (#2449): dry-run por padrão, envio só com trava tripla, um canal, veredito real. Supervisor FALSO e bancos temporários."""
import os, sqlite3, sys, tempfile, textwrap, unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import isis_commitment_control as cc  # noqa: E402
import isis_commitment_pilot as pilot  # noqa: E402

DAY = datetime(2026, 12, 7, 13, 0, tzinfo=timezone.utc)      # 10h BRT
NIGHT = datetime(2026, 12, 7, 2, 0, tzinfo=timezone.utc)     # 23h BRT

FAKE_SUP = textwrap.dedent('''
    CALLS = []
    MODE = {"r": "ok"}
    def _delivery_verdict(rc, out): return "CONFIRMED"
    def _normalize_send_result(res):
        if isinstance(res, dict): return bool(res.get("success")), "-", str(res.get("reason") or ""), bool(res.get("success")) and not res.get("suppressed")
        ok, t, d = res
        return bool(ok), t, d, bool(ok) and str(d).startswith("CONFIRMED")
    def send_telegram(text):
        CALLS.append(text)
        r = MODE["r"]
        if r == "ok": return (True, "t", "CONFIRMED {}")
        if r == "unconf": return (True, "t", "UNCONFIRMED x")
        if r == "supp": return {"success": True, "suppressed": True, "reason": "minimum_interval_6h"}
        return (False, "t", "erro")
''')


def mk_tasks_db(path, n=3, private=False):
    c = sqlite3.connect(path)
    c.execute("""create table tasks(id integer primary key, title text, description text, status text, owner text, priority text, waiting_for text,
                 waiting_reason text, next_action text, context_summary text, due_at text, contact_tag text, completed_at text, hidden_at text)""")
    for i in range(n):
        c.execute("insert into tasks values(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (100 + i, f"Tarefa {i}", "", "aguardando_valmont", "Valmont", "alta", f"Valmont ligar para Pessoa{i} sobre assunto{i}", "", "", "",
                   "2026-12-01T10:00:00-03:00", f"Pessoa{i}", None, None))
    if private:
        c.execute("insert into tasks values(?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (200, "SEGREDO-ZEBRA ligar", "", "aguardando_valmont", "Valmont", "alta",
                  "Valmont ligar para Ivaneide", "Assunto privado: não comunicar", "", "", "2026-12-01T10:00:00-03:00", "Ivaneide", None, None))
    c.commit(); c.close()


class Piloto(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.db = str(self.d / "tasks.sqlite3"); self.led = str(self.d / "ledger.sqlite3"); self.sup = str(self.d / "sup.py")
        mk_tasks_db(self.db, private=True); Path(self.sup).write_text(FAKE_SUP)
        os.environ.pop("ISIS_PILOT_SEND", None)

    def sup_mod(self):
        return pilot.load_supervisor(self.sup)

    def test_dry_run_nao_grava_nem_envia(self):
        r = pilot.run(self.led, self.db, now=DAY, supervisor=self.sup)
        self.assertEqual(r["mode"], "dry-run"); self.assertGreater(r["novos"], 0)
        self.assertFalse(Path(self.led).exists())
        self.assertEqual(list(r["plano"]["canais"]), ["telegram_resumo"])           # um canal só
        self.assertLessEqual(len(r["plano"]["canais"]["telegram_resumo"]["itens"]), 5)
        self.assertNotIn("ZEBRA", r["plano"]["canais"]["telegram_resumo"]["texto"])
        self.assertNotIn("Ivaneide", r["plano"]["canais"]["telegram_resumo"]["texto"])

    def test_envio_exige_apply_variavel_e_supervisor_v2(self):
        self.assertFalse(pilot.run(self.led, self.db, send=True, apply=False, supervisor=self.sup, now=DAY)["ok"])
        self.assertFalse(pilot.run(self.led, self.db, send=True, apply=True, supervisor=self.sup, now=DAY)["ok"])   # sem ISIS_PILOT_SEND
        os.environ["ISIS_PILOT_SEND"] = "1"
        Path(self.sup).write_text("def send_telegram(t): raise SystemExit('nao deveria chamar')\ndef _normalize_send_result(r): return r\n")
        r = pilot.run(self.led, self.db, send=True, apply=True, supervisor=self.sup, now=DAY)
        self.assertFalse(r["ok"]); self.assertIn("V2", r["error"])

    def test_envio_entregue_registra_e_nao_repete(self):
        os.environ["ISIS_PILOT_SEND"] = "1"
        r = pilot.run(self.led, self.db, send=True, apply=True, supervisor=self.sup, now=DAY)
        self.assertEqual([x["outcome"] for x in r["despacho"]], ["delivered"])
        led = cc.Ledger(self.led)
        self.assertGreater(led.c.execute("select count(*) from events where kind='delivered'").fetchone()[0], 0)
        r2 = pilot.run(self.led, self.db, send=True, apply=True, supervisor=self.sup, now=DAY.replace(hour=14))
        self.assertEqual(r2["despacho"], [])                                           # mesmo dia: não repete

    def test_so_confirmado_conta_como_entrega(self):
        os.environ["ISIS_PILOT_SEND"] = "1"
        for mode, esperado in (("unconf", "failed"), ("supp", "suppressed"), ("fail", "failed")):
            led = str(self.d / f"l_{mode}.sqlite3")
            sup_path = str(self.d / f"sup_{mode}.py")      # arquivo distinto por modo (evita .pyc velho com mesmo tamanho/mtime)
            Path(sup_path).write_text(FAKE_SUP.replace('MODE = {"r": "ok"}', f'MODE = {{"r": "{mode}"}}'))
            r = pilot.run(led, self.db, send=True, apply=True, supervisor=sup_path, now=DAY)
            self.assertEqual(r["despacho"][0]["outcome"], esperado, mode)
            self.assertEqual(cc.Ledger(led).c.execute("select count(*) from events where kind='delivered'").fetchone()[0], 0)

    def test_silencio_noturno_nao_envia(self):
        os.environ["ISIS_PILOT_SEND"] = "1"
        r = pilot.run(self.led, self.db, send=True, apply=True, supervisor=self.sup, now=NIGHT)
        self.assertEqual(r["despacho"], [])


class Escopo(unittest.TestCase):
    def test_so_aguardando_valmont_e_nao_estacionada(self):
        base = dict(title="t", description="", status="aguardando_valmont", owner="Valmont", waiting_for="Valmont ligar para Rita", waiting_reason="",
                    next_action="", context_summary="", due_at=None, contact_tag="", completed_at=None, hidden_at=None)
        self.assertTrue(pilot.in_scope(dict(base, id=1)))
        self.assertFalse(pilot.in_scope(dict(base, id=2, status="em_acompanhamento")))
        self.assertFalse(pilot.in_scope(dict(base, id=3, waiting_for="Projeto em espera por decisão. Retomar exclusivamente quando Valmont solicitar")))
        led = cc.Ledger(":memory:")
        cc.sync_from_tasks(led, [dict(base, id=1), dict(base, id=2, status="em_acompanhamento", owner="Valmont")], DAY, scope=pilot.in_scope)
        self.assertEqual([r[0] for r in led.c.execute("select task_id from task_refs")], [1])


class PlanoComUmCanal(unittest.TestCase):
    def test_niveis_altos_caem_no_unico_canal(self):
        led = cc.Ledger(":memory:")
        cc.sync_from_tasks(led, [dict(id=1, title="t", description="", status="aguardando_valmont", owner="Valmont", priority="alta",
                                      waiting_for="Valmont pagar fatura de luz", waiting_reason="", next_action="", context_summary="",
                                      due_at="2026-11-01T10:00:00-03:00", contact_tag="", completed_at=None, hidden_at=None)], DAY)
        p = cc.plan(led, DAY, pilot.PILOT_POLICY)
        self.assertEqual(list(p["channels"]), ["telegram_resumo"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
