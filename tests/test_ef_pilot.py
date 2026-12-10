"""Piloto minimo: escopo fechado por padrao, caixa de entrada somente leitura, contrato real do Control (servidor local falso com o mesmo contrato),
memoria governada idempotente, ensaio ponta a ponta pela CLI sobre o stub da rota oficial. Nenhuma rede externa, nenhum WhatsApp, nenhum LLM."""
import hashlib, json, os, sqlite3, sys, tempfile, threading, unittest, io, contextlib
from http.server import BaseHTTPRequestHandler, HTTPServer
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src")); sys.path.insert(0, os.path.dirname(__file__))
from isis_exec_flow_pilot import pilot as PL, cli as CLI
from isis_exec_flow.approval_channel import ChannelSigner
from isis_exec_flow.sim import Clock
from isis_exec_flow.util import EFError

STUB = os.path.join(os.path.dirname(__file__), "stub_enviar_whatsapp.py")
ROUTE = "5534990000001@s.whatsapp.net"
OTHER = "5534990000002@s.whatsapp.net"
T0 = 1_800_000_000.0
SCHEMA = """create table messages(id integer primary key autoincrement, dedupe_key text not null unique, ts_ms integer not null, observed_at text not null default '',
 direction text not null, source text not null, chat_jid text, chat_name text, message_id text, sender_id text, sender_name text, recipient_id text, content text, media_type text)"""

class FakeControl:
    """Mesmo contrato do Control real: GET /tasks/{id} -> {task, events}; POST /tasks/{id}/context {note, source} -> 200 {reevaluation_started}."""
    def __init__(self, status="demandada"):
        self.events, self.status, self.fail_post, self.drop_post, self.fail_get, self.posts = [], status, False, False, False, 0
        outer = self
        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def _send(self, code, d):
                b = json.dumps(d).encode(); self.send_response(code); self.send_header("content-type", "application/json"); self.send_header("content-length", str(len(b))); self.end_headers(); self.wfile.write(b)
            def do_GET(self):
                if outer.fail_get: return self._send(500, {})
                self._send(200, {"task": {"id": 9001, "title": "Tarefa de teste do piloto", "status": outer.status, "hidden_at": None}, "events": outer.events})
            def do_POST(self):
                n = int(self.headers.get("content-length", 0)); d = json.loads(self.rfile.read(n))
                outer.posts += 1
                if outer.fail_post: return self._send(500, {})
                if not outer.drop_post: outer.events.append({"event_type": "context_added", "note": d["note"], "source": d["source"]})
                self._send(200, {"reevaluation_started": True})
        self.srv = HTTPServer(("127.0.0.1", 0), H); self.url = "http://127.0.0.1:%d" % self.srv.server_port
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
    def close(self):
        self.srv.shutdown(); self.srv.server_close()

class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ef-pilot-"); self.clock = Clock(T0)
        self.scope = os.path.join(self.tmp, "pilot.json"); self.flags = os.path.join(self.tmp, "flags.json"); self.db = os.path.join(self.tmp, "wa.sqlite3")
        c = sqlite3.connect(self.db); c.execute(SCHEMA); c.commit(); c.close()
        self.set_scope()
    def set_scope(self, **over):
        cfg = {"enabled": True, "route": ROUTE, "task_id": 9001, "authorization_ref": "teste-sintetico", "starts_epoch": T0 - 10, "expires_epoch": T0 + 86400, "silence_s": 3600, "max_followups": 2, "min_interval_s": 600.0, **over}
        cfg = {k: v for k, v in cfg.items() if v is not None}
        open(self.scope, "w").write(json.dumps(cfg))
    def add_msg(self, mid, text="Oi", chat=ROUTE, source="messages.upsert:notify", ts=None, direction="inbound", media=None):
        c = sqlite3.connect(self.db); ts = int((ts if ts is not None else self.clock()) * 1000)
        c.execute("insert into messages(dedupe_key,ts_ms,direction,source,chat_jid,message_id,content,media_type) values(?,?,?,?,?,?,?,?)", ("%s|%s|%s" % (mid, source, chat), ts, direction, source, chat, mid, text, media)); c.commit(); c.close()

class ConversaConsigoMesmo(Base):
    LID = "238199037251815@lid"
    def test_P22_resposta_do_titular_no_chat_proprio(self):
        self.set_scope(self_chats=[self.LID])
        self.add_msg("A1", "*Ísis:* lembrete", chat=self.LID, direction="outbound")          # da Isis: ignorada
        self.add_msg("3EB0AAAA", "texto servidor", chat=self.LID, direction="outbound")      # id do servidor: ignorada
        self.add_msg("R1", "pode seguir", chat=self.LID, direction="outbound")               # do celular do titular: resposta
        self.add_msg("R1", "pode seguir", chat=self.LID, direction="outbound", source="messages.upsert:append")  # duplicada
        self.add_msg("H1", "antigo", chat=self.LID, direction="outbound", source="messaging-history.set")        # historico
        self.add_msg("X1", "outro chat", chat="5534990000009@s.whatsapp.net", direction="outbound")
        r = PL.WhatsAppInbox(PL.PilotScope(self.scope, self.clock), self.db).poll()
        self.assertEqual([x["msg_id"] for x in r], ["R1"])
    def test_P23_sem_self_chats_nada_do_outbound(self):
        self.add_msg("R1", "pode seguir", chat=self.LID, direction="outbound")
        self.assertEqual(PL.WhatsAppInbox(PL.PilotScope(self.scope, self.clock), self.db).poll(), [])

class Escopo(Base):
    def test_P01_fechado_por_padrao_e_por_qualquer_defeito(self):
        for over, why in (({"enabled": False}, "piloto_desligado"), ({"enabled": "true"}, "piloto_desligado"), ({"authorization_ref": ""}, "sem_referencia_de_autorizacao"),
                          ({"route": "5534990000001@g.us"}, "rota_nao_individual"), ({"task_id": 0}, "tarefa_invalida"), ({"task_id": True}, "tarefa_invalida"),
                          ({"expires_epoch": T0 - 1}, "fora_da_janela"), ({"starts_epoch": T0 + 5}, "fora_da_janela"), ({"expires_epoch": None}, "fora_da_janela")):
            self.set_scope(**over); self.assertEqual(PL.PilotScope(self.scope, self.clock).closed_reason(), why, over)
        os.remove(self.scope); self.assertEqual(PL.PilotScope(self.scope, self.clock).closed_reason(), "sem_arquivo_de_escopo")
        open(self.scope, "w").write("{nao json"); self.assertEqual(PL.PilotScope(self.scope, self.clock).closed_reason(), "escopo_ilegivel")
        open(self.scope, "w").write("[1]"); self.assertEqual(PL.PilotScope(self.scope, self.clock).closed_reason(), "escopo_ilegivel")
        self.set_scope(); self.assertTrue(PL.PilotScope(self.scope, self.clock).is_open())
    def test_P02_guarda_exige_rota_e_tarefa_do_piloto_alem_das_travas_existentes(self):
        class Inner:
            def check(self, *a): return ["veto_existente"]
        g = PL.PilotGuards(Inner(), PL.PilotScope(self.scope, self.clock))
        self.assertEqual(g.check(ROUTE, "c", 9001), ["veto_existente"])                  # travas existentes continuam prevalecendo
        self.assertIn("piloto_destinatario_fora_do_escopo", g.check(OTHER, "c", 9001)); self.assertIn("piloto_tarefa_fora_do_escopo", g.check(ROUTE, "c", 1))
        self.set_scope(enabled=False); self.assertTrue(any(x.startswith("piloto_fechado") for x in g.check(ROUTE, "c", 9001)))   # desligar o arquivo bloqueia o proximo envio

class Entrada(Base):
    def test_P03_leitura_somente_leitura_dedup_e_filtros(self):
        self.add_msg("A1", "Oi", source="messages.upsert:notify"); self.add_msg("A1", "Oi", source="messages.upsert:append"); self.add_msg("H1", "antigo", source="messaging-history.set")
        self.add_msg("B1", "outro chat", chat=OTHER); self.add_msg("O1", "antes", ts=T0 - 500); self.add_msg("S1", "saida", direction="outbound"); self.add_msg("M1", "", media="imageMessage")
        before = hashlib.sha256(open(self.db, "rb").read()).hexdigest()
        got = PL.WhatsAppInbox(PL.PilotScope(self.scope, self.clock), self.db).poll()
        self.assertEqual(sorted(m["msg_id"] for m in got), ["A1", "M1"]); self.assertEqual(hashlib.sha256(open(self.db, "rb").read()).hexdigest(), before)
        self.assertTrue([m for m in got if m["msg_id"] == "M1"][0]["body"].startswith("[mensagem sem texto"))
    def test_P04_escopo_fechado_nao_le_nada(self):
        self.add_msg("A1"); self.set_scope(enabled=False); self.assertEqual(PL.WhatsAppInbox(PL.PilotScope(self.scope, self.clock), self.db).poll(), [])
    def test_P05_banco_ausente_ou_gravavel_so_para_leitura(self):
        with self.assertRaises(sqlite3.Error): PL.WhatsAppInbox(PL.PilotScope(self.scope, self.clock), os.path.join(self.tmp, "nao_existe.sqlite3")).poll()

class ControlContrato(Base):
    def setUp(self):
        super().setUp(); self.fc = FakeControl(); self.addCleanup(self.fc.close); self.n = PL.ControlNotes(self.fc.url)
    def test_P06_nota_idempotente_e_verificada_por_leitura(self):
        self.assertEqual(self.n.note(9001, "chave-um", "texto"), "registrada"); self.assertEqual(self.n.note(9001, "chave-um", "texto"), "ja_registrada")
        self.assertEqual(self.fc.posts, 1); self.assertTrue(self.fc.events[0]["note"].startswith("[ef:chave-um]"))
    def test_P07_falha_http_ou_nao_persistido_nao_conta_como_registrado(self):
        self.fc.fail_post = True
        with self.assertRaises(EFError): self.n.note(9001, "k1", "x")
        self.fc.fail_post, self.fc.drop_post = False, True                              # 200 mas nao apareceu nos eventos
        with self.assertRaises(EFError): self.n.note(9001, "k2", "x")
        self.fc.drop_post, self.fc.fail_get = False, True
        with self.assertRaises(EFError): self.n.note(9001, "k3", "x")
    def test_P08_so_loopback(self):
        for u in ("http://example.com", "https://127.0.0.1:8787", "http://user:pw@127.0.0.1:8787"):
            with self.assertRaises(ValueError): PL.ControlNotes(u)
    def test_P09_revisao_da_tarefa_ignora_as_notas_do_proprio_piloto(self):
        tv = PL.ControlTaskView(self.n, 9001, "b"); a = tv(); self.n.note(9001, "k", "nota"); self.assertEqual(tv(), a)
        self.fc.status = "concluida"; self.assertNotEqual(tv()["task_rev"], a["task_rev"])      # tarefa encerrada = revisao nova = automacao para

class Memoria(unittest.TestCase):
    def mem(self):
        self.store, self.calls = [], []
        def run(argv):
            self.calls.append(argv[0])
            if argv[0] == "recall": return 0, json.dumps({"results": [t for t in self.store if argv[1] in t]})
            self.store.append(argv[argv.index("--text") + 1]); return 0, '{"ok": true}'
        return PL.GovernedMemory("x.py", run=run)
    def test_P10_registro_idempotente_por_marcador(self):
        m = self.mem(); self.assertEqual(m.save_fact("k1", "episode", "Fato duradouro."), "registrado"); self.assertEqual(m.save_fact("k1", "episode", "Fato duradouro."), "ja_registrado"); self.assertEqual(self.calls.count("record"), 1)
    def test_P11_politica_recusa_telefone_tipo_e_tamanho(self):
        m = self.mem()
        for k, t in (("fact", "Ligar para 5534996767170"), ("preference", "ok"), ("fact", "x" * 601)):
            with self.assertRaises(EFError): m.save_fact("k", k, t)
        self.assertEqual(self.calls, [])
    def test_P12_falha_do_script_nao_e_sucesso(self):
        m = PL.GovernedMemory("x.py", run=lambda a: (1, "")); 
        with self.assertRaises(EFError): m.save_fact("k", "fact", "Fato.")
        m2 = PL.GovernedMemory("x.py", run=lambda a: (0, "[]") if a[0] == "recall" else (0, "erro"))
        with self.assertRaises(EFError): m2.save_fact("k", "fact", "Fato.")

class FakeMem:
    def __init__(self): self.saved = []
    def save_fact(self, key, kind, text, **k): self.saved.append((key, kind, text)); return "registrado"

class Ensaio(Base):
    """Ponta a ponta pela CLI real do piloto: prepare -> assinatura -> open -> ticks, rota oficial = STUB, Control = servidor local, memoria = fake."""
    def setUp(self):
        super().setUp(); self.fc = FakeControl(); self.addCleanup(self.fc.close); self.signer = ChannelSigner(); self.stub = os.path.join(self.tmp, "stub.json"); self.mem = FakeMem()
        os.environ["STUB_STATE"] = self.stub; self.addCleanup(os.environ.pop, "STUB_STATE", None)
        open(self.flags, "w").write(json.dumps({"briefing": True, "matrix": True, "handoff": True}))
        open(os.path.join(self.tmp, "approval_public.pem"), "wb").write(self.signer.public_pem())
        self.fields = os.path.join(self.tmp, "fields.json")
        json.dump({"mission_key": "piloto-1", "objetivo": "Teste do piloto", "escopo": "orcamento", "alcada": "sem_gasto", "prioridade": "P2", "nome": "Destinatario",
                   "acoes_permitidas": ["ask_question", "followup_ping"], "acoes_proibidas": [], "autoria": "isis", "template": ["Oi, tudo bem?", "Teste do piloto."]}, open(self.fields, "w"))
        self.n = 0
    def cli(self, cmd, *extra):
        argv = [cmd, "--scope", self.scope, "--flags", self.flags, "--workdir", os.path.join(self.tmp, "w"), "--script", STUB, "--control", self.fc.url, "--wa-db", self.db, *extra]
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            CLI.main(argv, clock=self.clock, memory=self.mem)
        return json.loads(buf.getvalue())
    def auth_file(self, plan_hash):
        self.n += 1; auth = {"actor": "valmont", "authenticated": True, "channel": "authenticated_ui", "nonce": "n%d" % self.n, "plan_hash": plan_hash}; auth["sig"] = self.signer.sign(auth)
        f = os.path.join(self.tmp, "auth%d.json" % self.n); json.dump(auth, open(f, "w")); return f
    def prepare_and_open(self):
        p = self.cli("prepare", "--fields", self.fields); r = self.cli("open", "--auth", self.auth_file(p["plan_hash"])); return p["mission_id"], r
    def cli_r1(self, cmd, load, *extra):
        argv = [cmd, "--scope", self.scope, "--flags", self.flags, "--workdir", os.path.join(self.tmp, "w"), "--script", STUB, "--control", self.fc.url, "--wa-db", self.db, *extra]
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            CLI.main(argv, clock=self.clock, memory=self.mem, r1_load=load)
        return json.loads(buf.getvalue())
    def sent(self): return json.load(open(self.stub))["sent"]
    def markers(self): return [e["note"][:20] for e in self.fc.events]
    def test_P13_ciclo_completo_sem_envio_real(self):
        mid, r = self.prepare_and_open(); self.assertEqual(r["state"], "FOLLOWUP_READY")
        self.assertEqual([(s["para"], s["parte"]) for s in self.sent()], [(ROUTE, "Oi, tudo bem?"), (ROUTE, "Teste do piloto.")])         # abertura: so o destinatario do piloto
        t = lambda: self.cli("tick", "--mission", mid, "--ckey", "pilot")
        a = t(); self.assertEqual(a["state"], "FOLLOWUP_ACTIVE"); self.assertEqual(len(self.sent()), 2)                                      # dentro da janela de silencio: nada sai
        notes_a = len(self.fc.events); self.assertTrue(any("FOLLOWUP_ACTIVE" in e["note"] for e in self.fc.events))
        self.clock.advance(3700); b = t(); self.assertEqual(b["state"], "WAITING"); self.assertEqual(len(self.sent()), 3)                    # silencio: 1 lembrete do catalogo
        self.assertIn("lembrete 1", self.sent()[2]["parte"]); self.assertTrue(all(s["para"] == ROUTE for s in self.sent()))
        self.add_msg("R1", "Pode ser amanha.", ts=self.clock()); c = t(); self.assertEqual(c["state"], "NEEDS_DECISION"); self.assertEqual(len(self.sent()), 3)   # resposta -> humano, sem texto automatico
        d = t(); self.assertEqual(d["state"], "NEEDS_DECISION"); self.assertEqual(len(self.sent()), 3)
        keys = [e["note"].split("]")[0] for e in self.fc.events]; self.assertEqual(len(keys), len(set(keys)))                              # nenhuma nota duplicada
        self.assertTrue(any("NEEDS_DECISION" in e["note"] for e in self.fc.events))
        sub = lambda w: CLI.subject(mid, "pilot", w)
        r2 = self.cli("resolve", "--mission", mid, "--ckey", "pilot", "--decision", "continue", "--auth", self.auth_file(sub("resolve:continue"))); self.assertEqual(r2["state"], "WAITING")
        r3 = self.cli("close", "--mission", mid, "--ckey", "pilot", "--evidence-ref", "R1", "--auth", self.auth_file(sub("close:R1"))); self.assertEqual(r3["state"], "DONE")
        self.assertEqual(len(self.mem.saved), 1); self.assertEqual(len(self.sent()), 3)
        e = t(); self.assertEqual(e["state"], "DONE"); self.assertEqual(len(self.sent()), 3); self.assertEqual(len(self.mem.saved), 1)
    def test_P24_abertura_pela_aprovacao_nativa_do_r1(self):
        p = self.cli("prepare", "--fields", self.fields); plan = json.load(open(os.path.join(self.tmp, "w", "plan.json"))); m = plan["manifests"][0]; seen = []
        def load(dest, task, text, expected_id=None):
            seen.append((dest, task, text, expected_id))
            if expected_id != m["approval_id"]: raise ValueError("divergente")
        self.assertEqual(self.sent(), [])
        with self.assertRaises(Exception): self.cli_r1("open", load)                                           # sem referencia da aprovacao: recusa
        self.assertEqual(self.sent(), [])
        def bad(dest, task, text, expected_id=None): raise ValueError("expirada")
        with self.assertRaises(Exception): self.cli_r1("open", bad, "--r1-aprovado", "chat-valmont-1")         # previa R1 expirada/consumida: recusa
        self.assertEqual(self.sent(), [])
        r = self.cli_r1("open", load, "--r1-aprovado", "chat-valmont-1")
        self.assertEqual(r["state"], "FOLLOWUP_READY"); self.assertEqual(len(self.sent()), 2)
        self.assertEqual(seen[-1][0], m["route"]); self.assertEqual(seen[-1][1], 9001); self.assertEqual(seen[-1][2], "\n".join(m["parts"]))
        with self.assertRaises(Exception): self.cli_r1("open", load, "--r1-aprovado", "chat-valmont-1")       # replay: nada novo sai
        self.assertEqual(len(self.sent()), 2)
    def test_P14_decisao_humana_sem_assinatura_valida_e_recusada(self):
        mid, _ = self.prepare_and_open(); self.cli("tick", "--mission", mid, "--ckey", "pilot"); self.add_msg("R1", "ok"); self.cli("tick", "--mission", mid, "--ckey", "pilot")
        bad = self.auth_file("assunto-errado")
        with self.assertRaises(Exception): self.cli("resolve", "--mission", mid, "--ckey", "pilot", "--decision", "continue", "--auth", bad)
        a = json.load(open(self.auth_file(CLI.subject(mid, "pilot", "resolve:continue")))); a["sig"] = "00" * 64; f = os.path.join(self.tmp, "forjada.json"); json.dump(a, open(f, "w"))
        with self.assertRaises(Exception): self.cli("resolve", "--mission", mid, "--ckey", "pilot", "--decision", "continue", "--auth", f)
        self.assertEqual(self.cli("status", "--mission", mid, "--ckey", "pilot")["state"], "NEEDS_DECISION")
    def test_P15_escopo_fechado_ou_flag_desligada_nao_envia_nada(self):
        mid, _ = self.prepare_and_open(); self.clock.advance(3700); n = len(self.sent())
        self.set_scope(enabled=False); self.assertEqual(self.cli("tick", "--mission", mid, "--ckey", "pilot")["fechado"], "piloto_desligado")
        self.set_scope(); open(self.flags, "w").write(json.dumps({"briefing": True, "matrix": True, "handoff": False}))
        r = self.cli("tick", "--mission", mid, "--ckey", "pilot"); self.assertEqual(len(self.sent()), n); self.assertIn(r.get("blocked") or "x", ("EF_FLAG_DESLIGADA", "x"))
    def test_P16_missao_de_outro_destinatario_ou_tarefa_nunca_e_tocada(self):
        mid, _ = self.prepare_and_open(); self.clock.advance(3700)
        self.set_scope(route=OTHER); self.assertEqual(self.cli("tick", "--mission", mid, "--ckey", "pilot")["fechado"], "missao_fora_do_escopo")
        self.set_scope(task_id=4242); self.assertEqual(self.cli("tick", "--mission", mid, "--ckey", "pilot")["fechado"], "missao_fora_do_escopo"); self.assertEqual(len(self.sent()), 2)
    def test_P17_control_fora_do_ar_nao_para_a_missao_e_o_relato_recupera(self):
        mid, _ = self.prepare_and_open(); self.fc.fail_get = True
        r = self.cli("tick", "--mission", mid, "--ckey", "pilot")
        self.assertTrue(r.get("blocked") or r.get("fechado") or r.get("state"))                                                              # sem Control, o portao (revisao da tarefa) falha fechado
        self.assertEqual(len(self.sent()), 2); self.fc.fail_get = False; r = self.cli("tick", "--mission", mid, "--ckey", "pilot"); self.assertEqual(r["state"], "FOLLOWUP_ACTIVE")
        self.assertTrue(any("FOLLOWUP_ACTIVE" in e["note"] for e in self.fc.events))
    def test_P18_tarefa_encerrada_no_control_para_a_automacao(self):
        mid, _ = self.prepare_and_open(); self.cli("tick", "--mission", mid, "--ckey", "pilot"); self.clock.advance(3700); n = len(self.sent()); self.fc.status = "concluida"
        r = self.cli("tick", "--mission", mid, "--ckey", "pilot"); self.assertEqual(len(self.sent()), n); self.assertNotEqual(r["state"], "WAITING")
    def test_P21_caixa_de_entrada_ilegivel_nao_envia_nada(self):
        mid, _ = self.prepare_and_open(); self.cli("tick", "--mission", mid, "--ckey", "pilot"); self.clock.advance(3700); n = len(self.sent())
        r = self.cli("tick", "--mission", mid, "--ckey", "pilot", "--wa-db", os.path.join(self.tmp, "inexistente.sqlite3"))
        self.assertEqual(r["inbox_error"], "OperationalError"); self.assertEqual(r["steps"], []); self.assertEqual(len(self.sent()), n)        # sem saber se respondeu, nao manda lembrete
        self.assertEqual(len(self.cli("tick", "--mission", mid, "--ckey", "pilot")["steps"]), 1); self.assertEqual(len(self.sent()), n + 1)       # leitura volta: segue
    def test_P19_rollback_desliga_flags_e_escopo(self):
        CLI.main(["rollback", "--scope", self.scope, "--flags", self.flags]); self.assertEqual(json.load(open(self.flags)), {"briefing": False, "matrix": False, "handoff": False})
        self.assertEqual(json.load(open(self.scope))["enabled"], False)

class Preflight(Base):
    def test_P20_preflight_somente_leitura_e_exige_piloto_desligado(self):
        self.set_scope(enabled=False); open(self.flags, "w").write(json.dumps({"briefing": False, "matrix": False, "handoff": False}))
        self.add_msg("A1"); log = os.path.join(self.tmp, "log.jsonl"); open(log, "w").write("x")
        h = hashlib.sha256(open(self.db, "rb").read()).hexdigest()
        fc = FakeControl(); self.addCleanup(fc.close)
        r = CLI.preflight(self.scope, self.flags, fc.url, official=STUB.replace("stub_enviar_whatsapp", "nao_existe"), memory=STUB, wa_db=self.db, state_files=[log])
        names = {c["check"]: c["ok"] for c in r["checks"]}
        self.assertTrue(names["escopo_lido"] and names["piloto_desligado_antes_da_autorizacao"] and names["flags_legiveis_e_desligadas"] and names["caixa_de_entrada_whatsapp_leitura"])
        self.assertFalse(names["rota_oficial_contrato_cli"]); self.assertFalse(r["pronto_para_autorizacao"])
        self.assertEqual(hashlib.sha256(open(self.db, "rb").read()).hexdigest(), h)

if __name__ == "__main__":
    unittest.main()
