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
    try:
        with open(ws / "state/isis_atencao/log.jsonl") as f: linhas = f.read().splitlines()[-4000:]
        for l in linhas:
            try: d = json.loads(l)
            except Exception: continue
            m = re.match(r"tarefa:(\d+)", d.get("chave") or "")
            if d.get("ev") == "classificado" and m: h.setdefault(f"t{m.group(1)}", {"n7": 0, "ts": 0, "preciso12": 0})["nivel_anterior"] = (d.get("exec") or {}).get("nivel") or d.get("nivel")
    except Exception:
        pass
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
        v = decidir(c, historico.get(c["demanda"]), agora)
        if v["enviar"] and v["nivel"] != "critico" and ja >= TETO_PRECISO_12H: v["enviar"], v["agrupar"] = False, True; v["motivo"] += "; teto de 'preciso' atingido: entra no digest"
        elif v["enviar"] and v["nivel"] != "critico": ja += 1
        out.append(v)
    return out


def plano_atual(ws=None, taskdb=None, agora=None, limite=15):
    """Visão consultiva para o GPT (GET /atencao/plano). Somente leitura; não envia nem agenda."""
    ws = ws or WS; taskdb = taskdb or TASKDB; agora = agora or time.time()
    cands = candidatos(ws, taskdb, agora); por = {c["demanda"]: c for c in cands}; plano = planejar(cands, historico_existente(ws, agora), agora)
    itens = [dict(p, vence_em_h=por[p["demanda"]].get("vence_em_h")) for p in plano if p["nivel"] in ("critico", "preciso")]
    itens.sort(key=lambda x: (x["nivel"] != "critico", not x["enviar"], -x["score"]))
    cont = {"critico": sum(1 for p in plano if p["nivel"] == "critico"), "historico_silencioso": sum(1 for p in plano if p["acao"] == "historico"),
            "expiradas_a_avaliar": sum(1 for p in plano if p["acao"] in ("recuperar", "avaliar_encerramento")), "demandas": len(plano), "preciso_enviar": sum(1 for p in plano if p["enviar"]), "preciso_digest": sum(1 for p in plano if p["agrupar"]),
            "preciso_cooldown": sum(1 for p in plano if p["nivel"] == "preciso" and not p["enviar"] and not p["agrupar"]),
            "investigar": sum(1 for p in plano if p["acao"] == "investigar"), "acompanhar": sum(1 for p in plano if p["acao"] == "acompanhar")}
    return {"somente_leitura": True, "bloqueios": bloqueios(ws), "contagens": cont, "itens": itens[:limite], "prestacao_de_contas": prestacao(ler_feed(), agora),
            "regra": "Plano consultivo: nada foi enviado nem agendado. Verifique cada item na fonte antes de cobrar ou agir."}


# ================================================================ V1.3: assessora executiva (tudo consultivo; reaproveita feed /atividade, delegate_task_to_isis, autonomy_v2, P04, Foresight)
EMERG = re.compile(r"emerg[eê]ncia (?:m[eé]dica|familiar|na escola|com)|acidente (?:com|de|no|na)|pronto.?socorro|internad[oa]\b|passou mal|passando mal|desmai|inc[eê]ndio|samu\b|ambul[aâ]ncia (?:chamada|a caminho)|socorro (?:urgente|imediato)", re.I)
RESERVADO = re.compile(r"confiden|sigilo|jur[ií]dic|advogad|process[oa]\b|senha|sa[uú]de|m[eé]dic|consulta|exame|terapia|diagn|div[oó]rcio|invent[aá]rio|banc[aá]ri|saldo|cpf|rg\b|plano de sa[uú]de|unimed", re.I)
INTERNA = re.compile(r"\b(conferir|verificar|pesquisar|reconciliar|consultar|levantar|localizar|investigar|comparar|calcular|resumir|rascunh|preparar)", re.I)
INDELEGAVEL = re.compile(r"\b(pagar|autorizar|aprovar|assinar|escolher|decidir|contratar|aceitar|recusar|transferir|liberar|confirmar presen)", re.I)
RECUPERAVEL = re.compile(r"remarc|reagend|nova data|reabrir|renegoci|outra data|reenviar|segunda chance|prorrog", re.I)
EVENTO = {"MEETING", "EVENT", "appointment", "quote"}
CONSEQ = {"PAYMENT": ("juros/multa e atraso com terceiro", .8), "MEETING": ("compromisso perdido sem decisão", .7), "EVENT": ("compromisso perdido sem decisão", .7),
          "appointment": ("compromisso perdido sem decisão", .7), "quote": ("proposta pode expirar", .4), "PURCHASE": ("compra/entrega atrasa", .4), "DOCUMENT": ("pendência documental trava o andamento", .5)}
COOLDOWN_CRIT_H = 2


_CAT_TXT = (("PAYMENT", re.compile(r"\bpag(?:ar|amento)|boleto|\bdarf\b|fatura|\bpix\b|transfer[eê]ncia|vencimento|imposto", re.I)),
            ("MEETING", re.compile(r"reuni[aã]o|audi[eê]ncia|consulta|entrevista|visita|apresenta[cç][aã]o|compromisso", re.I)),
            ("quote", re.compile(r"or[cç]amento|proposta|cota[cç][aã]o", re.I)))


def _cats(c):
    """Categorias do Foresight/P04 e, na falta delas, inferidas do texto da própria tarefa (consequência concreta)."""
    cats = set(c.get("categorias", ())); t = c.get("tarefa") or {}; txt = f"{t.get('titulo', '')} {c.get('resumo', '')}"
    return cats | {k for k, rx in _CAT_TXT if rx.search(txt)}


def _reservado(c):
    t = c.get("tarefa") or {}
    return bool(RESERVADO.search(f"{t.get('titulo', '')} {t.get('proxima_acao', '')} {c.get('resumo', '')}"))


def criticidade(c, p, agora=None):
    """Criticidade DINÂMICA e transversal (nenhum assunto é crítico só pela categoria): urgência x impacto x dependência (só o titular resolve) x reversibilidade x consequência.
    Emergência/risco pessoal segue a salvaguarda: crítico enquanto a demanda estiver aberta."""
    t = c.get("tarefa") or {}; h = c.get("vence_em_h"); cats = _cats(c); txt = f"{t.get('titulo', '')} {t.get('proxima_acao', '')} {c.get('resumo', '')}"
    if EMERG.search(txt) and (h is None or h >= -72): return "critico", "emergencia-ou-risco-pessoal", {}      # emergência velha e aberta é pendência esquecida, não chamada
    cons_txt, cons = max((CONSEQ[x] for x in cats if x in CONSEQ), default=("item parado aguardando você", .3 if _prio(t.get("prioridade")) < 20 else .5), key=lambda z: z[1])
    if h is not None and h < -24 and cats & EVENTO: return "expirada", "oportunidade-com-data-expirada", {"consequencia": cons_txt}
    urg = 0.0 if h is None else 1.0 if 0 <= h <= 2 else .8 if 0 <= h <= 6 else .9 if -24 <= h < 0 else .5 if 0 <= h <= 24 else .25 if 0 <= h <= 72 else .1
    dep = p["resp"] >= 1.0
    # crítico = ligaria: só o titular resolve, consequência concreta (pagamento/compromisso/consulta) e janela de ação (até 6h antes ou vencido há <24h). Prioridade 'urgente' sozinha não liga.
    if dep and cons >= .7 and h is not None and -24 <= h <= 6: return "critico", "prazo-imediato-so-o-titular-resolve", {"consequencia": cons_txt}
    return None, "", {"consequencia": cons_txt}


def autonomia(c, bloq):
    """Tentativa de eliminar a urgência ANTES de interromper, só pelos mecanismos e alçadas existentes. Em observar apenas simula (nada é executado)."""
    t = c.get("tarefa") or {}; na = str(t.get("proxima_acao") or ""); via = None
    if t.get("status") == "aguardando_terceiro": via = "isis_task_autonomy_v2 (terceiro)"
    elif INTERNA.search(na) and not INDELEGAVEL.search(na) and not EMERG.search(na): via = "delegate_task_to_isis (investigação/reconciliação interna)"
    elif RECUPERAVEL.search(na): via = "delegate_task_to_isis (recuperação)"
    if not via: return {"tentaria": False, "via": None, "bloqueado_por": [], "simulado": True}
    b = [x for x in bloq if x == "wake_executivo_desligado" or ("p04" in c.get("fontes", []) and x.startswith("p04"))]
    return {"tentaria": True, "via": via, "bloqueado_por": b, "simulado": True}


def _prazo_txt(h):
    if h is None: return "sem prazo definido"
    if h >= 0: return f"vence em {int(h)}h" if h < 48 else f"vence em {int(h // 24)} dias"
    d = -h; return f"venceu há {int(d)}h" if d < 48 else f"venceu há {int(d // 24)} dias"


def redigir(c, item, agora=None):
    """Mensagem como a de uma assessora: assunto, prazo/atraso, prioridade, consequência, recomendação e ação esperada. Assunto reservado: sem título nem detalhe (só #id)."""
    t = c.get("tarefa") or {}; tid = c["demanda"][1:] if c["demanda"].startswith("t") else None; reservado = _reservado(c); h = c.get("vence_em_h")
    assunto = f"Assunto reservado{f' (#{tid})' if tid else ''}" if reservado else (c.get("resumo") or t.get("titulo") or "Pendência")[:90]
    acao = item.get("acao"); cons = item.get("consequencia") or "item parado aguardando você"
    esperada = {"decidir": "decida ou autorize; posso preparar a execução", "avaliar_encerramento": "encerrar ou reabrir com nova data?", "ligar": "atenção agora"}.get(acao, "decida ou autorize")
    if item["nivel"] == "critico": esperada = "atenção agora: " + esperada
    rec = "abrir o detalhe com a Ísis" if reservado else (str(t.get("proxima_acao") or "").strip()[:140] or "a Ísis levanta as opções")
    linhas = [f"Assunto: {assunto}", f"Prazo: {_prazo_txt(h)}", f"Prioridade: {t.get('prioridade') or 'normal'}", f"Consequência: {cons}", f"Recomendação: {rec}", f"Ação esperada: {esperada}"]
    pre = {"critico": "Preciso falar com você: ", "preciso": "Decisão: "}.get(item["nivel"], "")
    if item.get("acao") == "avaliar_encerramento": pre = "Oportunidade expirada: "
    return {"titulo": (pre + assunto)[:100], "texto": "\n".join(linhas)[:600]}


def decidir(c, hist=None, agora=None, bloq=None):
    """Decisão final consultiva por demanda: criticidade dinâmica, autonomia antes da interrupção (simulada), expiração, tendência, cooldown e redação.
    O contexto é o do candidato recém-lido (revalidar() refaz a leitura imediatamente antes de qualquer intervenção)."""
    agora = agora or time.time(); hist = hist or {}; bloq = bloqueios() if bloq is None else bloq
    v = veredito(c, hist, agora); p = pontuar(c, agora); nv, motivo, extra = criticidade(c, p, agora); au = autonomia(c, bloq); v["consequencia"] = extra.get("consequencia")
    v["autonomia"] = au; rank = {"info": 0, "preciso": 1, "critico": 2}
    if nv == "critico":
        ts = max(hist.get("ts", 0), c.get("ultimo_aviso", 0)); v.update(nivel="critico", acao="ligar", enviar=not ts or agora - ts >= COOLDOWN_CRIT_H * 3600 or p["risco"] >= hist.get("risco", 0) + 10, quando=agora, agrupar=False,
                                                                             motivo=motivo + ("" if v.get("enviar") or not ts else "; já avisado há menos de 2h"))
        v["enviar"] = not ts or agora - ts >= COOLDOWN_CRIT_H * 3600
    elif nv == "expirada":
        rec = bool(RECUPERAVEL.search(str((c.get("tarefa") or {}).get("proxima_acao") or "")))
        if rec: v.update(nivel="info", acao="recuperar", enviar=False, agrupar=False, motivo="oportunidade expirada, mas recuperável: a Ísis tenta recuperar antes de cobrar")
        else:
            ts = max(hist.get("ts", 0), c.get("ultimo_aviso", 0)); v.update(nivel="preciso", acao="avaliar_encerramento", enviar=(not ts or agora - ts >= 24 * 3600) and p["resp"] >= .7, quando=_janela(agora), motivo="oportunidade expirada sem recuperação prevista: propor encerrar ou reabrir")
    elif v["nivel"] == "preciso" and au["tentaria"]:
        if au["bloqueado_por"]: v["motivo"] += "; autonomia disponível, mas bloqueada por: " + ", ".join(au["bloqueado_por"])
        else: v.update(nivel="info", acao="historico", enviar=False, agrupar=False, motivo="a Ísis resolve dentro da alçada (simulado): fica no histórico e na prestação de contas")
    ant = hist.get("nivel_anterior"); v["tendencia"] = "nova" if not ant else "escalou" if rank.get(v["nivel"], 0) > rank.get(ant, 0) else "desescalou" if rank.get(v["nivel"], 0) < rank.get(ant, 0) else "estavel"
    v["resumo"] = c.get("resumo") if not _reservado(c) else "Assunto reservado"
    v["mensagem"] = redigir(c, v, agora) if v["nivel"] in ("critico", "preciso") else None
    return v


def revalidar(demanda, ws=None, taskdb=None, agora=None, hist=None):
    """Rele a(s) fonte(s) AGORA, imediatamente antes de qualquer intervenção. Devolve a decisão atual ou None se a demanda não existe mais (fechada, oculta, resolvida)."""
    ws = ws or WS; taskdb = taskdb or TASKDB; agora = agora or time.time()
    for c in candidatos(ws, taskdb, agora):
        if c["demanda"] == demanda: return decidir(c, (hist or historico_existente(ws, agora)).get(demanda), agora)
    return None


def ler_feed(base="http://127.0.0.1:8787", dias=1):
    """Feed de atividades EXISTENTE do painel (loopback). Falha silenciosa: sem feed, sem prestação."""
    try:
        import urllib.request
        with urllib.request.urlopen(f"{base}/atividade?dias={dias}&limite=400", timeout=3) as r: return json.loads(r.read()).get("itens", [])
    except Exception:
        return []


def prestacao(itens, agora=None, janela_h=24, maximo=8):
    """Prestação de contas AGRUPADA e silenciosa (app Informativo): só realizações comprovadas (tarefa concluída, agenda alterada) feitas pela Ísis/automações. Nada de 'contexto adicionado'."""
    agora = agora or time.time(); feitos = []; ign = 0
    for i in itens or []:
        tt = str(i.get("titulo") or ""); q = _ts((i.get("quando") or "").replace("Z", "+00:00"))
        if i.get("nivel") not in (None, "normal") or (q and agora - q > janela_h * 3600): ign += 1; continue
        dd = str(i.get("descricao") or "")
        if re.search(r"conclu[ií]da", tt) or (i.get("tipo") == "agenda" and re.search(r"criad|remarc|reagend|cancelad|movid|exclu", f"{tt} {dd}", re.I) and not re.search(r"terminou|come[cç]ou|sem compromisso|em andamento", dd, re.I)): feitos.append(i)
        else: ign += 1
    if not feitos: return None
    linhas = []
    for i in feitos[:maximo]:
        d = str(i.get("descricao") or ""); linhas.append(f"- {tt_id(i)}: " + ("assunto reservado" if RESERVADO.search(d) else (d[:80] or "concluída")))
    return {"titulo": f"Ísis resolveu {len(feitos)} item(ns) nas últimas {janela_h}h", "texto": "\n".join(linhas) + ("\n(+%d)" % (len(feitos) - maximo) if len(feitos) > maximo else ""), "n": len(feitos),
            "silencioso": True, "ignorados_sem_prova_ou_irrelevantes": ign}


def tt_id(i):
    a = i.get("alvo") or {}; return f"#{a['id']}" if a.get("id") else (i.get("titulo") or "")[:30]


# ---------------------------------------------------------------- caso real: renovação de TV (isis_iptv_monitor.py, estado em state/isis_iptv_auto/estado.json). Somente leitura.
def _dt_br(s):
    try: return datetime.strptime(str(s)[:19], "%d/%m/%Y %H:%M:%S").replace(tzinfo=TZ).timestamp()
    except Exception: return None


def iptv_risco(estado, agora=None, diagnostico=None):
    """Mesma informação que hoje dispara 'TV: risco de interrupção' (prioridade 2 fixa), agora com criticidade dinâmica no tempo.
    Leitura saudável: nada a avisar (a renovação automática cuida). Leitura falhando: o nível sobe conforme se aproxima o vencimento mais próximo de uma conta ATIVA;
    a autonomia (renovação automática) depende da mesma leitura, então fica indisponível enquanto ela falha. Sem logins de clientes na mensagem."""
    agora = agora or time.time(); m = (estado or {}).get("monitor") or {}; falhas = m.get("falhas_ciclo", 0)
    venc = sorted(t for t in (_dt_br(v.get("vencimento")) for v in (m.get("contas") or {}).values() if v.get("status") == "ativo") if t)
    oks = [_ts(v.get("ultimo_ok")) for v in (m.get("tipos") or {}).values() if v.get("ultimo_ok")]
    if falhas < 3 or not venc: return {"nivel": "info", "acao": "historico", "enviar": False, "motivo": "leitura saudável ou sem conta ativa: renovação automática cuida", "mensagem": None}
    dias_falha = (agora - max(oks)) / 86400 if oks else None
    proximo = (venc[0] - agora) / 3600; n24 = sum(1 for t in venc if t - agora <= 24 * 3600 and t - agora >= -24 * 3600); n72 = sum(1 for t in venc if -24 * 3600 <= t - agora <= 72 * 3600)
    dg = diagnostico or {"causa": "nao_investigada", "recuperavel_pela_isis": True}; invest = diagnostico is not None
    u = urgencias(None, proximo, True, dg["recuperavel_pela_isis"], invest)
    if proximo < -24: nivel, acao, motivo = "preciso", "avaliar_recuperacao", "vencimento já passou: avaliar renovação manual/recuperação"
    elif u["interrupcao"] == "nenhuma" and u["acao"] == "investigar": nivel, acao, motivo = "info", "investigar", "falha persistente: a Ísis investiga/recupera antes de interromper (" + dg["causa"] + ")"
    elif u["interrupcao"] == "critico": nivel, acao, motivo = "critico", "ligar", "vencimento em <=24h com leitura falhando e causa fora da alçada da Ísis (" + dg["causa"] + ")"
    elif u["interrupcao"] == "preciso" or (dias_falha is not None and dias_falha >= 3 and proximo <= 168 and invest): nivel, acao, motivo = "preciso", "decidir", "leitura falhando e vencimento próximo: ainda há tempo de agir (" + dg["causa"] + ")"
    else: nivel, acao, motivo = "info", "historico", "vencimento distante: segue no resumo"
    if nivel == "info" and acao == "investigar" and proximo <= 24: nivel, acao, motivo = "critico", "ligar", "vencimento em <=24h: a janela de investigação acabou (" + dg["causa"] + ")"
    n = n24 if nivel == "critico" else max(n72, 1)
    cz = (diagnostico or {}).get("causa"); desde = f"há {int(dias_falha)} dia(s) (última leitura ok em {datetime.fromtimestamp(max(oks), TZ):%d/%m})" if dias_falha is not None else "sem leitura registrada"
    causa = {"fornecedor_painel_vazio": f"o painel do fornecedor devolve página vazia, {desde}", "fornecedor_fora_do_ar": f"o painel do fornecedor está fora do ar, {desde}",
             "sessao_expirada": f"o painel pediu novo login, {desde}", "layout_mudou_ou_lista_vazia": f"o painel mudou de layout, {desde}"}.get(cz, f"a leitura dos painéis falha {desde}")
    msg = {"titulo": f"TV: {n} conta(s) vencem em {_prazo_txt(proximo).replace('vence em ', '').replace('venceu há ', 'há ')}" if proximo >= 0 else f"TV: {n} conta(s) já venceram",
           "texto": f"Assunto: renovação de TV ({n} conta(s) ativa(s))\nPrazo: {_prazo_txt(proximo)}\nCausa: {causa}\n"
                    f"Consequência: interrupção do serviço da TV\nRecomendação: conferir os painéis e renovar manualmente as contas que vencem primeiro\nAção esperada: renovar manualmente ou autorizar a Ísis a conduzir"} if nivel in ("critico", "preciso") else None
    return {"nivel": nivel, "acao": acao, "enviar": nivel in ("critico", "preciso"), "motivo": motivo, "proximo_h": round(proximo, 1), "contas_na_janela": n, "dias_de_falha": None if dias_falha is None else round(dias_falha, 1),
            "autonomia": {"tentaria": True, "via": "isis_iptv_renovacao", "bloqueado_por": ["leitura_painel_falhando"], "simulado": True}, "mensagem": msg,
            "urgencia": {"operacional": u["operacional"], "interrupcao": nivel if nivel in ("critico", "preciso") else "nenhuma"}, "diagnostico": dg}


# ---------------------------------------------------------------- V1.4: urgência operacional da Ísis x urgência de interrupção do Valmont; falha persistente investiga antes de interromper
def diagnosticar_painel(http_status=None, bytes_home=None, tem_login=None, linhas=None, chrome_ok=True, cdp_ok=True):
    """Classifica a causa de uma leitura de painel de terceiros que falha (somente a partir de evidências já coletadas; nenhuma ação é executada)."""
    if not cdp_ok or not chrome_ok: return {"causa": "chrome_indisponivel", "recuperavel_pela_isis": True, "acao": "reiniciar/recuperar o Chrome isolado (alçada operacional existente)"}
    if http_status is None or http_status >= 500: return {"causa": "fornecedor_fora_do_ar", "recuperavel_pela_isis": False, "acao": "aguardar/contatar o fornecedor"}
    if bytes_home == 0 or (bytes_home is not None and bytes_home < 200 and not tem_login): return {"causa": "fornecedor_painel_vazio", "recuperavel_pela_isis": False, "acao": "contatar o fornecedor e conferir endereço novo do painel"}
    if tem_login: return {"causa": "sessao_expirada", "recuperavel_pela_isis": False, "acao": "login com captcha (gasto): só com autorização"}
    if linhas == 0: return {"causa": "layout_mudou_ou_lista_vazia", "recuperavel_pela_isis": True, "acao": "ajustar seletores (staging) e homologar"}
    return {"causa": "indeterminada", "recuperavel_pela_isis": True, "acao": "investigar"}


def urgencias(operacional_h, consequencia_h, depende_do_titular, recuperavel_pela_isis, investigada=False):
    """Duas urgências distintas. OPERACIONAL: o quanto a Ísis precisa agir (sempre que há falha com consequência próxima). INTERRUPÇÃO: só quando só o Valmont resolve,
    ou a Ísis já tentou/não pode e ainda há janela, ou a consequência é iminente. Falha persistente: primeiro investigar e tentar resolver; só depois interromper."""
    op = "alta" if consequencia_h is not None and consequencia_h <= 72 else "media" if consequencia_h is not None and consequencia_h <= 168 else "baixa"
    if recuperavel_pela_isis and not investigada: return {"operacional": op, "interrupcao": "nenhuma", "acao": "investigar", "porque": "a Ísis investiga e tenta resolver dentro da alçada antes de interromper"}
    if consequencia_h is not None and consequencia_h <= 24: return {"operacional": "alta", "interrupcao": "critico", "acao": "ligar", "porque": "consequência em <=24h e a Ísis não resolve sozinha"}
    if consequencia_h is not None and consequencia_h <= 72 or depende_do_titular and consequencia_h is not None and consequencia_h <= 168: return {"operacional": op, "interrupcao": "preciso", "acao": "decidir", "porque": "ainda há tempo, mas a solução depende do titular ou de terceiro"}
    return {"operacional": op, "interrupcao": "nenhuma", "acao": "acompanhar", "porque": "consequência distante: resumo/histórico"}
