"""Regressão da AUDITORIA GPT (06/12/2026, #2449): cada falha reproduzida pelo auditor vira um teste. Tudo em memória/arquivo temporário."""
import sys, json, tempfile, threading, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import isis_commitment_control as cc  # noqa: E402
from test_commitment_control_a_f import ING, NOW, T1483, T2193, T389, Base  # noqa: E402

UTC = timezone.utc


def mk(i, **kw):
    t = dict(id=i, title=f"Tarefa {i}", status="aguardando_valmont", owner="Valmont", priority="normal", waiting_for="", next_action="",
             description="", waiting_reason="", context_summary="", due_at=None, contact_tag="", completed_at=None, hidden_at=None)
    t.update(kw)
    return t


class P0_Fechamento(Base):
    def setUp(self):
        super().setUp()
        self.sam = ING(self.led, "Preciso comprar as samambaias.", "telegram", "s1", NOW)["commitments"][0]["cid"]
        self.fat = ING(self.led, "Preciso pagar a fatura da internet.", "telegram", "f1", NOW)["commitments"][0]["cid"]

    def test_prova_placeholder_sem_titular_e_recusada(self):
        for ref in ("xxxx", "0000", "teste", "1234", "aaaaaa", "123456", "n/a", ""):
            for owner in (False, True):
                r = cc.resolve(self.led, self.fat, "done", channel="gpt", authenticated_owner=owner, now=NOW,
                               evidence={"kind": "comprovante", "ref": ref})
                self.assertFalse(r["ok"], (ref, owner))
        self.assertEqual(self.led.get(self.fat)["state"], "open")

    def test_prova_real_sem_titular_exige_verificador_externo(self):
        ev = {"kind": "comprovante", "ref": "PIX-E2026120700123"}
        self.assertFalse(cc.resolve(self.led, self.fat, "done", channel="gpt", authenticated_owner=False, now=NOW, evidence=ev)["ok"])
        self.assertFalse(cc.resolve(self.led, self.fat, "done", channel="gpt", now=NOW, evidence=ev, proof_verifier=lambda *a: False)["ok"])
        r = cc.resolve(self.led, self.fat, "done", channel="gpt", now=NOW, evidence=ev, proof_verifier=lambda ref, k, c: ref.startswith("PIX-E"))
        self.assertTrue(r["ok"])

    def test_liguei_para_william_nao_conclui_a_compra_das_samambaias(self):
        for bound in (None, self.sam):
            for owner in (True,):
                ev = {"kind": "titular_confirmou", "text": "Liguei para William"}
                if bound:
                    ev["bound_cid"] = bound
                r = cc.resolve(self.led, self.sam, "done", channel="telegram", authenticated_owner=owner, now=NOW, evidence=ev)
                self.assertFalse(r["ok"], bound)
        self.assertEqual(self.led.get(self.sam)["state"], "open")
        # ingest de 'Já liguei pro William' também não fecha a compra
        r = ING(self.led, "Já liguei pro William.", "telegram", "x9", NOW)
        self.assertEqual(self.led.get(self.sam)["state"], "open")
        self.assertIsNone(r["completion_signals"][0]["cid"])

    def test_frase_solta_sem_verbo_nao_conclui(self):
        r = cc.resolve(self.led, self.sam, "done", channel="telegram", authenticated_owner=True, now=NOW,
                       evidence={"kind": "titular_confirmou", "text": "pronto"})
        self.assertFalse(r["ok"])
        r = cc.resolve(self.led, self.sam, "done", channel="telegram", authenticated_owner=True, now=NOW,
                       evidence={"kind": "titular_confirmou", "text": "pronto", "bound_cid": self.sam})
        self.assertTrue(r["ok"])

    def test_pagamento_de_fatura_exige_comprovante(self):
        c = self.led.get(self.fat)
        self.assertEqual(c["requires_proof"], 1)
        r = cc.resolve(self.led, self.fat, "done", channel="telegram", authenticated_owner=True, now=NOW,
                       evidence={"kind": "titular_confirmou", "text": "Paguei a fatura da internet"})
        self.assertFalse(r["ok"]); self.assertEqual(r["state"], "aguardando_prova")
        r = cc.resolve(self.led, self.fat, "done", channel="telegram", authenticated_owner=True, now=NOW,
                       evidence={"kind": "comprovante", "ref": "PIX-E2026120700123"})
        self.assertTrue(r["ok"])

    def test_verbos_financeiros_exigem_prova_mesmo_sem_palavra_chave(self):
        for txt in ("Preciso transferir o valor para o contador.", "Vou depositar o aluguel.", "Preciso assinar o distrato."):
            cid = ING(self.led, txt, "telegram", txt[:12], NOW)["commitments"][0]["cid"]
            self.assertEqual(self.led.get(cid)["requires_proof"], 1, txt)

    def test_boleto_identico_depois_de_encerrado_e_novo_compromisso(self):
        a = ING(self.led, "Preciso pagar o boleto da escola.", "telegram", "b1", NOW)["commitments"][0]["cid"]
        self.assertTrue(cc.resolve(self.led, a, "done", channel="t", authenticated_owner=True, now=NOW,
                                   evidence={"kind": "comprovante", "ref": "BOL-2026-12-0001"})["ok"])
        r = ING(self.led, "Preciso pagar o boleto da escola.", "telegram", "b2", NOW + timedelta(days=30))["commitments"][0]
        self.assertNotEqual(r["cid"], a); self.assertEqual(r["recurrence_of"], a)
        self.assertEqual(self.led.get(r["cid"])["state"], "open")
        self.assertEqual(len([c for c in self.led.live() if c["verb"] == "pagar" and "boleto" in c["objs"]]), 1)

    def test_ack_e_adiar_exigem_titular_autenticado(self):
        for act in ("ack", "postpone", "cancel"):
            r = cc.resolve(self.led, self.sam, act, channel="whatsapp", authenticated_owner=False, now=NOW, new_review_at=NOW + timedelta(days=1))
            self.assertFalse(r["ok"], act)
        self.assertIsNone(self.led.get(self.sam)["ack_until"])

    def test_tarefa_concluida_precisa_estar_vinculada(self):
        ev = {"kind": "tarefa_concluida_com_evidencia", "ref": "task-777-evid", "task_id": 777}
        self.assertFalse(cc.resolve(self.led, self.sam, "done", channel="c", authenticated_owner=True, now=NOW, evidence=ev)["ok"])


class P0_Privacidade(Base):
    PRIV = "Assunto privado: não comunicar Ivaneide. Preciso ligar para Ivaneide sobre o presente."

    def test_ingest_mascara_texto_pessoa_e_objetos(self):
        r = ING(self.led, self.PRIV, "telegram", "p1", NOW)
        e = [x for x in r["commitments"] if x["verb"] == "ligar"][0]
        self.assertTrue(e["confidential"]); self.assertIsNone(e["person"])
        self.assertNotIn("Ivaneide", json.dumps(r, ensure_ascii=False))
        row = self.led.get(e["cid"])
        blob = json.dumps(dict(row), ensure_ascii=False) + json.dumps([dict(x) for x in self.led.c.execute("select * from events")], ensure_ascii=False)
        self.assertNotIn("Ivaneide", blob); self.assertNotIn("presente", blob)
        self.assertNotIn("Ivaneide", cc.render_item(row, NOW))

    def test_sync_mascara_variantes_de_confidencialidade(self):
        for i, txt in enumerate(("Assunto privado: não comunicar Ivaneide", "segredo do titular", "Não divulgar este assunto", "só entre nós")):
            t = mk(5000 + i, title="Ligar para Ivaneide", waiting_for="Valmont ligar para Ivaneide", waiting_reason=txt, contact_tag="Ivaneide")
            cc.sync_from_tasks(self.led, [t], NOW)
            c = self.led.by_task([5000 + i])
            self.assertEqual(c["confidential"], 1, txt)
            self.assertNotIn("Ivaneide", json.dumps(dict(c), ensure_ascii=False))

    def test_evidencia_nao_guarda_texto_de_compromisso_confidencial(self):
        cid = ING(self.led, self.PRIV, "telegram", "p1", NOW)["commitments"][-1]["cid"]
        cid = [c for c in self.led.live() if c["confidential"]][0]["id"]
        cc.resolve(self.led, cid, "done", channel="t", authenticated_owner=True, now=NOW,
                   evidence={"kind": "titular_confirmou", "text": "liguei para Ivaneide sobre o presente, feito", "bound_cid": cid})
        self.assertNotIn("Ivaneide", self.led.get(cid)["close_evidence"] or "")

    def test_reconciliacao_mascara_o_que_virou_privado_depois(self):
        t = mk(6000, title="Ligar para Marta", waiting_for="Valmont ligar para Marta", contact_tag="Marta")
        cc.sync_from_tasks(self.led, [t], NOW)
        self.assertEqual(self.led.by_task([6000])["person"], "Marta")
        t2 = dict(t, waiting_reason="Assunto privado, não comunicar")
        cc.sync_from_tasks(self.led, [t2], NOW + timedelta(hours=1))
        c = self.led.by_task([6000])
        self.assertEqual((c["confidential"], c["person"]), (1, None))


class P0_Autenticacao(Base):
    def test_ingest_sem_titular_autenticado_nao_grava(self):
        r = cc.ingest(self.led, "Preciso ligar pro William.", "whatsapp", "w1", NOW, authenticated_owner=False)
        self.assertEqual(r["commitments"][0]["status"], "proposal_unauthenticated")
        self.assertEqual(self.led.c.execute("select count(*) from commitments").fetchone()[0], 0)
        self.assertFalse(r["mutated"])

    def test_remetente_so_vale_se_estiver_na_lista_do_titular(self):
        pol = {**cc.DEFAULT_POLICY, "owner_ids": {"whatsapp": {"5534999990000"}}}
        r = cc.ingest(self.led, "Preciso ligar pro William.", "whatsapp", "w1", NOW, sender="5511900000000", policy=pol)
        self.assertEqual(r["commitments"][0]["status"], "proposal_unauthenticated")
        r = cc.ingest(self.led, "Preciso ligar pro William.", "whatsapp", "w2", NOW, sender="5534999990000", policy=pol)
        self.assertEqual(r["commitments"][0]["status"], "new")
        self.assertFalse(cc.is_owner("telegram", "123"))      # sem lista = ninguém (fail-closed)


class P1_Sync(Base):
    def test_duas_ligacoes_para_william_com_assuntos_distintos_nao_fundem(self):
        a = mk(7001, title="Ligar para William", waiting_for="Valmont ligar para William sobre o contrato", contact_tag="William")
        b = mk(7002, title="Ligar para William", waiting_for="Valmont ligar para William sobre o churrasco de sábado", contact_tag="William")
        rep = cc.sync_from_tasks(self.led, [a, b], NOW)
        self.assertEqual(len(rep["canonical"]), 2); self.assertEqual(rep["merged"], [])

    def test_mesma_ligacao_sem_assunto_distinto_funde(self):
        rep = cc.sync_from_tasks(self.led, [T1483, T2193], NOW)
        self.assertEqual(len(rep["canonical"]), 1); self.assertEqual(len(rep["merged"]), 1)

    def test_tarefa_concluida_fecha_e_sai_da_cobertura(self):
        t = mk(7100, title="Ligar para Rita", waiting_for="Valmont ligar para Rita", contact_tag="Rita", due_at="2026-12-05T10:00:00-03:00")
        cc.sync_from_tasks(self.led, [t], NOW)
        self.assertIn(7100, cc.covered_task_ids(self.led))
        rep = cc.sync_from_tasks(self.led, [dict(t, status="concluida", completed_at="2026-12-06 10:00:00")], NOW + timedelta(hours=1))
        self.assertEqual(rep["closed"][0]["outcome"], "done")
        self.assertNotIn(7100, cc.covered_task_ids(self.led))
        self.assertEqual(self.led.c.execute("select state from commitments").fetchone()[0], "done")
        self.assertEqual(cc.plan(self.led, NOW + timedelta(days=3))["channels"], {})

    def test_tarefa_concluida_com_prova_obrigatoria_vira_aguardando_prova(self):
        t = mk(7101, title="Pagar fatura de energia", waiting_for="Valmont pagar a fatura de energia", contact_tag="")
        cc.sync_from_tasks(self.led, [t], NOW)
        cc.sync_from_tasks(self.led, [dict(t, status="concluida", completed_at="2026-12-06 10:00:00")], NOW)
        self.assertEqual(self.led.by_task([7101])["state"], "aguardando_prova")

    def test_tarefa_cancelada_cancela(self):
        t = mk(7102, title="Ligar para Sônia", waiting_for="Valmont ligar para Sônia", contact_tag="Sônia")
        cc.sync_from_tasks(self.led, [t], NOW)
        cc.sync_from_tasks(self.led, [dict(t, status="cancelada")], NOW)
        self.assertEqual(self.led.c.execute("select state from commitments").fetchone()[0], "cancelled")

    def test_prazo_e_ator_seguem_a_tarefa(self):
        t = mk(7103, title="Ligar para Teo", waiting_for="Valmont ligar para Teo", contact_tag="Teo", due_at="2026-12-05T10:00:00-03:00")
        cc.sync_from_tasks(self.led, [t], NOW)
        cc.sync_from_tasks(self.led, [dict(t, due_at="2026-12-10T10:00:00-03:00", status="em_acompanhamento", owner="isis", waiting_for="Terceiro")], NOW + timedelta(hours=1))
        c = self.led.by_task([7103])
        self.assertTrue(c["due_at"].startswith("2026-12-10")); self.assertTrue(c["first_due_at"].startswith("2026-12-05"))  # histórico preservado
        self.assertEqual(c["responsible"], "isis")

    def test_prazo_dito_pelo_titular_nao_e_sobrescrito_pela_tarefa(self):
        t = mk(7104, title="Ligar para Teo", waiting_for="Valmont ligar para Teo", contact_tag="Teo")
        cc.sync_from_tasks(self.led, [t], NOW)
        cid = self.led.by_task([7104])["id"]
        ING(self.led, "Vou ligar pro Teo amanhã", "telegram", "m1", NOW)
        due = self.led.get(cid)["due_at"]
        cc.sync_from_tasks(self.led, [dict(t, due_at="2027-01-30T10:00:00-03:00")], NOW + timedelta(hours=2))
        self.assertEqual(self.led.get(cid)["due_at"], due)


class P1_Qualidade(Base):
    def test_acao_legivel_quando_waiting_for_e_vazio_ou_generico(self):
        for wf in ("nenhum", "Valmont", "-", "Nenhuma pendência"):
            cc.sync_from_tasks(self.led, [mk(11000, title="Renovar o seguro do carro com a corretora", waiting_for=wf, next_action="")], NOW)
        c = self.led.by_task([11000])
        self.assertEqual(c["action"], "Renovar o seguro do carro com a corretora")

    def test_prefixo_valmont_e_removido(self):
        cc.sync_from_tasks(self.led, [mk(11001, title="X", waiting_for="Valmont: assinar o contrato da escola")], NOW)
        self.assertEqual(self.led.by_task([11001])["action"], "assinar o contrato da escola")


class P1_Captura(Base):
    def test_verbos_que_estavam_fora_do_lexico(self):
        for txt, verb in (("Vou emitir a nota fiscal do Tio Fred hoje.", "emitir"), ("Preciso instalar o SSD da minha mãe.", "instalar")):
            seg = [s for s in cc.detect_all(txt, NOW) if s["class"] == "commitment"]
            self.assertEqual([s["verb"] for s in seg], [verb], txt)
        cid = ING(self.led, "Vou emitir a nota fiscal do Tio Fred hoje.", "telegram", "n1", NOW)["commitments"][0]["cid"]
        self.assertEqual(self.led.get(cid)["requires_proof"], 1)

    def test_condicional_e_fala_de_terceiro_nao_cobram(self):
        for txt in ("Se der tempo, vou ligar para William.", "Se conseguir, vou pagar a conta.", "Quando der eu ligo pro Pedro.",
                    "William: vou ligar amanhã.", "Marta: preciso ligar pro banco.", "Ísis: vou ver isso."):
            self.assertEqual([s["class"] for s in cc.detect_all(txt, NOW) if s["class"] == "commitment"], [], txt)
        # rótulos genéricos e o próprio titular continuam valendo
        for txt in ("Lembrete: preciso ligar pro William.", "Valmont: preciso ligar pro William.", "Importante: vou pagar a conta."):
            self.assertEqual(len([s for s in cc.detect_all(txt, NOW) if s["class"] == "commitment"]), 1, txt)

    def test_horario_explicito_e_preservado(self):
        def d(t):
            x = cc.parse_due(t, NOW)
            return x.astimezone(cc.TZ).strftime("%d/%m %H:%M") if x else None
        self.assertEqual(d("vou ligar hoje às 12h15"), "07/12 12:15")
        self.assertEqual(d("preciso ligar amanhã às 15h"), "08/12 15:00")
        self.assertEqual(d("ligar amanhã ao meio-dia"), "08/12 12:00")
        self.assertEqual(d("vou ligar hoje"), "07/12 23:59")
        self.assertEqual(d("ligar às 8h"), "08/12 08:00")       # só hora, já passou hoje: amanhã
        self.assertEqual(d("ligar às 18:30"), "07/12 18:30")

    def test_duas_acoes_numa_mensagem_preservam_as_duas_fontes(self):
        r = ING(self.led, "Preciso ligar pro William e comprar as samambaias.", "telegram", "m7", NOW)
        cids = [x["cid"] for x in r["commitments"]]
        self.assertEqual(len(set(cids)), 2)
        for cid in cids:
            self.assertEqual(self.led.c.execute("select count(*) from sources where cid=? and source_id='m7'", (cid,)).fetchone()[0], 1)
        r2 = ING(self.led, "Preciso ligar pro William e comprar as samambaias.", "telegram", "m7", NOW)
        self.assertEqual({x["status"] for x in r2["commitments"]}, {"already_seen"})
        self.assertEqual(self.led.c.execute("select count(*) from sources").fetchone()[0], 2)

    def test_dedup_entre_canais_com_fontes_separadas(self):
        a = ING(self.led, "Preciso ligar pro William.", "telegram", "t1", NOW)["commitments"][0]
        b = ING(self.led, "vou ligar William hoje", "whatsapp", "w1", NOW)["commitments"][0]
        c = ING(self.led, "Depois eu ligo pro William", "gpt", "g1", NOW)["commitments"][0]
        self.assertEqual({a["cid"], b["cid"], c["cid"]}, {a["cid"]})
        self.assertEqual({r[0] for r in self.led.c.execute("select channel from sources")}, {"telegram", "whatsapp", "gpt"})


class P1_Janelas(unittest.TestCase):
    def test_janela_inteira_nao_invade_o_almoco(self):
        w = [{"inicio": "2026-12-08T11:00:00-03:00", "fim": "2026-12-08T15:00:00-03:00"}]
        out = cc.suggest_windows(w)
        spans = [(cc.parse_iso(x["inicio"]).astimezone(cc.TZ).strftime("%H:%M"), cc.parse_iso(x["fim"]).astimezone(cc.TZ).strftime("%H:%M")) for x in out]
        self.assertEqual(spans, [("11:00", "12:00"), ("13:30", "15:00")])

    def test_janela_dentro_do_almoco_some_e_curta_demais_some(self):
        self.assertEqual(cc.suggest_windows([{"inicio": "2026-12-08T12:10:00-03:00", "fim": "2026-12-08T13:00:00-03:00"}]), [])
        self.assertEqual(cc.suggest_windows([{"inicio": "2026-12-08T11:50:00-03:00", "fim": "2026-12-08T12:30:00-03:00"}]), [])


class P1_Despacho(Base):
    def setUp(self):
        super().setUp()
        cc.sync_from_tasks(self.led, [mk(8000 + i, title=f"Tarefa {i}", waiting_for=f"Valmont pagar {f}", due_at="2026-12-01T10:00:00-03:00", priority="alta")
                                      for i, f in enumerate(["padaria", "gráfica", "contador", "pedreiro", "eletricista", "dentista", "jardineiro",
                                                             "marceneiro", "serralheiro", "vidraceiro", "pintor", "encanador"])], NOW)

    def test_duas_reservas_seguidas_nao_geram_a_mesma_notificacao(self):
        a = cc.reserve(self.led, NOW)
        b = cc.reserve(self.led, NOW)
        self.assertEqual(len(a), 1); self.assertEqual(b, [])
        reasons = {d["reason"] for d in cc.plan(self.led, NOW)["deferred"]}
        self.assertIn("reserva_em_andamento", reasons)

    def test_reserva_expira_e_nao_trava_para_sempre(self):
        cc.reserve(self.led, NOW)
        later = NOW + timedelta(minutes=cc.DEFAULT_POLICY["reserve_ttl_min"] + 1)
        self.assertNotIn("reserva_em_andamento", {d["reason"] for d in cc.plan(self.led, later)["deferred"]})

    def test_reserva_concorrente_em_arquivo_so_um_vence(self):
        d = tempfile.mkdtemp(); path = str(Path(d) / "l.sqlite3")
        led = cc.Ledger(path)
        cc.sync_from_tasks(led, [mk(9000 + i, waiting_for=f"Valmont pagar item{i}", due_at="2026-12-01T10:00:00-03:00") for i in range(3)], NOW)
        led.c.close()
        wins = []

        def worker():
            l = cc.Ledger(path)
            wins.append(len(cc.reserve(l, NOW)))
        th = [threading.Thread(target=worker) for _ in range(6)]
        [t.start() for t in th]; [t.join() for t in th]
        self.assertEqual(sorted(wins), [0, 0, 0, 0, 0, 1])

    def test_so_delivered_real_conta_como_entrega(self):
        for r, esperado in (({"ok": True, "delivered": False}, "failed"), ({"ok": False, "delivered": False}, "failed"),
                            ({"ok": True, "delivered": True, "suppressed": True}, "suppressed"), ({"ok": True, "delivered": True}, "delivered")):
            led = cc.Ledger(":memory:")
            cc.sync_from_tasks(led, [mk(1, waiting_for="Valmont pagar x", due_at="2026-12-01T10:00:00-03:00")], NOW)
            rep = cc.dispatch_once(led, lambda ch, e, r=r: r, NOW)
            self.assertEqual(rep[0]["outcome"], esperado, r)
            self.assertEqual(led.c.execute("select count(*) from events where kind='delivered'").fetchone()[0], 1 if esperado == "delivered" else 0)

    def test_excecao_no_envio_vira_falha_e_libera_a_reserva(self):
        def boom(ch, e):
            raise RuntimeError("rede caiu")
        rep = cc.dispatch_once(self.led, boom, NOW)
        self.assertEqual(rep[0]["outcome"], "failed")
        self.assertEqual(self.led.c.execute("select state from dispatch").fetchone()[0], "failed")

    def test_silencio_vale_no_despacho(self):
        chamadas = []
        noite = datetime(2026, 12, 7, 2, 0, tzinfo=UTC)          # 23h em Brasília
        self.assertEqual(cc.dispatch_once(self.led, lambda ch, e: chamadas.append(ch) or {"ok": True, "delivered": True}, noite), [])
        self.assertEqual(chamadas, [])

    def test_anti_starvation_todos_aparecem_em_poucas_rodadas(self):
        vistos, t = set(), NOW
        for _ in range(6):
            for r in cc.dispatch_once(self.led, lambda ch, e: {"ok": True, "delivered": True}, t):
                vistos |= set(r["shown"])
            t += timedelta(hours=25)
        todos = {c["id"] for c in self.led.live()}
        self.assertEqual(vistos, todos)
        self.assertLessEqual(len(todos), 12)

    def test_dupla_cobranca_entre_canais_exige_escalada(self):
        led = cc.Ledger(":memory:")
        cc.sync_from_tasks(led, [mk(1, waiting_for="Valmont pagar x", due_at="2026-12-07T09:00:00-03:00")], NOW)  # vence hoje: nível 2
        cid = led.live()[0]["id"]
        cc.record_delivery(led, [cid], "pushover_urgencia", "delivered", NOW - timedelta(minutes=30))    # já cobrado no nível 3
        p = cc.plan(led, NOW)
        self.assertIn("dupla_cobranca_entre_canais", {d["reason"] for d in p["deferred"]})


class P1_Persistencia(Base):
    def test_ledger_em_arquivo_sobrevive_a_reabertura_e_tem_versao(self):
        path = str(Path(tempfile.mkdtemp()) / "l.sqlite3")
        led = cc.Ledger(path)
        cid = ING(led, "Preciso ligar pro William.", "telegram", "t1", NOW)["commitments"][0]["cid"]
        led.c.close()
        led2 = cc.Ledger(path)
        self.assertEqual(led2.get(cid)["verb"], "ligar")
        self.assertEqual(led2.c.execute("select v from meta where k='schema_version'").fetchone()[0], "2")
        self.assertEqual(led2.c.execute("pragma journal_mode").fetchone()[0].lower(), "wal")

    def test_falha_no_meio_desfaz_tudo(self):
        orig = cc._add_source
        def boom(*a, **k):
            raise RuntimeError("falha simulada")
        cc._add_source = boom
        try:
            with self.assertRaises(RuntimeError):
                ING(self.led, "Preciso ligar pro William e comprar as samambaias.", "telegram", "m1", NOW)
        finally:
            cc._add_source = orig
        self.assertEqual(self.led.c.execute("select count(*) from commitments").fetchone()[0], 0)
        self.assertFalse(self.led.c.in_transaction)

    def test_sincronizacao_com_o_control_e_idempotente(self):
        cid = ING(self.led, "Preciso ligar pro William.", "telegram", "t1", NOW, tasks=[T1483])["commitments"][0]["cid"]
        cc.sync_from_tasks(self.led, [T1483], NOW)
        cc.resolve(self.led, cid, "done", channel="t", authenticated_owner=True, now=NOW,
                   evidence={"kind": "titular_confirmou", "text": "liguei pro William", "bound_cid": cid})
        self.assertEqual(self.led.get(cid)["state"], "done")
        calls = []
        w = lambda tid, kind, note: calls.append((tid, kind)) or True
        r1 = cc.push_to_control(self.led, w, NOW); r2 = cc.push_to_control(self.led, w, NOW)
        self.assertEqual(len(r1["applied"]), len(calls)); self.assertEqual(r2["applied"], [])
        self.assertEqual(cc.push_to_control(self.led)["proposals"], [])          # sem writer: só proposta, nada gravado


if __name__ == "__main__":
    unittest.main(verbosity=2)
