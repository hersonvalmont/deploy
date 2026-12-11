"""Cliente Gmail (readonly) + sincronização incremental. Transporte injetável (testes sem rede).
Identidade da caixa é conferida ANTES de processar qualquer mensagem."""
import base64, time, json
import core
CONTA_ESPERADA = "isisprado.exec@gmail.com"

class ContaIncorreta(Exception): pass
class HistoricoInvalido(Exception): pass

class GmailAPI:
    """api(method, path, params) -> dict; levanta HistoricoInvalido em HTTP 404 de history."""
    def __init__(self, api): self.api = api
    def profile(self): return self.api("GET", "/profile", {})
    def history(self, start, token=None):
        p = {"startHistoryId": start, "historyTypes": "messageAdded", "maxResults": 100}
        if token: p["pageToken"] = token
        return self.api("GET", "/history", p)
    def lista(self, q, token=None):
        p = {"q": q, "maxResults": 100}
        if token: p["pageToken"] = token
        return self.api("GET", "/messages", p)
    def raw(self, mid): return base64.urlsafe_b64decode(self.api("GET", f"/messages/{mid}", {"format": "raw"})["raw"] + "==")

def conferir_conta(g, esperada=CONTA_ESPERADA):
    p = g.profile()
    if p.get("emailAddress", "").lower() != esperada: raise ContaIncorreta("caixa postal divergente: processamento interrompido")
    return p

def _get(db, k):
    r = db.execute("SELECT valor FROM sync WHERE chave=?", (k,)).fetchone(); return r["valor"] if r else None
def _set(db, k, v): db.execute("INSERT INTO sync VALUES(?,?) ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor", (k, str(v)))

QUERY_BASE = "(from:shopee.com OR from:shopee.com.br OR from:mercadolivre.com OR from:mercadolivre.com.br OR from:mercadopago.com.br OR from:mercadoenvios.com) newer_than:30d"

def ids_novos_por_history(g, db):
    cur = _get(db, "history_id")
    ids, token, maxh = [], None, int(cur)
    while True:
        try: r = g.history(cur, token)
        except HistoricoInvalido: raise
        for h in r.get("history", []):
            maxh = max(maxh, int(h["id"]))
            for m in h.get("messagesAdded", []): ids.append(m["message"]["id"])
        token = r.get("nextPageToken")
        if "historyId" in r: maxh = max(maxh, int(r["historyId"]))
        if not token: break
    return list(dict.fromkeys(ids)), maxh

def reconciliar(g, db):
    """Recuperação (HTTP 404 do history / reconciliação periódica): lista paginada e dedup por (conta,msg_id)."""
    ids, token = [], None
    while True:
        r = g.lista(QUERY_BASE, token); ids += [m["id"] for m in r.get("messages", [])]
        token = r.get("nextPageToken")
        if not token: break
    return ids

def ciclo(g, db, conta=CONTA_ESPERADA, falhar_antes_do_cursor=False):
    """Um ciclo. O cursor só avança DEPOIS que todas as mensagens foram persistidas (ack só após persistência)."""
    conferir_conta(g, conta)
    modo = "history"
    if _get(db, "history_id") is None:  # primeira vez: base sem alertas retroativos
        p = g.profile(); _set(db, "history_id", p["historyId"]); return {"modo": "baseline", "n": 0}
    try: ids, maxh = ids_novos_por_history(g, db)
    except HistoricoInvalido:
        modo = "recuperacao_404"; ids = reconciliar(g, db); maxh = int(g.profile()["historyId"])
    n = 0
    for mid in ids:
        if db.execute("SELECT 1 FROM mensagens WHERE conta=? AND msg_id=?", (conta, mid)).fetchone(): continue
        core.processar_mensagem(db, conta, mid, g.raw(mid)); n += 1
    if falhar_antes_do_cursor: raise RuntimeError("falha simulada entre persistência e cursor/ack")
    _set(db, "history_id", maxh); return {"modo": modo, "n": n}

def loop(g, db, intervalo=120, max_ciclos=None):
    """Serviço persistente: poll leve de history.list + reconciliação diária; backoff exponencial em erro."""
    espera, i = intervalo, 0
    while max_ciclos is None or i < max_ciclos:
        i += 1
        try: ciclo(g, db); espera = intervalo
        except ContaIncorreta: raise
        except Exception: espera = min(espera * 2, 900)
        time.sleep(espera)
