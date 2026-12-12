"""Extração de fatos (claims) por regras versionadas: valores, datas, identificadores,
CNPJ, partes, contas (mascaradas), percentuais, tipo de documento, instruções,
classificações, declarações, finalidade, locais e manifestações de comunicação.

Nada é inventado: cada claim guarda trecho, posição, método, regra, nível de
evidência e status. Áudio => sempre 'candidata'. OCR sem consenso => 'inconclusiva'.
"""
import json
import re
from datetime import datetime

import hashlib

from . import config, db, ocr, textnorm as tn

RULES_VERSION = "claims-1.1.15"  # versão das regras; a versão gravada inclui a assinatura dos locais privados


def rules_version():
    """Versão efetiva gravada nas claims: regras + assinatura dos locais da configuração privada (mudou o
    arquivo privado => claims reextraídas no próximo ciclo, sem dado privado no código)."""
    sig = _private_places_sig()
    return RULES_VERSION + ("+cfg" + sig if sig else "")

# ----------------------------------------------------------------- rótulos -> papéis
AMOUNT_LABELS = [
    (r"valor\s+total", "valor_total"), (r"valor\s+m\.?\s?e\.?", "valor_moeda_estrangeira"),
    (r"valor\s+m\.?\s?n\.?", "valor_moeda_nacional"), (r"valor\s+a\s+transferir", "valor_transferencia"),
    (r"valor\s+(?:da\s+)?transfer[eê]ncia|valor\s+transferido", "valor_transferencia"),
    (r"valor\s+pago|valor\s+do\s+pagamento", "valor_pago"), (r"valor\s+da\s+conta", "valor_titulo"),
    (r"valor\s+do\s+(?:documento|boleto|t[ií]tulo)|valor\s+cobrado", "valor_documento"),
    (r"valor\s+fob|\bfob\b", "fob"), (r"valor\s+frete", "frete"), (r"valor\s+seguro", "seguro"),
    (r"valor\s+cif", "cif"), (r"tarifa", "tarifa"), (r"valor\s+iof", "iof"), (r"total\s+geral", "total_geral"),
    (r"\d{1,3}\s?%\s*(?:final\s+payment|balance|saldo)", "parcela_final"),
    (r"\d{1,3}\s?%\s*(?:advance|adiantamento|sinal|entrada)", "parcela_adiantamento"),
    (r"total\s*\(?(?:usd|r\$|brl)?\)?", "total"), (r"l[ií]quidos?", "valor_liquido"), (r"des[aá]gio", "desagio"),
    (r"saldo", "saldo"), (r"valor", "valor"),
]
DATE_LABELS = [
    (r"previs[aã]o\s+de\s+pagamento", "previsao_pagamento"), (r"vencimento|venc\.?|vence", "vencimento"),
    (r"data\s+da\s+transfer[eê]ncia", "transferencia"), (r"data\s+do\s+pagamento|data\s+de\s+pagamento|pago\s+em", "pagamento"),
    (r"data\s+de\s+emiss[aã]o|emiss[aã]o", "emissao"), (r"data\s+de\s+registro", "registro"),
    (r"impresso\s+.*?\bem", "impressao"), (r"chegada", "chegada"), (r"\bdate\b|\bdata\b", "data_documento"),
]
ID_PATTERNS = [
    ("invoice", re.compile(r"(?i)invoice\s*(?:#|n[ºo°.]?|number|no\.?)\s*[:：]?\s*([A-Z0-9][A-Z0-9\-/]{3,})")),
    ("nf", re.compile(r"(?i)\b(?:NFs?|NF-?e|notas?\s+fisca(?:l|is)|nota\s+fiscal)\b\s*(?:n[ºo°.]?\s*)?[:：]?\s*((?:\d{1,9}(?:\s*,\s*|\s+e\s+|\s*/\s*)?)+)")),
    ("solicitacao_numerario", re.compile(r"(?i)nr\.?\s*solicita[cç][aã]o\s*[:：]?\s*(\d{3,})")),
    ("referencia_importacao", re.compile(r"(?i)\bN/?\s?Ref\.?\s*[:：]?\s*([0-9]{3,}[-/0-9A-Z]*-IMP|[0-9]{3,}-[0-9]{2,}/[0-9]{2}[-A-Z]*)")),
    ("di", re.compile(r"(?i)\bN[ºo°]?\s*DI\s*[:：]?\s*(\d{2}/?\d{7}-?\d)")),
    ("mawb", re.compile(r"(?i)\bMAWB(?:/MBL)?\s*[:：]?\s*(\d{8,})")),
    ("hawb", re.compile(r"(?i)\bHAWB(?:/BL)?\s*[:：]?\s*([A-Z0-9]{6,})")),
    ("controle_transferencia", re.compile(r"(?i)n[uú]mero\s+de\s+controle\s*[:：]?\s*(\d{6,})")),
    ("autenticacao", re.compile(r"(?i)autentica[cç][aã]o(?:\s+eletr[oô]nica)?\s*[:：]?\s*([0-9A-F]{4}(?:\.[0-9A-F]{4}){3,})")),
    ("linha_digitavel", re.compile(r"(\d{5}\.?\d{5}\s?\d{5}\.?\d{6}\s?\d{5}\.?\d{6}\s?\d\s?\d{14})")),
    ("e2e_pix", re.compile(r"\b(E\d{8}\d{12}[A-Za-z0-9]{11})\b")),
    ("contrato", re.compile(r"(?i)contrato\s*(?:de\s+c[aâ]mbio\s*)?(?:n[ºo°.]?|#)\s*[:：]?\s*([A-Z0-9][A-Z0-9\-/.]{3,})")),
]
PARTY_LABELS = [
    # comprovante Pix/TED: banco do pagador/destinatário é intermediário, não contraparte; o destinatário é o favorecido
    (r"institui[cç][aã]o\s+d[oa]\s+(?:pagador|destinat[aá]rio|recebedor|favorecido|benefici[aá]rio)", "instituicao_bancaria"),
    (r"(?:nome\s+d[oa]\s+)?destinat[aá]rio|recebedor", "favorecido"),
    (r"favorecido\s*/\s*fornecedor", "fornecedor"), (r"beneficiary\s+name", "beneficiario"),
    (r"favorecido", "favorecido"), (r"fornecedor(?:\s*\(nome fantasia\))?", "fornecedor"), (r"benefici[aá]rio", "beneficiario"),
    (r"cliente", "cliente"), (r"associado", "pagador"), (r"pagador", "pagador"), (r"institui[cç][aã]o", "instituicao"),
    (r"company", "empresa_documento"), (r"emitente|raz[aã]o social", "emitente"),
]
ACCOUNT_LABELS = [
    (r"conta\s+(?:de\s+)?origem|conta\s+(?:de\s+)?d[eé]bito", "conta_origem"),
    (r"conta\s+corrente", "conta_corrente"), (r"conta\s+destino", "conta_destino"), (r"cooperativa(?:/ag[eê]ncia)?", "agencia"),
    (r"ag[eê]ncia", "agencia"), (r"beneficiary\s+account\s+number", "conta_beneficiario"), (r"chave\s+pix", "chave_pix"),
]
GUIA_SIG = r"\bdarf\b|documento de arrecada|\bgfd\b|\bgps\b|simples nacional|guia de recolhimento"
BOLETO_SIG = r"linha digit[aá]vel|representa[cç][aã]o num[eé]rica|ficha de compensa[cç][aã]o|\d{5}\.\d{5}\s\d{5}\.\d{6}"
LIST_SIG = (r"arraste uma ou mais colunas|ja passou da data de vencimento|precisam ser pagas hoje"
            r"|(?:atrasadas|vencem hoje|a vencer)\s+\S{0,3}\s*\d{1,3}\s+[\d.]+,\d{2}")
# grade do Omie sem a faixa "arraste uma ou mais colunas" (cabeçalho de colunas da lista de títulos)
LIST_SIG += r"|fornecedor\s*nome\s*fantasia[\s\S]{0,160}valor\s*da\s*conta"
# tela de autorizações pendentes/expiradas do internet banking: lista de várias transações (coleção, não pagamento)
BANK_AUTH_SIG = (r"autoriza[cç][oõ]es\s+vencimento\s+tipo\s+estado\s+valor|situa[cç][aã]o da autoriza[cç][aã]o"
                 r"|transa[cç][oõ]es? pendentes? de autoriza[cç][aã]o")
CASH_SHEET_SIG = r"posi[cç][aã]o di[aá]ria de caixa"
PROOF_SIG = (r"comprovante|valor pago|data (?:do|de) pagamento|pagamento (?:efetuado|realizado)|transa[cç][aã]o (?:efetuada|realizada)"
             r"|id da transa|\be2e\b|end to end")
DOC_RULES = [
    ("contrato_cambio", lambda t: (re.search(r"valor\s+m\.?\s?e\.?", t) and re.search(r"\bvet\b|valor efetivo total", t))
     or re.search(r"opera[cç][aã]o de c[aâ]mbio foi contratada", t)),
    ("proforma_invoice", lambda t: re.search(r"proforma\s+invoice|pro-?forma", t)),
    ("solicitacao_numerario", lambda t: re.search(r"solicita[cç][aã]o\s+(?:de\s+)?numer[aá]rio", t)),
    ("comprovante_ted", lambda t: re.search(r"\bted\b", t) and re.search(r"valor a transferir|autentica[cç][aã]o|n[uú]mero de controle", t)),
    # Guia ou boleto A PAGAR (com QR Code Pix ou "autenticação mecânica" em branco) não é comprovante:
    # sem palavra de prova de pagamento, a cobrança é classificada antes das regras de comprovante.
    # captura de LISTA de títulos (grade do Omie, app "Atrasadas/Vencem hoje"): coleção, nunca objeto da operação
    ("lista_autorizacoes_bancarias", lambda t: re.search(BANK_AUTH_SIG, t)),
    ("lista_titulos_erp", lambda t: re.search(LIST_SIG, t)),
    # planilha de posição diária de caixa cita DARF/GPS nas linhas: é coleção, não guia
    ("planilha_caixa", lambda t: re.search(CASH_SHEET_SIG, t)),
    ("guia_tributo", lambda t: re.search(GUIA_SIG, t) and not re.search(PROOF_SIG, t)),
    ("boleto", lambda t: re.search(BOLETO_SIG, t) and not re.search(PROOF_SIG, t)),
    ("comprovante_pix", lambda t: re.search(r"\bpix\b", t) and re.search(
        r"comprovante|id da transa|e2e|end to end|transa[cç][aã]o (?:efetuada|realizada)|pix (?:enviado|realizado|efetuado)", t)),
    ("comprovante_pagamento", lambda t: re.search(r"comprovante de pagamento|pagamento (?:efetuado|realizado|agendado)", t)),
    ("titulo_erp", lambda t: re.search(r"contas a pagar", t) and re.search(r"previs[aã]o de pagamento|categoria", t)),
    ("titulo_erp_receber", lambda t: re.search(r"contas a receber", t) and re.search(r"previs[aã]o|categoria", t)),
    ("boleto", lambda t: re.search(r"linha digit[aá]vel|\d{5}\.\d{5}\s\d{5}\.\d{6}", t)),
    ("guia_tributo", lambda t: re.search(r"\bdarf\b|documento de arrecada|\bgfd\b|\bfgts\b|\bgps\b|simples nacional", t)),
    ("nota_fiscal", lambda t: re.search(r"danfe|nfs-?e|nota fiscal (?:eletr|de servi)", t)),
    ("commercial_invoice", lambda t: re.search(r"commercial invoice|\binvoice\b", t)),
    ("lista_titulos_erp", lambda t: re.search(r"\b(?:a vencer|avencer|vencid[oa]|vence hoje)\b.*\d{2}/\d{2}/\d{4}.*\d,\d{2}", t)),
    ("extrato_bancario", lambda t: re.search(r"\bextrato\b", t) and re.search(r"\bsaldo\b", t)),
    ("planilha_caixa", lambda t: re.search(r"posi[cç][aã]o di[aá]ria de caixa|fluxo de caixa|\bpdc\b", t)),
    ("relatorio_fiscal", lambda t: re.search(r"situa[cç][aã]o fiscal|certid[aã]o", t)),
    ("orcamento", lambda t: re.search(r"or[cç]amento|proposta comercial|quotation", t)),
    ("ordem_servico", lambda t: re.search(r"ordem de servi[cç]o", t)),
    ("contrato", lambda t: re.search(r"\bcl[aá]usula\b|\bcontratante\b", t)),
]
INSTRUCTION_RULES = [
    ("pagamento", r"\b(pagar|pague|paga a|pagamento hoje|fazer a ted|faz(?:er)? o pix|coloque essa ted|coloca essa ted|transferir|transfira|sobe a folha|subir a folha|p[oõ]e (?:no banco|pra pagar))\b"),
    ("agendamento", r"\b(agendar|agende|agenda (?:pra|para)|lan[cç]a(?:r)? pra (?:pagamento|amanh[aã])|lance pra pagamento|programar|deixar programado)\b"),
    ("lancamento", r"\b(lan[cç]ar|lance|lan[cç]a|pode lan[cç]ar|cadastrar|cadastre|incluir no omie)\b"),
    ("baixa", r"\b(dar baixa|d[aá] baixa|baixar o t[ií]tulo|fazer a baixa)\b"),
    ("cancelamento", r"\b(cancelar|cancela|cancele|n[aã]o pagar|n[aã]o pague|suspender o pagamento)\b"),
    ("estorno", r"\b(estornar|estorne|devolver o valor|pedir estorno)\b"),
    ("remocao", r"\b(tira a|tira o|tirar a|tirar o|retire)\b"),
    ("envio_documento", r"\b(envie|enviar|mande|manda|encaminhe|me passa|passa os dados)\b"),
]
URGENCY = r"\b(hoje|urgente|o mais r[aá]pido poss[ií]vel|agora|vence hoje|imediat)"
CLASS_RULES = [
    ("ativo", r"\b(ativo|ativos|imobilizado|aquisi[cç][aã]o de ativos?|ser[aã]o ativos|lan[cç]ar como ativos?)\b"),
    ("adiantamento", r"\badiantamento(?: a| de)? fornecedor"),
    ("custo_despesa", r"\b(despesa|custo|material aplicado)\b"),
]
ERP_CATEGORY_CLASS = [(r"ativo|imobilizad|equipamento|m[aá]quina", "ativo"),
                      (r"material aplicado|custo|despesa|servi[cç]o", "custo_despesa"),
                      (r"adiantamento", "adiantamento")]
STATEMENT_RULES = [
    ("pagamento_realizado", r"\b(j[aá] foi pag[oa]|j[aá] paguei|foi pag[oa]|pagamento (?:feito|realizado|efetuado)|paguei|j[aá] (?:est[aá] )?pago)\b"),
    ("sem_baixa", r"\b(falta dar baixa|sem baixa|n[aã]o tem baixa|n[aã]o foi baixad[oa]|em aberto no omie)\b"),
    ("lancado", r"\b(lancei|foi lan[cç]ad[oa]|est[aá] lan[cç]ad[oa]|lan[cç]amento feito)\b"),
    ("nao_localizado", r"\b(n[aã]o localizei|n[aã]o encontrei|n[aã]o achei|n[aã]o consegui (?:encontrar|achar|localizar)|n[aã]o aparece|n[aã]o tem nenhum)\b"),
    ("localizado", r"\b(achei|localizei|encontrei|bateu)\b"),
    ("correcao_realizada", r"\b(j[aá] corrigi|corrigi|foi corrigid[oa]|ajustei)\b"),
    ("cancelado", r"\b(foi cancelad[oa]|cancelei|cancelamento (?:feito|confirmado))\b"),
    ("estornado", r"\b(foi estornad[oa]|estornei|estorno (?:feito|recebido))\b"),
    ("recebido", r"\b(recebi|recebemos|caiu na conta|foi recebid[oa])\b"),
]
COMMUNICATION_RULES = [("manifestacao_leitura", r"\b(ningu[eé]m l[eê]|ningu[eé]m leu|ningu[eé]m responde|ningu[eé]m viu)\b")]
# Locais (claims de "local"): o código NÃO contém dicionário de cidades. A única fonte é a configuração privada
# (cidade_sede e locais_operacionais da empresa, fora do repositório), usada como contexto de "local comum".
# A identidade de uma operação não depende de local: contraparte, identificadores e valores fazem o vínculo, e a
# natureza "importação" vem dos tipos de documento (claims-1.1.15 / corr-1.1.6).
_PLACES_CACHE = {}


def _private_places():
    priv = config.privada()
    return sorted({tn.norm(str(x)).strip() for x in priv["cidade_sede"] + priv["locais_operacionais"] if str(x).strip()})


def _private_places_sig():
    pp = _private_places()
    return hashlib.sha256(json.dumps(pp).encode()).hexdigest()[:8] if pp else ""


def places():
    """[(termo normalizado, regex compilada)] da configuração privada, em ordem determinística."""
    key = tuple(_private_places())
    if key not in _PLACES_CACHE:
        _PLACES_CACHE.clear()
        _PLACES_CACHE[key] = [(k, re.compile(r"(?<![a-z])" + re.escape(k) + r"(?![a-z])")) for k in key]
    return _PLACES_CACHE[key]
COMPANY_RE = re.compile(r"\b([A-ZÀ-Ý][A-ZÀ-Ý0-9&.\-]+(?:[ \t]+[A-ZÀ-Ý0-9&.\-]+){1,8}[ \t]+(?:LTDA\.?|S/A|S\.A\.?|EIRELI|CO\.?,?[ \t]*LTD\.?))(?![A-Za-z])")
LEGAL = re.compile(r"\b(ltda|s/?a|s\.a|eireli|me|epp|co|ltd|inc|comercio|servicos|e)\b\.?")

LEVEL_BY_UNIT = {"mensagem": "declarado", "transcricao_preexistente": "transcricao_preexistente",
                 "transcricao_local": "transcricao_local"}


PARTY_LEAD = re.compile(r"^(?:recebi(?:mos)? (?:da|de|do)|via cliente|pagamento (?:a|para|da|de)|pix (?:para|da|de)|ted (?:para|da|de))\s+")
PARTY_NOISE = re.compile(r"\b(nome fantasia|vencime\w*|previsao\w*|valordaconta|valorliquido|vator|nodoc|vento|encaminha|efetivo|"
                         r"razao social|tipo de pessoa|passo a passo|passo passo|boa tarde|bom dia|boa noite|outras deducoes|"
                         r"ou funcionario|consulta de credito|matriz avenida|valor|doc)\b")


PARTY_STOP = {"of", "de", "da", "do", "das", "dos", "the", "and", "em"}


def party_key(name):
    """Chave de comparação de parte: sem acento, sem pontuação e sem sufixos jurídicos.
    Rótulos de colunas de ERP/aplicativo lidos por OCR e saudações não são partes (chave vazia)."""
    n = tn.norm(name)
    n = re.sub(r"[^a-z0-9 ]", " ", n)
    n = re.sub(r"\s+", " ", n).strip()
    n = PARTY_LEAD.sub("", n)
    if PARTY_NOISE.search(n):
        return ""
    n = LEGAL.sub(" ", n)
    toks = [t for t in n.split() if len(t) > 1 and not t.isdigit() and t not in PARTY_STOP]
    if not toks or max(len(t) for t in toks) < 3 or len(" ".join(toks)) < 4:
        return ""
    return " ".join(toks[:6])


def _label_regex(lbl):
    return re.compile(r"(?i)(?:^|[\s|(\[])(" + lbl + r")\s*\)?\s*[:：]?\s*")


AMOUNT_NUM = (r"(?:R\$|US\$|U\$|USD|BRL|EUR|€)?\s*(-?\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?|-?\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?"
              r"|-?\d+(?:[.,]\d{1,2})?)(?![\d/%]|[.,]\d)")
RATE_LINE = re.compile(r"(?i)\bvet\b|valor\s+efetivo|\btaxa\b|tx\.?\s*fiscal|cota[cç][aã]o|\bmoeda\s*[:：]")


def _currency_from(s, default=None):
    s2 = s.lower()
    if "us$" in s2 or "usd" in s2 or "u$" in s2 or "(usd)" in s2:
        return "USD"
    if "r$" in s2 or "brl" in s2 or "(r$)" in s2:
        return "BRL"
    if "€" in s2 or "eur" in s2:
        return "EUR"
    return default


class Ctx:
    def __init__(self, unit):
        self.unit = unit
        self.text = unit["text"] or ""
        self.kind = unit["unit_kind"]
        self.method = unit["method"]
        try:
            self.quality = json.loads(unit["quality"] or "[]")
        except ValueError:
            self.quality = []
        self.ref_dt = datetime.strptime(unit["ts_event_utc"][:19], "%Y-%m-%dT%H:%M:%S")
        self.out = []
        self.taken_amount_spans = []

    def level_status(self, start, end, field):
        if self.kind in ("transcricao_local", "transcricao_preexistente"):
            return LEVEL_BY_UNIT[self.kind], "candidata", "origem em áudio: candidato até confirmação documental"
        if self.method in ("ocr", "pdf_ocr"):
            st = ocr.span_status(self.quality, start, end)
            if st == "consenso" or (st is None and field not in ("valor", "data", "identificador", "cnpj")):
                return "ocr_consenso", "extraida", None
            return "ocr_inconclusivo", "inconclusiva", f"OCR sem consenso entre leituras ({st or 'sem token numérico'})"
        if self.kind == "mensagem":
            return "declarado", "extraida", None
        if self.method in ("xlsx", "csv"):
            return "planilha", "extraida", None
        return "documental", "extraida", None

    def add(self, field, role, original, norm_value, start, end, rule, currency=None, amount=None, status=None, reason=None):
        lvl, st, rs = self.level_status(start, end, field)
        if status and not (st in ("candidata", "inconclusiva")):
            st, rs = status, reason
        elif status == "candidata" and st == "extraida":
            st, rs = status, reason
        a = max(0, start - 60)
        snippet = self.text[a:min(len(self.text), end + 60)].replace("\n", " ⏎ ")
        self.out.append({"field": field, "role": role, "value_original": original, "value_norm": norm_value,
                         "currency": currency, "amount_minor": amount, "span_start": start, "span_end": end,
                         "snippet": tn.mask_bank_data(snippet), "rule_id": rule, "evidence_level": lvl,
                         "status": st, "status_reason": rs})


def _lines(text):
    pos = 0
    for ln in text.split("\n"):
        yield pos, ln
        pos += len(ln) + 1


def extract_amounts(ctx):
    t = ctx.text
    foreign = None
    m = re.search(r"(?i)moeda\s*[:：]\s*(USD|EUR|US\$)", t)
    if m:
        foreign = "USD" if "US" in m.group(1).upper() else m.group(1).upper()
    for m in re.finditer(r"(?i)(moeda\s*[:：]\s*(?:USD|EUR|US\$)|\bvet\b[^:\n]*|tx\.?\s*fiscal|taxa\s+de\s+c[aâ]mbio)\s*[:：]?\s*(\d+,\d{2,6})", t):
        role = "taxa_contratada" if m.group(1).lower().startswith("moeda") else (
            "vet" if "vet" in m.group(1).lower() else "taxa_fiscal")
        ctx.add("cambio_taxa", role, m.group(2), m.group(2).replace(",", "."), m.start(2), m.end(2), "fx." + role)
    for base, ln in _lines(t):
        lnn = tn.strip_accents(ln.lower())
        if RATE_LINE.search(lnn) and not re.search(r"(?i)taxa\s+siscomex|valor\s+iof|valor\s+total", lnn):
            continue  # linha de taxa/cotação: não é valor monetário
        for lbl, role in AMOUNT_LABELS:
            for m in re.finditer(r"(?i)(?:^|[\s|(\[\-•*])(" + lbl + r")\s*\)?\s*(?:\((?:r\$|usd|brl)\)\s*)?[:：]?\s*" + AMOUNT_NUM, lnn):
                s, e = base + m.start(2), base + m.end(2)
                if any(a <= s < b for a, b in ctx.taken_amount_spans):
                    continue
                raw_num = ln[m.start(2):m.end(2)]
                around = lnn[max(0, m.start(1) - 2):m.end(2)]
                cur = _currency_from(around)
                if role == "valor_moeda_estrangeira":
                    cur = cur or foreign
                elif role == "valor_moeda_nacional":
                    cur = "BRL"
                if role == "tarifa" and cur is None:
                    continue
                v, fmt = tn.parse_amount(raw_num, hint="intl" if cur == "USD" else None)
                if v is None or (fmt == "inteiro" and role in ("valor", "saldo") and cur is None):
                    continue
                if fmt == "inteiro" and (raw_num.startswith("0") or (v < 100000 and cur is None)):
                    continue  # '001', '1', '24': contagem/página/código, não dinheiro
                if cur is None and fmt in ("br", "br_milhar"):
                    cur, basis = "BRL", "formato_brasileiro_sem_simbolo"
                pct = re.search(r"(\d{1,3})\s?%", m.group(1))
                rv = role + (f"|{pct.group(1)}%" if pct else "")
                ctx.add("valor", rv, raw_num, str(v), s, e, "amount.label." + role, currency=cur, amount=v)
                ctx.taken_amount_spans.append((s, e))
        for m in re.finditer(r"(R\$|US\$|U\$|USD|EUR|€)\s*(-?\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?|-?\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|-?\d+(?:[.,]\d{1,2})?)(?![\d/%]|[.,]\d)", ln):
            s, e = base + m.start(2), base + m.end(2)
            if any(a <= s < b for a, b in ctx.taken_amount_spans):
                continue
            if re.search(r"(?i)moeda\s*[:：]?\s*$", ln[:m.start(1)]):
                continue
            cur = _currency_from(m.group(1))
            v, fmt = tn.parse_amount(m.group(2))
            if v is None:
                continue
            if re.match(r"\s?(?:k|mil)\b", ln[m.end(2):], re.I):
                # 'R$ 127k' / 'R$ 34mil': milhares, valor aproximado (nunca 'R$ 127,00')
                ctx.add("valor", "valor_aproximado", m.group(2) + " mil", str(v * 1000), s, e, "amount.symbol_milhar",
                        currency=cur, amount=v * 1000, status="candidata", reason="valor em milhares (k/mil): aproximado")
                ctx.taken_amount_spans.append((s, e))
                continue
            ctx.add("valor", "valor_mencionado", m.group(2), str(v), s, e, "amount.symbol", currency=cur, amount=v)
            ctx.taken_amount_spans.append((s, e))
        for m in re.finditer(r"(?<![\d.,/])(\d{1,3}(?:\.\d{3})+,\d{2}|\d{2,},\d{2})(?![\d.,/%])", ln):
            s, e = base + m.start(1), base + m.end(1)
            if any(a <= s < b for a, b in ctx.taken_amount_spans):
                continue
            v, fmt = tn.parse_amount(m.group(1))
            if v is None or v < 1000:  # < R$ 10,00 é ruído frequente (taxas, percentuais)
                continue
            ctx.add("valor", "valor_mencionado", m.group(1), str(v), s, e, "amount.bare_br", currency="BRL", amount=v,
                    status="extraida", reason="moeda presumida pelo formato brasileiro (sem símbolo)")
            ctx.taken_amount_spans.append((s, e))
    if ctx.kind in ("transcricao_local", "transcricao_preexistente", "mensagem"):
        for m in re.finditer(r"(?i)\b(\d{1,3}(?:[.,]\d{1,3})?)\s*(mil|k)\b", t):
            s, e = m.start(1), m.end(2)
            if any(a <= s < b for a, b in ctx.taken_amount_spans):
                continue
            num = m.group(1).replace(".", "").replace(",", ".")
            try:
                v = int(round(float(num) * 1000 * 100))
            except ValueError:
                continue
            ctx.add("valor", "valor_aproximado", m.group(0), str(v), s, e, "amount.approx_mil", currency="BRL", amount=v,
                    status="candidata", reason="valor aproximado falado/escrito ('mil'/'k'): não é valor exato")
        if ctx.kind != "mensagem":
            for m in re.finditer(r"(?i)\b(\d{2,4})\b(?=[^.\n]{0,40}\b(valor|total|pagamento|reais|d[oó]lar|pago)\b)", t):
                s, e = m.span(1)
                if any(a <= s < b for a, b in ctx.taken_amount_spans):
                    continue
                ctx.add("valor", "valor_falado_sem_escala", m.group(1), m.group(1), s, e, "amount.spoken",
                        status="candidata", reason="número falado sem escala/centavos: não comparável a valor exato")


def extract_dates(ctx):
    for d in tn.find_dates(ctx.text, ctx.ref_dt):
        s, e = d["span"]
        ls = ctx.text.rfind("\n", 0, s) + 1
        before = tn.strip_accents(ctx.text[ls:s].lower())[-60:]
        if d["inferred"] and re.search(r"(?:pagina|pag\.?|folha|fls?\.?|p\.)\s*$", before):
            continue  # "Página 1/1" é paginação, não data (V1.1.1: gerava 01/01 do ano seguinte em todas as guias)
        role = "data_mencionada"
        for lbl, r in DATE_LABELS:
            if re.search(r"(?:" + lbl + r")\s*\)?\s*[:：]?\s*(?:[^\d\s]{0,3}\s*)?$", before):
                role = r
                break
        if role == "data_mencionada" and re.search(r"(?i)\b(em|no dia|dia)\s*$", before):
            role = "data_relatada"
        st, rs = (None, None)
        if d["inferred"]:
            st, rs = "candidata", "data sem ano: ano inferido pela data da mensagem"
        ctx.add("data", role, d["raw"], d["date"].isoformat(), s, e, "date." + role, status=st, reason=rs)


ARREC48_RE = re.compile(r"(?<!\d)(8\d{10}[\s.-]?\d[\s.-]*\d{11}[\s.-]?\d[\s.-]*\d{11}[\s.-]?\d[\s.-]*\d{11}[\s.-]?\d)(?!\d)")
BARRAS44_RE = re.compile(r"(?<!\d)(\d{44})(?!\d)")


def _mod10(s):
    tot, w = 0, 2
    for ch in reversed(s):
        p = int(ch) * w
        tot += p // 10 + p % 10
        w = 1 if w == 2 else 2
    return (10 - tot % 10) % 10


def _mod11_arrec(s):
    tot, w = 0, 2
    for ch in reversed(s):
        tot += int(ch) * w
        w = 2 if w == 9 else w + 1
    r = tot % 11
    return 0 if r in (0, 1) else 11 - r


def _mod11_boleto(s):
    tot, w = 0, 2
    for ch in reversed(s):
        tot += int(ch) * w
        w = 2 if w == 9 else w + 1
    dv = 11 - tot % 11
    return 1 if dv in (0, 10, 11) else dv


def barras_arrecadacao_ok(b):
    """Código de arrecadação (44 dígitos, começa com 8): DV geral na 4ª posição (módulo 10 ou 11 conforme o 3º dígito)."""
    if len(b) != 44 or b[0] != "8" or b[2] not in "6789":
        return False
    f = _mod10 if b[2] in "67" else _mod11_arrec
    return f(b[:3] + b[4:]) == int(b[3])


def arrecadacao_48_para_barras(d):
    """Linha de arrecadação (4 blocos de 11 dígitos + DV): confere os DVs e devolve o código de barras (44 dígitos)."""
    if len(d) != 48 or d[0] != "8" or d[2] not in "6789":
        return None
    f = _mod10 if d[2] in "67" else _mod11_arrec
    blocos = [d[12 * i:12 * i + 11] for i in range(4)]
    if any(f(b) != int(d[12 * i + 11]) for i, b in enumerate(blocos)):
        return None
    bc = "".join(blocos)
    return bc if barras_arrecadacao_ok(bc) else None


def barras_boleto_ok(b):
    return len(b) == 44 and b[0] != "8" and _mod11_boleto(b[:4] + b[5:]) == int(b[4])


def boleto_linha_para_barras(ld):
    """Linha digitável de boleto (47 dígitos) -> código de barras (44), com DVs dos campos e DV geral conferidos."""
    if len(ld) != 47 or ld[0] == "8":
        return None
    if _mod10(ld[0:9]) != int(ld[9]) or _mod10(ld[10:20]) != int(ld[20]) or _mod10(ld[21:31]) != int(ld[31]):
        return None
    bc = ld[0:4] + ld[32] + ld[33:47] + ld[4:9] + ld[10:20] + ld[21:31]
    return bc if barras_boleto_ok(bc) else None


def extract_ids(ctx):
    for role, rx in ID_PATTERNS:
        for m in rx.finditer(ctx.text):
            raw = m.group(1).strip().rstrip(".,;")
            s, e = m.start(1), m.start(1) + len(raw)
            if role == "nf":
                nums = re.findall(r"\d{1,9}", raw)
                if not nums:
                    continue
                for n in nums:
                    off = ctx.text.find(n, s)
                    ctx.add("identificador", "nf", n, str(int(n)), off, off + len(n), "id.nf")
                continue
            norm_v = re.sub(r"\s+", "", raw).upper()
            if role in ("linha_digitavel",):
                norm_v = re.sub(r"\D", "", raw)
                bc = boleto_linha_para_barras(norm_v)
                if bc:  # mesmo documento em outra notação: o comprovante costuma trazer o código de barras (44 dígitos)
                    ctx.add("identificador", "codigo_barras", raw, bc, s, e, "id.codigo_barras_da_linha")
            ctx.add("identificador", role, raw, norm_v, s, e, "id." + role)
    # V1.1.1: código de barras de arrecadação (guias DAE/DARF/GPS/FGTS, contas de consumo) e de boleto, com dígitos
    # verificadores conferidos (sequência de OCR que não fecha os DVs é descartada: não vira identidade)
    for m in ARREC48_RE.finditer(ctx.text):
        d = re.sub(r"\D", "", m.group(1))
        bc = arrecadacao_48_para_barras(d)
        if bc:
            ctx.add("identificador", "codigo_barras", m.group(1), bc, m.start(1), m.end(1), "id.codigo_barras_arrecadacao")
    for m in BARRAS44_RE.finditer(ctx.text):
        d = m.group(1)
        lab = tn.norm(ctx.text[max(0, m.start(1) - 60):m.start(1)])
        if (d[0] == "8" and barras_arrecadacao_ok(d)) or (d[0] != "8" and d[3] == "9" and re.search(r"barras", lab) and barras_boleto_ok(d)):
            ctx.add("identificador", "codigo_barras", d, d, m.start(1), m.end(1), "id.codigo_barras_44")
    for m in re.finditer(r"(?im)^\s*nota\s+fiscal\s*[:：]\s*0*(\d{1,9})\b", ctx.text):
        if not any(c["field"] == "identificador" and c["role"] == "nf" and c["span_start"] == m.start(1) for c in ctx.out):
            ctx.add("identificador", "nf", m.group(1), str(int(m.group(1))), m.start(1), m.end(1), "id.nf_label")


def extract_cnpj(ctx):
    for c in tn.find_cnpjs(ctx.text):
        s, e = c["span"]
        ls = ctx.text.rfind("\n", 0, s) + 1
        before = tn.norm(ctx.text[ls:s])
        role = "cnpj"
        prev_line = tn.norm(ctx.text[ctx.text.rfind("\n", 0, max(0, ls - 1)) + 1:ls])
        if re.search(r"favorecido|benefici", before + " " + prev_line):
            role = "cnpj_favorecido"
        elif re.search(r"cliente|associado|pagador", before):
            role = "cnpj_cliente"
        st, rs = (None, None) if c["valid"] else ("inconclusiva", "dígito verificador do CNPJ não confere")
        ctx.add("cnpj", role, c["raw"], c["cnpj"], s, e, "cnpj.dv", status=st, reason=rs)


def extract_parties(ctx):
    seen = set()
    for base, ln in _lines(ctx.text):
        lnn = tn.strip_accents(ln.lower())
        for lbl, role in PARTY_LABELS:
            m = re.search(r"(?:^|\s|\|)(" + lbl + r")\s*[:：]\s*([^|\n]{3,90})", lnn)
            if not m:
                continue
            raw = ln[m.start(2):m.end(2)].strip()
            raw = re.split(r"\s{3,}|\s+(?:Email|Tel|CNPJ|Cnpj|Contact|Address)\b", raw)[0].strip(" .,;")
            if len(re.sub(r"[^A-Za-z]", "", raw)) < 3:
                continue
            key = party_key(raw)
            if not key or (role, key) in seen:
                continue
            seen.add((role, key))
            s = base + m.start(2)
            ctx.add("parte", role, raw, key, s, s + len(raw), "party.label." + role)
            break
    for m in COMPANY_RE.finditer(ctx.text):
        key = party_key(m.group(1))
        if key and len(key) >= 5 and not any(k == key for _, k in seen):
            seen.add(("empresa_mencionada", key))
            ctx.add("parte", "empresa_mencionada", m.group(1), key, m.start(1), m.end(1), "party.company_suffix")


def extract_accounts(ctx):
    for base, ln in _lines(ctx.text):
        lnn = tn.strip_accents(ln.lower())
        for lbl, role in ACCOUNT_LABELS:
            colon = r"\s*[:：]?\s*" if role == "conta_origem" else r"\s*[:：]\s*"  # OCR de comprovante perde os dois-pontos
            for m in re.finditer(r"(?:^|\s|\|)(" + lbl + r")" + colon + r"([0-9][0-9.\-/ ]{0,24}[0-9xX]|[0-9])", lnn):
                raw = m.group(2).strip()
                s = base + m.start(2)
                masked = tn.mask_account(raw)
                ctx.add("conta", role, masked, masked, s, s + len(raw), "account." + role)
            m = re.search(r"(?:^|\s|\|)(conta\s+corrente)\s*[:：]\s*([A-Za-zÀ-ú][^|\n]{2,40})", ln, flags=re.I)
            if m and role == "conta_corrente":
                raw = m.group(2).strip()
                cut = bool(re.search(r"(fornece|adiantament|~|\.\.\.|há)$", raw.lower()))
                ctx.add("conta", "conta_erp_nome", raw, tn.norm(raw), base + m.start(2), base + m.end(2), "account.erp_name",
                        status="inconclusiva" if cut else None, reason="texto possivelmente cortado na imagem" if cut else None)


def extract_percent(ctx):
    for m in re.finditer(r"(?i)(\d{1,3})\s?%\s*(?:\(?\s*)?(final payment|balance|saldo|advance payment|advance|adiantamento|sinal|entrada)", ctx.text):
        role = "saldo" if re.match(r"(?i)final|balance|saldo", m.group(2)) else "adiantamento"
        ctx.add("percentual", role, m.group(0), m.group(1), m.start(1), m.end(1), "pct." + role)
    for m in re.finditer(r"(?i)(saldo|restante)\s+de\s+(\d{1,3})\s?%", ctx.text):
        ctx.add("percentual", "saldo", m.group(0), m.group(2), m.start(2), m.end(2), "pct.saldo_pt")


def extract_doc_type(ctx):
    if ctx.kind not in ("documento", "mensagem"):
        return
    t = tn.strip_accents(ctx.text.lower())
    for name, rule in DOC_RULES:
        try:
            if rule(t):
                if ctx.kind == "mensagem" and name not in ("contrato_cambio",):
                    continue  # mensagem só vira 'documento' quando é o próprio contrato colado
                ctx.add("tipo_documento", name, name, name, 0, min(len(ctx.text), 40), "doctype." + name, status="extraida")
                return
        except re.error:
            continue


def extract_message_semantics(ctx):
    if ctx.kind not in ("mensagem", "transcricao_local", "transcricao_preexistente"):
        return
    t = tn.strip_accents(ctx.text.lower())
    urgent = bool(re.search(URGENCY, t))
    for role, rx in INSTRUCTION_RULES:
        for m in re.finditer(rx, t):
            if ctx.kind == "mensagem" and re.search(r"\?\s*$", t[m.start():m.start() + 80].split("\n")[0]):
                continue  # pergunta não é instrução
            ctx.add("instrucao", role, ctx.text[m.start():m.end()], role + ("|urgente" if urgent else ""), m.start(), m.end(),
                    "instr." + role)
            break
    for role, rx in CLASS_RULES:
        m = re.search(rx, t)
        if m:
            ctx.add("classificacao", role, ctx.text[m.start():m.end()], role, m.start(), m.end(), "class." + role)
    for role, rx in STATEMENT_RULES:
        m = next((mm for mm in re.finditer(rx, t) if role.startswith("nao_") or "sem_" in role
                  or not re.search(r"\b(nao|nem|nunca)\s+(?:\w+\s+)?$", t[max(0, mm.start() - 14):mm.start()])), None)
        if m:  # negação ("não achei", "não paguei") não vira declaração positiva
            ctx.add("declaracao", role, ctx.text[m.start():m.end()], role, m.start(), m.end(), "stmt." + role)
    for role, rx in COMMUNICATION_RULES:
        m = re.search(rx, t)
        if m:
            ctx.add("comunicacao", role, ctx.text[m.start():m.end()], role, m.start(), m.end(), "comm." + role,
                    status="extraida", reason="registro de contexto de comunicação; não indica culpa nem intenção")
    if t.strip().endswith("?"):
        ctx.add("pergunta", "pergunta", ctx.text[-80:], "pergunta", max(0, len(ctx.text) - 80), len(ctx.text), "q.final")


def extract_purpose_places(ctx):
    for m in re.finditer(r"(?i)(?:referente\s+(?:a\s+|à\s+|ao\s+)?|ref\.?\s*[:：]\s*|descri[cç][aã]o\s*[:：]\s*|finalidade\s*[:：]\s*|purpose\s*[:：]\s*)([^\n]{4,120})",
                         ctx.text):
        val = m.group(1).strip(" .")
        ctx.add("finalidade", "finalidade", val, " ".join(sorted(tn.keywords(val))), m.start(1), m.start(1) + len(val),
                "purpose.label")
    t = tn.norm(ctx.text)
    for k, rx in places():
        if k in t and rx.search(t):
            ctx.add("local", "local", k, k, 0, 0, "place.config", status="extraida")
    m = re.search(r"(?i)categoria\s*[:：]\s*([^\n|]{3,80})", ctx.text)
    if m:
        cat = m.group(1).strip()
        cls = next((c for rx, c in ERP_CATEGORY_CLASS if re.search(rx, tn.norm(cat))), "indefinida")
        ctx.add("categoria_erp", cls, cat, tn.norm(cat), m.start(1), m.end(1), "erp.category")


BANK_PENDING = re.compile(r"(?:transfer[eê]ncias?|\bpix\b|\bted\b|pagamentos?|boletos?)\s+(?:pendentes?|agendad[oa]s?)\b"
                          r"|\b(?:estado|status|situa[cç][aã]o)\s*:?\s*(?:pendente|agendad[oa]|aguardando)"
                          r"|comprovante de agendamento|\bagendad[oa] para\b|aguardando (?:autoriza|aprova)")
BANK_CTX = re.compile(r"transfer|\bpix\b|\bted\b|pagamento|comprovante|autoriza")


def extract_bank_status(ctx):
    """Documento bancário que mostra transferência PENDENTE/AGENDADA não comprova transferência."""
    if ctx.kind != "documento":
        return
    t = tn.strip_accents(ctx.text.lower())
    if not BANK_CTX.search(t):
        return
    m = BANK_PENDING.search(t)
    if m:
        role = "pendente_autorizacao" if re.search(r"autoriza[cç]", t) else "agendada_pendente"
        ctx.add("situacao_bancaria", role, ctx.text[m.start():m.end()], role, m.start(), m.end(),
                "bank.pending", status="extraida", reason="agendamento/pendência não é comprovante de transferência")


_BAL_NUM = r"(\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?|\d+,\d{2})"
BANK_BALANCE = [
    re.compile(r"(?:conta|saldo)\s+(?:esta|ficou|fica|vai ficar|ta|segue)?\s*negativ[oa]\s+(?:em\s+)?(?:de\s+)?(?:r\$\s*)?" + _BAL_NUM),
    re.compile(r"saldo\s+(?:de\s+)?(?:r\$\s*)?" + _BAL_NUM + r"\s+(?:no banco|em conta|na conta|em caixa|no sicredi|na sicredi|dispon[ií]vel|banc[aá]rio)"),
    re.compile(r"saldo\s+(?:em conta|no banco|banc[aá]rio|em caixa|inicial(?: de caixa)?|final|dispon[ií]vel|atual|do dia|na conta)"
               r"(?:\s+[^\d\n]{0,25})?\s*(?:de\s*)?[:：|]?\s*(?:valor \(r\$\):\s*)?(?:r\$\s*)?" + _BAL_NUM),
]


def extract_bank_balance(ctx):
    """Saldo bancário/de caixa ('saldo de R$ X no banco', 'saldo inicial de caixa X') não é operação:
    o valor ganha o papel 'saldo_bancario' e a correlação não o usa como objeto financeiro.
    'Saldo' de fornecedor (ex.: '70% saldo', 'saldo de US$ X') não casa com estes padrões."""
    t = tn.strip_accents(ctx.text.lower())
    vals = set()
    for rx in BANK_BALANCE:
        for m in rx.finditer(t):
            v, _ = tn.parse_amount(m.group(1))
            if v:
                vals.add(v)
    if not vals:
        return
    for c in ctx.out:
        if c["field"] == "valor" and c["amount_minor"] in vals and c["role"].split("|")[0] in ("valor_mencionado", "valor", "saldo"):
            c["role"] = "saldo_bancario"
            c["rule_id"] = c["rule_id"] + "+saldo_bancario"


EXTRACTORS = [extract_doc_type, extract_ids, extract_cnpj, extract_amounts, extract_dates, extract_parties,
              extract_accounts, extract_percent, extract_message_semantics, extract_purpose_places, extract_bank_status,
              extract_bank_balance]


def extract_unit(unit):
    ctx = Ctx(unit)
    for fn in EXTRACTORS:
        fn(ctx)
    return ctx.out


def claims_desatualizadas(c, scope):
    """True quando o escopo tem claims de outra versão de regra (código ou configuração privada mudou e o comando
    claims ainda não rodou). Correlação e relatório não devem usar a camada derivada nesse estado."""
    return c.execute("SELECT 1 FROM claim WHERE scope=? AND rule_version<>? LIMIT 1", (scope, rules_version())).fetchone() is not None


def run(c, scope, only_missing=True):
    """Extrai claims das unidades de texto ainda sem claims da versão de regra vigente.
    Mudança de versão de regra => claims antigos do escopo são substituídos (reprocessamento
    determinístico, somente no banco do motor; evidência original intocada)."""
    now = db.now_utc()
    rv = rules_version()
    old = c.execute("SELECT count(*) FROM claim WHERE scope=? AND rule_version<>?", (scope, rv)).fetchone()[0]
    if old:
        c.execute("DELETE FROM claim WHERE scope=? AND rule_version<>?", (scope, rv))
        c.execute("DELETE FROM meta WHERE key LIKE 'claims_done_%' AND key NOT LIKE ?", (f"claims_done_{rv}_%",))
        db.set_meta(c, f"claims_reprocessados_{scope}", json.dumps({"de": "versao_anterior", "para": rv,
                                                                    "removidos": old, "em": now}))
    q = """SELECT tu.*, sm.ts_event_utc FROM text_unit tu JOIN source_message sm ON sm.id=tu.source_message_id
           WHERE tu.scope=? AND sm.origin_state='presente'"""
    if only_missing:
        q += (" AND NOT EXISTS (SELECT 1 FROM claim cl WHERE cl.text_unit_id=tu.id)"
              " AND NOT EXISTS (SELECT 1 FROM meta WHERE key='claims_done_" + rv + "_'||tu.id)")
    n_units = n_claims = 0
    for u in c.execute(q, (scope,)).fetchall():
        n_units += 1
        out = extract_unit(u)
        for cl in out:
            cur = c.execute("""INSERT OR IGNORE INTO claim(scope, text_unit_id, source_message_id, document_id, page_no, field, role,
                         value_original, value_norm, currency, amount_minor, span_start, span_end, snippet, method, rule_id,
                         rule_version, evidence_level, status, status_reason, available_at_utc, created_utc)
                         VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                            (scope, u["id"], u["source_message_id"], u["document_id"], u["page_no"], cl["field"], cl["role"],
                             cl["value_original"], cl["value_norm"], cl["currency"], cl["amount_minor"], cl["span_start"],
                             cl["span_end"], cl["snippet"], u["method"], cl["rule_id"], rv, cl["evidence_level"],
                             cl["status"], cl["status_reason"], u["available_at_utc"], now))
            n_claims += cur.rowcount
        if not out:
            db.set_meta(c, f"claims_done_{rv}_{u['id']}", "1")
    c.commit()
    return {"unidades": n_units, "claims": n_claims}
