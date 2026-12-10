"""CLI do piloto. Subcomandos: preflight (somente leitura), prepare, open, tick, status, rollback. NADA aqui liga flag, cria tarefa, reinicia servico
ou escreve em producao por conta propria: ligar o piloto e uma edicao explicita do arquivo de escopo e do arquivo de flags, depois da autorizacao do Valmont."""
import argparse, ast, json, os, sqlite3, sys, time, hashlib
from pathlib import Path
from . import pilot as PL
from isis_exec_flow.briefing import Briefing
from isis_exec_flow import mission as MS, matrix as MX
from isis_exec_flow.util import EFError, Blocked

OFFICIAL = "/root/.openclaw/workspace/tools/isis_enviar_whatsapp.py"
MEMORY = "/root/.openclaw/workspace/tools/isis_memory_intelligence.py"
NEEDED_FLAGS = ("--para", "--texto-stdin", "--dry-run", "--tarefa", "--r1-direto", "--r1-aprovacao-id")
PROD_STATE = ["/root/.openclaw/workspace/state/isis_r1_integridade_v1/attempts.sqlite3", "/root/.openclaw/workspace/state/isis_r1_integridade_v1/direct_previews.sqlite3",
              "/root/.openclaw/workspace/state/isis_enviar_whatsapp/log.jsonl"]

def _sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()[:16]

def preflight(scope_path, flags_path, control_url="http://127.0.0.1:8787", official=OFFICIAL, memory=MEMORY, wa_db=PL.WA_DB, state_files=PROD_STATE):
    """Somente leitura. Cada item: {check, ok, detail}. 'pronto' = tudo ok E o piloto ainda desligado (nada ativo sem autorizacao)."""
    out = []
    def chk(name, ok, detail=""):
        out.append({"check": name, "ok": bool(ok), "detail": str(detail)[:200]})
    sc = PL.PilotScope(scope_path)
    chk("escopo_lido", sc.why is None, sc.why or "ok")
    chk("piloto_desligado_antes_da_autorizacao", sc.cfg.get("enabled") is not True, "enabled=%r" % sc.cfg.get("enabled"))
    try:
        from .exclusivity import assess
        ex = sc.cfg.get("exclusividade") or {}; adm = PL.PilotAdmission(sc)
        digits = "".join(ch for ch in sc.route.split("@")[0] if ch.isdigit())
        att = PL.verified_attestations(ex, Path(scope_path).with_name("attestation_public.pem"), sc.cfg.get("expires_epoch", 0), time.time())[0] if ex else {}
        miss = assess(sorted(set(sc.inbound_chats) | set(sc.self_chats)), digits in PL.OWNER_ROUTES, True, adm._gateway(ex), att, sc.cfg.get("expires_epoch", 0)) if ex else ["exclusividade_nao_configurada"]
        chk("exclusividade_possivel_pelos_processadores", not miss, ",".join(miss) or "todos contidos (intake pelo estado, gateway fechado ou atestado)")
    except Exception as e:
        chk("exclusividade_possivel_pelos_processadores", False, type(e).__name__)
    from isis_exec_flow.flags import Flags
    fl = Flags(path=flags_path).health()
    chk("flags_legiveis_e_desligadas", fl["ok"] and not any(fl["flags"].values()), json.dumps(fl["flags"]))
    try:
        tree = ast.parse(Path(official).read_text()); lits = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
        miss = [f for f in NEEDED_FLAGS if f not in lits]
        chk("rota_oficial_contrato_cli", not miss, "faltando: %s" % miss if miss else "6/6 opcoes presentes (AST)")
    except OSError as e:
        chk("rota_oficial_contrato_cli", False, type(e).__name__)
    try:
        c = sqlite3.connect("file:%s?mode=ro" % wa_db, uri=True, timeout=3)
        n = c.execute("select count(*) from messages where direction='inbound' and source in (?,?)", PL.LIVE_SOURCES).fetchone()[0]; c.close()
        chk("caixa_de_entrada_whatsapp_leitura", n > 0, "%d mensagens ao vivo legiveis (somente leitura)" % n)
    except sqlite3.Error as e:
        chk("caixa_de_entrada_whatsapp_leitura", False, type(e).__name__)
    if isinstance(sc.task_id, int):
        try:
            t = PL.ControlNotes(control_url).read_task(sc.task_id)
            chk("control_leitura_da_tarefa_piloto", t.get("status") not in ("concluida", "cancelada", "arquivada"), "status=%s" % t.get("status"))
        except (EFError, OSError, ValueError) as e:
            chk("control_leitura_da_tarefa_piloto", False, type(e).__name__)
    else:
        chk("control_leitura_da_tarefa_piloto", False, "tarefa de teste ainda nao definida no escopo")
    try:
        rc, o = PL.GovernedMemory(memory)._run(["status"])
        chk("memoria_governada_status", rc == 0, "status ok" if rc == 0 else "rc=%d" % rc)
    except (OSError, Exception) as e:
        chk("memoria_governada_status", False, type(e).__name__)
    st = {}
    for p in state_files:
        try:
            st[Path(p).name] = "%d:%s" % (os.stat(p).st_size, _sha(p))
        except OSError:
            st[Path(p).name] = "ausente"
    chk("estado_de_producao_lido_sem_escrita", True, json.dumps(st))
    return {"pronto_para_autorizacao": all(x["ok"] for x in out if x["check"] != "control_leitura_da_tarefa_piloto" or isinstance(sc.task_id, int)), "checks": out}

def _wire(a, clock, memory):
    return PL.wire(a.workdir, a.scope, a.flags, a.script, control_url=a.control, memory_script=a.memory, allow_real=a.real, clock=clock, memory=memory, wa_db=a.wa_db)

def subject(mission, ckey, what):
    from isis_exec_flow.util import digest
    return digest(["pilot", mission, ckey, what])

def _authorized(a, w, what):
    """Decisoes humanas (resolver, encerrar) exigem assinatura do canal autenticado sobre o assunto exato, nonce de uso unico: o agente nao as forja."""
    auth = json.loads(Path(a.auth).read_text())
    if not (auth.get("actor") == "valmont" and auth.get("authenticated") is True and auth.get("channel") == "authenticated_ui" and auth.get("plan_hash") == subject(a.mission, a.ckey, what)
            and _verifier(a)(auth) and w["store"].use_nonce(auth.get("nonce"), a.mission)):
        raise Blocked("decisao nao autenticada para este assunto", "EF_APROVACAO_INVALIDA")

def _exclusivity(a, clock, release=False):
    """isolar: concessao da conversa (ttl = resto da janela, max 1 h) + contencao do intake worker pelo estado dele (so aumenta, com copia de seguranca).
    liberar: devolve a concessao (a contencao do intake expira sozinha). Nao reinicia servico nem edita codigo."""
    from . import exclusivity as EX
    sc = PL.PilotScope(a.scope, clock); ex = sc.cfg.get("exclusividade") or {}
    if not ex.get("registry"):
        raise Blocked("escopo sem exclusividade configurada", "EF_EXCLUSIVIDADE_AUSENTE")
    reg = EX.ConversationExclusivity(ex["registry"], clock); chats = sorted(set(sc.inbound_chats) | set(sc.self_chats))
    if release or a.cmd == "liberar":
        reg.release(chats, PL.OWNER)
        try:
            PL.fence_path(ex).unlink()
        except OSError:
            pass
        return {"liberada": chats}
    why = sc.closed_reason()
    if why:
        raise Blocked("escopo fechado: %s" % why, "EF_ESCOPO_FECHADO")
    ttl = min(EX.MAX_TTL_S, sc.cfg["expires_epoch"] - clock())
    out = reg.claim(chats, PL.OWNER, sc.cfg["authorization_ref"], ttl)
    if ex.get("intake_state"):
        EX.IntakeSuppressor(ex["intake_state"], ex.get("backup_dir") or Path(ex["registry"]).parent / "backup").apply(chats, sc.cfg["expires_epoch"] + 300)
    fp = PL.fence_path(ex); tmp = fp.with_name(fp.name + ".tmp")
    tmp.write_text(json.dumps(out["fences"], sort_keys=True)); os.replace(tmp, fp)
    return {"concedida": chats, "fences": out["fences"], "expira": out["expires"]}

def _r1_load_real():
    """Funcao OFICIAL do R1 (isis_r1_integridade_v1.load_preview), usada sem consumir a previa."""
    sys.path.insert(0, str(Path(OFFICIAL).parent))
    import isis_r1_integridade_v1 as r1
    return r1.load_preview

def r1_verifier(plan, ref, r1_load):
    """Aprovacao NATIVA do R1 como fonte de autorizacao do piloto: vale so se a previa oficial existe, nao expirou, nao foi consumida e
    corresponde EXATAMENTE a rota, tarefa e texto do manifesto do plano; o auth carrega o hash do plano e a referencia da aprovacao do Valmont."""
    def verify(auth):
        try:
            ms = plan["manifests"]
            if len(ms) != 1 or not ref or auth.get("aprovado_por") != ref or auth.get("plan_hash") != plan["hash"] or auth.get("r1_approval_id") != ms[0]["approval_id"]:
                return False
            m = ms[0]
            r1_load(m["route"], m["task_id"], "\n".join(m["parts"]), expected_id=m["approval_id"])
            return True
        except Exception:
            return False
    return verify

def main(argv=None, clock=time.time, memory=None, r1_load=None):
    ap = argparse.ArgumentParser(prog="pilot_cli")
    ap.add_argument("cmd", choices=("preflight", "prepare", "open", "tick", "status", "rollback", "resolve", "close", "isolar", "liberar"))
    ap.add_argument("--scope", required=True); ap.add_argument("--flags", required=True)
    ap.add_argument("--workdir", default="./pilot_state"); ap.add_argument("--script", default=OFFICIAL); ap.add_argument("--control", default="http://127.0.0.1:8787")
    ap.add_argument("--memory", default=MEMORY); ap.add_argument("--wa-db", default=PL.WA_DB); ap.add_argument("--real", action="store_true", help="aceita a rota oficial de producao (so apos autorizacao)")
    ap.add_argument("--fields"); ap.add_argument("--auth"); ap.add_argument("--mission"); ap.add_argument("--ckey", default="pilot")
    ap.add_argument("--decision"); ap.add_argument("--evidence-ref")
    ap.add_argument("--r1-aprovado", help="referencia da aprovacao do Valmont a previa oficial R1 (usa o R1 nativo no lugar da assinatura Ed25519)")
    a = ap.parse_args(argv)
    if a.cmd == "preflight":
        r = preflight(a.scope, a.flags, a.control, memory=a.memory)
    elif a.cmd in ("isolar", "liberar"):
        r = _exclusivity(a, clock)
    elif a.cmd == "rollback":
        try:
            _exclusivity(a, clock, release=True)                        # a concessao tambem cai no rollback (e expira sozinha de qualquer forma)
        except Exception:
            pass
        Path(a.flags).write_text(json.dumps({"briefing": False, "matrix": False, "handoff": False}))
        sc = PL.PilotScope(a.scope)
        if sc.cfg:
            Path(a.scope).write_text(json.dumps({**sc.cfg, "enabled": False}, indent=1))
        r = {"rollback": "flags e escopo desligados"}
    else:
        w = _wire(a, clock, memory); sc = w["scope"]
        def bind(mid):
            m = w["store"].mission(mid)
            if not m:
                raise Blocked("missao desconhecida neste diretorio de trabalho", "EF_SEM_MISSAO")
            w["admission"].mission_id = mid
            w["task_view"].basis = m["body"]["basis_hash"]         # a base do briefing vem SEMPRE da missao persistida (cada comando e um processo novo)
        if a.cmd in ("tick", "status", "resolve", "close"):
            bind(a.mission)
        if a.cmd == "prepare":
            f = json.loads(Path(a.fields).read_text()); f["destinatarios"] = [sc.route]
            b = Briefing(f.pop("mission_key"), f); tv0 = w["task_view"]; tv0.basis = b.basis_hash
            out = MS.persist(w["store"], w["notes"], w["memory"] or _NullMem(), b, "valmont", sc.task_id, [{"ckey": a.ckey, "route": sc.route, "nome": f.get("nome", "")}], task_rev=tv0()["task_rev"], flags=w["flags"])
            w["admission"].mission_id = out["mission_id"]                    # a propria missao nao conta como "outra tarefa"
            plan = MX.build_plan(w["disp"].r1, w["disp"].g, mission_id=out["mission_id"], task_id=sc.task_id, task_rev=tv0()["task_rev"], basis_hash=b.basis_hash,
                                 template=f["template"], destinations=[{"ckey": a.ckey, "route": sc.route, "nome": f.get("nome", "")}], selected=None, now=w["clock"]())
            Path(a.workdir, "plan.json").write_text(json.dumps(plan, ensure_ascii=False))
            r = {"mission_id": out["mission_id"], "plan_hash": plan["hash"], "expires": plan["expires"], "baloes": f["template"], "para_assinar": "actor=valmont;channel=authenticated_ui;nonce;plan_hash"}
        elif a.cmd == "open":
            plan = json.loads(Path(a.workdir, "plan.json").read_text()); bind(plan["mission_id"])
            if a.r1_aprovado:
                from isis_exec_flow.util import digest
                aid = plan["manifests"][0]["approval_id"] if plan.get("manifests") else ""
                auth = {"actor": "valmont", "authenticated": True, "channel": "authenticated_ui", "nonce": digest(["r1", aid]), "plan_hash": plan["hash"], "r1_approval_id": aid, "aprovado_por": a.r1_aprovado}
                ver = r1_verifier(plan, a.r1_aprovado, r1_load or _r1_load_real())
                w["store"].event(plan["mission_id"], None, "r1_approval_source", approval_id=aid, ref=a.r1_aprovado, plan_hash=plan["hash"])
            else:
                auth = json.loads(Path(a.auth).read_text()); ver = _verifier(a)
            appr = MX.Approvals(w["store"], w["flags"], w["clock"], None, w["task_view"], verifier=ver)
            appr.approve(plan, auth); r = w["disp"].dispatch(plan, a.ckey)
        elif a.cmd == "resolve":
            _authorized(a, w, "resolve:" + str(a.decision)); w["ho"].resolve_decision(a.mission, a.ckey, "valmont", a.decision); r = {"state": w["store"].contact(a.mission, a.ckey)["state"]}
        elif a.cmd == "close":
            _authorized(a, w, "close:" + str(a.evidence_ref))
            w["ho"].close(a.mission, a.ckey, [{"kind": "response_received", "ref": a.evidence_ref}], actor="valmont"); r = {"state": w["store"].contact(a.mission, a.ckey)["state"], "report": w["reporter"].run(a.mission, a.ckey, sc.task_id)}
        elif a.cmd == "tick":
            r = PL.build_pilot(w, a.mission, a.ckey).tick()
        else:
            c = w["store"].contact(a.mission, a.ckey); r = {"state": c["state"], "fence": c["fence"], "pings": len(c["data"].get("followups", [])), "events": [k for k, _, _ in w["store"].events(a.mission, a.ckey)][-12:]}
    print(json.dumps(r, ensure_ascii=False, default=str, indent=1))
    return 0

class _NullMem:
    def save(self, d):
        pass

def _verifier(a):
    from isis_exec_flow.approval_channel import verifier_from_pem
    return verifier_from_pem(Path(a.scope).with_name("approval_public.pem").read_bytes())

if __name__ == "__main__":
    sys.exit(main())
