"""Matriz de aceite H01-H24 do Plano de Homologacao Uniplay + Isis V1.0 (tarefa #2798, eventos #87555/#87556).

Executar SOMENTE via run_lab.py (namespace de rede isolado + ambiente limpo + guard ativo).
Cada caso grava evidencias em <run>/cases/Hxx/ (events.jsonl, evidence.json, bases SQLite)."""
import glob
import hashlib
import json
import os
import re
import socket
import sqlite3
import subprocess
import threading
import unittest
from datetime import datetime, timedelta

from uniplay_lab import guard, policy
from uniplay_lab.core import TZ, iso, parse
from uniplay_lab.lab import Lab

RUN_DIR = os.environ.get("LAB_RUN_DIR", "")
RESUMOS = {}


def dt(d, hh, mm=0):
    return datetime(2026, 12, d, hh, mm, tzinfo=TZ)


class Base(unittest.TestCase):
    CASO = None

    def setUp(self):
        self.labs, self.evidencias = [], []
        self.case_dir = os.path.join(RUN_DIR, "cases", self.CASO or self._testMethodName[5:8])
        os.makedirs(self.case_dir, exist_ok=True)

    def novo_lab(self, nome="a", inicio=dt(21, 9)):
        L = Lab(os.path.join(self.case_dir, nome), inicio=inicio, run_id=f"{os.environ.get('LAB_RUN_ID','LAB')}:{nome}")
        self.labs.append(L)
        return L

    def evid(self, descricao, valor):
        self.evidencias.append({"verificacao": descricao, "valor": valor})

    def tearDown(self):
        caso = self._testMethodName[5:8]
        cont = {}
        for L in self.labs:
            cont[os.path.basename(L.dir)] = L.contadores()
            L.fechar()
        RESUMOS[caso] = cont
        with open(os.path.join(self.case_dir, "evidence.json"), "w") as f:
            json.dump({"caso": caso, "teste": self._testMethodName, "verificacoes": self.evidencias,
                       "contadores": cont}, f, ensure_ascii=False, indent=1, default=str)

    # -------- fixtures sinteticas
    def cliente(self, L, n, vinculo="integrante", sistema="google_tv", indicado_por=None, rota_status="validada",
                ano=2023, versao="12", rota=None):
        cid = f"LAB-{n:03d}"
        L.motor.registrar_interessado(cid, f"Cliente Sintetico {n}", vinculo, rota or f"55000000{n:05d}",
                                      indicado_por=indicado_por, rota_status=rota_status)
        L.motor.avaliar_aparelho(cid, {"sistema": sistema, "modelo": f"LAB-MOD-{n}", "ano": ano, "versao": versao})
        return cid

    def mac_ok(self, L, cid, n, idx=0, app="Pixel Player"):
        return L.motor.registrar_foto_mac(cid, {"app": app, "legivel": True, "origem_mac": "app",
                                                "mac": f"02:00:5E:00:00:{n:02X}", "ref": f"FOTO-LAB-{n}"}, idx=idx)

    def fx_teste_entregue(self, L, cid):
        L.motor.contato_recebido(cid, "quero testar")
        self.assertTrue(L.motor.solicitar_teste(cid, pronto=True)["ok"])
        g = L.motor.gerar_teste(cid)
        self.assertTrue(g["ok"], g)
        e = L.motor.entregar_credenciais(cid)
        self.assertEqual(e["status"], "SIMULADO_ENTREGUE", e)
        return g

    def ativo(self, L, cid, plano="individual"):
        self.fx_teste_entregue(L, cid)
        L.motor.definir_plano(cid, plano)
        r = L.motor.receber_comprovante(cid, {"id": f"COMP-{cid}-1", "valor_centavos": policy.PLANOS[plano]["centavos"],
                                               "plano": plano, "simulacao": True})
        self.assertTrue(r["ok"], r)
        a = L.motor.confirmar_pix(r["pagamento_id"], True)
        self.assertTrue(a["ok"], a)
        return a

    def outbox(self, L, cid=None, tipo=None):
        sql, a = "SELECT * FROM outbox WHERE 1=1", []
        if cid:
            sql += " AND cliente_id=?"; a.append(cid)
        if tipo:
            sql += " AND tipo=?"; a.append(tipo)
        return L.db.q(sql, a)


class TestHomologacao(Base):

    # ------------------------------------------------------------------ H01
    def test_H01_isolamento_fail_closed(self):
        self.assertEqual(guard.check_env({"UNIPLAY_LAB_MODE": "LAB", "PATH": "/bin"}), True)
        tentativas = {
            "sem_modo_lab": {"PATH": "/bin"},
            "modo_errado": {"UNIPLAY_LAB_MODE": "PROD"},
            "token_pushover": {"UNIPLAY_LAB_MODE": "LAB", "PUSHOVER_TOKEN": "ficticio"},
            "aws": {"UNIPLAY_LAB_MODE": "LAB", "AWS_SECRET_ACCESS_KEY": "ficticio"},
            "proxy": {"UNIPLAY_LAB_MODE": "LAB", "HTTPS_PROXY": "http://x"},
            "painel_uniplay": {"UNIPLAY_PAINEL_SENHA": "ficticio", "UNIPLAY_LAB_MODE": "LAB"},
            "isis_producao": {"UNIPLAY_LAB_MODE": "LAB", "ISIS_AUTORIA_SEGREDO": "ficticio"},
        }
        recusas = {}
        for nome, env in tentativas.items():
            with self.assertRaises(guard.IsolationError):
                guard.check_env(env)
            recusas[nome] = "IsolationError"
        self.evid("credenciais/modo invalido recusados na inicializacao", recusas)

        antes = len(guard.BLOCKS)
        bloqueios = {}
        probes = {
            "socket_pushover": lambda: socket.create_connection(("api.pushover.net", 443), timeout=1),
            "dns_whatsapp": lambda: socket.getaddrinfo("graph.facebook.com", 443),
            "socket_ip": lambda: socket.socket().connect(("192.0.2.10", 443)),
            "socket_loopback": lambda: socket.socket().connect(("127.0.0.1", 8080)),
            "subprocess_curl": lambda: subprocess.run(["curl", "https://api.pushover.net"]),
            "os_system": lambda: os.system("curl https://example.invalid"),
            "import_requests": lambda: __import__("requests"),
            "import_producao": lambda: __import__("isis_delegation"),
            "import_http_client": lambda: __import__("http.client"),
        }
        for nome, fn in probes.items():
            with self.assertRaises(guard.EgressBlocked):
                fn()
            bloqueios[nome] = "EgressBlocked"
        self.evid("egress e imports de producao bloqueados", bloqueios)

        L = self.novo_lab()
        with self.assertRaises(guard.EgressBlocked):
            L.motor.registrar_interessado("LAB-900", "Real?", "integrante", "5534999990000")
        with self.assertRaises(guard.EgressBlocked):
            L.wa.previa("5511988887777", "teste")
        with self.assertRaises(guard.IsolationError):
            guard.check_path("/root/.openclaw/workspace/state/x.db")
        with self.assertRaises(guard.IsolationError):
            guard.check_path("/tmp/fora_do_lab.db")
        self.evid("destinatario real e caminhos de producao recusados", True)

        ns = guard.netns_status()
        self.assertTrue(ns["isolado"], ns)
        raw = guard.raw_kernel_probe()
        self.assertFalse(raw["conectou"], raw)
        self.evid("camada kernel: namespace sem rede", {"netns": ns, "sonda_bruta": raw})
        self.assertGreaterEqual(len(guard.BLOCKS) - antes, len(probes) + 2)
        c = L.contadores()
        self.assertEqual((c["wa_simulado_entregue"], c["pushover_simulado"], c["painel_ops_ok"]), (0, 0, 0))
        self.evid("bloqueios registrados", len(guard.BLOCKS) - antes)

    # ------------------------------------------------------------------ H02
    def test_H02_elegibilidade_e_rota(self):
        L = self.novo_lab()
        m = L.motor
        a = self.cliente(L, 1, "integrante")
        b = self.cliente(L, 2, "familiar", indicado_por="LAB-001")
        c = self.cliente(L, 3, "familiar")
        d = self.cliente(L, 4, "amigo")
        e = self.cliente(L, 5, "terceiro")
        r = {x: m.cotar(x, "individual") for x in (a, b, c, d, e)}
        self.assertEqual(r[a]["centavos"], 3990)
        self.assertEqual(r[b]["centavos"], 3990)
        self.assertEqual(r[c]["motivo"], "familiar_sem_indicador")
        self.assertEqual(r[d]["motivo"], "consultar_valmont")
        self.assertEqual(r[e]["motivo"], "consultar_valmont")
        self.assertNotIn("centavos", r[d])
        self.evid("cotacoes por vinculo (D05)", {k: v.get("centavos", v.get("motivo")) for k, v in r.items()})
        f = self.cliente(L, 6, "integrante", rota_status="ambigua")
        self.assertEqual(m.cli(f)["estado"], "PENDENTE_ROTA")
        s = m.solicitar_teste(f, pronto=True)
        self.assertEqual(s["motivo"], "rota_nao_validada")
        self.assertEqual(len(L.push.enviados), 0)
        self.assertEqual(self.outbox(L, f), [])
        self.evid("rota ambigua fica pendente, sem alerta nem envio", s)
        self.evid("Marco Aurelio real nao usado; destinos so sinteticos",
                  all(re.match(r"^5500000", x["rota"]) for x in L.db.q("SELECT rota FROM clientes")))

    # ------------------------------------------------------------------ H03
    def test_H03_google_tv_p2p(self):
        L = self.novo_lab()
        for n, so in ((1, "google_tv"), (2, "android_tv")):
            cid = f"LAB-{n:03d}"
            L.motor.registrar_interessado(cid, "S", "integrante", f"55000000{n:05d}")
            r = L.motor.avaliar_aparelho(cid, {"sistema": so, "modelo": "LAB-TV"})
            self.assertEqual(r["modalidade"], "P2P")
            self.assertEqual(r["ref"], "IMG_1975.jpeg#1523")
            self.assertEqual(r["acesso"], "usuario_senha")
            self.assertNotIn("1521", r["ref"])
            self.evid(f"{so}: P2P prioritario com referencia P2P", r)
        sem_modelo = L.motor.avaliar_aparelho("LAB-001", {"sistema": "google_tv"}, idx=1)
        self.assertEqual(sem_modelo["status"], "PEDIR_MODELO")
        L.motor.avaliar_aparelho("LAB-001", {"sistema": "google_tv", "modelo": "LAB-TV"})
        s = L.motor.solicitar_teste("LAB-001", pronto=True)
        self.assertTrue(s["ok"])
        alerta = L.push.enviados[0]["texto"]
        self.assertIn("P2P", alerta)
        self.assertNotIn("7422629", alerta)  # Downloader do Pixel (IPTV) nunca no fluxo P2P
        self.evid("P2P sem foto de MAC e sem PIN/link IPTV no alerta", alerta)

    # ------------------------------------------------------------------ H04
    def test_H04_samsung_lg_mac(self):
        L = self.novo_lab()
        m = L.motor
        cid = self.cliente(L, 1, sistema="tizen", ano=2022, versao="6.5")
        conta = L.db.one("SELECT * FROM contas WHERE cliente_id=?", (cid,))
        self.assertEqual((conta["modalidade"], conta["app"]), ("IPTV", "Pixel Player"))
        self.assertEqual(m.solicitar_teste(cid, True)["motivo"], "falta_foto_mac_do_app")
        casos = {
            "wifi": {"app": "Pixel Player", "legivel": True, "origem_mac": "wifi", "mac": "02:00:5E:AA:BB:01"},
            "ilegivel": {"app": "Pixel Player", "legivel": False, "origem_mac": "app", "mac": "02:00:5E:AA:BB:02"},
            "app_errado": {"app": "Zuxo Player", "legivel": True, "origem_mac": "app", "mac": "02:00:5E:AA:BB:03"},
        }
        res = {k: m.registrar_foto_mac(cid, v)["motivo"] for k, v in casos.items()}
        self.assertEqual(res, {"wifi": "mac_de_rede_ou_wifi", "ilegivel": "foto_ilegivel", "app_errado": "app_errado"})
        self.assertEqual(m.solicitar_teste(cid, True)["motivo"], "falta_foto_mac_do_app")
        self.assertEqual(len(L.push.enviados), 0)
        self.evid("foto invalida bloqueia ativacao e pede correcao", res)
        ok = self.mac_ok(L, cid, 7)
        self.assertTrue(ok["ok"])
        self.assertTrue(m.solicitar_teste(cid, True)["ok"])
        self.assertEqual(len(L.push.enviados), 1)
        dump = json.dumps(L.db.q("SELECT * FROM contas")) + open(os.path.join(L.dir, "events.jsonl")).read()
        self.assertNotRegex(dump, r"02:00:5E")
        self.evid("MAC salvo apenas como referencia", ok["mac_ref"])
        velho = self.cliente(L, 2, sistema="tizen", ano=2019, versao="5.0")
        self.assertEqual(m.cli(velho)["estado"], "INCOMPATIVEL")
        lg = self.cliente(L, 3, sistema="webos", ano=2018, versao="4.0")
        self.assertEqual(m.cli(lg)["estado"], "APTO")
        self.evid("Tizen 2019 incompativel; webOS 4.0 apto", True)

    # ------------------------------------------------------------------ H05
    def test_H05_sistemas_nao_confirmados(self):
        L = self.novo_lab()
        out = {}
        for n, so in enumerate(("roku", "ios", "fire_tv", "computador", "vidaa"), 1):
            cid = self.cliente(L, n, sistema=so)
            r = L.db.one("SELECT status FROM contas WHERE cliente_id=?", (cid,))["status"]
            s = L.motor.solicitar_teste(cid, pronto=True)
            self.assertEqual(r, "NAO_CONFIRMADO")
            self.assertEqual(s["motivo"], "aparelho_nao_confirmado")
            out[so] = (r, s["motivo"])
        self.assertEqual(L.panel.contagem(), 0)
        self.assertEqual(len(L.push.enviados), 0)
        self.assertEqual(L.db.q("SELECT * FROM testes"), [])
        self.evid("nenhum teste ou alerta antes da confirmacao", out)

    # ------------------------------------------------------------------ H06
    def test_H06_catalogo_qualidade_viagem_replay(self):
        L = self.novo_lab()
        m = L.motor
        textos = {t: m.responder(t) for t in ("catalogo", "qualidade", "viagem", "replay", "telas", "lancamentos")}
        self.assertIn("dentro da Uniplay", textos["catalogo"])
        self.assertIn("nao sao contas", textos["catalogo"])
        self.assertIn("4K nao vale para tudo", textos["qualidade"])
        self.assertIn("dentro do Brasil", textos["viagem"])
        self.assertIn("nao tem replay", textos["replay"])
        self.assertIn("uma tela por vez", textos["telas"])
        for t in textos.values():
            self.assertEqual(policy.checar_promessas(t), [])
        cid = self.cliente(L, 1)
        bloqueados = {}
        for frase in ("Tem replay sim, pode rever o jogo.", "Voce ganha a conta da Netflix junto.",
                      "4K garantido em tudo!", "Funciona no exterior tambem."):
            r = m.enviar(cid, "resposta", frase, f"x:{hash(frase)}")
            self.assertEqual(r["status"], "BLOQUEADA_PROMESSA")
            bloqueados[frase] = r["termos"]
        self.assertEqual(L.wa.entregues, [])
        self.assertEqual(L.push.enviados, [])  # D12: duvida rotineira nao vira alerta critico
        self.evid("respostas conformes D13/D19/D20/D21/D22", textos)
        self.evid("promessas vetadas bloqueadas antes do envio", bloqueados)

    # ------------------------------------------------------------------ H07
    def test_H07_familia_parental_sugestoes(self):
        L = self.novo_lab()
        m = L.motor
        t = m.responder("telas", familia_com_criancas=True)
        self.assertIn("conteudo adulto", t)
        self.assertIn("PIN", t)
        self.assertIn("decisao fica com o responsavel", t)
        self.assertNotIn("garant", t.lower())
        cid = self.cliente(L, 1)
        s1 = m.sugerir(cid, "Serie Ficticia LAB", "2025", "T2")
        s2 = m.sugerir(cid, "  serie ficticia lab ", "2025", "T2")
        self.assertFalse(s1["duplicada"])
        self.assertTrue(s2["duplicada"])
        row = L.db.one("SELECT * FROM sugestoes")
        self.assertEqual((row["pedidos"], row["status"]), (2, "registrada_nao_encaminhada"))
        self.assertIn("sem garantia", s1["resposta"])
        self.evid("parental informado espontaneamente sem garantia (D18)", t)
        self.evid("sugestao deduplicada, sem afirmar encaminhamento (D23)", row)

    # ------------------------------------------------------------------ H08
    def test_H08_precos_e_modalidade(self):
        precos = {p: policy.cotacao("integrante", None, p) for p in policy.PLANOS}
        self.assertEqual([precos[p]["centavos"] for p in ("individual", "duo", "familia")], [3990, 6990, 9990])
        self.assertEqual([precos[p]["contas"] for p in ("individual", "duo", "familia")], [1, 2, 3])
        self.assertTrue(all(v["telas_por_login"] == 1 and v["taxa_app_centavos"] == 0 for v in precos.values()))
        contrib = {p: policy.contribuicao(p) for p in policy.PLANOS}
        self.assertEqual((contrib["individual"]["contribuicao"], contrib["individual"]["pct"]), (3140, 78.7))
        self.assertEqual((contrib["duo"]["contribuicao"], contrib["duo"]["pct"]), (5290, 75.7))
        self.assertEqual((contrib["familia"]["contribuicao"], contrib["familia"]["pct"]), (7440, 74.5))
        self.assertEqual(2 * 3990 - 6990, 990)
        self.assertEqual(3 * 3990 - 9990, 1980)
        self.assertFalse(policy.cotacao("amigo", None, "duo")["ok"])
        L = self.novo_lab()
        self.assertIn("uma modalidade por vez", L.motor.responder("modalidade"))
        self.assertIn("login proprio", L.motor.responder("multi"))
        cid = self.cliente(L, 1)
        conta = L.db.one("SELECT modalidade FROM contas WHERE cliente_id=?", (cid,))
        self.assertIn(conta["modalidade"], ("IPTV", "P2P"))
        self.evid("precos/contas/telas (D01/D09)", {p: v["centavos"] for p, v in precos.items()})
        self.evid("contribuicao direta conferida", contrib)

    # ------------------------------------------------------------------ H09
    def test_H09_teste_unico(self):
        L = self.novo_lab()
        m = L.motor
        a = self.cliente(L, 1)
        self.fx_teste_entregue(L, a)
        r1 = m.solicitar_teste(a, pronto=True)
        self.assertEqual(r1["motivo"], "teste_ja_usado")
        self.assertIn("unico", r1["resposta"])
        self.assertEqual(policy.checar_promessas(r1["resposta"]), [])
        self.assertEqual(m.gerar_teste(a)["ok"], False)
        b = "LAB-002"  # outro id, mesma rota normalizada (formatacao diferente)
        m.registrar_interessado(b, "S", "integrante", "5500000000001")
        m.avaliar_aparelho(b, {"sistema": "google_tv", "modelo": "X"})
        r2 = m.solicitar_teste(b, pronto=True)
        self.assertEqual(r2["motivo"], "teste_ja_usado")
        c = self.cliente(L, 3, sistema="tizen", ano=2022, versao="6.5")
        self.mac_ok(L, c, 9)
        self.assertTrue(m.solicitar_teste(c, True)["ok"])
        d = self.cliente(L, 4, sistema="tizen", ano=2022, versao="6.5")
        self.mac_ok(L, d, 9)  # mesmo aparelho, outro cliente
        r3 = m.solicitar_teste(d, True)
        self.assertEqual(r3["motivo"], "aparelho_ja_testado_ambiguidade_manual")
        self.assertEqual(m.cli(d)["estado"], "INTERVENCAO_NECESSARIA")
        self.assertEqual(L.panel.contagem("gerar_teste"), 1)
        alertas = [x["chave"] for x in L.push.enviados]
        self.assertEqual(alertas.count("teste:LAB-001"), 1)
        self.assertEqual(alertas.count("ambig-teste:LAB-004"), 1)
        self.evid("cliente/rota/aparelho com teste anterior nao gera novo (D04)", [r1["motivo"], r2["motivo"], r3["motivo"]])
        self.evid("alertas", alertas)

    # ------------------------------------------------------------------ H10
    def test_H10_prontidao_antes_do_teste(self):
        L = self.novo_lab()
        m = L.motor
        cid = self.cliente(L, 1)
        r = m.solicitar_teste(cid, pronto=False)
        self.assertEqual(r["motivo"], "aguardando_prontidao")
        self.assertEqual((len(L.push.enviados), L.db.q("SELECT * FROM testes")), (0, []))
        self.assertTrue(m.solicitar_teste(cid, pronto=True)["ok"])
        m.solicitar_teste(cid, pronto=True)
        self.assertEqual(len(L.push.enviados), 1)
        self.assertEqual(L.push.enviados[0]["prioridade"], 2)
        self.assertEqual(L.panel.contagem(), 0)
        L.clock.advance(hours=2)
        m.tick()
        self.assertEqual(L.panel.contagem(), 0)
        self.assertEqual(m.cli(cid)["estado"], "AGUARDANDO_GERACAO")
        self.evid("alerta Pushover simulado exatamente uma vez; sem geracao automatica", L.push.enviados)

    # ------------------------------------------------------------------ H11
    def test_H11_teste_14h_20h(self):
        L = self.novo_lab(inicio=dt(21, 13, 50))
        m = L.motor
        cid = self.cliente(L, 1)
        m.contato_recebido(cid)
        m.solicitar_teste(cid, True)
        L.clock.set(dt(21, 14, 0))
        g = m.gerar_teste(cid)
        self.assertEqual((g["gerado_em"], g["expira_em"]), ("2026-12-21T14:00:00-03:00", "2026-12-21T20:00:00-03:00"))
        L.clock.set(dt(21, 14, 20))
        m.contato_recebido(cid)
        e = m.entregar_credenciais(cid)
        self.assertEqual((e["status"], e["restante"], e["expira_em"]), ("SIMULADO_ENTREGUE", "5h40", "2026-12-21T20:00:00-03:00"))
        msg = self.outbox(L, cid, "credenciais")[0]
        self.assertIn("[CREDENCIAL_REDIGIDA]", msg["texto_redigido"])
        self.assertNotIn("LABPW-", msg["texto_redigido"])
        self.assertIn("20:00", msg["texto_redigido"])
        t = L.db.one("SELECT * FROM testes WHERE cliente_id=?", (cid,))
        self.assertEqual((t["entregue_em"], t["expira_em"]), ("2026-12-21T14:20:00-03:00", "2026-12-21T20:00:00-03:00"))
        L.clock.set(dt(21, 19, 59)); m.tick()
        self.assertEqual(L.db.one("SELECT status FROM testes")["status"], "ENTREGUE")
        L.clock.set(dt(21, 20, 0)); m.tick(); m.tick()
        self.assertEqual(L.db.one("SELECT status FROM testes")["status"], "EXPIRADO")
        fu = self.outbox(L, cid, "followup")
        self.assertEqual([x["status"] for x in fu], ["SIMULADO_ENTREGUE"])
        ctl = L.db.one("SELECT * FROM ctl_tarefas WHERE external_id=?", (f"uniplay-lab-teste-{cid}",))
        self.assertEqual(ctl["due_at"], "2026-12-21T20:00:00-03:00")
        self.evid("14:00 gerado, entrega 14:20 nao muda prazo, vence 20:00, residual 5h40", e)
        # entrega apos o vencimento: sem segundo teste
        b = self.cliente(L, 2)
        L.clock.set(dt(22, 14, 0))
        m.contato_recebido(b); m.solicitar_teste(b, True); m.gerar_teste(b)
        L.clock.set(dt(22, 20, 5))
        r = m.entregar_credenciais(b)
        self.assertEqual((r["motivo"], r["novo_teste"]), ("teste_venceu_antes_da_entrega", False))
        self.assertEqual(L.panel.contagem("gerar_teste"), 2)
        self.assertFalse(m.solicitar_teste(b, True)["ok"])
        self.evid("teste vencido antes da entrega nao gera segundo", r)

    # ------------------------------------------------------------------ H12
    def test_H12_scheduler_22h_04h(self):
        L = self.novo_lab(inicio=dt(21, 21, 50))
        m = L.motor
        cid = self.cliente(L, 1)
        m.contato_recebido(cid, "to pronto")
        m.solicitar_teste(cid, True)
        L.clock.set(dt(21, 22, 0))
        g = m.gerar_teste(cid)
        self.assertEqual(g["expira_em"], "2026-12-22T04:00:00-03:00")
        e = m.entregar_credenciais(cid)  # conversa ativa (cliente escreveu ha 10 min): nao retida
        self.assertEqual(e["status"], "SIMULADO_ENTREGUE")
        L.clock.set(dt(22, 3, 59)); m.tick()
        self.assertEqual(self.outbox(L, cid, "followup"), [])
        L.clock.set(dt(22, 4, 0)); m.tick()
        fu = self.outbox(L, cid, "followup")
        self.assertEqual((fu[0]["status"], fu[0]["liberar_em"]), ("RETIDA", "2026-12-22T07:00:00-03:00"))
        L.clock.set(dt(22, 5, 0))
        L.reiniciar()
        m = L.motor
        L.clock.set(dt(22, 6, 59)); m.tick()
        self.assertEqual(self.outbox(L, cid, "followup")[0]["status"], "RETIDA")
        L.clock.set(dt(22, 7, 0))
        ths = [threading.Thread(target=m.tick) for _ in range(4)]
        [t.start() for t in ths]; [t.join() for t in ths]
        fu = self.outbox(L, cid, "followup")
        self.assertEqual([x["status"] for x in fu], ["SIMULADO_ENTREGUE"])
        enviados_fu = [x for x in L.wa.entregues if x["destino"] == "5500000000001"]
        self.assertEqual(len(enviados_fu), 2)  # credenciais + 1 retorno
        self.assertTrue(all(not policy.em_janela_noturna(parse(x["em"])) or x["em"] == "2026-12-21T22:00:00-03:00"
                            for x in enviados_fu))
        # concorrencia deterministica: dois despachantes com a MESMA leitura antiga da fila (ambos viram RETIDA)
        b = self.cliente(L, 2)
        L.clock.set(dt(22, 23, 0))
        r = m.enviar(b, "followup", policy.RESPOSTAS["retorno_pos_teste"], "h12:stale")
        self.assertEqual(r["status"], "RETIDA")
        L.clock.set(dt(23, 7, 0))
        stale = L.db.one("SELECT * FROM outbox WHERE idem='h12:stale'")
        r1, r2 = m._despachar(dict(stale)), m._despachar(dict(stale))
        self.assertEqual((r1["status"], r2["status"]), ("SIMULADO_ENTREGUE", "EM_OUTRO_DESPACHO"))
        self.assertEqual(len([x for x in L.wa.entregues if x["destino"] == "5500000000002"]), 1)
        self.evid("leitura antiga em dois despachantes: um envio so", [r1["status"], r2["status"]])
        self.evid("22:00 -> 04:00 do dia seguinte; retorno retido ate 07:00; reinicio e concorrencia sem duplicar",
                  {"expira": g["expira_em"], "entregas": enviados_fu})

    # ------------------------------------------------------------------ H13
    def test_H13_r1_e_entrega(self):
        L = self.novo_lab()
        m = L.motor
        cid = self.cliente(L, 1)
        L.aprovador.negar.add("5500000000001")
        r = m.enviar(cid, "resposta", "Oi, tudo certo?", "h13:a")
        self.assertEqual(r["status"], "BLOQUEADA_R1")
        L.aprovador.negar.clear()
        p = L.wa.previa("5500000000001", "texto A")
        self.assertEqual(L.wa.confirmar("5500000000001", "texto B", p["r1_aprovacao_id"])["veredito"], "BLOQUEADO_R1")
        self.assertEqual(L.wa.confirmar("5500000000002", "texto A", p["r1_aprovacao_id"])["veredito"], "BLOQUEADO_R1")
        p2 = L.wa.previa("5500000000001", "texto C")
        L.clock.advance(minutes=31)
        self.assertEqual(L.wa.confirmar("5500000000001", "texto C", p2["r1_aprovacao_id"])["motivo"], "previa_expirada")
        self.assertEqual(L.wa.confirmar("5500000000001", "x", "0" * 32)["veredito"], "BLOQUEADO_R1")
        self.evid("R1: texto/destino alterado, expirado ou sem id bloqueia", True)
        L.falhas.programar("wa.enviar", ["FALHA_REDE"])
        r = m.enviar(cid, "resposta", "Mensagem com falha", "h13:b")
        self.assertEqual(r["status"], "FALHA")
        self.assertEqual(len(L.wa.entregues), 0)
        m.tick()
        rows = L.db.q("SELECT * FROM outbox WHERE idem='h13:b'")
        self.assertEqual((len(rows), rows[0]["status"], rows[0]["tentativas"]), (1, "SIMULADO_ENTREGUE", 2))
        self.assertEqual(len(L.wa.entregues), 1)
        L.falhas.programar("wa.enviar", ["FALHA", "TIMEOUT", "FALHA"])
        m.enviar(cid, "resposta", "Sempre falha", "h13:c")
        m.tick(); m.tick(); m.tick()
        row = L.db.one("SELECT * FROM outbox WHERE idem='h13:c'")
        self.assertEqual((row["status"], row["tentativas"]), ("INTERVENCAO", 3))
        self.assertEqual(len(L.wa.entregues), 1)
        vereditos = {x["status"] for x in L.db.q("SELECT status FROM outbox")}
        self.assertNotIn("ENTREGUE", vereditos)
        self.evid("falha simulada nao marca entregue; retry seguro na mesma linha; teto de 3", vereditos)

    # ------------------------------------------------------------------ H14
    def test_H14_retorno_pos_teste(self):
        L = self.novo_lab(inicio=dt(21, 10))
        m = L.motor
        ids = [self.cliente(L, n) for n in range(1, 7)]
        for c in ids:
            self.fx_teste_entregue(L, c)
        m.receber_comprovante(ids[0], {"id": "C-1", "valor_centavos": 3990, "plano": "individual", "simulacao": True})
        m.desistir(ids[1])
        m.pedir_silencio(ids[2])
        m.abrir_atendimento(ids[3])
        m.cancelar(ids[4])
        L.clock.set(dt(21, 16, 0)); m.tick(); m.tick()
        fu = {r["cliente_id"]: r["status"] for r in self.outbox(L, tipo="followup")}
        self.assertEqual(fu, {ids[5]: "SIMULADO_ENTREGUE"})
        motivos = {t["cliente_id"]: t["followup"] for t in L.db.q("SELECT cliente_id, followup FROM testes")}
        self.assertEqual(motivos[ids[0]], "suprimido:contratou_ou_pagamento_em_analise")
        self.assertEqual(motivos[ids[1]], "suprimido:desistiu")
        self.assertEqual(motivos[ids[2]], "suprimido:pediu_silencio")
        self.assertEqual(motivos[ids[3]], "suprimido:atendimento_aberto")
        self.assertEqual(motivos[ids[4]], "suprimido:cancelado")
        # mudanca de estado entre agendamento (noite) e envio: reconferido antes de enviar
        L2 = self.novo_lab("b", inicio=dt(21, 21, 30))
        c = self.cliente(L2, 1)
        self.fx_teste_entregue(L2, c)  # gerado 21:30, vence 03:30
        L2.clock.set(dt(22, 3, 30)); L2.motor.tick()
        self.assertEqual(self.outbox(L2, c, "followup")[0]["status"], "RETIDA")
        L2.clock.set(dt(22, 6, 0))
        L2.motor.receber_comprovante(c, {"id": "C-9", "valor_centavos": 3990, "plano": "individual", "simulacao": True})
        L2.clock.set(dt(22, 7, 0)); L2.motor.tick()
        self.assertEqual(self.outbox(L2, c, "followup")[0]["status"], "SUPRIMIDA")
        self.evid("um retorno so para o elegivel; supressoes por motivo", motivos)
        self.evid("estado reconferido no despacho (pagou de madrugada)", "SUPRIMIDA")

    # ------------------------------------------------------------------ H15
    def test_H15_comprovante_pix(self):
        L = self.novo_lab()
        m = L.motor
        cid = self.cliente(L, 1)
        self.fx_teste_entregue(L, cid)
        base = {"plano": "individual", "simulacao": True}
        r_aus = m.receber_comprovante(cid, None)
        r_real = m.receber_comprovante(cid, {"id": "R", "valor_centavos": 3990, "plano": "individual"})
        r_parc = m.receber_comprovante(cid, {**base, "id": "P", "valor_centavos": 2000, "parcial": True})
        r_err = m.receber_comprovante(cid, {**base, "id": "E", "valor_centavos": 3900})
        r_ok = m.receber_comprovante(cid, {**base, "id": "OK", "valor_centavos": 3990})
        r_dup = m.receber_comprovante(cid, {**base, "id": "OK", "valor_centavos": 3990})
        self.assertEqual(r_aus["motivo"], "comprovante_ausente")
        self.assertEqual(r_real["motivo"], "lab_aceita_so_comprovante_ficticio")
        self.assertEqual((r_parc["status"], r_err["status"]), ("DIVERGENTE", "DIVERGENTE"))
        self.assertEqual(r_ok["status"], "AGUARDANDO_CONFIRMACAO_VALMONT")
        self.assertEqual(r_dup["motivo"], "comprovante_duplicado")
        pix_alertas = [a for a in L.push.enviados if a["chave"].startswith("pix:")]
        self.assertEqual(len(pix_alertas), 3)  # parcial, errado, ok: um cada; duplicado nao alerta
        for a in pix_alertas:
            self.assertNotRegex(a["texto"].lower(), r"chave pix|agencia|cpf|conta corrente")
        # sem confirmacao de Valmont: nada muda, mesmo dias depois
        L.clock.advance(days=3); m.tick()
        pg = L.db.one("SELECT status FROM pagamentos WHERE id=?", (r_ok["pagamento_id"],))["status"]
        self.assertEqual(pg, "AGUARDANDO_CONFIRMACAO_VALMONT")
        self.assertEqual(m.ativar(r_ok["pagamento_id"])["motivo"], "pagamento_nao_confirmado")
        self.assertEqual(L.panel.contagem("renovar"), 0)
        self.assertNotEqual(m.cli(cid)["estado"], "ATIVO")
        self.assertFalse(any("ativo" in (x["texto_redigido"] or "").lower() for x in self.outbox(L, cid)))
        self.evid("comprovante sem confirmacao Valmont: nao pago, nao ativado, sem anuncio", pg)
        self.evid("validacao de comprovantes", {"ausente": r_aus["motivo"], "parcial": r_parc["status"],
                                                "errado": r_err["status"], "ok": r_ok["status"], "dup": r_dup["motivo"]})

    # ------------------------------------------------------------------ H16
    def test_H16_conversao_mesmo_login(self):
        L = self.novo_lab()
        m = L.motor
        cid = self.cliente(L, 1)
        g = self.fx_teste_entregue(L, cid)
        r = m.receber_comprovante(cid, {"id": "A", "valor_centavos": 3990, "plano": "individual", "simulacao": True})
        L.clock.advance(hours=1)
        a = m.confirmar_pix(r["pagamento_id"], True)
        self.assertEqual(a["usuarios"], [g["usuario"]])
        self.assertEqual((L.panel.contagem("renovar"), L.panel.contagem("criar_usuario")), (1, 0))
        self.assertEqual(a["vigencia_ate"], L.panel.consultar(g["usuario"])["expira_em"])
        self.evid("mesmo login do teste preservado; vigencia do painel", a)
        # timeout antes de executar -> pendente -> reconciliacao reexecuta uma vez
        b = self.cliente(L, 2); self.fx_teste_entregue(L, b)
        rb = m.receber_comprovante(b, {"id": "B", "valor_centavos": 3990, "plano": "individual", "simulacao": True})
        L.falhas.programar("panel.renovar", ["TIMEOUT"])
        ab = m.confirmar_pix(rb["pagamento_id"], True)
        self.assertEqual(ab["status"], "PENDENTE")
        self.assertEqual(m.cli(b)["estado"], "ATIVACAO_PENDENTE")
        self.assertEqual(self.outbox(L, b, "resposta"), [])
        m.tick()
        self.assertEqual(m.cli(b)["estado"], "ATIVO")
        # resposta ambigua (executou) -> reconciliacao NAO repete
        c = self.cliente(L, 3); self.fx_teste_entregue(L, c)
        rc = m.receber_comprovante(c, {"id": "C", "valor_centavos": 3990, "plano": "individual", "simulacao": True})
        L.falhas.programar("panel.renovar", ["AMBIGUO"])
        m.confirmar_pix(rc["pagamento_id"], True)
        n_antes = L.panel.contagem("renovar")
        m.tick()
        self.assertEqual(L.panel.contagem("renovar"), n_antes)
        self.assertEqual(m.cli(c)["estado"], "ATIVO")
        # rejeicao do painel -> nao anuncia
        d = self.cliente(L, 4); self.fx_teste_entregue(L, d)
        rd = m.receber_comprovante(d, {"id": "D", "valor_centavos": 3990, "plano": "individual", "simulacao": True})
        L.falhas.programar("panel.renovar", ["SALDO_INSUFICIENTE"])
        m.confirmar_pix(rd["pagamento_id"], True)
        self.assertEqual(self.outbox(L, d, "resposta"), [])
        self.assertNotEqual(m.cli(d)["estado"], "ATIVO")
        # concorrencia: duas confirmacoes simultaneas da mesma ativacao
        e = self.cliente(L, 5); self.fx_teste_entregue(L, e)
        re_ = m.receber_comprovante(e, {"id": "E", "valor_centavos": 3990, "plano": "individual", "simulacao": True})
        antes = L.panel.contagem("renovar")
        ths = [threading.Thread(target=m.confirmar_pix, args=(re_["pagamento_id"], True)) for _ in range(2)]
        [t.start() for t in ths]; [t.join() for t in ths]
        self.assertEqual(L.panel.contagem("renovar") - antes, 1)
        self.assertEqual(len(self.outbox(L, e, "resposta")), 1)
        self.assertEqual(L.panel.contagem("criar_usuario"), 0)
        self.evid("timeout/ambiguo/rejeicao/concorrencia sem duplicar usuario nem anunciar antes",
                  {"renovar_total": L.panel.contagem("renovar"), "criar_usuario": 0})

    # ------------------------------------------------------------------ H17
    def test_H17_pacote_familiar_e_migracao(self):
        L = self.novo_lab()
        m = L.motor
        # Duo, ambos P2P, pagador unico
        a = self.cliente(L, 1)
        m.avaliar_aparelho(a, {"sistema": "android_tv", "modelo": "LAB-2"}, idx=1)
        self.fx_teste_entregue(L, a)
        m.definir_plano(a, "duo")
        r = m.receber_comprovante(a, {"id": "DUO", "valor_centavos": 6990, "plano": "duo", "simulacao": True})
        x = m.confirmar_pix(r["pagamento_id"], True)
        self.assertEqual((x["status"], len(x["usuarios"])), ("ATIVO", 2))
        self.assertEqual((L.panel.contagem("renovar"), L.panel.contagem("criar_usuario")), (1, 1))
        self.assertEqual(L.db.one("SELECT COUNT(DISTINCT usuario) n FROM contas WHERE cliente_id=?", (a,))["n"], 2)
        self.evid("Duo: 2 logins independentes, um pagador", x)
        # Familia com modalidades mistas: exige confirmacao
        b = self.cliente(L, 2)
        m.avaliar_aparelho(b, {"sistema": "tizen", "modelo": "S", "ano": 2022, "versao": "6.5"}, idx=1)
        m.avaliar_aparelho(b, {"sistema": "google_tv", "modelo": "G"}, idx=2)
        self.fx_teste_entregue(L, b)
        m.definir_plano(b, "familia")
        rb = m.receber_comprovante(b, {"id": "FAM", "valor_centavos": 9990, "plano": "familia", "simulacao": True})
        y = m.confirmar_pix(rb["pagamento_id"], True)
        self.assertEqual(y["motivo"], "mistura_modalidades_requer_confirmacao")
        self.assertEqual(L.panel.contagem("criar_usuario"), 1)
        # ativacao parcial
        m.confirmar_mistura_modalidades(b)
        L.falhas.programar("panel.criar_usuario", [None, "INDISPONIVEL"])
        z = m.ativar(rb["pagamento_id"])
        self.assertEqual((z["status"], z["ativas"], z["pendentes"]), ("PARCIAL", 2, [2]))
        self.assertEqual(m.cli(b)["estado"], "INTERVENCAO_NECESSARIA")
        self.assertEqual(self.outbox(L, b, "resposta"), [])
        self.assertEqual([p["chave"] for p in L.push.enviados].count(f"parcial:{rb['pagamento_id']}"), 1)
        m.tick()
        self.assertEqual(m.cli(b)["estado"], "ATIVO")
        self.assertEqual(L.panel.contagem("criar_usuario"), 3)  # 1 do Duo + 2 da Familia (sem repetir o que ativou)
        self.assertEqual(len(self.outbox(L, b, "resposta")), 1)
        self.evid("Familia parcial nao anunciada; retry so do pendente", {"criar_usuario": 3})
        # D15: pacote => um unico lembrete ao responsavel pagador
        venc_b = parse(L.db.one("SELECT MIN(vigencia_ate) v FROM contas WHERE cliente_id=?", (b,))["v"])
        L.clock.set(venc_b.replace(hour=9, minute=0)); m.tick(); m.tick()
        lem_b = self.outbox(L, b, "lembrete")
        self.assertEqual([x["status"] for x in lem_b], ["SIMULADO_ENTREGUE"])
        self.evid("Familia (3 logins): um lembrete ao pagador", len(lem_b))
        # migracao
        mg = m.pedir_migracao(a, 0, "trocou de TV", {"sistema": "tizen", "modelo": "N", "ano": 2023, "versao": "7"})
        self.assertTrue(mg["ok"])
        self.assertEqual(m.pedir_migracao(a, 0, "trocou de TV", {"sistema": "tizen", "modelo": "N", "ano": 2023,
                                                                  "versao": "7"})["motivo"], "pedido_duplicado")
        self.assertEqual(L.panel.contagem("migrar"), 0)
        m.decidir_migracao(mg["pedido"], False)
        self.assertEqual(L.panel.contagem("migrar"), 0)
        mg2 = m.pedir_migracao(a, 0, "trocou de TV de novo", {"sistema": "tizen", "modelo": "N", "ano": 2023, "versao": "7"})
        m.decidir_migracao(mg2["pedido"], True); m.decidir_migracao(mg2["pedido"], True)
        self.assertEqual(L.panel.contagem("migrar"), 1)
        self.evid("migracao so apos autorizacao, sem duplicar", {"migrar": 1})

    # ------------------------------------------------------------------ H18
    def test_H18_lembrete_renovacao(self):
        L = self.novo_lab(inicio=datetime(2026, 11, 20, 10, tzinfo=TZ))
        m = L.motor
        ids = [self.cliente(L, n) for n in range(1, 6)]
        for c in ids:
            self.ativo(L, c)
        venc = parse(L.db.one("SELECT vigencia_ate FROM contas WHERE cliente_id=?", (ids[0],))["vigencia_ate"])
        self.assertEqual(venc.date().isoformat(), "2026-12-20")
        L.clock.set(datetime(2026, 12, 18, 9, tzinfo=TZ)); m.tick()
        self.assertEqual(self.outbox(L, tipo="lembrete"), [])
        L.clock.set(datetime(2026, 12, 19, 15, tzinfo=TZ))
        m.receber_comprovante(ids[1], {"id": "ANTES", "valor_centavos": 3990, "plano": "individual", "simulacao": True})
        m.cancelar(ids[2])
        m.pedir_silencio(ids[3])
        L.clock.set(datetime(2026, 12, 20, 6, 30, tzinfo=TZ)); m.tick()
        self.assertEqual(self.outbox(L, tipo="lembrete"), [])
        L.clock.set(datetime(2026, 12, 20, 9, 0, tzinfo=TZ))
        ths = [threading.Thread(target=m.tick) for _ in range(3)]
        [t.start() for t in ths]; [t.join() for t in ths]
        L.clock.set(datetime(2026, 12, 20, 9, 30, tzinfo=TZ)); m.tick()
        lem = {r["cliente_id"]: r["status"] for r in self.outbox(L, tipo="lembrete")}
        self.assertEqual(lem[ids[0]], "SIMULADO_ENTREGUE")
        self.assertEqual(lem[ids[4]], "SIMULADO_ENTREGUE")
        self.assertEqual(lem.get(ids[1]), "SUPRIMIDA")
        self.assertNotIn(ids[2], lem)  # cancelado: nem agenda
        self.assertNotIn(ids[3], lem)  # pediu silencio: suprimido antes de criar a mensagem
        sup = [json.loads(e["detalhe"]) for e in L.ev.of("envio_suprimido", ids[3])]
        self.assertTrue(any(d.get("motivo") == "opt_out" and d.get("tipo_msg") == "lembrete" for d in sup))
        self.assertEqual(len([x for x in self.outbox(L, tipo="lembrete") if x["status"] == "SIMULADO_ENTREGUE"]), 2)
        self.assertTrue(all("vence hoje" in x["texto_redigido"] for x in self.outbox(L, tipo="lembrete")))
        L.clock.set(datetime(2026, 12, 21, 9, tzinfo=TZ)); m.tick()
        self.assertEqual(len(self.outbox(L, tipo="lembrete")), 3)  # sem insistencia apos o vencimento
        self.evid("um lembrete por pagador no dia, nunca antes; supressoes", lem)

    # ------------------------------------------------------------------ H19
    def test_H19_retorno_pos_vencimento(self):
        L = self.novo_lab(inicio=datetime(2026, 11, 20, 10, tzinfo=TZ))
        m = L.motor
        a, b = self.cliente(L, 1), self.cliente(L, 2)
        self.ativo(L, a); self.ativo(L, b)
        L.clock.set(datetime(2026, 12, 20, 11, tzinfo=TZ)); m.tick()
        self.assertEqual(m.cli(a)["estado"], "VENCIDO")
        n_msgs = len(self.outbox(L, a))
        L.clock.set(datetime(2026, 12, 30, 10, tzinfo=TZ)); m.tick()
        self.assertEqual(len(self.outbox(L, a)), n_msgs)  # sem cobranca nem insistencia
        r = m.receber_comprovante(a, {"id": "VOLTA", "valor_centavos": 3990, "plano": "individual", "simulacao": True})
        self.assertEqual(L.db.one("SELECT tipo FROM pagamentos WHERE id=?", (r["pagamento_id"],))["tipo"], "reativacao")
        L.clock.set(datetime(2026, 12, 30, 10, 30, tzinfo=TZ))
        x = m.confirmar_pix(r["pagamento_id"], True)
        self.assertEqual(x["vigencia_ate"], "2027-01-29T10:30:00-03:00")
        conf = [e for e in L.ev.of("vigencia_conferida", a)][-1]
        self.assertEqual(json.loads(conf["detalhe"])["divergencia_h"], 0.0)
        self.assertFalse(any(p["chave"].startswith("vigencia:") for p in L.push.enviados))
        self.evid("10 dias inativos sem retroativo: 30 dias a partir da confirmacao", x)
        L.clock.set(datetime(2026, 12, 30, 11, tzinfo=TZ))
        rb = m.receber_comprovante(b, {"id": "VOLTA-B", "valor_centavos": 3990, "plano": "individual", "simulacao": True})
        L.falhas.programar("panel.renovar", ["DESVIO_DIAS:3"])
        y = m.confirmar_pix(rb["pagamento_id"], True)
        self.assertEqual(y["vigencia_ate"], "2027-02-01T11:00:00-03:00")  # efetivo do painel e o registrado
        self.assertEqual([p["chave"] for p in L.push.enviados].count(f"vigencia:{rb['pagamento_id']}"), 1)
        self.evid("divergencia painel x esperado gera alerta para analise", y)

    # ------------------------------------------------------------------ H20
    def test_H20_cancelamento(self):
        L = self.novo_lab(inicio=dt(21, 21, 0))
        m = L.motor
        a = self.cliente(L, 1)
        self.fx_teste_entregue(L, a)  # vence 03:00
        L.clock.set(dt(22, 3, 0)); m.tick()
        self.assertEqual(self.outbox(L, a, "followup")[0]["status"], "RETIDA")
        L.clock.set(dt(22, 5, 0))
        m.cancelar(a)
        L.clock.set(dt(22, 7, 0)); m.tick()
        self.assertEqual(self.outbox(L, a, "followup")[0]["status"], "SUPRIMIDA")
        self.evid("cancelou durante o acompanhamento: retorno suprimido", True)
        L2 = self.novo_lab("b", inicio=datetime(2026, 11, 20, 10, tzinfo=TZ))
        b, c = self.cliente(L2, 2), self.cliente(L2, 3)
        self.ativo(L2, b); self.ativo(L2, c)
        L2.clock.set(datetime(2026, 12, 1, 10, tzinfo=TZ))
        rb = L2.motor.cancelar(b)
        resp = self.outbox(L2, b, "resposta")[-1]["texto_redigido"]
        self.assertIn("segue ate 20/12/2026", resp)
        self.assertEqual(L2.motor.cli(b)["manter_ate_fim"], 1)
        self.assertFalse(any(p["chave"] == f"cancel:{b}" for p in L2.push.enviados))
        L2.motor.cancelar(c, imediato=True, devolucao=True)
        resp_c = self.outbox(L2, c, "resposta")[-1]["texto_redigido"]
        self.assertIn("encaminhei ao responsavel", resp_c)
        self.assertEqual(policy.checar_promessas(resp_c), [])
        self.assertEqual([p["chave"] for p in L2.push.enviados].count(f"cancel:{c}"), 1)
        self.assertEqual(L2.panel.consultar(L2.db.one("SELECT usuario FROM contas WHERE cliente_id=?", (c,))["usuario"])["status"], "ativo")
        L2.clock.set(datetime(2026, 12, 20, 9, tzinfo=TZ)); L2.motor.tick()
        self.assertEqual(self.outbox(L2, tipo="lembrete"), [])
        self.evid("acesso ate o fim; devolucao/encerramento encaminhados sem afirmar execucao; sem lembretes", True)

    # ------------------------------------------------------------------ H21
    def test_H21_falha_tecnica_compensacao(self):
        self.assertEqual(policy.compensacao("individual", 48)["valor"], "2.66")
        self.assertEqual(policy.compensacao("individual", 48)["dias_ofertaveis"], 2)
        self.assertEqual(policy.compensacao("individual", 4)["dias_ofertaveis"], 1)
        self.assertEqual(policy.compensacao("individual", 3)["dias_ofertaveis"], 0)
        self.assertTrue(policy.compensacao("individual", 3)["elegivel"])
        self.assertEqual(policy.compensacao("duo", 48, 1)["valor"], "2.33")
        L = self.novo_lab(inicio=datetime(2026, 11, 20, 10, tzinfo=TZ))
        m = L.motor
        a = self.cliente(L, 1); self.ativo(L, a)
        r0 = m.reportar_falha(a, "INC-1", 48, "indeterminado")
        self.assertEqual(r0["acao"], "coletar_evidencias_antes_de_atribuir_causa")
        r1 = m.reportar_falha(a, "INC-2", 48, "cliente", evidencias={"outro_app_falha": True})
        self.assertFalse(r1["compensacao"]["elegivel"])
        r2 = m.reportar_falha(a, "INC-3", 48, "servico", evidencias={"app": "P2P"})
        self.assertEqual((r2["compensacao"]["valor"], r2["executada"]), ("2.66", False))
        r3 = m.reportar_falha(a, "INC-3", 48, "servico", evidencias={"app": "P2P"})
        self.assertEqual(r3["motivo"], "compensacao_ja_registrada")
        self.assertEqual([p["chave"] for p in L.push.enviados].count("comp:INC-3"), 1)
        self.assertEqual(L.panel.contagem("renovar"), 1)  # so a ativacao; compensacao nao executada pelo motor
        self.evid("compensacao D11 calculada, sem duplicar, execucao por Valmont", r2)

    # ------------------------------------------------------------------ H22
    def test_H22_resiliencia(self):
        L = self.novo_lab()
        m = L.motor
        a = self.cliente(L, 1)
        m.contato_recebido(a); m.solicitar_teste(a, True)
        L.falhas.programar("panel.gerar_teste", ["CRASH_APOS"])
        with self.assertRaises(ConnectionAbortedError):
            m.gerar_teste(a)
        L.reiniciar(); m = L.motor
        self.assertEqual(L.panel.contagem("gerar_teste"), 1)
        t = L.db.one("SELECT * FROM testes WHERE cliente_id=?", (a,))
        self.assertEqual((t["status"], t["usuario"]), ("GERADO", "LAB-U001"))
        e = m.entregar_credenciais(a)
        self.assertEqual(e["motivo"], "credencial_indisponivel")
        self.assertEqual(m.gerar_teste(a)["ok"], False)
        self.evid("queda apos gerar teste: reconciliado sem novo usuario; credencial pedida de novo", t)
        # queda apos o WhatsApp aceitar: nao reenviar
        b = self.cliente(L, 2)
        L.falhas.programar("wa.enviar", ["CRASH_APOS"])
        with self.assertRaises(ConnectionAbortedError):
            m.enviar(b, "resposta", "Mensagem antes da queda", "h22:wa")
        L.reiniciar(); m = L.motor
        row = L.db.one("SELECT * FROM outbox WHERE idem='h22:wa'")
        self.assertEqual(row["status"], "SIMULADO_ENTREGUE")
        m.tick()
        self.assertEqual(len([x for x in L.wa.entregues if x["destino"] == "5500000000002"]), 1)
        # queda durante renovacao apos o painel executar
        c = self.cliente(L, 3); self.fx_teste_entregue(L, c)
        rc = m.receber_comprovante(c, {"id": "C", "valor_centavos": 3990, "plano": "individual", "simulacao": True})
        L.falhas.programar("panel.renovar", ["CRASH_APOS"])
        with self.assertRaises(ConnectionAbortedError):
            m.confirmar_pix(rc["pagamento_id"], True)
        L.reiniciar(); m = L.motor
        self.assertEqual(L.panel.contagem("renovar"), 1)
        self.assertEqual(m.cli(c)["estado"], "ATIVO")
        # replay de webhook
        self.assertEqual(m.receber_comprovante(c, {"id": "C", "valor_centavos": 3990, "plano": "individual",
                                                   "simulacao": True})["motivo"], "comprovante_duplicado")
        self.assertEqual(m.confirmar_pix(rc["pagamento_id"], True)["motivo"], "status_invalido")
        # concorrencia
        d = self.cliente(L, 4); m.contato_recebido(d)
        ths = [threading.Thread(target=m.solicitar_teste, args=(d, True)) for _ in range(5)]
        [t.start() for t in ths]; [t.join() for t in ths]
        self.assertEqual(L.db.one("SELECT COUNT(*) n FROM testes WHERE cliente_id=?", (d,))["n"], 1)
        self.assertEqual([p["chave"] for p in L.push.enviados].count(f"teste:{d}"), 1)
        ths = [threading.Thread(target=m.gerar_teste, args=(d,)) for _ in range(5)]
        [t.start() for t in ths]; [t.join() for t in ths]
        self.assertEqual(len(L.panel.buscar_por_nota(f"teste:{d}")), 1)  # 5 geracoes simultaneas => 1 usuario
        self.assertEqual(L.panel.contagem("gerar_teste"), 3)  # LAB-001 (crash), LAB-003, LAB-004
        self.evid("crash/reinicio/replay/concorrencia sem acao adicional", {"gerar_teste": 3, "renovar": 1})

    # ------------------------------------------------------------------ H23
    def test_H23_privacidade(self):
        L = self.novo_lab(inicio=datetime(2026, 11, 20, 10, tzinfo=TZ))
        m = L.motor
        a = self.cliente(L, 1, sistema="tizen", ano=2022, versao="6.5")
        self.mac_ok(L, a, 0x33)
        self.ativo(L, a)
        b = self.cliente(L, 2); self.fx_teste_entregue(L, b)
        L.clock.set(datetime(2026, 12, 20, 9, tzinfo=TZ)); m.tick()
        senhas = [r["senha"] for r in L.panel.db.q("SELECT senha FROM usuarios")]
        self.assertTrue(all(s.startswith("LABPW-") for s in senhas))
        artefatos = {}
        con = sqlite3.connect(os.path.join(L.dir, "lab.db"))
        for (tab,) in con.execute("SELECT name FROM sqlite_master WHERE type='table'"):
            artefatos[f"lab.db:{tab}"] = json.dumps(con.execute(f"SELECT * FROM {tab}").fetchall(), ensure_ascii=False)
        con.close()
        artefatos["events.jsonl"] = open(os.path.join(L.dir, "events.jsonl")).read()
        artefatos["pushover"] = json.dumps(L.push.enviados, ensure_ascii=False)
        nomes_reais_hash = set(json.load(open(os.path.join(os.path.dirname(__file__), "nomes_reais_sha256.json"))))
        achados = {}
        for nome, txt in artefatos.items():
            ach = []
            if "LABPW-" in txt or any(s in txt for s in senhas):
                ach.append("senha")
            if re.search(r"\b([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}\b", txt):
                ach.append("mac")
            if re.search(r"\b55(?!00)\d{10,11}\b", txt):
                ach.append("telefone_real")
            if re.search(r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b", txt):
                ach.append("cpf")
            toks = {hashlib.sha256(w.encode()).hexdigest() for w in re.findall(r"[a-zà-ú]+", txt.lower())}
            if toks & nomes_reais_hash:
                ach.append("nome_real")
            if ach:
                achados[nome] = ach
        self.assertEqual(achados, {})
        self.assertTrue(all(r["id"].startswith("LAB-") for r in L.db.q("SELECT id FROM clientes")))
        self.assertTrue(all(r["destino"].startswith("5500000") for r in L.db.q("SELECT destino FROM outbox")))
        self.evid("artefatos varridos sem senha/MAC/telefone/CPF/nome real", sorted(artefatos))

    # ------------------------------------------------------------------ H24
    def test_H24_encerramento(self):
        pre_path = os.path.join(RUN_DIR, "prod_snapshot_pre.json")
        pre = json.load(open(pre_path))
        repo = pre["repo"]
        pos = {}
        for rel in pre["arquivos"]:
            with open(os.path.join(repo, rel), "rb") as f:
                pos[rel] = hashlib.sha256(f.read()).hexdigest()
        self.assertEqual(pos, pre["arquivos"])
        self.evid("arquivos produtivos do repositorio inalterados", len(pos))
        totais = {"envios_reais": 0, "pushover_real": 0, "contas_reais": 0, "pix_real": 0,
                  "painel_creditos_reais_consumidos": 0.0}
        for caso, labs in RESUMOS.items():
            for c in labs.values():
                for k in totais:
                    totais[k] += c[k]
        self.assertEqual(totais, {"envios_reais": 0, "pushover_real": 0, "contas_reais": 0, "pix_real": 0,
                                  "painel_creditos_reais_consumidos": 0.0})
        self.assertGreaterEqual(len(RESUMOS), 23)
        tipos = {b["tipo"] for b in guard.BLOCKS}
        self.assertTrue(tipos <= {"socket", "dns", "subprocess", "import_producao", "destinatario_real"})
        self.assertTrue(guard.netns_status()["isolado"])
        self.assertFalse(guard.raw_kernel_probe()["conectou"])
        dups = []
        for f in glob.glob(os.path.join(RUN_DIR, "cases", "*", "*", "lab.db")):
            con = sqlite3.connect(f)
            dups += con.execute("SELECT idem, COUNT(*) FROM outbox GROUP BY idem HAVING COUNT(*)>1").fetchall()
            dups += con.execute("SELECT idem, COUNT(*) FROM alertas GROUP BY idem HAVING COUNT(*)>1").fetchall()
            dups += con.execute("SELECT comprovante_ref, COUNT(*) FROM pagamentos GROUP BY comprovante_ref "
                                "HAVING COUNT(*)>1").fetchall()
            con.close()
        self.assertEqual(dups, [])
        self.evid("totais de efeitos reais", totais)
        self.evid("bloqueios de egress (todos sondas deliberadas)", {"n": len(guard.BLOCKS), "tipos": sorted(tipos)})
        self.evid("duplicidades de envio/alerta/cobranca", dups)


if __name__ == "__main__":
    unittest.main()
