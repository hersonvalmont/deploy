#!/usr/bin/python3
"""Rollback dos DADOS da Autonomia Executiva V1 (complementa aplicar_autonomia_v1.py --reverter, que só reverte arquivos).

Padrão: SIMULAÇÃO (só lista o que mudaria). Com --aplicar: cópia de segurança consistente de cada banco (API de backup do
sqlite) e do estado PRA numa pasta nova, remoção apenas do que a AE criou e verificação. Em produção só roda com OK específico
do titular (remove estrutura de banco).

Remove:
- tabela attempt_nao_envio do ledger R1 e tabela preview_versions do banco de prévias R1;
- chave "missao" dos planos PRA e o estado "retired" (volta a "review", que é o que o PRA original faria com o plano);
- plano marcado como verificado pelo ciclo AE (ae_verificado): volta a "review" sem a prova da AE (a conclusão da AE é retirada,
  o PRA original manteria o plano para revisão humana);
- pasta state/isis_autonomia_executiva inteira (vai para o backup, não é apagada).
Não toca: tabelas e linhas pré-existentes (contagens e integridade conferidas antes e depois).
Ordem segura: 1) "modo off" (para de gravar); 2) reverter arquivos; 3) este script; 4) verificar.
"""
import argparse
import json
import shutil
import sqlite3
import sys
from pathlib import Path

TABELAS_AE = {"attempts.sqlite3": ("attempt_nao_envio",), "direct_previews.sqlite3": ("preview_versions",)}


def inventario(db):
    if not db.exists():
        return None
    with sqlite3.connect("file:" + str(db) + "?mode=ro", uri=True, timeout=5) as c:
        tabs = [r[0] for r in c.execute("select name from sqlite_master where type='table' and name not like 'sqlite_%' order by name")]
        cont = {t: c.execute('select count(*) from "%s"' % t.replace('"', '""')).fetchone()[0] for t in tabs}
        integ = c.execute("pragma integrity_check").fetchone()[0]
    return {"tabelas": cont, "integridade": integ}


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    a.add_argument("--ws", default="/root/.openclaw/workspace")
    a.add_argument("--backup-dir", help="pasta NOVA para a cópia de segurança (obrigatória com --aplicar)")
    a.add_argument("--aplicar", action="store_true")
    n = a.parse_args(argv)
    ws = Path(n.ws)
    sys.path.insert(0, str(ws / "tools"))
    r1dir = ws / "state/isis_r1_integridade_v1"
    dbs = [r1dir / nome for nome in TABELAS_AE]
    aedir = ws / "state/isis_autonomia_executiva"
    import isis_pra as P

    antes = {str(db): inventario(db) for db in dbs}
    with P.lock():
        d = P.read()
        com_missao = sorted(pid for pid, p in d.get("plans", {}).items() if "missao" in p)
        aposentados = sorted(pid for pid, p in d.get("plans", {}).items() if p.get("state") == "retired")
        verificados_ae = sorted(pid for pid, p in d.get("plans", {}).items() if p.get("ae_verificado"))
        n_planos = len(d.get("plans", {}))
    plano = {"remover_tabelas": {str(db): [t for t in TABELAS_AE[db.name] if antes[str(db)] and t in antes[str(db)]["tabelas"]] for db in dbs},
             "planos_com_missao": com_missao, "planos_retired_para_review": aposentados, "planos_verificados_pela_ae_para_review": verificados_ae, "pasta_ae": str(aedir) if aedir.exists() else None}
    if not n.aplicar:
        print(json.dumps({"ok": True, "simulacao": True, "antes": antes, "plano": plano}, ensure_ascii=False, default=str))
        return 0
    if not n.backup_dir:
        raise SystemExit("--backup-dir obrigatório com --aplicar")
    bk = Path(n.backup_dir)
    if bk.exists():
        raise SystemExit("a pasta de backup já existe; use uma pasta nova")
    bk.mkdir(mode=0o700, parents=True)
    for db in dbs:
        if db.exists():
            with sqlite3.connect(db, timeout=10) as src, sqlite3.connect(bk / db.name) as dst:
                src.backup(dst)
    with P.lock():
        d = P.read()
        (bk / "pra_state.json").write_text(json.dumps(d, ensure_ascii=False))
        for p in d.get("plans", {}).values():
            p.pop("missao", None)
            if p.get("state") == "retired":
                p["state"] = "review"
            if p.pop("ae_verificado", None):
                p["state"] = "review"
                for k in ("proof_ref", "proof_summary"):
                    p.pop(k, None)
        P.save(d)
    for db in dbs:
        if db.exists():
            with sqlite3.connect(db, timeout=10) as c:
                for t in TABELAS_AE[db.name]:
                    c.execute('drop table if exists "%s"' % t)
    if aedir.exists():
        shutil.move(str(aedir), str(bk / aedir.name))
    depois = {str(db): inventario(db) for db in dbs}
    falhas = []
    for db in dbs:
        a0, a1 = antes[str(db)], depois[str(db)]
        if a0 is None:
            continue
        for t, k in a0["tabelas"].items():
            if t in TABELAS_AE[db.name]:
                if t in a1["tabelas"]:
                    falhas.append("tabela AE ainda presente: " + t)
            elif a1["tabelas"].get(t) != k:
                falhas.append("contagem mudou em %s.%s: %s -> %s" % (db.name, t, k, a1["tabelas"].get(t)))
        if a1["integridade"] != "ok":
            falhas.append("integridade de %s: %s" % (db.name, a1["integridade"]))
    with P.lock():
        d = P.read()
        if len(d.get("plans", {})) != n_planos:
            falhas.append("número de planos PRA mudou")
        if any("missao" in p or p.get("state") == "retired" or "ae_verificado" in p for p in d.get("plans", {}).values()):
            falhas.append("plano PRA ainda com missão ou retired")
    if aedir.exists():
        falhas.append("pasta da AE ainda presente")
    print(json.dumps({"ok": not falhas, "falhas": falhas, "backup": str(bk), "antes": antes, "depois": depois, "plano": plano},
                     ensure_ascii=False, default=str))
    return 0 if not falhas else 1


if __name__ == "__main__":
    sys.exit(main())
