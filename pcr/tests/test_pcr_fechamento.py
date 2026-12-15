#!/usr/bin/env python3
"""PCR-V1.0 - fechamento das 21h em laboratório. Bancos e estado falsos em pasta temporária; socket bloqueado; executor de envio NUNCA importado.
Rodar: python3 -I pcr/tests/test_pcr_fechamento.py"""
import importlib.util, json, os, socket, sqlite3, sys, tempfile, unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

AQUI = Path(__file__).resolve().parent
LAB, BASE = AQUI.parent / "lab", AQUI.parent / "baseline"
TMP = Path(tempfile.mkdtemp(prefix="pcr-fech-"))
os.environ["ISIS_WS"] = str(TMP)


class _SemRede(socket.socket):
    def __init__(self, *a, **k): raise RuntimeError("ISOLAMENTO: socket bloqueado no laboratório")


socket.socket = _SemRede
socket.create_connection = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("ISOLAMENTO"))
sys.path.insert(0, str(LAB))   # o fechamento do lab importa isis_pcr_retornos daqui (em produção: workspace/tools)


def carregar(nome, arq):
    s = importlib.util.spec_from_file_location(nome, arq); m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m


FB = carregar("fech_base", BASE / "isis_fechamento_dia.py")
FL = carregar("fech_lab", LAB / "isis_fechamento_dia.py")
P = carregar("isis_pcr_retornos", LAB / "isis_pcr_retornos.py")
sys.modules["isis_pcr_retornos"] = P
TZ = ZoneInfo("America/Sao_Paulo")
AGORA = datetime(2026, 12, 15, 21, 0, tzinfo=TZ)
MS = int(AGORA.timestamp() * 1000)
H = 3600 * 1000
DM = ["5534900000001@s.whatsapp.net", "111222333444555@lid"]

# painel de tarefas falso
PAINEL = TMP / "tasks.sqlite3"
c = sqlite3.connect(PAINEL)
c.execute("create table tasks (id integer, title text, status text, due_at text)")
c.executemany("insert into tasks values (?,?,?,?)", [(1, "Pagar DAS", "demandada", "2026-12-15T18:00"), (2, "Reunião", "aguardando_valmont", "2026-12-16T10:00")])
c.commit(); c.close()
FB.PAINEL = FL.PAINEL = str(PAINEL)


def coletor(msgs, nome="col.sqlite3"):
    p = TMP / nome
    if p.exists(): p.unlink()
    c = sqlite3.connect(p)
    c.execute("create table messages (id integer primary key, chat_jid text, direction text, ts_ms integer, message_id text, content text, media_type text)")
    c.executemany("insert into messages (chat_jid,direction,ts_ms,message_id,content,media_type) values (?,?,?,?,?,?)", msgs)
    c.commit(); c.close()
    return p


def estado(eps, nome="pcr.json"):
    p = TMP / "state/isis_indisponivel" / nome
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"versao": 1, "episodios": eps}))
    return p


def ep(id="pcr-1", jids=DM, grupo=False, ts=MS - 2 * H, estado_="pendente", tipo="explicito", nome="Fulano"):
    return {"id": id, "conversa": "sk", "jids": jids, "grupo": grupo, "remetente": "", "nome": nome, "tipo": tipo, "primeiro_ts": ts, "ultimo_ts": ts, "msg_ids": ["M1"], "estado": estado_}


class Fechamento(unittest.TestCase):
    def montar(self, arq, col):
        P.ARQ, P.COLETOR = Path(arq), Path(col)
        return FL.montar(AGORA), FB.montar(AGORA)

    def test_F01_sem_arquivo_saida_identica(self):
        lab, base = self.montar(TMP / "nao-existe.json", coletor([]))
        self.assertEqual(lab, base)

    def test_F02_so_resolvidos_dispensados_expirados_identica(self):
        arq = estado([ep(estado_="dispensado"), ep(id="b", ts=MS - 80 * H), ep(id="c", estado_="resolvido")])
        lab, base = self.montar(arq, coletor([]))
        self.assertEqual(lab, base)

    def test_F03_pendente_aparece_no_fim(self):
        lab, base = self.montar(estado([ep()]), coletor([]))
        self.assertTrue(lab.startswith(base))
        self.assertIn("Retornos pessoais: 1\n• Fulano pediu para falar diretamente com você (15/12 19:00)", lab)

    def test_F04_valmont_respondeu_do_celular_resolve(self):
        col = coletor([(DM[0], "outbound", MS - H, "ABCDEF123", "Oi Fulano, pode falar", None)])
        lab, base = self.montar(estado([ep()]), col)
        self.assertEqual(lab, base)

    def test_F05_mensagem_da_isis_nao_resolve(self):
        col = coletor([(DM[0], "outbound", MS - H, "3EB0AAAA", "Deixei registrado", None)])
        self.assertIn("Retornos pessoais", self.montar(estado([ep()]), col)[0])

    def test_F06_prefixo_isis_nao_resolve(self):
        col = coletor([(DM[0], "outbound", MS - H, "ABCDEF123", "🟣 *Ísis:* deixei registrado", None)])
        self.assertIn("Retornos pessoais", self.montar(estado([ep()]), col)[0])

    def test_F07_figurinha_nao_resolve_audio_resolve(self):
        self.assertIn("Retornos pessoais", self.montar(estado([ep()]), coletor([(DM[0], "outbound", MS - H, "ABC1", "<media:sticker>", "sticker")]))[0])
        lab, base = self.montar(estado([ep()]), coletor([(DM[0], "outbound", MS - H, "ABC2", "", "audio")]))
        self.assertEqual(lab, base)

    def test_F08_resposta_anterior_ao_pedido_nao_resolve(self):
        col = coletor([(DM[0], "outbound", MS - 3 * H, "ABC3", "Oi", None)])
        self.assertIn("Retornos pessoais", self.montar(estado([ep()]), col)[0])

    def test_F09_outra_conversa_nao_resolve(self):
        col = coletor([("5534900000009@s.whatsapp.net", "outbound", MS - H, "ABC4", "Oi", None)])
        self.assertIn("Retornos pessoais", self.montar(estado([ep()]), col)[0])

    def test_F10_alias_lid_resolve(self):
        col = coletor([(DM[1], "outbound", MS - H, "ABC5", "Fala, Fulano", None)])
        lab, base = self.montar(estado([ep()]), col)
        self.assertEqual(lab, base)

    def test_F11_grupo_nunca_resolve_sozinho(self):
        col = coletor([("120363000000000001@g.us", "outbound", MS - H, "ABC6", "Fala, Fulano", None)])
        lab = self.montar(estado([ep(jids=["120363000000000001@g.us"], grupo=True)]), col)[0]
        self.assertIn("(no grupo)", lab)

    def test_F12_falha_de_fonte_sem_secao(self):
        ruim = TMP / "ruim.sqlite3"; ruim.write_text("isto não é sqlite")
        lab, base = self.montar(estado([ep()]), ruim)
        self.assertEqual(lab, base)
        quebrado = TMP / "state/isis_indisponivel/q.json"; quebrado.write_text("{")
        lab, base = self.montar(quebrado, coletor([]))
        self.assertEqual(lab, base)

    def test_F13_limite_de_itens(self):
        eps = [ep(id=f"e{i}", jids=[f"55349000000{i:02d}@s.whatsapp.net"], nome="") for i in range(7)]
        lab = self.montar(estado(eps), coletor([]))[0]
        self.assertIn("Retornos pessoais: 7", lab)
        self.assertIn("• e mais 2", lab)
        self.assertIn("contato final 0000", lab)

    def test_F14_recusa_sinalizada(self):
        lab = self.montar(estado([ep(tipo="recusa")]), coletor([]))[0]
        self.assertIn("e não quis tratar com a Ísis", lab)

    def test_F15_nao_importa_executor_de_envio(self):
        self.montar(estado([ep()]), coletor([]))
        self.assertNotIn("isis_gateway_hook", sys.modules)
        self.assertNotIn("isis_fechamento_dia_envio", sys.modules)

    def test_F16_idempotente(self):
        arq, col = estado([ep()]), coletor([])
        self.assertEqual(self.montar(arq, col)[0], self.montar(arq, col)[0])
        self.assertEqual(json.loads(Path(arq).read_text())["episodios"][0]["estado"], "pendente")   # leitura não grava

    def test_F17_registro_futuro_ou_janela(self):
        lab, base = self.montar(estado([ep(ts=MS + H)]), coletor([]))   # relógio adiantado/evento futuro: não mostra
        self.assertEqual(lab, base)


if __name__ == "__main__":
    unittest.main(verbosity=2)
