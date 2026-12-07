#!/usr/bin/env python3
"""Ísis Commitment Control V1.0 (tarefa #2449).

Governança central dos compromissos PESSOAIS do Valmont, sem criar gerenciador concorrente:
  - o Ísis Control (tasks.sqlite3) segue sendo a fonte operacional das tarefas; este módulo guarda só um LEDGER
    de compromissos que aponta para os IDs canônicos das tarefas (task_refs), nunca copia a tarefa;
  - reaproveita as regras do detector de 29/09/2026 (gatilhos e negativos), o Anti-Limbo, o governor do Telegram
    e o Pushover crítico existentes: aqui só existem os adaptadores, injetados e DESLIGADOS por padrão.

Regras do contrato (memory/rules/isis-commitment-control-v1.md):
  - captura vários compromissos por mensagem; distingue compromisso de ideia, hipótese, fala de terceiro, passado e pedido à Ísis;
  - fingerprint INDEPENDENTE de canal (o canal e o ID de origem ficam em `sources`);
  - prazo assumido pelo titular != data de revisão interna; nada de prazo externo inventado;
  - supressão e falha NUNCA contam como entrega; só o que foi exibido e entregue conta;
  - concluir só com evidência (agenda, carrinho, agendamento, mensagem enviada NÃO são prova);
  - resposta num canal só encerra a cobrança nos outros se houver evidência;
  - nada de contato a terceiros, compra, pagamento ou emissão a partir daqui.

Uso (tudo em dry-run, salvo --apply no ledger próprio):
  isis_commitment_control.py detect --text "..."
  isis_commitment_control.py ingest --text "..." --channel telegram --source-id 123 [--ledger PATH] [--apply]
  isis_commitment_control.py diagnose [--tasks-db P] [--supervisor-db P] [--governor-db P]
  isis_commitment_control.py plan --ledger PATH [--now ISO]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import subprocess
import sys
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/Sao_Paulo")
WS = Path("/root/.openclaw/workspace")
DEFAULT_LEDGER = WS / "state/isis_commitment_control/ledger.sqlite3"
TASKS_DB = "/root/isis-task-panel/data/tasks.sqlite3"
SUP_DB = WS / "state/isis_control_supervisor/supervisor.sqlite3"
GOV_DB = WS / "state/isis_notification_governor/governor.sqlite3"

# ---------------------------------------------------------------- léxico (herdado do detector de 29/09/2026)
_VERBOS = ("ver|olhar|falar|conversar|resolver|ligar|mandar|enviar|conferir|checar|pagar|comprar|marcar|"
           "agendar|verificar|fazer|ajustar|organizar|revisar|responder|cobrar|pedir|buscar|levar|pegar|"
           "trocar|renovar|cancelar|alinhar|combinar|acertar|definir|decidir|mexer|arrumar|consertar|"
           "providenciar|preparar|entregar|devolver|avisar|confirmar|retornar|atualizar|analisar|estudar|"
           "agradecer|contratar|orcar|cotar|transferir|depositar|assinar|imprimir|agilizar|tratar")
_PRESENTE = ("vejo|olho|falo|converso|resolvo|ligo|mando|envio|confiro|checo|pago|compro|marco|agendo|"
             "verifico|faco|ajusto|organizo|reviso|respondo|cobro|peco|busco|levo|pego|troco|renovo|"
             "cancelo|alinho|combino|acerto|defino|decido|mexo|arrumo|conserto|providencio|preparo|"
             "entrego|devolvo|aviso|confirmo|retorno|atualizo|analiso|estudo|agradeco|contrato|orco|"
             "coto|transfiro|deposito|assino|imprimo|agilizo|trato")
VERBOS_L = _VERBOS.split("|")
PRESENTE_L = _PRESENTE.split("|")
assert len(VERBOS_L) == len(PRESENTE_L), "listas de verbos desalinhadas"
PRES2INF = dict(zip(PRESENTE_L, VERBOS_L))
VERB_INF = "(?:" + "|".join(sorted(VERBOS_L, key=len, reverse=True)) + ")"
VERB_PRES = "(?:" + "|".join(sorted(PRESENTE_L, key=len, reverse=True)) + ")"
SYN = {"telefonar": "ligar", "adquirir": "comprar", "enviar": "mandar", "checar": "conferir",
       "verificar": "conferir", "cotar": "orcar"}
# formas (inclui substantivos) que identificam o verbo ao derivar a ação de uma tarefa
PRIORITY_FORMS = [
    (r"\b(?:ligacao|ligar|liga|ligo|ligue|telefonar|telefone)\b", "ligar"),
    (r"\b(?:pagamento|pagar|pago|quitar|quitacao)\b", "pagar"),
    (r"\b(?:compra|comprar|compro|comprem|adquirir|aquisicao)\b", "comprar"),
    (r"\b(?:emitir|emissao|emite)\b", "emitir"),
    (r"\b(?:assinar|assinatura)\b", "assinar"),
    (r"\b(?:instalar|instalacao)\b", "instalar"),
]
WEAK = {"fazer", "ver", "resolver", "decidir", "definir", "tratar"}

OBR = re.compile(rf"\b(?:eu\s+)?(?:preciso|precisarei|vou\s+precisar|tenho\s+que|tenho\s+de|vou\s+ter\s+que|devo)\s+(?:de\s+)?(?P<v>{VERB_INF})\b", re.I)
LEMB = re.compile(rf"\b(?:nao\s+posso\s+esquecer|nao\s+esquecer|lembrar)\s+de\s+(?P<v>{VERB_INF})\b", re.I)
FUT_TIME = re.compile(rf"\b(?:depois|amanha|mais\s+tarde|semana\s+que\s+vem|segunda|terca|quarta|quinta|sexta|sabado|domingo|hoje(?:\s+ainda)?|no\s+fim\s+do\s+dia|logo\s+mais)\s*,?\s*(?:eu\s+)?(?P<v>{VERB_PRES})\b", re.I)
VOU = re.compile(rf"\b(?:eu\s+)?vou\s+(?P<v>{VERB_INF})\b(?!\s+(?:se|como|o\s+que)\b)", re.I)
PEND = re.compile(r"\b(?:fica|ficou|deixa|deixo)\s+(?:como\s+)?pendente\b|\btenho\s+(?:uma\s+)?pendencia\b", re.I)
HYP = re.compile(r"\b(?:se\s+eu|talvez|quem\s+sabe|seria\s+(?:bom|legal|interessante|otimo)|poderia|podia|pensando\s+em|pensei\s+em|ideia\s+de|e\s+se|sera\s+que|imagina|daria\s+pra|caso\s+eu|um\s+dia)\b", re.I)
NEG = re.compile(r"\bnao\s+(?:preciso|vou|tenho\s+que|devo)\b", re.I)
CANCEL_SIGNAL = re.compile(r"\b(?:nao\s+vou\s+mais|desisti\s+de|cancela(?:r)?\s+(?:isso|essa|esse)|nao\s+precisa\s+mais)\b", re.I)
REQUEST_ISIS = re.compile(r"\b(?:voce|vc|isis|iris)\s+(?:precisa|tem\s+que|vai|deve)\b|\b(?:me\s+lembr|lembra\s+(?:me|de\s+me)|me\s+avis|cria\s+(?:um\s+)?lembrete|agenda\s+(?:pra|para)\s+mim)", re.I)
PAST_DONE = re.compile(rf"\b(?:ja\s+(?P<v>vi|falei|resolvi|liguei|mandei|paguei|fiz|comprei|enviei|conferi|marquei|agendei|respondi|entreguei|confirmei|assinei)|(?:acabei\s+de)\s+(?P<v2>{VERB_INF}))\b", re.I)
PAST_OTHER = re.compile(r"\b(?:precisei|tive\s+que)\b", re.I)
THIRD = re.compile(r"^(?:[Oo]s?\s+|[Aa]s?\s+)?(?:ele|ela|eles|elas|[A-Z][\w]+(?:\s+[A-Z][\w]+)?)\s+(?:vai|vao|precisa|precisam|tem\s+que|tem\s+de|deve|devem|ficou\s+de)\b|\b(?:disse|falou|prometeu|avisou|contou)\b")
LEISURE = {"jogo", "filme", "serie", "show", "novela", "video", "tv", "programa"}
NEG_ANY = re.compile(r"\b(?:nao|nunca|nem|nada|ninguem)\b", re.I)
CARRY = re.compile(r"^\s*(?:eu\s+)?vou\s+(?:ao|a|na|no|pro|pra|para\s+o|para\s+a)\s+[a-z]+\s*$", re.I)
VOU_PLACE = re.compile(rf"\bvou\s+(?:ao|a|na|no|pro|pra|para\s+o|para\s+a)\s+[a-z]+\s+(?:para\s+|pra\s+)?(?P<v>{VERB_INF})\b", re.I)
MESES = {"janeiro": 1, "fevereiro": 2, "marco": 3, "abril": 4, "maio": 5, "junho": 6, "julho": 7, "agosto": 8,
         "setembro": 9, "outubro": 10, "novembro": 11, "dezembro": 12}
PAST2INF = {"vi": "ver", "falei": "falar", "resolvi": "resolver", "liguei": "ligar", "mandei": "mandar", "paguei": "pagar",
            "fiz": "fazer", "comprei": "comprar", "enviei": "mandar", "conferi": "conferir", "marquei": "marcar",
            "agendei": "agendar", "respondi": "responder", "entreguei": "entregar", "confirmei": "confirmar", "assinei": "assinar"}
LEAD = rf"(?:eu\s+)?(?:(?:preciso|precisarei|vou|tenho\s+que|tenho\s+de|devo|nao\s+posso\s+esquecer\s+de)\b|{VERB_INF}\b|{VERB_PRES}\b)"
SEP = re.compile(rf"\s*[;,]\s*(?={LEAD})|\s+e\s+(?:depois\s+)?(?={LEAD})|\s+depois\s+(?={LEAD})|\s+mas\s+(?={LEAD})", re.I)
PESSOA_RE = re.compile(r"\b(?:com|pra|para|pro|ao|à)\s+(?:(?:[Oo]|[Aa]|[Ss]eu|[Dd]ona|[Dd]ra?\.?)\s+){0,2}"
                       r"([A-ZÁÉÍÓÚÂÊÔÃÕÇ][\wÀ-ÿ]+(?:\s+[A-ZÁÉÍÓÚÂÊÔÃÕÇ][\wÀ-ÿ]+)?)")
NAO_PESSOA = {"Depois", "Amanhã", "Hoje", "Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo",
              "Ísis", "Isis", "Pix", "Eu", "Isso", "Preciso", "Tenho", "Vou", "Kit", "Dia", "Semana"}
STOP = set("de da do das dos a o as os um uma uns umas pra para pro com em na no nas nos e ou que isso essa esse "
           "aquilo ao aos hoje amanha depois ainda mais tarde sem por sobre lá la ja eu me meu minha ele ela "
           "preciso vou tenho devo precisar kit frete reais real valmont isis".split())
PROOF_REQUIRED = re.compile(r"\b(?:nota\s+fiscal|nfs-?e|danfse|emit\w*\s+(?:\w+\s+){0,4}notas?|notas?\s+de\s+recrea\w*|emiss[aã]o|pagamento|pix|boleto|contrato|quita[cç][aã]o)\b", re.I)
CRITICAL_KW = re.compile(r"\b(?:pagamento|cobrar|cobranca|juridic|contrato|saude|medic|vence|vencimento|nota\s+fiscal|nfs-?e)\b", re.I)
CONFIDENTIAL_RE = re.compile(r"exclusivamente\s+privad|confidencial|sigilo|sigiloso|privado\s+com\s+o\s+titular", re.I)
ASSERT_DONE = re.compile(r"\b(?:feito|pronto|liguei|comprei|paguei|resolvido|resolvi|fiz|enviei|assinei|emitid[ao]s?|concluid[ao])\b", re.I)

INVALID_EVIDENCE = {"agenda_evento", "carrinho", "agendamento", "intencao", "mensagem_enviada",
                    "entrega_notificacao", "supressao", "falha_envio", "reserva", "rascunho"}
PROOF_EVIDENCE = {"comprovante", "nota_emitida", "protocolo", "tarefa_concluida_com_evidencia"}
CLOSED_STATUS = {"concluida", "cancelada", "arquivada"}

DEFAULT_POLICY = {
    "lead_hours": 6, "review_hours": 48, "ack_hours": 4, "fail_backoff_min": 30, "suppress_backoff_min": 60,
    "max_digest_items": 5, "quiet_start": 22, "quiet_end": 7, "digest_gap_min": 180,
    "channels": {  # escada progressiva; intervalos e tetos respeitam o governor/pushover existentes
        "telegram_resumo": {"level": 1, "interval_h": 24, "cap_24h": 4},
        "telegram_direto": {"level": 2, "interval_h": 12, "cap_24h": 4},
        "pushover_urgencia": {"level": 3, "interval_h": 12, "cap_24h": 2},
    },
    "isis_internal_review_h": 72,
}


# ---------------------------------------------------------------- utilidades
def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def parse_iso(s):
    if not s:
        return None
    try:
        s = str(s).strip().replace("Z", "+00:00")
        d = datetime.fromisoformat(s)
        return d if d.tzinfo else d.replace(tzinfo=TZ)
    except Exception:
        return None


def strip_accents(s: str) -> str:
    """Remove marcas sem mudar o tamanho (preserva caixa): índices valem para o texto original NFC."""
    s = unicodedata.normalize("NFC", s or "")
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", strip_accents(s).lower()).strip()


def singular(tok: str) -> str:
    return tok[:-1] if len(tok) > 4 and tok.endswith("s") else tok


def verb_class(v):
    return SYN.get(v, v) if v else None


def person_key(p):
    """Primeiro nome (usado só na correlação com tarefas, que é por aproximação)."""
    return norm(p).split(" ")[0] if p else None


def person_full(p):
    return " ".join(sorted(norm(p).split())) if p else ""


def obj_tokens(text: str, person: str | None):
    """Tokens do objeto. Números (até 4 dígitos, sem moeda) entram como '#N': 'parcela 1' != 'parcela 2'; preço não entra."""
    pt = set((norm(person) if person else "").split())
    out = set()
    t0 = re.sub(r"r\$\s*[\d.,]+", " ", norm(text))
    for t in re.findall(r"[a-z]+|\d+", t0):
        if t.isdigit():
            if len(t) <= 4:
                out.add("#" + t)
        elif len(t) >= 3 and t not in STOP and t not in pt:
            out.add(singular(t))
    return out


# ---------------------------------------------------------------- captura
_ABREV = re.compile(r"(?:\b(?:Dr|Dra|Sr|Sra|Prof|Profa|Av|R)\.)$")


def split_sentences(text: str):
    parts, buf = [], ""
    for p in re.split(r"(?<=[.!?\n])\s+", (text or "").strip()):
        buf = (buf + " " + p).strip() if buf else p
        if _ABREV.search(buf):   # "Dr." não encerra frase
            continue
        parts.append(buf); buf = ""
    if buf:
        parts.append(buf)
    return [p.strip() for p in parts if p.strip()]


def _extract_person(orig_seg: str):
    for m in PESSOA_RE.finditer(orig_seg):
        cand = m.group(1).strip()
        if cand.split()[0] not in NAO_PESSOA and not cand.split()[0].isupper():
            return cand
    # fallback: nome próprio solto depois do verbo ("ligar William")
    toks = orig_seg.split()
    if toks and sum(1 for t in toks if t[:1].isupper()) / len(toks) >= 0.5:
        return None  # texto em Title Case: capitalização não indica nome próprio
    for i, t in enumerate(toks[1:], 1):
        w = re.sub(r"[^\wÀ-ÿ]", "", t)
        if w[:1].isupper() and w not in NAO_PESSOA and not w.isupper():
            return w
    return None


def d_invalid_or_past(today, y, mo, day):
    try:
        return today.replace(year=y, month=mo, day=day) < today
    except ValueError:
        return True


def _add_month(d, k=1):
    m = d.month - 1 + k
    return d.year + m // 12, m % 12 + 1


def parse_due(text: str, now: datetime):
    """Prazo ASSUMIDO pelo titular (hoje, amanhã, dia da semana, dia DD). Sem expressão clara: None (usa revisão interna)."""
    t = norm(text)
    today = now.astimezone(TZ).date()

    def eod(d):
        return datetime(d.year, d.month, d.day, 23, 59, tzinfo=TZ)
    if re.search(r"\bhoje\b", t):
        return eod(today)
    if re.search(r"\bamanha\b", t):
        return eod(today + timedelta(days=1))
    for i, d in enumerate(["segunda", "terca", "quarta", "quinta", "sexta", "sabado", "domingo"]):
        if re.search(rf"\b{d}\b", t):
            delta = (i - today.weekday()) % 7 or 7
            return eod(today + timedelta(days=delta))
    m = re.search(r"\bdia\s+(\d{1,2})(?:/(\d{1,2})|\s+de\s+([a-z]+))?\b", t)
    if m:
        day = int(m.group(1))
        month = int(m.group(2)) if m.group(2) else MESES.get(m.group(3) or "", None)
        nm = bool(re.search(r"\bmes\s+que\s+vem\b", t))
        y, mo = (today.year, month) if month else (_add_month(today, 1 if nm else 0))
        for _ in range(14):  # avança mês a mês até uma data válida e futura (ou de hoje)
            try:
                d = today.replace(year=y, month=mo, day=day)
                if d >= today:
                    return eod(d)
            except ValueError:
                pass
            if month and not nm:
                y += 1 if d_invalid_or_past(today, y, mo, day) else 0
                if y > today.year + 2:
                    return None
            else:
                y, mo = _add_month(datetime(y, mo, 1), 1)
        return None
    return None


def _classify(seg_a: str, seg_o: str, prev):
    """Classe de UM segmento. prev = (classe, tipo) do segmento anterior para herdar o modo (coordenação)."""
    if "?" in seg_a:
        return {"class": "question"}
    if REQUEST_ISIS.search(seg_a):
        return {"class": "request_to_isis"}
    if CANCEL_SIGNAL.search(seg_a):
        return {"class": "cancel_signal"}
    if NEG.search(seg_a):
        return {"class": "negated"}
    if THIRD.search(seg_o):
        return {"class": "third_party"}
    if HYP.search(seg_a):
        return {"class": "idea"}
    m = PAST_DONE.search(seg_a)
    if m:
        if NEG_ANY.search(seg_a):
            return {"class": "negated"}
        v = (m.group("v") or "").lower()
        verb = PAST2INF.get(v) or (m.group("v2") or "").lower() or None
        return {"class": "done_signal", "verb": verb}
    if PAST_OTHER.search(seg_a):
        return {"class": "past"}
    if CARRY.search(seg_a):  # "vou ao banco e pagar a conta": o segundo trecho herda o modo
        return {"class": "carry", "carry": "intencao_futura"}
    for kind, rx in (("obrigacao", OBR), ("lembrete_proprio", LEMB), ("intencao_futura", FUT_TIME), ("intencao_futura", VOU_PLACE), ("intencao_futura", VOU)):
        m = rx.search(seg_a)
        if m:
            v = m.group("v").lower()
            verb = PRES2INF.get(v, v)
            if verb == "ver" and LEISURE & obj_tokens(seg_a[m.end("v"):], None):
                return {"class": "none"}  # "vou ver o jogo": lazer, não compromisso
            return {"class": "commitment", "kind": kind, "verb": verb, "tail_from": m.end("v")}
    if PEND.search(seg_a):
        return {"class": "commitment", "kind": "pendencia", "verb": None, "tail_from": 0}
    # coordenação: "... e comprar a samambaia" herda o modo do compromisso anterior
    if prev and prev[0] in ("commitment", "idea", "carry") and prev[1] != "pendencia":
        m = re.match(rf"\s*(?:eu\s+)?(?P<v>{VERB_INF}|{VERB_PRES})\b", seg_a, re.I)
        if m:
            v = m.group("v").lower()
            if prev[0] == "idea":
                return {"class": "idea"}
            if prev[0] == "carry" and LEISURE & obj_tokens(seg_a[m.end("v"):], None):
                return {"class": "none"}
            return {"class": "commitment", "kind": prev[1], "verb": PRES2INF.get(v, v), "tail_from": m.end("v"), "inherited": True}
    return {"class": "none"}


def detect_all(text: str, now: datetime | None = None):
    """Devolve a lista de segmentos classificados; só class == 'commitment' vira cobrança."""
    now = now or utcnow()
    text = unicodedata.normalize("NFC", (text or "").strip())
    if len(text) < 8:
        return []
    if len(text) > 6000:  # nunca descartar em silêncio: registra como ignorado
        return [{"class": "ignored_too_long", "sentence": text[:80] + "..."}]
    out = []
    for sentence in split_sentences(text):
        a = strip_accents(sentence)
        spans, last = [], 0
        for m in SEP.finditer(a):
            spans.append((last, m.start()))
            last = m.end()
        spans.append((last, len(a)))
        prev = None
        for s, e in spans:
            seg_a, seg_o = a[s:e].strip(), sentence[s:e].strip()
            if not seg_a:
                continue
            c = _classify(seg_a, seg_o, prev)
            c.update({"sentence": seg_o})
            if c["class"] == "commitment":
                tail_o = seg_o[c["tail_from"]:] if c.get("tail_from") else seg_o
                person = _extract_person(seg_o)
                c["person"] = person
                c["action"] = re.sub(r"^(?:ah|ok|ta|beleza|entao)[,\s]+", "", seg_o, flags=re.I).rstrip(".! ")
                c["objects"] = sorted(obj_tokens(tail_o, person))
                c["due_at"] = parse_due(seg_o, now)
            elif c["class"] == "done_signal":
                c["person"] = _extract_person(seg_o)
                c["objects"] = sorted(obj_tokens(seg_o, c["person"]) - set(PAST2INF))
            elif c["class"] == "cancel_signal":
                mv = re.search(rf"\b(?P<v>{VERB_INF})\b", seg_a, re.I)
                c["verb"] = mv.group("v").lower() if mv else None
                c["person"] = _extract_person(seg_o)
                c["objects"] = sorted(obj_tokens(seg_o[mv.end():] if mv else seg_o, c["person"]))
            out.append(c)
            prev = (c["class"], c.get("kind") or c.get("carry"))
    return out


def fingerprint(verb, person, objs, extra="") -> str:
    """Independente de canal, data e ID de origem. Sem pessoa e sem objeto, só o texto idêntico é o mesmo compromisso."""
    raw = "|".join([verb_class(verb) or "", person_full(person), " ".join(sorted(objs or []))])
    if not person and not objs:
        raw += "|" + norm(extra)
    return hashlib.sha256(raw.encode()).hexdigest()


def similar(a: dict, b: dict) -> bool:
    """a/b: {verb, person, objs}. Mesma ação entre canais com redação diferente. Na dúvida, NÃO funde (duplicata é melhor que perda)."""
    if not a["verb"] or verb_class(a["verb"]) != verb_class(b["verb"]):
        return False
    pa = frozenset(norm(a["person"]).split()) if a["person"] else None
    pb = frozenset(norm(b["person"]).split()) if b["person"] else None
    if bool(pa) != bool(pb) or (pa and pa != pb):
        return False
    oa, ob = set(a["objs"]), set(b["objs"])
    na, nb = {o for o in oa if o.startswith("#")}, {o for o in ob if o.startswith("#")}
    if na and nb and not (na & nb):
        return False
    aa, ab = oa - na, ob - nb
    if aa and ab:
        return len(aa & ab) / len(aa | ab) >= 0.67
    if not aa and not ab:
        return bool(pa)
    return False


# ---------------------------------------------------------------- ledger
class Ledger:
    def __init__(self, path=":memory:"):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.c = sqlite3.connect(str(path), timeout=30)
        self.c.row_factory = sqlite3.Row
        self.c.executescript("""
        create table if not exists commitments(
          id integer primary key, fp text unique, verb text, person text, objs text, action text,
          responsible text not null default 'valmont', state text not null default 'open',
          confidential integer default 0, requires_proof integer default 0, critical integer default 0,
          due_at text, first_due_at text, due_kind text, review_at text, snooze_until text, ack_until text, ack_channel text,
          created_at text, updated_at text, closed_at text, close_evidence text);
        create table if not exists sources(
          id integer primary key, cid integer, channel text, source_id text, text_hash text, seen_at text,
          unique(channel, source_id));
        create table if not exists task_refs(cid integer, task_id integer, role text, primary key(cid, task_id));
        create table if not exists events(
          id integer primary key, cid integer, ts text, kind text, channel text, detail text);
        """)

    def log(self, cid, kind, now, channel=None, **detail):
        self.c.execute("insert into events(cid,ts,kind,channel,detail) values(?,?,?,?,?)",
                       (cid, iso(now), kind, channel, json.dumps(detail, ensure_ascii=False, default=str)))

    def get(self, cid):
        return self.c.execute("select * from commitments where id=?", (cid,)).fetchone()

    def by_fp(self, fp):
        return self.c.execute("select * from commitments where fp=?", (fp,)).fetchone()

    def live(self):
        return self.c.execute("select * from commitments where state in ('open','ambiguous_review','aguardando_prova') order by id").fetchall()

    def by_task(self, task_ids):
        for tid in task_ids:
            r = self.c.execute("select c.* from task_refs t join commitments c on c.id=t.cid where t.task_id=? and c.state in "
                               "('open','ambiguous_review','aguardando_prova') order by c.id limit 1", (tid,)).fetchone()
            if r:
                return r
        return None

    def find_similar(self, verb, person, objs):
        probe = {"verb": verb, "person": person, "objs": set(objs)}
        for r in self.live():
            if similar(probe, {"verb": r["verb"], "person": r["person"], "objs": set(json.loads(r["objs"] or "[]"))}):
                return r
        return None

    def events(self, cid, kind=None):
        q, a = "select * from events where cid=?", [cid]
        if kind:
            q, a = q + " and kind=?", a + [kind]
        return self.c.execute(q + " order by id", a).fetchall()

    def commit(self):
        self.c.commit()


def _insert(ledger, now, *, verb, person, objs, action, responsible="valmont", due=None, due_kind=None,
            first_due=None, confidential=0, requires_proof=0, critical=0, state="open", policy=DEFAULT_POLICY, fp=None):
    fp = fp or fingerprint(verb, person, objs) if verb else "task:" + hashlib.sha256(action.encode()).hexdigest()[:16]
    review = None if due_kind == "assumido" else iso(now + timedelta(hours=policy["review_hours"]))
    cur = ledger.c.execute(
        """insert into commitments(fp,verb,person,objs,action,responsible,state,confidential,requires_proof,critical,
           due_at,first_due_at,due_kind,review_at,created_at,updated_at) values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (fp, verb, person, json.dumps(sorted(objs or [])), action, responsible, state, confidential, requires_proof,
         critical, iso(due) if due else None, iso(first_due or due) if (first_due or due) else None,
         due_kind or ("revisao_interna" if not due else "assumido"), review, iso(now), iso(now)))
    return cur.lastrowid


def _add_source(ledger, cid, channel, source_id, text, now):
    h = hashlib.sha256(norm(text).encode()).hexdigest()[:16]
    try:
        ledger.c.execute("insert into sources(cid,channel,source_id,text_hash,seen_at) values(?,?,?,?,?)",
                         (cid, channel, str(source_id), h, iso(now)))
        return True
    except sqlite3.IntegrityError:
        return False  # mesma mensagem reprocessada: idempotente


# ---------------------------------------------------------------- correlação com tarefas
def _task_fields(t):
    prim = norm(" ".join(str(t.get(k) or "") for k in ("title", "waiting_for", "next_action", "contact_tag")))
    sec = norm(" ".join(str(t.get(k) or "") for k in ("description", "context_summary", "waiting_reason")))
    return prim, sec


def _verb_in(verb, text):
    if not verb:
        return False
    v = verb_class(verb)
    for rx, inf in PRIORITY_FORMS:
        if inf == v and re.search(rx, text):
            return True
    forms = {v} | {k for k, x in PRES2INF.items() if verb_class(x) == v}
    return any(re.search(rf"\b{re.escape(f)}\b", text) for f in forms)


def correlate(c: dict, tasks):
    """c: {verb, person, objs}. Devolve candidatos ordenados por score (>=0.6 vincula; 0.35-0.6 revisão)."""
    out = []
    pk = person_key(c.get("person"))
    objs = set(c.get("objs") or [])
    for t in tasks:
        if norm(t.get("status")) in CLOSED_STATUS or t.get("completed_at") or t.get("hidden_at"):
            continue
        prim, sec = _task_fields(t)
        score = 0.0
        if pk and re.search(rf"\b{re.escape(pk)}\b", prim):
            score += 0.40
        if _verb_in(c.get("verb"), prim):
            score += 0.25
        elif _verb_in(c.get("verb"), sec):
            score += 0.10
        if objs:
            hit = sum(1 for o in objs if re.search(rf"\b{re.escape(o)}", prim + " " + sec))
            score += 0.35 * hit / len(objs)
        elif pk and score >= 0.40:
            score += 0.0
        if score >= 0.35:
            out.append({"task_id": t["id"], "score": round(score, 2), "owner": t.get("owner"), "status": t.get("status")})
    return sorted(out, key=lambda x: (-x["score"], 0 if norm(x["owner"]) == "valmont" else 1, x["task_id"]))


# ---------------------------------------------------------------- ingestão multicanal
def ingest(ledger: Ledger, text: str, channel: str, source_id, now: datetime | None = None, tasks=(),
           authenticated_owner=False, policy=DEFAULT_POLICY):
    """Captura -> deduplica entre canais -> correlaciona com tarefas -> grava no ledger. Não cria tarefa, não envia nada."""
    now = now or utcnow()
    result = {"commitments": [], "ignored": [], "completion_signals": [], "cancel_signals": [], "mutated": False}
    for seg in detect_all(text, now):
        cls = seg["class"]
        if cls == "commitment":
            objs, person, verb = seg["objects"], seg["person"], seg["verb"]
            fp = fingerprint(verb, person, objs, seg["sentence"])
            existing = ledger.by_fp(fp) or ledger.find_similar(verb, person, objs)
            cands = []
            if not existing:  # âncora por tarefa: a mesma tarefa canônica = o mesmo compromisso, mesmo com redação/nome diferente
                cands = correlate({"verb": verb, "person": person, "objs": objs}, tasks)
                existing = ledger.by_task([x["task_id"] for x in cands if x["score"] >= 0.6])
            entry = {"action": seg["action"], "verb": verb, "person": person, "fp": fp[:12],
                     "due_at": iso(seg["due_at"]) if seg.get("due_at") else None}
            if existing:
                added = _add_source(ledger, existing["id"], channel, source_id, seg["sentence"], now)
                if added:
                    ledger.log(existing["id"], "merged", now, channel, source_id=str(source_id))
                    result["mutated"] = True
                    if seg.get("due_at") and existing["due_kind"] != "assumido":  # prazo dito pelo próprio titular passa a valer
                        ledger.c.execute("update commitments set due_at=?, first_due_at=coalesce(first_due_at,?), due_kind='assumido', updated_at=? where id=?",
                                         (iso(seg["due_at"]), iso(seg["due_at"]), iso(now), existing["id"]))
                        ledger.log(existing["id"], "due_assumed", now, channel, due=iso(seg["due_at"]))
                entry.update({"status": "merged" if added else "already_seen", "cid": existing["id"]})
            else:
                strong = [x for x in cands if x["score"] >= 0.6]
                weak = [x for x in cands if 0.35 <= x["score"] < 0.6]
                due = seg.get("due_at")
                state = "ambiguous_review" if (weak and not strong) else "open"
                cid = _insert(ledger, now, verb=verb, person=person, objs=objs, action=seg["action"], due=due,
                              due_kind="assumido" if due else None,
                              requires_proof=int(bool(PROOF_REQUIRED.search(seg["sentence"]))),
                              critical=int(bool(CRITICAL_KW.search(seg["sentence"]))), state=state, policy=policy, fp=fp)
                _add_source(ledger, cid, channel, source_id, seg["sentence"], now)
                for i, x in enumerate(strong):
                    ledger.c.execute("insert or ignore into task_refs values(?,?,?)", (cid, x["task_id"], "canonical" if i == 0 else "related"))
                ledger.log(cid, "captured", now, channel, source_id=str(source_id), trigger=seg["kind"],
                           linked=[x["task_id"] for x in strong], review=[x["task_id"] for x in weak])
                result["mutated"] = True
                entry.update({"status": state if state != "open" else ("linked_task" if strong else "new"),
                              "cid": cid, "tasks": [x["task_id"] for x in strong] or [x["task_id"] for x in weak],
                              "propose_task": not (strong or weak)})
            result["commitments"].append(entry)
        elif cls == "done_signal":
            hit = ledger.find_similar(seg.get("verb"), seg.get("person"), seg.get("objects") or [])
            sig = {"sentence": seg["sentence"], "cid": hit["id"] if hit else None,
                   "applied": False, "needs_authenticated_owner": not authenticated_owner}
            result["completion_signals"].append(sig)
            if hit and authenticated_owner:
                r = resolve(ledger, hit["id"], "done", channel=channel, authenticated_owner=True, now=now,
                            evidence={"kind": "titular_confirmou", "text": seg["sentence"]})
                sig["applied"], sig["resolution"] = r["ok"], r["state"]
                result["mutated"] = result["mutated"] or r["ok"]
        elif cls == "cancel_signal":
            hit = ledger.find_similar(seg.get("verb"), seg.get("person"), seg.get("objects") or [])
            result["cancel_signals"].append({"sentence": seg["sentence"], "cid": hit["id"] if hit else None,
                                             "applied": False, "note": "cancelamento exige comando explícito (resolve cancel)"})
        else:
            result["ignored"].append({"class": cls, "sentence": seg["sentence"]})
    ledger.commit()
    return result


# ---------------------------------------------------------------- derivação a partir das tarefas existentes
def derive_action(task: dict):
    text = norm(" ".join(str(task.get(k) or "") for k in ("waiting_for", "next_action", "title")))
    for rx, inf in PRIORITY_FORMS:
        if re.search(rx, text):
            return inf
    for m in re.finditer(rf"\b({VERB_INF})\b", text):
        if m.group(1) not in WEAK:
            return m.group(1)
    m = re.search(rf"\b({VERB_INF})\b", text)
    return m.group(1) if m else None


def task_responsible(t):
    st, wf, own = norm(t.get("status")), norm(t.get("waiting_for")), norm(t.get("owner"))
    if st == "aguardando_valmont" or wf.startswith("valmont") or own == "valmont":
        return "valmont"
    return "isis"


def sync_from_tasks(ledger: Ledger, tasks, now=None, watch_ids=(), policy=DEFAULT_POLICY):
    """Cria/atualiza compromissos do Valmont (e os explicitamente observados) a partir das tarefas, sem copiá-las.
    Tarefas que descrevem a MESMA ação (verbo+pessoa) viram UM compromisso canônico, com as outras em task_refs."""
    now = now or utcnow()
    report = {"canonical": [], "merged": []}
    cand = []
    for t in tasks:
        if norm(t.get("status")) in CLOSED_STATUS or t.get("completed_at") or t.get("hidden_at"):
            continue
        resp = task_responsible(t)
        if resp != "valmont" and t["id"] not in watch_ids:
            continue
        blob = " ".join(str(t.get(k) or "") for k in ("title", "description", "waiting_for", "waiting_reason", "next_action"))
        conf = bool(CONFIDENTIAL_RE.search(blob))
        verb = derive_action(t)
        tag = re.split(r"[|/]", str(t.get("contact_tag") or ""))[0].strip()
        person = None if conf else (tag or None)
        objs = set() if not verb else obj_tokens(str(t.get("waiting_for") or t.get("title") or ""), person) - {verb, verb_class(verb) or ""}
        if verb in ("ligar",):  # ação de contato: a identidade é verbo + pessoa
            objs = set()
        cand.append((t, resp, conf, verb, person, objs))
    # canônico: dono Valmont, depois waiting_for "Valmont", depois menor id
    cand.sort(key=lambda x: (0 if norm(x[0].get("owner")) == "valmont" else 1,
                             0 if norm(x[0].get("waiting_for")).startswith("valmont") else 1, x[0]["id"]))
    for t, resp, conf, verb, person, objs in cand:
        due = parse_iso(t.get("due_at"))
        existing = ledger.by_task([t["id"]])
        if not existing and verb and (person or objs):
            fp = fingerprint(verb, person, objs)
            existing = ledger.by_fp(fp) or ledger.find_similar(verb, person, objs)
        if existing:
            ledger.c.execute("insert or ignore into task_refs values(?,?,?)", (existing["id"], t["id"], "related"))
            if due and (not existing["first_due_at"] or iso(due) < existing["first_due_at"]):
                ledger.c.execute("update commitments set first_due_at=? where id=?", (iso(due), existing["id"]))
            report["merged"].append({"task_id": t["id"], "cid": existing["id"]})
            ledger.log(existing["id"], "linked", now, "tarefa", task_id=t["id"])
            continue
        action = str(t.get("waiting_for") if resp == "valmont" and t.get("waiting_for") not in (None, "", "-") else t.get("next_action") or t.get("title") or "")[:300]
        blob = " ".join(str(t.get(k) or "") for k in ("title", "next_action", "waiting_for"))
        pr = norm(t.get("priority"))
        cid = ledger.c.execute("select id from commitments where fp=?", ("task:" + hashlib.sha256(action.encode()).hexdigest()[:16],)).fetchone()
        if cid:
            continue
        cid = _insert(ledger, now, verb=verb if (verb and (person or objs)) else None, person=person, objs=objs, action=action,
                      responsible=resp, due=due, due_kind="assumido" if due else None, first_due=due,
                      confidential=int(conf), requires_proof=int(bool(PROOF_REQUIRED.search(blob))),
                      critical=int(pr in ("alta", "urgente") or bool(CRITICAL_KW.search(blob))), policy=policy)
        ledger.c.execute("insert or ignore into task_refs values(?,?,?)", (cid, t["id"], "canonical"))
        ledger.log(cid, "captured", now, "tarefa", task_id=t["id"])
        report["canonical"].append({"cid": cid, "task_id": t["id"], "responsible": resp, "confidential": conf})
    ledger.commit()
    return report


# ---------------------------------------------------------------- fechamento
def _validate_evidence(c, evidence, authenticated_owner):
    if not evidence or not evidence.get("kind"):
        return False, "sem_evidencia"
    k = evidence["kind"]
    if k in INVALID_EVIDENCE:
        return False, f"{k}_nao_e_prova_de_execucao"
    if k == "titular_confirmou":
        if not authenticated_owner:
            return False, "confirmacao_exige_canal_autenticado_do_titular"
        txt = evidence.get("text") or ""
        if "?" in txt or NEG_ANY.search(norm(txt)) or re.search(r"\b(?:sera\s+que|talvez|se|disse|falou)\b", norm(txt)) \
                or not ASSERT_DONE.search(norm(txt)):
            return False, "texto_nao_afirma_conclusao"
        return (True, "titular") if not c["requires_proof"] else (False, "exige_comprovante")
    if k in PROOF_EVIDENCE:
        return (True, k) if len(str(evidence.get("ref") or "").strip()) >= 4 else (False, "comprovante_sem_referencia")
    return False, "evidencia_desconhecida"


def resolve(ledger: Ledger, cid, action, *, channel, authenticated_owner=False, evidence=None, new_review_at=None, now=None):
    now = now or utcnow()
    c = ledger.get(cid)
    if not c:
        return {"ok": False, "state": None, "reason": "inexistente"}
    if c["state"] in ("done", "cancelled"):
        return {"ok": False, "state": c["state"], "reason": "ja_encerrado"}
    if action == "ack":
        until = now + timedelta(hours=DEFAULT_POLICY["ack_hours"])
        ledger.c.execute("update commitments set ack_until=?, ack_channel=?, updated_at=? where id=?", (iso(until), channel, iso(now), cid))
        ledger.log(cid, "ack", now, channel, until=iso(until), closes_other_channels=False)
        ledger.commit()
        return {"ok": True, "state": c["state"], "reason": "ciente_so_neste_canal"}
    if action in ("postpone", "cancel") and not authenticated_owner:
        ledger.log(cid, "rejected_" + action, now, channel, reason="canal_nao_autenticado")
        ledger.commit()
        return {"ok": False, "state": c["state"], "reason": "exige_titular_autenticado"}
    if action == "postpone":
        nr = parse_iso(new_review_at) if isinstance(new_review_at, str) else new_review_at
        if not nr or nr <= now:
            return {"ok": False, "state": c["state"], "reason": "nova_revisao_obrigatoria_no_futuro"}
        ledger.c.execute("update commitments set review_at=?, snooze_until=?, updated_at=? where id=?", (iso(nr), iso(nr), iso(now), cid))
        ledger.log(cid, "postponed", now, channel, previous_due=c["due_at"], first_due=c["first_due_at"], new_review=iso(nr))
        ledger.commit()
        return {"ok": True, "state": c["state"], "reason": "adiado_com_historico"}
    if action == "cancel":
        ledger.c.execute("update commitments set state='cancelled', closed_at=?, updated_at=? where id=?", (iso(now), iso(now), cid))
        ledger.log(cid, "cancelled", now, channel)
        ledger.commit()
        return {"ok": True, "state": "cancelled", "reason": "cancelado_pelo_titular"}
    if action == "done":
        ok, why = _validate_evidence(c, evidence, authenticated_owner)
        if not ok:
            if c["requires_proof"] and evidence and evidence.get("kind") == "titular_confirmou" and authenticated_owner and why == "exige_comprovante":
                ledger.c.execute("update commitments set state='aguardando_prova', updated_at=? where id=?", (iso(now), cid))
                ledger.log(cid, "done_pending_proof", now, channel)
                ledger.commit()
                return {"ok": False, "state": "aguardando_prova", "reason": why}
            ledger.log(cid, "rejected_done", now, channel, reason=why)
            ledger.commit()
            return {"ok": False, "state": c["state"], "reason": why}
        ledger.c.execute("update commitments set state='done', closed_at=?, close_evidence=?, updated_at=? where id=?",
                         (iso(now), json.dumps(evidence, ensure_ascii=False), iso(now), cid))
        ledger.log(cid, "done", now, channel, evidence=evidence.get("kind"))
        pend = {r["channel"] for r in ledger.c.execute("select distinct channel from events where cid=? and kind='delivered'", (cid,))}
        for ch in sorted(pend):  # a cobrança é encerrada em TODOS os canais, porque há evidência
            ledger.log(cid, "cobranca_encerrada", now, ch, by_evidence=evidence.get("kind"))
        ledger.commit()
        return {"ok": True, "state": "done", "reason": why, "closed_channels": sorted(pend)}
    return {"ok": False, "state": c["state"], "reason": "acao_desconhecida"}


# ---------------------------------------------------------------- cobrança progressiva (plano; envio é injetado)
def _ref_time(c):
    return parse_iso(c["due_at"]) if c["due_kind"] == "assumido" and c["due_at"] else parse_iso(c["review_at"]) or parse_iso(c["due_at"])


def _level(c, delta_h, policy):
    if delta_h < 0:
        return 1
    if c["critical"] or delta_h >= 24:
        return 3
    return 2


def _recent(ledger, kind, since, cid=None, channel=None):
    """Conta MENSAGENS (ts distintos), não itens: um resumo com 5 compromissos é 1 entrega."""
    q, a = "select count(distinct ts) from events where kind=? and ts>=?", [kind, iso(since)]
    if cid is not None:
        q, a = q + " and cid=?", a + [cid]
    if channel:
        q, a = q + " and channel=?", a + [channel]
    return ledger.c.execute(q, a).fetchone()[0]


def _last(ledger, cid, kind, channel):
    r = ledger.c.execute("select ts from events where cid=? and kind=? and channel=? order by id desc limit 1", (cid, kind, channel)).fetchone()
    return parse_iso(r[0]) if r else None


def suggest_windows(free_windows, minutes=30, protected=(("12:00", "13:30"),), limit=3):
    """Próxima ação mínima quando a agenda está bloqueada: janelas livres reais (fornecidas pela agenda), fora de faixas protegidas. Não cria evento."""
    out = []
    for w in free_windows or []:
        s, e = parse_iso(w.get("inicio") or w.get("start")), parse_iso(w.get("fim") or w.get("end"))
        if not s or not e or (e - s).total_seconds() < minutes * 60:
            continue
        s_l, e_l = s.astimezone(TZ), e.astimezone(TZ)
        bad = False
        for ps, pe in protected:
            p0 = s_l.replace(hour=int(ps[:2]), minute=int(ps[3:]), second=0)
            p1 = s_l.replace(hour=int(pe[:2]), minute=int(pe[3:]), second=0)
            if s_l < p1 and e_l > p0:
                s_l = max(s_l, p1) if s_l >= p0 else s_l
                if (e_l - s_l).total_seconds() < minutes * 60 or s_l < p0 and e_l > p0 and (p0 - s_l).total_seconds() < minutes * 60:
                    bad = True
        if not bad:
            out.append({"inicio": iso(s_l), "fim": iso(e_l), "minutos": int((e_l - s_l).total_seconds() // 60)})
    return out[:limit]


def render_item(c, now):
    if c["confidential"]:
        return "Compromisso privado (ver tarefa vinculada)"
    ref = _ref_time(c)
    late = ""
    if ref and ref < now:
        d = int((now - ref).total_seconds() // 86400)
        first = parse_iso(c["first_due_at"])
        late = f" - vencido há {d} dia(s)" if d else " - vencido hoje"
        if first and first.date() < ref.date():
            late += f" (1ª data {first.astimezone(TZ):%d/%m})"
    return f"{c['action'][:110]}{late}"


def plan(ledger: Ledger, now: datetime | None = None, policy=None, free_windows=None):
    """Plano de cobrança (dry-run puro: não grava nada). Só vai ao plano o que respeita silêncio, teto, intervalo e backoff."""
    now = now or utcnow()
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    pol = {**DEFAULT_POLICY, **(policy or {})}
    lh = now.astimezone(TZ).hour
    quiet = lh >= pol["quiet_start"] or lh < pol["quiet_end"]
    by_channel, deferred, internal = {}, [], []
    for c in ledger.live():
        ref = _ref_time(c)
        if not ref:
            continue
        delta_h = (now - ref).total_seconds() / 3600
        cid = c["id"]
        if c["responsible"] != "valmont":
            if delta_h >= pol["isis_internal_review_h"] and not _recent(ledger, "internal_review", now - timedelta(hours=24), cid):
                internal.append({"cid": cid, "action": "revisão interna (Ísis) e, sem prova, escalar ao Valmont", "overdue_h": round(delta_h)})
            continue
        if delta_h < -pol["lead_hours"]:
            continue
        sn, ak = parse_iso(c["snooze_until"]), parse_iso(c["ack_until"])
        if sn and sn > now:
            deferred.append({"cid": cid, "reason": "adiado_ate_" + iso(sn)}); continue
        level = _level(c, delta_h, pol)
        if c["state"] == "aguardando_prova":
            level = max(level, 2)
        name = next(n for n, v in pol["channels"].items() if v["level"] == level)
        # fallback: canal com 3+ falhas em 24h cede ao nível abaixo
        fails = _recent(ledger, "failed", now - timedelta(hours=24), cid, name)
        if fails >= 3 and level > 1:
            name = next(n for n, v in pol["channels"].items() if v["level"] == level - 1)
        ch = pol["channels"][name]
        if ak and ak > now and c["ack_channel"] == name:
            deferred.append({"cid": cid, "reason": "ciente_neste_canal", "channel": name}); continue
        last_ok = _last(ledger, cid, "delivered", name)
        if last_ok and (now - last_ok).total_seconds() < ch["interval_h"] * 3600:
            deferred.append({"cid": cid, "reason": "intervalo_do_canal", "channel": name}); continue
        lf, ls = _last(ledger, cid, "failed", name), _last(ledger, cid, "suppressed", name)
        if lf and (now - lf).total_seconds() < pol["fail_backoff_min"] * 60:
            deferred.append({"cid": cid, "reason": "backoff_apos_falha", "channel": name}); continue
        if ls and (now - ls).total_seconds() < pol["suppress_backoff_min"] * 60:
            deferred.append({"cid": cid, "reason": "backoff_apos_supressao", "channel": name}); continue
        if quiet:
            deferred.append({"cid": cid, "reason": "horario_de_silencio", "channel": name}); continue
        last_digest = ledger.c.execute("select max(ts) from events where kind='delivered' and channel=?", (name,)).fetchone()[0]
        if last_digest and (now - parse_iso(last_digest)).total_seconds() < pol["digest_gap_min"] * 60:
            deferred.append({"cid": cid, "reason": "intervalo_entre_resumos", "channel": name}); continue
        if _recent(ledger, "delivered", now - timedelta(hours=24), channel=name) >= ch["cap_24h"]:
            deferred.append({"cid": cid, "reason": "teto_24h_do_canal", "channel": name}); continue
        by_channel.setdefault(name, []).append((level, delta_h, c))
    channels = {}
    for name, items in by_channel.items():
        items.sort(key=lambda x: (-x[1], x[2]["id"]))
        shown = items[:pol["max_digest_items"]]
        over = items[pol["max_digest_items"]:]
        lines = [f"#{x[2]['id']} {render_item(x[2], now)}" for x in shown]
        if over:
            lines.append(f"+{len(over)} outro(s) seguem na fila")
        bucket = int(now.timestamp() // (pol["channels"][name]["interval_h"] * 3600))
        entry = {"title": f"{len(items)} compromisso(s) seu(s) em aberto",
                 "text": "\n".join(lines) + "\nResponda: feito | adiar para DD/MM | cancelar",
                 "shown": [x[2]["id"] for x in shown], "overflow": [x[2]["id"] for x in over],
                 "dedup_key": f"cc:{name}:{bucket}", "level": pol["channels"][name]["level"]}
        if free_windows is not None:
            entry["janelas_sugeridas"] = suggest_windows(free_windows)
        channels[name] = entry
    return {"dry_run": True, "now": iso(now), "quiet_hours": quiet, "channels": channels, "deferred": deferred, "internal_reviews": internal}


def record_delivery(ledger: Ledger, cids, channel, outcome, now=None, **detail):
    """Só 'delivered' conta como entrega. Supressão e falha são registradas e NÃO encerram nem adiam a cobrança além do backoff."""
    assert outcome in ("delivered", "suppressed", "failed")
    now = now or utcnow()
    for cid in cids:
        ledger.log(cid, outcome, now, channel, **detail)
    ledger.commit()


def covered_task_ids(ledger: Ledger):
    """Tarefas já cobertas por compromisso vivo: as rotinas existentes (pushover_cobranca) podem usar isto para não cobrar em dobro."""
    return sorted({r[0] for r in ledger.c.execute(
        "select t.task_id from task_refs t join commitments c on c.id=t.cid where c.state in ('open','aguardando_prova','ambiguous_review') and c.responsible='valmont'")})


# ---------------------------------------------------------------- diagnóstico read-only
def _ro(path):
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10)


def diagnose(tasks_db=TASKS_DB, sup_db=SUP_DB, gov_db=GOV_DB, systemctl=None, now=None):
    now = now or utcnow()
    systemctl = systemctl or (lambda *a: subprocess.run(["systemctl", *a], capture_output=True, text=True).stdout.strip())
    out = {"as_of": iso(now)}
    out["supervisor_timer"] = {"is_enabled": systemctl("is-enabled", "isis-control-executive-supervisor.timer"),
                               "is_active": systemctl("is-active", "isis-control-executive-supervisor.timer")}
    try:
        s = _ro(sup_db)
        out["supervisor_runs"] = dict(zip(["runs", "with_alert", "last_run"], s.execute("select count(*), sum(alerts_sent>0), max(started_at) from runs").fetchone()))
        out["supervisor_watch"] = dict(zip(["open", "alerted_at_least_once"], s.execute("select count(*), sum(alert_count>0) from task_watch where resolved_at is null").fetchone()))
        s.close()
    except Exception as e:
        out["supervisor_error"] = repr(e)
    try:
        g = _ro(gov_db)
        out["governor"] = {f"{int(sup)}:{rsn}": n for sup, rsn, n in g.execute("select suppressed,reason,count(*) from anti_limbo_delivery group by 1,2")}
        out["governor_last_delivered"] = g.execute("select max(sent_at) from anti_limbo_delivery where suppressed=0").fetchone()[0]
        g.close()
    except Exception as e:
        out["governor_error"] = repr(e)
    try:
        t = _ro(tasks_db)
        q = ("select count(*) from tasks where status='aguardando_valmont' and completed_at is null and hidden_at is null")
        out["aguardando_valmont"] = {
            "total": t.execute(q).fetchone()[0],
            "vencidas_mais_de_3_dias_fora_da_janela_do_pushover": t.execute(
                q + " and due_at is not null and date(substr(due_at,1,10)) < date(?, '-3 day')", (now.astimezone(TZ).date().isoformat(),)).fetchone()[0]}
        t.close()
    except Exception as e:
        out["tasks_error"] = repr(e)
    return out


# ---------------------------------------------------------------- CLI
def _tasks_for_cli(path):
    c = _ro(path)
    c.row_factory = sqlite3.Row
    rows = [dict(r) for r in c.execute("select id,title,description,status,owner,priority,waiting_for,waiting_reason,next_action,context_summary,due_at,contact_tag,completed_at,hidden_at from tasks")]
    c.close()
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("detect"); d.add_argument("--text", required=True)
    i = sub.add_parser("ingest")
    i.add_argument("--text", required=True); i.add_argument("--channel", required=True); i.add_argument("--source-id", required=True)
    i.add_argument("--ledger", default=":memory:"); i.add_argument("--tasks-db"); i.add_argument("--apply", action="store_true")
    i.add_argument("--owner-authenticated", action="store_true")
    g = sub.add_parser("diagnose")
    g.add_argument("--tasks-db", default=TASKS_DB); g.add_argument("--supervisor-db", default=str(SUP_DB)); g.add_argument("--governor-db", default=str(GOV_DB))
    p = sub.add_parser("plan"); p.add_argument("--ledger", required=True); p.add_argument("--now")
    a = ap.parse_args(argv)
    if a.cmd == "detect":
        segs = detect_all(a.text)
        print(json.dumps([{k: (iso(v) if isinstance(v, datetime) else v) for k, v in s.items()} for s in segs], ensure_ascii=False, indent=1))
    elif a.cmd == "ingest":
        led = Ledger(a.ledger if a.apply else ":memory:")
        tasks = _tasks_for_cli(a.tasks_db) if a.tasks_db else []
        print(json.dumps(ingest(led, a.text, a.channel, a.source_id, tasks=tasks, authenticated_owner=a.owner_authenticated),
                         ensure_ascii=False, indent=1, default=str))
    elif a.cmd == "diagnose":
        print(json.dumps(diagnose(a.tasks_db, a.supervisor_db, a.governor_db), ensure_ascii=False, indent=1))
    elif a.cmd == "plan":
        now = parse_iso(a.now) if a.now else None
        print(json.dumps(plan(Ledger(a.ledger), now), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
