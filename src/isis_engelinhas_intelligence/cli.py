"""CLI do motor (somente local). Saída JSON para integração.

  python3 -m isis_engelinhas_intelligence.cli <comando> [opções]

Comandos de processamento: ingest | extract | claims | correlate | cycle | health
Consultas (somente leitura): buscar | operacao | reconstruir | relatorio | pendencias | cobertura | saude | entidades
Relatórios/alertas (sombra): report | alerts
"""
import argparse
import json
import os
import sys
import time
import traceback

from . import __version__, config, db

LOG_DIR = os.path.join(config.STATE, "logs")


def log(msg):
    os.makedirs(LOG_DIR, exist_ok=True)
    line = time.strftime("%Y-%m-%dT%H:%M:%S%z ") + msg
    with open(os.path.join(LOG_DIR, "motor.log"), "a") as f:
        f.write(line + "\n")
    print(line, file=sys.stderr, flush=True)


def _job(c, name, fn):
    t0 = db.now_utc()
    cur = c.execute("INSERT INTO job_run(job, started_utc, status, engine_version) VALUES(?,?,?,?)",
                    (name, t0, "executando", __version__))
    jid = cur.lastrowid
    c.commit()
    try:
        stats = fn()
        c.execute("UPDATE job_run SET finished_utc=?, status=?, stats_json=? WHERE id=?",
                  (db.now_utc(), "ok", json.dumps(stats, ensure_ascii=False, default=str), jid))
        c.commit()
        return stats
    except Exception as e:
        c.rollback()
        c.execute("UPDATE job_run SET finished_utc=?, status=?, error=? WHERE id=?",
                  (db.now_utc(), "falha", f"{type(e).__name__}: {e}"[:2000], jid))
        c.commit()
        log("FALHA " + name + ": " + traceback.format_exc()[-1500:])
        raise


def cmd_ingest(a, c, cfg):
    from . import ingest
    return _job(c, "ingest", lambda: ingest.run(c, cfg, a.scope))


def cmd_extract(a, c, cfg):
    from . import extract
    kinds = a.kinds.split(",") if a.kinds else None
    total = {}

    def loop():
        t0 = time.time()
        while True:
            st = extract.process_queue(c, cfg, kinds=kinds, limit=a.lote, log=log,
                                       deadline_s=(a.deadline - (time.time() - t0)) if a.deadline else None)
            for k, v in st.items():
                if isinstance(v, int):
                    total[k] = total.get(k, 0) + v
            log(f"extract lote: {json.dumps(st, ensure_ascii=False)}")
            if st.get("pausa_recursos"):
                total["pausa_recursos"] = st["pausa_recursos"]
                if not a.all:
                    break
                time.sleep(60)
                continue
            if st["processados"] == 0 or not a.all or (a.deadline and time.time() - t0 > a.deadline):
                break
        return total
    return _job(c, "extract", loop)


def cmd_claims(a, c, cfg):
    from . import claims, extract
    def f():
        n = extract.build_message_units(c, a.scope)
        r = claims.run(c, a.scope)
        r["unidades_mensagem_novas"] = n
        return r
    return _job(c, "claims", f)


def cmd_correlate(a, c, cfg):
    from . import correlate
    return _job(c, "correlate", lambda: correlate.run(c, cfg, a.scope, knowledge_cutoff=a.ate))


def cmd_cycle(a, c, cfg):
    """Ciclo incremental completo (sem envio): ingestão -> extração limitada -> claims -> correlação -> alertas sombra."""
    from . import alerts, claims, correlate, extract, ingest
    out = {}
    out["ingest"] = _job(c, "ingest", lambda: ingest.run(c, cfg, a.scope))
    out["extract"] = _job(c, "extract", lambda: extract.process_queue(c, cfg, limit=a.lote, log=log,
                                                                       deadline_s=a.deadline))
    out["claims"] = _job(c, "claims", lambda: {"unidades_mensagem_novas": extract.build_message_units(c, a.scope),
                                               **claims.run(c, a.scope)})
    out["correlate"] = _job(c, "correlate", lambda: correlate.run(c, cfg, a.scope))
    out["alerts"] = _job(c, "alerts", lambda: alerts.run(c, cfg, a.scope, backfill=a.backfill))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(prog="isis_engelinhas_intelligence")
    ap.add_argument("comando")
    ap.add_argument("--scope", default="engelinhas")
    ap.add_argument("--kinds")
    ap.add_argument("--lote", type=int, default=50)
    ap.add_argument("--deadline", type=float)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--ate", help="corte de conhecimento (ISO ou dd/mm/aaaa)")
    ap.add_argument("--backfill", action="store_true")
    ap.add_argument("--linha-de-base", dest="linha_de_base", action="store_true",
                    help="alerts: rebaixa candidatos vivos não críticos-acionáveis para suprimido_retroativo (só estado)")
    ap.add_argument("--db")
    ap.add_argument("--tipo")
    ap.add_argument("--conta", help="conta do extrato (CSV não traz conta); só a máscara é guardada")
    a, rest = ap.parse_known_args(argv)
    cfg = config.load()
    if a.comando in ("buscar", "operacao", "reconstruir", "relatorio", "pendencias", "cobertura", "saude", "entidades"):
        from . import query
        return query.main([a.comando] + rest + ["--scope", a.scope] + (["--db", a.db] if a.db else []) + (["--ate", a.ate] if a.ate else []))
    if a.comando == "testes":
        import unittest
        suite = unittest.defaultTestLoader.loadTestsFromName("isis_engelinhas_intelligence.tests.test_motor")
        r = unittest.TextTestRunner(stream=sys.stdout, verbosity=2).run(suite)
        print(json.dumps({"testes": r.testsRun, "falhas": len(r.failures), "erros": len(r.errors), "ok": r.wasSuccessful()}))
        return 0 if r.wasSuccessful() else 1
    if a.comando in ("report",):
        from . import report
        return report.main(rest + ["--scope", a.scope] + (["--db", a.db] if a.db else []) + (["--ate", a.ate] if a.ate else []))
    c = db.connect(a.db)
    # execução exclusiva por banco: impede dois processamentos simultâneos (ex.: manual + agendado)
    import fcntl
    lock_path = (a.db or config.DB_PATH) + ".lock"
    lk = open(lock_path, "a")
    try:
        fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print(json.dumps({"erro": "outra execução do motor em andamento neste banco", "lock": lock_path}, ensure_ascii=False))
        return 75
    # com o lock na mão, job sem término é de execução anterior encerrada no meio (queda, limite de tempo, reinício)
    n_int = c.execute("UPDATE job_run SET status='interrompido', finished_utc=?, error=? WHERE finished_utc IS NULL",
                      (db.now_utc(), "execução anterior encerrada antes de concluir (detectado na execução seguinte)")).rowcount
    c.commit()
    if n_int:
        log(f"{n_int} execução(ões) anterior(es) marcada(s) como interrompida(s); camada derivada é transacional")
    if a.ate:
        from . import textnorm as tn
        a.ate = tn.parse_iso_any(a.ate)
    fn = {"ingest": cmd_ingest, "extract": cmd_extract, "claims": cmd_claims, "correlate": cmd_correlate,
          "cycle": cmd_cycle}.get(a.comando)
    if fn is None:
        if a.comando == "alerts":
            from . import alerts
            if a.linha_de_base:
                r = _job(c, "alerts_linha_de_base", lambda: alerts.rebaseline(c, cfg, a.scope))
            else:
                r = _job(c, "alerts", lambda: alerts.run(c, cfg, a.scope, backfill=a.backfill))
        elif a.comando == "importar":
            from . import imports
            if not a.tipo or not rest:
                ap.error("uso: importar --tipo <extrato_ofx|extrato_csv|omie_titulos_csv|omie_titulos_xlsx> <arquivo>")
            r = _job(c, "importar", lambda: imports.importar(c, a.scope, rest[0], a.tipo, conta=a.conta))
        else:
            ap.error("comando desconhecido")
    else:
        r = fn(a, c, cfg)
    print(json.dumps(r, ensure_ascii=False, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
