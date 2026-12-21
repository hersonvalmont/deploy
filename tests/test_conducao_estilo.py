#!/usr/bin/env python3
"""Testes do estilo por interlocutor do @conducao (isis_conducao_estilo.py). Nada é enviado; tudo em pastas temporárias.
Precisa de ISIS_ESTILO_MI_REAL apontando para o isis_memory_intelligence.py real (é copiado com BASE trocada para a pasta temporária)
e ISIS_ESTILO_MI_SCHEMA com o schema do banco (sqlite3 .schema). Sem essas variáveis, usa um CLI mínimo compatível."""
import importlib, json, os, re, shutil, sqlite3, subprocess, sys, tempfile, time, unittest
from pathlib import Path

AQUI = Path(__file__).resolve().parent
SRC = Path(os.environ.get("ISIS_ESTILO_SRC") or AQUI.parent / "src")

CLI_MINIMO = r'''
import argparse,json,sqlite3,uuid,sys
from datetime import datetime,timezone
DB="%s"
ap=argparse.ArgumentParser();s=ap.add_subparsers(dest="cmd");p=s.add_parser("record")
for k in ["--kind","--entity","--text","--source","--supersedes-id","--importance","--confidence"]:p.add_argument(k)
p.add_argument("--confirmed",action="store_true");p.add_argument("--evidence",action="append")
a=ap.parse_args();c=sqlite3.connect(DB);rid=str(uuid.uuid4());t=datetime.now(timezone.utc).isoformat()
if a.supersedes_id:c.execute("update memory_records set status='superseded' where id=?",(a.supersedes_id,))
c.execute("insert into memory_records(id,kind,entity,text,status,importance,confidence,source,supersedes_id,evidence_json,created_at,updated_at) values(?,?,?,?,?,?,?,?,?,?,?,?)",
 (rid,a.kind,a.entity,a.text,"active",float(a.importance or .5),float(a.confidence or .5),a.source,a.supersedes_id,json.dumps(a.evidence or []),t,t))
c.commit();print(json.dumps({"ok":True,"record":{"id":rid}}))
'''
SCHEMA_MINIMO = """CREATE TABLE memory_records(id TEXT PRIMARY KEY, kind TEXT NOT NULL, entity TEXT, text TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'active',
importance REAL NOT NULL DEFAULT 0.5, confidence REAL NOT NULL DEFAULT 0.5, source TEXT, valid_from TEXT, valid_until TEXT, last_confirmed_at TEXT,
supersedes_id TEXT, evidence_json TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);"""

JID = "5534999990001@s.whatsapp.net"
LID = "111222333444555@lid"
OUTRO = "5534999990002@s.whatsapp.net"


def raw(mid, from_me=True, fwd=False):
    m = {"conversation": "x"} if not fwd else {"extendedTextMessage": {"text": "x", "contextInfo": {"isForwarded": True, "forwardingScore": 2}}}
    return json.dumps({"key": {"id": mid, "fromMe": from_me, "remoteJid": JID}, "message": m})


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="estilo_"))
        self.wa = self.tmp / "wa.sqlite3"
        c = sqlite3.connect(self.wa)
        c.execute("create table messages(id integer primary key autoincrement, ts_ms integer, direction text, chat_jid text, message_id text, content text, raw_json text, media_type text)")
        c.commit(); c.close()
        mi_dir = self.tmp / "mi"; mi_dir.mkdir()
        self.mi = mi_dir / "memory_intelligence.sqlite3"
        real, schema = os.environ.get("ISIS_ESTILO_MI_REAL"), os.environ.get("ISIS_ESTILO_MI_SCHEMA")
        c = sqlite3.connect(self.mi)
        c.executescript(Path(schema).read_text() if schema else SCHEMA_MINIMO); c.commit(); c.close()
        cli = self.tmp / "mi_cli.py"
        if real:
            t = Path(real).read_text()
            t = t.replace('BASE=Path("/root/.openclaw/workspace/state/memory_intelligence")', f'BASE=Path("{mi_dir}")')
            assert str(mi_dir) in t
            cli.write_text(t)
        else:
            cli.write_text(CLI_MINIMO % self.mi)
        self.cond = self.tmp / "cond"; self.cond.mkdir()
        os.environ.update(ISIS_ESTILO_WA_DB=str(self.wa), ISIS_ESTILO_MI_DB=str(self.mi), ISIS_ESTILO_MI_CLI=str(cli), ISIS_CONDUCAO_DIR=str(self.cond))
        sys.path.insert(0, str(SRC))
        import isis_conducao_estilo as m
        self.m = importlib.reload(m)
        self.seq = 0
        self.sessao("2026-12-21T10:00:00-03:00")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def sessao(self, desde):
        (self.cond / "ativo.json").write_text(json.dumps({"desde": desde, "ate": "2036-12-21T10:00:00-03:00"}))

    def add(self, texto, mid=None, direction="outbound", chat=JID, from_me=True, fwd=False):
        self.seq += 1
        mid = mid or ("2A%018X" % self.seq)
        c = sqlite3.connect(self.wa)
        c.execute("insert into messages(ts_ms,direction,chat_jid,message_id,content,raw_json) values(?,?,?,?,?,?)",
                  (int(time.time() * 1000) - 1000 * (1000 - self.seq), direction, chat, mid, texto, raw(mid, from_me, fwd)))
        c.commit(); c.close()

    def ativos(self, source=None):
        c = sqlite3.connect(self.mi)
        q = "select id,text,source,supersedes_id from memory_records where status='active'" + (" and source=?" if source else "")
        r = c.execute(q, (source,) if source else ()).fetchall(); c.close(); return r


class TesteAutoria(Base):
    def test_so_mensagens_digitadas_pelo_valmont(self):
        self.add("Fala filhão, tudo certo?")                                  # aparelho: conta
        self.add("*Ísis:* Oi! Aqui é a Ísis", mid="3EB0" + "A" * 18)          # gateway da Ísis
        self.add("Bom dia, tudo bem?", mid="3EB0" + "B" * 18)                 # gateway sem assinatura (conducao/automação): não conta
        self.add("Ísis: lembrete", mid="2A" + "C" * 18)                       # assinatura da Ísis: não conta
        self.add("Olha isso", fwd=True)                                       # encaminhada: não conta
        self.add("Oi pai", direction="inbound", from_me=False)                # da outra pessoa
        self.add("https://exemplo.com/x")                                     # só link
        r = self.m.perfil([JID], "Gabriel")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["mensagens_do_valmont_medidas"], 1)


class TesteAprendizado(Base):
    def conversa_filho(self, n=12):
        base = ["Fala filhão", "Tá ocupado filho?", "Blz", "Vou passar aí pra te pegar", "Ótimo filho", "kkkk boa", "Combinado", "vc já comeu?",
                "Até amanhã filho", "Me manda a foto", "Blz", "pq vc não respondeu?"]
        for t in base[:n]:
            self.add(t)

    def test_perfil_persistido_e_recuperado(self):
        self.conversa_filho()
        r = self.m.perfil([JID], "Gabriel")
        self.assertTrue(r["memoria_atualizada"], r)
        self.assertEqual(r["mensagens_do_valmont_medidas"], 12)
        p = r["perfil"]
        self.assertIn("Gabriel", p); self.assertIn("filho", p); self.assertIn("Blz", p); self.assertIn("familiar", p)
        at = self.ativos("conducao-estilo")
        self.assertEqual(len(at), 1); self.assertEqual(at[0][1], p)
        # recuperação: nova leitura sem mensagens novas não regrava e devolve o mesmo id
        r2 = self.m.perfil([JID], "Gabriel")
        self.assertFalse(r2["memoria_atualizada"]); self.assertEqual(r2["memoria_id"], r["memoria_id"]); self.assertEqual(r2["novas_nesta_leitura"], 0)

    def test_incremental_sem_reprocessar(self):
        self.conversa_filho()
        r = self.m.perfil([JID], "Gabriel")
        cursor1 = json.loads(next((self.cond / "estilo").glob("5534*.json")).read_text())["cursor"]
        self.add("Blz"); self.add("Show")
        r2 = self.m.perfil([JID], "Gabriel")
        self.assertEqual(r2["novas_nesta_leitura"], 2); self.assertFalse(r2["memoria_atualizada"])   # abaixo do mínimo: só cache
        self.add("Valeu filho"); self.add("kkk")
        r3 = self.m.perfil([JID], "Gabriel")
        self.assertEqual(r3["novas_nesta_leitura"], 2)
        self.assertEqual(r3["mensagens_do_valmont_medidas"], 16)
        self.assertTrue(r3["memoria_atualizada"])            # 4 mensagens novas desde a última versão gravada (>= 3)
        at = self.ativos("conducao-estilo")
        self.assertEqual(len(at), 1)                         # versão anterior foi superada, não duplicada
        self.assertEqual(at[0][3], r["memoria_id"])
        cursor3 = json.loads(next((self.cond / "estilo").glob("5534*.json")).read_text())["cursor"]
        self.assertGreater(cursor3, cursor1)

    def test_interlocutores_separados(self):
        self.conversa_filho()
        for t in ["Boa tarde Renato", "Me envia o espelho por favor", "Preciso das guias que vencem dia 25", "Obrigado", "Boa tarde Renato", "Obrigado"]:
            self.add(t, chat=OUTRO)
        a = self.m.perfil([JID], "Gabriel"); b = self.m.perfil([OUTRO], "Renato")
        self.assertNotEqual(a["chave"], b["chave"])
        self.assertIn("Boa tarde + nome", b["perfil"]); self.assertNotIn("filho", b["perfil"])
        self.assertEqual(len(self.ativos("conducao-estilo")), 2)

    def test_alias_lid_mesma_chave(self):
        self.conversa_filho(6)
        for t in ["Blz", "Fala filhão", "Combinado"]:
            self.add(t, chat=LID)
        r = self.m.perfil([LID, JID], "Gabriel")
        self.assertEqual(r["chave"], JID)
        self.assertEqual(r["mensagens_do_valmont_medidas"], 9)

    def test_alias_descoberto_sozinho(self):
        """Só o @lid informado: o telefone vem do remoteJidAlt e a chave é a mesma da leitura com os dois."""
        self.conversa_filho(4)
        self.seq += 1
        c = sqlite3.connect(self.wa)
        c.execute("insert into messages(ts_ms,direction,chat_jid,message_id,content,raw_json) values(?,?,?,?,?,?)",
                  (int(time.time() * 1000), "inbound", LID, "X1", "oi pai", json.dumps({"key": {"id": "X1", "fromMe": False, "remoteJid": LID, "remoteJidAlt": JID}})))
        c.commit(); c.close()
        a = self.m.perfil([LID]); self.assertEqual(a["chave"], JID); self.assertEqual(sorted(a["chat_ids"]), sorted([JID, LID]))
        b = self.m.corrigir([JID], "nunca uso kkk com ele"); self.assertEqual(b["chave"], JID)
        self.assertEqual(len(self.m.perfil([LID])["preferencias_permanentes"]), 1)

    def test_sem_amostra(self):
        r = self.m.perfil([JID], "Ninguém")
        self.assertTrue(r["ok"]); self.assertFalse(r["memoria_atualizada"]); self.assertIn("perfil geral", r["perfil"])

    def test_jid_invalido(self):
        with self.assertRaises(ValueError):
            self.m.perfil(["'; drop table x;--"])


class TesteCorrecoes(Base):
    def test_permanente_explicito_e_inferido(self):
        r = self.m.corrigir([JID], "nunca chamo ele de filhão, só de Gabriel", nome="Gabriel")
        self.assertEqual(r["escopo"], "permanente"); self.assertTrue(r["inferido"])
        r2 = self.m.corrigir([JID], "pode usar kkk com ele", escopo="permanente", nome="Gabriel")
        self.assertEqual(r2["escopo"], "permanente")
        prefs = self.ativos("conducao-estilo-correcao")
        self.assertEqual(len(prefs), 2)
        dup = self.m.corrigir([JID], "pode usar kkk com ele", escopo="permanente", nome="Gabriel")
        self.assertTrue(dup.get("ja_existia")); self.assertEqual(len(self.ativos("conducao-estilo-correcao")), 2)
        self.add("Blz")
        p = self.m.perfil([JID], "Gabriel")
        self.assertEqual(len(p["preferencias_permanentes"]), 2)

    def test_pontual_so_na_sessao(self):
        r = self.m.corrigir([JID], "tira o ponto final dessa", nome="Gabriel")
        self.assertEqual(r["escopo"], "pontual")
        self.assertEqual(self.ativos("conducao-estilo-correcao"), [])
        self.assertEqual(self.m.perfil([JID])["ajustes_desta_sessao"], ["tira o ponto final dessa"])
        self.sessao("2026-12-22T09:00:00-03:00")              # nova sessão (@fim e @conducao de novo)
        self.assertEqual(self.m.perfil([JID])["ajustes_desta_sessao"], [])

    def test_pontual_expira_em_12h_mesmo_com_modo_ligado(self):
        self.m.corrigir([JID], "tira o ponto final dessa")
        linhas = (self.cond / "estilo" / "ajustes_pontuais.jsonl").read_text().splitlines()
        e = json.loads(linhas[0]); e["em"] = "2026-01-01T08:00:00-03:00"
        (self.cond / "estilo" / "ajustes_pontuais.jsonl").write_text(json.dumps(e) + "\n")
        self.assertEqual(self.m.perfil([JID])["ajustes_desta_sessao"], [])

    def test_pontual_repetido_em_duas_sessoes_vira_permanente(self):
        self.m.corrigir([JID], "Mais curto.", nome="Renato")
        self.m.corrigir([JID], "mais curto", nome="Renato")      # mesma sessão: continua pontual
        self.assertEqual(self.ativos("conducao-estilo-correcao"), [])
        self.sessao("2026-12-23T09:00:00-03:00")
        r = self.m.corrigir([JID], "mais curto!", nome="Renato")
        self.assertEqual(r["escopo"], "permanente"); self.assertIn("promovido_id", r)
        self.assertEqual(len(self.ativos("conducao-estilo-correcao")), 1)
        self.sessao("2026-12-24T09:00:00-03:00")
        r2 = self.m.corrigir([JID], "mais curto", nome="Renato")  # já promovido: não duplica
        self.assertEqual(r2["escopo"], "permanente"); self.assertTrue(r2.get("ja_existia"))
        self.assertEqual(len(self.ativos("conducao-estilo-correcao")), 1)

    def test_cli(self):
        self.add("Blz"); self.add("Combinado"); self.add("Fala filhão")
        p = subprocess.run([sys.executable, str(SRC / "isis_conducao_estilo.py"), "perfil", "--jids", JID, "--nome", "Gabriel"], capture_output=True, text=True, env=os.environ)
        d = json.loads(p.stdout); self.assertTrue(d["ok"], d); self.assertEqual(d["mensagens_do_valmont_medidas"], 3)
        p = subprocess.run([sys.executable, str(SRC / "isis_conducao_estilo.py"), "corrigir", "--jids", "lixo", "--texto", "x y z"], capture_output=True, text=True, env=os.environ)
        self.assertEqual(p.returncode, 2); self.assertFalse(json.loads(p.stdout)["ok"])


if __name__ == "__main__":
    unittest.main()
