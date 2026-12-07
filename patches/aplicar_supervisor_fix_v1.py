#!/usr/bin/env python3
"""Patch ancorado do Supervisor Anti-Limbo (tarefa #2449, Commitment Control V1.0).

Corrige, sem mudar cadência, timers nem canais:
  1. retorno incompatível do governor: send_telegram devolve dict na supressão e tupla no envio; o chamador
     desempacotava tripla (dict de 3 chaves virava success='success' e a supressão contava como alerta enviado);
  2. alert_count/next_alert_at eram atualizados para TODOS os itens elegíveis, embora o digest mostre só 12:
     agora só o que foi exibido E entregue é marcado (o resto continua devido);
  3. o governor gravava a linha 'delivered' (suppressed=0) mesmo quando o envio FALHAVA: isso consumia o teto
     de 4/24h e o intervalo de 6h. Falha agora é registrada como 'send_failed' (suppressed=1);
  4. caminho do banco do governor sobrescrevível por ISIS_GOVERNOR_DB (permite teste isolado).
NÃO ativa o timer, NÃO envia nada e NÃO reinicia serviço.

Uso: aplicar_supervisor_fix_v1.py (--check | --apply | --rollback) --target ARQ [--backup-dir DIR]
Cada âncora precisa ocorrer exatamente 1 vez; se alguma não casar, nada é alterado.
"""
import argparse, hashlib, py_compile, shutil, sys, tempfile
from pathlib import Path

HELPER = '''
DIGEST_LIMIT=12  # deve coincidir com o limite de itens de render_digest

def _normalize_send_result(res):
    """Unifica o retorno de send_telegram: tupla (ok,target,details) no envio real, dict na supressão do governor.
    Devolve (success, target, details, delivered). Supressão e falha NUNCA contam como entrega."""
    if isinstance(res,dict):
        ok=bool(res.get("success")); sup=bool(res.get("suppressed"))
        return ok, str(res.get("target") or "-"), str(res.get("reason") or res.get("details") or ""), (ok and not sup)
    if isinstance(res,(tuple,list)) and len(res)==3:
        ok,target,details=res
        return bool(ok), str(target), str(details), bool(ok)
    return False, "-", repr(res)[:200], False

def run(notify=True,force=False):'''

EDITS = [
    ("def run(notify=True,force=False):", HELPER.lstrip("\n").replace("\ndef run(notify=True,force=False):", "def run(notify=True,force=False):")),
    ('''            success,target,details=send_telegram(text)
            notify_result={"success":success,"target":target,"details":details}
            if success:
                sent=1
                for item in alert_items:
                    tid=item["task"]["id"]''',
     '''            success,target,details,delivered=_normalize_send_result(send_telegram(text))
            notify_result={"success":success,"delivered":delivered,"target":target,"details":details}
            shown_ids={it["task"]["id"] for it in sorted(alert_items,key=lambda x:(-x["severity"],x["task"]["id"]))[:DIGEST_LIMIT]}
            if success and delivered:
                sent=1
                for item in alert_items:
                    if item["task"]["id"] not in shown_ids:
                        continue  # não coube no digest: continua devido, não conta como alertado
                    tid=item["task"]["id"]'''),
    ('''        ok,target,details=send_telegram("ÍSIS CONTROL - teste do Supervisor Anti-Limbo concluído com sucesso.\\n")
        print(json.dumps({"ok":ok,"target":target,"details":details},ensure_ascii=False,indent=2))''',
     '''        ok,target,details,delivered=_normalize_send_result(send_telegram("ÍSIS CONTROL - teste do Supervisor Anti-Limbo concluído com sucesso.\\n"))
        print(json.dumps({"ok":ok,"delivered":delivered,"target":target,"details":details},ensure_ascii=False,indent=2))'''),
    ('''    db = Path("/root/.openclaw/workspace/state/isis_notification_governor/governor.sqlite3")''',
     '''    db = Path(os.environ.get("ISIS_GOVERNOR_DB","/root/.openclaw/workspace/state/isis_notification_governor/governor.sqlite3"))'''),
    ('''    result = _isis_send_telegram_raw(text)
    con.execute("insert into anti_limbo_delivery(sent_at,fingerprint,suppressed,reason,preview) values(?,?,?,?,?)",
                (now.isoformat(), fp, 0, "delivered", str(text)[:300]))''',
     '''    result = _isis_send_telegram_raw(text)
    _sent_ok = bool(result[0]) if isinstance(result,(tuple,list)) and result else False
    con.execute("insert into anti_limbo_delivery(sent_at,fingerprint,suppressed,reason,preview) values(?,?,?,?,?)",
                (now.isoformat(), fp, 0 if _sent_ok else 1, "delivered" if _sent_ok else "send_failed", str(text)[:300]))'''),
]

MARK = "_normalize_send_result"


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def transform(src: str) -> str:
    if MARK in src:
        raise SystemExit("já aplicado (marca encontrada); nada a fazer")
    for i, (old, new) in enumerate(EDITS, 1):
        n = src.count(old)
        if n != 1:
            raise SystemExit(f"âncora {i} ocorre {n}x (esperado 1): arquivo mudou; NADA alterado")
        src = src.replace(old, new)
    return src


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--check", action="store_true"); g.add_argument("--apply", action="store_true"); g.add_argument("--rollback", action="store_true")
    ap.add_argument("--target", required=True)
    ap.add_argument("--backup-dir", default="/root/.openclaw/_backups_seguros/commitment-control-20261207")
    a = ap.parse_args()
    target = Path(a.target)
    bdir = Path(a.backup_dir); bak = bdir / (target.name + ".orig")
    if a.rollback:
        shutil.copy2(bak, target)
        print(f"rollback: {target} restaurado de {bak} sha={sha(target)}")
        return 0
    new = transform(target.read_text(encoding="utf-8"))
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8", dir=target.parent) as t:
        t.write(new)
    py_compile.compile(t.name, doraise=True)
    if a.check:
        print(f"ok: 5 âncoras casam e o resultado compila (antes sha={sha(target)})")
        return 0
    bdir.mkdir(parents=True, exist_ok=True)
    if not bak.exists():
        shutil.copy2(target, bak)
    before = sha(target)
    mode = target.stat().st_mode
    Path(t.name).replace(target); target.chmod(mode & 0o7777)
    print(f"aplicado: {target}\n  backup={bak}\n  sha antes={before}\n  sha depois={sha(target)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
