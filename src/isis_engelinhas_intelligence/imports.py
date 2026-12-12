"""Importação AUTORIZADA de extratos bancários (OFX/CSV) e exportações de títulos do Omie (CSV/XLSX)
para o razão do motor (ledger_entry), e conciliação dos componentes das operações.

- Só aceita arquivos dentro de state/isis_engelinhas_intelligence/imports/ (o Valmont coloca lá).
- Nunca acessa banco, Omie ou rede: lê o arquivo local, uma vez, deduplicado por SHA-256.
- Valores em centavos (Decimal), conta mascarada, linha deduplicada por hash.
- Conhecimento temporal: a entrada só vale para cortes >= momento da importação.
"""
import csv
import hashlib
import io
import json
import os
import re
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

from . import config, db, textnorm as tn

VERSION = "imports-1.1.0"
KINDS = ("extrato_ofx", "extrato_csv", "omie_titulos_csv", "omie_titulos_xlsx")


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 16), b""):
            h.update(b)
    return h.hexdigest()


def _money(s):
    s = (s or "").strip().replace("R$", "").replace(" ", "")
    if not s:
        return None
    neg = s.startswith("-") or s.endswith("-") or (s.startswith("(") and s.endswith(")"))
    s = s.strip("-()")
    if re.fullmatch(r"\d{1,3}(\.\d{3})*,\d{2}|\d+,\d{2}", s):
        s = s.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(,\d{3})*\.\d{2}|\d+\.\d{1,2}|\d+", s):
        s = s.replace(",", "")
    else:
        return None
    try:
        v = int((Decimal(s) * 100).quantize(Decimal("1")))
    except InvalidOperation:
        return None
    return -v if neg else v


def _date(s):
    s = (s or "").strip()
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%Y%m%d", "%d/%m/%y"):
        try:
            return datetime.strptime(s[:10] if fmt != "%Y%m%d" else s[:8], fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _norm_cols(row):
    return {tn.norm(k or "").strip(): (v if v is not None else "") for k, v in row.items()}


def _pick(row, *names):
    for n in names:
        for k, v in row.items():
            if k == n or k.startswith(n):
                return str(v)
    return ""


def parse_ofx(text):
    acct = re.search(r"<ACCTID>([^<\r\n]+)", text)
    out = []
    for blk in re.findall(r"<STMTTRN>(.*?)</STMTTRN>", text, flags=re.S | re.I):
        g = lambda t: (re.search(rf"<{t}>([^<\r\n]+)", blk, flags=re.I) or [None, ""])[1].strip()
        out.append({"entry_date": _date(g("DTPOSTED")), "amount_minor": _money(g("TRNAMT")), "description": (g("MEMO") or g("NAME"))[:200],
                    "counterparty": g("NAME")[:120], "external_id": g("FITID"), "document_ref": g("CHECKNUM") or None, "status": "lancado_banco"})
    return out, tn.mask_account(acct.group(1)) if acct else None


def parse_extrato_csv(text):
    rd = csv.DictReader(io.StringIO(text), dialect=csv.Sniffer().sniff(text[:2048], delimiters=";,\t"))
    out = []
    for raw in rd:
        r = _norm_cols(raw)
        v = _money(_pick(r, "valor"))
        if v is None:
            deb, cre = _money(_pick(r, "debito", "saida")), _money(_pick(r, "credito", "entrada"))
            v = (cre or 0) - abs(deb or 0) if (deb or cre) else None
        if v is None:
            continue
        out.append({"entry_date": _date(_pick(r, "data")), "amount_minor": v, "description": _pick(r, "descricao", "historico", "lancamento")[:200],
                    "counterparty": _pick(r, "favorecido", "contraparte", "nome")[:120], "external_id": _pick(r, "documento", "id") or None,
                    "document_ref": _pick(r, "documento") or None, "status": "lancado_banco"})
    return out, None


def _omie_rows(rows):
    out = []
    for r in rows:
        v = _money(_pick(r, "valor da conta", "valor"))
        if v is None:
            continue
        st = tn.norm(_pick(r, "situacao", "status"))
        out.append({"entry_date": _date(_pick(r, "previsao", "vencimento")), "amount_minor": abs(v),
                    "description": (_pick(r, "categoria") + " | " + _pick(r, "conta corrente"))[:200],
                    "counterparty": _pick(r, "fornecedor", "cliente", "nome fantasia", "razao social")[:120],
                    "external_id": _pick(r, "codigo", "id") or None, "document_ref": _pick(r, "nota fiscal", "documento", "nf") or None,
                    "status": "baixado" if re.search(r"pag|baix|liquid|recebid", st) else "aberto"})
    return out


def parse_omie_csv(text):
    rd = csv.DictReader(io.StringIO(text), dialect=csv.Sniffer().sniff(text[:2048], delimiters=";,\t"))
    return _omie_rows([_norm_cols(r) for r in rd]), None


def parse_omie_xlsx(path):
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb.worksheets[0]
    it = ws.iter_rows(values_only=True)
    header = [tn.norm(str(h or "")) for h in next(it)]
    rows = []
    for vals in it:
        r = {header[i]: ("" if v is None else (f"{v:.2f}" if isinstance(v, float) else v.strftime("%d/%m/%Y") if hasattr(v, "strftime") else str(v)))
             for i, v in enumerate(vals) if i < len(header)}
        rows.append(r)
    return _omie_rows(rows), None


def importar(c, scope, path, kind):
    if kind not in KINDS:
        raise ValueError(f"tipo não suportado: {kind}")
    rp = os.path.realpath(path)
    if not rp.startswith(os.path.realpath(config.IMPORTS_DIR) + os.sep):
        raise PermissionError("arquivo fora da pasta autorizada de importações")
    sha = _sha(rp)
    if c.execute("SELECT 1 FROM import_file WHERE sha256=?", (sha,)).fetchone():
        return {"status": "ja_importado", "sha256": sha}
    if kind == "omie_titulos_xlsx":
        rows, acct = parse_omie_xlsx(rp)
    else:
        with open(rp, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        rows, acct = {"extrato_ofx": parse_ofx, "extrato_csv": parse_extrato_csv, "omie_titulos_csv": parse_omie_csv}[kind](text)
    now = db.now_utc()
    dates = sorted(r["entry_date"] for r in rows if r["entry_date"])
    cur = c.execute("""INSERT INTO import_file(scope, kind, path, sha256, account_masked, period_start, period_end, rows, status, detail_json, imported_utc)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?)""", (scope, kind, os.path.basename(rp), sha, acct, dates[0] if dates else None,
                                                         dates[-1] if dates else None, len(rows), "importado",
                                                         json.dumps({"versao": VERSION}), now))
    iid = cur.lastrowid
    n = 0
    for r in rows:
        rh = hashlib.sha1(json.dumps(r, sort_keys=True, default=str).encode()).hexdigest()
        n += c.execute("""INSERT OR IGNORE INTO ledger_entry(import_id, source_kind, entry_date, amount_minor, currency, description, counterparty,
                          document_ref, external_id, account_masked, status, row_hash) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                       (iid, "omie" if kind.startswith("omie") else "extrato", r["entry_date"], r["amount_minor"], "BRL",
                        tn.mask_bank_data(r["description"]), r["counterparty"], r["document_ref"], r["external_id"], acct, r["status"], rh)).rowcount
    c.commit()
    return {"status": "importado", "import_id": iid, "linhas": n, "sha256": sha}


def _close(d1, d2, days):
    try:
        return abs((date.fromisoformat(d1) - date.fromisoformat(d2)).days) <= days
    except (TypeError, ValueError):
        return False


def reconcile_ops(c, scope, ops, cutoff=None):
    """Anota componentes com conciliação contra o razão importado (somente entradas importadas até o corte)."""
    cut = cutoff or "9999"
    entries = [dict(r) for r in c.execute("""SELECT le.*, f.imported_utc FROM ledger_entry le JOIN import_file f ON f.id=le.import_id
                                             WHERE f.scope=? AND f.imported_utc<=?""", (scope, cut))]
    if not entries:
        return {"entradas": 0, "conciliados": 0}
    used = set()
    nconc = 0
    for op in ops:
        for cp in op.get("componentes", []):
            if cp["moeda"] != "BRL":
                continue
            d = (cp.get("datas") or {})
            ref_date = d.get("transferencia") or d.get("previsao_pagamento") or d.get("vencimento")
            for e in entries:
                if e["id"] in used:
                    continue
                if e["source_kind"] == "extrato" and e["amount_minor"] == -cp["valor_minor"] and (ref_date is None or _close(e["entry_date"], ref_date, 3)):
                    cp["situacao"]["conciliado"] = True
                    cp["situacao"]["transferencia_comprovada"] = True
                    cp.setdefault("conciliacao", []).append({"fonte": "extrato_importado", "ledger_id": e["id"], "data": e["entry_date"]})
                    used.add(e["id"])
                    nconc += 1
                    break
                if e["source_kind"] == "omie" and e["amount_minor"] == cp["valor_minor"] and cp["papel"] == "titulo_erp":
                    cp["situacao"]["lancado"] = True
                    if e["status"] == "baixado":
                        cp["situacao"]["baixado"] = True
                    cp.setdefault("conciliacao", []).append({"fonte": "omie_importado", "ledger_id": e["id"], "status": e["status"]})
                    used.add(e["id"])
                    break
        comps = op.get("componentes", [])
        op["dimensoes"]["conciliado"] = any(cp["situacao"].get("conciliado") for cp in comps)
        op["dimensoes"]["integralmente_conciliada"] = bool(comps) and all(
            cp["situacao"].get("conciliado") or cp["papel"] in ("titulo_erp", "obrigacao_fornecedor_moeda_estrangeira") for cp in comps) and \
            not any(a["materialidade"] in ("critico", "acao_necessaria") for a in op.get("achados", []))
        if op["dimensoes"]["conciliado"]:
            op["lacunas"] = [g for g in op.get("lacunas", []) if g.get("tipo") != "conciliacao_nao_verificada"] + \
                ([] if op["dimensoes"]["integralmente_conciliada"] else [{"tipo": "conciliacao_parcial", "motivo": "parte dos componentes sem par no razão importado"}])
    return {"entradas": len(entries), "conciliados": nconc}
