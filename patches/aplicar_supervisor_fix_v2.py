#!/usr/bin/env python3
"""Patch ancorado V2 do Supervisor Anti-Limbo (tarefa #2449, resposta à auditoria GPT de 06/12/2026). Aplica SOBRE o patch V1.

  1. render_digest mascara tarefa privada (título, atenção, próxima ação e contatos);
  2. silêncio (22h-7h BRT) vale no despacho: o digest não sai e nada é marcado como alertado;
  3. veredito de entrega: o envio usa --json; só 'CONFIRMED' (JSON com ok/messageId) marca alertado; rc=0 sem JSON/messageId, com ok=false ou status pendente = 'UNCONFIRMED'
     (conta no teto do governor, mas a tarefa continua devida);
  4. V2.3: grava o retorno bruto do openclaw (openclaw_receipts.log, 0600) para calibrar o critério de recibo;
  5. governor sem corrida no pragma de journal e com RESERVA atômica: BEGIN IMMEDIATE + linha 'reserved' (conta no teto) antes do envio e atualização depois,
     eliminando a corrida check -> send -> record.
NÃO ativa timer, NÃO envia nada, NÃO reinicia serviço.
Uso: aplicar_supervisor_fix_v2.py (--check | --apply | --rollback) --target ARQ [--backup-dir DIR]
"""
import argparse, hashlib, py_compile, shutil, sys, tempfile
from pathlib import Path

HELPERS = '''
import re as _re_v2
_PRIV_RE=_re_v2.compile(r"exclusivamente\\s+privad|assunto\\s+privad|\\bprivad[oa]\\b|confidenc|sigil|segredo|n[aã]o\\s+(?:comunicar|contar|divulgar|compartilhar|mencionar)|s[oó]\\s+entre\\s+n[oó]s",_re_v2.I)

def _is_private(t):
    blob=" ".join(str(t.get(k) or "") for k in ("title","description","waiting_for","waiting_reason","next_action"))
    return bool(_PRIV_RE.search(blob))

def _in_quiet_hours(now):
    from zoneinfo import ZoneInfo
    h=now.astimezone(ZoneInfo("America/Sao_Paulo")).hour
    return h>=22 or h<7

def _delivery_verdict(rc,out,target=None):
    """CONFIRMED só com rc=0, JSON OBJETO (formato real do openclaw: dryRun=false, action=send, payload.ok, messageId válido e igual nos DOIS níveis, chatId explícito == destino, nenhum indicador de falha/pendência em nenhum nível) ou, no formato genérico, ok/success explicitamente true (nenhum falso), status EXPLÍCITO reconhecido (sent/delivered), messageId válido
    (texto não vazio ou inteiro positivo; booleano NÃO vale), sem error e sem destino divergente. Qualquer dúvida = UNCONFIRMED; rc!=0 = FAILED."""
    if rc!=0: return "FAILED"
    try:
        j=json.loads(out.strip().splitlines()[-1] if out.strip() else "")
    except Exception:
        try: j=json.loads(out)
        except Exception: return "UNCONFIRMED"
    if not isinstance(j,dict): return "UNCONFIRMED"
    pl=j.get("payload") if isinstance(j.get("payload"),dict) else None
    if pl is not None:  # V2.5: formato REAL do openclaw (capturado em 06/12/2026): {action:send,dryRun:false,handledBy,messageId,payload:{ok,messageId,chatId,receipt}}
        def _mid(v):
            if isinstance(v,bool): return False
            if isinstance(v,int): return v>0
            return isinstance(v,str) and v.strip() not in ("","0","None","null","true","false")
        def _bad(x):  # qualquer indicador de falha/pendência, em qualquer nível, derruba a confirmação
            if not isinstance(x,dict): return False
            if any(k in x and x[k] is not True for k in ("ok","success")): return True
            if "status" in x and str(x["status"]).strip().lower() not in ("sent","delivered"): return True
            if x.get("error") or x.get("errors"): return True
            if any(x.get(k) for k in ("failed","pending","queued","retry","retrying")): return True
            if any(k in x and x[k] is False for k in ("delivered","sent")): return True
            return False
        rc_=pl.get("receipt") if isinstance(pl.get("receipt"),dict) else {}
        cid=pl.get("chatId")
        good=(j.get("dryRun") is False and j.get("action")=="send" and pl.get("ok") is True
              and not any(_bad(x) for x in (j,pl,rc_))
              and _mid(j.get("messageId")) and _mid(pl.get("messageId")) and str(j.get("messageId")).strip()==str(pl.get("messageId")).strip()
              and target is not None and cid is not None and str(cid).strip()==str(target).strip())
        return "CONFIRMED" if good else "UNCONFIRMED"
    box=j.get("result") if isinstance(j.get("result"),dict) else j
    objs=[j] if box is j else [j,box]
    flags=[x.get(k) for x in objs for k in ("ok","success") if k in x]
    if not flags or any(f is not True for f in flags): return "UNCONFIRMED"
    sts=[str(x.get("status")).strip().lower() for x in objs if "status" in x]
    if not sts or any(v not in ("sent","delivered") for v in sts): return "UNCONFIRMED"
    for x in objs:
        if x.get("error") or x.get("errors"): return "UNCONFIRMED"
        if target is not None:
            for k in ("target","chatId","chat_id","to","recipient"):
                if k in x and str(x[k]).strip()!=str(target).strip(): return "UNCONFIRMED"
    mid=box.get("messageId", box.get("message_id", j.get("messageId", j.get("message_id"))))
    if isinstance(mid,bool): return "UNCONFIRMED"
    if isinstance(mid,int): return "CONFIRMED" if mid>0 else "UNCONFIRMED"
    return "CONFIRMED" if (isinstance(mid,str) and mid.strip() not in ("","0","None","null","true","false")) else "UNCONFIRMED"

def _log_receipt(rc,out,err,target):
    """V2.3: guarda o retorno BRUTO do openclaw (arquivo local 0600) para calibrar o critério de recibo com o formato real. Nunca falha o envio."""
    try:
        import os, time
        d=str(SUP_DIR); os.makedirs(d,exist_ok=True)
        fd=os.open(os.path.join(d,"openclaw_receipts.log"),os.O_WRONLY|os.O_APPEND|os.O_CREAT,0o600)
        with os.fdopen(fd,"a") as f:
            f.write(json.dumps({"ts":time.strftime("%Y-%m-%dT%H:%M:%S%z"),"rc":rc,"target":str(target),"stdout":(out or "")[-3000:],"stderr":(err or "")[-1000:]},ensure_ascii=False)+"\\n")
    except Exception:
        pass

def render_digest(items):'''

EDITS = [
    ("\ndef render_digest(items):", HELPERS),
    ('''    con.execute("pragma journal_mode=WAL")
    con.execute("pragma busy_timeout=30000")''',
     '''    con.execute("pragma busy_timeout=30000")
    try:  # V2: trocar o modo do journal com outro processo conectado pode dar 'database is locked'; já estando em WAL, não troca
        if str(con.execute("pragma journal_mode").fetchone()[0]).lower()!="wal":
            con.execute("pragma journal_mode=WAL")
    except sqlite3.OperationalError:
        pass'''),
    ('''        t=it["task"]
        sev=it["severity"]
        lines.append(f"{icons.get(sev,'•')} <b>#{t['id']} - {str(t.get('title') or '')[:120]}</b>")''',
     '''        t=it["task"]
        sev=it["severity"]
        if _is_private(t):
            lines.append(f"{icons.get(sev,'•')} <b>#{t['id']} - Tarefa privada (ver no Ísis Control)</b>")
            lines.append(""); lines.append("━━━━━━━━━━━━━━"); lines.append("")
            continue
        lines.append(f"{icons.get(sev,'•')} <b>#{t['id']} - {str(t.get('title') or '')[:120]}</b>")'''),
    ('''    cmd=[OC,"message","send","--channel","telegram","--target",target,"--message",text]
    try:
        r=subprocess.run(cmd,capture_output=True,text=True,timeout=45)
        return r.returncode==0, target, (r.stdout+r.stderr)[-2000:]''',
     '''    cmd=[OC,"message","send","--channel","telegram","--target",target,"--message",text,"--json"]
    try:
        r=subprocess.run(cmd,capture_output=True,text=True,timeout=45)
        _log_receipt(r.returncode,r.stdout,r.stderr,target)
        verdict=_delivery_verdict(r.returncode,r.stdout or "",target)
        return r.returncode==0, target, (verdict+" "+(r.stdout+r.stderr))[-2000:]'''),
    ('''        ok,target,details=res
        return bool(ok), str(target), str(details), bool(ok)''',
     '''        ok,target,details=res
        return bool(ok), str(target), str(details), bool(ok) and str(details).lstrip().startswith("CONFIRMED")'''),
    ('''        sent=0; notify_result=None
        if alert_items and notify:
            text=render_digest(alert_items)''',
     '''        sent=0; notify_result=None
        if alert_items and notify and _in_quiet_hours(started):  # silêncio vale no despacho; --force NÃO fura
            notify_result={"success":False,"delivered":False,"target":"-","details":"horario_de_silencio"}
        elif alert_items and notify:
            text=render_digest(alert_items)'''),
    ('''    day_ago = (now - timedelta(hours=24)).isoformat()
    eight_ago''',
     '''    con.execute("begin immediate")  # V2: serializa check -> reserva; dois envios concorrentes nunca passam juntos
    day_ago = (now - timedelta(hours=24)).isoformat()
    eight_ago'''),
    ('''    result = _isis_send_telegram_raw(text)
    _sent_ok = bool(result[0]) if isinstance(result,(tuple,list)) and result else False
    con.execute("insert into anti_limbo_delivery(sent_at,fingerprint,suppressed,reason,preview) values(?,?,?,?,?)",
                (now.isoformat(), fp, 0 if _sent_ok else 1, "delivered" if _sent_ok else "send_failed", str(text)[:300]))
    con.commit(); con.close()
    return result''',
     '''    rid = con.execute("insert into anti_limbo_delivery(sent_at,fingerprint,suppressed,reason,preview) values(?,?,?,?,?)",
                      (now.isoformat(), fp, 0, "reserved", str(text)[:300])).lastrowid
    con.commit()  # reserva visível (e contada no teto/intervalo) ANTES do envio; reserva órfã por queda conta como enviada (fail-closed)
    try:
        result = _isis_send_telegram_raw(text)
    except Exception as _e:
        result = (False, "-", repr(_e))
    _sent_ok = bool(result[0]) if isinstance(result,(tuple,list)) and result else False
    _det = str(result[2]).lstrip() if isinstance(result,(tuple,list)) and len(result)>2 else ""
    _reason = "delivered" if (_sent_ok and _det.startswith("CONFIRMED")) else ("unconfirmed" if _sent_ok else "send_failed")  # V2.1: UNCONFIRMED nunca vira delivered (conta no teto)
    con.execute("update anti_limbo_delivery set suppressed=?, reason=? where id=?",
                (0 if _sent_ok else 1, _reason, rid))
    con.commit(); con.close()
    return result'''),
]
MARK = "_delivery_verdict"
REQ = "_normalize_send_result"


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def transform(src):
    if MARK in src:
        raise SystemExit("V2 já aplicado; nada a fazer")
    if REQ not in src:
        raise SystemExit("patch V1 ausente: aplique primeiro aplicar_supervisor_fix_v1.py")
    for i, (old, new) in enumerate(EDITS, 1):
        n = src.count(old)
        if n != 1:
            raise SystemExit(f"âncora {i} ocorre {n}x (esperado 1): NADA alterado")
        src = src.replace(old, new)
    return src


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--check", action="store_true"); g.add_argument("--apply", action="store_true"); g.add_argument("--rollback", action="store_true")
    ap.add_argument("--target", required=True)
    ap.add_argument("--backup-dir", default="/root/.openclaw/_backups_seguros/commitment-control-20261207")
    a = ap.parse_args()
    target = Path(a.target); bdir = Path(a.backup_dir); bak = bdir / (target.name + ".pre-v2")
    if a.rollback:
        shutil.copy2(bak, target); print(f"rollback: {target} restaurado de {bak} sha={sha(target)}"); return 0
    new = transform(target.read_text(encoding="utf-8"))
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8", dir=target.parent) as t:
        t.write(new)
    py_compile.compile(t.name, doraise=True)
    if a.check:
        Path(t.name).unlink(); print(f"ok: {len(EDITS)} âncoras casam e o resultado compila (antes sha={sha(target)})"); return 0
    bdir.mkdir(parents=True, exist_ok=True)
    if not bak.exists():
        shutil.copy2(target, bak)
    before = sha(target); mode = target.stat().st_mode
    Path(t.name).replace(target); target.chmod(mode & 0o7777)
    print(f"aplicado: {target}\n  backup={bak}\n  sha antes={before}\n  sha depois={sha(target)}"); return 0


if __name__ == "__main__":
    sys.exit(main())
