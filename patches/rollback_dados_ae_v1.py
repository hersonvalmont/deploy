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

Revisão da rodada 3 (DR-2, DR-3, DR-4):
- conferência do PRA pelos IDS dos planos, lidos sob a MESMA trava da alteração (nenhum some, nenhum fica com missão, retired
  ou ae_verificado); o total não é comparado, porque o tick do PRA pode criar ou arquivar plano no intervalo;
- duas fases nos bancos: primeiro TODOS são copiados e verificados (sem alterar nada); só depois cada um é removido. Se um banco
  falhar na remoção, as tabelas da AE já removidas dos anteriores são recriadas a partir da cópia verificada (esquema e linhas,
  sem tocar nas tabelas do R1). Qualquer exceção depois disso termina com relatório JSON (estado PARCIAL, o que já foi removido
  e onde está a cópia para restaurar);
- estado da delegação: a marca ae_conferir (e ae_conferir_desde) entra no inventário e na simulação; com --aplicar, cópia
  verificada de delegations.json, remoção da marca e lista das tarefas para decisão do titular (o status das tarefas no painel
  não é alterado aqui: quem decide é o titular).

Segunda verificação (DADOS_ROLLBACK-3 e 4):
- a cópia sob a trava é feita por um PROCESSO FILHO (cp): fechar, no próprio processo, um descritor do arquivo do banco liberaria
  todas as travas POSIX do processo (shutil.copyfile fazia isso e a escrita concorrente passava). Depois da cópia, confere-se que
  a trava continua de pé: OUTRO PROCESSO não consegue BEGIN IMMEDIATE (dentro do mesmo processo o SQLite não enxerga a perda da
  trava do sistema; cenário 45c). Depois do commit, o integrity_check do banco real;
- delegations.json: com marca ae_conferir a remover, --aplicar exige o serviço da delegação parado (o tick lê no início e grava o
  documento inteiro no fim, sem trava); antes de gravar, confere-se que o arquivo não mudou desde a leitura (inode, mtime,
  tamanho) e, se mudou, nada é gravado.
"""
import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

TABELAS_AE = {"attempts.sqlite3": ("attempt_nao_envio",), "direct_previews.sqlite3": ("preview_versions",)}
DELEGACAO = "state/isis_delegation/delegations.json"
MARCAS_DELEGACAO = ("ae_conferir", "ae_conferir_desde")
SERVICO_DELEGACAO = "isis-delegation.service"


ESPERA_POS_GRAVACAO_S = float(os.environ.get("AE_ROLLBACK_ESPERA_S", "5"))


def _servico_ativo(nome):
    """Estado do serviço com falha FECHADA (terceira verificação, DADOS_ROLLBACK-4): 'inactive'/'failed' só quando a unidade
    existe (LoadState=loaded); unidade desconhecida, systemctl indisponível ou resposta estranha voltam como bloqueio."""
    try:
        r = subprocess.run(["systemctl", "show", nome, "-p", "LoadState", "-p", "ActiveState"], capture_output=True, text=True, timeout=20)
    except Exception:
        return "desconhecido"
    campos = dict(x.split("=", 1) for x in r.stdout.split() if "=" in x)
    if r.returncode != 0 or campos.get("LoadState") != "loaded":
        return "desconhecido:" + str(campos.get("LoadState") or r.returncode)
    return campos.get("ActiveState") or "desconhecido"


def _copiar_por_processo_filho(origem, destino):
    """Cópia do arquivo do banco por outro processo: o close() do descritor acontece no filho e não solta as travas deste processo."""
    subprocess.run(["cp", "--", str(origem), str(destino)], check=True, timeout=300, capture_output=True)


_CONFERE_TRAVA = ("import sqlite3,sys\n"
                  "o=sqlite3.connect(sys.argv[1],timeout=0,isolation_level=None)\n"
                  "try:\n    o.execute('begin immediate')\nexcept sqlite3.OperationalError:\n    print('travado')\n"
                  "else:\n    o.execute('rollback')\n    print('livre')\n")


def _trava_mantida(db):
    """Com a transação exclusiva aberta por este processo, OUTRO PROCESSO não pode obter a trava de escrita. A conferência roda num
    processo filho: dentro do mesmo processo o SQLite arbitra as conexões pela própria memória e não enxerga a perda da trava do
    sistema (POSIX) causada pelo close() de outro descritor do mesmo arquivo (reproduzido ao escrever o cenário 45c: a conferência
    no mesmo processo dizia "travado" depois de shutil.copyfile, e um processo filho gravava). Falha da conferência = trava não
    comprovada."""
    try:
        r = subprocess.run([sys.executable, "-I", "-c", _CONFERE_TRAVA, str(db)], capture_output=True, text=True, timeout=60)
    except Exception:
        return False
    return r.returncode == 0 and r.stdout.strip() == "travado"


def inventario_delegacao(arq):
    if not arq.exists():
        return {"existe": False, "itens": []}
    try:
        d = json.loads(arq.read_text(encoding="utf-8"))
    except Exception as e:
        return {"existe": True, "ilegivel": type(e).__name__, "itens": []}
    return {"existe": True, "itens": [{"id": it.get("id"), "task_id": it.get("task_id"), "status": it.get("status")}
                                      for it in d.get("items", []) if any(k in it for k in MARCAS_DELEGACAO)]}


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


def precondicoes(ws, aedir, deleg=None):
    modo_arq = aedir / "modo"
    modo = modo_arq.read_text().strip().lower() if modo_arq.exists() else "off"
    com_patch = [f for f in ARQUIVOS_PATCH if (ws / "tools" / f).exists() and MARCA_PATCH in (ws / "tools" / f).read_text(errors="ignore")]
    falhas = [] if modo == "off" else ["modo da AE não está off (" + modo + "): rode 'modo off' antes"]
    out = {"modo": modo, "arquivos_com_patch": com_patch}
    if deleg and deleg.get("itens"):
        est = _servico_ativo(SERVICO_DELEGACAO)
        out["servico_delegacao"] = est
        if est not in ("inactive", "failed"):
            falhas.append("serviço da delegação (%s) não está parado (%s): com marca ae_conferir a remover, pare-o antes (com OK do titular)"
                          % (SERVICO_DELEGACAO, est))
    out["falhas"] = falhas
    return out


def _contar(c):
    tabs = [r[0] for r in c.execute("select name from sqlite_master where type='table' and name not like 'sqlite_%' order by name")]
    return {t: c.execute('select count(*) from "%s"' % t.replace('"', '""')).fetchone()[0] for t in tabs}


def remover_sob_trava(db, tabelas, destino):
    """Uma transação exclusiva: contagem, backup pela própria conexão, verificação do backup, remoção, recontagem."""
    c = sqlite3.connect(db, timeout=30, isolation_level=None)
    commitado = False
    try:
        jm = c.execute("pragma journal_mode").fetchone()[0].lower()
        if jm not in ("delete", "truncate", "persist"):
            return {"ok": False, "falha": "journal_mode %s em %s: cópia sob trava não suportada; nada removido" % (jm, db.name)}
        c.execute("begin exclusive")
        antes = _contar(c)
        # Com a trava exclusiva e sem escrita desta transação, o arquivo principal está completo e consistente (journal de
        # rollback, sem WAL). A API de backup não serve aqui: a conexão que segura a trava trava a si mesma no backup.
        _copiar_por_processo_filho(db, destino)
        if not _trava_mantida(db):
            c.execute("rollback")
            return {"ok": False, "falha": "trava exclusiva perdida durante a cópia de " + db.name + "; nada removido", "antes": antes}
        with sqlite3.connect("file:" + str(destino) + "?mode=ro", uri=True) as v:
            ok_bk = v.execute("pragma integrity_check").fetchone()[0] == "ok" and _contar(v) == antes
        if not ok_bk:
            c.execute("rollback")
            return {"ok": False, "falha": "cópia de segurança inválida para " + db.name + "; nada removido", "antes": antes}
        for t in tabelas:
            c.execute('drop table if exists "%s"' % t)
        depois = _contar(c)
        c.execute("commit")
        commitado = True
        integ = c.execute("pragma integrity_check").fetchone()[0]
        if integ != "ok":
            return {"ok": False, "falha": "integridade de %s depois da remoção: %s (restaure da cópia %s)" % (db.name, integ, destino),
                    "antes": antes, "depois": depois, "commitado": True}
        return {"ok": True, "antes": antes, "depois": depois, "backup_verificado": True, "integridade_depois": integ, "commitado": True}
    except Exception as e:
        if c.in_transaction:
            c.execute("rollback")
        # Terceira verificação (DADOS_ROLLBACK-N1): falha DEPOIS do commit não é "nada removido": o main trata como removido.
        return {"ok": False, "falha": "%s em %s: %s" % (type(e).__name__, db.name, e), "commitado": commitado}
    finally:
        c.close()


def copiar_e_verificar(db, destino):
    """Fase A: cópia sob trava exclusiva e verificação, SEM alterar o banco (a transação termina em rollback)."""
    c = sqlite3.connect(db, timeout=30, isolation_level=None)
    try:
        jm = c.execute("pragma journal_mode").fetchone()[0].lower()
        if jm not in ("delete", "truncate", "persist"):
            return {"ok": False, "falha": "journal_mode %s em %s: cópia sob trava não suportada; nada removido" % (jm, db.name)}
        c.execute("begin exclusive")
        antes = _contar(c)
        _copiar_por_processo_filho(db, destino)
        trava = _trava_mantida(db)
        with sqlite3.connect("file:" + str(destino) + "?mode=ro", uri=True) as v:
            ok_bk = trava and v.execute("pragma integrity_check").fetchone()[0] == "ok" and _contar(v) == antes
        c.execute("rollback")
        return {"ok": ok_bk, "antes": antes} if ok_bk else {"ok": False, "falha": "cópia prévia inválida para " + db.name + "; nada removido"}
    except Exception as e:
        if c.in_transaction:
            c.execute("rollback")
        return {"ok": False, "falha": "%s em %s: %s" % (type(e).__name__, db.name, e)}
    finally:
        c.close()


def restaurar_tabelas(db, copia, tabelas):
    """Recria as tabelas da AE removidas de `db` a partir da cópia verificada (esquema e linhas). Não toca nas tabelas do R1."""
    c = sqlite3.connect(db, timeout=30, isolation_level=None)
    try:
        c.execute("attach database ? as bk", (str(copia),))
        c.execute("begin exclusive")
        esperado = {}
        for t in tabelas:
            row = c.execute("select sql from bk.sqlite_master where type='table' and name=?", (t,)).fetchone()
            if not row:
                continue
            q = '"%s"' % t.replace('"', '""')
            c.execute(row[0])
            c.execute("insert into main.%s select * from bk.%s" % (q, q))
            esperado[t] = c.execute("select count(*) from bk.%s" % q).fetchone()[0]
        obtido = {t: c.execute('select count(*) from main."%s"' % t.replace('"', '""')).fetchone()[0] for t in esperado}
        if obtido != esperado:
            c.execute("rollback")
            return {"ok": False, "falha": "contagem restaurada diverge em " + db.name, "esperado": esperado, "obtido": obtido}
        c.execute("commit")
        return {"ok": True, "restaurado": esperado}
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
    deleg = inventario_delegacao(ws / DELEGACAO)
    plano = {"remover_tabelas": {str(db): [t for t in TABELAS_AE[db.name] if antes[str(db)] and t in antes[str(db)]["tabelas"]] for db in dbs},
             "planos_com_missao": com_missao, "planos_retired_para_review": aposentados, "planos_verificados_pela_ae_para_review": verificados_ae, "pasta_ae": str(aedir) if aedir.exists() else None,
             "delegacao_marcas_ae_conferir": deleg["itens"], "delegacao_ilegivel": deleg.get("ilegivel"),
             "tarefas_para_decisao_do_titular": sorted({i["task_id"] for i in deleg["itens"] if i.get("task_id") is not None})}
    pre = precondicoes(ws, aedir, deleg)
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
    falhas, sob_trava, removidos, etapa = [], {}, [], "fase_a_copias"
    base = {"backup": str(bk), "precondicoes": pre, "antes": antes, "plano": plano}

    def relatorio(ok, rc, **kw):
        print(json.dumps({"ok": ok, **base, **kw}, ensure_ascii=False, default=str))
        return rc

    try:
        # Fase A (DR-3): todos os bancos copiados e verificados antes de qualquer remoção.
        pre_copias = {}
        for db in dbs:
            if db.exists():
                pre_copias[db.name] = r = copiar_e_verificar(db, bk / (db.name + ".pre"))
                if not r["ok"]:
                    falhas.append(r["falha"])
        if falhas:
            return relatorio(False, 1, falhas=falhas, fase_a=pre_copias, nada_alterado=True)
        # Fase B: remoção por banco, cada um na sua transação exclusiva com cópia verificada sob a trava.
        etapa = "fase_b_remocao"
        for db in dbs:
            if not db.exists():
                continue
            sob_trava[db.name] = r = remover_sob_trava(db, TABELAS_AE[db.name], bk / db.name)
            if not r["ok"]:
                falhas.append(r["falha"])
                if r.get("commitado"):
                    removidos.append(db.name)   # remoção já gravada: entra na restauração e no relatório
                restauracoes = {nome: restaurar_tabelas(r1dir / nome, bk / nome, TABELAS_AE[nome]) for nome in removidos}
                desfeito = all(x["ok"] for x in restauracoes.values())
                return relatorio(False, 1, estado="DESFEITO" if desfeito else "PARCIAL", falhas=falhas, sob_trava=sob_trava,
                                 removidos=removidos, restauracoes=restauracoes, pra_delegacao_e_pasta_intocados=True,
                                 como_restaurar=None if desfeito else "recriar as tabelas da AE a partir das cópias em " + str(bk))
            removidos.append(db.name)
        # PRA (DR-2): ids e conferência sob a MESMA trava da alteração.
        etapa = "pra"
        with P.lock():
            d = P.read()
            (bk / "pra_state.json").write_text(json.dumps(d, ensure_ascii=False))
            if json.loads((bk / "pra_state.json").read_text()) != json.loads(json.dumps(d, ensure_ascii=False)):
                return relatorio(False, 1, estado="PARCIAL", falhas=["cópia do estado PRA não confere; planos intocados"], sob_trava=sob_trava,
                                 removidos=removidos, como_restaurar="recriar as tabelas da AE a partir das cópias em " + str(bk))
            ids = set(d.get("plans", {}))
            for p in d.get("plans", {}).values():
                p.pop("missao", None)
                if p.get("state") == "retired":
                    p["state"] = "review"
                if p.pop("ae_verificado", None):
                    p["state"] = "review"
                    for k in ("proof_ref", "proof_summary"):
                        p.pop(k, None)
            P.save(d)
            d2 = P.read()
            sumiram = sorted(ids - set(d2.get("plans", {})))
            if sumiram:
                falhas.append("planos PRA sumiram na alteração: " + ",".join(sumiram)[:300])
            if any("missao" in d2["plans"][i] or d2["plans"][i].get("state") == "retired" or "ae_verificado" in d2["plans"][i]
                   for i in ids if i in d2.get("plans", {})):
                falhas.append("plano PRA ainda com missão, retired ou ae_verificado")
        # Delegação (DR-4): marca ae_conferir removida com cópia verificada; tarefas listadas para o titular.
        etapa = "delegacao"
        arq = ws / DELEGACAO
        deleg_ap = {"itens": [], "tarefas_para_decisao_do_titular": []}
        inv = inventario_delegacao(arq)
        if inv.get("ilegivel"):
            falhas.append("estado da delegação ilegível (%s): marca ae_conferir não verificada" % inv["ilegivel"])
        elif inv["itens"]:
            st0 = arq.stat()
            bruto = arq.read_bytes()
            (bk / "delegations.json").write_bytes(bruto)
            if (bk / "delegations.json").read_bytes() != bruto:
                falhas.append("cópia do estado da delegação não confere; marca ae_conferir intocada")
            else:
                dd = json.loads(bruto)
                for it in dd.get("items", []):
                    for k in MARCAS_DELEGACAO:
                        it.pop(k, None)
                tmp = arq.with_name(arq.name + ".ae-rollback.tmp")
                tmp.write_text(json.dumps(dd, ensure_ascii=False, indent=1), encoding="utf-8")
                os.chmod(tmp, st0.st_mode & 0o777)
                st1 = arq.stat()
                est = _servico_ativo(SERVICO_DELEGACAO)   # reconferido logo antes da troca (DADOS_ROLLBACK-4)
                if est not in ("inactive", "failed"):
                    tmp.unlink()
                    falhas.append("serviço da delegação não está parado (%s) no momento da gravação: nada gravado" % est)
                elif (st1.st_ino, st1.st_mtime_ns, st1.st_size) != (st0.st_ino, st0.st_mtime_ns, st0.st_size) or arq.read_bytes() != bruto:
                    tmp.unlink()
                    falhas.append("estado da delegação mudou durante o rollback (gravação concorrente): nada gravado; pare o serviço e rode de novo")
                else:
                    os.replace(tmp, arq)
                    # isis_delegation.save não usa trava de arquivo e outros processos (CLI da ponte) gravam o mesmo arquivo: confere
                    # de novo depois de uma espera; marca de volta = falha (a conclusão só sai depois da evidência).
                    time.sleep(ESPERA_POS_GRAVACAO_S)
                    if inventario_delegacao(arq)["itens"]:
                        falhas.append("marca ae_conferir reapareceu (gravação concorrente da delegação): rode de novo com a delegação e a ponte paradas")
            deleg_ap = {"itens": inv["itens"], "tarefas_para_decisao_do_titular": sorted({i["task_id"] for i in inv["itens"] if i.get("task_id") is not None})}
        etapa = "pasta_ae"
        if aedir.exists():
            shutil.move(str(aedir), str(bk / aedir.name))
        etapa = "verificacao"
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
            if any("missao" in d["plans"][i] or d["plans"][i].get("state") == "retired" or "ae_verificado" in d["plans"][i]
                   for i in ids if i in d.get("plans", {})):
                falhas.append("plano PRA ainda com missão ou retired")
        if aedir.exists():
            falhas.append("pasta da AE ainda presente")
        return relatorio(not falhas, 0 if not falhas else 1, falhas=falhas, sob_trava=sob_trava, depois=depois, delegacao=deleg_ap)
    except Exception as e:
        return relatorio(False, 1, estado="PARCIAL", etapa=etapa, erro="%s: %s" % (type(e).__name__, str(e)[:300]), falhas=falhas,
                         sob_trava=sob_trava, removidos=removidos,
                         como_restaurar="cópias verificadas em %s (bancos, pra_state.json e delegations.json quando houver)" % bk)


if __name__ == "__main__":
    sys.exit(main())
