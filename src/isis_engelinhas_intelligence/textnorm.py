"""Normalização determinística: acentos, mojibake, valores monetários em
unidade mínima inteira (centavos), datas, CNPJ com dígito verificador,
redação de segredos e mascaramento de dados bancários.

Regra de ouro: nunca inventar valor ausente. Funções devolvem None quando o
texto não sustenta a leitura.
"""
import re
import unicodedata
from datetime import date, datetime, timezone, timedelta
from decimal import Decimal, InvalidOperation

RULES_VERSION = "tn-1.1.0"


def strip_accents(s):
    return "".join(ch for ch in unicodedata.normalize("NFKD", s or "") if not unicodedata.combining(ch))


def norm(s):
    """minúsculas, sem acento, espaços colapsados (para comparação)."""
    s = strip_accents(s or "").lower()
    s = s.replace(" ", " ").replace("：", ":").replace("，", ",")
    return re.sub(r"\s+", " ", s).strip()


_MOJI = re.compile(r"(Ã[\u0080-¿§£¡¢¤¥¦¨©ª«¬®¯°±²³´µ¶·¸¹º»¼½¾¿]|Â[\s °ºª]|Ã©|Ã³|Ãº|Ã¡|Ã­)")


def fix_mojibake(s):
    """Repara UTF-8 decodificado como Latin-1 (ex.: 'InstituiÃ§Ã£o'). Só aplica se
    a reversão reduzir os marcadores; senão devolve o original."""
    if not s or not _MOJI.search(s):
        return s
    out = []
    for line in s.split("\n"):
        if _MOJI.search(line):
            line = re.sub("Â(?=[\\s ]|$)", "", line)  # 'Â ' = NBSP mal decodificado
            try:
                cand = line.encode("latin-1", errors="strict").decode("utf-8", errors="strict")
                line = cand
            except (UnicodeEncodeError, UnicodeDecodeError):
                try:
                    cand = line.encode("cp1252", errors="strict").decode("utf-8", errors="strict")
                    line = cand
                except (UnicodeEncodeError, UnicodeDecodeError):
                    pass
        out.append(line.replace(" ", " "))
    return "\n".join(out)


# --------------------------------------------------------------- dinheiro
_NUM = r"-?\d{1,3}(?:[.\s]\d{3})+(?:,\d{1,2})?|-?\d+,\d{1,2}|-?\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|-?\d+\.\d{1,2}|-?\d+"


def parse_amount(txt, hint=None):
    """Converte '1.234,56' / '1,234.56' / '7868.7' / '11241' em centavos (int).
    hint='br' força vírgula decimal. Devolve (minor:int, formato:str) ou (None, motivo)."""
    if txt is None:
        return None, "vazio"
    t = txt.strip().replace(" ", " ").replace(" ", "")
    t = t.rstrip(".,")
    neg = t.startswith("-") or t.startswith("(")
    t = t.strip("-()")
    if not re.fullmatch(r"[\d.,]+", t or "x"):
        return None, "nao_numerico"
    fmt = None
    if "," in t and "." in t:
        if t.rfind(",") > t.rfind("."):  # 1.234,56
            ip, dp = t.rsplit(",", 1)
            ip = ip.replace(".", "")
            fmt = "br"
        else:  # 1,234.56
            ip, dp = t.rsplit(".", 1)
            ip = ip.replace(",", "")
            fmt = "intl"
    elif "," in t:
        ip, dp = t.rsplit(",", 1)
        if len(dp) in (1, 2):
            ip = ip.replace(",", "")
            fmt = "br"
        elif len(dp) == 3 and hint == "intl":  # 1,234 só com contexto internacional explícito
            ip, dp = t.replace(",", ""), ""
            fmt = "intl_milhar"
        else:  # '5,226' em texto brasileiro: decimal de 3 casas ou milhar? não decidir
            return None, "virgula_ambigua"
    elif "." in t:
        parts = t.split(".")
        if all(len(p) == 3 for p in parts[1:]) and len(parts) > 1 and (hint == "br" or len(parts) > 2 or len(parts[-1]) == 3):
            ip, dp = t.replace(".", ""), ""  # 1.400 / 1.234.567 (milhar BR)
            fmt = "br_milhar"
        elif len(parts) == 2 and len(parts[1]) in (1, 2):
            ip, dp = parts
            fmt = "intl"
        else:
            return None, "ponto_ambiguo"
    else:
        ip, dp = t, ""
        fmt = "inteiro"
    if not ip.isdigit() or (dp and not dp.isdigit()):
        return None, "formato_invalido"
    try:
        v = Decimal(ip + "." + (dp or "0")).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None, "decimal_invalido"
    minor = int(v * 100)
    return (-minor if neg else minor), fmt


def fmt_brl(minor, currency="BRL"):
    if minor is None:
        return "n/d"
    sym = {"BRL": "R$", "USD": "US$", "EUR": "€"}.get(currency, currency)
    neg = minor < 0
    minor = abs(minor)
    s = f"{minor // 100:,}".replace(",", ".") + "," + f"{minor % 100:02d}"
    return f"{'-' if neg else ''}{sym} {s}"


# --------------------------------------------------------------- datas
_DATE_FULL = re.compile(r"(?<!\d)(\d{1,2})[/.-](\d{1,2})[/.-](\d{4}|\d{2})(?!\d)")
_DATE_ISO = re.compile(r"(?<!\d)(\d{4})[-/](\d{2})[-/](\d{2})(?!\d)")
_DATE_SHORT = re.compile(r"(?<![\d/])(\d{1,2})/(\d{1,2})(?![\d/])")


def _valid(y, m, d):
    try:
        return date(y, m, d)
    except ValueError:
        return None


def find_dates(text, ref_dt=None):
    """Datas explícitas. Datas sem ano (dd/mm) recebem ano inferido do contexto
    da mensagem e são marcadas inferred=True (nunca tratadas como certas)."""
    out = []
    taken = []
    for m in _DATE_ISO.finditer(text):
        d = _valid(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if d:
            out.append({"date": d, "span": m.span(), "raw": m.group(0), "inferred": False})
            taken.append(m.span())
    for m in _DATE_FULL.finditer(text):
        if any(a <= m.start() < b for a, b in taken):
            continue
        y = int(m.group(3))
        y = y + 2000 if y < 100 else y
        d = _valid(y, int(m.group(2)), int(m.group(1)))
        if d and 2000 <= d.year <= 2100:
            out.append({"date": d, "span": m.span(), "raw": m.group(0), "inferred": False})
            taken.append(m.span())
    if ref_dt is not None:
        for m in _DATE_SHORT.finditer(text):
            if any(a <= m.start() < b for a, b in taken):
                continue
            dd, mm = int(m.group(1)), int(m.group(2))
            if not (1 <= dd <= 31 and 1 <= mm <= 12):
                continue
            best = None
            for y in (ref_dt.year - 1, ref_dt.year, ref_dt.year + 1):
                cand = _valid(y, mm, dd)
                if cand and (best is None or abs((cand - ref_dt.date()).days) < abs((best - ref_dt.date()).days)):
                    best = cand
            if best and abs((best - ref_dt.date()).days) <= 200:
                out.append({"date": best, "span": m.span(), "raw": m.group(0), "inferred": True})
    return sorted(out, key=lambda x: x["span"])


def utc_iso_from_ms(ms):
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def to_local(iso_utc):
    """ISO UTC -> datetime America/Sao_Paulo (sem DST desde 2019: UTC-3)."""
    try:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo("America/Sao_Paulo")
    except Exception:  # pragma: no cover
        tz = timezone(timedelta(hours=-3))
    dt = datetime.strptime(iso_utc[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    return dt.astimezone(tz)


def fmt_local(iso_utc):
    return to_local(iso_utc).strftime("%d/%m/%Y %H:%M") if iso_utc else "n/d"


def parse_iso_any(s):
    """Aceita '2026-12-11', '11/12/2026', '2026-12-11T10:00:00Z' -> ISO UTC (data local 23:59:59 -03)."""
    s = s.strip()
    m = re.fullmatch(r"(\d{2})/(\d{2})/(\d{4})", s)
    if m:
        s = f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        dt = datetime.strptime(s + " 23:59:59", "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone(timedelta(hours=-3)))
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?Z?", s):
        s2 = s.rstrip("Z")
        if len(s2) == 16:
            s2 += ":00"
        return s2 + "Z"
    raise ValueError("data inválida: " + s)


# --------------------------------------------------------------- CNPJ
def cnpj_digits(s):
    d = re.sub(r"\D", "", s or "")
    return d if len(d) == 14 else None


def cnpj_valid(d):
    if not d or len(d) != 14 or d == d[0] * 14:
        return False
    def dv(base, pesos):
        s = sum(int(a) * b for a, b in zip(base, pesos))
        r = s % 11
        return "0" if r < 2 else str(11 - r)
    d1 = dv(d[:12], [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2])
    d2 = dv(d[:12] + d1, [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2])
    return d[12:] == d1 + d2


_CNPJ_RE = re.compile(r"(?<!\d)\d{2}[.\s]?\d{3}[.\s]?\d{3}[./\s]?\d{4}[-.\s]?\d{2}(?!\d)")


def find_cnpjs(text):
    out = []
    for m in _CNPJ_RE.finditer(text or ""):
        d = cnpj_digits(m.group(0))
        if d:
            out.append({"cnpj": d, "valid": cnpj_valid(d), "span": m.span(), "raw": m.group(0)})
    return out


def fmt_cnpj(d):
    return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}" if d and len(d) == 14 else d


# --------------------------------------------------------------- segredos e máscaras
_SECRET_PATTERNS = [
    re.compile(r"(?i)\b(senha|password|pwd|passcode|token|api[_ -]?key|chave de acesso)\b\s*[:=]\s*\S+"),
    re.compile(r"(?i)\b(senha|password)\b\s+(?=\S*\d)\S{6,}"),
    re.compile(r"(?i)\b(usu[aá]rio|login|user)\s*[:=]\s*\S+"),
    re.compile(r"(?i)\b(alterei|troquei|mudei)\b[^\n]{0,40}\bpra\s+\S*[\d!@#$%*]\S*"),
    re.compile(r"(?i)\bcvv\b\s*[:=]?\s*\d{3,4}"),
]


def redact_secrets(text):
    """Substitui credenciais por [SEGREDO REDIGIDO]. Devolve (texto, houve_redacao)."""
    if not text:
        return text, False
    hit = False
    for p in _SECRET_PATTERNS:
        new = p.sub(lambda m: m.group(0).split()[0] + " [SEGREDO REDIGIDO]", text)
        if new != text:
            hit = True
            text = new
    return text, hit


def mask_account(s):
    """Mascara número de conta/agência/chave: mantém só os 2 últimos dígitos."""
    d = re.sub(r"\D", "", s or "")
    if len(d) <= 2:
        return "**"
    return "*" * min(len(d) - 2, 6) + d[-2:]


_ACCOUNT_LINE = re.compile(r"(?i)\b(conta(?:\s+(?:corrente|destino|origem|de origem|de destino|favorecid[oa]))?|n[uú]mero da conta|c/c|"
                           r"ag[eê]ncia(?:\s+(?:origem|destino))?|account number|beneficiary account number|iban|swift account|"
                           r"cooperativa(?:/ag[eê]ncia)?|chave pix|pix)\s*[:：]?\s*([0-9][0-9.\-/ ]{2,}[0-9xX])")
_CPF = re.compile(r"(?<!\d)(\d{3})\.?(\d{3})\.?(\d{3})-?(\d{2})(?!\d)")


def mask_bank_data(text):
    """Para SAÍDAS: mascara contas/agências/chaves numéricas em texto livre."""
    if not text:
        return text
    text = _ACCOUNT_LINE.sub(lambda m: m.group(1) + ": " + mask_account(m.group(2)), text)
    return _CPF.sub(lambda m: "***.***.***-" + m.group(4) if "." in m.group(0) or "-" in m.group(0) else m.group(0), text)


STOP = set("""a o os as de do da dos das e em no na nos nas um uma uns umas para pra pro por com sem que se
ao aos à às é ser foi sao são esta está isso este esse essa aqui la lá ja já mais menos muito pouco
the of and to for in on at by is are be this that with from please pay""".split())


def keywords(text, minlen=4):
    toks = re.findall(r"[a-z0-9]+", norm(text))
    return {t for t in toks if len(t) >= minlen and t not in STOP and not t.isdigit()}
