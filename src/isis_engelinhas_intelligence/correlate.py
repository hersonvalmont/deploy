"""Motor de correlação determinística (núcleo V1.1).

Pipeline puro sobre evidências disponíveis até um corte de conhecimento:
  1. Itens de evidência (mensagem + documento/OCR/transcrição + claims).
  2. Objetos financeiros (FO): contrato de câmbio, invoice, numerário, comprovante,
     título ERP, boleto/guia, mensagem com valor exato.
  3. Vínculos FO-FO com INDÍCIOS INDEPENDENTES por classe (identidade, econômico,
     parte, temporal, contexto, conversa). Valor ou data isolados NÃO bastam.
     Conflito de identificador forte (duas invoices diferentes) impede fusão.
  4. Agrupamento (union-find) + segunda passada no nível de grupo + fila de ambiguidade.
  5. Mensagens sem valor (instruções, classificações, declarações) anexadas por
     resposta/rajada/segmento+entidade.
  6. Componentes financeiros por grupo de correspondência (sem dupla contagem),
     situação em dimensões separadas, composição e checagens aritméticas (centavos).
  7. Achados determinísticos (divergência, risco, lacuna) com evidências a favor/contra.
Nenhuma conclusão de culpa, intenção ou erro contábil é produzida.
"""
import hashlib
import json
import re
from collections import defaultdict
from datetime import date, datetime, timedelta

from . import config, db, entities, textnorm as tn
from .claims import claims_desatualizadas, party_key, rules_version as claims_rules_version

VERSION = "corr-1.1.6"

FO_DOC_TYPES = {"contrato_cambio", "proforma_invoice", "commercial_invoice", "solicitacao_numerario", "comprovante_ted",
                "comprovante_pix", "comprovante_pagamento", "boleto", "guia_tributo", "nota_fiscal", "titulo_erp",
                "titulo_erp_receber", "lista_titulos_erp", "lista_autorizacoes_bancarias", "planilha_caixa"}
DOC_PRIORITY = ["contrato_cambio", "proforma_invoice", "solicitacao_numerario", "comprovante_ted", "comprovante_pix",
                "comprovante_pagamento", "titulo_erp", "titulo_erp_receber", "boleto", "guia_tributo", "nota_fiscal",
                "commercial_invoice", "lista_titulos_erp", "lista_autorizacoes_bancarias", "extrato_bancario", "planilha_caixa", "relatorio_fiscal",
                "orcamento", "ordem_servico", "contrato"]
STRONG_ID_ROLES = {"invoice", "referencia_importacao", "solicitacao_numerario", "autenticacao", "controle_transferencia",
                   "linha_digitavel", "e2e_pix", "contrato", "mawb", "hawb", "di", "codigo_barras"}
# linha digitável diferente = outro boleto (outra cota, outro sacado, outra parcela ou reemissão): nunca o mesmo documento;
# reemissão fica separada e visível como vínculo candidato, não fundida (cautela da V1.1.1)
CONFLICT_ID_ROLES = {"invoice", "referencia_importacao", "contrato", "linha_digitavel", "codigo_barras"}
PRINCIPAL_ROLES = {"valor_total", "valor_transferencia", "valor_pago", "valor_titulo", "valor_documento", "total",
                   "total_geral", "valor_liquido"}
TRANSFER_DOCS = {"comprovante_ted", "comprovante_pix", "comprovante_pagamento"}
OBLIGATION_DOCS = {"proforma_invoice", "commercial_invoice", "solicitacao_numerario", "boleto", "guia_tributo", "nota_fiscal"}
ERP_DOCS = {"titulo_erp", "titulo_erp_receber", "lista_titulos_erp"}
COMMIT_KINDS = {"proforma_invoice", "commercial_invoice", "contrato", "orcamento", "solicitacao_numerario", "nota_fiscal",
                "boleto", "ordem_servico", "guia_tributo"}
EXEC_KINDS = {"titulo_erp", "titulo_erp_receber", "lista_titulos_erp", "comprovante_ted", "comprovante_pix",
              "comprovante_pagamento", "contrato_cambio"}
COLLECTION_KINDS = {"planilha_caixa", "extrato_bancario", "lista_titulos_erp", "relatorio_fiscal", "lista_autorizacoes_bancarias"}
MULTI_AMOUNT_KINDS = {"mensagem_valor", "lista_titulos_erp", "extrato_bancario", "planilha_caixa", "relatorio_fiscal",
                      "lista_autorizacoes_bancarias"}
OWN_KEYS = {"engelinhas"}
PURPOSE_MAX = 12  # vocabulário de finalidade acima disto é texto amplo, não finalidade específica
RECUR_RE = re.compile(r"(?<![a-z])(?:mensalmente|todo mes|todos os meses|por mes|recorrente|recorrencia)(?![a-z])")
# imagem de lista lida por OCR (várias linhas com situação do título): coleção, não uma obrigação
LISTLIKE_RE = re.compile(r"a\s?vencer|vencid[oa]s?|vence hoje|pendente")
# mensagem que só informa a razão social (e/ou CNPJ) da contraparte do documento anterior
NAME_ONLY_RE = re.compile(r"^\s*[A-Z0-9][A-Z0-9 .,&/-]{2,80}\b(?:LTDA|ME|EPP|EIRELI|S/?A|S\.A\.|MEI)\.?\s*(?:[-/]?\s*(?:CNPJ:?\s*)?[\d./-]{14,18})?\s*$")
def _own_city():
    """Cidade(s) da própria empresa (configuração privada): não indicam local de operação."""
    return {tn.norm(str(x)).strip() for x in config.privada()["cidade_sede"] if str(x).strip()}


def _antecipacao_terms():
    """Nomes de parceiros de antecipação de recebíveis (configuração privada), como alternativas de regex."""
    ts = [re.escape(tn.strip_accents(str(x).lower()).strip()) for x in config.privada()["termos_antecipacao"] if str(x).strip()]
    return "".join("|" + t for t in ts)


def _d(iso):
    return datetime.strptime(iso[:19], "%Y-%m-%dT%H:%M:%S")


def _local_date(iso_utc):
    return tn.to_local(iso_utc).date().isoformat()


def _h(*parts):
    return hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:10]


# =============================================================== carga
def load(c, scope, cutoff=None):
    cut = cutoff or "9999"
    msgs = {}
    for r in c.execute("""SELECT id, message_id, ts_ms, ts_event_utc, available_at_utc, author_name, author_status, direction,
                          text_original, media_type, quoted_message_id, origin_row_id FROM source_message
                          WHERE scope=? AND origin_state='presente' AND available_at_utc<=? ORDER BY ts_ms, id""", (scope, cut)):
        msgs[r["id"]] = dict(r)
    claims = defaultdict(list)
    for r in c.execute("""SELECT cl.*, tu.unit_kind FROM claim cl JOIN text_unit tu ON tu.id=cl.text_unit_id
                          WHERE cl.scope=? AND cl.rule_version=? AND cl.available_at_utc<=?""", (scope, claims_rules_version(), cut)):
        if r["source_message_id"] in msgs:
            claims[r["source_message_id"]].append(dict(r))
    occ = {}
    for r in c.execute("""SELECT o.source_message_id, o.document_id, o.availability, o.reason, o.filename, d.read_status, d.sha256
                          FROM document_occurrence o LEFT JOIN source_document d ON d.id=o.document_id"""):
        if r["source_message_id"] in msgs:
            occ[r["source_message_id"]] = dict(r)
    for r in c.execute("SELECT id, source_message_id, text, unit_kind FROM text_unit WHERE scope=?", (scope,)):
        if r["source_message_id"] in msgs:
            if r["unit_kind"] == "mensagem":
                msgs[r["source_message_id"]]["_ut"] = (r["id"], r["text"] or "")
            msgs[r["source_message_id"]].setdefault("_units", {})[r["id"]] = r["text"] or ""
    return msgs, claims, occ


# =============================================================== estrutura de conversa
def conversation(msgs, cfg):
    ids = sorted(msgs, key=lambda i: (msgs[i]["ts_ms"], i))
    burst, seg = {}, {}
    b = s = 0
    prev = None
    rw = cfg["correlacao"]["janela_rajada_s"] * 1000
    sw = cfg["correlacao"]["janela_segmento_s"] * 1000
    for i in ids:
        m = msgs[i]
        if prev is None:
            pass
        else:
            gap = m["ts_ms"] - msgs[prev]["ts_ms"]
            if gap > sw:
                s += 1
            if gap > rw or m["author_name"] != msgs[prev]["author_name"]:
                b += 1
        burst[i], seg[i] = b, s
        prev = i
    by_msgid = {m["message_id"]: i for i, m in msgs.items() if m.get("message_id")}
    reply = {i: by_msgid[m["quoted_message_id"]] for i, m in msgs.items()
             if m.get("quoted_message_id") and m["quoted_message_id"] in by_msgid}
    return ids, burst, seg, reply


# =============================================================== objetos financeiros
def _doc_type(cls):
    types = [c["role"] for c in cls if c["field"] == "tipo_documento"]
    for t in DOC_PRIORITY:
        if t in types:
            return t
    return None


def build_fos(msgs, claims, occ):
    fos = {}
    own_city = _own_city()
    own_cnpj = set()
    for mid, cls in claims.items():
        for c in cls:
            if c["field"] == "cnpj" and ("ENGELINHAS" in (c["snippet"] or "").upper()) and c["role"] in ("cnpj", "cnpj_cliente"):
                own_cnpj.add(c["value_norm"])
    seen_docs = {}
    for mid in sorted(msgs, key=lambda i: (msgs[i]["available_at_utc"], i)):
        cls = claims.get(mid, [])
        if not cls:
            continue
        m = msgs[mid]
        o = occ.get(mid) or {}
        dtype = _doc_type(cls)
        exact = [c for c in cls if c["field"] == "valor" and c["amount_minor"] is not None
                 and c["role"] not in ("valor_aproximado", "valor_falado_sem_escala", "saldo_bancario")
                 and c["status"] in ("extraida", "validada") and c["amount_minor"] > 0]
        if not (dtype in FO_DOC_TYPES or (m["media_type"] is None and exact) or (dtype is None and exact and o)):
            continue
        doc_id = o.get("document_id")
        if doc_id and doc_id in seen_docs:  # reenvio do mesmo arquivo: 1 objeto, N ocorrências
            fos[seen_docs[doc_id]]["reenvios"].append(mid)
            continue
        if dtype is None and o.get("document_id") and any(c["field"] == "valor" and c["role"] in ("valor_pago", "valor_transferencia")
                                                          for c in cls):
            dtype = "comprovante_pagamento"  # documento sem tipo reconhecido, mas com 'valor pago/transferido' rotulado
        fo = {"id": f"fo{mid}", "mid": mid, "kind": dtype or "mensagem_valor", "doc_id": doc_id, "ts": m["ts_event_utc"],
              "avail": m["available_at_utc"], "author": m["author_name"], "author_status": m["author_status"],
              "amounts": [], "dates": [], "ids": set(), "cnpjs": set(), "parties": set(), "places": set(),
              "purpose": set(), "percents": [], "accounts": [], "category": None, "reenvios": [], "claims": cls,
              "inconclusive": [], "local_date": _local_date(m["ts_event_utc"]), "bank_pending": False}
        for c in cls:
            f = c["field"]
            if f == "valor" and c["amount_minor"] is not None and c["amount_minor"] > 0 and c["role"] not in ("valor_aproximado", "valor_falado_sem_escala", "saldo_bancario"):
                if c["status"] in ("extraida", "validada"):
                    fo["amounts"].append({"role": c["role"].split("|")[0], "pct": (c["role"].split("|")[1] if "|" in c["role"] else None),
                                          "cur": c["currency"], "v": c["amount_minor"], "cid": c["id"], "level": c["evidence_level"]})
                else:
                    fo["inconclusive"].append(c)
            elif f == "data":
                if c["status"] in ("extraida", "validada", "candidata"):
                    fo["dates"].append({"role": c["role"], "d": c["value_norm"], "cid": c["id"], "status": c["status"]})
                if c["status"] == "inconclusiva":
                    fo["inconclusive"].append(c)
            elif f == "identificador" and c["status"] in ("extraida", "validada"):
                fo["ids"].add((c["role"], c["value_norm"]))
            elif f == "cnpj" and c["status"] in ("extraida", "validada") and c["value_norm"] not in own_cnpj:
                fo["cnpjs"].add(c["value_norm"])
            elif f == "parte" and c["status"] in ("extraida", "validada") and c["role"] != "instituicao_bancaria":
                k = c["value_norm"]
                if k and not any(w in k.split() for w in OWN_KEYS):
                    fo["parties"].add(k)
            elif f == "local" and c["value_norm"] not in own_city:
                fo["places"].add(c["value_norm"])
            elif f == "finalidade":
                fo["purpose"] |= set((c["value_norm"] or "").split())
            elif f == "percentual":
                try:
                    fo["percents"].append((c["role"], int(c["value_norm"])))
                except ValueError:
                    pass
            elif f == "conta":
                fo["accounts"].append({"role": c["role"], "v": c["value_norm"], "status": c["status"],
                                       "orig": c["value_original"], "cid": c["id"]})
            elif f == "situacao_bancaria":
                fo["bank_pending"] = True
            elif f == "categoria_erp":
                fo["category"] = {"cls": c["role"], "text": c["value_original"], "cid": c["id"], "status": c["status"]}
        if not fo["amounts"] and dtype not in ERP_DOCS:
            continue
        n_amounts = len({(a["cur"], a["v"]) for a in fo["amounts"]})
        # documento-coleção: lista/planilha/extrato com itens de várias operações (não é uma operação)
        if dtype == "lista_autorizacoes_bancarias":
            fo["bank_pending"] = True  # transação aguardando autorização no banco: não comprova transferência
        # tela de autorizações com UM só valor é a pendência de uma transação (objeto); com vários, é coleção
        fo["hub"] = bool((dtype in COLLECTION_KINDS and not (dtype == "lista_autorizacoes_bancarias" and n_amounts <= 1)) or any(str(c.get("method") or "").startswith(("xlsx", "csv")) for c in cls)
                         or (fo["kind"] == "mensagem_valor" and (n_amounts > 8 or len(fo["parties"]) > 4)))
        # comprovante de pagamentos EM LOTE (vários valores principais e várias autenticações/controles): é coleção de
        # pagamentos de obrigações distintas; não pode servir de ponte que funde as obrigações entre si
        if not fo["hub"] and (fo["kind"] in TRANSFER_DOCS or (fo["kind"] == "mensagem_valor" and doc_id)):
            n_princ = len({(a["cur"], a["v"]) for a in fo["amounts"] if a["role"] in PRINCIPAL_ROLES})
            n_aut = len({v for r, v in fo["ids"] if r in ("autenticacao", "controle_transferencia", "e2e_pix")})
            doc_txt = tn.norm(" ".join((m.get("_units") or {}).values()))
            if n_princ >= 2 and (n_aut >= 2 or re.search(r"\bem lote\b|\bpagamentos? em lote\b|\blote de pagamento", doc_txt)):
                fo["hub"] = True
                fo["lote"] = True
        # imagem/arquivo sem tipo reconhecido com 3+ linhas de situação de título (a vencer/vencido/pendente): lista
        if not fo["hub"] and fo["kind"] == "mensagem_valor" and doc_id:
            doc_txt = tn.norm(" ".join((m.get("_units") or {}).values()))
            if len(LISTLIKE_RE.findall(doc_txt)) >= 3:
                fo["hub"] = True
            else:
                # tabela em imagem/arquivo: 4+ linhas com valor e várias contrapartes ou várias transferências (TED/PIX)
                raw_lines = "\n".join((m.get("_units") or {}).values()).split("\n")
                vlines = [ln for ln in raw_lines if re.search(r"\d{1,3}(?:\.\d{3})*,\d{2}", ln)]
                tlines = [ln for ln in vlines if re.search(r"(?i)(?<![a-z])(?:ted|pix|doc|transf)", ln)]
                if n_amounts >= 4 and len(vlines) >= 4 and (len(fo["parties"]) >= 2 or len(tlines) >= 3):
                    fo["hub"] = True
                    if len(tlines) >= 3:
                        fo["lote"] = True  # lista de transferências: a linha com a contraparte comprova aquela transferência
        if fo["kind"] == "mensagem_valor":
            fo["text_norm"] = tn.norm((m.get("_ut") or (None, m["text_original"] or ""))[1])
        items = _message_items(fo, m) or [fo]
        for it in items:
            fos[it["id"]] = it
        if doc_id:
            seen_docs[doc_id] = fo["id"]
    return fos, own_cnpj


# palavras que não distinguem uma obrigação de outra numa mesma mensagem (composição, verbos, prazos, rótulos)
ITEM_STOP = {"valor", "valores", "principal", "juros", "multa", "multas", "desconto", "descontos", "tarifa", "tarifas", "taxa", "taxas",
             "total", "subtotal", "saldo", "entrada", "parcela", "parcelas", "frete", "imposto", "impostos", "icms", "cofins", "inss",
             "fgts", "darf", "liquido", "bruto", "restante", "diferenca", "encargos", "reais", "real", "pagar", "pagamento", "pago",
             "paga", "pagos", "pagas", "hoje", "amanha", "ontem", "vence", "vencimento", "vencida", "vencido", "previsao", "boleto",
             "boletos", "transferencia", "nota", "notas", "fiscal", "referente", "conforme", "segue", "seguem", "temos", "favor",
             "urgente", "mais", "menos", "para", "pelo", "pela", "sobre", "desse", "dessa", "deste", "desta", "este", "esta", "esse",
             "essa", "isso", "fica", "ficou", "ficam", "conta", "contas", "banco", "sicredi", "fornecedor", "fornecedores", "cliente",
             "guia", "guias", "semana", "dias", "segunda", "terca", "quarta", "quinta", "sexta", "sabado", "domingo", "aqui", "agora",
             "tambem", "ainda", "outro", "outra", "cada", "valor", "lancar", "lancado", "lancada", "agendar", "agendado", "agendada"}


def _message_items(fo, m):
    """Mensagem de texto com VÁRIAS obrigações, uma por linha (ex.: '29/07 Fulano R$ X' e '31/07 Beltrano R$ Y'),
    vira um objeto por linha. Só divide quando cada linha com valor tem data ou nome próprios e as linhas diferem
    entre si nessas marcas; não divide composição (linha de total/soma, linha igual à soma das demais) nem valor repetido.
    O item 0 mantém o id do objeto original (identidade estável das operações já existentes)."""
    if fo["kind"] != "mensagem_valor" or fo["doc_id"] or fo.get("hub") or not m.get("_ut"):
        return None
    uid, text = m["_ut"]
    if not text or "\n" not in text:
        return None
    spans, pos = [], 0
    for ln in text.split("\n"):
        spans.append((pos, pos + len(ln), ln))
        pos += len(ln) + 1

    def line_of(c):
        if c.get("text_unit_id") != uid or c.get("span_start") is None:
            return None
        for i, (a, b, _) in enumerate(spans):
            if a <= c["span_start"] <= b:
                return i
        return None
    cl_line = {c["id"]: line_of(c) for c in fo["claims"]}
    amt_lines = defaultdict(list)
    for a in fo["amounts"]:
        li = cl_line.get(a["cid"])
        if li is None:
            return None
        amt_lines[li].append(a)
    if len(amt_lines) < 2:
        return None
    sigs, seen_vals = [], set()
    for li in sorted(amt_lines):
        ln = tn.strip_accents(spans[li][2].lower())
        if re.search(r"\b(?:total|subtotal|soma|somando|totaliza|totalizando)\b|=", ln):
            return None
        vals = {(a["cur"], a["v"]) for a in amt_lines[li]}
        if vals & seen_vals:
            return None
        seen_vals |= vals
        dates = frozenset(c["value_norm"] for c in fo["claims"] if c["field"] == "data" and cl_line.get(c["id"]) == li)
        names = frozenset(t for t in re.findall(r"[a-z]{4,}", re.sub(r"[\d.,/]+", " ", ln))
                          if t not in ITEM_STOP and t not in GENERIC_PARTY_TOKENS)
        if not dates and not names:
            return None
        sigs.append((dates, names))
    for i in range(len(sigs)):
        for j in range(i + 1, len(sigs)):
            (d1, n1), (d2, n2) = sigs[i], sigs[j]
            if not ((d1 and d2 and d1 != d2) or (n1 and n2 and not (n1 & n2))):
                return None
    tots = [sum(a["v"] for a in ams if a["cur"] == "BRL") for ams in amt_lines.values()]
    if any(t * 2 == sum(tots) for t in tots):
        return None
    items = []
    for n, li in enumerate(sorted(amt_lines)):
        keep = {cid for cid, l in cl_line.items() if l == li or l is None or l not in amt_lines}
        scls = [c for c in fo["claims"] if c["id"] in keep]
        ok = ("extraida", "validada")
        it = dict(fo)
        it.update({"id": fo["id"] if n == 0 else f"{fo['id']}_i{n}", "item": n, "claims": scls,
                   "amounts": [a for a in fo["amounts"] if a["cid"] in keep],
                   "dates": [d for d in fo["dates"] if d["cid"] in keep],
                   "accounts": [a for a in fo["accounts"] if a["cid"] in keep],
                   "inconclusive": [c for c in fo["inconclusive"] if c["id"] in keep],
                   "ids": {(c["role"], c["value_norm"]) for c in scls if c["field"] == "identificador" and c["status"] in ok},
                   "cnpjs": {c["value_norm"] for c in scls if c["field"] == "cnpj" and c["status"] in ok} & fo["cnpjs"],
                   "parties": {c["value_norm"] for c in scls if c["field"] == "parte" and c["status"] in ok} & fo["parties"],
                   "purpose": set(fo["purpose"]), "places": set(fo["places"]), "reenvios": [],
                   "text_norm": tn.norm(spans[li][2])})
        it["hub"] = False
        items.append(it)
    return items


def principal(fo):
    """Valor principal em BRL e/ou moeda estrangeira (para componentes)."""
    brl = [a for a in fo["amounts"] if a["cur"] == "BRL" and a["role"] in PRINCIPAL_ROLES]
    if not brl:
        brl = [a for a in fo["amounts"] if a["cur"] == "BRL" and a["role"] == "valor_mencionado"]
    fx = [a for a in fo["amounts"] if a["cur"] in ("USD", "EUR") and a["role"] in ("valor_moeda_estrangeira", "total", "fob", "parcela_final", "valor_mencionado")]
    pref = ["valor_transferencia", "valor_pago", "valor_titulo", "valor_total", "valor_documento", "total", "total_geral",
            "valor_liquido", "valor_mencionado"]
    brl.sort(key=lambda a: pref.index(a["role"]) if a["role"] in pref else 99)
    fxpref = ["valor_moeda_estrangeira", "total", "fob", "parcela_final", "valor_mencionado"]
    fx.sort(key=lambda a: fxpref.index(a["role"]) if a["role"] in fxpref else 99)
    return (brl[0] if brl else None), (fx[0] if fx else None)


def fo_dates(fo):
    ds = {d["d"] for d in fo["dates"] if d["role"] not in ("impressao", "chegada")}
    if fo["kind"] in ("contrato_cambio", "mensagem_valor"):
        ds.add(fo["local_date"])
    return ds


# =============================================================== vínculos
def link_indicators(a, b, ctx):
    ind = {}
    burst, seg, reply, amount_freq, party_freq, kw_df = ctx["burst"], ctx["seg"], ctx["reply"], ctx["amount_freq"], ctx["party_freq"], ctx["kw_df"]
    ida = {x for x in a["ids"] if x[0] in STRONG_ID_ROLES}
    idb = {x for x in b["ids"] if x[0] in STRONG_ID_ROLES}
    if ida & idb:
        ind["identidade"] = "identificador comum: " + ", ".join(f"{r}={v}" for r, v in sorted(ida & idb))
    nfa = {v for r, v in a["ids"] if r == "nf"}
    nfb = {v for r, v in b["ids"] if r == "nf"}
    econ, econ_weak = [], []
    for x in a["amounts"]:
        for y in b["amounts"]:
            if x["cur"] == y["cur"] and x["v"] == y["v"] and x["v"] >= 5000:
                k = (x["cur"], x["v"])
                if _freq_window(ctx, k, a["ts"], b["ts"]) <= 5:
                    txt = f"valor idêntico {tn.fmt_brl(x['v'], x['cur'])} ({x['role']} x {y['role']})"
                    # valor redondo abaixo de 10 mil sem papel principal nos dois lados = coincidência plausível
                    if weak_amount(x["v"]) and not (x["role"] in PRINCIPAL_ROLES and y["role"] in PRINCIPAL_ROLES):
                        econ_weak.append(txt + " [valor redondo, indício fraco]")
                    elif x["cur"] != "BRL" and a["kind"] in COMPOSITION_DOCS and b["kind"] in COMPOSITION_DOCS \
                            and amount_freq.get(k, 99) <= FOREIGN_MATCH_MAX_OBJECTS:
                        econ.append(txt + " " + FOREIGN_COMPOSITION_TAG)
                    else:
                        econ.append(txt)
    for p, q in ((a, b), (b, a)):
        tot = [x for x in p["amounts"] if x["role"] in ("total", "fob") and x["cur"] in ("USD", "EUR")]
        for role, pct in p["percents"]:
            for t in tot:
                part = (t["v"] * pct + 50) // 100
                for y in q["amounts"]:
                    if y["cur"] == t["cur"] and abs(y["v"] - part) <= 1:
                        econ.append(f"{pct}% de {tn.fmt_brl(t['v'], t['cur'])} = {tn.fmt_brl(y['v'], y['cur'])} (percentual declarado no documento)")
    if econ:
        ind["economico"] = "; ".join(sorted(set(econ)))
        ctx.setdefault("econ_keys", {})[(a["id"], b["id"])] = {(x["cur"], x["v"]) for x in a["amounts"] for y in b["amounts"]
                                                              if x["cur"] == y["cur"] and x["v"] == y["v"]}
    elif econ_weak:
        ind["economico_fraco"] = "; ".join(sorted(set(econ_weak)))
    parties = []
    cn = a["cnpjs"] & b["cnpjs"]
    if cn:
        parties.append("CNPJ comum " + ", ".join(tn.fmt_cnpj(x) for x in sorted(cn)))
    pa = {p for p in a["parties"] if party_freq.get(p, 0) <= 6}
    pb = {p for p in b["parties"] if party_freq.get(p, 0) <= 6}
    shared = {p for p in pa for q in pb if p == q or (len(p) >= 8 and (p in q or q in p)) or _same_party(p, q)}
    if shared:
        parties.append("parte comum: " + ", ".join(sorted(shared)))
    if not shared:
        for p, q in ((a, b), (b, a)):
            txt = p.get("text_norm")
            if not txt or not q["parties"]:
                continue
            hit = sorted({t for qp in q["parties"] for t in qp.split() if len(t) >= 5 and t not in GENERIC_PARTY_TOKENS
                          and ctx.get("party_tok_freq", {}).get(t, 99) <= 3 and re.search(r"(?<![a-z])" + t + r"(?![a-z])", txt)})
            if hit:
                parties.append("contraparte citada no texto: " + ", ".join(hit))
                break
    if nfa & nfb and (cn or shared):
        ind["identidade"] = (ind.get("identidade", "") + "; NF comum " + ",".join(sorted(nfa & nfb))).strip("; ")
    if parties:
        ind["parte"] = "; ".join(parties)
    da, dbb = fo_dates(a), fo_dates(b)
    if da & dbb and len(da) <= 4 and len(dbb) <= 4:
        ind["temporal"] = "data efetiva comum: " + ", ".join(sorted(da & dbb))
    ctxs = []
    pk = {w for w in a["purpose"] & b["purpose"] if kw_df.get(w, 0) <= 40 and len(w) >= 4}
    # finalidade só identifica quando é ESPECÍFICA nos dois lados: vocabulário amplo (texto longo de planejamento herdado
    # da rajada) coincide com quase tudo e não comprova que dois valores iguais são a mesma operação
    if len(pk) >= 1 and len(a["purpose"]) <= PURPOSE_MAX and len(b["purpose"]) <= PURPOSE_MAX:
        ctxs.append("finalidade comum: " + ", ".join(sorted(pk)))
    pl = a["places"] & b["places"]
    if pl:
        ctxs.append("local comum: " + ", ".join(sorted(pl)))
    if ctxs:
        ind["contexto"] = "; ".join(ctxs)
    if "identidade" not in ind and ("parte" in ind or "economico" in ind):
        gap = abs((_d(a["ts"]) - _d(b["ts"])).days)  # tempo do EVENTO (coleta tardia não aproxima eventos)
        lifecycle = (a["kind"] in COMMIT_KINDS and b["kind"] in EXEC_KINDS) or (b["kind"] in COMMIT_KINDS and a["kind"] in EXEC_KINDS)
        same_kind = a["kind"] == b["kind"]
        parte_only = "economico" not in ind
        keep = {k: ind[k] for k in ("economico", "parte") if k in ind}  # indícios da série (o veto por cadeia usa)
        if gap > 20 and (same_kind or (parte_only and not lifecycle)):
            return {"serie": f"mesma contraparte/valor a {gap} dias de distância, sem identificador comum: série recorrente, não a mesma operação", **keep}
        ex, co = (a, b) if a["kind"] in EXEC_KINDS | TRANSFER_DOCS else (b, a)
        if gap > 5 and ex["kind"] in EXEC_KINDS | TRANSFER_DOCS and co["kind"] in COMMIT_KINDS and ex["ts"] < co["ts"]:
            return {"serie": f"execução/registro {gap} dias ANTES do compromisso de mesmo valor: parcela/competência diferente", **keep}
        # mensagem que trata da RECORRÊNCIA (contrato mensal, "continua lançando mensalmente") não é uma parcela específica
        shared_dates = (fo_dates(a) & fo_dates(b)) - {a["local_date"], b["local_date"]}
        if not shared_dates and any(p["kind"] == "mensagem_valor" and RECUR_RE.search(p.get("text_norm") or "") for p in (a, b)):
            return {"serie": "mensagem sobre a recorrência (série/contrato), não sobre uma parcela específica", **keep}
    conv = []
    if burst.get(a["mid"]) == burst.get(b["mid"]):
        conv.append("mesma rajada de mensagens do mesmo autor")
    elif reply.get(a["mid"]) == b["mid"] or reply.get(b["mid"]) == a["mid"]:
        conv.append("resposta direta")
    elif seg.get(a["mid"]) == seg.get(b["mid"]):
        conv.append("mesmo segmento de conversa")
    if conv:
        ind["conversa"] = conv[0]
    return ind


GENERIC_PARTY_TOKENS = {"transportes", "comercio", "comercial", "servicos", "engenharia", "solucoes", "logistica", "logisticas",
                        "construcoes", "construcao", "materiais", "material", "industria", "locacoes", "locacao", "associados",
                        "contabeis", "contadores", "administracao", "administradora", "gestao", "financeira", "tecnologia",
                        "seguros", "seguradora", "banco", "brasil", "participacoes", "empreendimentos", "distribuidora",
                        # ramo de atividade e forma jurídica não identificam a contraparte (V1.1.1, amostra 1)
                        "terraplanagem", "terraplanagens", "terraplenagem", "terraplenagens", "construtora", "incorporadora",
                        "transportadora", "consorcio", "consorcios", "administradora", "locadora", "servios", "contabil",
                        "assessoria", "consultoria", "representacoes", "comercializadora", "agropecuaria", "ferragens",
                        "metalurgica", "veiculos", "imoveis", "investimentos", "holding", "grupo", "cooperativa", "associacao",
                        "instituto", "advogados", "advocacia", "auditoria", "energia", "eletrica", "telecom", "fotovoltaica",
                        "usina", "primeira", "segunda", "terceira"}


def _same_party(p, q):
    """Mesma contraparte com grafias diferentes (OCR/razão social x fantasia): 1º token distintivo igual
    e ao menos 2 tokens longos em comum."""
    tp, tq = p.split(), q.split()
    if not tp or not tq or tp[0] != tq[0] or tp[0] in GENERIC_PARTY_TOKENS or len(tp[0]) < 4:
        return False
    common = {t for t in tp if len(t) >= 5} & {t for t in tq if len(t) >= 5}
    return len(common) >= 2


def _freq_window(ctx, key, t1, t2, days=20):
    """Quantos objetos (não coleção) têm este valor perto do par: valor recorrente mensal não fica 'comum' dentro do mês."""
    ts = ctx["amount_times"].get(key, [])
    lo = min(t1, t2)
    hi = max(t1, t2)
    lo_d = (_d(lo) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S")
    hi_d = (_d(hi) + timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S")
    return sum(1 for t in ts if lo_d <= t[:19] <= hi_d)


def weak_amount(v):
    """Valor pouco distintivo: reais inteiros abaixo de R$ 10 mil, ou abaixo de R$ 200."""
    return v < 20000 or (v % 100 == 0 and v < 1000000)


def _lifecycle(a, b):
    return (a["kind"] in COMMIT_KINDS and b["kind"] in EXEC_KINDS) or (b["kind"] in COMMIT_KINDS and a["kind"] in EXEC_KINDS)


def strength(ind, a=None, b=None):
    """Força do vínculo entre dois objetos. Regra de cautela: mesma parte + mesma data NÃO basta
    (dois boletos do mesmo fornecedor no mesmo dia são operações distintas)."""
    if "serie" in ind:
        return None
    cl = set(ind)
    if "identidade" in ind and "identificador comum" in ind["identidade"]:
        return "forte"
    conv = ind.get("conversa", "")
    close = conv.startswith("mesma rajada") or conv.startswith("resposta direta")
    if "economico" in cl:
        if cl & {"parte", "identidade"} or "percentual declarado" in ind["economico"]:
            return "forte" if len(cl) >= 2 else "candidata"
        # V1.1.1: valor coincidente + proximidade temporal/rajada, isoladamente, não comprova identidade operacional.
        if a is None or b is None or _parties_conflict(a, b) or _multi_item(a) or _multi_item(b):
            return "candidata"
        if "contexto" in cl:
            return "forte"  # finalidade/local distintivo comum + valor idêntico, sem contraparte conflitante (indício semântico)
        if FOREIGN_COMPOSITION_TAG in ind["economico"]:
            # corr-1.1.6: valor em moeda estrangeira, raro no escopo, idêntico em dois documentos de composição da
            # importação (invoice x numerário x câmbio): identidade pelo VALOR, sem depender de lugar em comum
            return "forte"
        if "temporal" in cl and _doc_cycle(a, b):
            return "forte"  # documento de obrigação x comprovante: valor PRINCIPAL idêntico (com centavos) nos dois e mesma data
        if "temporal" in cl and _same_family(a, b) and _distinctive(ind, a, b):
            return "forte"  # mesma família documental (reemissão/2ª via da mesma guia, boleto, NF): valor com centavos e mesma data
        if "temporal" in cl and close and _distinctive(ind, a, b):
            return "forte"  # valor com centavos, único na janela, mesma data e mesma rajada/resposta, objetos de um item
        return "candidata"
    if "identidade" in cl:  # NF comum com parte comum
        return "forte"
    if "parte" in cl and "economico_fraco" in cl and (cl & {"temporal", "conversa"}):
        return "forte"  # mesmo favorecido + mesmo valor (redondo) + mesma data/conversa
    if "parte" in cl:
        if a is not None and b is not None and a["kind"] == b["kind"] and a["kind"] != "mensagem_valor":
            return "media"  # mesmo tipo de documento, mesma parte, valores distintos: documentos distintos
        if a is not None and b is not None and _lifecycle(a, b) and cl & {"temporal", "contexto", "conversa"}:
            return "forte"  # compromisso -> execução/registro da mesma contraparte
        if a is not None and b is not None and _lifecycle(a, b) and _shared_distinct_party(a, b) and not _amount_conflict(a, b):
            # corr-1.1.6: compromisso -> registro/execução da MESMA contraparte rara e distintiva (nome com >= 2 palavras
            # raras, presente em no máximo 3 objetos financeiros). Substitui o "local comum" que dependia de lista de
            # cidades: o vínculo vem da identidade da contraparte, não de um dicionário de lugares.
            return "forte"
        if close:
            return "forte"
        return "media"
    if "economico_fraco" in cl and len(cl) >= 4 and close:
        return "forte"
    return None


FOREIGN_MATCH_MAX_OBJECTS = 3    # valor em moeda estrangeira presente em até 3 objetos financeiros do escopo
FOREIGN_COMPOSITION_TAG = "[moeda estrangeira, documentos de composição da importação]"
DISTINCT_PARTY_MAX_OBJECTS = 3   # contraparte em até 3 objetos financeiros do escopo: não é fornecedor recorrente
DISTINCT_TOKEN_MAX_FREQ = 3      # mesmo critério de "token distintivo" usado na menção de contraparte no texto


def _distinct_party_name(p, party_freq, party_tok):
    toks = [t for t in p.split() if len(t) >= 5 and t not in GENERIC_PARTY_TOKENS and party_tok.get(t, 99) <= DISTINCT_TOKEN_MAX_FREQ]
    return len(toks) >= 2 and party_freq.get(p, 99) <= DISTINCT_PARTY_MAX_OBJECTS


def _shared_distinct_party(a, b):
    da, db_ = a.get("parties_distintas") or set(), b.get("parties_distintas") or set()
    return bool(da & db_) or any(_same_party(p, q) for p in da for q in db_)


def _amount_conflict(a, b):
    """Valores na MESMA moeda dos dois lados e nenhum em comum: outra parcela/operação da contraparte
    (qualquer papel de valor: nota com "valor mencionado" também conta)."""
    va = {(x["cur"], x["v"]) for x in a["amounts"]}
    vb = {(y["cur"], y["v"]) for y in b["amounts"]}
    common_cur = {c for c, _ in va} & {c for c, _ in vb}
    return bool(common_cur) and not (va & vb)


def _group_strong(ind):
    cl = set(ind)
    return "identidade" in cl or ("economico" in cl and bool(cl & {"parte", "contexto"}))


def _party_tokens(fs):
    return {t for f in fs for p in f["parties"] for t in p.split() if len(t) >= 4 and t not in GENERIC_PARTY_TOKENS}


PAYEE_KINDS = TRANSFER_DOCS | {"boleto", "guia_tributo", "nota_fiscal", "titulo_erp", "titulo_erp_receber", "mensagem_valor"}
CYCLE_COMMIT = COMMIT_KINDS | {"contrato_cambio", "titulo_erp", "titulo_erp_receber"}


def _doc_cycle(a, b):
    if "mensagem_valor" in (a["kind"], b["kind"]):  # os dois lados são documentos tipados (arquivo ou contrato colado)
        return False
    if not ((a["kind"] in CYCLE_COMMIT and b["kind"] in TRANSFER_DOCS) or (b["kind"] in CYCLE_COMMIT and a["kind"] in TRANSFER_DOCS)):
        return False
    pa = {(x["cur"], x["v"]) for x in a["amounts"] if x["role"] in PRINCIPAL_ROLES}
    pb = {(y["cur"], y["v"]) for y in b["amounts"] if y["role"] in PRINCIPAL_ROLES}
    return any(v % 100 != 0 and not weak_amount(v) for _, v in pa & pb)


def _parties_conflict(a, b):
    """Contrapartes identificadas dos dois lados e nenhuma em comum (nem CNPJ): são outras contrapartes.
    Só entre documentos/mensagens cuja parte é o favorecido/cobrador (em importação, fornecedor, banco de câmbio e
    despachante são contrapartes legítimas diferentes da mesma operação)."""
    if a["kind"] not in PAYEE_KINDS or b["kind"] not in PAYEE_KINDS:
        return False
    if a["cnpjs"] and b["cnpjs"] and not (a["cnpjs"] & b["cnpjs"]):
        return True
    ta, tb = _party_tokens([a]), _party_tokens([b])
    return bool(ta and tb and not (ta & tb))


def _multi_item(f):
    """Objeto com muitos valores (lista, mensagem-resumo, detalhe com várias linhas): não liga por valor + tempo."""
    n = len({(x["cur"], x["v"]) for x in f["amounts"]})
    # documentos de composição (numerário, invoice, contrato de câmbio, NF) têm muitas linhas de UMA operação: não são listas
    return (f["kind"] in MULTI_AMOUNT_KINDS and n >= 3) or (n >= 5 and f["kind"] not in COMPOSITION_DOCS)


COMPOSITION_DOCS = {"solicitacao_numerario", "proforma_invoice", "commercial_invoice", "contrato_cambio", "nota_fiscal"}


def _same_family(a, b):
    return a["kind"] == b["kind"] and a["kind"] in ("guia_tributo", "boleto", "nota_fiscal", "titulo_erp")


def _distinctive(ind, a, b):
    vals = {(x["cur"], x["v"]) for x in a["amounts"]} & {(y["cur"], y["v"]) for y in b["amounts"]}
    return any(v % 100 != 0 and not weak_amount(v) for _, v in vals)


class UF:
    def __init__(self, items):
        self.p = {i: i for i in items}

    def find(self, x):
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[max(ra, rb)] = min(ra, rb)
        return min(ra, rb)


def _conflict(ids_a, ids_b):
    for role in sorted(CONFLICT_ID_ROLES):  # ordem fixa: o motivo não pode depender da semente de hash
        va = {v for r, v in ids_a if r == role}
        vb = {v for r, v in ids_b if r == role}
        if va and vb and not (va & vb):
            return f"{role}: {sorted(va)} x {sorted(vb)}"
    return None


def cluster(fos, ctx):
    ids = sorted((k for k in fos if not fos[k].get("hub")), key=lambda k: (fos[k]["avail"], fos[k]["mid"]))
    uf = UF(ids)
    group_ids = {k: set(fos[k]["ids"]) for k in ids}
    edges, ambiguous, related = [], [], []
    # índices para gerar pares candidatos (sem O(n^2))
    idx = defaultdict(set)
    for k in ids:
        f = fos[k]
        for a in f["amounts"]:
            if a["v"] >= 5000:
                idx[("v", a["cur"], a["v"])].add(k)
        for x in f["ids"]:
            idx[("id", x)].add(k)
        for x in f["cnpjs"]:
            idx[("cnpj", x)].add(k)
        for p in f["parties"]:
            idx[("p", p)].add(k)
        idx[("burst", ctx["burst"].get(f["mid"]))].add(k)
        if f["mid"] in ctx["reply"]:
            idx[("reply", min(f["mid"], ctx["reply"][f["mid"]]))].add(k)
        for role, pct in f["percents"]:
            idx[("pct",)].add(k)
    pairs = set()
    for key, members in idx.items():
        if len(members) > 60:
            continue
        ms = sorted(members)
        for i in range(len(ms)):
            for j in range(i + 1, len(ms)):
                pairs.add((ms[i], ms[j]))
    pct_holders = idx.get(("pct",), set())
    for p in pct_holders:
        for k in ids:
            if k != p:
                pairs.add(tuple(sorted((p, k))))
    for a, b in sorted(pairs):
        ind = link_indicators(fos[a], fos[b], ctx)
        st = strength(ind, fos[a], fos[b])
        if "serie" in ind:
            related.append({"a": a, "b": b, "motivo": ind["serie"], "ind": ind, "tipo": "serie_recorrente"})
            continue
        if not st:
            continue
        if st == "candidata" and "economico" in ind:
            related.append({"a": a, "b": b, "motivo": "valor idêntico sem identidade comprovada (candidata, não fundida): "
                            + ind["economico"][:160], "ind": ind, "tipo": "candidata_valor"})
        edges.append({"a": a, "b": b, "ind": ind, "st": st})
    bound = {}
    # série recorrente (mesma contraparte/valor em competências diferentes) veta a fusão também por CADEIA:
    # A~B e B~C não juntam A e C se A e C são parcelas diferentes da mesma série
    # só a recorrência ECONÔMICA (mesma contraparte E mesmo valor em datas distantes = parcelas); fases de uma mesma
    # operação com valores diferentes (adiantamento/saldo de importação) não são série
    serie = {(r["a"], r["b"]) for r in related if r.get("tipo") == "serie_recorrente" and "economico" in r.get("ind", {})
             and "parte" in r.get("ind", {})}
    serie |= {(b_, a_) for a_, b_ in serie}
    gmem = {k: {k} for k in ids}

    def serie_block(ra, rb):
        return next(((x, y) for x in gmem[ra] for y in gmem[rb] if (x, y) in serie), None)

    def multi(x):
        return x in fos and fos[x]["kind"] in MULTI_AMOUNT_KINDS and len({(am["cur"], am["v"]) for am in fos[x]["amounts"]}) >= 2

    def ekeys(e):
        ek = ctx.get("econ_keys", {})
        return ek.get((e["a"], e["b"])) or ek.get((e["b"], e["a"])) or set()

    def edge_ok(e):
        """Documento com vários valores só se liga a uma operação pelo(s) valor(es) que já o vincularam."""
        keys = ekeys(e)
        for x in (e["a"], e["b"]):
            if multi(x) and x in bound and (not keys or not (keys & bound[x])):
                return False
        return True
    ctx["_edge_ok"] = edge_ok
    for e in sorted(edges, key=lambda e: (e["st"] != "forte", -len(e["ind"]), e["a"], e["b"])):
        if e["st"] != "forte":
            continue
        ra, rb = uf.find(e["a"]), uf.find(e["b"])
        if ra == rb:
            continue
        if not edge_ok(e):
            related.append({"a": e["a"], "b": e["b"], "motivo": "documento com vários valores já vinculado por outro valor",
                            "ind": e["ind"], "tipo": "item_de_outro_valor"})
            continue
        cf = _conflict(group_ids[ra], group_ids[rb])
        if cf:
            related.append({"a": e["a"], "b": e["b"], "motivo": "conflito de identificador: " + cf, "ind": e["ind"]})
            continue
        sb = serie_block(ra, rb)
        if sb:
            related.append({"a": e["a"], "b": e["b"], "motivo": "fusão por cadeia juntaria parcelas diferentes de uma série recorrente",
                            "ind": e["ind"], "tipo": "serie_recorrente"})
            continue
        r = uf.union(ra, rb)
        group_ids[r] = group_ids[ra] | group_ids[rb]
        gmem[r] = gmem[ra] | gmem[rb]
        for x in (e["a"], e["b"]):
            if multi(x) and ekeys(e):
                bound.setdefault(x, set()).update(ekeys(e))
    # segunda passada: indícios agregados no nível de grupo (inclui segmento compartilhado)
    for _ in range(3):
        changed = False
        groups = defaultdict(set)
        for k in ids:
            groups[uf.find(k)].add(k)
        agg = {}
        for e in edges:
            ga, gb = uf.find(e["a"]), uf.find(e["b"])
            if ga == gb or not edge_ok(e):
                continue
            key = (min(ga, gb), max(ga, gb))
            agg.setdefault(key, {}).update({k: v for k, v in e["ind"].items()})
        seg_of = defaultdict(set)
        for g, ms in groups.items():
            for k in ms:
                seg_of[g].add(ctx["seg"].get(fos[k]["mid"]))
        cands = defaultdict(list)
        for (ga, gb), ind in agg.items():
            ind = dict(ind)
            if "conversa" not in ind and seg_of[ga] & seg_of[gb]:
                ind["conversa"] = "segmento de conversa compartilhado entre os grupos"
            if _group_strong(ind):
                cands[ga].append((gb, ind))
                cands[gb].append((ga, ind))
        for g, lst in sorted(cands.items()):
            if uf.find(g) != g:
                continue
            opts = [(h, ind) for h, ind in lst if uf.find(h) != g]
            if not opts:
                continue
            best = max(opts, key=lambda x: len(x[1]))
            ties = [o for o in opts if len(o[1]) == len(best[1]) and uf.find(o[0]) != uf.find(best[0])]
            if ties and len(groups.get(g, ())) == 1:
                ambiguous.append({"fo": sorted(groups.get(g, {g})), "opcoes": [uf.find(best[0])] + [uf.find(t[0]) for t in ties],
                                  "motivo": "mesma força de evidência para mais de um grupo"})
                continue
            h = uf.find(best[0])
            tg, th = _party_tokens([fos[k] for k in groups.get(g, ())]), _party_tokens([fos[k] for k in groups.get(h, ())])
            if tg and th and not (tg & th) and "identidade" not in best[1]:
                related.append({"a": g, "b": h, "motivo": "contrapartes diferentes entre os grupos", "ind": best[1],
                                "tipo": "contraparte_divergente"})
                continue
            cf = _conflict(group_ids[g], group_ids[h])
            if cf:
                related.append({"a": g, "b": h, "motivo": "conflito de identificador: " + cf, "ind": best[1]})
                continue
            if serie_block(g, h):
                related.append({"a": g, "b": h, "motivo": "fusão de grupos juntaria parcelas diferentes de uma série recorrente",
                                "ind": best[1], "tipo": "serie_recorrente"})
                continue
            r = uf.union(g, h)
            group_ids[r] = group_ids[g] | group_ids[h]
            gmem[r] = gmem[g] | gmem[h]
            edges.append({"a": g, "b": h, "ind": best[1], "st": "grupo"})
            changed = True
        if not changed:
            break
    groups = defaultdict(set)
    for k in ids:
        groups[uf.find(k)].add(k)
    return groups, edges, ambiguous, related


def absorb_messages(groups, edges, fos, ctx):
    """V1.1.1: mensagem de texto isolada com UM valor (instrução/menção) que coincide em valor exato (com centavos) e data,
    ou na mesma rajada/resposta, com UM único grupo documentado, é anexada a ele como CONTEXTO, sem fusão: não vira
    ponte entre operações (vínculo não transitivo). Com mais de um grupo possível, ou contraparte conflitante, nada é feito."""
    gof = {k: g for g, ms in groups.items() for k in ms}
    cands = defaultdict(set)
    for e in edges:
        if e["st"] != "candidata" or "economico" not in e["ind"]:
            continue
        conv = e["ind"].get("conversa", "")
        if not ("temporal" in e["ind"] or conv.startswith(("mesma rajada", "resposta direta"))):
            continue
        for k, o in ((e["a"], e["b"]), (e["b"], e["a"])):
            if k in fos and o in fos and _distinctive(e["ind"], fos[k], fos[o]):
                cands[k].add(gof.get(o))
    out = {}
    for k in sorted(cands):
        f = fos[k]
        g0 = gof.get(k)
        if f["kind"] != "mensagem_valor" or f.get("hub") or g0 is None or len(groups[g0]) != 1:
            continue
        if len({(x["cur"], x["v"]) for x in f["amounts"]}) > 2:
            continue
        tg = {g for g in cands[k] if g is not None and g != g0 and any(fos[m]["kind"] != "mensagem_valor" for m in groups[g])}
        if len(tg) != 1:
            continue
        g = tg.pop()
        tp, kp = _party_tokens([fos[m] for m in groups[g]]), _party_tokens([f])
        if tp and kp and not (tp & kp):
            continue
        out[k] = (g, "mensagem com o mesmo valor exato e mesma data/conversa de um único grupo documentado (contexto, sem fusão)")
    for k, (g, _) in out.items():
        groups.pop(gof[k], None)
        fos[k]["absorvido"] = g
    return out


# =============================================================== anexar mensagens semânticas
SEM_FIELDS = {"instrucao", "classificacao", "declaracao", "pergunta", "comunicacao", "finalidade"}
# referência a vários itens: não atribuível a uma obrigação única
CTX_PLURAL = re.compile(r"(?<![a-z])(?:essas|esses|estas|estes|todas|todos|ambas|ambos|as duas|os dois|as tres|os tres"
                        r"|(?:\d+|duas|dois|tres|quatro|cinco|seis) (?:boletos|guias|parcelas|contas|notas|faturas|titulos|pagamentos"
                        r"|transferencias|acordos|darfs|parcelamentos|impostos|lancamentos)"
                        r"|(?:os|as|esses|essas) (?:boletos|guias|parcelas|faturas|titulos|darfs|parcelamentos|impostos))(?![a-z])")
# palavras sem assunto próprio (verbos de rotina financeira, cortesia, tempo, pronomes): mensagem só com elas é
# referencialmente vazia ("Pagar", "Segue comprovante", "Já lancei") e pode ser contexto da evidência imediatamente anterior
CTX_STOP = set("""para pelo pela pelos pelas como quando onde qual quais isso isto esse essa este esta aqui agora hoje amanha ontem
depois antes ainda tambem mais menos muito pouco favor obrigado obrigada certo certinho beleza pode posso podemos vamos sera seria
estao temos tenho fazer feito feita pagar pago paga pagos pagas paguei pagamento pagamentos lancar lancado lancada lancados lancei
lancamento lancamentos segue seguem comprovante comprovantes boleto boletos guia guias nota notas fiscal fiscais fatura faturas banco
bancos conta contas valor valores empresa data vencimento vence venceu vencido vencida agendado agendada agendei agendar autorizado
autorizada autorizei autorizar aprovado aprovei aprovar transferencia transferir transferi deposito enviado enviada enviei enviar mandei
mandar anexo anexos abaixo acima sobre entao porque pois mesmo mesma outro outra cada todo toda dele dela nosso nossa voce voces
pessoal tarde noite manha semana sexta segunda terca quarta quinta sabado domingo confirma confirmar confirmado confirmei somente
apenas desse dessa deste desta nesse nessa neste nesta precisa preciso precisamos verificar verifica conferir confere olhar olha veja
saber sabe dinheiro reais total parcela referente referencia quanto quantos colocar coloca coloquei incluir incluido retirar tirar
pendente pendentes efetuado efetuada realizado realizada certinha tudo nada algum alguma isso ficou fica ficar falta faltam sim
serao seriam ativo ativos despesa despesas custo custos imobilizado consumo estoque operacional rapido possivel urgente urgencia
prioridade logo assim breve""".split())


def _conj_ar(s, s2=None):
    """Formas conjugadas de verbo regular em -ar (s = radical; s2 = radical antes de 'e': pagu-e, coloqu-e)."""
    s2 = s2 or s
    return ({s + e for e in ("o", "a", "as", "am", "amos", "ei", "ou", "ar", "ado", "ada", "ados", "adas", "ando", "aram",
                              "asse", "arei", "ara")} | {s2 + e for e in ("e", "em", "es", "ei")})


# corr-1.1.4: todas as formas dos verbos de rotina já listados (imperativo/subjuntivo "coloque", "pague", "lance" etc.):
# a lista acima trazia só algumas conjugações, e a forma ausente contava como assunto próprio
CTX_STOP |= set().union(*(_conj_ar(*v) for v in (("pag", "pagu"), ("lanc",), ("agend",), ("autoriz",), ("aprov",), ("confirm",),
                                                 ("verific", "verifiqu"), ("coloc", "coloqu"), ("retir",), ("tir",), ("efetu",),
                                                 ("realiz",), ("mand",), ("envi",), ("olh",), ("fic", "fiqu"))))
CTX_STOP |= {"transfiro", "transfere", "transferiu", "transfira", "transferido", "transferida", "confiro", "confere", "conferiu",
             "confira", "conferido", "conferida", "incluo", "inclui", "incluiu", "inclua", "incluida", "faco", "faca", "fazendo"}
# siglas e palavras capitalizadas de rotina que não nomeiam um assunto próprio
CTX_CAPS_OK = set("""pix ted doc darf gps das dae inss fgts irrf iss icms ipi csll cofins pis banco nfe nfse cnpj cpf boleto
sicredi sicoob bradesco itau caixa santander omie""".split()) - {"omie"}


def attach_collections(fos, groups, msgs=None):
    """Documentos-coleção (planilha, lista do ERP, extrato em imagem) não fundem operações: cada item
    com valor idêntico e distintivo corrobora a(s) operação(ões) correspondente(s)."""
    val_groups = defaultdict(set)
    span = {}
    for g, ms in groups.items():
        span[g] = (min(fos[k]["ts"] for k in ms), max(fos[k]["ts"] for k in ms))
        for k in ms:
            brl, fx = principal(fos[k])
            for a in (brl, fx):
                if a and not weak_amount(a["v"]):
                    val_groups[(a["cur"], a["v"])].add(g)

    def dist(g, t):
        lo, hi = span[g]
        if lo <= t <= hi:
            return 0
        return min(abs((_d(t) - _d(lo)).total_seconds()), abs((_d(t) - _d(hi)).total_seconds())) / 86400
    known = {t for f in fos.values() for p in f["parties"] for t in p.split() if len(t) >= 5 and t not in GENERIC_PARTY_TOKENS}
    gtok = {g: _party_tokens([fos[k] for k in ms]) for g, ms in groups.items()}

    gpar = {g: {p for k in ms for p in fos[k]["parties"]} for g, ms in groups.items()}
    # código de barras (DV conferido) da guia/boleto presente no documento-coleção (ex.: comprovante em lote): identidade
    gbar = {g: {v for k in ms for r, v in fos[k]["ids"] if r == "codigo_barras"} for g, ms in groups.items()}

    def line_toks(f, key):
        """Contraparte na LINHA do item (texto completo da unidade; o trecho curto do valor pode não alcançar o nome
        no início da linha): palavras de contraparte conhecida e partes rotuladas extraídas na mesma linha."""
        out_t, out_p = set(), set()
        out_d = set()
        units = ((msgs or {}).get(f["mid"]) or {}).get("_units") or {}
        for c in f["claims"]:
            if c["field"] == "valor" and c["amount_minor"] == key[1] and (c["currency"] or "BRL") == key[0]:
                txt = units.get(c["text_unit_id"])
                if txt is not None and c.get("span_start") is not None:
                    s0 = c["span_start"]
                    lo, hi = txt.rfind("\n", 0, s0) + 1, txt.find("\n", s0)
                    hi = hi if hi >= 0 else len(txt)
                    seg = txt[lo:hi]
                    out_p |= {x["value_norm"] for x in f["claims"] if x["field"] == "parte" and x["value_norm"]
                              and x["status"] in ("extraida", "validada") and x["role"] != "instituicao_bancaria"
                              and x["text_unit_id"] == c["text_unit_id"] and lo <= (x.get("span_start") or -1) < hi}
                    out_d |= {x["value_norm"] for x in f["claims"] if x["field"] == "data" and x["value_norm"]
                              and x["status"] in ("extraida", "validada", "candidata")
                              and x["role"] not in ("impressao", "chegada", "emissao")
                              and x["text_unit_id"] == c["text_unit_id"] and lo <= (x.get("span_start") or -1) < hi}
                else:
                    vo = c["value_original"] or ""
                    segs = (c["snippet"] or "").split("⏎")
                    seg = next((x for x in segs if vo and vo in x), "")
                out_t |= {t for t in re.findall(r"[a-z]{5,}", tn.norm(seg)) if t in known}
        return out_t, out_p, out_d

    gdates = {}
    for g, ms in groups.items():
        ds = set()
        for k in ms:
            ds |= {d for d in fo_dates(fos[k]) if d}
            ds.add(fos[k]["local_date"])
        gdates[g] = {d for d in ds if isinstance(d, str) and len(d) >= 10}

    def far_dates(g, line_dates):
        """Data da LINHA (vencimento/previsão/pagamento) a mais de 15 dias de qualquer data da operação: outra
        parcela/competência da mesma contraparte (aluguel, parcelamento), não esta obrigação."""
        if not line_dates or not gdates.get(g):
            return False
        try:
            return min(abs((datetime.strptime(a[:10], "%Y-%m-%d") - datetime.strptime(b[:10], "%Y-%m-%d")).days)
                       for a in line_dates for b in gdates[g]) > 15
        except ValueError:
            return False

    def peq(p, q):
        return p == q or _same_party(p, q) or (min(len(p.split()[0]), len(q.split()[0])) >= 3
                                               and (p.startswith(q + " ") or q.startswith(p + " ")))
    out = defaultdict(list)
    for k in sorted(fos, key=lambda x: (fos[x]["avail"], fos[x]["mid"])):
        f = fos[k]
        if not f.get("hub"):
            continue
        for key in sorted({(a["cur"], a["v"]) for a in f["amounts"]}):
            gs = [g for g in val_groups.get(key, set()) if dist(g, f["ts"]) <= 20]
            if not gs or weak_amount(key[1]):
                continue
            lt, lp, ld = line_toks(f, key)

            hbar = {v for r, v in f["ids"] if r == "codigo_barras"}

            def same(g):
                return bool((lt and gtok.get(g) and lt & gtok[g]) or any(peq(p, q) for p in lp for q in gpar.get(g, ()))
                            or (hbar and gbar.get(g) and hbar & gbar[g]))

            def differs(g):
                tok_diff = bool(lt and gtok.get(g) and not (lt & gtok[g]))
                par_diff = bool(lp and gpar.get(g) and not any(peq(p, q) for p in lp for q in gpar[g]))
                return (tok_diff or par_diff) and not same(g)
            # a linha do item cita contraparte diferente da do grupo: é item de outra obrigação
            gs = [g for g in gs if not differs(g) and not far_dates(g, ld)]
            if not gs:
                continue
            best = min(gs, key=lambda g: (dist(g, f["ts"]), g))  # item corrobora só a operação mais próxima no tempo
            base = []  # fundamento auditável da corroboração (o valor idêntico, sozinho, não basta)
            if lt and gtok.get(best) and lt & gtok[best]:
                base.append("contraparte na mesma linha (" + ", ".join(sorted(lt & gtok[best])[:4]) + ")")
            if any(peq(p, q) for p in lp for q in gpar.get(best, ())):
                base.append("parte rotulada na mesma linha")
            if hbar and gbar.get(best) and hbar & gbar[best]:
                base.append("código de barras com DV conferido")
            out[best].append((k, key, same(best), base))
    return out


def attach_semantics(msgs, claims, fos, groups, ctx, ids_sorted):
    fo_by_mid = {}
    for k, f in fos.items():
        if not f.get("hub") and not f.get("absorvido"):
            fo_by_mid.setdefault(f["mid"], k)
    for k, f in fos.items():
        if f.get("hub"):
            continue
        for r in f["reenvios"]:
            fo_by_mid[r] = k
    hub_mids = {f["mid"] for f in fos.values() if f.get("hub")} - set(fo_by_mid)
    group_of = {}
    for g, ms in groups.items():
        for k in ms:
            group_of[k] = g
    entity_tokens = defaultdict(set)  # token distintivo -> grupos
    for g, ms in groups.items():
        for k in ms:
            for p in fos[k]["parties"]:
                for t in p.split():
                    if len(t) >= 5 and ctx["party_tok_freq"].get(t, 0) <= 3:
                        entity_tokens[t].add(g)
    attached = defaultdict(list)
    pos = {mid: i for i, mid in enumerate(ids_sorted)}
    gvals = {g: {(a["cur"], a["v"]) for k in ms for a in fos[k]["amounts"]} for g, ms in groups.items()}
    gprinc = {g: {(a["cur"], a["v"]) for k in ms for a in fos[k]["amounts"] if a["role"] in PRINCIPAL_ROLES} or gvals[g]
              for g, ms in groups.items()}
    gwords = {g: {t for k in ms for p in fos[k]["parties"] for t in p.split() if len(t) >= 4}
              | {w for k in ms for w in fos[k]["purpose"] if len(w) >= 4} | {w for k in ms for pl in fos[k]["places"] for w in pl.split()}
              | {w for k in ms for w in re.findall(r"[a-z]{4,}", fos[k].get("text_norm") or "")}
              for g, ms in groups.items()}

    def ctx_ok(mid, g, anchor=None, explicit=False):
        """V1.1.1 (amostra 1): rajada/resposta não comprova, sozinha, que a mensagem trata DESTA operação.
        Devolve o nível do vínculo: "" (recusado), "contexto" ou "contexto_candidato" (corr-1.1.4: proximidade que
        sugere, mas não comprova; fica visível e não muda estado nem conta como identidade)."""
        own = {(c["currency"] or "BRL", c["amount_minor"]) for c in claims.get(mid, []) if c["field"] == "valor"
               and c["amount_minor"] and c["status"] in ("extraida", "validada")
               and c["role"] not in ("valor_aproximado", "valor_falado_sem_escala", "saldo_bancario")}
        if own and not (own & gvals[g]):
            return ""  # a mensagem traz valor(es) próprio(s) e nenhum é desta operação
        text = tn.norm(msgs[mid]["text_original"] or "")
        named = {gg for t, gs in entity_tokens.items() if re.search(r"(?<![a-z])" + t + r"(?![a-z])", text) for gg in gs}
        if named and g not in named:
            return ""  # cita a contraparte de OUTRA operação
        if CTX_PLURAL.search(text) and len(gprinc[g]) <= 1 and (not (own & gvals[g]) or len(own) >= 2):
            # refere-se a vários itens ("essas 3", "lance estes todos"): não é atribuível a uma obrigação única, nem
            # quando um dos vários valores da mensagem coincide com o desta operação (corr-1.1.4: valor coincidente
            # não é identidade)
            return ""
        if NAME_ONLY_RE.match(msgs[mid]["text_original"] or "") and not any(fos[k]["parties"] for k in groups[g]) \
                and not (anchor is not None and fos[anchor].get("hub")):
            return "contexto"  # só a razão social logo após documento sem contraparte: complementa o documento
        if anchor is not None and (_multi_item(fos[anchor]) or fos[anchor].get("hub")):
            return ""  # âncora é lista/resumo com vários itens: a resposta não diz a qual item se refere
        if not explicit and not (own & gvals[g]):
            words = {w for w in re.findall(r"[a-z]{4,}", text) if w not in CTX_STOP}
            caps = set()
            for sent in re.split(r"[.!?:\n]+", msgs[mid]["text_original"] or ""):
                toks_ = re.findall(r"[^\W\d_]{3,}", sent)
                caps |= {tn.norm(t) for i, t in enumerate(toks_) if (i > 0 and t[0].isupper()) or (t.isupper() and len(t) >= 3)}
            caps -= CTX_STOP | CTX_CAPS_OK
            if caps and not (caps & gwords[g]) and not (words & gwords[g]):
                return ""  # nomeia algo (nome próprio/sigla) que não aparece nesta operação
            if len(words - gwords[g]) >= 3 and not (words & gwords[g]):
                return ""  # tem assunto próprio (palavras de conteúdo) sem nada em comum com a operação
            # corr-1.1.4: proximidade (rajada/segmento) só comprova contexto de mensagem referencialmente vazia ou que
            # compartilhe assunto com a operação; com 1-2 palavras de assunto próprio e nada em comum, fica candidata
            if (words - gwords[g] - CTX_CAPS_OK) and not (words & gwords[g]):
                return "contexto_candidato"
        return "contexto"
    for mid in ids_sorted:
        if mid in ctx.get("absorbed_mids", ()) and mid not in fo_by_mid:
            continue  # já anexada (contexto não transitivo) à operação do documento correspondente
        cls = [c for c in claims.get(mid, []) if c["field"] in SEM_FIELDS or c["field"] in ("local",)]
        if mid in fo_by_mid:
            g = group_of[fo_by_mid[mid]]
            attached[g].append((mid, "objeto", "evidência financeira do próprio grupo"))
            continue
        if mid in hub_mids:
            continue  # documento-coleção (vários itens) só se liga pela LINHA do item (attach_collections), nunca como contexto
        if not cls and not (msgs[mid]["text_original"] or "").strip():
            continue
        target, why, level = None, None, "contexto"
        cand = None  # corr-1.1.4: vínculo só por proximidade, guardado caso nenhum caminho comprove contexto
        if mid in ctx["reply"] and ctx["reply"][mid] in fo_by_mid:
            an = fo_by_mid[ctx["reply"][mid]]
            lv = ctx_ok(mid, group_of[an], an, explicit=True)
            if not lv:
                continue  # resposta explícita, mas incompatível: não se procura outro alvo
            target, why, level = group_of[an], "resposta a evidência do grupo", lv
        if target is None:
            b = ctx["burst"].get(mid)
            i = pos[mid] - 1
            while i >= 0 and ctx["burst"].get(ids_sorted[i]) == b:
                if ids_sorted[i] in fo_by_mid:
                    an = fo_by_mid[ids_sorted[i]]
                    lv = ctx_ok(mid, group_of[an], an)
                    if lv == "contexto":
                        target, why = group_of[an], "mesma rajada do autor, logo após a evidência"
                    elif lv:
                        cand = (group_of[an], "mesma rajada do autor, logo após a evidência")
                    break
                i -= 1
        if target is None and cls:
            text = tn.norm(msgs[mid]["text_original"] or "")
            hits = {g for t, gs in entity_tokens.items() if re.search(r"(?<![a-z])" + t + r"(?![a-z])", text) for g in gs}
            s = ctx["seg"].get(mid)
            hits_seg = {g for g in hits if any(ctx["seg"].get(fos[k]["mid"]) == s for k in groups[g])}
            if len(hits_seg) == 1:
                g1 = hits_seg.pop()
                if ctx_ok(mid, g1, explicit=True):
                    target, why = g1, "menciona parte do grupo no mesmo segmento de conversa"
        if target is None and cls and any(c["field"] in ("declaracao", "instrucao") for c in cls):
            s = ctx["seg"].get(mid)
            t0 = msgs[mid]["ts_ms"]
            prev = nxt = None
            i = pos[mid] - 1
            while i >= 0 and ctx["seg"].get(ids_sorted[i]) == s and t0 - msgs[ids_sorted[i]]["ts_ms"] <= 600000:
                if ids_sorted[i] in fo_by_mid:
                    prev = group_of[fo_by_mid[ids_sorted[i]]]
                    break
                i -= 1
            i = pos[mid] + 1
            while i < len(ids_sorted) and ctx["seg"].get(ids_sorted[i]) == s and msgs[ids_sorted[i]]["ts_ms"] - t0 <= 300000:
                if ids_sorted[i] in fo_by_mid:
                    nxt = group_of[fo_by_mid[ids_sorted[i]]]
                    break
                i += 1
            if prev is not None and nxt is not None and prev == nxt:
                target, why = prev, "instrução/declaração entre evidências do mesmo grupo, no mesmo segmento"
            elif prev is not None and nxt is None:
                target, why = prev, "instrução/declaração logo após evidência do grupo, sem objeto concorrente"
            elif nxt is not None and prev is None:
                target, why = nxt, "instrução/declaração logo antes de evidência do grupo, sem objeto concorrente"
            if target is not None:
                lv = ctx_ok(mid, target)
                if lv == "contexto_candidato" and cand is None:
                    cand = (target, why)
                if lv != "contexto":
                    target = None
        if target is None and cand is not None:
            target, why, level = cand[0], cand[1] + " (só proximidade, sem assunto em comum: não comprova identidade)", \
                "contexto_candidato"
        if target is not None:
            attached[target].append((mid, level, why))
    return attached


# =============================================================== componentes e composição
def components(group, fos, msgs, claims, attached_mids):
    """Agrupa valores equivalentes (mesma moeda e valor) em componentes; dimensões separadas."""
    comps = {}
    sem = defaultdict(list)
    for mid in attached_mids:
        for c in claims.get(mid, []):
            if c["field"] in ("instrucao", "declaracao", "classificacao"):
                sem[mid].append(c)
    holders = defaultdict(set)
    for k in group:
        for a in fos[k]["amounts"]:
            holders[(a["cur"], a["v"])].add(k)
    for k in sorted(group, key=lambda k: (fos[k]["avail"], fos[k]["mid"])):
        f = fos[k]
        brl, fx = principal(f)
        if brl is None and fx is None:
            continue
        key = ("BRL", brl["v"]) if brl else (fx["cur"], fx["v"])
        if f["kind"] in MULTI_AMOUNT_KINDS:
            shared = [a for a in f["amounts"] if holders[(a["cur"], a["v"])] - {k}]
            if shared:  # documento com vários valores: o componente é o valor que o liga ao grupo
                shared.sort(key=lambda a: (a["cur"] != "BRL", -a["v"]))
                key = (shared[0]["cur"], shared[0]["v"])
        if f["kind"] in ("proforma_invoice", "commercial_invoice") and fx:
            key = (fx["cur"], fx["v"])
        comp = comps.setdefault(key, {"cur": key[0], "v": key[1], "fx": None, "fee": None, "fos": [], "kinds": set(),
                                      "dims": {k2: False for k2 in ("informado", "instruido", "autorizado", "agendado", "documentado",
                                                                    "transferencia_comprovada", "transferencia_relatada",
                                                                    "liquidacao_verificada", "lancado", "baixado", "conciliado")},
                                      "baixa_negada": False, "payee": set(), "accounts": set(), "dates": {}, "evid": [],
                                      "cnpjs": set(), "refs": set()})
        comp["fos"].append(k)
        comp["kinds"].add(f["kind"])
        comp["dims"]["informado"] = True
        if fx and key[0] == "BRL" and f["kind"] == "contrato_cambio":
            comp["fx"] = (fx["cur"], fx["v"])
            fees = [a for a in f["amounts"] if a["role"] == "tarifa" and a["cur"] == "BRL"]
            comp["fee"] = fees[0]["v"] if fees else None
        lvl = "documental" if f["doc_id"] else "declarado"
        if f.get("bank_pending"):
            comp["dims"]["agendado"] = True  # agendamento/pendência documentado: não comprova transferência
        elif f["kind"] in TRANSFER_DOCS and f["doc_id"]:
            comp["dims"]["transferencia_comprovada"] = True
        if f["kind"] in OBLIGATION_DOCS or f["kind"] == "contrato_cambio" or (f["kind"] in ERP_DOCS):
            comp["dims"]["documentado"] = True
        if f["kind"] in ERP_DOCS:
            comp["dims"]["lancado"] = True
        for d in f["dates"]:
            comp["dates"].setdefault(d["role"], d["d"])
        for p in f["parties"]:
            comp["payee"].add(p)
        for a in f["accounts"]:
            comp["accounts"].add(f"{a['role']}={a['v']}")
        comp["cnpjs"] |= set(f["cnpjs"])
        comp["refs"] |= {f"{r}={v}" for r, v in f["ids"]}
        comp["evid"].append({"mid": f["mid"], "tipo": f["kind"], "nivel": lvl, "disponivel_em": f["avail"]})
        for mid in [f["mid"]] + f["reenvios"]:
            for c in claims.get(mid, []):
                if c["field"] == "declaracao":
                    sem[mid].append(c)
    # instruções/declarações da rajada/resposta => componente do objeto mais próximo com mesmo valor ou único
    return comps, sem


def _subset_equal(values, target, maxn=12):
    vals = values[:maxn]
    best = []
    n = len(vals)
    for mask in range(1, 1 << n):
        s = sum(vals[i][1] for i in range(n) if mask >> i & 1)
        if s == target:
            best.append([vals[i][0] for i in range(n) if mask >> i & 1])
    return best


# =============================================================== operação
def build_operation(scope, g, group, fos, msgs, claims, occ, attached, ctx, cutoff, cfg):
    members = sorted(group, key=lambda k: (fos[k]["avail"], fos[k]["mid"]))
    kinds = [fos[k]["kind"] for k in members]
    allids = set()
    for k in members:
        allids |= fos[k]["ids"]
    anchor = None
    for role in ("invoice", "referencia_importacao", "solicitacao_numerario", "contrato"):
        v = sorted(v for r, v in allids if r == role)
        if v:
            anchor = (role, v[0])
            break
    if anchor is None:
        first = fos[members[0]]
        anchor = ("documento", str(first["doc_id"])) if first["doc_id"] else ("mensagem", str(msgs[first["mid"]]["origin_row_id"]))
    # identidade estável: primeira evidência financeira conhecida (não muda quando chega a âncora documental)
    first_fo = fos[members[0]]
    rid0 = msgs[first_fo["mid"]]["origin_row_id"]
    op_id = "OP-ENG-" + (_h(scope, "fo", rid0) if not first_fo.get("item") else _h(scope, "fo", rid0, "item", first_fo["item"])).upper()
    split = {}
    for k in members:
        if fos[k].get("item") is not None:
            split.setdefault(fos[k]["mid"], {}).update({c["id"]: c for c in fos[k]["claims"]})
    if split:
        claims = defaultdict(list, claims)
        for m_, cs in split.items():
            claims[m_] = sorted(cs.values(), key=lambda c: c["id"])
    parties = defaultdict(int)
    for k in members:
        for p in fos[k]["parties"]:
            parties[p] += 1
    att = attached.get(g, [])
    own_mids = {fos[k]["mid"] for k in members} | {r for k in members for r in fos[k]["reenvios"]}
    # corr-1.1.4: contexto só por proximidade é candidato: fica listado nas evidências e fora de estado, componentes,
    # achados, natureza, cronologia, lacunas e consolidação (não comprova identidade)
    cand_ctx = {m for m, t, _ in att if t == "contexto_candidato"} - own_mids - {m for m, t, _ in att if t != "contexto_candidato"}
    att_cand = [x for x in att if x[0] in cand_ctx]
    att = [x for x in att if x[0] not in cand_ctx]
    mids = sorted(own_mids | {m for m, _, _ in att}, key=lambda i: (msgs[i]["ts_ms"], i))
    cls_all = [c for m in mids for c in claims.get(m, [])]
    comps, sem = components(members, fos, msgs, claims, mids)
    for hk, key, pmatch, _base in ctx.get("collections", {}).get(g, []):
        if key in comps:
            hf = fos[hk]
            comps[key]["evid"].append({"mid": hf["mid"], "tipo": hf["kind"] + "_item",
                                       "nivel": "documental_colecao" if pmatch else "colecao_so_valor",
                                       "disponivel_em": hf["avail"], "contraparte_na_linha": pmatch})
            if not pmatch:
                continue  # valor coincidente sem a contraparte na linha não muda estado (lançado/previsto/transferido)
            if hf["kind"] in ERP_DOCS:
                comps[key]["dims"]["lancado"] = True
            elif hf["kind"] == "planilha_caixa" or any(str(x.get("method") or "").startswith("xlsx") for x in hf["claims"]):
                comps[key]["previsto_em_planilha"] = comps[key].get("previsto_em_planilha", []) + [msgs[hf["mid"]]["origin_row_id"]]
            elif (hf["kind"] == "extrato_bancario" or hf.get("lote")) and not hf.get("bank_pending") and pmatch:
                comps[key]["dims"]["transferencia_comprovada"] = True  # só com a contraparte na mesma linha do extrato/lote
    # corr-1.1.5: mensagem anexada só por proximidade (rajada/segmento), sem valor desta operação no próprio texto: pode
    # indicar algo a confirmar, mas não sustenta sozinha achado crítico (proximidade não comprova identidade)
    prox = {m for m, t, why in att if t == "contexto" and why.startswith(("mesma rajada", "instrução/declaração"))
            and not ({(c["currency"], c["amount_minor"]) for c in claims.get(m, []) if c["field"] == "valor" and c["amount_minor"]}
                     & set(comps))}
    # vincular instruções/declarações aos componentes
    for m in mids:
        mcl = claims.get(m, [])
        amounts = {(c["currency"], c["amount_minor"]) for c in mcl if c["field"] == "valor" and c["amount_minor"]}
        target_keys = [k for k in comps if k in amounts]
        if not target_keys:
            # sem valor: vale para o objeto anterior da rajada / resposta
            ref = ctx["reply"].get(m)
            b = ctx["burst"].get(m)
            cands = [fos[k] for k in members if fos[k]["mid"] == ref or ctx["burst"].get(fos[k]["mid"]) == b]
            for f in cands:
                brl, fx = principal(f)
                kk = ("BRL", brl["v"]) if brl else ((fx["cur"], fx["v"]) if fx else None)
                if f["kind"] in ("proforma_invoice", "commercial_invoice") and fx:
                    kk = (fx["cur"], fx["v"])
                if kk in comps:
                    target_keys.append(kk)
        for c in mcl:
            for kk in set(target_keys):
                comp = comps[kk]
                if c["field"] == "instrucao" and c["role"] in ("pagamento", "agendamento", "lancamento"):
                    comp["dims"]["instruido"] = True
                if c["field"] == "declaracao":
                    if c["role"] in ("pagamento_realizado", "localizado") and c["status"] == "extraida":
                        comp["dims"]["transferencia_relatada"] = True
                        comp.setdefault("relato_fontes", set()).add("proximidade" if m in prox else "conteudo")
                    if c["role"] == "lancado":
                        comp["dims"]["lancado"] = True
                    if c["role"] == "sem_baixa":
                        comp["baixa_negada"] = True
    # declarações gerais de 'sem baixa' / 'lançado' sobre o título ERP
    erp_keys = [k for k, cp in comps.items() if cp["kinds"] & ERP_DOCS]
    # V1.1.1: mensagem anexada só por proximidade no segmento ou menção de nome não muda estado (lançado/sem baixa)
    weak = {m for m, t, why in att if t == "contexto" and why.startswith(("instrução/declaração", "menciona parte"))}
    for c in [c for m in mids if m not in weak for c in claims.get(m, [])]:
        if c["field"] == "declaracao" and c["role"] == "sem_baixa":
            for k in erp_keys:
                comps[k]["baixa_negada"] = True
        if c["field"] == "declaracao" and c["role"] == "lancado":
            for k in erp_keys:
                comps[k]["dims"]["lancado"] = True
    # natureza: só evidências próprias; itens de planilha/lista que apenas corroboram não definem a natureza
    corrob_n = {m for m, t, _ in att if t in ("corroboracao", "candidata_valor")}
    cls_nat = [c for m in mids if m not in corrob_n for c in claims.get(m, [])]
    mids_nat = [m for m in mids if m not in corrob_n]
    nature = "financeira_outros"
    # corr-1.1.6: importação pelos TIPOS de documento (câmbio, invoice, numerário), não por dicionário de cidades
    if set(kinds) & {"contrato_cambio", "proforma_invoice", "commercial_invoice", "solicitacao_numerario"}:
        nature = "importacao"
    elif "guia_tributo" in kinds and "guia_tributo" in max((cp for cp in comps.values()), key=lambda cp: (cp["cur"] == "BRL", cp["v"]),
                                                           default={"kinds": set()})["kinds"]:
        nature = "tributo"
    elif set(kinds) & ERP_DOCS or set(kinds) & TRANSFER_DOCS or "boleto" in kinds:
        nature = "pagamento_fornecedor"
    elif any(c["field"] == "valor" and c["role"] == "desagio" for c in cls_nat) or \
            any(re.search(r"antecipa[cç][aã]o de (?:receb|duplicat|t[ií]tulo)|des[aá]gio" + _antecipacao_terms(), (msgs[m]["text_original"] or "").lower())
                for m in mids_nat):
        nature = "antecipacao_recebiveis"
    elif any(c["field"] == "instrucao" and c["role"] in ("pagamento", "agendamento") for c in cls_nat):
        nature = "pagamento_instruido"
    top_party = sorted(parties.items(), key=lambda x: (-x[1], x[0]))
    ref = dict(allids).get("invoice") or dict(allids).get("referencia_importacao")
    title = {"importacao": "Importação", "tributo": "Tributo", "pagamento_fornecedor": "Pagamento a fornecedor",
             "antecipacao_recebiveis": "Antecipação de recebíveis", "pagamento_instruido": "Pagamento instruído",
             "financeira_outros": "Movimento financeiro"}[nature]
    BANKISH = r"banco|bco|rendimento|sicredi|bradesco|itau|caixa|santander|inter\b"
    pref_parties = [p for k in members if fos[k]["kind"] in ("proforma_invoice", "commercial_invoice", "titulo_erp",
                                                            "boleto", "nota_fiscal") for p in sorted(fos[k]["parties"])]
    nm = next((p for p in pref_parties if not re.search(BANKISH, p)), None)
    if nm is None:
        nm = next((p for p, _ in top_party if not re.search(BANKISH, p)), None)
    ent = ctx.get("entities") or {}
    n2e, c2e, cnome = ent.get("nome_para_entidade", {}), ent.get("cnpj_para_entidade", {}), ent.get("cnpj_nome", {})
    op_cnpjs = sorted({x for k in members for x in fos[k]["cnpjs"]})
    SIGN = r"icp-brasil|o=icp|assinad[oa] digitalmente|certificado digital"
    signer = {c["value_norm"] for k in members for c in fos[k]["claims"]
              if c["field"] == "cnpj" and re.search(SIGN, (c.get("snippet") or "").lower())}
    payee_cnpjs = [x for x in op_cnpjs if x not in signer]
    if nm is None and nature != "tributo" and len(payee_cnpjs) == 1 and payee_cnpjs[0] in cnome:
        # nome ligado ao CNPJ em documento unitário (não adivinhado). Em tributo o CNPJ do documento pode ser do
        # contribuinte, do contador ou do órgão; CNPJ de assinatura digital é de quem assinou: nenhum vira título.
        title += " - " + cnome[payee_cnpjs[0]].upper() + " (por CNPJ)"
    else:
        title += " - " + (nm.upper() if nm else "contraparte final não identificada")
    op_entities = []
    for p, _n in top_party:
        if n2e.get(p):
            op_entities.append({"entidade": n2e[p], "nome": p, "base": "parte rotulada"})
        elif p in n2e:
            op_entities.append({"entidade": None, "nome": p, "base": "nome ligado a mais de um CNPJ: ambíguo"})
    for cn in op_cnpjs:
        if cn in c2e:
            op_entities.append({"entidade": c2e[cn], "cnpj": tn.fmt_cnpj(cn), "nome": cnome.get(cn),
                                "base": "CNPJ de assinatura digital (quem assinou)" if cn in signer else "CNPJ válido"})
    if ref:
        title += f" (ref. {ref})"
    # composição
    comp_list = []
    for i, (k, cp) in enumerate(sorted(comps.items(), key=lambda x: (min((fos[f]["avail"], fos[f]["mid"]) for f in x[1]["fos"]), x[0]))):
        role = "outro"
        ks = cp["kinds"]
        if "contrato_cambio" in ks:
            role = "remessa_cambio"
        elif "solicitacao_numerario" in ks:
            role = "numerario_despesas_importacao"
        elif ks & {"proforma_invoice", "commercial_invoice"}:
            role = "obrigacao_fornecedor_moeda_estrangeira"
        elif ks & ERP_DOCS:
            role = "titulo_erp"
        elif ks & TRANSFER_DOCS:
            role = "transferencia"
        elif ks & {"boleto", "guia_tributo", "nota_fiscal"}:
            role = "obrigacao_documento"
        elif ks == {"mensagem_valor"}:
            role = "valor_declarado"
        cp["role"] = role
        cid = f"{op_id}-C{_h(op_id, k[0], k[1])[:6]}"
        comp_list.append({"id": cid, "papel": role, "moeda": cp["cur"], "valor_minor": cp["v"],
                          "valor_fmt": tn.fmt_brl(cp["v"], cp["cur"]),
                          "cambio": ({"moeda": cp["fx"][0], "valor_minor": cp["fx"][1], "valor_fmt": tn.fmt_brl(cp["fx"][1], cp["fx"][0])}
                                     if cp["fx"] else None),
                          "tarifa_brl_minor": cp["fee"], "favorecido_chaves": sorted(cp["payee"]),
                          "contas_mascaradas": sorted(cp["accounts"]), "datas": cp["dates"],
                          "cnpjs_contraparte": sorted(cp.get("cnpjs", ())), "referencias": sorted(cp.get("refs", ())),
                          "situacao": dict(cp["dims"], baixa_negada_em_relato=cp["baixa_negada"]),
                          "previsto_em_planilha": cp.get("previsto_em_planilha", []),
                          "evidencias": cp["evid"], "tipos": sorted(cp["kinds"]), "grupo_correspondencia": cid,
                          **({"relato_so_por_proximidade": True} if cp.get("relato_fontes") == {"proximidade"} else {})})
    checks, findings = composition_and_findings(scope, op_id, comp_list, fos, members, msgs, claims, cls_all, occ, mids,
                                                cutoff, cfg, prox=prox)
    # dimensões da operação (agregadas, separadas)
    dims = {k2: any(cp["situacao"][k2] for cp in comp_list) for k2 in
            ("instruido", "autorizado", "agendado", "documentado", "transferencia_comprovada", "transferencia_relatada",
             "liquidacao_verificada", "lancado", "baixado", "conciliado")}
    dims["integralmente_conciliada"] = False
    # eventos
    events = timeline(op_id, members, fos, msgs, claims, mids)
    evidence = []
    strong_mids = {fos[k]["mid"] for k in members}
    for m in mids:
        hows = [(t, w) for mm, t, w in att if mm == m]
        # o vínculo mais forte prevalece; candidata_valor só quando é o único vínculo da mensagem
        how = next((h for h in hows if h[0] != "candidata_valor"), hows[0] if hows else ("objeto", "evidência financeira"))
        forca = "forte" if m in strong_mids else {"contexto": "contexto", "candidata_valor": "candidata_valor"}.get(how[0], "media")
        evidence.append({"mid": m, "origem_id": msgs[m]["origin_row_id"], "forca": forca,
                         "motivo": how[1], "disponivel_em": msgs[m]["available_at_utc"]})
    for m, _t, w in sorted(att_cand, key=lambda x: (msgs[x[0]]["ts_ms"], x[0])):
        evidence.append({"mid": m, "origem_id": msgs[m]["origin_row_id"], "forca": "contexto_candidato",
                         "motivo": w, "disponivel_em": msgs[m]["available_at_utc"]})
    gaps = gaps_for(mids, occ, msgs, fos, members, comp_list)
    corrob = {m for m, t, _ in att if t in ("corroboracao", "candidata_valor")}
    core_mids = [m for m in mids if m not in corrob] or mids
    # valor coincidente em lista (candidata_valor) não comprova identidade: não conta para consolidar
    cand_only = {e["mid"] for e in evidence if e["forca"] == "candidata_valor"}
    status = "consolidada" if any(fos[k]["doc_id"] for k in members) and len([m for m in mids if m not in cand_only]) >= 2 else "provisoria"
    last_event = max((e["data_efetiva"] for e in events if e.get("data_efetiva")), default=None)
    op = {"id": op_id, "scope": scope, "natureza": nature, "titulo": title, "ancora": {"tipo": anchor[0], "valor": anchor[1]},
          "status": status, "dimensoes": dims, "componentes": comp_list, "checagens": checks, "achados": findings,
          "eventos": events, "evidencias": evidence, "lacunas": gaps, "partes": [p for p, _ in top_party], "entidades": op_entities,
          "identificadores": sorted(f"{r}={v}" for r, v in allids),
          "primeira_evidencia": min(msgs[m]["available_at_utc"] for m in core_mids),
          "ultima_evidencia": max(msgs[m]["available_at_utc"] for m in core_mids), "ultimo_evento": last_event,
          "corte_conhecimento": cutoff, "motor": VERSION, "regras_claims": claims_rules_version()}
    return op


def composition_and_findings(scope, op_id, comps, fos, members, msgs, claims, cls_all, occ, mids, cutoff, cfg, prox=frozenset()):
    checks, findings = [], []
    now_local = tn.to_local(cutoff).date() if cutoff and cutoff < "9999" else tn.to_local(db.now_utc()).date()

    def fnd(rule, kind, mat, title, detail, action, basis):
        fid = "F-" + _h(op_id, rule, basis).upper()
        # impressão digital material: contagem de dias muda todo dia e não é fato novo; entra só a faixa do prazo
        fpd = {k: v for k, v in detail.items() if k != "dias_ate_data"}
        if isinstance(detail.get("dias_ate_data"), int):
            dd = detail["dias_ate_data"]
            fpd["faixa_prazo"] = "vencido" if dd < 0 else "iminente" if dd <= 1 else "futuro"
        findings.append({"id": fid, "regra": rule, "tipo": kind, "materialidade": mat, "titulo": title, "detalhe": detail,
                         "acao_proposta": action, "fingerprint": _h(op_id, rule, basis, json.dumps(fpd, sort_keys=True, default=str))})

    rem = [c for c in comps if c["papel"] == "remessa_cambio"]
    obl_fx = [c for c in comps if c["papel"] == "obrigacao_fornecedor_moeda_estrangeira"]
    numer = [c for c in comps if c["papel"] == "numerario_despesas_importacao"]
    erp = [c for c in comps if c["papel"] == "titulo_erp"]
    transf = [c for c in comps if c["papel"] == "transferencia"]
    # 1) composição em moeda estrangeira
    if rem and obl_fx:
        fx_parts = [(c["id"], c["cambio"]["valor_minor"]) for c in rem if c["cambio"] and c["cambio"]["moeda"] == obl_fx[0]["moeda"]]
        tot = obl_fx[0]["valor_minor"]
        s = sum(v for _, v in fx_parts)
        checks.append({"regra": "composicao_moeda_estrangeira", "resultado": "confere" if s == tot else "diverge",
                       "base": f"soma das remessas de câmbio ({' + '.join(tn.fmt_brl(v, obl_fx[0]['moeda']) for _, v in fx_parts)})"
                               f" = {tn.fmt_brl(s, obl_fx[0]['moeda'])} vs total do documento do fornecedor {tn.fmt_brl(tot, obl_fx[0]['moeda'])}",
                       "diferenca_minor": s - tot, "componentes": [i for i, _ in fx_parts] + [obl_fx[0]["id"]]})
        if s != tot:
            fnd("composicao_moeda_estrangeira_diverge", "divergencia", "acao_necessaria",
                "Remessas de câmbio não somam o total do documento do fornecedor",
                {"soma_remessas": tn.fmt_brl(s, obl_fx[0]["moeda"]), "total_documento": tn.fmt_brl(tot, obl_fx[0]["moeda"])},
                "Conferir parcelas pendentes, estornos ou documento revisado.", f"{s}-{tot}")
    # 2) composição nominal em BRL vs título ERP
    disb = [c for c in rem + numer] + [c for c in transf if not any(c["valor_minor"] == r["valor_minor"] for r in rem + numer)]
    if erp and disb:
        e = erp[0]
        tot = sum(c["valor_minor"] for c in disb)
        diff = tot - e["valor_minor"]
        subsets = _subset_equal([(c["id"], c["valor_minor"]) for c in disb], e["valor_minor"],
                                cfg["correlacao"]["subconjunto_max_componentes"])
        base = " + ".join(f"{tn.fmt_brl(c['valor_minor'])} ({c['papel']})" for c in disb)
        checks.append({"regra": "composicao_nominal_vs_titulo_erp", "resultado": "confere" if diff == 0 else "diferenca_nominal",
                       "base": f"composição nominal reconstruída {base} = {tn.fmt_brl(tot)} vs título ERP {tn.fmt_brl(e['valor_minor'])}",
                       "diferenca_minor": diff, "subconjunto_exato": subsets[:3],
                       "ressalva": "bases distintas (desembolsos nominais x valor registrado no ERP); diferença NÃO é declarada erro"})
        if diff != 0:
            fnd("diferenca_nominal_titulo_composicao", "divergencia", "acao_necessaria",
                f"Diferença nominal de {tn.fmt_brl(abs(diff))} entre composição reconstruída e título ERP",
                {"composicao_reconstruida": tn.fmt_brl(tot), "titulo_erp": tn.fmt_brl(e["valor_minor"]),
                 "diferenca": tn.fmt_brl(diff), "componentes": base,
                 "evidencia_contra": "nenhum subconjunto dos componentes soma exatamente o título" if not subsets else "existe subconjunto exato",
                 "ressalva": "comparação entre bases distintas; pode haver tarifa, variação cambial, tributo ou custo não incluído"},
                "Esclarecer a base do título (valor fiscal x desembolso) antes de baixa ou pagamento; não alterar sem fonte ERP/extrato.",
                f"{tot}-{e['valor_minor']}")
    # 3) classificação instruída x categoria ERP
    instr_cls = [c for c in cls_all if c["field"] == "classificacao"]
    cats = [fos[k]["category"] for k in members if fos[k]["category"]]
    if instr_cls and cats:
        wanted = sorted({c["role"] for c in instr_cls})
        got = cats[0]
        if got["cls"] not in wanted and "ativo" in wanted:
            so_prox3 = all(c["source_message_id"] in prox for c in instr_cls)  # corr-1.1.5: base declarada
            fnd("classificacao_instruida_diverge_erp", "divergencia", "acao_necessaria",
                "Classificação instruída (ativo) difere da categoria registrada no ERP",
                {"instruido": wanted, "mensagens_instrucao": sorted({msgs[c['source_message_id']]['origin_row_id'] for c in instr_cls}),
                 "categoria_erp": got["text"], "classe_categoria": got["cls"], "status_leitura_categoria": got["status"],
                 **({"base_so_por_proximidade": True} if so_prox3 else {})},
                ("Confirmar que a instrução de classificação (ligada só por proximidade) refere-se a esta operação; depois, "
                 if so_prox3 else "") + "Propor revisão da categoria no ERP por quem tem alçada; motor não altera lançamentos.",
                got["text"])
    # 4) título ERP em aberto com desembolsos comprovados/relatados => risco de pagamento em duplicidade
    for e in erp:
        prev_d = e["datas"].get("previsao_pagamento") or e["datas"].get("vencimento") or e["datas"].get("data_mencionada")
        proven = [c for c in comps if c["situacao"]["transferencia_comprovada"] and c is not e]
        reported = [c for c in comps if c["situacao"]["transferencia_relatada"] and c is not e and c not in proven]
        paid_stmt = any(c["field"] == "declaracao" and c["role"] == "pagamento_realizado" for c in cls_all)
        # corr-1.1.5: relato/declaração vindos só de mensagem anexada por proximidade não sustentam, sozinhos, alerta crítico
        paid_cont = any(c["field"] == "declaracao" and c["role"] == "pagamento_realizado" and c["source_message_id"] not in prox
                        for c in cls_all)
        so_prox4 = not proven and not paid_cont and all(c.get("relato_so_por_proximidade") for c in reported)
        if (proven or reported or paid_stmt) and not e["situacao"]["baixado"]:
            days = (date.fromisoformat(prev_d) - now_local).days if prev_d else None
            lim = cfg["materialidade"]
            mat = "informativo"
            if days is not None and 0 <= days <= lim["dias_prazo_critico"]:
                mat = "critico"
            elif days is not None and 0 <= days <= lim["dias_prazo_acao"]:
                mat = "acao_necessaria"
            elif days is not None and days < 0:
                mat = "acao_necessaria"
            if e.get("previsto_em_planilha") and mat == "informativo":
                mat = "acao_necessaria"  # título programado na planilha de caixa
            if so_prox4 and mat == "critico":
                mat = "acao_necessaria"
            fnd("titulo_aberto_com_desembolso_previo", "risco", mat,
                "Título ERP em aberto para operação com desembolsos já comprovados/relatados: risco de pagamento em duplicidade",
                {"titulo": e["valor_fmt"], "previsao_ou_vencimento": prev_d, "dias_ate_data": days,
                 "baixa_negada_em_relato": e["situacao"]["baixa_negada_em_relato"],
                 "desembolsos_comprovados": [f"{c['valor_fmt']} ({c['papel']})" for c in proven],
                 "desembolsos_so_relatados": [f"{c['valor_fmt']} ({c['papel']})" for c in reported],
                 "declaracao_de_pagamento_em_audio_ou_texto": paid_stmt,
                 "programado_em_planilha_de_caixa_msgs": e.get("previsto_em_planilha", []),
                 **({"base_so_por_proximidade": True} if so_prox4 else {})},
                ("Confirmar se o relato de pagamento (ligado só por proximidade) refere-se a este título; " if so_prox4 else "")
                + "Não pagar o título sem antes reconciliar com extrato/ERP; avaliar baixa ou ajuste por quem tem alçada.",
                f"{e['id']}-{prev_d}")
    # 5) instrução sem comprovante
    for c in comps:
        s = c["situacao"]
        if s["instruido"] and not s["transferencia_comprovada"] and c["papel"] not in ("titulo_erp", "obrigacao_fornecedor_moeda_estrangeira"):
            fnd("instrucao_sem_comprovante", "lacuna", "informativo",
                f"Instrução de pagamento/lançamento sem comprovante documental ({c['valor_fmt']})",
                {"componente": c["id"], "papel": c["papel"], "transferencia_relatada": s["transferencia_relatada"]},
                "Anexar comprovante bancário ou extrato para confirmar a saída.", c["id"])
    # 6) remessa comprovada sem liquidação cambial verificada
    for c in rem:
        if c["situacao"]["transferencia_comprovada"] and not c["situacao"]["liquidacao_verificada"]:
            fnd("liquidacao_cambial_nao_verificada", "lacuna", "informativo",
                f"TED para a instituição de câmbio comprovada ({c['valor_fmt']}); liquidação ao fornecedor não verificada",
                {"componente": c["id"], "cambio": c["cambio"]},
                "Obter contrato de câmbio liquidado/SWIFT se necessário à conciliação.", c["id"])
    # 7) conta do título sem validação
    for k in members:
        f = fos[k]
        if f["kind"] in ERP_DOCS:
            names = [a for a in f["accounts"] if a["role"] == "conta_erp_nome"]
            if names:
                outs = sorted({a["v"] for kk in members for a in fos[kk]["accounts"] if fos[kk]["kind"] in TRANSFER_DOCS
                               and a["role"] == "conta_corrente"})
                fnd("conta_titulo_nao_validada", "lacuna", "informativo",
                    "Conta registrada no título ERP sem validação contra a conta de saída dos comprovantes",
                    {"conta_no_titulo": names[0]["orig"], "leitura": names[0]["status"],
                     "contas_de_saida_nos_comprovantes": outs or ["nenhum comprovante no grupo"],
                     "ressalva": "nome de conta não é vinculado a comprovante sem fonte ERP/extrato"},
                    "Validar no ERP a conta corrente/categoria contábil do título.", names[0]["orig"])
    # 8) campos críticos inconclusivos
    for k in members:
        for c in fos[k]["inconclusive"]:
            if c["field"] in ("valor", "data"):
                fnd("campo_critico_inconclusivo", "lacuna", "informativo",
                    f"Campo crítico ilegível/inconclusivo: {c['role']} = '{c['value_original']}'",
                    {"mensagem": msgs[c["source_message_id"]]["origin_row_id"], "motivo": c["status_reason"]},
                    "Conferir na fonte original; o motor não completa o campo.", f"{c['id']}")
    # 9) possível pagamento duplicado (dois comprovantes de mesmo valor e favorecido)
    tr = [fos[k] for k in members if fos[k]["kind"] in TRANSFER_DOCS and fos[k]["doc_id"]]
    for i in range(len(tr)):
        for j in range(i + 1, len(tr)):
            a, b = principal(tr[i])[0], principal(tr[j])[0]
            if a and b and a["v"] == b["v"] and (tr[i]["cnpjs"] & tr[j]["cnpjs"] or tr[i]["parties"] & tr[j]["parties"]):
                ida = {v for r, v in tr[i]["ids"] if r in ("autenticacao", "controle_transferencia")}
                idb = {v for r, v in tr[j]["ids"] if r in ("autenticacao", "controle_transferencia")}
                if ida != idb:
                    fnd("pagamento_duplicado_potencial", "risco", "critico",
                        f"Dois comprovantes distintos de {tn.fmt_brl(a['v'])} ao mesmo favorecido",
                        {"mensagens": [msgs[tr[i]["mid"]]["origin_row_id"], msgs[tr[j]["mid"]]["origin_row_id"]]},
                        "Verificar no extrato se houve saída duplicada e pedir estorno se confirmado.", f"{tr[i]['mid']}-{tr[j]['mid']}")
    # 10) instruções contraditórias
    roles = {c["role"] for c in cls_all if c["field"] == "instrucao"}
    if "pagamento" in roles and ("cancelamento" in roles or "estorno" in roles):
        fnd("instrucao_contraditoria", "divergencia", "acao_necessaria", "Instruções contraditórias (pagar x cancelar/estornar)",
            {"instrucoes": sorted(roles)}, "Confirmar a instrução vigente com o responsável antes de executar.", ",".join(sorted(roles)))
    cl_roles = {c["role"] for c in cls_all if c["field"] == "classificacao"}
    if "ativo" in cl_roles and "custo_despesa" in cl_roles and not cats:
        fnd("classificacao_contraditoria", "divergencia", "informativo", "Classificações diferentes citadas para a mesma operação",
            {"classificacoes": sorted(cl_roles)}, "Confirmar a classificação contábil vigente.", ",".join(sorted(cl_roles)))
    # 11) mídia indispensável ausente
    miss = [msgs[m]["origin_row_id"] for m in mids if (occ.get(m) or {}).get("availability") in ("ausente", "ilegivel", "alterado")]
    if miss:
        fnd("midia_indisponivel", "lacuna", "informativo", f"{len(miss)} mídia(s) da operação indisponível(is) para leitura",
            {"mensagens": miss}, "Reenviar/obter os arquivos originais se forem necessários à conciliação.", ",".join(map(str, miss)))
    # 12) transcrições divergentes (áudio): números diferentes entre leitura local e preexistente
    for m in mids:
        units = defaultdict(set)
        for c in claims.get(m, []):
            if c["unit_kind"] in ("transcricao_local", "transcricao_preexistente") and c["field"] == "valor":
                units[c["unit_kind"]].add(c["value_norm"])
        if len(units) == 2 and units["transcricao_local"] != units["transcricao_preexistente"]:
            fnd("transcricoes_divergentes", "lacuna", "informativo", "Números divergentes entre transcrições do mesmo áudio",
                {"mensagem": msgs[m]["origin_row_id"], "local": sorted(units["transcricao_local"]),
                 "preexistente": sorted(units["transcricao_preexistente"])},
                "Ouvir o áudio original; valores de áudio permanecem candidatos.", str(m))
    # integridade: cada componente conta uma vez
    checks.append({"regra": "sem_dupla_contagem", "resultado": "ok",
                   "base": f"{len(comps)} componente(s) por grupo de correspondência (mesma moeda e valor = 1 componente)"})
    return checks, findings


def timeline(op_id, members, fos, msgs, claims, mids):
    ev = []
    kind_map = {"contrato_cambio": ("documento", "Câmbio contratado"), "proforma_invoice": ("documento", "Invoice do fornecedor"),
                "commercial_invoice": ("documento", "Invoice"), "solicitacao_numerario": ("documento", "Solicitação de numerário"),
                "comprovante_ted": ("transferencia", "Comprovante de TED"), "comprovante_pix": ("transferencia", "Comprovante de Pix"),
                "comprovante_pagamento": ("transferencia", "Comprovante de pagamento"), "titulo_erp": ("lancamento", "Título no ERP"),
                "lista_titulos_erp": ("lancamento", "Título em lista do ERP"), "boleto": ("documento", "Boleto"),
                "guia_tributo": ("documento", "Guia de tributo"), "nota_fiscal": ("documento", "Nota fiscal"),
                "mensagem_valor": ("relato", "Mensagem com valor")}
    for k in members:
        f = fos[k]
        kind, label = kind_map.get(f["kind"], ("documento", f["kind"]))
        eff = None
        for role in ("transferencia", "pagamento", "registro", "emissao", "data_documento"):
            d = next((x["d"] for x in f["dates"] if x["role"] == role), None)
            if d:
                eff = d
                break
        brl, fx = principal(f)
        val = " | ".join(x for x in [tn.fmt_brl(brl["v"]) if brl else None, tn.fmt_brl(fx["v"], fx["cur"]) if fx else None] if x)
        ev.append({"tipo": kind, "resumo": f"{label} {val}".strip(), "data_efetiva": eff or f["local_date"],
                   "conhecido_em": f["avail"], "mensagem": msgs[f["mid"]]["origin_row_id"], "autor": f["author"],
                   "nivel": "documental" if f["doc_id"] else "declarado"})
    labels = {("instrucao", "pagamento"): "Instrução de pagamento", ("instrucao", "lancamento"): "Instrução de lançamento",
              ("instrucao", "agendamento"): "Instrução de agendamento", ("instrucao", "baixa"): "Pedido/menção de baixa",
              ("instrucao", "cancelamento"): "Instrução de cancelamento", ("instrucao", "estorno"): "Instrução de estorno",
              ("classificacao", "ativo"): "Classificação instruída: ativo", ("declaracao", "sem_baixa"): "Relato: título sem baixa",
              ("declaracao", "lancado"): "Relato: lançamento feito", ("declaracao", "pagamento_realizado"): "Relato: pagamento já realizado",
              ("declaracao", "nao_localizado"): "Relato: pagamento não localizado", ("declaracao", "localizado"): "Relato: pagamento localizado",
              ("declaracao", "correcao_realizada"): "Relato: correção realizada", ("pergunta", "pergunta"): "Questionamento",
              ("comunicacao", "manifestacao_leitura"): "Registro de comunicação (manifestação sobre leitura das informações)"}
    member_mids = {fos[k]["mid"] for k in members}
    for m in mids:
        for c in claims.get(m, []):
            lab = labels.get((c["field"], c["role"]))
            if not lab:
                continue
            kind = {"instrucao": "instrucao", "classificacao": "instrucao", "declaracao": "relato", "pergunta": "questionamento",
                    "comunicacao": "comunicacao"}[c["field"]]
            if kind == "instrucao" and c["role"] == "baixa":
                kind = "relato"
            lvl = {"declarado": "declarado", "transcricao_preexistente": "audio_transcricao_preexistente",
                   "transcricao_local": "audio_transcricao_local"}.get(c["evidence_level"], c["evidence_level"])
            ev.append({"tipo": kind, "resumo": lab, "data_efetiva": _local_date(msgs[m]["ts_event_utc"]),
                       "conhecido_em": msgs[m]["available_at_utc"], "mensagem": msgs[m]["origin_row_id"],
                       "autor": msgs[m]["author_name"], "nivel": lvl, "trecho": (c["snippet"] or "")[:160]})
    seen, out = set(), []
    for e in sorted(ev, key=lambda e: (e["conhecido_em"], e["mensagem"], e["tipo"])):
        key = (e["tipo"], e["resumo"], e["mensagem"])
        if key not in seen:
            seen.add(key)
            out.append(e)
    return out


def gaps_for(mids, occ, msgs, fos, members, comps):
    g = []
    for m in mids:
        o = occ.get(m)
        if o and o["availability"] != "disponivel":
            g.append({"tipo": "midia_" + o["availability"], "mensagem": msgs[m]["origin_row_id"], "motivo": o["reason"]})
        elif o and o.get("read_status") in ("sem_texto",):
            g.append({"tipo": "imagem_sem_texto", "mensagem": msgs[m]["origin_row_id"],
                      "motivo": "conteúdo visual não textual não interpretado; consulta GPT sob demanda se relevante"})
        elif o and o.get("read_status") in ("pendente", "falha", "parcial"):
            g.append({"tipo": "leitura_" + o["read_status"], "mensagem": msgs[m]["origin_row_id"], "motivo": "extração local não concluída"})
    if not any(c["situacao"]["conciliado"] for c in comps):
        g.append({"tipo": "conciliacao_nao_verificada", "motivo": "sem extrato bancário e sem exportação ERP autorizados no motor"})
    return g


# =============================================================== execução
def compute(c, cfg, scope, cutoff=None):
    msgs, claims, occ = load(c, scope, cutoff)
    ids_sorted, burst, seg, reply = conversation(msgs, cfg)
    fos, own = build_fos(msgs, claims, occ)
    ent = entities.resolve(claims, own)
    amount_freq = defaultdict(int)
    party_freq = defaultdict(int)
    party_tok = defaultdict(int)
    for f in fos.values():
        if f.get("hub"):
            continue  # coleções não tornam um valor 'comum'
        for k in {(a["cur"], a["v"]) for a in f["amounts"]}:
            amount_freq[k] += 1
        for p in f["parties"]:
            party_freq[p] += 1
            for t in set(p.split()):
                party_tok[t] += 1
    for f in fos.values():
        f["parties_distintas"] = {p for p in f["parties"] if _distinct_party_name(p, party_freq, party_tok)}
    kw_df = defaultdict(int)
    for mid, cls in claims.items():
        for w in {w for cl in cls if cl["field"] == "finalidade" for w in (cl["value_norm"] or "").split()}:
            kw_df[w] += 1
    amount_times = defaultdict(list)
    seen_doc_val = set()
    for f in fos.values():
        if not f.get("hub"):
            for k in {(a["cur"], a["v"]) for a in f["amounts"]}:
                if k[1] % 100 != 0 and not weak_amount(k[1]):
                    # valor com centavos: a frequência conta DOCUMENTOS distintos; mensagens que voltam a citar a mesma
                    # guia/boleto não tornam o valor 'comum' (só valores redondos contam todas as menções)
                    if not f["doc_id"] or (f["doc_id"], k) in seen_doc_val:
                        continue
                    seen_doc_val.add((f["doc_id"], k))
                amount_times[k].append(f["ts"])
    ctx = {"burst": burst, "seg": seg, "reply": reply, "amount_freq": amount_freq, "party_freq": party_freq, "amount_times": amount_times,
           "kw_df": kw_df, "party_tok_freq": party_tok, "entities": ent}
    # finalidade/classificação de mensagens da mesma rajada enriquecem o objeto (contexto para vínculo)
    by_burst = defaultdict(list)
    for mid in ids_sorted:
        by_burst[burst[mid]].append(mid)
    own_city = _own_city()
    for f in fos.values():
        for mid in by_burst[burst[f["mid"]]]:
            for cl in claims.get(mid, []):
                if cl["field"] == "finalidade":
                    f["purpose"] |= set((cl["value_norm"] or "").split())
                if cl["field"] == "classificacao":
                    f["purpose"].add("cls_" + cl["role"])
                if cl["field"] == "local" and cl["value_norm"] not in own_city:
                    f["places"].add(cl["value_norm"])
    groups, edges, ambiguous, related = cluster(fos, ctx)
    absorbed = absorb_messages(groups, edges, fos, ctx)
    ctx["absorbed_mids"] = {fos[k]["mid"] for k in absorbed}
    ctx["collections"] = attach_collections(fos, groups, msgs)
    ctx["hub_mids"] = {fos[k]["mid"] for k in fos if fos[k].get("hub")}
    attached = attach_semantics(msgs, claims, fos, groups, ctx, ids_sorted)
    for k, (g, why) in absorbed.items():
        attached[g].append((fos[k]["mid"], "contexto", why))
    for g, items in ctx["collections"].items():
        for k, key, pm, base in items:
            attached[g].append((fos[k]["mid"], "corroboracao" if pm else "candidata_valor",
                                f"item de {fos[k]['kind']} com valor idêntico {tn.fmt_brl(key[1], key[0])} (documento-coleção)"
                                + ("; " + "; ".join(base) if pm and base else "")
                                + ("" if pm else "; sem contraparte confirmada na linha: não comprova identidade nem muda estado")))
    ops = []
    cut = cutoff or db.now_utc()
    for g, members in groups.items():
        op = build_operation(scope, g, members, fos, msgs, claims, occ, attached, ctx, cut, cfg)
        op["_vinculos"] = [{"a": msgs[fos[e["a"]]["mid"]]["origin_row_id"] if e["a"] in fos else e["a"],
                            "b": msgs[fos[e["b"]]["mid"]]["origin_row_id"] if e["b"] in fos else e["b"],
                            "forca": e["st"], "indicios": e["ind"]}
                           for e in edges if (e["a"] in members or e["b"] in members) and e["st"] in ("forte", "grupo", "media")]
        ops.append(op)
    amb = []
    for a in ambiguous:
        amb.append({"objetos": [msgs[fos[k]["mid"]]["origin_row_id"] for k in a["fo"]], "motivo": a["motivo"]})
    rel = [{"a": msgs[fos[r["a"]]["mid"]]["origin_row_id"] if r["a"] in fos else r["a"],
            "b": msgs[fos[r["b"]]["mid"]]["origin_row_id"] if r["b"] in fos else r["b"], "motivo": r["motivo"],
            "tipo": r.get("tipo", "conflito_identificador")} for r in related]
    op_of_mid = {}
    for op in ops:
        for e in op["evidencias"]:
            if e["forca"] not in ("candidata_valor", "contexto_candidato"):
                op_of_mid[e["origem_id"]] = op["id"]
    rel_ops, seen_rel = [], set()
    for r in rel:
        if r["a"] in op_of_mid and r["b"] in op_of_mid and op_of_mid[r["a"]] != op_of_mid[r["b"]]:
            pa, pb = sorted((op_of_mid[r["a"]], op_of_mid[r["b"]]))
            if (pa, pb, r["tipo"]) in seen_rel:
                continue
            seen_rel.add((pa, pb, r["tipo"]))
            rel_ops.append({"op_a": pa, "op_b": pb, "motivo": r["motivo"], "tipo": r["tipo"]})
    from . import imports
    rec = imports.reconcile_ops(c, scope, ops, cutoff)
    # fila de ambiguidades no nível de operação (decisão humana; nada disso funde operações)
    op_amb = []
    for a in amb:
        op_amb.append({"kind": "objeto_com_mais_de_um_grupo", "subject": ",".join(map(str, a["objetos"])), "detail": a})
    for r in rel_ops:
        if r["tipo"] == "candidata_valor":
            op_amb.append({"kind": "vinculo_candidato", "subject": f"{r['op_a']} x {r['op_b']}",
                           "detail": {"operacoes": [r["op_a"], r["op_b"]], "motivo": r["motivo"]}})
    for op in ops:
        for cp in op.get("componentes", []):
            if cp.get("conciliacao_candidatas"):
                op_amb.append({"kind": "conciliacao_candidata", "subject": cp["id"],
                               "detail": {"operacao": op["id"], "componente": cp["id"], "valor": cp["valor_fmt"],
                                          "candidatas": cp["conciliacao_candidatas"]}})
    return {"operacoes": ops, "ambiguidades": amb, "relacionadas": rel_ops, "entidades": ent, "ambiguidades_operacao": op_amb,
            "estatisticas": {"mensagens": len(msgs), "objetos_financeiros": len(fos), "operacoes": len(ops),
                             "vinculos": len(edges), "ambiguidades": len(amb),
                             "colecoes": sum(1 for f in fos.values() if f.get("hub")), "conciliacao": rec,
                             "entidades": len(ent["entidades"]), "ambiguidades_operacao": len(op_amb)}}


def _op_fingerprint(op):
    core = {k: op[k] for k in ("natureza", "titulo", "status", "dimensoes", "componentes", "checagens")}
    # achados entram pela impressão digital material (sem a contagem de dias, que muda sozinha)
    core["achados"] = sorted((a["id"], a["materialidade"], a.get("fingerprint", "")) for a in op.get("achados", []))
    core["evid"] = sorted(e["origem_id"] for e in op["evidencias"])
    return hashlib.sha256(json.dumps(core, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def run(c, cfg, scope, knowledge_cutoff=None):
    """Recalcula a camada derivada do escopo (transação única) e versiona operações alteradas.
    Fonte e evidências originais permanecem intactas; histórico (operation_version) é preservado."""
    from . import thematic
    if claims_desatualizadas(c, scope):
        # trava: sem claims da versão vigente a correlação marcaria todas as operações como superadas
        raise RuntimeError(f"claims_desatualizadas: o escopo {scope} tem claims de versão anterior a {claims_rules_version()};"
                           " rode o comando claims antes de correlate (nada foi alterado)")
    res = compute(c, cfg, scope, knowledge_cutoff)
    them = thematic.compute(c, cfg, scope, knowledge_cutoff, used_mids={e["mid"] for op in res["operacoes"] for e in op["evidencias"]})
    allops = res["operacoes"] + them["operacoes"]
    now = db.now_utc()
    cut = knowledge_cutoff or now
    stats = {"novas": 0, "alteradas": 0, "inalteradas": 0, "superadas": 0}
    c.execute("BEGIN")
    try:
        prev = {r["id"]: dict(r) for r in c.execute("SELECT id, fingerprint, version, status FROM operation WHERE scope=?", (scope,))}
        current = set()
        prev_evid = defaultdict(set)
        for r in c.execute("SELECT oe.operation_id, oe.source_message_id FROM operation_evidence oe JOIN operation o ON o.id=oe.operation_id"
                           " WHERE o.scope=? AND oe.strength='forte'", (scope,)):
            prev_evid[r[0]].add(r[1])
        # linhagem (fundida_em) só por evidência FORTE em comum: corroboração de lista ou contexto compartilhado não
        # torna uma operação sucessora de outra
        new_evid = {op["id"]: {e["mid"] for e in op["evidencias"] if e["forca"] == "forte"} for op in allops}
        c.execute("DELETE FROM operation_evidence WHERE operation_id IN (SELECT id FROM operation WHERE scope=?)", (scope,))
        c.execute("DELETE FROM financial_component WHERE operation_id IN (SELECT id FROM operation WHERE scope=?)", (scope,))
        c.execute("DELETE FROM operation_event WHERE operation_id IN (SELECT id FROM operation WHERE scope=?)", (scope,))
        # vínculos de linhagem (fundida_em e sucessão rejeitada) são histórico e nunca são recalculados nem removidos
        c.execute("DELETE FROM operation_link WHERE kind NOT IN ('fundida_em', 'sucessao_rejeitada_sem_evidencia_forte')"
                  " AND op_a IN (SELECT id FROM operation WHERE scope=?)", (scope,))
        for op in allops:
            fp = _op_fingerprint(op)
            current.add(op["id"])
            p = prev.get(op["id"])
            ver = 1 if not p else (p["version"] + (1 if p["fingerprint"] != fp or p["status"] == "superada" else 0))
            summary = json.dumps({k: v for k, v in op.items()}, ensure_ascii=False, default=str)
            if not p:
                c.execute("""INSERT INTO operation(id, scope, nature, title, anchor_kind, anchor_value, status, dimensions_json, summary_json,
                             first_evidence_utc, last_evidence_utc, last_event_date, version, fingerprint, created_utc, updated_utc)
                             VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                          (op["id"], scope, op["natureza"], op["titulo"], op["ancora"]["tipo"], op["ancora"]["valor"], op["status"],
                           json.dumps(op["dimensoes"]), summary, op["primeira_evidencia"], op["ultima_evidencia"], op["ultimo_evento"],
                           1, fp, now, now))
                stats["novas"] += 1
            else:
                c.execute("""UPDATE operation SET nature=?, title=?, status=?, dimensions_json=?, summary_json=?, first_evidence_utc=?,
                             last_evidence_utc=?, last_event_date=?, version=?, fingerprint=?, superseded_by=NULL, updated_utc=? WHERE id=?""",
                          (op["natureza"], op["titulo"], op["status"], json.dumps(op["dimensoes"]), summary, op["primeira_evidencia"],
                           op["ultima_evidencia"], op["ultimo_evento"], ver, fp, now if ver != p["version"] else
                           c.execute("SELECT updated_utc FROM operation WHERE id=?", (op["id"],)).fetchone()[0], op["id"]))
                stats["alteradas" if ver != p["version"] else "inalteradas"] += 1
            if not p or ver != p["version"]:
                c.execute("INSERT OR IGNORE INTO operation_version(operation_id, version, snapshot_json, knowledge_cutoff_utc, reason, created_utc)"
                          " VALUES(?,?,?,?,?,?)", (op["id"], ver, summary, cut, "nova" if not p else "mudanca_material", now))
            for e in op["evidencias"]:
                c.execute("INSERT OR REPLACE INTO operation_evidence(operation_id, source_message_id, strength, reasons_json, available_at_utc)"
                          " VALUES(?,?,?,?,?)", (op["id"], e["mid"], e["forca"], json.dumps({"motivo": e["motivo"]}, ensure_ascii=False),
                                                 e["disponivel_em"]))
            for comp in op.get("componentes", []):
                c.execute("""INSERT OR REPLACE INTO financial_component(id, operation_id, role, currency, amount_minor, fx_currency, fx_amount_minor,
                             fee_minor, payee, account_masked, effective_date, situation_json, match_group, evidence_json, known_at_utc)
                             VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                          (comp["id"], op["id"], comp["papel"], comp["moeda"], comp["valor_minor"],
                           (comp["cambio"] or {}).get("moeda"), (comp["cambio"] or {}).get("valor_minor"), comp["tarifa_brl_minor"],
                           ", ".join(comp["favorecido_chaves"]), ", ".join(comp["contas_mascaradas"]),
                           comp["datas"].get("transferencia") or comp["datas"].get("vencimento"), json.dumps(comp["situacao"]),
                           comp["grupo_correspondencia"], json.dumps(comp["evidencias"], ensure_ascii=False),
                           min(e["disponivel_em"] for e in comp["evidencias"])))
            for ev in op.get("eventos", []):
                c.execute("INSERT OR IGNORE INTO operation_event(operation_id, kind, effective_date, known_at_utc, source_message_id, summary, evidence_level)"
                          " VALUES(?,?,?,?,?,?,?)", (op["id"], ev["tipo"], ev.get("data_efetiva"), ev["conhecido_em"], ev["mensagem"],
                                                       ev["resumo"], ev["nivel"]))
            for f in op.get("achados", []):
                old = c.execute("SELECT first_seen_utc, fingerprint FROM finding WHERE id=?", (f["id"],)).fetchone()
                c.execute("""INSERT INTO finding(id, scope, operation_id, rule_id, rule_version, kind, materiality, title, detail_json, proposed_action,
                             state, first_seen_utc, updated_utc, knowledge_cutoff_utc, fingerprint) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                             ON CONFLICT(id) DO UPDATE SET materiality=excluded.materiality, title=excluded.title, detail_json=excluded.detail_json,
                             proposed_action=excluded.proposed_action, state='aberto', updated_utc=CASE WHEN finding.fingerprint<>excluded.fingerprint
                             THEN excluded.updated_utc ELSE finding.updated_utc END, knowledge_cutoff_utc=excluded.knowledge_cutoff_utc,
                             fingerprint=excluded.fingerprint""",
                          (f["id"], scope, op["id"], f["regra"], VERSION, f["tipo"], f["materialidade"], f["titulo"],
                           json.dumps(f["detalhe"], ensure_ascii=False, default=str), f["acao_proposta"], "aberto", now, now, cut, f["fingerprint"]))
        live_findings = {f["id"] for op in allops for f in op.get("achados", [])}
        for r in c.execute("SELECT id FROM finding WHERE scope=? AND state='aberto'", (scope,)).fetchall():
            if r["id"] not in live_findings:
                c.execute("UPDATE finding SET state='superado', updated_utc=? WHERE id=?", (now, r["id"]))
        for oid, p in prev.items():
            if oid not in current and p["status"] != "superada":
                best = max(new_evid.items(), key=lambda kv: len(kv[1] & prev_evid.get(oid, set())), default=(None, set()))
                succ = best[0] if best[0] and best[1] & prev_evid.get(oid, set()) else None
                c.execute("UPDATE operation SET status='superada', superseded_by=?, updated_utc=? WHERE id=?", (succ, now, oid))
                if succ:
                    c.execute("INSERT OR IGNORE INTO operation_link(op_a, op_b, kind, reasons_json, created_utc) VALUES(?,?,?,?,?)",
                              (oid, succ, "fundida_em", json.dumps({"evidencias_em_comum": len(best[1] & prev_evid[oid])}), now))
                c.execute("INSERT OR IGNORE INTO operation_version(operation_id, version, snapshot_json, knowledge_cutoff_utc, reason, created_utc)"
                          " VALUES(?,?,?,?,?,?)", (oid, p["version"] + 1, json.dumps({"status": "superada"}), cut,
                                                   "sem evidência suficiente no recálculo / fundida", now))
                c.execute("UPDATE operation SET version=version+1 WHERE id=?", (oid,))
                stats["superadas"] += 1
        repair = _repair_lineage(c, scope, new_evid, now)
        for r in res["relacionadas"]:
            c.execute("INSERT OR IGNORE INTO operation_link(op_a, op_b, kind, reasons_json, created_utc) VALUES(?,?,?,?,?)",
                      (r["op_a"], r["op_b"], r.get("tipo", "relacionada_sem_fusao"), json.dumps({"motivo": r["motivo"]}, ensure_ascii=False), now))
        ent_stats = entities.persist(c, scope, res["entidades"], res["ambiguidades_operacao"], now)
        db.set_meta(c, f"ultima_correlacao_{scope}", now)
        c.execute("COMMIT")
    except Exception:
        c.execute("ROLLBACK")
        raise
    stats.update(res["estatisticas"])
    stats["operacoes_tematicas"] = len(them["operacoes"])
    stats["entidades"] = ent_stats
    stats["linhagem_reparada"] = repair
    return stats


def _strong_from_snapshot(c, op_id):
    for (sj,) in c.execute("SELECT snapshot_json FROM operation_version WHERE operation_id=? ORDER BY version DESC", (op_id,)):
        try:
            d = json.loads(sj)
        except ValueError:
            continue
        if "evidencias" in d:
            return {e["mid"] for e in d["evidencias"] if e.get("forca") == "forte"}
    return set()


def _repair_lineage(c, scope, new_evid, now):
    """Reparo idempotente do histórico: vínculo 'fundida_em' cuja sucessora não tem evidência forte em comum com a
    operação superada é reclassificado (nada é apagado) e a operação fica superada sem sucessora."""
    n = 0
    rows = c.execute("""SELECT l.op_a, l.op_b FROM operation_link l JOIN operation o ON o.id=l.op_a
                        WHERE o.scope=? AND l.kind='fundida_em'""", (scope,)).fetchall()
    for op_a, op_b in rows:
        old = _strong_from_snapshot(c, op_a)
        new = new_evid.get(op_b) if op_b in new_evid else _strong_from_snapshot(c, op_b)
        if old & (new or set()):
            continue
        c.execute("UPDATE OR IGNORE operation_link SET kind='sucessao_rejeitada_sem_evidencia_forte' WHERE op_a=? AND op_b=? AND kind='fundida_em'",
                  (op_a, op_b))
        c.execute("UPDATE operation SET superseded_by=NULL, updated_utc=? WHERE id=? AND superseded_by=?", (now, op_a, op_b))
        n += 1
    return n
