"""Piloto operacional MINIMO: um destinatario controlado, uma tarefa de teste. Nao reimplementa nada: liga a continuidade (Executor/Handoff, ja
homologados offline) aos mecanismos que EXISTEM: (1) caixa de entrada do WhatsApp = banco whatsapp-memory do coletor, SOMENTE LEITURA;
(2) Isis Control = POST /tasks/{id}/context (contrato real do conector add_task_context) com verificacao por leitura; (3) Memoria Governada =
isis_memory_intelligence.py record/recall; (4) envio = rota oficial isis_enviar_whatsapp.py via ScriptRoutePort (R1, recibos e travas ficam la dentro).
Falha fechada: sem arquivo de escopo, escopo desligado, vencido ou sem referencia de autorizacao = nada acontece."""
import json, re, sqlite3, subprocess, sys, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path
from isis_exec_flow.util import EFError, Blocked, route_canonical, is_individual, digest
from isis_exec_flow import ops

WA_DB = "/root/.openclaw/workspace/state/isis_whatsapp_memory/whatsapp-memory.sqlite3"
LIVE_SOURCES = ("messages.upsert:notify", "messages.upsert:append")      # historico sincronizado (messaging-history.set) NUNCA e entrada nova
OWNER = "fixer-piloto"

class PilotScope:
    """Arquivo JSON: {enabled, route, task_id, inbound_chats[], starts_epoch, expires_epoch, max_followups, authorization_ref}.
    Qualquer defeito (ausente, ilegivel, desligado, vencido, sem autorizacao, rota nao individual) = FECHADO."""
    def __init__(self, path, clock=time.time):
        self.path, self.clock, self.cfg, self.why = Path(path), clock, {}, None
        self.reload()
    def reload(self):
        self.cfg, self.why = {}, None
        try:
            d = json.loads(self.path.read_text())
            if not isinstance(d, dict):
                raise ValueError
            self.cfg = d
        except FileNotFoundError:
            self.why = "sem_arquivo_de_escopo"
        except (OSError, ValueError):
            self.why = "escopo_ilegivel"
    @property
    def route(self):
        return route_canonical(self.cfg.get("route", ""))
    @property
    def task_id(self):
        return self.cfg.get("task_id")
    @property
    def inbound_chats(self):
        return sorted({route_canonical(x) for x in [self.cfg.get("route", "")] + list(self.cfg.get("inbound_chats") or []) if x})
    @property
    def self_chats(self):
        """Conversa do titular consigo mesmo: no coletor tudo que ele digita no celular e 'outbound' (a Isis tambem, com prefixo)."""
        return sorted({str(x) for x in (self.cfg.get("self_chats") or []) if x})
    def closed_reason(self):
        c = self.cfg
        if self.why:
            return self.why
        if c.get("enabled") is not True:
            return "piloto_desligado"
        if not is_individual(self.route):
            return "rota_nao_individual"
        if not isinstance(self.task_id, int) or isinstance(self.task_id, bool) or self.task_id <= 0:
            return "tarefa_invalida"
        if not str(c.get("authorization_ref") or "").strip():
            return "sem_referencia_de_autorizacao"
        now = self.clock()
        if not (isinstance(c.get("starts_epoch"), (int, float)) and isinstance(c.get("expires_epoch"), (int, float))) or not (c["starts_epoch"] <= now <= c["expires_epoch"]):
            return "fora_da_janela"
        if c["expires_epoch"] - c["starts_epoch"] > 1800:
            return "janela_acima_de_1800s"
        return None
    def is_open(self):
        return self.closed_reason() is None

def fence_path(ex):
    """Arquivo com as fences recebidas na concessao (escrito por 'isolar'). Sem ele nao ha prova de posse: nada passa."""
    return Path(ex.get("fence_file") or Path(ex["registry"]).with_name("pilot_fences.json"))

PROC_ROOT = "/proc"
REQUIRE_ROOT = True        # autorizacao assinada pela raiz externa e obrigatoria; so os testes de unidade desligam isto, em memoria

def verified_attestations(ex, pub_path, until, now, runner=None, proc_root=None, uids=None):
    """Atestacoes validas = chave publica protegida (dono/permissoes/fixacao) + assinatura + hash do que o servico EXECUTA de fato.
    -> (atestadas, motivos_de_confianca)"""
    from .attestations import verify_attestations
    from .trust import check_trusted_file
    from . import executed as XE
    pin = (ex.get("key_pins") or {}).get("attestation_public.pem")
    bad = check_trusted_file(pub_path, pin, uids)
    if bad:
        return {}, ["chave_de_atestacao_nao_confiavel:" + b for b in bad]
    if not ex.get("attestations") or not ex.get("processor_exec"):
        return {}, []
    hashes, _ = XE.effective_hashes(ex, runner or XE.default_runner, proc_root or PROC_ROOT)
    return verify_attestations(ex["attestations"], pub_path, hashes, until, now), []

OWNER_ROUTES = ("5534996767170", "553496767170")      # titular (telefone com e sem o nono digito)

class PilotAdmission:
    """Admissao ADICIONAL ao escopo: (1) exclusividade da conversa garantida (concessao ativa do piloto em todos os aliases + todos os
    processadores contidos) e (2) politica de consentimento (titular: livre; terceiro: provas verificaveis). Qualquer duvida = motivo = nada sai."""
    def __init__(self, scope, clock=time.time, wa_db=WA_DB, other_missions=None, runner=None, proc_root=None, trust_uids=None):
        self.scope, self.clock, self.wa_db, self.other = scope, clock, wa_db, other_missions or (lambda route: False)
        self.mission_id = ""
        self.runner, self.proc_root, self.trust_uids = runner, proc_root, trust_uids
    def chats(self):
        return sorted(set(self.scope.inbound_chats) | set(self.scope.self_chats))
    def _gateway(self, ex):
        try:
            d = json.loads(Path(ex["gateway_config"]).read_text()); w = d["channels"]["whatsapp"] if "channels" in d else d["whatsapp"]
            a = (w.get("accounts") or {}).get(ex.get("account", "custom-1"), {})
            return {"dm_policy": a.get("dmPolicy", w.get("dmPolicy")), "self_chat_mode": bool(a.get("selfChatMode", w.get("selfChatMode", False))),
                    "allow_from": [re.sub(r"\D", "", str(x)) for x in (a.get("allowFrom") or w.get("allowFrom") or [])], "recipient": re.sub(r"\D", "", self.scope.route.split("@")[0])}
        except Exception:
            return {"dm_policy": "open", "self_chat_mode": True, "allow_from": [], "recipient": ""}       # nao legivel = pior caso
    def reasons(self):
        from .exclusivity import ConversationExclusivity, IntakeSuppressor, assess
        from .consent import evaluate
        self.scope.reload()                                         # sempre o arquivo de agora (desligar/alterar vale no proximo passo)
        cfg, why = self.scope.cfg, []
        from .trust import check_trusted_file
        why += ["escopo_nao_confiavel:" + b for b in check_trusted_file(self.scope.path, None, self.trust_uids)]
        ex = cfg.get("exclusividade") or {}
        route_digits = re.sub(r"\D", "", self.scope.route.split("@")[0])
        is_owner = route_digits in OWNER_ROUTES
        try:
            if not ex.get("registry"):
                why.append("exclusividade_nao_configurada")
            else:
                reg = ConversationExclusivity(ex["registry"], self.clock); chats = self.chats()
                try:
                    fences = json.loads(fence_path(ex).read_text())
                except (OSError, ValueError):
                    fences = None
                if not reg.holds(chats, OWNER, fences):
                    why.append("exclusividade_sem_concessao_ou_fence")
                until = cfg.get("expires_epoch", 0)
                att, tw = verified_attestations(ex, self.scope.path.with_name("attestation_public.pem"), until, self.clock(), self.runner, self.proc_root, self.trust_uids)
                why += tw
                contained = bool(ex.get("intake_state")) and IntakeSuppressor(ex["intake_state"], ".").contained(chats, until)
                why += assess(chats, is_owner, contained, self._gateway(ex), att, until)
        except Exception as e:
            why.append("exclusividade_erro:" + type(e).__name__)
        if REQUIRE_ROOT:
            from .trustroot import activation_reasons
            why += activation_reasons(self.scope.path, cfg, self.clock(), self.trust_uids)
        from .trust import check_trusted_file
        pem = self.scope.path.with_name("governance_public.pem")
        ver = None
        if pem.exists() and not (cfg.get("externo") is not None and check_trusted_file(pem, (ex.get("key_pins") or {}).get("governance_public.pem"), self.trust_uids)):
            from .consent import governance_verifier_from_pem
            ver = governance_verifier_from_pem(pem.read_bytes())
        if pem.exists() and ver is None and cfg.get("externo"):
            why.append("chave_de_governanca_nao_confiavel")
        c = evaluate(cfg, self.clock(), OWNER_ROUTES, cfg.get("vetoed_routes") or [], ver, self.wa_db, self.other)
        why += ["consentimento:" + x for x in c["reasons"]]
        return sorted(set(why))

class PilotGuards:
    """Encaixa no ponto de travas do portao unico: ALEM das travas existentes (inner), exige rota e tarefa do piloto. Consulta o escopo a cada
    chamada (desligar o arquivo bloqueia o proximo envio sem reiniciar nada)."""
    def __init__(self, inner, scope, admission=None):
        self.inner, self.scope, self.admission = inner, scope, admission
    def check(self, route, ckey, task_id):
        r = list(self.inner.check(route, ckey, task_id)) if self.inner is not None else []
        self.scope.reload()
        why = self.scope.closed_reason()
        if why:
            r.append("piloto_fechado:" + why)
        else:
            if route_canonical(route) != self.scope.route:
                r.append("piloto_destinatario_fora_do_escopo")
            if task_id != self.scope.task_id:
                r.append("piloto_tarefa_fora_do_escopo")
            r += (self.admission.reasons() if self.admission else ["admissao_nao_configurada"])
        return sorted(set(r))

class WhatsAppInbox:
    """Leitura SOMENTE LEITURA do coletor (mode=ro). So mensagens recebidas ao vivo, nos chats do escopo, apos o inicio do piloto, deduplicadas por
    message_id (o mesmo id aparece em varias fontes). Sem estado proprio: a deduplicacao e do ingest (rota, msg_id)."""
    def __init__(self, scope, db=WA_DB):
        self.scope, self.db = scope, db
    def poll(self, limit=200):
        if not self.scope.is_open():
            return []
        since_ms = int(self.scope.cfg["starts_epoch"] * 1000)
        chats = self.scope.inbound_chats
        q = ("select min(id), ts_ms, message_id, chat_jid, content, media_type from messages where direction='inbound' and ts_ms>=? and source in (%s) and chat_jid in (%s) "
             "and message_id is not null group by message_id order by ts_ms, min(id) limit ?" % (",".join("?" * len(LIVE_SOURCES)), ",".join("?" * len(chats))))
        c = sqlite3.connect("file:%s?mode=ro" % self.db, uri=True, timeout=3)
        try:
            rows = c.execute(q, (since_ms, *LIVE_SOURCES, *chats, limit)).fetchall()
            rows = list(rows)
            sc = self.scope.self_chats
            if sc:
                q2 = ("select min(id), ts_ms, message_id, chat_jid, content, media_type from messages where direction='outbound' and ts_ms>=? and source in (%s) and chat_jid in (%s) "
                      "and message_id is not null and message_id not like '3EB0%%' and coalesce(content,'') not like '%%Ísis:%%' and coalesce(content,'') not like '%%Ísis Prado:%%' "
                      "and coalesce(media_type,'') not in ('reaction','reactionMessage') group by message_id order by ts_ms, min(id) limit ?"
                      % (",".join("?" * len(LIVE_SOURCES)), ",".join("?" * len(sc))))
                rows += c.execute(q2, (since_ms, *LIVE_SOURCES, *sc, limit)).fetchall()
        finally:
            c.close()
        rows.sort(key=lambda r: (r[1], r[0]))
        return [{"msg_id": m, "seq": ts, "chat": jid, "body": (txt or "").strip() or "[mensagem sem texto: %s]" % (media or "midia")} for _id, ts, m, jid, txt, media in rows]

class ControlNotes:
    """Contrato REAL do Control (control-delegate.js / control-read.js): POST {API}/tasks/{id}/context {note, source}; leitura GET /tasks/{id}.
    Idempotente por marcador [ef:chave] na nota: antes de escrever le a tarefa; depois de escrever le de novo e SO considera persistido se o marcador apareceu.
    Cada nota dispara a reavaliacao leve do Control: por isso so transicoes relevantes sao reportadas (ver Reporter.RELEVANT)."""
    def __init__(self, base_url="http://127.0.0.1:8787", source="isis-executive-flow-pilot", timeout=10):
        u = urllib.parse.urlparse(base_url)
        if u.hostname not in ("127.0.0.1", "localhost") or u.scheme != "http" or u.username or u.password:
            raise ValueError("Control so por loopback")
        self.base, self.source, self.timeout = base_url.rstrip("/"), source, timeout
    def _req(self, path, body=None):
        req = urllib.request.Request(self.base + path, method="POST" if body is not None else "GET", data=None if body is None else json.dumps(body, ensure_ascii=False).encode(),
                                     headers={"content-type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return r.status, json.loads(r.read().decode() or "{}")
        except urllib.error.HTTPError as e:
            return e.code, {}
    def _has(self, task_id, marker):
        st, d = self._req("/tasks/%d" % task_id)
        if st != 200:
            raise EFError("Control nao respondeu a leitura (HTTP %s)" % st, "EF_CONTROL")
        return marker in json.dumps(d.get("events") or [], ensure_ascii=False)
    def read_task(self, task_id):
        st, d = self._req("/tasks/%d" % task_id)
        if st != 200 or not isinstance(d.get("task"), dict):
            raise EFError("Control nao respondeu a leitura (HTTP %s)" % st, "EF_CONTROL")
        return d["task"]
    def note(self, task_id, key, text):
        marker = "[ef:%s]" % key[:16]
        if self._has(task_id, marker):
            return "ja_registrada"
        st, _ = self._req("/tasks/%d/context" % task_id, {"note": marker + " " + text, "source": self.source})
        if st != 200 or not self._has(task_id, marker):
            raise EFError("Control nao confirmou a persistencia (HTTP %s)" % st, "EF_CONTROL")
        return "registrada"

    def save_briefing(self, task_id, rev, payload):
        """Interface esperada por mission.persist: registra so revisao, hash e objetivo (nunca o briefing inteiro) como nota idempotente."""
        f = payload.get("fields") or {}
        self.note(task_id, digest(["briefing", task_id, rev, payload.get("hash")]), "Briefing revisao %s, hash %s, objetivo: %s." % (rev, str(payload.get("hash"))[:12], str(f.get("objetivo", ""))[:120]))

class GovernedMemory:
    """Memoria Governada real via isis_memory_intelligence.py. 'record' NAO e idempotente no script (id novo a cada chamada): por isso 'recall' do
    marcador antes de gravar. Fatos duradouros so (kind fact/decision/episode), sem sequencias numericas longas (telefone/Pix: o script supersede fatos desse tipo)."""
    KINDS = ("fact", "decision", "episode")
    def __init__(self, script, python=None, run=None, source="isis-executive-flow-pilot"):
        self.script, self.python, self.run, self.source = script, python or sys.executable, run or self._run, source
    def _run(self, argv):
        p = subprocess.run([self.python, self.script] + argv, capture_output=True, text=True, timeout=60)
        return p.returncode, p.stdout
    def save_fact(self, key, kind, text, entity=None, evidence=None):
        if kind not in self.KINDS or re.search(r"\d{8,}", text) or len(text) > 600:
            raise EFError("fato fora da politica da memoria do piloto", "EF_MEMORIA_POLITICA")
        marker = "[ef:%s]" % key[:16]
        rc, out = self.run(["recall", marker, "--limit", "3"])
        if rc != 0:
            raise EFError("memoria governada indisponivel para conferir duplicidade", "EF_MEMORIA")
        if marker in out:
            return "ja_registrado"
        a = ["record", "--kind", kind, "--text", marker + " " + text, "--source", self.source, "--confirmed"]
        if entity:
            a += ["--entity", entity]
        if evidence:
            a += ["--evidence", evidence]
        rc, out = self.run(a)
        if rc != 0 or not re.search(r'"ok":\s*true', out):
            raise EFError("memoria governada nao confirmou o registro", "EF_MEMORIA")
        return "registrado"

class PilotDecider:
    """Decisor DETERMINISTICO do piloto, sem LLM e sem custo: silencio -> lembrete do catalogo (limites no Executor); QUALQUER resposta do destinatario ->
    revisao humana (sem texto livre automatico). Um decisor com LLM pode ser injetado depois; ele so produz acao estruturada, como este."""
    def __init__(self, count_pings, quiet_for, silence_s):
        self.count_pings, self.quiet_for, self.silence_s = count_pings, quiet_for, silence_s
    def __call__(self, ctx):
        if ctx["inbound"] is not None:
            return {"type": "human_review"}                    # sem template: o Executor encaminha a decisao humana e nao envia
        q = self.quiet_for()
        if q is None or q < self.silence_s:
            return None                                        # ainda dentro da janela de silencio: nada a fazer
        n = self.count_pings() + 1
        return {"type": "followup_ping", "template": "lembrete_%d" % n, "slots": {}} if n <= 9 else None

class Reporter:
    """Control (operacional) e Memoria (duradouro) so de transicoes RELEVANTES, uma vez cada (marcador por contato+estado+versao do evento)."""
    RELEVANT = {"FOLLOWUP_ACTIVE": "Continuidade assumida pelo executor (handoff apos recibo R1).", "NEEDS_DECISION": "Aguardando decisao humana (resposta recebida ou limite).",
                "FOLLOWUP_RECONCILE": "Envio de continuidade a conciliar; nada novo sai ate conciliar.", "MANUAL_HOLD": "Intervencao manual: automacao suspensa.",
                "DONE": "Missao do contato concluida por evidencia.", "UNKNOWN": "Resultado de envio incerto; sem reenvio."}
    def __init__(self, store, notes, memory=None):
        self.s, self.notes, self.memory = store, notes, memory
    def run(self, mid, ck, task_id):
        out = []
        c = self.s.contact(mid, ck)
        st = c["state"]
        if st not in self.RELEVANT:
            return out
        epoch = sum(1 for k, _, p in self.s.events(mid, ck) if k in ("state", "handoff_accepted", "needs_decision", "suspended", "closed", "followup_reconciled", "unknown_resolved"))
        key = digest(["rep", mid, ck, st, epoch])
        if any(k == "control_report" and p.get("key") == key for k, _, p in self.s.events(mid, ck)):
            return out
        try:
            r = self.notes.note(task_id, key, "Executive Flow piloto: %s (estado %s)." % (self.RELEVANT[st], st))
            self.s.event(mid, ck, "control_report", key=key, state=st, result=r)
            out.append(("control", r))
        except EFError as e:
            self.s.event(mid, ck, "control_report_failed", code=e.code, state=st)       # nao bloqueia a missao: tenta de novo no proximo tick
            out.append(("control", e.code))
        if st == "DONE" and self.memory is not None:
            try:
                out.append(("memory", self.memory.save_fact(key, "episode", "Piloto Executive Flow: missao de continuidade concluida por evidencia na tarefa %d." % task_id)))
            except EFError as e:
                self.s.event(mid, ck, "memory_report_failed", code=e.code)
                out.append(("memory", e.code))
        return out

class Pilot:
    """Um passo ('tick') da continuidade para o unico contato do piloto. Idempotente e seguro de repetir."""
    def __init__(self, scope, store, handoff, executor, inbox, reporter, disp, clock, mission_id, ckey, admission=None):
        self.admission = admission
        self.scope, self.s, self.h, self.x, self.inbox, self.rep, self.disp, self.clock, self.mid, self.ck = scope, store, handoff, executor, inbox, reporter, disp, clock, mission_id, ckey
    def _pings(self):
        return len(self.s.contact(self.mid, self.ck)["data"].get("followups", []))
    def _quiet_for(self):
        """Segundos desde a ultima saida (abertura ou lembrete); None se nao ha ponto de referencia."""
        d = self.s.contact(self.mid, self.ck)["data"]
        ref = max(d.get("last_ping", 0), d.get("reserved_at", 0))
        return (self.clock() - ref) if ref else None
    def tick(self):
        self.scope.reload()
        why = self.scope.closed_reason()
        if why:
            return {"ok": False, "fechado": why}
        m = self.s.mission(self.mid)
        c = self.s.contact(self.mid, self.ck)
        if not m or not c or m["task_id"] != self.scope.task_id or route_canonical(c["route"]) != self.scope.route:
            return {"ok": False, "fechado": "missao_fora_do_escopo"}                     # o piloto NUNCA age em outra missao/contato
        adm = self.admission.reasons() if self.admission else ["admissao_nao_configurada"]
        if adm:
            return {"ok": False, "fechado": "admissao", "motivos": adm}                 # sem exclusividade garantida ou sem consentimento verificado: nada acontece
        res = {"ok": True, "ingested": 0, "steps": [], "report": []}
        inbox_ok = True
        try:
            for msg in self.inbox.poll():
                r = self.h.ingest_inbound(self.scope.route, msg["msg_id"], msg["seq"], msg["body"])
                res["ingested"] += 1 if r.get("stored") else 0
        except (sqlite3.Error, OSError) as e:
            res["inbox_error"] = type(e).__name__; inbox_ok = False                       # sem ler a caixa de entrada nao ha como saber se o destinatario respondeu: NADA sai neste tick
        try:
            res["sweep"] = ops.sweep(self.s, self.disp, self.clock)
        except EFError as e:
            res["sweep_error"] = e.code
        c = self.s.contact(self.mid, self.ck)
        try:
            if inbox_ok and c["state"] in ("FOLLOWUP_READY", "FOLLOWUP_ACTIVE", "WAITING"):
                cl = self.h.claim(self.mid, self.ck, OWNER)
                res["steps"] = self.x.step(self.mid, self.ck, OWNER, cl["fence"], PilotDecider(self._pings, self._quiet_for, self.scope.cfg.get("silence_s", 14400)))
        except EFError as e:                                                              # inclui Blocked: Control fora do ar, flag desligada, fencing, travas
            res["blocked"] = e.code
        res["state"] = self.s.contact(self.mid, self.ck)["state"]
        res["report"] = self.rep.run(self.mid, self.ck, self.scope.task_id)
        return res

class ControlTaskView:
    """task_rev/basis do Control para o portao. A revisao deriva SO de campos materiais (status, titulo, oculta): as notas que o proprio piloto grava
    NAO mudam a revisao (senao cada nota revogaria a missao). Tarefa encerrada/ocultada/renomeada = revisao nova = a automacao para."""
    def __init__(self, notes, task_id, basis_hash):
        self.notes, self.task_id, self.basis = notes, task_id, basis_hash
    def __call__(self):
        t = self.notes.read_task(self.task_id)
        rev = int(digest([t.get("status"), t.get("title"), t.get("hidden_at")])[:8], 16)
        return {"task_rev": rev, "basis_hash": self.basis}

class _NoLocalGuards:
    """As travas vigentes (veto, silencio, horario, agenda, identidade, repeticao) rodam DENTRO da rota oficial no momento do envio; aqui so vale o escopo."""
    def check(self, route, ckey, task_id):
        return []

def wire(workdir, scope_path, flags_path, route_script, control_url="http://127.0.0.1:8787", memory_script=None, allow_real=False,
         clock=time.time, notes=None, memory=None, inbox=None, wa_db=WA_DB, port=None, inner_guards=None, max_followups=None, min_interval_s=None, basis_hash=None):
    """Monta o piloto sobre os mecanismos existentes. allow_real=False recusa o script de producao (so staging/stub)."""
    from isis_exec_flow.flags import Flags
    from isis_exec_flow.store import Store
    from isis_exec_flow.dispatch import Dispatcher
    from isis_exec_flow.handoff import Handoff, Executor
    from isis_exec_flow.policy import FollowupPolicy
    wd = Path(workdir); wd.mkdir(parents=True, exist_ok=True)
    scope = PilotScope(scope_path, clock)
    flags = Flags(path=flags_path)
    store = Store(str(wd / "mission.db"), clock=clock)
    notes = notes or ControlNotes(control_url)
    port = port or __import__("isis_exec_flow.ports", fromlist=["x"]).ScriptRoutePort(route_script, allow_real=allow_real)
    admission = PilotAdmission(scope, clock, wa_db)
    admission.other = lambda route: bool(store.routes_in_other_missions(route, admission.mission_id))
    guards = PilotGuards(inner_guards or _NoLocalGuards(), scope, admission)
    fp = FollowupPolicy(max_attempts=max_followups if max_followups is not None else scope.cfg.get("max_followups", 2),
                        min_interval_s=min_interval_s if min_interval_s is not None else scope.cfg.get("min_interval_s", 14400.0))
    tv = ControlTaskView(notes, scope.task_id or 0, basis_hash)
    disp = Dispatcher(store, port, port, guards, flags, clock, tv)
    ho = Handoff(store, flags, clock)
    ex = Executor(ho, store, port, port, guards, fp, clock, tv)
    mem = memory if memory is not None else (GovernedMemory(memory_script) if memory_script else None)
    return {"scope": scope, "flags": flags, "store": store, "notes": notes, "port": port, "disp": disp, "ho": ho, "ex": ex, "memory": mem,
            "inbox": inbox or WhatsAppInbox(scope, wa_db), "reporter": Reporter(store, notes, mem), "task_view": tv, "clock": clock, "admission": admission}

def build_pilot(w, mission_id, ckey):
    w["admission"].mission_id = mission_id
    return Pilot(w["scope"], w["store"], w["ho"], w["ex"], w["inbox"], w["reporter"], w["disp"], w["clock"], mission_id, ckey, w.get("admission"))
