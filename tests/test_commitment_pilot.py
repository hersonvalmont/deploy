"""Piloto mínimo V1.2 (#2449): os 3 impeditivos da reauditoria de 06/12 23:06. Supervisor FALSO e bancos temporários; nada real."""
import os, sqlite3, sys, tempfile, textwrap, unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import isis_commitment_control as cc  # noqa: E402
import isis_commitment_pilot as pilot  # noqa: E402

DAY = datetime(2026, 12, 7, 13, 0, tzinfo=timezone.utc)      # 10h BRT
NIGHT = datetime(2026, 12, 7, 2, 0, tzinfo=timezone.utc)     # 23h BRT
TARGET = "chat-do-titular"

FAKE_SUP = textwrap.dedent('''
    import json
    def _log(t):
        with open(__file__ + ".calls", "a") as f: f.write(json.dumps(t) + "\\n")
    MODE = {"r": "ok", "target": "chat-do-titular", "disc": "chat-do-titular"}
    import os
    def discover_telegram_target():
        f = __file__ + ".disc"; n = (int(open(f).read()) if os.path.exists(f) else 0) + 1
        open(f, "w").write(str(n))
        return "outro-chat" if (MODE["r"] == "disc" and n > 1) else MODE["disc"]
    def _delivery_verdict(rc, out): return "CONFIRMED"
    def _normalize_send_result(res):
        if isinstance(res, dict): return bool(res.get("success")), "-", str(res.get("reason") or ""), bool(res.get("success")) and not res.get("suppressed")
        ok, t, d = res
        return bool(ok), t, d, bool(ok) and str(d).startswith("CONFIRMED")
    def send_telegram(text):
        _log(text)
        r, t = MODE["r"], MODE["target"]
        if r == "ok": return (True, t, "CONFIRMED {}")
        if r == "disc": return (True, discover_telegram_target(), "CONFIRMED {}")
        if r == "unconf": return (True, t, "UNCONFIRMED {}")
        if r == "failed": return (False, t, "FAILED rc=1")
        if r == "boom": raise TimeoutError("timeout")
        if r == "supp": return {"success": True, "suppressed": True, "reason": "minimum_interval_6h"}
''')

COLS = "id,title,description,status,owner,priority,waiting_for,waiting_reason,next_action,context_summary,due_at,contact_tag,completed_at,hidden_at"


def mk_db(path):
    c = sqlite3.connect(path)
    c.execute("create table tasks(id integer primary key, title text, description text, status text, owner text, priority text, waiting_for text,"
              " waiting_reason text, next_action text, context_summary text, due_at text, contact_tag text, completed_at text, hidden_at text)")
    for i in range(3):
        add(c, 100 + i, f"Tarefa {i}", wf=f"Valmont ligar para Pessoa{i} sobre assunto{i}", due=f"2026-11-{10+i}T10:00:00-03:00")
    c.commit(); c.close()


def add(c, id, title, status="aguardando_valmont", wf="", reason="", nxt="", ctx="", desc="", tag="", due="2026-11-20T10:00:00-03:00"):
    c.execute(f"insert into tasks({COLS}) values(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
              (id, title, desc, status, "Valmont", "alta", wf, reason, nxt, ctx, due, tag, None, None))


class Base(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.db = str(self.d / "tasks.sqlite3"); self.state = str(self.d / "state.sqlite3"); self.sup = str(self.d / f"sup_{id(self)}.py")
        mk_db(self.db); Path(self.sup).write_text(FAKE_SUP)
        os.environ["ISIS_PILOT_SEND"] = "1"; os.environ["ISIS_PILOT_TARGET"] = TARGET

    def tearDown(self):
        os.environ.pop("ISIS_PILOT_SEND", None); os.environ.pop("ISIS_PILOT_TARGET", None)

    def sql(self, q, *a):
        c = sqlite3.connect(self.db); c.execute(q, a); c.commit(); c.close()

    def previa(self, now=DAY):
        return pilot.run(self.db, self.state, now=now, supervisor=self.sup)

    def go(self, h, now=DAY, mode="ok", **kw):
        txt = FAKE_SUP.replace('"r": "ok"', f'"r": "{mode}"')
        for k, v in kw.items(): txt = txt.replace(f'"{k}": "chat-do-titular"', f'"{k}": "{v}"')
        p = str(self.d / f"sup_{mode}_{abs(hash((h, str(kw), str(now))))}.py"); Path(p).write_text(txt)
        self.last_sup = p
        return pilot.run(self.db, self.state, send=True, confirm=h, supervisor=p, now=now)

    def calls(self):
        f = Path(self.last_sup + ".calls")
        return [__import__("json").loads(l) for l in f.read_text().splitlines()] if f.exists() else []


class Imp1_EstadoAtual(Base):
    def test_previa_nao_grava_nem_envia(self):
        r = self.previa(); self.assertEqual(r["mode"], "previa"); self.assertFalse(Path(self.state).exists())
        self.assertLessEqual(len(r["ids"]), 5)

    def test_mudou_depois_da_previa_recusa_e_nao_substitui(self):
        h = self.previa()["hash"]
        self.sql("update tasks set status='aguardando_terceiro' where id=100")
        r = self.go(h); self.assertFalse(r["ok"]); self.assertIn("desatualizada", r["error"]); self.assertNotEqual(r["hash"], h)
        self.assertFalse(Path(self.state).exists())                      # nem reservou: nada enviado

    def test_cada_mudanca_de_estado_sai_do_resumo(self):
        for sql in ("update tasks set status='aguardando_terceiro' where id=100", "update tasks set hidden_at='2026-12-06' where id=100",
                    "update tasks set completed_at='2026-12-06' where id=100", "update tasks set status='concluida' where id=100",
                    "update tasks set status='cancelada' where id=100",
                    "update tasks set waiting_for='Projeto em espera por decisão. Retomar exclusivamente quando Valmont solicitar' where id=100"):
            self.setUp(); self.sql(sql)
            r = self.previa(); self.assertNotIn(100, r["ids"], sql); self.assertNotIn("#100 ", r["texto"], sql)

    def test_acao_e_prazo_refletem_o_estado_atual(self):
        self.assertIn("ligar para Pessoa0", self.previa()["texto"])
        self.sql("update tasks set waiting_for='Valmont pagar boleto do condomínio', due_at='2026-12-01T10:00:00-03:00' where id=100")
        t = self.previa()["texto"]
        self.assertIn("pagar boleto do condomínio", t); self.assertNotIn("Pessoa0", t); self.assertIn("venc. 01/12", t)

    def test_envio_usa_exatamente_a_previa_confirmada(self):
        p = self.previa(); r = self.go(p["hash"]); self.assertTrue(r["ok"], r); self.assertEqual(r["ids"], p["ids"])
        self.assertEqual(len(self.calls()), 1); self.assertTrue(self.calls()[0].endswith(p["texto"]))

    def test_sem_confirm_nao_envia(self):
        r = self.go(None); self.assertFalse(r["ok"]); self.assertEqual(self.calls(), [])


class Imp2_Sigilo(Base):
    MARK = "ZEBRAAZUL"

    def test_sigilo_em_qualquer_campo_exclui_a_tarefa_por_inteiro(self):
        c = sqlite3.connect(self.db)
        add(c, 300, f"{self.MARK} ligar", ctx="Assunto privado: não comunicar a família", wf="Valmont ligar para Ivaneide")
        add(c, 301, "Ligar para o banco", desc=f"{self.MARK} segredo de negócio sigiloso", wf="Valmont ligar para Rita")
        add(c, 302, "Visitar Ana", tag=f"{self.MARK} confidencial", wf="Valmont visitar Ana")
        add(c, 303, "Pagar fatura", reason="reservado ao titular, não divulgar", wf="Valmont pagar fatura")
        c.commit(); c.close()
        r = self.previa()
        for i in (300, 301, 302, 303): self.assertNotIn(i, r["ids"])
        self.assertEqual(r["excluidas_por_sigilo"], 4)
        blob = repr(r)
        for w in (self.MARK, "Ivaneide", "Rita", "banco", "Ana", "fatura", "família"): self.assertNotIn(w, blob)
        self.assertEqual(r["ids"], [100, 101, 102])                      # terceiros intactos

    def test_nada_sigiloso_em_envio_estado_ou_saida(self):
        c = sqlite3.connect(self.db); add(c, 300, f"{self.MARK} ligar", ctx="Assunto privado", wf="Valmont ligar para Ivaneide"); c.commit(); c.close()
        r = self.go(self.previa()["hash"]); self.assertTrue(r["ok"], r)
        self.assertNotIn(self.MARK, " ".join(self.calls()) + repr(r)); self.assertNotIn("Ivaneide", " ".join(self.calls()))
        dump = "".join(sqlite3.connect(self.state).iterdump()); self.assertNotIn(self.MARK, dump); self.assertNotIn("Ivaneide", dump)

    def test_tarefa_preexistente_que_vira_sigilosa_sai_antes_do_envio(self):
        h = self.previa()["hash"]
        self.sql("update tasks set context_summary='Assunto privado: não comunicar' where id=101")
        r = self.go(h); self.assertFalse(r["ok"]); self.assertNotIn(101, self.previa()["ids"]); self.assertEqual(self.calls(), [])


class Imp3_EntregaIncerta(Base):
    def test_so_confirmado_conta_e_incerto_trava_sem_reenvio(self):
        for modo in ("unconf", "failed", "boom"):
            self.setUp(); h = self.previa()["hash"]
            r = self.go(h, mode=modo); self.assertFalse(r["ok"], modo); self.assertEqual(r["status"], "uncertain", modo)
            self.assertEqual(len(self.calls()), 1, modo)                              # tentativa ÚNICA
            r2 = self.go(h, mode="ok", now=DAY.replace(hour=20)); self.assertFalse(r2["ok"]); self.assertIn("conciliação", r2["error"])
            self.assertEqual(len(self.calls()), 0, modo)                              # nenhum reenvio, mesmo depois
            st = sqlite3.connect(self.state).execute("select status from attempts").fetchall()
            self.assertEqual(st, [("uncertain",)], modo)                              # nunca 'confirmed'

    def test_conciliacao_manual_destrava(self):
        h = self.previa()["hash"]; self.go(h, mode="unconf")
        self.assertTrue(pilot.reconcile(self.state, 1, "nao-entregue" if False else "entregue")["ok"])
        self.assertFalse(pilot.reconcile(self.state, 1, "entregue")["ok"])           # só resolve uma vez
        # entregue manualmente conta no intervalo de 24h
        self.assertIn("intervalo", self.go(h, now=DAY.replace(hour=15))["error"])

    def test_nao_entregue_manual_permite_nova_tentativa_depois(self):
        h = self.previa()["hash"]; self.go(h, mode="failed"); pilot.reconcile(self.state, 1, "nao-entregue")
        r = self.go(h, mode="ok", now=DAY.replace(hour=15)); self.assertTrue(r["ok"], r)

    def test_confirmado_respeita_intervalo_e_teto(self):
        h = self.previa()["hash"]; self.assertTrue(self.go(h)["ok"])
        r = self.go(h, now=DAY.replace(hour=15)); self.assertFalse(r["ok"]); self.assertIn("intervalo", r["error"])
        self.assertTrue(self.go(h, now=DAY.replace(hour=20))["ok"])                    # 7h depois: permitido (2/24h); a 3ª no mesmo dia, não
        self.assertIn("teto", self.go(h, now=DAY.replace(hour=23))["error"])

    def test_supressao_do_governor_nao_trava_nem_conta(self):
        h = self.previa()["hash"]; r = self.go(h, mode="supp"); self.assertEqual(r["status"], "suppressed")
        self.assertEqual(sqlite3.connect(self.state).execute("select status from attempts").fetchall(), [("suppressed",)])
        self.assertTrue(self.go(h, mode="ok", now=DAY.replace(hour=15))["ok"])

    def test_destino_do_titular_verificado(self):
        h = self.previa()["hash"]
        r = self.go(h, disc="outro-chat"); self.assertFalse(r["ok"]); self.assertEqual(self.calls(), [])
        r = self.go(h, target="outro-chat"); self.assertEqual(r["status"], "uncertain")      # retornou destino diferente: não confirma
        del os.environ["ISIS_PILOT_TARGET"]; self.assertFalse(self.go(h)["ok"])

    def test_travas_de_envio(self):
        h = self.previa()["hash"]
        os.environ["ISIS_PILOT_SEND"] = "0"; self.assertFalse(self.go(h)["ok"])
        os.environ["ISIS_PILOT_SEND"] = "1"
        r = self.go(self.previa(NIGHT)["hash"], now=NIGHT); self.assertTrue(r["ok"], r)      # decisão do titular: ao titular vale a qualquer hora
        p = str(self.d / "v1.py"); Path(p).write_text("def send_telegram(t): raise SystemExit('nao')\ndef _normalize_send_result(r): return r\n")
        self.assertIn("V2", pilot.run(self.db, self.state, send=True, confirm=h, supervisor=p, now=DAY)["error"])

    def test_reserva_unica_sob_concorrencia(self):
        dg = pilot.build_digest(pilot.snapshot(self.db), DAY)
        a, _ = pilot.reserve(self.state, dg, DAY); b, why = pilot.reserve(self.state, dg, DAY)
        self.assertIsNotNone(a); self.assertIsNone(b); self.assertIn("conciliação", why)


class Salvaguardas_AuditoriaFinal(Base):
    """Auditoria final focalizada: (1) revalidar imediatamente antes do sender (TOCTOU); (2) destino fixado e recibo estrito."""

    def com_mutacao_pos_reserva(self, sql=None, clock=None):
        h = self.previa()["hash"]; orig = pilot.reserve
        def reserve_e_muda(*a, **k):
            out = orig(*a, **k)
            if sql: self.sql(sql)
            return out
        pilot.reserve = reserve_e_muda
        try:
            txt = FAKE_SUP; p = str(self.d / f"sup_t_{abs(hash(sql or 'x'))}.py"); Path(p).write_text(txt); self.last_sup = p
            return pilot.run(self.db, self.state, send=True, confirm=h, supervisor=p, now=DAY, clock=clock)
        finally:
            pilot.reserve = orig

    def test_mudanca_entre_reserva_e_envio_aborta_sem_enviar(self):
        for sql in ("update tasks set status='concluida' where id=100", "update tasks set completed_at='2026-12-07' where id=100",
                    "update tasks set hidden_at='2026-12-07' where id=100", "update tasks set status='aguardando_terceiro' where id=100",
                    "update tasks set context_summary='Assunto privado: não comunicar' where id=100",
                    "update tasks set description='conteudo sigiloso' where id=100",
                    "update tasks set waiting_for='Valmont pagar boleto do condomínio' where id=100",
                    "update tasks set due_at='2026-12-01T10:00:00-03:00' where id=100"):
            self.setUp()
            r = self.com_mutacao_pos_reserva(sql)
            self.assertFalse(r["ok"], sql); self.assertEqual(r["status"], "aborted", sql)
            self.assertEqual(self.calls(), [], sql)                                         # o sender NUNCA foi chamado
            self.assertEqual(sqlite3.connect(self.state).execute("select status from attempts").fetchall(), [("aborted",)])
            self.assertNotIn(100 if "sigil" in sql or "privado" in sql else -1, r.get("ids", []))
            # nada foi enviado: não trava e não conta; nova prévia + nova confirmação funciona
            h2 = self.previa()["hash"]; self.assertTrue(self.go(h2)["ok"], sql)

    def test_envio_noturno_ao_titular_permitido_mas_so_ao_destino_verificado(self):
        r = self.com_mutacao_pos_reserva(None, clock=lambda: NIGHT); self.assertTrue(r["ok"], r)
        self.setUp(); h = self.previa(NIGHT)["hash"]
        r = self.go(h, now=NIGHT, disc="outro-chat"); self.assertFalse(r["ok"]); self.assertEqual(self.calls(), [])     # terceiro/destino diferente: nunca

    def test_sem_mudanca_envia_o_resumo_confirmado(self):
        r = self.com_mutacao_pos_reserva(None, clock=lambda: DAY)
        self.assertTrue(r["ok"], r); self.assertEqual(len(self.calls()), 1)

    def test_destino_fixado_nao_e_redescoberto(self):
        h = self.previa()["hash"]
        r = self.go(h, mode="disc")                       # 2ª descoberta devolveria outro destino; o runner fixa o já verificado
        self.assertTrue(r["ok"], r); self.assertEqual(r["status"], "confirmed")
        self.assertEqual(open(self.last_sup + ".disc").read(), "1")

    def test_destino_divergente_no_retorno_nao_confirma(self):
        h = self.previa()["hash"]; r = self.go(h, target="outro-chat")
        self.assertEqual(r["status"], "uncertain"); self.assertEqual(len(self.calls()), 1)
        self.assertIn("conciliação", self.go(self.previa()["hash"], now=DAY.replace(hour=20))["error"])


class ResumoLegivel(unittest.TestCase):
    def test_corte_em_palavra_inteira(self):
        orig = "autenticar no Chrome principal no portal 0270 Singulare (login index.aspx aberto, sem sessão). Singulare via alternativa oficial de acesso ao saldo do condomínio"
        for n in (30, 47, 60, 90):
            c = pilot._clip(orig, n); self.assertLessEqual(len(c), n + 1)
            if c != orig:
                self.assertTrue(c.endswith("…")); self.assertIn(c[:-1], orig); self.assertTrue(orig[len(c) - 1] in " ,.;")   # parou numa fronteira de palavra

    def test_sem_nome_completo_nem_ref_interna(self):
        a = ("liga para (34) 4009-5400 e pede à coordenação a inclusão dele, Herson Jean de Freitas Almeida (Valmont), pai de Jade Costa Freitas e Maitê Costa Freitas, no grupo")
        r = pilot._short(a, 110)
        for w in ("Herson", "Freitas", "Costa", "Almeida"): self.assertNotIn(w, r)
        self.assertIn("coordenação", r)
        self.assertNotIn("305904", pilot._short("decidir presença (lista de 02/12 12h13, #305904, posição 3; data inferida) apesar do conflito", 110))

    def test_linha_do_resumo_curta_e_legivel(self):
        t = dict(id=1873, title="Colégio Nacional • Coordenação da unidade • incluir Valmont no grupo dos pais de Jade e Maitê", status="aguardando_valmont",
                 waiting_for="", next_action="Valmont liga para (34) 4009-5400 e pede à coordenação a inclusão dele, Herson Jean de Freitas Almeida (Valmont), pai de Jade Costa Freitas e Maitê Costa Freitas. Depois confirma.",
                 due_at="2026-11-19T10:00:00-03:00")
        l = pilot._line(t, DAY); self.assertNotIn("Herson", l); self.assertNotIn("Freitas", l); self.assertNotIn("Depois", l); self.assertIn("(venc. 19/11)", l)
        self.assertTrue(all(len(x) <= 125 for x in l.splitlines()))


class Escopo(unittest.TestCase):
    def test_in_scope(self):
        base = dict(id=1, title="t", description="", status="aguardando_valmont", waiting_for="Valmont ligar para Rita", waiting_reason="", next_action="",
                    context_summary="", due_at=None, contact_tag="", completed_at=None, hidden_at=None)
        self.assertTrue(pilot.in_scope(base))
        for k, v in (("status", "em_acompanhamento"), ("hidden_at", "x"), ("completed_at", "x"), ("context_summary", "sigiloso"),
                     ("waiting_for", "Projeto em espera por decisão. Retomar exclusivamente quando Valmont solicitar")):
            self.assertFalse(pilot.in_scope(dict(base, **{k: v})), k)


if __name__ == "__main__":
    unittest.main(verbosity=2)
