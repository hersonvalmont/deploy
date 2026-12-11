"""Ísis Attention Center V1.1: classificação por NECESSIDADE DE ATENÇÃO sobre o AC.enviar existente.
Não envia nada, não agenda nada. Persistência: um SQLite (WAL, transações IMMEDIATE) em state/isis_atencao/atencao.sqlite3, o mesmo padrão
dos demais componentes (foresight, followup); sem serviço novo.
Modos (arquivo state/isis_atencao/modo ou env ISIS_ATENCAO_MODO): off (padrão) | observar (só loga a classificação; NADA mais) | ativo.
Invariantes (testadas): nunca rebaixa prioridade 2; nunca silencia o que era >=1; URL só com referência opaca; clique só LÊ contexto;
cada recibo é consultado/cancelado com a credencial efetivamente usada no envio (migração e rollback incluídos)."""
import hashlib, json, os, re, secrets, sqlite3, time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

WS = Path(os.environ.get("ISIS_WS", "/root/.openclaw/workspace"))
ST = WS / "state/isis_atencao"
TASKDB = Path(os.environ.get("ISIS_TASKDB", "/root/isis-task-panel/data/tasks.sqlite3"))
TZ = ZoneInfo("America/Sao_Paulo")
TTL_REF = 7 * 86400
GPT_BASE = "https://chatgpt.com/"
NIVEIS = ("critico", "preciso", "info")
ROTULO_APP = {"critico": "🔴 Ísis | Críticos", "preciso": "🟠 Ísis | Preciso de você", "info": "🔵 Ísis | Informativo"}

# Emissores que NÃO passam pelo AC.enviar (levantamento 11/12/2026). Contratos preservados: leem config["app_token"] (token geral) e mantêm
# recibos/pendentes próprios. Por isso `app_token` NUNCA deve ser trocado pelo token de um app novo: os apps novos entram só em config["apps"].
EMISSORES_DIRETOS = {
    "isis_lembrete_remedios.py": ("critico", "prioridade 2 literal TOMAR MEDICAMENTOS; pendente guarda o token usado; autorizado (#2256)"),
    "isis_amarilis_emergencia_v3.py": ("critico", "emergência do condomínio; prioridade 0 para atraso; receipts próprios"),
    "isis_amarilis_emergencia_v2.py": ("critico", "legado da v3"),
    "isis_hub_saude.py": ("preciso", "prioridade 1, só se canais.json valmont=pushover; contingência Telegram"),
}

# Prefixos de chave -> (nível, rótulo da ação). Tabela explícita vence a regra geral por prioridade.
TABELA = (
    ("sistema-queda", "critico", "Diagnosticar com Ísis"), ("wa-socket-queda", "critico", "Diagnosticar com Ísis"),
    ("porta:", "critico", "Resolver com Ísis"), ("bloqueio", "critico", "Decidir com Ísis"),
    ("despertar-", "critico", "Resolver com Ísis"),
    ("dec-vencida", "preciso", "Resolver com Ísis"), ("dec-pac", "preciso", "Resolver com Ísis"),
    ("contato-", "preciso", "Escolher contatos com Ísis"), ("pessoas-confirmar", "preciso", "Confirmar com Ísis"),
    ("pix-preparado", "preciso", "Revisar Pix com Ísis"), ("radar-sem-resposta", "preciso", "Preparar resposta"),
    ("noite-push", "preciso", "Decidir com Ísis"), ("maratoninha", "preciso", "Organizar reagendamento"),
    ("agenda-pendencia", "preciso", "Organizar reagendamento"), ("deleg-", "preciso", "Resolver com Ísis"),
    ("delegacao-checkpoint", "preciso", "Atualizar disponibilidade"), ("iptv-risco", "preciso", "Resolver com Ísis"),
    ("hub-doc", "info", "Analisar documento"),
    ("tarefa:", "info", "Resolver com Ísis"), ("amanha", "info", "Organizar o dia com Ísis"), ("atrasadas", "info", "Organizar o dia com Ísis"),
    ("sistema-volta", "info", "Ver com Ísis"), ("wa-socket-volta", "info", "Ver com Ísis"),
)
# Recomendações de calibração: NUNCA aplicadas automaticamente (dependem de deliberação do Valmont). Só aparecem no relatório.
# Calibrações PENDENTES de deliberação (hoje nenhuma): 11/12/2026 o Valmont deliberou pessoas-confirmar (ordinária = preciso; prioridade 2 só quando
# o emissor detecta dinheiro ou prazo <= 6h, e aí segue crítica) e cobranca- (regra por risco/impacto/prazo em calibrar). Prioridades produtivas NÃO mudam.
RECOMENDACOES = {}
URL_PROPRIA = ("delegacao-checkpoint", "noite-push", "bloqueio", "dec-", "pix-preparado", "contato-", "agenda-pendencia", "golpe-", "sair", "porta:", "previa-porta", "despertar-", "pix-")      # link que JÁ É a ação (decidir, Maps, PicPay, segurança): nunca trocado pelo do GPT

# origem do assunto -> como o GPT recupera o contexto ATUAL pelo conector (nomes reais das ferramentas VPS_Valmont / WhatsApp da Ísis)
def _hoje(): return datetime.now(TZ).strftime("%Y-%m-%d")


# Argumentos conferidos contra os schemas reais do conector (test_atencao_auditoria.SCHEMAS). `outro` não tem fonte própria: o GPT usa buscar_em_tudo com o título.
FERRAMENTAS = {
    "tarefa": lambda i: [{"ferramenta": "read_task", "args": {"id": int(i)}}] if i else [],
    "decisao": lambda i: ([{"ferramenta": "read_task", "args": {"id": int(i)}}] if i else []) + [{"ferramenta": "painel_consultar", "args": {"caminho": "/decisoes"}}],
    "agenda": lambda i: [{"ferramenta": "agenda_consultar", "args": {"de": i or _hoje()}}],
    "documento": lambda i: [{"ferramenta": "buscar_em_tudo", "args": {"consulta": "documento recebido no Hub", "fontes": "documentos"}}],
    "whatsapp": lambda i: [{"ferramenta": "aguardando_resposta", "args": {}}, {"ferramenta": "conversas_recentes", "args": {"so_sem_resposta": True}}],
    "pessoas": lambda i: [{"ferramenta": "painel_consultar", "args": {"caminho": "/pessoas"}}],
    "pagamento": lambda i: [{"ferramenta": "financeiro_ler", "args": {}}],
    "sistema": lambda i: [{"ferramenta": "vigia_whatsapp", "args": {"acao": "status"}}, {"ferramenta": "whatsapp_painel", "args": {"metodo": "GET", "caminho": "/whatsapp/pending"}}],
    "outro": lambda i: [],
}
_ORIGENS = (
    (r"^tarefa:(\d+)", "tarefa"), (r"^contato-(\d+)", "tarefa"), (r"^pessoas-confirmar", "pessoas"), (r"^deleg-(\d+)", "tarefa"),
    (r"^dec-(?:vencida|pac):(\d+)", "decisao"), (r"^(?:bloqueio|noite-push)", "decisao"),
    (r"^agenda-pendencia:(\d{4}-\d\d-\d\d)", "agenda"), (r"^(?:sair|despertar|maratoninha|treino|prazo|parada|tv|apuracao|amanha|atrasadas)", "agenda"),
    (r"^hub-doc-(\d+)", "documento"),
    (r"^(?:porta|radar-sem-resposta|engelinhas-mencao|comunicado-grupo)", "whatsapp"),
    (r"^pix-preparado", "pagamento"), (r"^(?:sistema|wa-|login)", "sistema"),
)


def origem_de(chave):
    for rx, o in _ORIGENS:
        m = re.match(rx, chave or "")
        if m: return o, (m.group(1) if m.groups() else None)
    return "outro", None


def modo():
    m = os.environ.get("ISIS_ATENCAO_MODO")
    if not m:
        try: m = (ST / "modo").read_text().strip()
        except Exception: m = "off"
    return m if m in ("off", "observar", "ativo") else "off"


def _agora(): return time.time()


def _log(**k):
    try:
        ST.mkdir(parents=True, exist_ok=True)
        with open(ST / "log.jsonl", "a") as f:
            f.write(json.dumps({"ts": datetime.now(TZ).isoformat(timespec="seconds"), **k}, ensure_ascii=False) + "\n")
    except Exception:
        pass


# ---------------------------------------------------------------- classificação
def classificar(chave, prioridade, titulo=""):
    """(nivel, rotulo_acao, motivo). Pura e determinística. Prioridade 2 nunca é rebaixada; prioridade >=1 nunca vira info."""
    chave = chave or ""
    if prioridade == 2:
        r = next((t for t in TABELA if chave.startswith(t[0]) and t[1] == "critico"), None)
        return "critico", (r[2] if r else "Resolver com Ísis"), "prioridade2"
    for pref, nivel, rot in TABELA:
        if chave.startswith(pref):
            if prioridade is not None and prioridade >= 1 and nivel == "info": nivel = "preciso"
            return nivel, rot, f"tabela:{pref}"
    if prioridade is not None and prioridade >= 1: return "preciso", "Resolver com Ísis", "prioridade1"
    return "info", "Ver com Ísis", "padrao"


LIMITE_MS = 1000       # leitura de tarefas acima disso (ou erro) abre o disjuntor
PAUSA_S = 600


def _disjuntor_aberto():
    try: return float((ST / "disjuntor").read_text()) > time.time()
    except Exception: return False


def _abre_disjuntor(motivo):
    try:
        ST.mkdir(parents=True, exist_ok=True); (ST / "disjuntor").write_text(str(time.time() + PAUSA_S)); _log(ev="disjuntor", motivo=motivo)
    except Exception:
        pass


def contexto_tarefa(tid, taskdb=None):
    """Leitura somente leitura da tarefa. Protegida por disjuntor: lenta (>1 s) ou com erro, a leitura é suspensa por 10 min e a classificação segue sem ela."""
    if _disjuntor_aberto(): return None
    t0 = time.time()
    try:
        c = sqlite3.connect(f"file:{taskdb or TASKDB}?mode=ro", uri=True, timeout=1)
        try:
            try: r = c.execute("select title,status,next_action,due_at,waiting_for,priority,description,waiting_reason from tasks where id=?", (int(tid),)).fetchone()
            except sqlite3.OperationalError: r = c.execute("select title,status,next_action,due_at,waiting_for,priority from tasks where id=?", (int(tid),)).fetchone()
        finally: c.close()
    except Exception:
        _abre_disjuntor("erro"); return None
    if (time.time() - t0) * 1000 > LIMITE_MS: _abre_disjuntor("lento")
    return r


def _horas_ate(due, agora=None):
    try:
        d = datetime.fromisoformat(str(due).replace(" ", "T")[:25])
        if d.tzinfo is None: d = d.replace(tzinfo=TZ)
        return (d.timestamp() - (agora or time.time())) / 3600
    except Exception:
        return None


def contexto_cobranca(texto, cfg, taskdb=None):
    """Lê as linhas '#id (N d) título' do aviso consolidado de cobrança. None se não der para ler (então permanece crítico)."""
    its = re.findall(r"#(\d+) \((\d+) d\)", texto or "")
    if not its: return None
    fixas = {int(x) for x in ((cfg or {}).get("cobranca_fixas") or [])}
    urg = False
    for i, _ in its:
        t = contexto_tarefa(i, taskdb)
        if t and str(t[5] or "").lower() in URGENTE: urg = True
    return {"itens": len(its), "dias_max": max(int(d) for _, d in its), "fixa": any(int(i) in fixas for i, _ in its), "urgente": urg}


URGENTE = ("urgente", "urgent", "critica", "crítica", "p0", "p1")


_CRIT = re.compile(r"emerg[eê]ncia|acident|inc[eê]ndio|evacua|amea[cç]|socorro|hospital|ambul[aâ]ncia|passou mal|passando mal|machuc|desmai|perigo|risco imediato|"
                   r"(?:urgente|imediat|agora mesmo|o quanto antes).{0,60}(?:busc|retir|compare|recolh|venha|vir)|(?:busc|retir|compare|recolh|venha|vir).{0,60}(?:urgente|imediat|agora mesmo)", re.I)
_ACAO = re.compile(r"cancel|suspen|remarc|adiad|mudan[cç]a|alter(?:ad|aç)|novo (?:local|hor[aá]rio)|prazo|pagamento|mensalidade|boleto|documento|matr[ií]cula|uniforme|autoriza|"
                   r"confirm|responder|assinar|levar|trazer|reuni[aã]o|at[eé] (?:dia|\d)|obrigat|inscri|taxa|material|n[aã]o haver[aá]|sem aula", re.I)


def nivel_comunicado(texto):
    """Reaproveita a leitura do próprio comunicado (já filtrado como 'importante' pela fonte): emergência/risco imediato = crítico; decisão ou ação = preciso; ciência = info."""
    t = str(texto or "")
    if _CRIT.search(t): return "critico", "comunicado-emergencia-ou-risco-imediato"
    if _ACAO.search(t): return "preciso", "comunicado-exige-acao-ou-decisao"
    return "info", "comunicado-ciencia"


_PRAZO_CURTO = re.compile(r"venc\w* hoje|\bhoje\b|amanh[ãa]|\bem \d+ ?h\b|\bagora\b|[úu]ltimo dia|prazo final|vencid", re.I)
_CONSEQ = re.compile(r"multa|juros|bloqueio|bloquead|suspens|cancelamento|perde(r|ndo)? a vaga|perda|sem vaga|[úu]ltima chamada|lista fecha|prazo final|vencid", re.I)
_DEP_TITULAR = re.compile(r"captcha|aprov|autoriz|confirm|assin|pagar|pagamento|decid|manual|te esperando|sua (a[çc][ãa]o|decis|resposta)|responder", re.I)
_AUTONOMO = re.compile(r"autom[áa]tic|reprocess|nova tentativa|tentando novamente|agendad|ser[áa] refeit|recuperad|resolvid", re.I)
_COMPROMISSO_GRAVE = re.compile(r"consulta|m[ée]dic|exame|hospital|cirurgia|vacina|voo|aeroporto|embarque|audi[êe]ncia|cart[óo]rio|banco|reuni[ãa]o|entrevista|prova|escola|buscar|dentista|fisioterap|juiz", re.I)
_RESIDUAL_TV = re.compile(r"diverg|n[ãa]o confere|valor diferente|duplicad|falhou|n[ãa]o renov|pendente|manual|erro|n[ãa]o consegui", re.I)
_PRAZO_JA = re.compile(r"venc\w* hoje|hoje|amanh[ãa]|\bem \d+ ?h\b|\bagora\b|multa|juros|prazo final|[úu]ltimo dia|vencid", re.I)
_CONCLUIDO = re.compile(r"conclu[ií]d|com sucesso|finalizad|emitid|quitad", re.I)
_CHANGELOG = re.compile(r"implementad|atualizad|ampliad|humanizad|liberad|ativad|ajustad", re.I)
_ENTREGA = re.compile(r"entrega|prestador|a caminho|motoboy|correios|entregador", re.I)
_EXPL = re.compile(r"\b(?:at[ée]|antes d[ea]s?)\s+(?:as |às |às\s)?\d{1,2}\s*(?:h\b|:\d\d|horas)|\bat[ée] (?:amanh[ãa]|(?:dia\s*)?\d{1,2}/\d{1,2}|dia\s*\d{1,2}|segunda|ter[çc]a|quarta|quinta|sexta|s[áa]bado|domingo)|\b(?:para|pra|entregar|chegar|marcad[oa]|fechar)\b[^.\n]{0,25}\b[àa]s\s+\d{1,2}\s*(?:h\b|:\d\d)", re.I)
_JAN = re.compile(r"agora de manh[ãa]|de manh[ãa]|[àa] tarde|de tarde|[àa] noite|ainda hoje|\bhoje\b|\bagora\b|o quanto antes|logo cedo", re.I)
_FRAUDE = re.compile(r"golpe|desconhecid|suspeit|n[ãa]o cadastrad|senha|c[óo]digo|token|chave pix (?:nova|diferente)|conta (?:nova|diferente)|mudou (?:o )?n[úu]mero|novo n[úu]mero", re.I)
_PRESSAO = re.compile(r"urgent[ée]ssim|imediat|agora mesmo|n[ãa]o conte (?:a )?ningu[ée]m|segredo|sem avisar", re.I)
RANK = {"info": 1, "preciso": 2, "critico": 3}
EXC_PRIO = ("cobranca-", "delegacao-checkpoint", "sair", "despertar-", "porta:", "sistema-", "wa-socket-", "golpe-")     # prioridade operacional deliberada/segurança: o nível muda, o som não é rebaixado


def prazo_expresso(texto):
    """Urgência declarada na mensagem original. explicito = data/hora dita; janela = período pedido ('agora de manhã', sem hora inventada). None = nada dito (o prazo da tarefa, se houver, é inferido)."""
    t = str(texto or "")
    m = _EXPL.search(t)
    if m: return {"tipo": "explicito", "trecho": m.group(0)}
    m = _JAN.search(t)
    if m: return {"tipo": "janela", "trecho": m.group(0)}
    return None


def nivel_bloqueio(titulo, texto):
    """Pedido travado à espera do titular. Crítico só por fraude/pressão, emergência ou consequência com prazo curto; senão é pedido de decisão (preciso).
    Valor e contato conhecido NÃO rebaixam sozinhos. Golpe de número desconhecido tem chave própria (golpe-) e segue crítico por prioridade 2."""
    tt = f"{titulo or ''}\n{texto or ''}"
    if not str(texto or "").strip(): return None
    try:
        import isis_atencao_executivo as X
        emerg = bool(X.EMERG.search(tt))
    except Exception: emerg = False
    if _FRAUDE.search(tt) or _PRESSAO.search(tt): return "critico", "bloqueio-sinal-de-fraude-ou-pressao"
    if emerg: return "critico", "bloqueio-emergencia"
    if _CONSEQ.search(str(texto)) and _PRAZO_CURTO.search(str(texto)): return "critico", "bloqueio-consequencia-com-prazo-curto"
    pe = prazo_expresso(texto)
    return "preciso", "bloqueio-decisao-do-titular" + (f"-{pe['tipo']}" if pe else "")


EMISSORES_CTX = ("daize-", "sispar", "isis-sispar", "lynnx", "vps-lynnx", "porta:", "sair", "push-")


def nivel_emissor(chave, prioridade, texto, titulo=""):
    """Emissores legados: criticidade proporcional à consequência da espera, prazo efetivo, dependência do titular e possibilidade de resolução autônoma.
    Vencimento no dia, sozinho, NÃO é crítico. None = sem leitura contextual (vale a classificação anterior). Salvaguardas fora daqui."""
    c, t = chave or "", str(texto or "")
    tt = f"{titulo or ''}\n{t}"
    if not t.strip(): return None
    if c.startswith("porta:"):
        if prioridade is not None and prioridade >= 2: return None       # visitante/desconhecido: salvaguarda de segurança
        if _ENTREGA.search(t): return "preciso", "porta-entrega-rotina"
        return None
    if c == "sair":
        m = re.search(r"daqui a (\d+) ?min", t)
        if not m: return None
        n = int(m.group(1))
        if _COMPROMISSO_GRAVE.search(tt): return ("critico", "sair-compromisso-importante-saida-iminente") if n <= 45 else ("preciso", "sair-compromisso-importante-com-folga")
        return ("preciso", "sair-compromisso-comum-saida-proxima") if n <= 30 else ("preciso", "sair-compromisso-comum-com-folga")     # nunca silencioso: perder a hora de sair é consequência
    prazo_curto = bool(_PRAZO_CURTO.search(tt)); cons = bool(_CONSEQ.search(tt)); dep = bool(_DEP_TITULAR.search(tt)); auto = bool(_AUTONOMO.search(tt))
    if c.startswith(("daize-", "sispar", "isis-sispar")):
        if _CONCLUIDO.search(t) and not cons: return "info", "financeiro-concluido"
        if cons and prazo_curto and dep and not auto: return "critico", "financeiro-consequencia-prazo-efetivo-so-o-titular"
        if auto and not cons: return "info", "financeiro-resolve-sem-o-titular"
        return "preciso", "financeiro-depende-do-titular-sem-consequencia-imediata"
    if "lynnx" in c:
        if _CHANGELOG.search(t) and not prazo_curto and not cons: return "info", "lynnx-registro-de-sistema"
        if cons and prazo_curto and dep and not auto: return "critico", "lynnx-consequencia-prazo-efetivo-so-o-titular"
        if auto and not cons: return "info", "lynnx-resolve-sem-o-titular"
        return "preciso", "lynnx-ajuste-ou-decisao"
    if c.startswith("push-") and re.search(r"pagou a TV|vencimento atual", t, re.I):
        if not _RESIDUAL_TV.search(t): return "info", "tv-pagamento-confirmado-sem-acao-residual"
        if re.search(r"vencid|vence hoje|venceu", t, re.I): return "critico", "tv-pagamento-com-pendencia-e-vencimento-iminente"
        return "preciso", "tv-pagamento-com-pendencia"
    return None


def calibrar(chave, prioridade, ctx=None, agora=None):
    """Separa URGÊNCIA OPERACIONAL (prioridade/prazo/repetição) de NECESSIDADE REAL DE ATENÇÃO (nível). Só SOBE nível (info->preciso) por
    sinal objetivo da fonte; nada é rebaixado. `recomendado` é só proposta para deliberação."""
    nivel, rot, motivo = classificar(chave, prioridade)
    if nivel == "info" and (chave or "").startswith("tarefa:") and ctx:
        h = _horas_ate(ctx.get("due_at"), agora)
        # prazo iminente (0-48h) ou prioridade urgente/crítica. Vencida NÃO sobe (o resumo 'atrasadas' já cobre) e 'alta' sozinha não basta (32% das tarefas).
        if str(ctx.get("priority") or "").lower() in URGENTE or (h is not None and 0 <= h <= 48):
            nivel, motivo = "preciso", "tarefa-com-prazo-iminente-ou-urgente"
    if (chave or "").startswith("cobranca-") and prioridade == 2 and ctx and ctx.get("itens"):
        # cobrança consolidada: crítica se há item fixado pelo Valmont, vencido há >=3 dias (3º aviso consecutivo) ou de prioridade urgente; senão preciso.
        # Sem contexto legível permanece crítica. A prioridade 2 (retry/expire) é preservada.
        if ctx.get("fixa") or ctx.get("dias_max", 0) >= 3 or ctx.get("urgente"): nivel, motivo = "critico", "cobranca-risco-ou-prazo"
        else: nivel, motivo = "preciso", "cobranca-rotina-1a2d"
    bloqueio_ctx = False
    if (chave or "").startswith("bloqueio") and ctx and ctx.get("texto"):
        rb = nivel_bloqueio(ctx.get("titulo", ""), ctx["texto"])
        if rb: nivel, motivo, bloqueio_ctx = rb[0], rb[1], True
    prazo_tipo = None
    if ctx and (chave or "").startswith("tarefa:"):
        pe = prazo_expresso(ctx.get("mensagem")); prazo_tipo = pe["tipo"] if pe else ("inferido" if ctx.get("due_at") else None)
        titular = ctx.get("status") == "aguardando_valmont" or "valmont" in str(ctx.get("waiting_for") or "").lower()
        if nivel == "info" and pe and titular: nivel, motivo = "preciso", f"prazo-{pe['tipo']}-na-mensagem"
    if (chave or "").startswith("comunicado-grupo") and prioridade == 2 and ctx and ctx.get("texto"):
        nivel, motivo = nivel_comunicado(ctx["texto"])      # comunicado: necessidade real de atenção, não origem. Sem texto legível permanece crítico.
    emissor_ctx = False
    if ctx and ctx.get("texto") and (chave or "").startswith(EMISSORES_CTX) and not (chave or "").startswith("comunicado-grupo"):
        r = nivel_emissor(chave, prioridade, ctx["texto"], ctx.get("titulo", ""))
        if r: nivel, motivo, emissor_ctx = r[0], r[1], True
    rec = next(((v[0], v[1]) for k, v in RECOMENDACOES.items() if (chave or "").startswith(k)), None)
    urg = "imediata" if prioridade == 2 else ("alta" if (prioridade or 0) >= 1 else "rotina")
    return {"nivel": nivel, "rotulo": rot, "motivo": motivo, "urgencia": urg, "atencao": "agir" if nivel != "info" else "ciencia",
            "emissor_ctx": emissor_ctx, "bloqueio_ctx": bloqueio_ctx, "prazo_tipo": prazo_tipo, "recomendado": rec[0] if rec and rec[0] != nivel else None, "porque": rec[1] if rec and rec[0] != nivel else None,
            "deliberar": bool(rec and rec[0] != nivel)}


# ---------------------------------------------------------------- persistência (SQLite WAL, sem arquivo JSON lido-e-regravado)
SCHEMA = """
create table if not exists refs(ref text primary key, chave text not null, dia text not null, nivel text, rotulo text, origem text, origem_id text,
  estado text not null, criado real, atualizado real, hist text not null, unique(chave, dia));
create table if not exists envios(id integer primary key autoincrement, ref text, chave text not null, ts real, estado text not null, info text, reconc integer default 0, contingencia real);
create index if not exists envios_chave on envios(chave, estado);
create table if not exists recibos(receipt text primary key, ref text, app text, tfp text, criado real);
"""


def _db():
    ST.mkdir(parents=True, exist_ok=True)
    arq = ST / "atencao.sqlite3"; novo = not arq.exists()
    c = sqlite3.connect(arq, timeout=10, isolation_level=None)
    c.execute("pragma busy_timeout=10000")
    for i in range(50):                      # abertura concorrente: troca para WAL e criação do esquema podem disputar o lock
        try:
            c.execute("pragma journal_mode=wal"); c.executescript(SCHEMA); break
        except sqlite3.OperationalError:
            if i == 49: raise
            time.sleep(0.02 * (i + 1) ** 0.5)
    if novo:
        try: os.chmod(arq, 0o600)
        except Exception: pass
    return c


# estados: preparada -> aceito | incerto | rejeitado | nao_enviado ; aceito -> ciente -> decidido -> delegado -> resolvido (resolvido exige evidência)
TRANS = {
    "preparada": {"aceito", "incerto", "rejeitado", "nao_enviado"},
    "incerto": {"aceito", "rejeitado", "ciente", "decidido", "delegado", "resolvido"},
    "aceito": {"ciente", "decidido", "delegado", "resolvido"},
    "ciente": {"decidido", "delegado", "resolvido"}, "decidido": {"delegado", "resolvido"}, "delegado": {"resolvido"},
    "rejeitado": {"preparada"}, "nao_enviado": {"preparada"}, "resolvido": set(),
}


def preparar_ref(chave, nivel, rotulo, agora=None):
    """Cria (ou reaproveita no mesmo dia) a referência em estado 'preparada': NADA foi enviado ainda."""
    agora = agora or time.time(); dia = datetime.fromtimestamp(agora, TZ).strftime("%Y%m%d"); origem, oid = origem_de(chave)
    c = _db()
    try:
        c.execute("begin immediate")
        r = c.execute("select ref, estado from refs where chave=? and dia=?", (chave, dia)).fetchone()
        if r:
            if r[1] in ("rejeitado", "nao_enviado"):
                c.execute("update refs set estado='preparada', atualizado=?, hist=json_insert(hist,'$[#]',json(?)) where ref=?",
                          (agora, json.dumps(["preparada", agora, "nova tentativa"]), r[0]))
            c.execute("commit"); return r[0]
        ref = "AT-" + secrets.token_hex(4).upper()
        c.execute("insert into refs values(?,?,?,?,?,?,?,?,?,?,?)", (ref, chave, dia, nivel, rotulo, origem, oid, "preparada", agora, agora,
                                                                    json.dumps([["preparada", agora, ""]])))
        c.execute("commit"); return ref
    except Exception:
        try: c.execute("rollback")
        except Exception: pass
        raise
    finally: c.close()


def marcar(ref, estado, evidencia=None, agora=None):
    agora = agora or time.time(); c = _db()
    try:
        c.execute("begin immediate")
        r = c.execute("select estado from refs where ref=?", (ref,)).fetchone()
        ok = bool(r) and estado in TRANS.get(r[0], ()) and not (estado in ("resolvido", "aceito") and r[0] == "incerto" and not evidencia) \
            and not (estado == "resolvido" and not evidencia)
        if ok:
            c.execute("update refs set estado=?, atualizado=?, hist=json_insert(hist,'$[#]',json(?)) where ref=?",
                      (estado, agora, json.dumps([estado, agora, (evidencia or "")[:200]]), ref))
            if estado in ("ciente", "decidido", "delegado", "resolvido") or (estado == "aceito" and evidencia):     # evidência de que chegou: libera
                c.execute("update envios set reconc=1 where ref=? and estado='incerto'", (ref,))
        c.execute("commit"); return ok
    except Exception:
        try: c.execute("rollback")
        except Exception: pass
        return False
    finally: c.close()


TTL_ENVIO = 120          # um envio 'enviando' há mais que isso morreu no meio (reinício/queda): vira incerto
JANELA_INCERTO = 86400   # incerto sem evidência bloqueia o mesmo assunto por 24 h, atravessando a virada do dia
DELIVER = None           # contingência segura (injetável nos testes); padrão: isis_gateway_hook.deliver_text, o mesmo usado por conferir_ciente


def abrir_envio(ref, chave, agora=None, ignorar_incerto=False):
    """Reserva atômica do direito de enviar (BEGIN IMMEDIATE). -> ('ok', id) | ('em_envio', None) | ('incerto', id_do_incerto)."""
    agora = agora or _agora(); c = _db()
    try:
        c.execute("begin immediate")
        c.execute("update envios set estado='incerto', info='interrompido durante o envio (reinicio/queda)' where estado='enviando' and ts<?", (agora - TTL_ENVIO,))
        if c.execute("select 1 from envios where chave=? and estado='enviando'", (chave,)).fetchone(): c.execute("commit"); return "em_envio", None
        if not ignorar_incerto:
            r = c.execute("select id from envios where chave=? and estado='incerto' and reconc=0 and ts>? order by id desc limit 1", (chave, agora - JANELA_INCERTO)).fetchone()
            if r: c.execute("commit"); return "incerto", r[0]
        cur = c.execute("insert into envios(ref,chave,ts,estado) values(?,?,?,'enviando')", (ref, chave, agora)); c.execute("commit"); return "ok", cur.lastrowid
    except Exception:
        try: c.execute("rollback")
        except Exception: pass
        raise
    finally: c.close()


def fechar_envio(envio_id, ok, info):
    estado = "aceito" if ok else "nao_enviado" if str(info) in ("sem_chaves", "registrado_internamente_sem_envio") else \
        "rejeitado" if (str(info).startswith("[") or str(info) in ("None", "")) else "incerto"
    c = _db()
    try: c.execute("update envios set estado=?, info=? where id=? and estado='enviando'", (estado, str(info)[:80], envio_id))
    finally: c.close()


def contingencia(ref, titulo, envio_id):
    """Alerta genuinamente crítico (prioridade 2) com envio incerto: NÃO repete o Pushover; avisa UMA vez pelo canal de contingência existente."""
    c = _db()
    try:
        c.execute("begin immediate")
        ganhou = c.execute("update envios set contingencia=? where id=? and contingencia is null", (_agora(), envio_id)).rowcount == 1
        c.execute("commit")
    finally: c.close()
    if not ganhou: return False
    texto = f"⚠️ Alerta crítico com envio incerto ao Pushover: {str(titulo)[:120]}. Não reenviei por segurança; confira o app e o recibo. (ref {ref})"
    try:
        if DELIVER: ok = DELIVER(texto, key=f"incerto-{envio_id}")
        else:
            from isis_gateway_hook import deliver_text
            ok = deliver_text(texto, key=f"incerto-{envio_id}")
        ok = ok[0] if isinstance(ok, tuple) else ok
    except Exception:
        ok = False
    if not ok:
        c = _db()
        try: c.execute("update envios set contingencia=null where id=?", (envio_id,))      # falhou: tenta de novo no próximo ciclo
        finally: c.close()
    _log(ev="contingencia_incerto", ref=ref, ok=bool(ok)); return bool(ok)


def _tokens(cfg):
    t = {}
    if (cfg or {}).get("app_token"): t["geral"] = cfg["app_token"]
    for k, v in ((cfg or {}).get("apps") or {}).items():
        if v: t[k] = v
    return t


def _fp(tok): return hashlib.sha256((tok or "").encode()).hexdigest()[:10]


def registrar_recibo(receipt, app_label, ref, cfg, agora=None):
    tok = _tokens(cfg).get(app_label) or (cfg or {}).get("app_token") or ""
    c = _db()
    try: c.execute("insert or replace into recibos values(?,?,?,?,?)", (receipt, ref, app_label, _fp(tok), agora or time.time()))
    finally: c.close()


def candidatos_token(cfg, receipt, legado):
    """Tokens a tentar para consultar/cancelar um recibo, em ordem: (1) o EFETIVAMENTE usado no envio (impressão digital), (2) o legado do
    chamador, (3) os demais configurados (migração/rollback). Sem registro do recibo: exatamente [legado] (comportamento anterior)."""
    try:
        if not (ST / "atencao.sqlite3").exists(): return [legado]
        c = _db()
        try: r = c.execute("select app, tfp from recibos where receipt=?", (receipt,)).fetchone()
        finally: c.close()
    except Exception:
        return [legado]
    if not r: return [legado]
    toks = _tokens(cfg); out = []
    out += [t for t in toks.values() if _fp(t) == r[1]]
    if r[0] in toks: out.append(toks[r[0]])
    out.append(legado); out += list(toks.values())
    vistos = []
    for t in out:
        if t and t not in vistos: vistos.append(t)
    return vistos or [legado]


def _rotulo_efetivo(cfg, app):
    ap = (cfg or {}).get("apps") or {}
    return app if (app and ap.get(app)) else "geral"


def pos_envio(o, ok, info, cfg):
    """Registra o RESULTADO do envio. aceito = o Pushover respondeu status 1; incerto = exceção depois de possivelmente postar (não repetir)."""
    ref = o["ref"]
    if o.get("envio_id"): fechar_envio(o["envio_id"], ok, info)
    if ok:
        marcar(ref, "aceito", "pushover:" + str(info)[:40])
        if o["prioridade"] == 2 and info: registrar_recibo(str(info), o["app_label"], ref, cfg)
    elif str(info) in ("sem_chaves", "registrado_internamente_sem_envio"): marcar(ref, "nao_enviado", str(info))
    elif str(info).startswith("[") or str(info) in ("None", ""): marcar(ref, "rejeitado", "provedor recusou: " + str(info)[:100])
    else: marcar(ref, "incerto", "excecao:" + str(info)[:60])
    _log(ev="resultado", ref=ref, ok=bool(ok), nivel=o["nivel"])


# ---------------------------------------------------------------- resolver (somente leitura)
def resolver(ref, agora=None, taskdb=None):
    c = _db()
    try: v = c.execute("select ref,chave,nivel,rotulo,origem,origem_id,estado,criado from refs where ref=?", (ref or "",)).fetchone()
    finally: c.close()
    if not v or (agora or time.time()) - v[7] > TTL_REF: return {"ok": False, "motivo": "referencia_invalida_ou_expirada"}
    origem, oid = v[4], v[5]
    out = {"ok": True, "ref": v[0], "nivel": v[2], "acao": v[3], "origem": origem, "origem_id": oid, "estado": v[6],
           "recuperar_com": (FERRAMENTAS.get(origem) or FERRAMENTAS["outro"])(oid),
           "dica": None if (FERRAMENTAS.get(origem) or FERRAMENTAS["outro"])(oid) else "sem fonte própria: use buscar_em_tudo com o título da notificação",
           "regra": "Leitura. Ler o estado ATUAL pelas ferramentas indicadas e propor. Envio, Pix, exclusão ou mudança só pelo fluxo e confirmação normais."}
    if origem in ("tarefa", "decisao") and oid:
        t = contexto_tarefa(oid, taskdb)
        if t: out["resumo_atual"] = dict(zip(("titulo", "status", "proxima_acao", "prazo", "aguardando", "prioridade"), t))
    return out


def url_gpt(ref, rotulo):
    from urllib.parse import quote
    return GPT_BASE + "?q=" + quote(f"{rotulo}: referência {ref} (Ísis Attention Center). Use painel_consultar em /atencao/{ref} para recuperar o contexto atual "
                                    "e proponha a resolução. Não execute envio, pagamento ou exclusão sem a minha confirmação.")


def _veredito_exec(mt, ctx, chave):
    """Só leitura: o que a camada executiva faria com esta notificação (log para avaliar relevância/saturação; não altera nada)."""
    try:
        import isis_atencao_executivo as X
        t = contexto_tarefa(mt.group(1))
        if not t: return None
        cand = {"demanda": f"t{mt.group(1)}", "fontes": ["tarefas"], "chaves": [chave], "categorias": set(), "tentativas": 0, "escalado": False, "ultimo_aviso": 0,
                "vence_em_h": _horas_ate(t[3]), "tarefa": {"titulo": t[0], "status": t[1], "proxima_acao": t[2], "prazo": t[3], "aguardando": t[4], "prioridade": t[5], "dono": ""}}
        v = X.decidir(cand, X.historico_existente().get(cand["demanda"]))
        return {"nivel": v["nivel"], "score": v["score"], "enviar": v["enviar"], "acao": v["acao"], "tendencia": v["tendencia"], "autonomia": (v["autonomia"] or {}).get("via")}
    except Exception:
        return None


def _matriz(chave, nivel, prioridade, app, cfg):
    """Correspondência homologada nível -> app -> prioridade sonora para emissores reclassificados por contexto.
    critico: app Críticos, prioridade original (2, repete até o Ciente). preciso: app Preciso de você, prioridade 1 (toca uma vez). info: app Informativo, silencioso.
    Exceções de segurança/compromisso (EXC_PRIO e bloqueio crítico) mantêm a prioridade operacional; o app sempre acompanha o nível."""
    c = chave or ""; app_n = nivel if (cfg or {}).get("apps", {}).get(nivel) else app
    if c.startswith(EXC_PRIO) or (c.startswith("bloqueio") and nivel == "critico"): return prioridade, app_n
    if nivel == "critico": return prioridade, app_n
    if nivel == "preciso": return (1 if (prioridade or 0) >= 2 else max(prioridade or 0, 0)), app_n      # toca uma vez; fura o Não Perturbe só se o emissor já pedia (>=1)
    return (-1 if (cfg or {}).get("info_silencioso", True) else prioridade), app_n


def _decidir(texto, chave, prioridade, app, cfg, titulo=""):
    """Decisão única (mesma em observar e ativo): leitura contextual das tarefas, nível, prioridade e app finais. Sem efeito colateral de escrita."""
    ctx, fonte = None, None
    mt = re.match(r"tarefa:(\d+)", chave or "")
    if mt:
        t = contexto_tarefa(mt.group(1))
        if t: ctx, fonte = {"due_at": t[3], "priority": t[5], "status": t[1], "waiting_for": t[4], "mensagem": " ".join(str(x or "") for x in (t[0], t[6] if len(t) > 6 else "", t[7] if len(t) > 7 else ""))}, "tasks"
    elif (chave or "").startswith("cobranca-") and prioridade == 2:
        ctx = contexto_cobranca(texto, cfg)
        fonte = "tasks+texto" if ctx else None
    elif (chave or "").startswith("comunicado-grupo") and prioridade == 2 and (texto or "").strip():
        ctx, fonte = {"texto": texto}, "texto"
    elif (chave or "").startswith("bloqueio") and (texto or "").strip():
        ctx, fonte = {"texto": texto, "titulo": titulo}, "texto"
    elif (chave or "").startswith(EMISSORES_CTX) and (texto or "").strip():
        ctx, fonte = {"texto": texto, "titulo": titulo}, "texto"
    cal = calibrar(chave, prioridade, ctx); nivel = cal["nivel"]
    cal["exec"] = _veredito_exec(mt, ctx, chave) if mt else None
    p = prioridade
    if nivel == "info" and (p is None or p > -1) and (cfg or {}).get("info_silencioso", True): p = -1
    app_n = nivel if (cfg or {}).get("apps", {}).get(nivel) else app
    if (chave or "").startswith("comunicado-grupo") or cal.get("emissor_ctx") or cal.get("bloqueio_ctx"):
        p, app_n = _matriz(chave, nivel, prioridade, app, cfg)
    return cal, p, app_n, fonte


def demanda_de(chave, texto=""):
    """Identificador da demanda (reaproveita a correlação por task_id exato do executivo): tarefa:N, ou 'Tarefa #N' no texto de bloqueio/contato/decisão."""
    c = chave or ""; m = re.match(r"tarefa:(\d+)", c)
    if m: return f"t{m.group(1)}"
    if c.startswith(("bloqueio", "contato-", "dec-", "deleg-")):
        m = re.search(r"Tarefa #(\d+)", str(texto or ""))
        if m: return f"t{m.group(1)}"
    return None


def _enviados_confirmados(agora, janela):
    """Chaves com entrega ACEITA pelo Pushover (evento 'enviado' do log do AC, gravado só com status 1): {chave: ts}. Rejeitado, falho ou incerto não aparece."""
    out = {}
    try:
        import isis_alerta_critico as AC
        with open(AC.LOG, "rb") as f:
            f.seek(0, 2); n = f.tell(); f.seek(max(0, n - 600000)); linhas = f.read().decode("utf-8", "ignore").splitlines()
    except Exception: return out
    for l in linhas:
        try:
            d = json.loads(l)
            if d.get("ev") != "enviado": continue
            t = datetime.fromisoformat(d["ts"]).timestamp()
            if agora - t <= janela: out[str(d.get("chave") or "")[:60]] = max(t, out.get(str(d.get("chave") or "")[:60], 0))
        except Exception: continue
    return out


def _anterior_da_demanda(dem, chave, agora=None, janela=86400):
    """(nivel, chave) do aviso mais forte já CONFIRMADO como entregue para a mesma demanda nas últimas 24 h por OUTRO emissor (mesmo emissor repetido segue a contenção própria).
    Aviso anterior rejeitado, malsucedido ou de resultado incerto não conta como entrega: o novo segue. Só leitura (log da Atenção + log do AC)."""
    if not dem: return None
    agora = agora or _agora(); melhor = None; ok = None
    try:
        with open(ST / "log.jsonl", "rb") as f:
            f.seek(0, 2); n = f.tell(); f.seek(max(0, n - 400000)); linhas = f.read().decode("utf-8", "ignore").splitlines()
    except Exception: return None
    for l in linhas:
        try: d = json.loads(l)
        except Exception: continue
        if d.get("ev") != "classificado" or d.get("demanda") != dem or d.get("consolidado") or (d.get("chave") or "") == (chave or "")[:60]: continue
        try:
            t = datetime.fromisoformat(d["ts"]).timestamp()
            if agora - t > janela: continue
        except Exception: continue
        ok = ok if ok is not None else _enviados_confirmados(agora, janela)
        if ok.get((d.get("chave") or "")[:60], 0) < t - 3: continue          # sem 'enviado' posterior à classificação: não é entrega confirmada
        if not melhor or RANK.get(d.get("nivel"), 0) > RANK.get(melhor[0], 0): melhor = (d.get("nivel"), d.get("chave"))
    return melhor


def preparar(titulo, texto, chave, url, url_titulo, prioridade, app, cfg):
    """Gancho de AC.enviar. off -> None. observar -> executa A MESMA decisão do ativo, só loga (nenhum outro efeito) e devolve None. ativo -> dict final."""
    m = modo()
    if m == "off": return None
    try:
        from isis_politica_alertas import tecnico
        if tecnico(chave): return None
    except Exception:
        pass
    t0 = time.time(); cal, p, app_n, fonte = _decidir(texto, chave, prioridade, app, cfg, titulo); nivel, rot = cal["nivel"], cal["rotulo"]
    dem = demanda_de(chave, texto); ant = _anterior_da_demanda(dem, chave)
    consolida = bool(ant and (p is None or p < 2) and RANK.get(nivel, 0) <= RANK.get(ant[0], 0))      # mesma demanda já avisada com nível >=: aviso duplicado (inclusive silencioso) não sai
    _log(ev="classificado", modo=m, chave=(chave or "")[:60], nivel=nivel, prio_orig=prioridade, prio_final=p, app_orig=app, app_final=app_n,
         motivo=cal["motivo"], urgencia=cal["urgencia"], fonte=fonte, exec=cal.get("exec"), prazo_tipo=cal.get("prazo_tipo"), demanda=dem,
         consolidado=({"em": ant[1], "nivel_anterior": ant[0]} if consolida else None), ms=int((time.time() - t0) * 1000))
    if m != "ativo": return None
    if consolida: return {"consolidado": True, "motivo": "consolidado_na_demanda", "em": ant[1]}
    ref = preparar_ref(chave, nivel, rot)
    repetir = (cfg or {}).get("incerto_politica", "bloquear") == "repetir"
    sit, eid = abrir_envio(ref, chave, ignorar_incerto=repetir)
    if sit == "em_envio":
        _log(ev="em_envio_concorrente", ref=ref, chave=(chave or "")[:60]); return {"bloquear": True, "motivo": "em_envio_concorrente", "ref": ref}
    if sit == "incerto":
        _log(ev="incerto_nao_repetido", ref=ref, chave=(chave or "")[:60])
        if prioridade == 2: contingencia(ref, titulo, eid)
        return {"bloquear": True, "motivo": "incerto_nao_repetido", "ref": ref}
    # a URL já É a ação do emissor (decidir em 1 toque, atualizar disponibilidade, abrir PicPay): o botão contextual não a substitui
    novo_url = url_gpt(ref, rot) if ((cfg or {}).get("acao_gpt", False) and not (chave or "").startswith(URL_PROPRIA)) else url
    corpo = texto
    if novo_url != url and url: corpo = (texto[:880] + "\nControl: " + url)[:1000]
    return {"prioridade": p, "app": app_n, "app_label": _rotulo_efetivo(cfg, app_n), "url": novo_url, "url_titulo": rot if novo_url != url else url_titulo,
            "texto": corpo, "titulo": (titulo if app_n != app else f"{ROTULO_APP[nivel].split(' ')[0]} {titulo}")[:250], "ref": ref, "nivel": nivel, "envio_id": eid}


def resumo(dias=7, agora=None):
    """Avaliação da observação (somente leitura do log): distribuição por nível, por origem, por hora, prioridades que o ativo mudaria e saturação diária."""
    import collections
    agora = agora or time.time(); lim = agora - dias * 86400; n = collections.Counter(); por = collections.Counter(); hora = collections.Counter(); dia = collections.Counter()
    muda = collections.Counter(); tot = 0; ms = []; disj = 0; exe = collections.Counter()
    try:
        with open(ST / "log.jsonl") as f: linhas = f.read().splitlines()
    except Exception: return {"total": 0}
    for l in linhas:
        try: d = json.loads(l)
        except Exception: continue
        if d.get("ev") == "disjuntor": disj += 1
        if d.get("ev") != "classificado" or datetime.fromisoformat(d["ts"]).timestamp() < lim: continue
        tot += 1; n[d["nivel"]] += 1
        if d.get("exec"): exe[("enviaria" if d["exec"]["enviar"] else "nao_enviaria") + "/" + d["exec"]["nivel"]] += 1
        por[(d["nivel"], d["chave"].split(":")[0].split("-")[0])] += 1
        hora[d["ts"][11:13]] += 1; dia[(d["ts"][:10], d["nivel"])] += 1; ms.append(d.get("ms", 0))
        if d.get("prio_final") != d.get("prio_orig"): muda[(d["chave"].split(":")[0].split("-")[0], f'{d.get("prio_orig")}->{d.get("prio_final")}')] += 1
    return {"total": tot, "por_nivel": dict(n), "por_origem": {f"{a}/{b}": v for (a, b), v in por.most_common(15)}, "por_hora": dict(sorted(hora.items())),
            "max_preciso_por_dia": max([v for (d, nv), v in dia.items() if nv == "preciso"] or [0]), "max_info_por_dia": max([v for (d, nv), v in dia.items() if nv == "info"] or [0]),
            "executivo": dict(exe), "prioridade_que_o_ativo_mudaria": {f"{a} {b}": v for (a, b), v in muda.items()}, "ms_max": max(ms or [0]), "ms_soma": sum(ms), "ms_p95": sorted(ms)[int(len(ms) * 0.95) - 1] if ms else 0, "disjuntor_aberturas": disj}


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "resumo": print(json.dumps(resumo(int(sys.argv[2]) if len(sys.argv) > 2 else 7), ensure_ascii=False, indent=1))
