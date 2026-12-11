"""Attention Center - camada executiva SOMENTE LEITURA sobre componentes existentes (P04, Foresight, tarefas, histórico do AC).
Não cria motor, não agenda, não envia, não liga nada bloqueado. Lê o que eles já mantêm e devolve candidatos e um PLANO consultivo.
Seleção (não só antiguidade): IMPACTO (prioridade, categoria), RISCO (prazo/horizonte, escalada, tentativas), PRAZO, RESPONSABILIDADE (de quem é a bola) e
RESOLUBILIDADE (há próxima ação concreta; sem ela a Ísis investiga antes de cobrar). A mesma demanda vista por P04, Foresight e tarefas vira UM item.
Fadiga: histórico existente (log do AC, last_alert do Foresight, last_attempt do P04) -> cooldown crescente; só reescala se o risco CRESCE."""
import json, re, sqlite3, time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/Sao_Paulo")
WS = Path("/root/.openclaw/workspace")
TASKDB = "/root/isis-task-panel/data/tasks.sqlite3"
FECHADAS = ("concluida", "concluido", "cancelada", "cancelado", "arquivada", "arquivado")
URGENTE = ("urgente", "urgent", "critica", "crítica", "p0", "p1")
ALTA = ("alta", "high", "p2")
BAIXA = ("baixa", "low", "p3", "p4")
COOLDOWN_H = (0, 6, 24, 48)          # por nº de avisos nos últimos 7 dias (0,1,2,3+)
TETO_PRECISO_12H = 3
LIMIAR_PRECISO = 55   # = risco vivo (vencido até 3d ou prazo até 72h). Backlog 3-14d fica no resumo 'atrasadas'; calibrado sobre dados reais (36 de 164 demandas)
CATEG_IMPACTO = {"PAYMENT": 8, "MEETING": 6, "EVENT": 6, "DOCUMENT": 4, "PURCHASE": 3, "appointment": 6, "quote": 4}


def _ro(p):
    return sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=3)


def _h(due, agora):
    try:
        d = datetime.fromisoformat(str(due).replace(" ", "T")[:25])
        if d.tzinfo is None: d = d.replace(tzinfo=TZ)
        return (d.timestamp() - agora) / 3600
    except Exception:
        return None


def _ts(s):
    try:
        d = datetime.fromisoformat(str(s)[:25])
        if d.tzinfo is None: d = d.replace(tzinfo=TZ)
        return d.timestamp()
    except Exception:
        return 0


def bloqueios(ws=None):
    """O que está deliberadamente desligado (não é contornado): wake executivo e P04 fora de ACTIVE_GOVERNED."""
    ws = ws or WS; b = []
    if (ws / "state/executive/WAKE_DESLIGADO").exists(): b.append("wake_executivo_desligado")
    try:
        with open(ws / "state/proactive_followup_orchestrator/config.json") as f: modo = json.load(f).get("mode")
        if modo != "ACTIVE_GOVERNED": b.append("p04_fora_de_active_governed")
    except Exception:
        b.append("p04_config_ilegivel")
    return b


# ---------------------------------------------------------------- leitura (só leitura)
def _tarefas_abertas(taskdb):
    """{id: dict} das tarefas realmente abertas. None se ilegível (então nada que dependa disso vira candidato: investigar antes de cobrar)."""
    try:
        c = _ro(taskdb)
        try:
            q = ("select id,title,status,priority,owner,waiting_for,next_action,due_at from tasks where completed_at is null and hidden_at is null "
                 "and status not in (%s)" % ",".join("?" * len(FECHADAS)))
            return {r[0]: dict(zip(("id", "titulo", "status", "prioridade", "dono", "aguardando", "proxima_acao", "prazo"), r)) for r in c.execute(q, FECHADAS)}
        finally: c.close()
    except Exception:
        return None


def candidatos(ws=None, taskdb=None, agora=None):
    """Registros por demanda, já correlacionados: tarefa (id exato), Foresight (task_id exato) e P04 (conversa; P04 não referencia tarefa)."""
    ws = ws or WS; taskdb = taskdb or TASKDB; agora = agora or time.time(); abertas = _tarefas_abertas(taskdb); dem = {}
    def item(k, **b): return dem.setdefault(k, {"demanda": k, "fontes": [], "chaves": [], "tentativas": 0, "escalado": False, "vence_em_h": None, "categorias": set(), "ultimo_aviso": 0, **b})
    if abertas is not None:
        for t in abertas.values():
            if t["status"] != "aguardando_valmont": continue
            d = item(f"t{t['id']}", origem="tarefa", origem_id=str(t["id"]), resumo=(t["titulo"] or "")[:120], tarefa=t)
            d["fontes"].append("tarefas"); d["chaves"].append(f"tarefa:{t['id']}"); d["vence_em_h"] = _h(t["prazo"], agora)
    try:
        c = _ro(ws / "state/isis_executive_foresight/foresight.sqlite3")
        for tid, hz, cat, due, st, last in c.execute("select task_id, horizon_hours, category, due_at, state, last_alert_at from milestones where state in ('pending','due')"):
            if abertas is None or tid not in abertas: continue          # milestone de tarefa fechada/oculta/ilegível não é compromisso aberto
            t = abertas[tid]; d = item(f"t{tid}", origem="tarefa", origem_id=str(tid), resumo=(t["titulo"] or "")[:120], tarefa=t)
            if "foresight" not in d["fontes"]: d["fontes"].append("foresight")
            d["chaves"].append(f"foresight:{tid}:{hz}"); d["categorias"].add(cat); h = _h(due, agora)
            if h is not None and (d["vence_em_h"] is None or h < d["vence_em_h"]): d["vence_em_h"] = h
            d["ultimo_aviso"] = max(d["ultimo_aviso"], _ts(last))
        c.close()
    except Exception:
        pass
    try:
        c = _ro(ws / "state/proactive_followup_orchestrator/followup.sqlite3")
        for pid, conv, cat, resumo, tent, nxt, last, esc in c.execute(
                "select pending_id, conversation_key, category, ask_summary, attempts, next_due_at, last_attempt_at, escalated from followups where status='tracking'"):
            d = item(f"p{pid}", origem="whatsapp", origem_id=None, resumo=(resumo or "")[:120], tarefa=None)       # conversation_key não é exposta
            d["fontes"].append("p04"); d["chaves"].append(f"p04:{pid}"); d["tentativas"] += tent or 0; d["escalado"] = bool(esc); d["categorias"].add(cat)
            d["vence_em_h"] = _h(nxt, agora); d["ultimo_aviso"] = max(d["ultimo_aviso"], _ts(last))
        c.close()
    except Exception:
        pass
    return list(dem.values())


def historico_existente(ws=None, agora=None):
    """{demanda: {'n7', 'ts', 'preciso12'}} a partir do log do AC (avisos reais de tarefa). Foresight/P04 entram via ultimo_aviso nos candidatos."""
    ws = ws or WS; agora = agora or time.time(); h = {}
    try:
        with open(ws / "state/isis_alerta/log.jsonl") as f: linhas = f.read().splitlines()[-6000:]
    except Exception:
        return h
    for l in linhas:
        try: d = json.loads(l)
        except Exception: continue
        m = re.match(r"tarefa:(\d+)", d.get("chave") or "")
        if d.get("ev") != "enviado" or not m: continue
        ts = _ts(d.get("ts")); e = h.setdefault(f"t{m.group(1)}", {"n7": 0, "ts": 0, "preciso12": 0})
        if agora - ts < 7 * 86400: e["n7"] += 1
        e["ts"] = max(e["ts"], ts)
        if agora - ts < 12 * 3600 and (d.get("prioridade", 2) or 0) >= 1: e["preciso12"] += 1
    return h


# ---------------------------------------------------------------- seleção (pura)
def _prio(p):
    p = str(p or "").lower()
    return 30 if p in URGENTE else 20 if p in ALTA else 5 if p in BAIXA else 10


def pontuar(c, agora=None):
    """Pontuação transparente. Devolve componentes, responsabilidade, resolubilidade, score e nível (executivo vai no máximo a 'preciso')."""
    t = c.get("tarefa") or {}; h = c.get("vence_em_h")
    impacto = min(30, _prio(t.get("prioridade")) + max([CATEG_IMPACTO.get(x, 0) for x in c.get("categorias", ())] or [0]))
    if h is None: risco, prazo = 5, 0
    elif 0 <= h <= 24: risco, prazo = 30, 20
    elif 24 < h <= 72: risco, prazo = 20, 12
    elif h > 72: risco, prazo = 5, 5
    elif h >= -72: risco, prazo = 25, 20            # vencido até 3 dias: risco vivo
    elif h >= -14 * 24: risco, prazo = 15, 5        # 3-14 dias: já é backlog
    else: risco, prazo = 5, 0                        # >14 dias: abandono/limbo, não urgência
    if c.get("escalado") or c.get("tentativas", 0) >= 2: risco = min(30, risco + 10)
    dono = str(t.get("dono") or "").lower(); aguard = str(t.get("aguardando") or "").lower(); st = t.get("status")
    if "p04" in c["fontes"] and "tarefas" not in c["fontes"]: resp = 1.0 if c.get("escalado") else 0.3          # P04 cuida do terceiro; sobe ao Valmont só escalado
    elif st == "aguardando_valmont": resp = 1.0 if aguard.startswith("valmont") else 0.7 if not aguard else 0.3
    else: resp = 0.5 if (h is not None and 0 <= h <= 24) else 0.0                                              # com a Ísis: só ciência se o prazo é iminente
    na = str(t.get("proxima_acao") or "").strip(); resolvel = len(na) >= 15 or "p04" in c["fontes"]
    score = (impacto + risco + prazo) * resp + (10 if resolvel else 0)
    if resp == 0: nivel, acao = "info", "acompanhar"
    elif not resolvel: nivel, acao = "info", "investigar"          # sem próxima ação concreta: a Ísis investiga antes de cobrar
    elif score >= LIMIAR_PRECISO: nivel, acao = "preciso", "decidir"
    else: nivel, acao = "info", "acompanhar"
    return {"score": round(score, 1), "impacto": impacto, "risco": risco, "prazo": prazo, "resp": resp, "resolvel": resolvel, "nivel": nivel, "acao": acao}


def _janela(agora):
    """Retenção noturna 22h-07h: fora da janela o aviso espera até 07:00."""
    h = datetime.fromtimestamp(agora, TZ)
    if 7 <= h.hour < 22: return agora
    sete = h.replace(hour=7, minute=0, second=0, microsecond=0).timestamp()
    return sete + 86400 if h.hour >= 22 else sete


def veredito(c, hist=None, agora=None):
    """Decisão consultiva para UMA demanda. hist: {'n7','ts','risco','score'} do último aviso. Nunca rebaixa nem cria alerta crítico."""
    agora = agora or time.time(); hist = hist or {}; p = pontuar(c, agora); ts = max(hist.get("ts", 0), c.get("ultimo_aviso", 0)); n = hist.get("n7", 0)
    item = {"demanda": c["demanda"], "chaves": c["chaves"], "fontes": c["fontes"], "origem": c.get("origem"), "nivel": p["nivel"], "acao": p["acao"], "score": p["score"],
            "por_que": {k: p[k] for k in ("impacto", "risco", "prazo", "resp", "resolvel")}, "enviar": False, "agrupar": False, "quando": None, "motivo": ""}
    if p["nivel"] != "preciso": item["motivo"] = {"investigar": "sem próxima ação concreta: a Ísis investiga antes de cobrar", "acompanhar": "abaixo do limiar ou bola com a Ísis/terceiro"}[p["acao"]]; return item
    cd = COOLDOWN_H[min(n, 3)] * 3600 if ts else 0; livre = agora - ts >= cd
    cresceu = bool(ts) and (p["risco"] >= hist.get("risco", p["risco"]) + 10 or c.get("tentativas", 0) > hist.get("tentativas", c.get("tentativas", 0)))
    if ts and not livre and not (cresceu and agora - ts >= COOLDOWN_H[1] * 3600): item["motivo"] = f"em cooldown ({n} aviso(s) em 7d, último há {int((agora - ts) / 3600)}h)"; return item
    if ts and livre and not cresceu and n >= 3: item["motivo"] = f"cobrado {n}x em 7d sem aumento de risco: fica no resumo"; return item
    item["enviar"] = True; item["quando"] = _janela(agora); item["motivo"] = "decisão do Valmont necessária" + ("; risco cresceu" if cresceu else ""); return item


def planejar(cands, historico=None, agora=None):
    """Plano consultivo, função pura. historico: {demanda: {...}} (ver historico_existente). Teto de 'preciso'/12h; o excedente vira digest."""
    agora = agora or time.time(); historico = historico or {}
    ja = sum(h.get("preciso12", 0) for h in historico.values()); out = []
    for c in sorted(cands, key=lambda x: -pontuar(x, agora)["score"]):
        v = veredito(c, historico.get(c["demanda"]), agora)
        if v["enviar"] and ja >= TETO_PRECISO_12H: v["enviar"], v["agrupar"] = False, True; v["motivo"] += "; teto de 'preciso' atingido: entra no digest"
        elif v["enviar"]: ja += 1
        out.append(v)
    return out


def plano_atual(ws=None, taskdb=None, agora=None, limite=15):
    """Visão consultiva para o GPT (GET /atencao/plano). Somente leitura; não envia nem agenda."""
    ws = ws or WS; taskdb = taskdb or TASKDB; agora = agora or time.time()
    cands = candidatos(ws, taskdb, agora); por = {c["demanda"]: c for c in cands}; plano = planejar(cands, historico_existente(ws, agora), agora)
    itens = [dict(p, resumo=por[p["demanda"]].get("resumo"), vence_em_h=por[p["demanda"]].get("vence_em_h")) for p in plano if p["nivel"] == "preciso"]
    itens.sort(key=lambda x: (not x["enviar"], -x["score"]))
    cont = {"demandas": len(plano), "preciso_enviar": sum(1 for p in plano if p["enviar"]), "preciso_digest": sum(1 for p in plano if p["agrupar"]),
            "preciso_cooldown": sum(1 for p in plano if p["nivel"] == "preciso" and not p["enviar"] and not p["agrupar"]),
            "investigar": sum(1 for p in plano if p["acao"] == "investigar"), "acompanhar": sum(1 for p in plano if p["acao"] == "acompanhar")}
    return {"somente_leitura": True, "bloqueios": bloqueios(ws), "contagens": cont, "itens": itens[:limite],
            "regra": "Plano consultivo: nada foi enviado nem agendado. Verifique cada item na fonte antes de cobrar ou agir."}
