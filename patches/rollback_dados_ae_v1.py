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

Rodada 3 (devolução GPT, AE-08), endurecimento:
- pré-condição OBRIGATÓRIA para --aplicar: modo da AE "off" (arquivo ausente ou "off"). Com o modo off, nem o R1 nem o PRA com
  patch gravam metadado da AE, então a tabela não é recriada entre a remoção e o fim. Arquivos ainda com patch são listados;
- cada banco é tratado numa ÚNICA transação exclusiva: contagens, cópia de segurança do arquivo sob a trava (journal de rollback),
  verificação da cópia (integridade e contagens idênticas) ANTES de remover, remoção, recontagem e commit. Escrita concorrente
  espera a trava (não gera falsa "contagem mudou"); cópia inválida = nada é removido daquele banco;
- a cópia do estado PRA é relida e comparada antes de alterar os planos.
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


MARCA_PATCH = "AUTONOMIA-EXECUTIVA-V1"
ARQUIVOS_PATCH = ("isis_r1_integridade_v1.py", "isis_enviar_whatsapp.py", "isis_atencao_executivo.py", "isis_followup_precheck.py",
                  "isis_delegation.py", "isis_pra.py")


def precondicoes(ws, aedir):
    modo_arq = aedir / "modo"
    modo = modo_arq.read_text().strip().lower() if modo_arq.exists() else "off"
    com_patch = [f for f in ARQUIVOS_PATCH if (ws / "tools" / f).exists() and MARCA_PATCH in (ws / "tools" / f).read_text(errors="ignore")]
    return {"modo": modo, "arquivos_com_patch": com_patch, "falhas": [] if modo == "off" else ["modo da AE não está off (" + modo + "): rode 'modo off' antes"]}


def _contar(c):
    tabs = [r[0] for r in c.execute("select name from sqlite_master where type='table' and name not like 'sqlite_%' order by name")]
    return {t: c.execute('select count(*) from "%s"' % t.replace('"', '""')).fetchone()[0] for t in tabs}


def remover_sob_trava(db, tabelas, destino):
    """Uma transação exclusiva: contagem, backup pela própria conexão, verificação do backup, remoção, recontagem."""
    c = sqlite3.connect(db, timeout=30, isolation_level=None)
    try:
        jm = c.execute("pragma journal_mode").fetchone()[0].lower()
        if jm not in ("delete", "truncate", "persist"):
            return {"ok": False, "falha": "journal_mode %s em %s: cópia sob trava não suportada; nada removido" % (jm, db.name)}
        c.execute("begin exclusive")
        antes = _contar(c)
        # Com a trava exclusiva e sem escrita desta transação, o arquivo principal está completo e consistente (journal de
        # rollback, sem WAL). A API de backup não serve aqui: a conexão que segura a trava trava a si mesma no backup.
        shutil.copyfile(db, destino)
        with sqlite3.connect("file:" + str(destino) + "?mode=ro", uri=True) as v:
            ok_bk = v.execute("pragma integrity_check").fetchone()[0] == "ok" and _contar(v) == antes
        if not ok_bk:
            c.execute("rollback")
            return {"ok": False, "falha": "cópia de segurança inválida para " + db.name + "; nada removido", "antes": antes}
        for t in tabelas:
            c.execute('drop table if exists "%s"' % t)
        depois = _contar(c)
        c.execute("commit")
        return {"ok": True, "antes": antes, "depois": depois, "backup_verificado": True}
    except Exception as e:
        if c.in_transaction:
            c.execute("rollback")
        return {"ok": False, "falha": "%s em %s: %s" % (type(e).__name__, db.name, e)}
    finally:
        c.close()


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
    pre = precondicoes(ws, aedir)
    if not n.aplicar:
        print(json.dumps({"ok": True, "simulacao": True, "precondicoes": pre, "antes": antes, "plano": plano}, ensure_ascii=False, default=str))
        return 0
    if pre["falhas"]:
        print(json.dumps({"ok": False, "falhas": pre["falhas"], "precondicoes": pre, "nada_alterado": True}, ensure_ascii=False, default=str))
        return 2
    if not n.backup_dir:
        raise SystemExit("--backup-dir obrigatório com --aplicar")
    bk = Path(n.backup_dir)
    if bk.exists():
        raise SystemExit("a pasta de backup já existe; use uma pasta nova")
    bk.mkdir(mode=0o700, parents=True)
    falhas = []
    sob_trava = {}
    for db in dbs:
        if db.exists():
            sob_trava[db.name] = r = remover_sob_trava(db, TABELAS_AE[db.name], bk / db.name)
            if not r["ok"]:
                falhas.append(r["falha"])
    if falhas:
        print(json.dumps({"ok": False, "falhas": falhas, "backup": str(bk), "sob_trava": sob_trava, "pra_e_pasta_intocados": True},
                         ensure_ascii=False, default=str))
        return 1
    with P.lock():
        d = P.read()
        (bk / "pra_state.json").write_text(json.dumps(d, ensure_ascii=False))
        if json.loads((bk / "pra_state.json").read_text()) != json.loads(json.dumps(d, ensure_ascii=False)):
            print(json.dumps({"ok": False, "falhas": ["cópia do estado PRA não confere; planos intocados"], "backup": str(bk), "sob_trava": sob_trava},
                             ensure_ascii=False, default=str))
            return 1
        for p in d.get("plans", {}).values():
            p.pop("missao", None)
            if p.get("state") == "retired":
                p["state"] = "review"
            if p.pop("ae_verificado", None):
                p["state"] = "review"
                for k in ("proof_ref", "proof_summary"):
                    p.pop(k, None)
        P.save(d)
    if aedir.exists():
        shutil.move(str(aedir), str(bk / aedir.name))
    depois = {str(db): inventario(db) for db in dbs}
    for db in dbs:
        r = sob_trava.get(db.name)
        if not r:
            continue
        # contagens comparadas DENTRO da mesma transação exclusiva (sem interferência de escrita concorrente)
        for t, k in r["antes"].items():
            if t in TABELAS_AE[db.name]:
                if t in r["depois"]:
                    falhas.append("tabela AE ainda presente: " + t)
            elif r["depois"].get(t) != k:
                falhas.append("contagem mudou em %s.%s: %s -> %s" % (db.name, t, k, r["depois"].get(t)))
        if any(t in depois[str(db)]["tabelas"] for t in TABELAS_AE[db.name]):
            falhas.append("tabela AE recriada depois da remoção em " + db.name)
        if depois[str(db)]["integridade"] != "ok":
            falhas.append("integridade de %s: %s" % (db.name, depois[str(db)]["integridade"]))
    with P.lock():
        d = P.read()
        if len(d.get("plans", {})) != n_planos:
            falhas.append("número de planos PRA mudou")
        if any("missao" in p or p.get("state") == "retired" or "ae_verificado" in p for p in d.get("plans", {}).values()):
            falhas.append("plano PRA ainda com missão ou retired")
    if aedir.exists():
        falhas.append("pasta da AE ainda presente")
    print(json.dumps({"ok": not falhas, "falhas": falhas, "backup": str(bk), "precondicoes": pre, "sob_trava": sob_trava, "antes": antes, "depois": depois,
                      "plano": plano},
                     ensure_ascii=False, default=str))
    return 0 if not falhas else 1


if __name__ == "__main__":
    sys.exit(main())
