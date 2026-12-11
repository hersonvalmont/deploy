"""Ísis Central de Encomendas V1.0 - núcleo (SQLite, normalização, gate, adaptadores).
Conteúdo de e-mail é DADO não confiável: nunca executado, links não seguidos."""
import base64, email, hashlib, html, json, re, sqlite3, email.utils
from email import policy
from datetime import datetime, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS pedidos(
 plataforma TEXT NOT NULL, pedido_id TEXT NOT NULL, data_compra TEXT, valor TEXT, moeda TEXT,
 status TEXT, status_rank INTEGER DEFAULT 0, status_em TEXT, previsao_entrega TEXT, prazo_retirada TEXT,
 local_retirada TEXT, rastreio TEXT, pin TEXT, acao TEXT, origem TEXT, atualizado_em TEXT,
 PRIMARY KEY(plataforma,pedido_id));
CREATE TABLE IF NOT EXISTS produtos(plataforma TEXT, pedido_id TEXT, nome TEXT, quantidade INTEGER,
 UNIQUE(plataforma,pedido_id,nome));
CREATE TABLE IF NOT EXISTS remessas(plataforma TEXT, pedido_id TEXT, remessa_id TEXT, rastreio TEXT, status TEXT,
 UNIQUE(plataforma,pedido_id,remessa_id));
CREATE TABLE IF NOT EXISTS eventos(id INTEGER PRIMARY KEY, plataforma TEXT, pedido_id TEXT, remessa_id TEXT DEFAULT '',
 tipo TEXT, status TEXT, fato_em TEXT, processado_em TEXT, msg_uid TEXT, evidencia TEXT, chave_sem TEXT UNIQUE);
CREATE TABLE IF NOT EXISTS mensagens(conta TEXT NOT NULL, msg_id TEXT NOT NULL, resultado TEXT, processado_em TEXT,
 PRIMARY KEY(conta,msg_id));
CREATE TABLE IF NOT EXISTS sync(chave TEXT PRIMARY KEY, valor TEXT);
CREATE TABLE IF NOT EXISTS notificacoes(id INTEGER PRIMARY KEY, plataforma TEXT, pedido_id TEXT, tipo TEXT, payload TEXT,
 criada_em TEXT, entregue_em TEXT, UNIQUE(plataforma,pedido_id,tipo,payload));
CREATE TABLE IF NOT EXISTS revisao(id INTEGER PRIMARY KEY, conta TEXT, msg_id TEXT, motivo TEXT, criada_em TEXT, UNIQUE(conta,msg_id));
"""
# ordem lógica do ciclo: evento antigo nunca regride o status
RANK = {"Pedido realizado":10,"Pagamento aprovado":20,"Enviado":30,"Em trânsito":35,"Aguardando retirada":40,
        "Pedido entregue":50,"Devolução iniciada":60,"Cancelado":70,"Reembolsado":80}
def agora(): return datetime.now(timezone.utc).isoformat(timespec="seconds")

def conectar(path):
    c = sqlite3.connect(path, isolation_level=None); c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL"); c.execute("PRAGMA synchronous=FULL")
    c.executescript(SCHEMA); return c

# ---------- normalização ----------
def _txt_html(h):
    h = re.sub(r"(?is)<(script|style|head).*?</\1>", " ", h)
    h = re.sub(r"(?i)<br\s*/?>|</(p|div|tr|li|h\d)>", "\n", h)
    return html.unescape(re.sub(r"<[^>]+>", " ", h))

def normalizar(raw_bytes):
    """RFC822 -> dict(from,subject,date,text,msgid,forwarded_from). Nunca segue links."""
    m = email.message_from_bytes(raw_bytes, policy=policy.default)
    partes = []
    for p in m.walk():
        if p.is_multipart(): continue
        ct = p.get_content_type()
        if ct in ("text/plain","text/html"):
            try: s = p.get_content()
            except Exception: s = p.get_payload(decode=True).decode("utf-8","replace")
            partes.append(_txt_html(s) if ct=="text/html" else s)
    txt = re.sub(r"[ \t ]+"," ","\n".join(partes)); txt = re.sub(r"\n\s*\n+","\n",txt).strip()
    return {"from": str(m.get("From","")), "subject": str(m.get("Subject","")), "date": str(m.get("Date","")),
            "msgid": str(m.get("Message-ID","")), "text": txt, "to": str(m.get("To",""))}

def data_iso(d):
    try: return email.utils.parsedate_to_datetime(d).astimezone(timezone.utc).isoformat(timespec="seconds")
    except Exception: return None

# ---------- gate ----------
SHOPEE_DOM = ("shopee.com.br","shopee.com","mail.shopee.com.br")
ML_DOM = ("mercadolivre.com","mercadolivre.com.br","mercadolibre.com","mercadopago.com.br","mercadoenvios.com")
MKT = re.compile(r"(?i)\b(cupom|ofertas?|promo[cç][aã]o|desconto|frete gr[aá]tis|black friday|imperd[ií]vel|% off|liquida|descubra|recomendad)")
TRANS = re.compile(r"(?i)(pedido|compra|pagamento|entreg|retirada|devolu|reembols|cancel|envio|enviado|rastre|a caminho|c[oó]digo pix)")

def dominio(addr):
    a = email.utils.parseaddr(addr)[1].lower()
    return a.split("@")[-1] if "@" in a else ""

def gate(msg):
    """-> (plataforma|None, classe) classe in transacional|marketing|ambigua|ignorar. Encaminhadas: remetente original."""
    corpo = msg["text"]; dom = dominio(msg["from"]); encam = False
    if re.match(r"(?i)\s*(fwd?|enc|rv)\s*:", msg["subject"]) or re.search(r"(?i)-{3,}\s*(forwarded|mensagem encaminhada)", corpo[:800]):
        encam = True
        m = re.search(r"(?i)(?:from|de)\s*:\s*[^\n<]*<?([\w.+-]+@[\w.-]+)", corpo)
        if m: dom = m.group(1).split("@")[-1].lower()
    plat = "shopee" if dom in SHOPEE_DOM or dom.endswith(".shopee.com.br") or dom.endswith(".shopee.com") else \
           "mercadolivre" if any(dom==d or dom.endswith("."+d) for d in ML_DOM) else None
    if not plat: return None, "ignorar", encam
    s = msg["subject"]
    if TRANS.search(s) and not MKT.search(s): return plat, "transacional", encam
    if MKT.search(s) and not TRANS.search(s): return plat, "marketing", encam
    return plat, "ambigua", encam

# ---------- adaptadores (mesmo contrato) ----------
PED_SHOPEE = re.compile(r"(?<![A-Za-z0-9])(\d{6}[A-Z0-9]{8}|BR\d{9,}[A-Z]?)(?![A-Za-z0-9])")
def _novo(plat, pid): return {"plataforma":plat,"pedido_id":pid,"tipo":None,"status":None,"fato_em":None,"produtos":[],
    "data_compra":None,"previsao_entrega":None,"prazo_retirada":None,"local_retirada":None,"rastreio":None,"pin":None,
    "valor":None,"moeda":None,"remessa_id":"","acao":None,"evidencia":None}

def _classificar_shopee(s, t):
    x = (s+"\n"+t[:1500]).lower()
    if re.search(r"solicita[cç][aã]o de devolu|pedido de devolu", x): return "Devolução iniciada","Selecionar envio, embalar os itens e postar a devolução"
    if "reembols" in x: return "Reembolsado","Conferir o reembolso"
    if "cancel" in s.lower(): return "Cancelado","Verificar cancelamento"
    if "aguardando retirada" in x or "pendentes para retirada" in x: return "Aguardando retirada","Retirar no prazo usando o PIN"
    if "foi entregue" in x or "pedido entregue" in x: return "Pedido entregue","Verificar itens e confirmar recebimento no app"
    if "a caminho" in x or "enviado" in s.lower(): return "Em trânsito","Acompanhar entrega"
    if "confirmação de pagamento" in x or "pagamento aprovado" in x: return "Pagamento aprovado","Aguardar envio e acompanhar entrega"
    if "recebemos seu pedido" in x or "pedido realizado" in x: return "Pedido realizado","Aguardar aprovação do pagamento"
    return None, None

def adaptador_shopee(msg, fato_em):
    s, t = msg["subject"], msg["text"]
    status, acao = _classificar_shopee(s, t)
    todos = list(dict.fromkeys(PED_SHOPEE.findall(s+"\n"+t)))
    # legado: pedidos "BR..." existem no baseline; com pedido padrão presente, BR... é rastreio, não pedido
    ids = [i for i in todos if not i.startswith("BR")] or todos
    if not status or not ids: return []
    out = []
    for pid in ids:
        e = _novo("shopee", pid); e.update(status=status, tipo=status, acao=acao, fato_em=fato_em, evidencia=s[:120])
        if status == "Pedido realizado": e["data_compra"] = fato_em
        m = re.search(r"(?i)\bPIN[^\w]{0,5}(?:de retirada)?[:\s]*([A-Z0-9]{4,10})", t); e["pin"] = m.group(1) if m and status=="Aguardando retirada" else None
        m = re.search(r"(?i)(?:at[eé]|prazo[^\n]{0,20}?)\s*(\d{2}/\d{2}/\d{4})", t); e["prazo_retirada"] = m.group(1) if m and status=="Aguardando retirada" else None
        m = re.search(r"(?i)(?:local|endere[cç]o)[^\n]{0,15}:\s*([^\n]{8,160})", t); e["local_retirada"] = m.group(1).strip() if m and status=="Aguardando retirada" else None
        m = re.search(r"\b(BR\d{9,}[A-Z]?)\b", t); e["rastreio"] = m.group(1) if m else None
        if status=="Pedido entregue" or True: e["produtos"] = _produtos(t)
        out.append(e)
    return out

def _produtos(t):
    ps = []
    for m in re.finditer(r"(?im)^\s*(?:[•\-*]\s*)?(.{6,160}?)\s*(?:,|\s)\s*(?:qtd\.?|quantidade|x)\s*:?\s*(\d{1,3})\b", t):
        n = m.group(1).strip(" :-•*")
        if len(n) >= 6: ps.append({"nome": n, "quantidade": int(m.group(2))})
    return ps[:20]

ML_ORDEM = re.compile(r"(?i)(?:compra|pedido|venda)\s*(?:n[ºo°.]*|#|id)?\s*[:#]?\s*(\d{10,16})")
def adaptador_ml(msg, fato_em):
    """Sem amostras reais de ML ainda: regras CONSERVADORAS por palavras-chave do assunto; formatos não vistos
    vão para revisão (retorna []). Não inventa remetente nem estrutura."""
    s, t = msg["subject"], msg["text"]; x = (s+" "+t[:600]).lower()
    m = ML_ORDEM.search(s+"\n"+t)
    if not m: return []
    for pat, st, ac in [(r"devolu", "Devolução iniciada","Acompanhar devolução"), (r"reembols|dinheiro de volta","Reembolsado","Conferir reembolso"),
        (r"cancel","Cancelado","Verificar cancelamento"), (r"pronto para retirar|retirar (?:o|seu)|dispon[ií]vel para retirada","Aguardando retirada","Retirar no prazo"),
        (r"entregamos|foi entregue|chegou","Pedido entregue","Confirmar recebimento"), (r"a caminho|enviamos|foi enviado|em tr[aâ]nsito","Em trânsito","Acompanhar entrega"),
        (r"pagamento aprovado|pagamento confirmado|pagamos|pagou","Pagamento aprovado","Aguardar envio")]:
        if re.search(pat, x):
            e = _novo("mercadolivre", m.group(1)); e.update(status=st, tipo=st, acao=ac, fato_em=fato_em, evidencia=s[:120])
            r = re.search(r"\b([A-Z]{2}\d{9,}[A-Z]{0,2})\b", t); e["rastreio"] = r.group(1) if r else None
            e["produtos"] = _produtos(t); return [e]
    return []
ADAPT = {"shopee": adaptador_shopee, "mercadolivre": adaptador_ml}

# ---------- persistência ----------
def aplicar_evento(db, conta, msg_id, e, uid, processado=None):
    """Transacional, idempotente. Retorna 'novo' | 'duplicado' | 'obsoleto'."""
    processado = processado or agora()
    chave = hashlib.sha256("|".join(str(x) for x in (e["plataforma"],e["pedido_id"],e["remessa_id"],e["tipo"],(e["fato_em"] or "")[:16])).encode()).hexdigest()
    db.execute("BEGIN IMMEDIATE")
    try:
        if db.execute("SELECT 1 FROM eventos WHERE chave_sem=?", (chave,)).fetchone():
            db.execute("COMMIT"); return "duplicado"
        db.execute("INSERT INTO eventos(plataforma,pedido_id,remessa_id,tipo,status,fato_em,processado_em,msg_uid,evidencia,chave_sem) VALUES(?,?,?,?,?,?,?,?,?,?)",
                   (e["plataforma"],e["pedido_id"],e["remessa_id"],e["tipo"],e["status"],e["fato_em"],processado,uid,e["evidencia"],chave))
        p = db.execute("SELECT * FROM pedidos WHERE plataforma=? AND pedido_id=?", (e["plataforma"],e["pedido_id"])).fetchone()
        if not p: db.execute("INSERT INTO pedidos(plataforma,pedido_id) VALUES(?,?)", (e["plataforma"],e["pedido_id"])); p = {"status_rank":-1,"status_em":None}
        rank = RANK.get(e["status"], 0); res = "novo"
        mais_novo = rank >= (p["status_rank"] or 0) and (not p["status_em"] or not e["fato_em"] or e["fato_em"] >= p["status_em"])
        campos = {k:e[k] for k in ("data_compra","valor","moeda","previsao_entrega","prazo_retirada","local_retirada","rastreio","pin","acao") if e.get(k) is not None}
        if mais_novo: campos.update(status=e["status"], status_rank=rank, status_em=e["fato_em"])
        else: res = "obsoleto"; campos.pop("acao",None); campos = {k:v for k,v in campos.items() if k in ("data_compra",)}
        # nunca sobrescreve dado confirmado com vazio (campos None já filtrados)
        if campos:
            campos["atualizado_em"] = processado
            db.execute("UPDATE pedidos SET "+",".join(f"{k}=?" for k in campos)+" WHERE plataforma=? AND pedido_id=?", (*campos.values(), e["plataforma"], e["pedido_id"]))
        for pr in e["produtos"]:
            db.execute("INSERT OR IGNORE INTO produtos VALUES(?,?,?,?)", (e["plataforma"],e["pedido_id"],pr["nome"],pr["quantidade"]))
        if e["rastreio"] or e["remessa_id"]:
            db.execute("INSERT OR IGNORE INTO remessas VALUES(?,?,?,?,?)", (e["plataforma"],e["pedido_id"],e["remessa_id"],e["rastreio"],e["status"]))
        db.execute("COMMIT"); return res
    except Exception:
        db.execute("ROLLBACK"); raise

ATENCAO = {"Aguardando retirada","Devolução iniciada","Cancelado","Reembolsado","Pedido entregue"}
def processar_mensagem(db, conta, msg_id, raw_bytes, destino_notif=True):
    """Gate -> adaptador -> persistência. Idempotente por (conta,msg_id). Retorna resumo."""
    if db.execute("SELECT 1 FROM mensagens WHERE conta=? AND msg_id=?", (conta,msg_id)).fetchone(): return {"r":"ja_processada"}
    msg = normalizar(raw_bytes); plat, cls, encam = gate(msg)
    res = {"r": cls, "plat": plat, "eventos": []}
    if cls == "transacional" or cls == "ambigua":
        evs = ADAPT[plat](msg, data_iso(msg["date"])) if plat else []
        if not evs and plat:
            db.execute("INSERT OR IGNORE INTO revisao(conta,msg_id,motivo,criada_em) VALUES(?,?,?,?)", (conta,msg_id,f"{plat}:sem_extracao:{cls}",agora()))
            res["r"] = "revisao"
        for e in evs:
            r = aplicar_evento(db, conta, msg_id, e, f"{conta}:{msg_id}"); res["eventos"].append(r)
            if r == "novo" and e["status"] in ATENCAO and destino_notif:
                db.execute("INSERT OR IGNORE INTO notificacoes(plataforma,pedido_id,tipo,payload,criada_em) VALUES(?,?,?,?,?)",
                    (e["plataforma"],e["pedido_id"],e["status"],json.dumps({"acao":e["acao"],"fato_em":e["fato_em"]}),agora()))
    db.execute("INSERT OR IGNORE INTO mensagens VALUES(?,?,?,?)", (conta,msg_id,res["r"],agora()))
    return res
