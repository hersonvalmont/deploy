"""Piloto minimo: escopo fechado por padrao, caixa de entrada somente leitura, contrato real do Control (servidor local falso com o mesmo contrato),
memoria governada idempotente, ensaio ponta a ponta pela CLI sobre o stub da rota oficial. Nenhuma rede externa, nenhum WhatsApp, nenhum LLM."""
import hashlib, time, json, os, sqlite3, sys, tempfile, threading, unittest, io, contextlib
from http.server import BaseHTTPRequestHandler, HTTPServer
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src")); sys.path.insert(0, os.path.dirname(__file__))
from isis_exec_flow_pilot import pilot as PL, cli as CLI, exclusivity as EX, consent as CS, attestations as AT, executed as XE
from isis_exec_flow.approval_channel import ChannelSigner
from isis_exec_flow.sim import Clock
from isis_exec_flow.util import EFError

STUB = os.path.join(os.path.dirname(__file__), "stub_enviar_whatsapp.py")
ROUTE = "5534996767170@s.whatsapp.net"      # titular: politica de consentimento externo nao se aplica; a exclusividade continua obrigatoria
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
        self.tmp = tempfile.mkdtemp(prefix="ef-pilot-"); self.clock = Clock(T0); self.units = {}
        def fake_runner(argv):
            u = argv[-1]
            if argv[1] == "show": return "%d\n" % self.units[u][0]
            return self.units[u][1]
        self._old = (XE.default_runner, PL.PROC_ROOT, PL.REQUIRE_ROOT); PL.REQUIRE_ROOT = False; XE.default_runner = fake_runner; PL.PROC_ROOT = os.path.join(self.tmp, "proc"); self.addCleanup(self.restore_sys)
        self.scope = os.path.join(self.tmp, "pilot.json"); self.flags = os.path.join(self.tmp, "flags.json"); self.db = os.path.join(self.tmp, "wa.sqlite3")
        c = sqlite3.connect(self.db); c.execute(SCHEMA); c.commit(); c.close()
        self.set_scope()
    def restore_sys(self): XE.default_runner, PL.PROC_ROOT, PL.REQUIRE_ROOT = self._old
    def set_scope(self, **over):
        cfg = {"enabled": True, "route": ROUTE, "task_id": 9001, "authorization_ref": "teste-sintetico", "starts_epoch": T0 - 10, "expires_epoch": T0 + 1790, "silence_s": 600, "max_followups": 2, "min_interval_s": 600.0, **over}
        cfg = {k: v for k, v in cfg.items() if v is not None}
        if getattr(self, "comply", True):
            self.make_compliant(cfg)
        open(self.scope, "w").write(json.dumps(cfg))
    def renew(self):
        """Simula o loop de ativacao renovando a concessao enquanto a janela esta aberta (o ttl real e <= 1 h)."""
        cfg = json.load(open(self.scope)); ex = cfg.get("exclusividade") or {}
        if ex.get("registry"):
            chats = sorted({PL.route_canonical(cfg["route"]), *cfg.get("inbound_chats", []), *cfg.get("self_chats", [])})
            out = EX.ConversationExclusivity(ex["registry"], self.clock).claim(chats, PL.OWNER, "ref-teste", 1790)
            json.dump(out["fences"], open(str(PL.fence_path(ex)), "w"))
    def make_compliant(self, cfg, attest=True, intake=True, gateway=None, no_att=()):
        """Monta o ambiente que torna a exclusividade GARANTIDA (concessao, intake contido, gateway fechado, processadores atestados)."""
        ex = os.path.join(self.tmp, "ex"); os.makedirs(ex, exist_ok=True)
        route = PL.route_canonical(cfg.get("route", "")); chats = sorted({route, *cfg.get("inbound_chats", []), *cfg.get("self_chats", [])})
        out = EX.ConversationExclusivity(os.path.join(ex, "reg.db"), self.clock).claim(chats, PL.OWNER, "ref-teste", 1790)
        json.dump(out["fences"], open(os.path.join(ex, "pilot_fences.json"), "w"))
        if not hasattr(self, "att_signer"):
            self.att_signer = AT.AttestationSigner()
        open(os.path.join(self.tmp, "attestation_public.pem"), "wb").write(self.att_signer.public_pem())
        files, items, execs = {}, [], {}
        proc = os.path.join(self.tmp, "proc"); os.makedirs(proc, exist_ok=True); self.units = getattr(self, "units", {})
        for n, p in enumerate(EX.PROCESSORS):
            pid = 1000 + n; unit = "u-%s.service" % p
            if p == "gateway_auto_reply":
                d = os.path.join(ex, "plugin_%s" % p); os.makedirs(d, exist_ok=True)
                for fn in ("index.js", "logic.mjs"): open(os.path.join(d, fn), "w").write("// plugin sintetico %s\n" % fn)
                files[p] = d; execs[p] = {"unit": unit, "plugin_dir": d}; h = XE.tree_sha(d)[0]; self.units[unit] = (pid, "ExecStart=/usr/bin/node /x\n")
            else:
                f = os.path.join(ex, "proc_%s.py" % p); open(f, "w").write("# processador sintetico %s\n" % p); files[p] = f
                execs[p] = {"unit": unit, "file": f}; h = AT.file_sha256(f); self.units[unit] = (pid, "ExecStart=/usr/bin/python3 %s\n" % f)
                os.makedirs(os.path.join(proc, str(pid)), exist_ok=True); open(os.path.join(proc, str(pid), "cmdline"), "wb").write(("/usr/bin/python3\0%s\0" % f).encode())
            os.makedirs(os.path.join(proc, str(pid)), exist_ok=True); os.utime(os.path.join(proc, str(pid)), (time.time() + 500, time.time() + 500))
            if attest and p not in no_att:
                items.append(self.att_signer.attest(p, h, T0 + 90000, "ev-%s" % p))
        json.dump(items, open(os.path.join(ex, "att.json"), "w"))
        json.dump({"chats": {c: {"processed_until": int((T0 + 99999) * 1000)} for c in chats}} if intake else {"chats": {}}, open(os.path.join(ex, "intake.json"), "w"))
        json.dump(gateway or {"channels": {"whatsapp": {"accounts": {"custom-1": {"dmPolicy": "allowlist", "selfChatMode": False, "allowFrom": ["5500000000000"]}}}}}, open(os.path.join(ex, "gw.json"), "w"))
        cfg["exclusividade"] = {"registry": os.path.join(ex, "reg.db"), "attestations": os.path.join(ex, "att.json"), "intake_state": os.path.join(ex, "intake.json"), "gateway_config": os.path.join(ex, "gw.json"), "processor_exec": execs, "processor_files": files}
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
        sc = PL.PilotScope(self.scope, self.clock)
        g = PL.PilotGuards(Inner(), sc, PL.PilotAdmission(sc, self.clock, self.db))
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
        self.renew()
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
        self.renew()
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
        self.clock.advance(700); b = t(); self.assertEqual(b["state"], "WAITING"); self.assertEqual(len(self.sent()), 3)                    # silencio: 1 lembrete do catalogo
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
        mid, _ = self.prepare_and_open(); self.clock.advance(700); n = len(self.sent())
        self.set_scope(enabled=False); self.assertEqual(self.cli("tick", "--mission", mid, "--ckey", "pilot")["fechado"], "piloto_desligado")
        self.set_scope(); open(self.flags, "w").write(json.dumps({"briefing": True, "matrix": True, "handoff": False}))
        r = self.cli("tick", "--mission", mid, "--ckey", "pilot"); self.assertEqual(len(self.sent()), n); self.assertIn(r.get("blocked") or "x", ("EF_FLAG_DESLIGADA", "x"))
    def test_P16_missao_de_outro_destinatario_ou_tarefa_nunca_e_tocada(self):
        mid, _ = self.prepare_and_open(); self.clock.advance(700)
        self.set_scope(route=OTHER); self.assertEqual(self.cli("tick", "--mission", mid, "--ckey", "pilot")["fechado"], "missao_fora_do_escopo")
        self.set_scope(task_id=4242); self.assertEqual(self.cli("tick", "--mission", mid, "--ckey", "pilot")["fechado"], "missao_fora_do_escopo"); self.assertEqual(len(self.sent()), 2)
    def test_P17_control_fora_do_ar_nao_para_a_missao_e_o_relato_recupera(self):
        mid, _ = self.prepare_and_open(); self.fc.fail_get = True
        r = self.cli("tick", "--mission", mid, "--ckey", "pilot")
        self.assertTrue(r.get("blocked") or r.get("fechado") or r.get("state"))                                                              # sem Control, o portao (revisao da tarefa) falha fechado
        self.assertEqual(len(self.sent()), 2); self.fc.fail_get = False; r = self.cli("tick", "--mission", mid, "--ckey", "pilot"); self.assertEqual(r["state"], "FOLLOWUP_ACTIVE")
        self.assertTrue(any("FOLLOWUP_ACTIVE" in e["note"] for e in self.fc.events))
    def test_P18_tarefa_encerrada_no_control_para_a_automacao(self):
        mid, _ = self.prepare_and_open(); self.cli("tick", "--mission", mid, "--ckey", "pilot"); self.clock.advance(700); n = len(self.sent()); self.fc.status = "concluida"
        r = self.cli("tick", "--mission", mid, "--ckey", "pilot"); self.assertEqual(len(self.sent()), n); self.assertNotEqual(r["state"], "WAITING")
    def test_P21_caixa_de_entrada_ilegivel_nao_envia_nada(self):
        mid, _ = self.prepare_and_open(); self.cli("tick", "--mission", mid, "--ckey", "pilot"); self.clock.advance(700); n = len(self.sent())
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


# ------------------------------------------------------------------ homologacao complementar (tarefa 2534): exclusividade + piloto externo consentido
EXT = "5511999990001@s.whatsapp.net"          # destinatario externo SINTETICO
CONSENT_TXT = "Aceito participar do teste de 30 minutos da Isis."

class Exclusividade(Base):
    def setUp(self):
        super().setUp(); self.reg = EX.ConversationExclusivity(os.path.join(self.tmp, "r2.db"), self.clock)
    def test_E01_concessao_renovacao_ocupacao_e_expiracao(self):
        a = self.reg.claim([ROUTE, "1@lid"], "pilotoA", "ref", 600); self.assertEqual(a["fences"][ROUTE], 1)
        self.assertEqual(self.reg.claim([ROUTE, "1@lid"], "pilotoA", "ref", 600)["fences"][ROUTE], 1)           # mesmo dono renova, mesma fence
        with self.assertRaises(EX.Occupied): self.reg.claim(["1@lid"], "pilotoB", "ref", 600)                  # outro dono em QUALQUER alias: recusado
        self.assertIsNone(self.reg.holder(OTHER))                                                              # nada vazou para outras conversas
        self.assertEqual(self.reg.may_process(ROUTE, "intake_worker"), (False, "conversa_em_piloto:pilotoA")); self.assertEqual(self.reg.may_process(ROUTE, "pilotoA"), (True, "dono"))
        self.clock.advance(601); self.assertIsNone(self.reg.holder(ROUTE)); self.assertEqual(self.reg.may_process(ROUTE, "intake_worker"), (True, "livre"))   # expira sozinha
        self.assertEqual(self.reg.claim([ROUTE], "pilotoB", "ref2", 60)["fences"][ROUTE], 2)                    # fence monotonica depois da expiracao
        ev = [e[3] for e in self.reg.audit_trail()]; self.assertIn("concedida", ev); self.assertIn("recusada", ev); self.assertIn("expired", ev)
    def test_E02_argumentos_e_ttl_invalidos(self):
        for args in (([], "a", "r", 10), ([ROUTE], "", "r", 10), ([ROUTE], "a", "", 10), ([ROUTE], "a", "r", 0), ([ROUTE], "a", "r", 3601), ([ROUTE], "a", "r", -5)):
            with self.assertRaises(EFError): self.reg.claim(*args)
        self.assertIsNone(self.reg.holder(ROUTE))
    def test_E03_concorrencia_um_unico_vencedor(self):
        res = []
        def go(o):
            try: self.reg.claim([ROUTE], o, "r", 300); res.append(o)
            except EX.Occupied: pass
        ts = [threading.Thread(target=go, args=("p%d" % i,)) for i in range(8)]; [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual(len(res), 1); self.assertEqual(self.reg.holder(ROUTE)["owner"], res[0])
    def test_E04_persiste_entre_processos_e_liberacao_so_pelo_dono_com_fence_certa(self):
        f = self.reg.claim([ROUTE], "A", "r", 300)["fences"]
        reg2 = EX.ConversationExclusivity(os.path.join(self.tmp, "r2.db"), self.clock); self.assertEqual(reg2.holder(ROUTE)["owner"], "A")      # reinicio nao perde a concessao
        reg2.release([ROUTE], "B"); self.assertEqual(reg2.holder(ROUTE)["owner"], "A")                         # outro dono nao libera
        reg2.release([ROUTE], "A", {ROUTE: f[ROUTE] + 7}); self.assertEqual(reg2.holder(ROUTE)["owner"], "A")  # fence antiga/errada nao libera
        reg2.release([ROUTE], "A", f); self.assertIsNone(reg2.holder(ROUTE))
    def test_E05_intake_so_aumenta_com_copia_de_seguranca(self):
        st = os.path.join(self.tmp, "intake.json"); json.dump({"chats": {"c1": {"processed_until": 5_000_000_000_000}, "c2": {"processed_until": 1}}, "floor_ms": 7}, open(st, "w"))
        sup = EX.IntakeSuppressor(st, os.path.join(self.tmp, "bk")); sup.apply(["c1", "c2", "c3"], 2_000_000_000)
        d = json.load(open(st)); self.assertEqual(d["chats"]["c1"]["processed_until"], 5_000_000_000_000)      # nunca reduz
        self.assertEqual(d["chats"]["c2"]["processed_until"], 2_000_000_000_000); self.assertEqual(d["floor_ms"], 7); self.assertEqual(len(os.listdir(os.path.join(self.tmp, "bk"))), 1)
        self.assertTrue(sup.contained(["c1", "c2", "c3"], 2_000_000_000)); self.assertFalse(sup.contained(["c2"], 2_000_001_000)); self.assertFalse(sup.contained(["c9"], 1))
        open(st, "w").write("{"); self.assertFalse(sup.contained(["c1"], 1))                                   # estado ilegivel = nao contido
    def test_E06_matriz_de_veredito_dos_processadores(self):
        full = {p: {"honors_registry": True, "evidence": "x"} for p in EX.PROCESSORS}
        gw_closed = {"dm_policy": "allowlist", "self_chat_mode": False, "allow_from": ["1"], "recipient": "5534"}
        self.assertEqual(EX.assess(["c"], False, True, gw_closed, full, 1), [])
        self.assertIn("intake_worker_nao_contido", EX.assess(["c"], False, False, gw_closed, full, 1))
        self.assertIn("gateway_auto_reply_nao_contido", EX.assess(["c"], False, True, {**gw_closed, "dm_policy": "open"}, full | {"gateway_auto_reply": {}}, 1))
        self.assertIn("gateway_auto_reply_nao_contido", EX.assess(["c"], True, True, {**gw_closed, "self_chat_mode": True}, {}, 1))     # a conversa do titular: selfChatMode responde sempre
        self.assertNotIn("gateway_auto_reply_nao_contido", EX.assess(["c"], True, True, {**gw_closed, "self_chat_mode": True}, {"gateway_auto_reply": {"honors_registry": True, "evidence": "gancho"}}, 1))   # com gancho atestado no gateway
        self.assertIn("gateway_auto_reply_nao_contido", EX.assess(["c"], False, True, {**gw_closed, "recipient": "1"}, {}, 1))          # destinatario na allowlist: o gateway responde
        sem_prova = {**full, "ack_rapido": {"honors_registry": True, "evidence": ""}}
        self.assertIn("ack_rapido_nao_contido", EX.assess(["c"], False, True, gw_closed, sem_prova, 1))          # atestado sem evidencia nao vale
        self.assertEqual(EX.assess(["c"], True, True, gw_closed, {}, 1), ["delegation_nao_contido"])           # titular: ack/dm ignoram, delegacao precisa de atestado

class AdmissaoExclusiva(Base):
    """O piloto so age com exclusividade GARANTIDA; qualquer falha = fechado, nada sai."""
    def adm(self): return PL.PilotAdmission(PL.PilotScope(self.scope, self.clock), self.clock, self.db)
    def test_E07_garantida_quando_tudo_contido(self): self.assertEqual(self.adm().reasons(), [])
    def test_E08_cada_falha_de_exclusividade_fecha(self):
        ex = json.load(open(self.scope))["exclusividade"]; reg = EX.ConversationExclusivity(ex["registry"], self.clock)
        reg.release([ROUTE], PL.OWNER); self.assertIn("exclusividade_sem_concessao_ou_fence", self.adm().reasons())               # sem concessao
        reg.claim([ROUTE], "outro_piloto", "r", 60); self.assertIn("exclusividade_sem_concessao_ou_fence", self.adm().reasons())       # concessao de outro dono
        self.clock.advance(61); out = reg.claim([ROUTE], PL.OWNER, "r", 100); self.assertIn("exclusividade_sem_concessao_ou_fence", self.adm().reasons())   # fence nova nao e a do piloto
        json.dump(out["fences"], open(str(PL.fence_path(ex)), "w")); self.assertEqual(self.adm().reasons(), [])
        self.clock.advance(101); self.assertIn("exclusividade_sem_concessao_ou_fence", self.adm().reasons())                       # expirou: fecha sozinho
    def test_E09_intake_gateway_e_atestados(self):
        cfg = json.load(open(self.scope)); self.make_compliant(cfg, intake=False); open(self.scope, "w").write(json.dumps(cfg))
        self.assertIn("intake_worker_nao_contido", self.adm().reasons())
        cfg = json.load(open(self.scope)); self.make_compliant(cfg, attest=False); open(self.scope, "w").write(json.dumps(cfg))
        self.assertIn("delegation_nao_contido", self.adm().reasons())
        cfg = json.load(open(self.scope)); self.make_compliant(cfg, no_att=("gateway_auto_reply",), gateway={"channels": {"whatsapp": {"accounts": {"custom-1": {"dmPolicy": "open", "selfChatMode": True}}}}}); open(self.scope, "w").write(json.dumps(cfg))
        self.assertIn("gateway_auto_reply_nao_contido", self.adm().reasons())                                          # o caso real do piloto de 10/12 (selfChatMode)
        cfg = json.load(open(self.scope)); cfg["exclusividade"]["gateway_config"] = "/nao/existe.json"; self.make_compliant(cfg, no_att=("gateway_auto_reply",)); cfg["exclusividade"]["gateway_config"] = "/nao/existe.json"; open(self.scope, "w").write(json.dumps(cfg))
        self.assertIn("gateway_auto_reply_nao_contido", self.adm().reasons())                                          # configuracao ilegivel = pior caso
        cfg = json.load(open(self.scope)); del cfg["exclusividade"]; open(self.scope, "w").write(json.dumps(cfg))
        self.assertIn("exclusividade_nao_configurada", self.adm().reasons())

class Externo(Base):
    """Politica de piloto externo consentido: provas verificaveis; nenhum bypass do bloqueio vigente."""
    def setUp(self):
        super().setUp(); self.gov = CS.GovernanceSigner(); open(os.path.join(self.tmp, "governance_public.pem"), "wb").write(self.gov.public_pem())
    def ext(self, mut=None, cfg_over=None, msg=True, msg_kw=None, signer=None):
        """Escopo externo valido (30 min, 1 lembrete) com prova no coletor; `mut` altera o consentimento ANTES de assinar, `cfg_over` altera o escopo depois."""
        base = {"enabled": True, "route": EXT, "task_id": 9001, "authorization_ref": "valmont-ok", "starts_epoch": T0 - 5, "expires_epoch": T0 + 1790, "silence_s": 600, "max_followups": 1, "min_interval_s": 300.0, "alcada": "sem_gasto"}
        c = {"recipient": EXT, "task_id": 9001, "consent_sha": CS.consent_sha(CONSENT_TXT), "review_ref": "gov-2026-12-10-01", "valid_until_epoch": T0 + 3600, "evidence_msg_id": "CONS1", "given_epoch": T0 - 600, **(mut or {})}
        cfg = {**base, "externo": {"consent": c}}
        c["attestation"] = {"sig": (signer or self.gov).sign(CS.attestation_body(c, cfg))}
        cfg.update(cfg_over or {})
        if msg: self.add_msg("CONS1", CONSENT_TXT, **{"chat": EXT, "ts": T0 - 600, **(msg_kw or {})})
        self.make_compliant(cfg); open(self.scope, "w").write(json.dumps(cfg)); return PL.PilotAdmission(PL.PilotScope(self.scope, self.clock), self.clock, self.db)
    def test_E10_consentimento_valido_admite(self): self.assertEqual(self.ext().reasons(), [])
    def test_E11_titular_nao_exige_consentimento_externo(self):
        self.set_scope(); a = PL.PilotAdmission(PL.PilotScope(self.scope, self.clock), self.clock, self.db); self.assertEqual(a.reasons(), [])
    def test_E12_cada_prova_ausente_ou_adulterada_fecha(self):
        casos = {
            "sem_consentimento": dict(cfg_over={"externo": {}}),
            "consentimento_de_outro_destinatario_ou_tarefa": dict(mut={"recipient": OTHER}),
            "consentimento_de_outro_destinatario_ou_tarefa|t": dict(mut={"task_id": 4242}),
            "consentimento_vencido_ou_curto": dict(mut={"valid_until_epoch": T0 + 100}),
            "sem_revisao_de_governanca": dict(mut={"review_ref": ""}),
            "atestado_de_governanca_invalido": dict(signer=CS.GovernanceSigner()),                 # assinado por quem nao e a governanca
            "prova_de_consentimento_ausente_no_coletor": dict(msg=False),
            "prova_de_consentimento_ausente_no_coletor|texto": dict(mut={"consent_sha": CS.consent_sha("outro texto")}),
            "prova_de_consentimento_ausente_no_coletor|direcao": dict(msg_kw={"direction": "outbound"}),       # a Isis (ou o titular) escreveu: nao e consentimento do destinatario
            "prova_de_consentimento_ausente_no_coletor|chat": dict(msg_kw={"chat": OTHER}),
            "prova_de_consentimento_ausente_no_coletor|historico": dict(msg_kw={"source": "messaging-history.set"}),
            "prova_de_consentimento_ausente_no_coletor|velho": dict(mut={"given_epoch": T0 - 3 * 86400}, msg_kw={"ts": T0 - 3 * 86400}),
            "janela_acima_de_30_min": dict(cfg_over={"expires_epoch": T0 + 4000}),
            "mais_de_um_lembrete": dict(cfg_over={"max_followups": 2}),
            "alcada_com_gasto": dict(cfg_over={"alcada": "ate_100"}),
            "destinatario_vetado": dict(cfg_over={"vetoed_routes": [EXT]}),
            "destinatario_nao_individual": dict(cfg_over={"route": "5511999990001-1@g.us"}),
        }
        for nome, kw in casos.items():
            with self.subTest(nome):
                Base.setUp(self); self.gov = CS.GovernanceSigner(); open(os.path.join(self.tmp, "governance_public.pem"), "wb").write(self.gov.public_pem())    # ambiente limpo por caso
                adm = self.ext(**kw); r = adm.reasons(); alvo = nome.split("|")[0]
                self.assertTrue(any(x == "consentimento:" + alvo for x in r), (nome, r))
                self.assertTrue(r)
    def test_E13_sem_chave_publica_da_governanca_e_fechado(self):
        os.remove(os.path.join(self.tmp, "governance_public.pem")); self.assertIn("consentimento:atestado_de_governanca_invalido", self.ext().reasons())
    def test_E14_assinatura_nao_cobre_escopo_alterado_depois(self):
        adm = self.ext(); cfg = json.load(open(self.scope)); cfg["externo"]["consent"]["review_ref"] = "outra"; open(self.scope, "w").write(json.dumps(cfg))
        self.assertIn("consentimento:atestado_de_governanca_invalido", adm.reasons())
    def test_E15_destinatario_com_missao_em_outra_tarefa_fecha(self):
        adm = self.ext(); adm.other = lambda route: True; self.assertIn("consentimento:destinatario_com_missao_em_outra_tarefa", adm.reasons())

class ExternoPonteAPonta(Externo):
    """Piloto externo pela CLI sobre o stub: so com consentimento, e o bloqueio de teste a terceiros da rota oficial continua prevalecendo."""
    def setUp(self):
        super().setUp(); self.fc = FakeControl(); self.addCleanup(self.fc.close); self.stub = os.path.join(self.tmp, "stub.json"); self.mem = FakeMem()
        os.environ["STUB_STATE"] = self.stub; self.addCleanup(os.environ.pop, "STUB_STATE", None)
        open(self.flags, "w").write(json.dumps({"briefing": True, "matrix": True, "handoff": True}))
        self.fields = os.path.join(self.tmp, "fields.json")
        json.dump({"mission_key": "ext-1", "objetivo": "Teste externo", "escopo": "teste", "alcada": "sem_gasto", "prioridade": "P3", "nome": "Sofia", "acoes_permitidas": ["followup_ping"], "acoes_proibidas": [],
                   "autoria": "isis", "template": ["Teste do piloto."]}, open(self.fields, "w"))
        self.load_ok = lambda dest, task, text, expected_id=None: None
    def run_cli(self, cmd, *extra, load=None):
        self.renew()
        argv = [cmd, "--scope", self.scope, "--flags", self.flags, "--workdir", os.path.join(self.tmp, "w"), "--script", STUB, "--control", self.fc.url, "--wa-db", self.db, *extra]
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            CLI.main(argv, clock=self.clock, memory=self.mem, r1_load=load or self.load_ok)
        return json.loads(buf.getvalue())
    def sent(self): return json.load(open(self.stub))["sent"] if os.path.exists(self.stub) else []
    def test_E16_externo_valido_abre_uma_vez_e_o_replay_nao_reenvia(self):
        self.assertEqual(self.ext().reasons(), []); p = self.run_cli("prepare", "--fields", self.fields)
        r = self.run_cli("open", "--r1-aprovado", "valmont-chat"); self.assertEqual(r["state"], "FOLLOWUP_READY"); self.assertEqual([s["para"] for s in self.sent()], [EXT])
        with self.assertRaises(Exception): self.run_cli("open", "--r1-aprovado", "valmont-chat")
        self.assertEqual(len(self.sent()), 1)
    def test_E17_sem_consentimento_nada_e_preparado_nem_enviado(self):
        self.ext(cfg_over={"externo": {}}); p = self.run_cli("prepare", "--fields", self.fields)
        plan = json.load(open(os.path.join(self.tmp, "w", "plan.json"))); self.assertEqual(plan["manifests"], [])          # nenhuma previa R1 foi pedida para um terceiro sem consentimento
        self.assertIn("consentimento:sem_consentimento", plan["excluded"][0]["reason"])
        with self.assertRaises(Exception): self.run_cli("open", "--r1-aprovado", "valmont-chat")
        self.assertEqual(self.sent(), [])
    def test_E18_bloqueio_vigente_de_teste_a_terceiros_nao_e_contornado(self):
        self.ext(); os.environ["STUB_MODE"] = "bloqueio_teste_terceiros"; self.addCleanup(os.environ.pop, "STUB_MODE", None)
        self.run_cli("prepare", "--fields", self.fields); plan = json.load(open(os.path.join(self.tmp, "w", "plan.json")))
        self.assertEqual(plan["manifests"], []); self.assertIn("R1_RECUSOU", plan["excluded"][0]["reason"])                # a rota oficial recusou a previa: nao ha previa, nao ha abertura
        with self.assertRaises(Exception): self.run_cli("open", "--r1-aprovado", "valmont-chat")
        self.assertEqual(self.sent(), [])
    def test_E19_exclusividade_perdida_no_meio_para_o_envio(self):
        self.ext(); self.run_cli("prepare", "--fields", self.fields); reg = EX.ConversationExclusivity(json.load(open(self.scope))["exclusividade"]["registry"], self.clock)
        reg.release([EXT], PL.OWNER); reg.claim([EXT], "outro_processo", "r", 600)                       # outro processador assume a conversa
        argv = ["open", "--scope", self.scope, "--flags", self.flags, "--workdir", os.path.join(self.tmp, "w"), "--script", STUB, "--control", self.fc.url, "--wa-db", self.db, "--r1-aprovado", "x"]
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf): CLI.main(argv, clock=self.clock, memory=self.mem, r1_load=self.load_ok)
        r = json.loads(buf.getvalue()); self.assertEqual(r["state"], "BLOCKED"); self.assertIn("exclusividade_sem_concessao_ou_fence", " ".join(map(str, r["reasons"])))
        self.assertEqual(self.sent(), [])                                                                       # o portao final recusou: nada saiu
    def test_E20_isolar_liberar_e_rollback(self):
        self.ext(); json.dump({"chats": {}, "floor_ms": 1}, open(json.load(open(self.scope))["exclusividade"]["intake_state"], "w"))
        reg = EX.ConversationExclusivity(json.load(open(self.scope))["exclusividade"]["registry"], self.clock); reg.release([EXT], PL.OWNER)
        r = self.run_cli("isolar"); self.assertIn(EXT, r["concedida"]); self.assertEqual(reg.holder(EXT)["owner"], PL.OWNER); self.assertLessEqual(reg.holder(EXT)["expires"] - T0, 3600)
        self.assertTrue(EX.IntakeSuppressor(json.load(open(self.scope))["exclusividade"]["intake_state"], self.tmp).contained([EXT], T0 + 1795))
        self.run_cli("rollback"); self.assertIsNone(reg.holder(EXT)); self.assertFalse(json.load(open(self.scope))["enabled"])      # rollback devolve a conversa e fecha o escopo
        ev = [e[3] for e in reg.audit_trail()]; self.assertIn("liberada", ev)
