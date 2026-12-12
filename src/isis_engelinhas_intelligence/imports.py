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

VERSION = "imports-1.1.1"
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


def importar(c, scope, path, kind, conta=None):
    """conta: número da conta declarado pelo Valmont (obrigatório p/ CSV de extrato, que não traz conta). Só a máscara é guardada."""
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
    if conta:
        declared = tn.mask_account(conta)
        if acct and acct != declared:
            raise ValueError("conta declarada difere da conta do arquivo")
        acct = declared
    autorizadas = set(config.load().get("conciliacao", {}).get("contas_autorizadas", {}).get(scope) or [])
    st_imp = "importado" if kind.startswith("omie") else ("importado_sem_conta" if not acct else
                                                          "importado" if acct in autorizadas else "importado_conta_nao_autorizada")
    now = db.now_utc()
    dates = sorted(r["entry_date"] for r in rows if r["entry_date"])
    cur = c.execute("""INSERT INTO import_file(scope, kind, path, sha256, account_masked, period_start, period_end, rows, status, detail_json, imported_utc)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?)""", (scope, kind, os.path.basename(rp), sha, acct, dates[0] if dates else None,
                                                         dates[-1] if dates else None, len(rows), st_imp,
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
    return {"status": st_imp, "import_id": iid, "linhas": n, "sha256": sha, "conta": acct,
            "observacao": None if st_imp == "importado" else "linhas guardadas para auditoria, mas não conciliam (conta ausente ou não autorizada)"}


def _days(d1, d2):
    try:
        return (date.fromisoformat(d1) - date.fromisoformat(d2)).days
    except (TypeError, ValueError):
        return None


# Palavras de memorando bancário que não identificam contraparte
GENERIC_MEMO = {"pix", "ted", "doc", "enviado", "enviada", "recebido", "recebida", "pagamento", "pagto", "pgto", "transf", "transferencia",
                "boleto", "titulo", "tit", "compe", "deb", "debito", "cred", "credito", "autorizado", "agendado", "conta", "ltda",
                "eireli", "para", "intern", "banking", "sicredi", "sispag", "fornecedor", "fornecedores", "liquidacao", "cobranca",
                "tarifa", "tar", "mesma", "titularidade", "outra", "outro", "banco", "bco", "agencia", "ag", "doc", "cpf", "cnpj",
                "chave", "qrcode", "qr", "code", "dinamico", "estatico", "das", "dos", "com"}
NO_BANK_ROLES = {"titulo_erp", "obrigacao_fornecedor_moeda_estrangeira"}


def _tokens(s):
    return {t for t in re.findall(r"[a-z0-9]{3,}", tn.norm(s or "")) if t not in GENERIC_MEMO}


def _alpha(tok):
    return {t for t in tok if t.isalpha()}


def _alnum(s):
    return re.sub(r"[^a-z0-9]", "", tn.norm(s or ""))


def _party_match(cp, text):
    """Confronta a contraparte do componente com o texto do razão. Retorna (match, conflito, motivo).
    match: CNPJ do componente presente no texto, ou todos os tokens significativos de um nome do componente presentes.
    conflito: o razão traz nome próprio (tokens alfabéticos significativos), o componente tem contraparte conhecida
    e NÃO há nenhum token em comum nem CNPJ: é outra contraparte. Sobreposição parcial não é match nem conflito."""
    dig = re.sub(r"\D", "", text or "")
    for cn in cp.get("cnpjs_contraparte") or []:
        if cn and cn in dig:
            return True, False, f"CNPJ {tn.fmt_cnpj(cn)}"
    ttok = _alpha(_tokens(text))
    keys = [_alpha(_tokens(k)) for k in (cp.get("favorecido_chaves") or [])]
    keys = [k for k in keys if k]
    for raw, kt in zip(cp.get("favorecido_chaves") or [], keys):
        if kt <= ttok and sum(len(t) for t in kt) >= 4:
            return True, False, f"nome '{raw}'"
    known = bool(keys or cp.get("cnpjs_contraparte"))
    overlap = any(kt & ttok for kt in keys)
    conflict = bool(known and ttok and sum(len(t) for t in ttok) >= 4 and not overlap)
    return False, conflict, ("contraparte do razão difere da contraparte do componente" if conflict else "")


def _ref_hit(cp, e):
    """Referência documental do componente (e2e Pix, autenticação, controle, linha digitável, NF) presente no razão."""
    hay = _alnum(" ".join(str(x or "") for x in (e.get("document_ref"), e.get("external_id"), e.get("description"))))
    for v in cp.get("referencias") or []:
        if "=" not in v:
            continue
        val = _alnum(v.split("=", 1)[1])
        if len(val) >= 6 and val in hay:
            return v.split("=", 1)[0]
    return None


def _origin_accounts(cp):
    return {v.split("=", 1)[1] for v in (cp.get("contas_mascaradas") or []) if v.startswith("conta_origem=")}


def _bank_pair(e, cp, op, conf, scope):
    """Avalia (linha de extrato, componente). Retorna {'veto': motivo} ou {'veto': None, 'ok': [...], 'falta': [...]}."""
    if cp["papel"] in NO_BANK_ROLES or cp["moeda"] != "BRL":
        return {"veto": "tipo", "silencioso": True}
    sign = 1 if op.get("natureza") == "antecipacao_recebiveis" else -1
    if abs(e["amount_minor"]) != cp["valor_minor"]:
        return {"veto": "valor", "silencioso": True}
    if e["amount_minor"] != sign * cp["valor_minor"]:
        return {"veto": "sentido do lançamento (débito/crédito) incompatível com a natureza da operação"}
    autorizadas = set(conf.get("contas_autorizadas", {}).get(scope) or [])
    if not e.get("account_masked") or e["account_masked"] not in autorizadas:
        return {"veto": "conta do extrato não autorizada para a empresa (segregação)"}
    orig = _origin_accounts(cp)
    if orig and e["account_masked"] not in orig:
        return {"veto": "conta de origem do comprovante difere da conta do extrato"}
    ok, falta = ["valor e sentido", "conta autorizada da empresa" + (" = conta de origem do comprovante" if orig else "")], []
    d = cp.get("datas") or {}
    exec_d = d.get("transferencia") or d.get("pagamento")
    due_d = d.get("previsao_pagamento") or d.get("vencimento")
    if exec_d:
        dd = _days(e["entry_date"], exec_d)
        lo, hi = conf.get("janela_execucao_dias", [1, 3])
        if dd is None or not (-lo <= dd <= hi):
            return {"veto": f"data do extrato fora da janela da data do comprovante ({exec_d})"}
        ok.append("data de execução")
    elif due_d:
        dd = _days(e["entry_date"], due_d)
        if dd is None or abs(dd) > conf.get("janela_vencimento_dias", 5):
            return {"veto": f"data do extrato fora da janela do vencimento/previsão ({due_d})"}
        ok.append("data de vencimento/previsão")
    else:
        falta.append("data de referência no componente")
    pm, conflict, why = _party_match(cp, f"{e.get('counterparty') or ''} {e.get('description') or ''}")
    ref = _ref_hit(cp, e)
    if conflict and not ref:
        return {"veto": why}
    if pm:
        ok.append("contraparte: " + why)
    if ref:
        ok.append(f"referência documental ({ref})")
    if not (pm or ref):
        falta.append("contraparte ou referência documental no extrato")
    return {"veto": None, "ok": ok, "falta": falta}


def _omie_pair(e, cp, conf):
    if cp["papel"] != "titulo_erp" or cp["moeda"] != "BRL":
        return {"veto": "tipo", "silencioso": True}
    if abs(e["amount_minor"]) != cp["valor_minor"]:
        return {"veto": "valor", "silencioso": True}
    ok, falta = ["valor"], []
    pm, conflict, why = _party_match(cp, e.get("counterparty") or "")
    if conflict:
        return {"veto": why}
    if pm:
        ok.append("contraparte: " + why)
    else:
        falta.append("contraparte identificável nos dois lados")
    nf_cp = {_alnum(v.split("=", 1)[1]).lstrip("0") for v in (cp.get("referencias") or []) if v.startswith("nf=")}
    nf_e = _alnum(e.get("document_ref") or "").lstrip("0")
    if nf_cp and nf_e:
        if nf_e not in nf_cp:
            return {"veto": "número do documento (NF) diferente"}
        ok.append("NF")
    d = cp.get("datas") or {}
    ref_d = d.get("previsao_pagamento") or d.get("vencimento")
    if ref_d and e.get("entry_date"):
        dd = _days(e["entry_date"], ref_d)
        if dd is None or abs(dd) > conf.get("janela_titulo_omie_dias", 5):
            return {"veto": f"previsão/vencimento diferente ({ref_d} x {e['entry_date']})"}
        ok.append("data de previsão/vencimento")
    else:
        falta.append("data de previsão/vencimento nos dois lados")
    return {"veto": None, "ok": ok, "falta": falta}


def reconcile_ops(c, scope, ops, cutoff=None):
    """Conciliação ESTRITA contra o razão importado (só entradas importadas até o corte de conhecimento).
    Conciliado exige TODOS: valor e sentido; conta autorizada da empresa (igual à conta de origem quando o comprovante a traz);
    data dentro da janela; contraparte (nome/CNPJ) ou referência documental; correspondência UM-PARA-UM (unicidade nos dois lados).
    Veto (outra conta/empresa, outra contraparte, outra NF, data fora da janela, sentido incompatível) descarta o par e fica
    registrado. Pares não vetados que não fecham todos os critérios, ou que competem entre si, ficam CANDIDATOS com motivo
    e nunca mudam o estado do componente. Valor coincidente, sozinho, nunca concilia."""
    conf = config.load().get("conciliacao", {})
    cut = cutoff or "9999"
    entries = [dict(r) for r in c.execute("""SELECT le.*, f.imported_utc FROM ledger_entry le JOIN import_file f ON f.id=le.import_id
                                             WHERE f.scope=? AND f.imported_utc<=? ORDER BY le.id""", (scope, cut))]
    stats = {"versao": VERSION, "entradas": len(entries), "conciliados": 0, "titulos_confirmados": 0, "candidatos": 0, "vetos": {}}
    if not entries:
        return stats
    comps = [(op, cp) for op in ops for cp in op.get("componentes", [])]
    pairs = {}
    for ei, e in enumerate(entries):
        for ci, (op, cp) in enumerate(comps):
            r = _bank_pair(e, cp, op, conf, scope) if e["source_kind"] == "extrato" else _omie_pair(e, cp, conf)
            if r["veto"]:
                if not r.get("silencioso"):
                    stats["vetos"][r["veto"]] = stats["vetos"].get(r["veto"], 0) + 1
                    vl = cp.setdefault("conciliacao_vetada", [])
                    if len(vl) < 5:
                        vl.append({"fonte": e["source_kind"], "ledger_id": e["id"], "data": e["entry_date"], "motivo": r["veto"]})
                continue
            pairs[(ei, ci)] = r
    by_e, by_c = {}, {}
    for (ei, ci) in pairs:
        by_e.setdefault(ei, []).append(ci)
        by_c.setdefault((ci, entries[ei]["source_kind"]), []).append(ei)
    for (ei, ci), r in sorted(pairs.items()):
        e = entries[ei]
        op, cp = comps[ci]
        unico = len(by_e[ei]) == 1 and len(by_c[(ci, e["source_kind"])]) == 1
        reg = {"fonte": "extrato_importado" if e["source_kind"] == "extrato" else "omie_importado", "ledger_id": e["id"],
               "data": e["entry_date"], "criterios": r["ok"]}
        if unico and not r["falta"]:
            if e["source_kind"] == "extrato":
                cp["situacao"]["conciliado"] = True
                cp["situacao"]["transferencia_comprovada"] = True
                stats["conciliados"] += 1
            else:
                cp["situacao"]["lancado"] = True
                if e["status"] == "baixado":
                    cp["situacao"]["baixado"] = True
                reg["status_omie"] = e["status"]
                stats["titulos_confirmados"] += 1
            cp.setdefault("conciliacao", []).append(reg)
        else:
            reg["motivo"] = (["correspondência ambígua: mais de um par possível no razão/componentes"] if not unico else []) + \
                            [f"falta: {x}" for x in r["falta"]]
            cp.setdefault("conciliacao_candidatas", []).append(reg)
            stats["candidatos"] += 1
    for op in ops:
        cps = op.get("componentes", [])
        pay = [cp for cp in cps if cp["papel"] not in NO_BANK_ROLES and cp["moeda"] == "BRL"]
        tit = [cp for cp in cps if cp["papel"] == "titulo_erp"]
        amb = any(cp.get("conciliacao_candidatas") for cp in cps)
        op["dimensoes"]["conciliado"] = any(cp["situacao"].get("conciliado") for cp in cps)
        op["dimensoes"]["integralmente_conciliada"] = bool(pay) and all(cp["situacao"].get("conciliado") for cp in pay) and \
            all(cp["situacao"].get("baixado") for cp in tit) and not amb and \
            not any(a["materialidade"] in ("critico", "acao_necessaria") for a in op.get("achados", []))
        lac = [g for g in op.get("lacunas", []) if g.get("tipo") not in ("conciliacao_nao_verificada", "conciliacao_parcial",
                                                                          "conciliacao_ambigua")]
        if amb:
            lac.append({"tipo": "conciliacao_ambigua",
                        "motivo": "há pares candidatos no razão importado sem identidade única e completa; não foram conciliados"})
        if op["dimensoes"]["conciliado"] and not op["dimensoes"]["integralmente_conciliada"]:
            lac.append({"tipo": "conciliacao_parcial", "motivo": "parte dos componentes sem par único e completo no razão importado"})
        if not op["dimensoes"]["conciliado"]:
            lac.append({"tipo": "conciliacao_nao_verificada", "motivo": "nenhum par único e completo no razão importado"})
        op["lacunas"] = lac
    return stats
