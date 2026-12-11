"""Consultas SOMENTE LEITURA (base do futuro MCP). PIN omitido, salvo titular=True."""
import sqlite3, json, sys
def abrir(path): c = sqlite3.connect(f"file:{path}?mode=ro", uri=True); c.row_factory = sqlite3.Row; return c
def _p(r, titular):
    d = dict(r); 
    if not titular: d["pin"] = "***" if d.get("pin") else None
    return d
def pendentes(c, titular=False):
    return [_p(r, titular) for r in c.execute("SELECT * FROM pedidos WHERE COALESCE(status,'') NOT IN ('Pedido entregue','Cancelado','Reembolsado') ORDER BY atualizado_em DESC")]
def pedido(c, pid, titular=False):
    r = c.execute("SELECT * FROM pedidos WHERE pedido_id=?", (pid,)).fetchone()
    if not r: return None
    d = _p(r, titular); d["produtos"] = [dict(x) for x in c.execute("SELECT nome,quantidade FROM produtos WHERE pedido_id=?", (pid,))]
    d["historico"] = [dict(x) for x in c.execute("SELECT tipo,fato_em,evidencia FROM eventos WHERE pedido_id=? ORDER BY fato_em", (pid,))]; return d
def retiradas(c, titular=False): return [_p(r, titular) for r in c.execute("SELECT * FROM pedidos WHERE status='Aguardando retirada'")]
def devolucoes(c): return [dict(r) for r in c.execute("SELECT * FROM pedidos WHERE status IN ('Devolução iniciada','Reembolsado')")]
def acoes(c): return [dict(r) for r in c.execute("SELECT plataforma,pedido_id,status,acao FROM pedidos WHERE acao IS NOT NULL AND status NOT IN ('Pedido entregue','Cancelado','Reembolsado')")]
if __name__ == "__main__":
    c = abrir(sys.argv[1]); print(json.dumps({"pendentes": len(pendentes(c)), "retiradas": len(retiradas(c)), "acoes": len(acoes(c))}, ensure_ascii=False))
