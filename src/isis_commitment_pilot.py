#!/usr/bin/env python3
"""Runner MÍNIMO do piloto controlado do Commitment Control (#2449). Manual: nenhum timer é criado por este arquivo.

  sync (Control -> ledger, só leitura das tarefas) -> plano -> [envio opcional por UM canal, via supervisor governado]

Padrão = DRY-RUN: usa uma cópia temporária do ledger, não grava nada e não envia nada.
  --apply            grava o ledger real (sync e eventos)
  --send             envia de verdade; exige --apply, ISIS_PILOT_SEND=1 e um supervisor com o patch V2 (veredito de entrega)
Escopo do piloto: só tarefas aguardando_valmont não estacionadas; só Telegram do Valmont, no máximo 5 itens por resumo, 2 resumos/24h, sem Pushover, sem escrita de volta no Control.
"""
from __future__ import annotations

import argparse, importlib.util, json, os, shutil, sys, tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isis_commitment_control as cc  # noqa: E402

SUPERVISOR = "/root/.openclaw/workspace/tools/isis_control_executive_supervisor.py"
PILOT_POLICY = {"channels": {"telegram_resumo": {"level": 1, "interval_h": 24, "cap_24h": 2}}, "max_digest_items": 5}


PARKED = __import__("re").compile(r"\b(?:em espera|retomar (?:exclusivamente )?quando|pausad[oa]|standby|congelad[oa]|aguardar solicitacao)\b")


def in_scope(t):
    """Escopo do piloto: só o que está explicitamente com o Valmont (aguardando_valmont) e não está estacionado."""
    blob = cc.norm(" ".join(str(t.get(k) or "") for k in ("title", "waiting_for", "waiting_reason", "next_action")))
    return cc.norm(t.get("status")) == "aguardando_valmont" and not PARKED.search(blob)


def load_supervisor(path):
    spec = importlib.util.spec_from_file_location("isis_supervisor_pilot", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def make_sender(sup):
    """Envia pelo send_telegram governado do supervisor (teto, intervalo e fingerprint do governor continuam valendo)."""
    def sender(channel, entry):
        text = "ÍSIS | " + entry["title"] + "\n\n" + entry["text"]
        ok, target, details, delivered = sup._normalize_send_result(sup.send_telegram(text))
        return {"ok": ok, "delivered": delivered, "suppressed": ok and not delivered and not str(details).lstrip().startswith("UNCONFIRMED"),
                "details": str(details)[:200]}
    return sender


def run(ledger_path, tasks_db, apply=False, send=False, supervisor=SUPERVISOR, now=None):
    if send and not (apply and os.environ.get("ISIS_PILOT_SEND") == "1"):
        return {"ok": False, "error": "envio exige --apply e ISIS_PILOT_SEND=1"}
    sup = None
    if send:
        sup = load_supervisor(supervisor)
        if not hasattr(sup, "_delivery_verdict"):
            return {"ok": False, "error": "supervisor sem o patch V2 (veredito de entrega): envio recusado"}
    tmp = None
    path = ledger_path
    if not apply:  # dry-run: trabalha numa cópia
        tmp = tempfile.mkdtemp(prefix="cc_pilot_")
        path = str(Path(tmp) / "ledger.sqlite3")
        if Path(ledger_path).exists():
            shutil.copy2(ledger_path, path)
    led = cc.Ledger(path)
    now = now or cc.utcnow()
    tasks = cc._tasks_for_cli(tasks_db)
    rep = cc.sync_from_tasks(led, tasks, now, policy={**cc.DEFAULT_POLICY, **PILOT_POLICY}, scope=in_scope)
    out = {"ok": True, "mode": "send" if send else ("apply" if apply else "dry-run"), "tasks": len(tasks),
           "novos": len(rep["canonical"]), "fechados": len(rep.get("closed", [])), "vivos": len(led.live())}
    if send:
        out["despacho"] = cc.dispatch_once(led, make_sender(sup), now, PILOT_POLICY)
    else:
        p = cc.plan(led, now, PILOT_POLICY)
        out["plano"] = {"quiet": p["quiet_hours"], "canais": {k: {"itens": v["shown"], "texto": v["text"]} for k, v in p["channels"].items()},
                        "adiados": len(p["deferred"])}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--ledger", default=str(cc.DEFAULT_LEDGER)); ap.add_argument("--tasks-db", default=cc.TASKS_DB)
    ap.add_argument("--apply", action="store_true"); ap.add_argument("--send", action="store_true")
    ap.add_argument("--supervisor", default=SUPERVISOR)
    a = ap.parse_args(argv)
    r = run(a.ledger, a.tasks_db, a.apply, a.send, a.supervisor)
    print(json.dumps(r, ensure_ascii=False, indent=1, default=str))
    return 0 if r.get("ok") else 2


if __name__ == "__main__":
    sys.exit(main())
