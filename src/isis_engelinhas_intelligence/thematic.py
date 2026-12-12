"""Operações temáticas (não financeiras): regularidade fiscal, RH, contratos, cartório,
logística/operação, seguros, gestão financeira. Determinístico: dicionário de temas +
entidades recorrentes + resposta/segmento + janela temporal. Mensagens já usadas por
operações financeiras não são reutilizadas (sem duplicidade).

Toda 'pendência' aqui é HIPÓTESE (ausência de confirmação no Board), nunca culpa.
"""
import hashlib
import json
import re
from collections import defaultdict
from datetime import datetime, timedelta

from . import config, db, textnorm as tn
from .correlate import conversation, load

VERSION = "tema-1.1.2"

NEG_BEFORE = re.compile(r"\bnao\s+(?:e|eh|era|foi|sera|se trata de|tem|ha)\s+(?:de\s+)?(?:um\s+|uma\s+|o\s+|a\s+)?$")


def _hits(rx, t):
    """(menção afirmativa, menção negada) do tema no texto; 'não é parcelamento' não abre fio do tema."""
    pos = neg = False
    for m in re.finditer(rx, t):
        if NEG_BEFORE.search(t[max(0, m.start() - 30):m.start()]):
            neg = True
        else:
            pos = True
    return pos, neg


TOPICS = [
    ("fiscal", "CND / certidões", r"\bcnd\b|certid[aã]o|regularidade fiscal"),
    ("fiscal", "DCTFWeb / obrigações acessórias", r"dctf ?web|\bdctf\b|e-?social|\bsped\b|\befd\b"),
    ("fiscal", "Parcelamentos / PGFN", r"\bpgfn\b|parcelamento|d[ií]vida ativa"),
    ("rh", "Folha de pagamento", r"\bfolha\b|holerite|contracheque"),
    ("rh", "Férias", r"\bf[eé]rias\b"),
    ("rh", "Admissão / demissão / ASO", r"\baso\b|demiss|rescis|admiss|exame admissional|exame demissional"),
    ("rh", "Departamento pessoal", r"\bdp\b|departamento pessoal"),
    ("contratos", "Contratos / aditivos", r"\bcontrato\b|aditivo|distrato"),
    ("contratos", "Medições / faturamento de obra", r"medi[cç][aã]o|boletim de medi|faturamento"),
    ("contratos", "Propostas / orçamentos", r"proposta|or[cç]amento|cota[cç][aã]o de pre"),
    ("juridico", "Cartório / anuência / protesto", r"cart[oó]rio|anu[eê]ncia|protesto"),
    ("juridico", "Processos / jurídico", r"processo judicial|a[cç][aã]o judicial|advogad|notifica[cç][aã]o extrajudicial"),
    ("logistica", "Frete / transporte", r"\bfrete\b|transport|carreta|caminh[aã]o"),
    ("logistica", "Alojamento / hospedagem / mobilização", r"alojamento|hospedagem|hotel|mobiliza"),
    ("logistica", "Equipamentos / manutenção", r"trator|manuten[cç][aã]o|pneu|ressolagem|equipamentos? de teste"),
    ("gestao", "Conciliação / fechamento", r"concilia[cç][aã]o|fechamento do m[eê]s|\bdre\b"),
    ("gestao", "Plano de caixa (PDC)", r"\bpdc\b|fluxo de caixa|posi[cç][aã]o (?:di[aá]ria )?de caixa"),
    ("gestao", "Antecipação de recebíveis", r"antecipa|des[aá]gio"),
    ("seguros", "Seguros / planos de saúde", r"\bseguro\b|plano de sa[uú]de|ap[oó]lice"),
]
# Termos específicos da empresa (nomes de participantes, fornecedores de serviço, parceiros) vêm da configuração
# privada (config.privada()), nunca do código versionado.


def _members():
    return {tn.norm(x) for x in config.privada()["participantes_internos"] if str(x).strip()}


def _topics():
    """Temas genéricos + termos privados por tema (ex.: nome do fornecedor do serviço daquele tema)."""
    extra = config.privada()["termos_tema"]
    out = []
    for cat, name, rx in TOPICS:
        terms = [re.escape(tn.strip_accents(str(t).lower()).strip()) for t in extra.get(name, []) if str(t).strip()]
        out.append((cat, name, rx + ("|" + "|".join(terms) if terms else "")))
    return out
CAP_STOP = set("""Bom Boa Dia Tarde Noite Ok Obrigado Obrigada Sim Não Nao Pois Isso Esse Essa Este Esta Aqui Ali Lá Já
Vou Vamos Pode Podemos Preciso Precisa Tem Temos Faz Fazer Hoje Amanhã Ontem Segue Seguem Favor Por Para Pra Com Sem
Que Qual Quem Como Quando Onde Porque Mas Mais Também Tambem Então Entao Gente Pessoal Galera Valeu Abraço Att Pix Ted
Boleto Boletos Nota Notas NF NFs Valor Total Banco Conta Pagamento Pagamentos Pago Paga Lançar Lancei Omie Board PDF""".split())


def _entities(text, members=frozenset()):
    out = set()
    for m in re.finditer(r"(?<![\w@])([A-ZÀ-Ý][A-Za-zÀ-ÿ0-9&\-]{2,}(?:\s+[A-ZÀ-Ý][A-Za-zÀ-ÿ0-9&\-]{2,}){0,2})", text or ""):
        w = m.group(1)
        if m.start() == 0 or text[max(0, m.start() - 2):m.start()].strip() in (".", "!", "?", "⏎"):
            if " " not in w and not w.isupper():
                continue
        toks = [t for t in w.split() if t not in CAP_STOP and tn.norm(t) not in members]
        if not toks:
            continue
        out.add(tn.norm(" ".join(toks)))
    return out


def compute(c, cfg, scope, cutoff=None, used_mids=None):
    used_mids = used_mids or set()
    msgs, claims, occ = load(c, scope, cutoff)
    ids_sorted, burst, seg, reply = conversation(msgs, cfg)
    members, topics_rx = _members(), _topics()
    ent_freq = defaultdict(int)
    ents = {}
    for mid in ids_sorted:
        e = _entities(msgs[mid]["text_original"], members)
        ents[mid] = e
        for x in e:
            ent_freq[x] += 1
    good = {x for x, n in ent_freq.items() if 2 <= n <= 150 and len(x) >= 3}
    threads = []
    neg_mids = set()
    last_by_topic = defaultdict(list)
    for mid in ids_sorted:
        if mid in used_mids:
            continue
        t = tn.strip_accents((msgs[mid]["text_original"] or "").lower())
        if not t.strip():
            continue
        topics = []
        for cat, name, rx in topics_rx:
            pos, neg = _hits(rx, t)
            if pos:
                topics.append((cat, name))
            if neg:
                neg_mids.add(mid)  # "não é parcelamento": nega o tema; vale como resposta conclusiva
        if not topics and mid in reply:
            # resposta a mensagem de um fio temático herda o fio
            for th in threads:
                if reply[mid] in th["mids"]:
                    th["mids"].append(mid)
                    break
            continue
        for cat, name in topics[:2]:
            me = ents[mid] & good
            when = datetime.strptime(msgs[mid]["ts_event_utc"][:19], "%Y-%m-%dT%H:%M:%S")
            target = None
            for th in reversed(last_by_topic[name]):
                if when - th["last"] > timedelta(days=45):
                    continue
                if (me & th["ents"]) or seg[mid] in th["segs"] or (mid in reply and reply[mid] in th["mids"]):
                    target = th
                    break
            if target is None:
                target = {"cat": cat, "topic": name, "mids": [], "ents": set(), "segs": set(), "last": when}
                threads.append(target)
                last_by_topic[name].append(target)
            if mid not in target["mids"]:
                target["mids"].append(mid)
            target["ents"] |= me
            target["segs"].add(seg[mid])
            target["last"] = when
    ops = []
    cut = cutoff or db.now_utc()
    cut_dt = datetime.strptime(cut[:19], "%Y-%m-%dT%H:%M:%S")
    for th in threads:
        mids = sorted(set(th["mids"]), key=lambda i: (msgs[i]["ts_ms"], i))
        cls = [cl for m in mids for cl in claims.get(m, [])]
        sem = [cl for cl in cls if cl["field"] in ("instrucao", "declaracao", "pergunta")]
        if len(mids) < 2 or not sem:
            continue
        ent_count = defaultdict(int)
        for m in mids:
            for e in ents[m] & th["ents"]:
                ent_count[e] += 1
        top = sorted(ent_count.items(), key=lambda x: (-x[1], x[0]))
        first = msgs[mids[0]]
        oid = "OP-ENG-T" + hashlib.sha1(f"{scope}|{th['topic']}|{first['origin_row_id']}".encode()).hexdigest()[:9].upper()
        title = th["topic"] + (" - " + top[0][0].upper() if top else "")
        events = []
        for m in mids:
            for cl in claims.get(m, []):
                if cl["field"] in ("instrucao", "declaracao", "pergunta", "comunicacao"):
                    kind = {"instrucao": "instrucao", "declaracao": "relato", "pergunta": "questionamento",
                            "comunicacao": "comunicacao"}[cl["field"]]
                    events.append({"tipo": kind, "resumo": f"{cl['field']}: {cl['role']}",
                                   "data_efetiva": tn.to_local(msgs[m]["ts_event_utc"]).date().isoformat(),
                                   "conhecido_em": msgs[m]["available_at_utc"], "mensagem": msgs[m]["origin_row_id"],
                                   "autor": msgs[m]["author_name"], "nivel": "declarado", "trecho": (cl["snippet"] or "")[:160]})
        seen, ev = set(), []
        for e in events:
            k = (e["tipo"], e["resumo"], e["mensagem"])
            if k not in seen:
                seen.add(k)
                ev.append(e)
        last = msgs[mids[-1]]
        last_kind = ev[-1]["tipo"] if ev else None
        concl = any(re.search(r"\b(feito|enviad[oa]|resolvid[oa]|pronto|conclu[ií]d[oa]|ok|recebi)\b",
                              tn.strip_accents((msgs[m]["text_original"] or "").lower())) or m in neg_mids for m in mids[-2:])
        age = (cut_dt - datetime.strptime(last["ts_event_utc"][:19], "%Y-%m-%dT%H:%M:%S")).days
        findings = []
        if last_kind in ("instrucao", "questionamento") and not concl and 7 <= age <= 120:
            findings.append({"id": "F-" + hashlib.sha1(f"{oid}|pendencia".encode()).hexdigest()[:10].upper(),
                             "regra": "pendencia_tematica_sem_confirmacao", "tipo": "lacuna", "materialidade": "informativo",
                             "titulo": f"Sem confirmação de conclusão no Board há {age} dias (hipótese)",
                             "detalhe": {"ultima_mensagem": last["origin_row_id"], "ultimo_evento": last_kind},
                             "acao_proposta": "Verificar se o assunto foi concluído fora do Board antes de cobrar.",
                             "fingerprint": hashlib.sha1(f"{oid}|{last['origin_row_id']}".encode()).hexdigest()[:10]})
        ops.append({"id": oid, "scope": scope, "natureza": "tema_" + th["cat"], "titulo": title,
                    "ancora": {"tipo": "fio_tematico", "valor": f"{th['topic']}|{first['origin_row_id']}"},
                    "status": "provisoria", "dimensoes": {"ultimo_evento": last_kind, "conclusao_aparente": concl},
                    "componentes": [], "checagens": [], "achados": findings, "eventos": ev,
                    "evidencias": [{"mid": m, "origem_id": msgs[m]["origin_row_id"], "forca": "contexto",
                                    "motivo": "tema + entidade/segmento/resposta", "disponivel_em": msgs[m]["available_at_utc"]}
                                   for m in mids],
                    "lacunas": [], "partes": [e for e, _ in top[:5]], "identificadores": [],
                    "primeira_evidencia": min(msgs[m]["available_at_utc"] for m in mids),
                    "ultima_evidencia": max(msgs[m]["available_at_utc"] for m in mids),
                    "ultimo_evento": max((e["data_efetiva"] for e in ev), default=None), "corte_conhecimento": cut,
                    "motor": VERSION})
    return {"operacoes": ops}
