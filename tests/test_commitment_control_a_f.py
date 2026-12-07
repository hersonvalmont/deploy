"""Homologação isolada do Ísis Commitment Control V1.0 (tarefa #2449): casos A-F do contrato + regressão do detector.
Tudo em memória: sem produção, sem envio, sem rede. Fixtures reproduzem a ESTRUTURA das tarefas reais (#1483, #2193, #389, #2313),
sem telefones nem nomes de terceiros do caso confidencial."""
import sys, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import isis_commitment_control as cc  # noqa: E402

UTC = timezone.utc
NOW = datetime(2026, 12, 7, 13, 0, tzinfo=UTC)  # 10:00 em Brasília: fora do horário de silêncio

T1483 = dict(id=1483, title="William Anzac Men • Auditar créditos e avaliar encerramento contratual", status="aguardando_valmont", owner="Valmont",
             priority="alta", waiting_for="Valmont: remarcar e fazer a ligação para William Anzac Men (Anzac Men); a ligação de 04/12 às 12h15 não aconteceu",
             next_action="Valmont definir novo horário para ligar a William, sem reserva publicada e com o almoço 12h-13h30 preservado; não contata William.",
             description="", waiting_reason="", context_summary="", due_at="2026-12-04T13:15:00-03:00",
             contact_tag="William Anzac Men / Grupo WhatsApp Anzac Governança | William Anzac Men", completed_at=None, hidden_at=None)
T2193 = dict(id=2193, title="Anzac Men • William • antecipar ligação de 01/12 para 13h40", status="aguardando_valmont", owner="isis", priority="normal",
             waiting_for="Valmont: decidir se e em que horário liga para William em 04/12 (pedido de William no grupo)",
             next_action="Escalar ao Valmont o pedido de ligação de William para 04/12; não confirmar a ligação nem responder no grupo em nome dele.",
             description="", waiting_reason="", context_summary="", due_at="2026-12-01T10:00:00-03:00", contact_tag="William Anzac Men", completed_at=None, hidden_at=None)
T389 = dict(id=389, title="Familiar • Conferir compatibilidade e instalar SSD do notebook", status="aguardando_valmont", owner="Ísis", priority="alta",
            waiting_for="Valmont conferir compatibilidade e instalar o SSD", next_action="Valmont conferir compatibilidade e instalar o SSD",
            description="", waiting_reason="Acompanhamento exclusivamente privado com o titular, sem comunicação a terceiros.", context_summary="",
            due_at="2026-12-11T18:00:00-03:00", contact_tag="Familiar Nome Sensivel | WhatsApp", completed_at=None, hidden_at=None)
T2313 = dict(id=2313, title="Tio Fred: dados do condomínio para nota de recreação de Natal", status="demandada", owner="isis", priority="normal",
             waiting_for="-", next_action="Emitir hoje as duas notas restantes: UDI-Sense, R$ 2.279,00; Landscape, R$ 1.850,00.", description="",
             waiting_reason="Emissão ainda não comprovada.", context_summary="", due_at="2026-12-01T18:00:00-03:00", contact_tag="Equipe Tio Fred",
             completed_at=None, hidden_at=None)
UNRELATED = dict(id=900, title="Trocar lâmpada da sala", status="em_acompanhamento", owner="isis", priority="normal", waiting_for="-", next_action="",
                 description="", waiting_reason="", context_summary="", due_at=None, contact_tag="", completed_at=None, hidden_at=None)


def ING(*a, **k):
    """Ingestão como o TITULAR autenticado (padrão dos testes); passe authenticated_owner=False para simular terceiro."""
    k.setdefault("authenticated_owner", True)
    return cc.ingest(*a, **k)



class Base(unittest.TestCase):
    def setUp(self):
        self.led = cc.Ledger(":memory:")

    def evs(self, cid, kind):
        return [e["channel"] for e in self.led.events(cid, kind)]


class CasoA_William(Base):
    def test_uma_acao_canonica_entre_tarefas(self):
        r = cc.sync_from_tasks(self.led, [T2193, T1483, UNRELATED], NOW)
        self.assertEqual(len(r["canonical"]), 1, r)           # #1483 e #2193 = UMA ação
        self.assertEqual(len(r["merged"]), 1)
        cid = r["canonical"][0]["cid"]
        refs = {x["task_id"]: x["role"] for x in self.led.c.execute("select task_id, role from task_refs where cid=?", (cid,))}
        self.assertEqual(refs, {1483: "canonical", 2193: "related"})
        self.assertEqual(self.led.get(cid)["verb"], "ligar")
        self.assertEqual(self.led.get(cid)["first_due_at"], "2026-12-01T13:00:00+00:00")  # prazo histórico preservado
        self.assertEqual(self.led.get(cid)["due_at"], "2026-12-04T16:15:00+00:00")
        self.assertEqual(self.led.c.execute("select count(*) from commitments").fetchone()[0], 1)

    def test_vencido_gera_cobranca_critica_sem_contato_externo_e_com_janelas(self):
        cc.sync_from_tasks(self.led, [T1483, T2193], NOW)
        free = [{"inicio": "2026-12-07T15:00:00+00:00", "fim": "2026-12-07T15:20:00+00:00"},   # curta demais
                {"inicio": "2026-12-07T15:00:00+00:00", "fim": "2026-12-07T16:30:00+00:00"},   # 12:00-13:30 BRT: cai no almoço
                {"inicio": "2026-12-07T17:00:00+00:00", "fim": "2026-12-07T18:00:00+00:00"}]   # 14:00-15:00 BRT: ok
        p = cc.plan(self.led, NOW, free_windows=free)
        self.assertEqual(set(p["channels"]), {"pushover_urgencia"})   # só o titular; nenhum canal de terceiros
        item = p["channels"]["pushover_urgencia"]
        self.assertIn("1ª data 01/12", item["text"])
        self.assertTrue(p["dry_run"])
        wins = item["janelas_sugeridas"]
        self.assertEqual([w["inicio"] for w in wins], ["2026-12-07T17:00:00+00:00"])  # almoço preservado
        self.assertEqual(self.led.c.execute("select count(*) from events where kind in ('delivered','attempt')").fetchone()[0], 0)

    def test_sync_idempotente(self):
        cc.sync_from_tasks(self.led, [T1483, T2193], NOW)
        cc.sync_from_tasks(self.led, [T1483, T2193], NOW + timedelta(hours=1))
        self.assertEqual(self.led.c.execute("select count(*) from commitments").fetchone()[0], 1)


class CasoB_SSD_confidencial(Base):
    def test_privado_nao_vaza_nome_nem_contata(self):
        r = cc.sync_from_tasks(self.led, [T389], NOW)
        c = self.led.get(r["canonical"][0]["cid"])
        self.assertEqual(c["confidential"], 1)
        self.assertIsNone(c["person"])                       # sem terceiro no registro
        p = cc.plan(self.led, NOW + timedelta(days=5))       # vencido: entra no plano
        txt = " ".join(v["text"] for v in p["channels"].values())
        self.assertIn("Compromisso privado", txt)
        self.assertNotIn("Sensivel", txt)
        self.assertNotIn("SSD", txt)


class CasoC_NF(Base):
    def setUp(self):
        super().setUp()
        r = cc.sync_from_tasks(self.led, [T2313, T1483], NOW, watch_ids={2313})
        self.cid = next(x["cid"] for x in r["canonical"] if x["task_id"] == 2313)

    def test_responsavel_isis_nao_cobra_o_valmont_e_vai_para_revisao_interna(self):
        self.assertEqual(self.led.get(self.cid)["responsible"], "isis")
        self.assertEqual(self.led.get(self.cid)["requires_proof"], 1)
        p = cc.plan(self.led, NOW)
        self.assertEqual([x["cid"] for x in p["internal_reviews"]], [self.cid])
        for ch in p["channels"].values():
            self.assertNotIn(self.cid, ch["shown"])

    def test_fechamento_exige_prova_de_emissao(self):
        r = cc.resolve(self.led, self.cid, "done", channel="telegram", authenticated_owner=True, now=NOW,
                       evidence={"kind": "titular_confirmou", "text": "notas emitidas", "bound_cid": self.cid})
        self.assertFalse(r["ok"]); self.assertEqual(r["state"], "aguardando_prova")
        for bad in ("mensagem_enviada", "agenda_evento", "agendamento"):
            r = cc.resolve(self.led, self.cid, "done", channel="gpt", authenticated_owner=True, now=NOW, evidence={"kind": bad, "ref": "x"})
            self.assertFalse(r["ok"], bad)
        r = cc.resolve(self.led, self.cid, "done", channel="gpt", authenticated_owner=True, now=NOW, evidence={"kind": "nota_emitida"})
        self.assertFalse(r["ok"])                              # prova sem referência
        r = cc.resolve(self.led, self.cid, "done", channel="gpt", authenticated_owner=True, now=NOW, evidence={"kind": "nota_emitida", "ref": "DANFSe-001"})
        self.assertTrue(r["ok"]); self.assertEqual(r["state"], "done")


class CasoD_Samambaias(Base):
    TXT = "Preciso comprar samambaia, o kit 2 por R$78,80 sem frete."

    def test_intencao_explicita_sem_tarefa_vira_proposta_sem_prazo_inventado(self):
        r = ING(self.led, self.TXT, "gpt", "m1", NOW, tasks=[UNRELATED])
        e = r["commitments"][0]
        self.assertEqual((e["status"], e["propose_task"], e["verb"]), ("new", True, "comprar"))
        c = self.led.get(e["cid"])
        self.assertIsNone(c["due_at"]); self.assertEqual(c["due_kind"], "revisao_interna"); self.assertTrue(c["review_at"])

    def test_compra_nao_confirmada_nao_encerra(self):
        cid = ING(self.led, self.TXT, "gpt", "m1", NOW)["commitments"][0]["cid"]
        for ev in ({"kind": "carrinho", "ref": "kit2"}, {"kind": "agendamento", "ref": "x"}, {"kind": "mensagem_enviada", "ref": "y"}):
            self.assertFalse(cc.resolve(self.led, cid, "done", channel="gpt", authenticated_owner=True, now=NOW, evidence=ev)["ok"])
        # fala do titular em canal NÃO autenticado também não fecha
        self.assertFalse(cc.resolve(self.led, cid, "done", channel="whatsapp", authenticated_owner=False, now=NOW,
                                    evidence={"kind": "titular_confirmou", "text": "comprei"})["ok"])
        ok = cc.resolve(self.led, cid, "done", channel="telegram", authenticated_owner=True, now=NOW,
                        evidence={"kind": "titular_confirmou", "text": "comprei as samambaias"})
        self.assertTrue(ok["ok"])


class CasoE_Captura(Base):
    def test_dois_compromissos_na_mesma_frase(self):
        r = ING(self.led, "Preciso ligar pro William e comprar as samambaias.", "telegram", "t1", NOW)
        self.assertEqual([(x["verb"], x["person"]) for x in r["commitments"]], [("ligar", "William"), ("comprar", None)])
        self.assertEqual(self.led.c.execute("select count(*) from commitments").fetchone()[0], 2)

    def test_mesma_acao_em_canais_distintos_nao_duplica(self):
        a = ING(self.led, "Preciso ligar pro William.", "telegram", "t1", NOW)["commitments"][0]
        b = ING(self.led, "vou ligar William hoje", "gpt", "g9", NOW + timedelta(minutes=5))["commitments"][0]
        c = ING(self.led, "Depois eu ligo pro William", "whatsapp_proprio", "w4", NOW + timedelta(minutes=9))["commitments"][0]
        self.assertEqual({a["cid"], b["cid"], c["cid"]}, {a["cid"]})
        self.assertEqual(self.led.c.execute("select count(*) from commitments").fetchone()[0], 1)
        self.assertEqual(self.led.c.execute("select count(*) from sources where cid=?", (a["cid"],)).fetchone()[0], 3)
        self.assertEqual(self.led.get(a["cid"])["due_kind"], "assumido")      # "hoje" dito pelo titular
        again = ING(self.led, "Preciso ligar pro William.", "telegram", "t1", NOW)["commitments"][0]
        self.assertEqual(again["status"], "already_seen")                       # reprocessar a mesma mensagem é idempotente

    def test_pessoas_diferentes_nao_se_fundem(self):
        ING(self.led, "Preciso ligar pro William.", "telegram", "t1", NOW)
        ING(self.led, "Preciso ligar pro Maicon.", "telegram", "t2", NOW)
        self.assertEqual(self.led.c.execute("select count(*) from commitments").fetchone()[0], 2)

    def test_ideia_hipotese_terceiro_pedido_pergunta_nao_viram_cobranca(self):
        casos = ["Se eu precisar comprar um notebook, aviso.", "Talvez eu devesse ligar pro Pedro e comprar um presente.",
                 "O William vai ligar amanhã.", "Você precisa ver isso.", "Me lembra de ligar pro Pedro.",
                 "Preciso ligar pro William?", "Não preciso ligar pro William.", "Precisei pagar a conta ontem."]
        for i, t in enumerate(casos):
            r = ING(self.led, t, "gpt", f"x{i}", NOW)
            self.assertEqual(r["commitments"], [], t)
        self.assertEqual(self.led.c.execute("select count(*) from commitments").fetchone()[0], 0)

    def test_regressao_detector_29_09(self):
        casos = {"Depois preciso ver isso com a Maíra.": ("ver", "Maíra"), "Tenho que pagar o IPTU.": ("pagar", None),
                 "Não posso esquecer de renovar o seguro.": ("renovar", None), "Amanhã eu falo com o Dr. Victal.": ("falar", "Victal")}
        for t, (verb, person) in casos.items():
            segs = [s for s in cc.detect_all(t, NOW) if s["class"] == "commitment"]
            self.assertEqual(len(segs), 1, t)
            self.assertEqual(segs[0]["verb"], verb, t)
            if person:
                self.assertIn(person, segs[0]["person"], t)

    def test_nomes_compostos_nao_dividem(self):
        segs = [s for s in cc.detect_all("Preciso falar com a Maria e o João.", NOW) if s["class"] == "commitment"]
        self.assertEqual(len(segs), 1)

    def test_sinal_de_conclusao_so_aplica_com_titular_autenticado(self):
        cid = ING(self.led, "Preciso ligar pro William.", "telegram", "t1", NOW)["commitments"][0]["cid"]
        r = ING(self.led, "Já liguei pro William.", "whatsapp", "w1", NOW, authenticated_owner=False)
        self.assertFalse(r["completion_signals"][0]["applied"]); self.assertEqual(self.led.get(cid)["state"], "open")
        r = ING(self.led, "Já liguei pro William.", "telegram", "t2", NOW, authenticated_owner=True)
        self.assertTrue(r["completion_signals"][0]["applied"]); self.assertEqual(self.led.get(cid)["state"], "done")

    def test_correlacao_com_tarefa_existente_nao_cria_proposta(self):
        r = ING(self.led, "Preciso ligar pro William.", "telegram", "t1", NOW, tasks=[T1483, T2193, UNRELATED])
        e = r["commitments"][0]
        self.assertEqual(e["status"], "linked_task"); self.assertFalse(e["propose_task"])
        self.assertEqual(sorted(e["tasks"]), [1483, 2193])


class CasoF_Entrega_e_Fechamento(Base):
    def setUp(self):
        super().setUp()
        self.cid = cc.sync_from_tasks(self.led, [T1483], NOW)["canonical"][0]["cid"]

    def test_supressao_e_falha_nao_sao_entrega(self):
        p = cc.plan(self.led, NOW); self.assertIn(self.cid, p["channels"]["pushover_urgencia"]["shown"])
        cc.record_delivery(self.led, [self.cid], "pushover_urgencia", "suppressed", NOW, reason="hard_cap_4_per_24h")
        self.assertEqual(self.evs(self.cid, "delivered"), [])
        p = cc.plan(self.led, NOW + timedelta(minutes=10))
        self.assertEqual([d["reason"] for d in p["deferred"]], ["backoff_apos_supressao"])   # sem tempestade de reenvio
        p = cc.plan(self.led, NOW + timedelta(minutes=61))
        self.assertIn(self.cid, p["channels"]["pushover_urgencia"]["shown"])                 # continua devido
        cc.record_delivery(self.led, [self.cid], "pushover_urgencia", "failed", NOW + timedelta(minutes=61))
        self.assertEqual(self.evs(self.cid, "delivered"), [])

    def test_entrega_respeita_intervalo_e_teto(self):
        cc.record_delivery(self.led, [self.cid], "pushover_urgencia", "delivered", NOW)
        p = cc.plan(self.led, NOW + timedelta(hours=1))
        self.assertEqual(p["channels"], {}); self.assertEqual(p["deferred"][0]["reason"], "intervalo_do_canal")
        p = cc.plan(self.led, NOW + timedelta(hours=25))
        self.assertIn(self.cid, p["channels"]["pushover_urgencia"]["shown"])

    def test_tres_falhas_no_canal_caem_para_o_nivel_abaixo(self):
        for k in range(3):
            cc.record_delivery(self.led, [self.cid], "pushover_urgencia", "failed", NOW + timedelta(hours=k))
        p = cc.plan(self.led, NOW + timedelta(hours=5))
        self.assertEqual(set(p["channels"]), {"telegram_direto"})

    def test_ciente_num_canal_nao_encerra_nos_outros(self):
        r = cc.resolve(self.led, self.cid, "ack", channel="telegram_direto", authenticated_owner=True, now=NOW)
        self.assertTrue(r["ok"]); self.assertEqual(self.led.get(self.cid)["state"], "open")
        p = cc.plan(self.led, NOW + timedelta(minutes=5))
        self.assertIn(self.cid, p["channels"]["pushover_urgencia"]["shown"])    # o outro canal segue cobrando

    def test_encerrar_com_evidencia_encerra_todos_os_canais(self):
        cc.record_delivery(self.led, [self.cid], "pushover_urgencia", "delivered", NOW)
        cc.record_delivery(self.led, [self.cid], "telegram_direto", "delivered", NOW)
        r = cc.resolve(self.led, self.cid, "done", channel="telegram", authenticated_owner=True, now=NOW + timedelta(hours=1),
                       evidence={"kind": "titular_confirmou", "text": "liguei, feito", "bound_cid": self.cid})
        self.assertTrue(r["ok"]); self.assertEqual(r["closed_channels"], ["pushover_urgencia", "telegram_direto"])
        self.assertEqual(cc.plan(self.led, NOW + timedelta(days=2))["channels"], {})

    def test_adiamento_preserva_historico_e_exige_nova_revisao(self):
        self.assertFalse(cc.resolve(self.led, self.cid, "postpone", channel="telegram", authenticated_owner=True, now=NOW)["ok"])
        self.assertFalse(cc.resolve(self.led, self.cid, "postpone", channel="whatsapp", authenticated_owner=False, now=NOW,
                                    new_review_at=NOW + timedelta(days=1))["ok"])
        r = cc.resolve(self.led, self.cid, "postpone", channel="telegram", authenticated_owner=True, now=NOW, new_review_at=NOW + timedelta(days=2))
        self.assertTrue(r["ok"])
        c = self.led.get(self.cid)
        self.assertEqual(c["due_at"], "2026-12-04T16:15:00+00:00")                      # prazo histórico intacto
        self.assertEqual(cc.plan(self.led, NOW + timedelta(hours=3))["channels"], {})    # silenciado até a revisão
        self.assertIn(self.cid, cc.plan(self.led, NOW + timedelta(days=2, hours=1))["channels"]["pushover_urgencia"]["shown"])

    def test_digest_so_marca_o_que_foi_exibido(self):
        forn = ["padaria", "gráfica", "contador", "pedreiro", "eletricista", "dentista", "jardineiro", "marceneiro"]
        tasks = [dict(T1483, id=3000 + i, title=f"Tarefa {i}", waiting_for=f"Valmont: pagar {f}", next_action="", contact_tag="",
                      due_at="2026-12-01T10:00:00-03:00", priority="alta") for i, f in enumerate(forn)]
        cc.sync_from_tasks(self.led, tasks, NOW)
        ch = cc.plan(self.led, NOW)["channels"]["pushover_urgencia"]
        self.assertEqual(len(ch["shown"]), 5)
        self.assertGreaterEqual(len(ch["overflow"]), 3)
        cc.record_delivery(self.led, ch["shown"], "pushover_urgencia", "delivered", NOW)
        self.assertEqual(cc.plan(self.led, NOW + timedelta(hours=1))["channels"], {})        # respeita o intervalo entre resumos
        nxt = cc.plan(self.led, NOW + timedelta(hours=4))["channels"]["pushover_urgencia"]
        self.assertTrue(set(ch["overflow"]) <= set(nxt["shown"]))                     # o que não coube não foi dado como entregue

    def test_silencio_noturno(self):
        night = datetime(2026, 12, 8, 2, 0, tzinfo=UTC)  # 23:00 em Brasília
        p = cc.plan(self.led, night)
        self.assertEqual(p["channels"], {}); self.assertEqual(p["deferred"][0]["reason"], "horario_de_silencio")

    def test_covered_task_ids_para_nao_cobrar_em_dobro(self):
        self.assertEqual(cc.covered_task_ids(self.led), [1483])


class Diagnostico(unittest.TestCase):
    def test_diagnose_read_only_com_bancos_vazios(self):
        import sqlite3, tempfile, os
        d = tempfile.mkdtemp()
        t = os.path.join(d, "t.sqlite3"); c = sqlite3.connect(t)
        c.execute("create table tasks(id integer, status text, completed_at text, hidden_at text, due_at text)")
        c.executemany("insert into tasks values(?,?,?,?,?)", [(1, "aguardando_valmont", None, None, "2026-11-01T10:00:00-03:00"),
                                                              (2, "aguardando_valmont", None, None, "2026-12-06T10:00:00-03:00")]); c.commit(); c.close()
        out = cc.diagnose(t, os.path.join(d, "x.sqlite3"), os.path.join(d, "y.sqlite3"), systemctl=lambda *a: "disabled", now=NOW)
        self.assertEqual(out["supervisor_timer"]["is_enabled"], "disabled")
        self.assertEqual(out["aguardando_valmont"]["total"], 2)
        self.assertEqual(out["aguardando_valmont"]["vencidas_mais_de_3_dias_fora_da_janela_do_pushover"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)


class RevisaoAdversarial(Base):
    """Cada teste reproduz um achado da revisão independente (agente sem acesso às minhas conclusões)."""
    def n(self):
        return self.led.c.execute("select count(*) from commitments").fetchone()[0]

    def two(self, a, b):
        ING(self.led, a, "telegram", "a", NOW); ING(self.led, b, "whatsapp", "b", NOW)
        return self.n()

    def test_nomes_compostos_e_numeros_nao_fundem(self):
        for a, b in [("Preciso ligar para Ana Paula.", "Preciso ligar para Ana Clara."),
                     ("Preciso ligar para o João.", "Preciso ligar para o João Pedro."),
                     ("Preciso comprar 3 ingressos.", "Preciso comprar 5 ingressos."),
                     ("Vou pagar a parcela 1.", "Vou pagar a parcela 2."),
                     ("Preciso pagar o IPTU de 2025.", "Preciso pagar o IPTU de 2026."),
                     ("Preciso pagar a luz.", "Preciso pagar luz e água."),
                     ("Preciso comprar presente.", "Preciso comprar presente para a Ana."),
                     ("Preciso pagar o carro.", "Preciso pagar o carro novo.")]:
            self.setUp()
            self.assertEqual(self.two(a, b), 2, (a, b))

    def test_sem_pessoa_nem_objeto_so_funde_texto_identico(self):
        self.assertEqual(self.two("Preciso pagar 😀😀😀.", "preciso pagar ａａａ."), 2)

    def test_conclusao_com_texto_negado_ou_condicional_e_recusada(self):
        cid = ING(self.led, "Preciso ligar para a Maria.", "telegram", "t", NOW)["commitments"][0]["cid"]
        for txt in ("ainda não fiz", "não liguei, nada feito", "a Maria disse que fiz", "Liguei? não", "se eu fiz"):
            r = cc.resolve(self.led, cid, "done", channel="telegram", authenticated_owner=True, now=NOW, evidence={"kind": "titular_confirmou", "text": txt})
            self.assertFalse(r["ok"], txt)
        for txt in ("Será que já liguei para a Maria", "Não liguei para a Maria", "Talvez eu já tenha ligado, já liguei para a Maria?"):
            r = ING(self.led, txt, "telegram", "x" + txt[:4], NOW, authenticated_owner=True)
            self.assertFalse(any(x["applied"] for x in r["completion_signals"]), txt)
        self.assertEqual(self.led.get(cid)["state"], "open")

    def test_relato_de_terceiro_e_lazer_nao_viram_cobranca(self):
        for t in ("Ele disse: vou ligar para o cliente.", "Vou ver o jogo hoje.", "A Maria disse que vai pagar."):
            self.assertEqual(ING(self.led, t, "gpt", t[:6], NOW)["commitments"], [], t)

    def test_mas_e_ida_a_local_nao_perdem_compromisso(self):
        r = ING(self.led, "Eu não preciso ligar para ninguém, mas vou pagar a conta.", "gpt", "m1", NOW)
        self.assertEqual([x["verb"] for x in r["commitments"]], ["pagar"])
        r = ING(self.led, "Não vou mais pagar a luz, mas preciso ligar para a Maria.", "gpt", "m2", NOW)
        self.assertEqual([x["verb"] for x in r["commitments"]], ["ligar"])
        self.assertEqual(len(r["cancel_signals"]), 1)
        r = ING(self.led, "Vou ao banco e pagar a conta de luz.", "gpt", "m3", NOW)
        self.assertEqual([x["verb"] for x in r["commitments"]], ["pagar"])
        r = ING(self.led, "Vou ao mercado comprar pão.", "gpt", "m4", NOW)
        self.assertEqual([x["verb"] for x in r["commitments"]], ["comprar"])
        for t in ("Vou pra casa.", "Vou viajar amanhã.", "Vou ao médico."):
            self.assertEqual(ING(self.led, t, "gpt", t, NOW)["commitments"], [], t)

    def test_cancel_signal_localiza_o_compromisso(self):
        cid = ING(self.led, "Preciso ligar para a Maria.", "telegram", "t", NOW)["commitments"][0]["cid"]
        r = ING(self.led, "Não vou mais ligar para a Maria.", "telegram", "t2", NOW)
        self.assertEqual(r["cancel_signals"][0]["cid"], cid)
        self.assertEqual(self.led.get(cid)["state"], "open")      # cancelar exige comando explícito do titular

    def test_texto_longo_nao_some_em_silencio(self):
        r = ING(self.led, "Preciso pagar o boleto " + "x" * 1480, "gpt", "l1", NOW)
        self.assertEqual(len(r["commitments"]), 1)
        r = ING(self.led, "a" * 7000, "gpt", "l2", NOW)
        self.assertEqual(r["ignored"][0]["class"], "ignored_too_long")

    def test_titulo_confidencial_nao_vaza(self):
        t = dict(T1483, id=77, title="Confidencial: Ligar para o advogado Roberto", waiting_for="Valmont: ligar", next_action="", contact_tag="", description="")
        cc.sync_from_tasks(self.led, [t], NOW)
        txt = " ".join(v["text"] for v in cc.plan(self.led, NOW)["channels"].values())
        self.assertNotIn("Roberto", txt); self.assertIn("privado", txt)

    def test_titulo_em_title_case_nao_gera_pessoa_falsa(self):
        for title in ("Pagar Boleto do Condomínio", "Ligar para o Banco", "Enviar Relatório Mensal", "Comprar Presente"):
            self.setUp()
            t = dict(UNRELATED, id=5, title=title, status="aguardando_valmont", waiting_for="Valmont: " + title, contact_tag="", due_at="2026-12-01T10:00:00-03:00")
            cc.sync_from_tasks(self.led, [t], NOW)
            self.assertIsNone(self.led.live()[0]["person"], title)

    def test_tarefas_com_pessoas_distintas_nao_fundem_no_sync(self):
        a = dict(UNRELATED, id=1, title="Ligar para Ana Paula", status="aguardando_valmont", waiting_for="Valmont: ligar", contact_tag="Ana Paula")
        b = dict(UNRELATED, id=2, title="Ligar para Ana Clara", status="aguardando_valmont", waiting_for="Valmont: ligar", contact_tag="Ana Clara")
        cc.sync_from_tasks(self.led, [a, b], NOW)
        self.assertEqual(self.n(), 2)

    def test_ancora_na_tarefa_une_texto_e_tarefa_sem_duplicar(self):
        cc.sync_from_tasks(self.led, [T1483, T2193], NOW)                       # pessoa da tarefa: "William Anzac Men"
        e = ING(self.led, "Preciso ligar pro William.", "telegram", "t1", NOW, tasks=[T1483, T2193])["commitments"][0]
        self.assertEqual(e["status"], "merged"); self.assertEqual(self.n(), 1)   # mesma tarefa canônica = mesmo compromisso

    def test_prazo_com_mes_e_virada_de_mes(self):
        now = datetime(2026, 12, 7, 13, 0, tzinfo=UTC)
        d = lambda t, n=now: cc.parse_due(t, n)
        self.assertEqual(d("ligar dia 15 de janeiro").date().isoformat(), "2027-01-15")
        self.assertEqual(d("mês que vem dia 10").date().isoformat(), "2027-01-10")
        self.assertEqual(d("pagar dia 30", datetime(2027, 1, 31, 12, tzinfo=UTC)).date().isoformat(), "2027-03-30")  # fev não tem dia 30
        self.assertIsNotNone(d("pagar dia 31", datetime(2027, 2, 10, 12, tzinfo=UTC)))

    def test_plan_aceita_now_ingenuo(self):
        cc.sync_from_tasks(self.led, [T1483], NOW)
        cc.plan(self.led, datetime(2026, 12, 7, 13, 0))

    def test_comprovante_trivial_e_recusado(self):
        cid = cc.sync_from_tasks(self.led, [T2313], NOW, watch_ids={2313})["canonical"][0]["cid"]
        self.assertFalse(cc.resolve(self.led, cid, "done", channel="x", now=NOW, evidence={"kind": "comprovante", "ref": "x"})["ok"])
