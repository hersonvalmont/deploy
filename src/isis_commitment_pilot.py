#!/usr/bin/env python3
"""Runner MÍNIMO do piloto controlado do Commitment Control (#2449), V1.2. Manual: nenhum timer é criado por este arquivo.

Fluxo: snapshot FRESCO do Control (somente leitura) -> elegibilidade com o estado ATUAL -> resumo de até 5 itens -> PRÉVIA com hash
       -> envio só com --confirm <hash da prévia> (recalcula; se mudou, recusa: nunca substitui em silêncio).
Não usa o ledger no caminho de envio (o motor segue no backlog), não escreve no Control, 1 canal (Telegram do titular).

  (padrão)           prévia: não grava nada, não envia nada
  --send --confirm H envia UMA tentativa; exige ISIS_PILOT_SEND=1, ISIS_PILOT_TARGET (destino do titular) e supervisor com patch V2
  --reconcile ID entregue|nao-entregue   resolução MANUAL de uma tentativa incerta (única forma de destravar)

Garantias: tarefas com qualquer marca de sigilo (em QUALQUER campo, inclusive context_summary) ficam fora por inteiro e nem aparecem em log;
só CONFIRMED conta como entrega; qualquer outro retorno (UNCONFIRMED, falha, exceção, timeout) trava novos envios até conciliação manual;
nunca há reenvio automático; revalidação (estado, sigilo, hash) imediatamente antes do sender, com destino fixado; teto 2/24h e intervalo de 6h (o do governor) valem no envio. Silêncio 22h-7h: NÃO se aplica (decisão do titular em 07/12: o que é para ele vale a qualquer hora); o runner só envia ao destino do titular verificado, nunca a terceiros.
"""
from __future__ import annotations

import argparse, hashlib, importlib.util, json, os, re, sqlite3, sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isis_commitment_control as cc  # noqa: E402

SUPERVISOR = "/root/.openclaw/workspace/tools/isis_control_executive_supervisor.py"
STATE = "/root/.openclaw/workspace/state/isis_commitment_control/pilot_state.sqlite3"
MAX_ITEMS, CAP_24H, MIN_INTERVAL_H = 5, 2, 6     # 2/24h (parecer do GPT) e intervalo de 6h, o mesmo do governor
PARKED = re.compile(r"\b(?:em espera|retomar (?:exclusivamente )?quando|pausad[oa]|standby|congelad[oa]|aguardar solicitacao)\b")
SKIP_COLS = {"id", "status", "due_at", "created_at", "updated_at", "completed_at", "hidden_at", "priority", "owner"}


def is_sensitive(t):
    """Sigilo em QUALQUER campo de texto da tarefa (title, description, waiting_*, next_action, context_summary, contact_tag, ...)."""
    return cc.is_confidential(*[v for k, v in t.items() if k not in SKIP_COLS and isinstance(v, str)])


def in_scope(t):
    """Elegível AGORA: aguardando_valmont, aberta, visível, não estacionada e não sigilosa."""
    if cc.norm(t.get("status")) != "aguardando_valmont" or t.get("completed_at") or t.get("hidden_at"):
        return False
    blob = cc.norm(" ".join(str(t.get(k) or "") for k in ("title", "waiting_for", "waiting_reason", "next_action", "context_summary")))
    return not PARKED.search(blob) and not is_sensitive(t)


def snapshot(tasks_db):
    c = cc._ro(tasks_db)
    c.row_factory = sqlite3.Row
    rows = [dict(r) for r in c.execute("select * from tasks where status='aguardando_valmont'")]
    c.close()
    return rows


def _overdue_days(t, now):
    d = cc.parse_iso(t.get("due_at"))
    return (now.astimezone(cc.TZ).date() - d.astimezone(cc.TZ).date()).days if d else -9999


_FULLNAME = re.compile(r"\bHerson Jean de Freitas Almeida(?:\s*\(Valmont\))?", re.I)
_KIDS = re.compile(r"\b(Jade|Maitê|Maite|Tetê|Gabriel|Brenda)(?:\s+(?:Costa|Freitas|Almeida|Monica|C(?=\b))){1,3}\b")


def _clip(text, n):
    """Corta em palavra inteira e termina com '…' (nunca no meio da palavra)."""
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(text) <= n:
        return text
    cut = text[:n].rsplit(" ", 1)[0].rstrip(" ,;:-(")
    return cut + "…"


def _short(text, n):
    """Só o essencial: sem nome completo do titular/filhos, sem refs internas (#NNNNNN), sem parênteses longos, primeira frase."""
    t = _FULLNAME.sub("você", str(text or ""))
    t = _KIDS.sub(lambda m: m.group(1), t)
    t = re.sub(r"\([^)]{25,}\)", "", t)
    t = re.sub(r"#\d{5,}", "", t)
    t = re.split(r"\.\s|;\s| - ", re.sub(r"\s+", " ", t).strip(), maxsplit=1)[0]
    t = re.sub(r",\s*você,\s*(?:pai|mãe) de [^,.]*", "", t)           # "a inclusão dele, você, pai de Jade e Maitê" -> "a inclusão dele"
    return _clip(t, n)


def _line(t, now):
    d = cc.parse_iso(t.get("due_at"))
    venc = f" (venc. {d.astimezone(cc.TZ):%d/%m})" if d else ""
    return f"#{t['id']} {_short(t.get('title'), 80)}{venc}\n   {_short(cc._action_text(t, 'valmont'), 110)}"


def build_digest(tasks, now):
    elig = [t for t in tasks if in_scope(t)]
    elig.sort(key=lambda t: (-_overdue_days(t, now), t["id"]))
    shown = elig[:MAX_ITEMS]
    text = "Pendências com você agora:\n\n" + "\n\n".join(_line(t, now) for t in shown) if shown else ""
    h = hashlib.sha256((",".join(str(t["id"]) for t in shown) + "\n" + text).encode()).hexdigest()[:16]
    return {"ids": [t["id"] for t in shown], "text": text, "hash": h, "elegiveis": len(elig),
            "excluidas_por_sigilo": sum(1 for t in tasks if cc.norm(t.get("status")) == "aguardando_valmont" and is_sensitive(t))}


# ---------------------------------------------------------------- estado das tentativas (única memória do piloto)
def _state(path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(path, timeout=30, isolation_level=None)
    c.execute("pragma busy_timeout=30000")
    c.execute("create table if not exists attempts(id integer primary key autoincrement, ts text, hash text, ids text, status text, verdict text)")
    return c


def reserve(path, digest, now):
    """BEGIN IMMEDIATE: uma única tentativa em curso; incerta/reservada trava; teto e intervalo. Devolve (id|None, motivo)."""
    c = _state(path)
    try:
        c.execute("begin immediate")
        if c.execute("select 1 from attempts where status in ('reserved','uncertain')").fetchone():
            c.execute("rollback"); return None, "tentativa anterior sem conciliação (reserved/uncertain): resolva com --reconcile"
        since = (now - timedelta(hours=24)).isoformat()
        n = c.execute("select count(*) from attempts where ts>=? and status in ('confirmed','manual_confirmed')", (since,)).fetchone()[0]
        last = c.execute("select ts from attempts where status in ('confirmed','manual_confirmed') order by id desc limit 1").fetchone()
        if n >= CAP_24H or (last and cc.parse_iso(last[0]) > now - timedelta(hours=MIN_INTERVAL_H)):
            c.execute("rollback"); return None, "teto 2/24h ou intervalo de 6h"
        cur = c.execute("insert into attempts(ts,hash,ids,status,verdict) values(?,?,?,?,?)",
                        (now.isoformat(), digest["hash"], json.dumps(digest["ids"]), "reserved", ""))
        c.execute("commit")
        return cur.lastrowid, "ok"
    finally:
        c.close()


def settle(path, aid, status, verdict=""):
    c = _state(path); c.execute("update attempts set status=?, verdict=? where id=?", (status, verdict[:40], aid)); c.close()


def reconcile(path, aid, resultado):
    c = _state(path)
    row = c.execute("select status from attempts where id=?", (aid,)).fetchone()
    if not row or row[0] not in ("reserved", "uncertain"):
        c.close(); return {"ok": False, "error": "tentativa inexistente ou já resolvida"}
    c.execute("update attempts set status=? where id=?", ("manual_confirmed" if resultado == "entregue" else "manual_not_delivered", aid)); c.close()
    return {"ok": True, "id": aid, "resultado": resultado}


def load_supervisor(path):
    spec = importlib.util.spec_from_file_location("isis_supervisor_pilot", path)
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m


def run(tasks_db, state=STATE, send=False, confirm=None, supervisor=SUPERVISOR, now=None, clock=None):
    now_arg = now
    now = now or cc.utcnow()
    dg = build_digest(snapshot(tasks_db), now)
    out = {"ok": True, "mode": "send" if send else "previa", "hash": dg["hash"], "ids": dg["ids"], "elegiveis": dg["elegiveis"],
           "excluidas_por_sigilo": dg["excluidas_por_sigilo"], "texto": dg["text"]}
    if not send:
        return out
    if os.environ.get("ISIS_PILOT_SEND") != "1" or not os.environ.get("ISIS_PILOT_TARGET"):
        return {"ok": False, "error": "envio exige ISIS_PILOT_SEND=1 e ISIS_PILOT_TARGET (destino do titular)"}
    if not dg["ids"]:
        return {"ok": False, "error": "nada elegível para enviar"}
    if confirm != dg["hash"]:
        return {"ok": False, "error": "prévia desatualizada ou sem --confirm: o resumo mudou; gere nova prévia e confirme o novo hash", "hash": dg["hash"]}
    sup = load_supervisor(supervisor)
    if not hasattr(sup, "_delivery_verdict") or not hasattr(sup, "discover_telegram_target"):
        return {"ok": False, "error": "supervisor sem o patch V2: envio recusado"}
    try:
        alvo = str(sup.discover_telegram_target())
    except Exception:
        alvo = ""
    if alvo != os.environ["ISIS_PILOT_TARGET"]:
        return {"ok": False, "error": "destino do supervisor difere do destino do titular configurado: envio recusado"}
    aid, why = reserve(state, dg, now)
    if aid is None:
        return {"ok": False, "error": why}
    # SALVAGUARDA 1 (auditoria final): revalidação IMEDIATA após a reserva e antes de chamar o sender. Mudou algo (estado, sigilo, hash, horário)?
    # Aborta sem enviar e sem substituir; a reserva vira 'aborted' (nada saiu: não trava nem conta no teto).
    t_now = clock() if clock else (now_arg or cc.utcnow())
    fresh_tasks = snapshot(tasks_db)
    fresh = build_digest(fresh_tasks, t_now)
    by_id = {t["id"]: t for t in fresh_tasks}
    if fresh["hash"] != dg["hash"] or not all(i in by_id and in_scope(by_id[i]) for i in dg["ids"]):
        settle(state, aid, "aborted", "ABORTED_NO_SEND")
        return {"ok": False, "status": "aborted", "attempt": aid, "hash": fresh["hash"],
                "error": "estado, sigilo ou resumo mudaram entre a confirmação e o envio: nada foi enviado; gere nova prévia"}
    # SALVAGUARDA 2: destino fixado. O supervisor resolveria o destino de novo dentro do envio; aqui ele passa a devolver o valor JÁ verificado.
    sup.discover_telegram_target = lambda _alvo=alvo: _alvo
    try:  # TENTATIVA ÚNICA: sem retry, sem fallback
        res = sup.send_telegram("ÍSIS | Resumo do piloto\n\n" + dg["text"])
        ok, target, details, delivered = sup._normalize_send_result(res)
    except BaseException as e:  # noqa: BLE001  exceção/timeout: pode ter saído -> incerto
        settle(state, aid, "uncertain", "EXCEPTION")
        return {**out, "ok": False, "attempt": aid, "status": "uncertain", "error": f"retorno incerto ({type(e).__name__}); novos envios travados até --reconcile"}
    d = str(details).lstrip()
    if isinstance(res, dict) and res.get("suppressed"):
        settle(state, aid, "suppressed", "SUPPRESSED")      # governor recusou ANTES de enviar: nada saiu
        return {**out, "ok": False, "attempt": aid, "status": "suppressed", "motivo": str(res.get("reason") or "")[:60]}
    if ok and delivered and d.startswith("CONFIRMED") and str(target) == alvo:
        settle(state, aid, "confirmed", "CONFIRMED")
        return {**out, "attempt": aid, "status": "confirmed"}
    settle(state, aid, "uncertain", d.split(" ", 1)[0] or "UNKNOWN")
    return {**out, "ok": False, "attempt": aid, "status": "uncertain",
            "error": "entrega NÃO confirmada: novos envios travados; verifique o Telegram e rode --reconcile (sem reenvio automático)"}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--tasks-db", default=cc.TASKS_DB); ap.add_argument("--state", default=STATE); ap.add_argument("--supervisor", default=SUPERVISOR)
    ap.add_argument("--send", action="store_true"); ap.add_argument("--confirm")
    ap.add_argument("--reconcile", type=int); ap.add_argument("--resultado", choices=["entregue", "nao-entregue"])
    a = ap.parse_args(argv)
    if a.reconcile:
        r = reconcile(a.state, a.reconcile, a.resultado) if a.resultado else {"ok": False, "error": "informe --resultado entregue|nao-entregue"}
    else:
        r = run(a.tasks_db, a.state, a.send, a.confirm, a.supervisor)
    print(json.dumps(r, ensure_ascii=False, indent=1, default=str))
    return 0 if r.get("ok") else 2


if __name__ == "__main__":
    sys.exit(main())
