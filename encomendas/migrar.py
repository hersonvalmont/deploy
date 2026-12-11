"""Migração do JSON legado (shopee_email_monitor.json) -> SQLite. Somente leitura do original; sem avisos retroativos."""
import json, sys, core
CONTA_LEGADA = "legado:herson.valmont@gmail.com"   # IDs do Gmail antigo separados dos IDs da conta nova
def migrar(json_path, db):
    d = json.load(open(json_path, encoding="utf-8")); t = core.agora()
    db.execute("BEGIN IMMEDIATE")
    for mid in d.get("processed_ids", []):
        db.execute("INSERT OR IGNORE INTO mensagens VALUES(?,?,?,?)", (CONTA_LEGADA, mid, "migrado", t))
    for pid, o in d.get("orders", {}).items():
        db.execute("INSERT OR IGNORE INTO pedidos(plataforma,pedido_id,data_compra,origem,atualizado_em) VALUES('shopee',?,?,?,?)",
                   (pid, o.get("pedido_feito_em"), "migracao:" + str(o.get("source_message_id")), t))
        for pr in o.get("produtos") or []:
            db.execute("INSERT OR IGNORE INTO produtos VALUES('shopee',?,?,?)", (pid, pr.get("nome"), pr.get("quantidade")))
    db.execute("COMMIT")
    return {"mensagens": db.execute("SELECT count(*) c FROM mensagens WHERE conta=?", (CONTA_LEGADA,)).fetchone()["c"],
            "pedidos": db.execute("SELECT count(*) c FROM pedidos").fetchone()["c"]}
def verificar(json_path, db):
    d = json.load(open(json_path, encoding="utf-8"))
    ids = {r["msg_id"] for r in db.execute("SELECT msg_id FROM mensagens WHERE conta=?", (CONTA_LEGADA,))}
    ped = {r["pedido_id"]: r for r in db.execute("SELECT * FROM pedidos WHERE plataforma='shopee'")}
    erros = []
    if ids != set(d["processed_ids"]): erros.append("ids divergem")
    if set(ped) < set(d["orders"]): erros.append("pedidos faltando")
    for pid, o in d["orders"].items():
        if pid in ped and ped[pid]["data_compra"] != o.get("pedido_feito_em") and ped[pid]["data_compra"] is not None: erros.append("data " + pid)
        n = db.execute("SELECT count(*) c FROM produtos WHERE pedido_id=?", (pid,)).fetchone()["c"]
        if n < len({p["nome"] for p in (o.get("produtos") or [])}): erros.append("produtos " + pid)
    return erros
