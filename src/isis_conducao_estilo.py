#!/usr/bin/env python3
"""ESTILO POR INTERLOCUTOR no @conducao (Valmont, 21/12/2026).
Aprende, conversa por conversa, como o VALMONT escreve para cada pessoa, usando só mensagens que ele digitou num aparelho dele
(mesma regra de whatsapp-origem.js: fromMe, ID de aparelho [0-9A-F]{20}, sem assinatura da Ísis, não encaminhada). Rascunhos enviados pelo
@conducao NÃO entram na medição (foram redigidos pela IA, mesmo aprovados).

Onde fica:
  - resumo compacto (o que o modelo lê): memória governada, kind=preference, entity="estilo_valmont:<chat_jid>", source="conducao-estilo";
    cada atualização SUPERA a versão anterior (supersedes_id), com histórico e auditoria do próprio isis_memory_intelligence.py;
  - preferências permanentes ditas pelo Valmont: memória governada, kind=preference, mesma entity, source="conducao-estilo-correcao";
  - contadores brutos e cursor (para não reprocessar o histórico): state/isis_conducao/estilo/<chave>.json (cache; se sumir, reconstrói);
  - ajustes pontuais: state/isis_conducao/estilo/ajustes_pontuais.jsonl, valem só na sessão de @conducao em que foram ditos;
    e por no máximo 12 h; o mesmo ajuste pontual repetido em 2 ocasiões (sessões ou dias diferentes) vira preferência permanente (promovido, reversível pelo id).

CLI (JSON na saída):
  isis_conducao_estilo.py perfil --jids J1[,J2] [--nome N]           aprende o que é novo e devolve o perfil + preferências
  isis_conducao_estilo.py corrigir --jids J1[,J2] --texto T [--escopo pontual|permanente] [--nome N]
Não envia nada e não altera o modo @conducao."""
import argparse, json, os, re, sqlite3, subprocess, sys, unicodedata
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

WS = Path("/root/.openclaw/workspace")
TZ = ZoneInfo("America/Sao_Paulo")
WA_DB = Path(os.environ.get("ISIS_ESTILO_WA_DB") or WS / "state/isis_whatsapp_memory/whatsapp-memory.sqlite3")
MI_DB = Path(os.environ.get("ISIS_ESTILO_MI_DB") or WS / "state/memory_intelligence/memory_intelligence.sqlite3")
MI_CLI = os.environ.get("ISIS_ESTILO_MI_CLI") or str(WS / "tools/isis_memory_intelligence.py")
COND_DIR = Path(os.environ.get("ISIS_CONDUCAO_DIR") or WS / "state/isis_conducao")
DIR = COND_DIR / "estilo"
PONTUAIS = DIR / "ajustes_pontuais.jsonl"

ENT = "estilo_valmont:"
SRC_PERFIL = "conducao-estilo"
SRC_PREF = "conducao-estilo-correcao"
JANELA_DIAS = 365          # primeira leitura: no máximo 1 ano e 4000 mensagens dele naquela conversa
MAX_PRIMEIRA = 4000
MIN_NOVAS = 3              # só reescreve o resumo na memória com pelo menos 3 mensagens novas dele
LOTE = 2000                # mensagens por consulta incremental
PONTUAL_HORAS = 12         # ajuste pontual expira no fim da sessão ou em 12 h, o que vier antes

ASSINATURA = re.compile(r"^[\s\u2800]*(?:🟣\s*)?\*{0,2}\s*[íi]sis(?:\s+(?:prado|rodrigues))?\s*:", re.I)
APARELHO = re.compile(r"^[0-9A-F]{20}$", re.I)
EMOJI = re.compile("[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F1E6-\U0001F1FF]")
RISADA = re.compile(r"\b(?:k{3,}|rs(?:rs)+|ha(?:ha)+|hu(?:hu)+|kkk\w*)\b", re.I)
URL = re.compile(r"https?://|www\.", re.I)
ABREV = {"vc": "você", "vcs": "vocês", "pq": "porque", "tb": "também", "tbm": "também", "blz": "beleza", "blza": "beleza", "pra": "para",
         "pro": "para o", "ta": "está", "tá": "está", "q": "que", "msm": "mesmo", "pf": "por favor", "pfv": "por favor", "ne": "não é", "né": "não é",
         "obg": "obrigado", "vlw": "valeu", "td": "tudo", "hj": "hoje", "qdo": "quando", "cmg": "comigo", "mto": "muito", "mt": "muito", "tô": "estou", "to": "estou"}
FORMAIS = {"você", "porque", "também", "para", "obrigado", "obrigada", "está", "estou", "muito", "hoje", "beleza"}
VOCATIVOS = ["filhão", "filhinha", "filhinho", "filha", "filho", "amor", "vida", "mano", "irmão", "irmao", "cara", "parceiro", "parça", "amigo", "amiga",
             "querido", "querida", "mãe", "mae", "pai", "chefe", "brother", "mestre", "meu rei", "linda", "lindo", "princesa", "doutor", "doutora",
             "dr", "dra", "dona", "seu", "sr", "sra", "tio", "tia", "vó", "vô", "mozão", "gata", "bb", "neném"]
PREVOC = r"bom dia|boa tarde|boa noite|oi+|ola|fala|e ai|opa|salve|valeu|obrigad[oa]|ok|blz|blza|beleza|show|tudo bem|ta|to|tranquilo|combinado|perfeito|certo|sim|nao"
NAO_VOC = {"sua", "seu", "minha", "meu", "tua", "teu", "a", "o", "da", "do", "na", "no", "pra", "pro", "para", "com", "de", "e", "essa", "esse", "sem", "nossa", "nosso", "um", "uma"}
SAUDACOES = re.compile(r"^(bom dia|boa tarde|boa noite|oi+|ol[áa]|fala|e a[íi]|opa|salve|eai)\b[\s,!]*([^\s,!.?]+)?", re.I)
FECHOS = {"combinado", "blz", "blza", "beleza", "show", "perfeito", "tranquilo", "certo", "ok", "okay", "obrigado", "obrigada", "valeu", "vlw",
          "pode ser", "sim", "top", "fechado", "boa", "ótimo", "otimo", "massa", "show de bola", "joia", "jóia", "isso", "de nada", "tmj", "amém", "amem"}
STOP = set("a o e é de da do das dos que em um uma para pra com no na nos nas se por mais mas não nao eu me te ele ela você vc isso esse essa este esta "
           "aqui ai aí lá la já ja tá ta tô to vou vai foi ser ter tem só so meu minha seu sua os as ao à pro pq q né ne sim ok também tb tbm muito mt "
           "bem como quando onde qual quem até ate então entao nós nos gente depois hoje amanhã agora fazer faz pode isso dia".split())
GERAL = re.compile(r"\b(sempre|nunca|jamais|daqui pra frente|daqui para frente|de agora em diante|toda vez|todas as vezes|regra|padr[ãa]o|com (?:ele|ela|esse|essa) (?:é|e) assim|"
                   r"eu (?:chamo|trato|falo)|n[ãa]o (?:chamo|trato|uso|falo)|nunca mais|em toda)\b", re.I)


def _agora():
    return datetime.now(TZ)


def _sem_acento(s):
    return "".join(c for c in unicodedata.normalize("NFD", str(s or "").lower()) if unicodedata.category(c) != "Mn")


def _norm_ajuste(s):
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", _sem_acento(s))).strip()


def _chave(jids):
    """Chave estável: telefone real (@s.whatsapp.net) se houver, senão o primeiro jid em ordem."""
    js = sorted({j.strip() for j in jids if j and j.strip()})
    if not js:
        raise ValueError("informe ao menos um chat_jid")
    for j in js:
        if not re.fullmatch(r"[0-9-]+@(?:g\.us|s\.whatsapp\.net|lid)", j):
            raise ValueError(f"chat_jid inválido: {j}")
    reais = [j for j in js if j.endswith("@s.whatsapp.net")]
    return (reais or js)[0], js


def _expandir(js):
    """Junta o alias da mesma pessoa (@lid <-> telefone), pelo remoteJidAlt das mensagens, para a chave e a medição não se dividirem."""
    out = set(js)
    try:
        con = sqlite3.connect(f"file:{WA_DB}?mode=ro", uri=True)
        try:
            for j in js:
                if j.endswith("@lid"):
                    r = con.execute("select json_extract(raw_json,'$.key.remoteJidAlt') from messages where chat_jid=? and "
                                    "json_extract(raw_json,'$.key.remoteJidAlt') like '%@s.whatsapp.net' limit 1", (j,)).fetchone()
                elif j.endswith("@s.whatsapp.net"):
                    r = con.execute("select chat_jid from messages where chat_jid like '%@lid' and raw_json like ? limit 1",
                                    (f'%"remoteJidAlt":"{j}"%',)).fetchone()
                else:
                    r = None
                if r and r[0] and re.fullmatch(r"[0-9]+@(?:s\.whatsapp\.net|lid)", r[0]):
                    out.add(r[0])
        finally:
            con.close()
    except Exception:
        pass
    return _chave(out)


def _arquivo(chave):
    return DIR / (re.sub(r"[^0-9A-Za-z@._-]", "_", chave) + ".json")


# ---------- autoria (espelho de whatsapp-origem.js: aparelho do Valmont) ----------
def escrita_pelo_valmont(r):
    """True só para mensagem de texto digitada num aparelho do Valmont."""
    if r["direction"] != "outbound":
        return False
    txt = (r["content"] or "").strip()
    if not txt or ASSINATURA.search(txt) or re.fullmatch(r"\S*(?:https?://|www\.)\S*", txt):
        return False
    try:
        raw = json.loads(r["raw_json"] or "{}")
    except Exception:
        return False
    key = raw.get("key") or {}
    mid = str(r["message_id"] or key.get("id") or "")
    if key.get("fromMe") is not True or not APARELHO.fullmatch(mid):
        return False
    msg = raw.get("message") or {}
    for v in msg.values():
        if isinstance(v, dict):
            ci = v.get("contextInfo") or {}
            if ci.get("isForwarded") is True or (ci.get("forwardingScore") or 0) > 0:
                return False
    return True


# ---------- medição incremental ----------
def _novo_agregado():
    return {"n": 0, "hist_palavras": {}, "c": Counter(), "abrev": Counter(), "formais": Counter(), "vocativos": Counter(), "saudacoes": Counter(),
            "fechos": Counter(), "palavras": Counter(), "exemplos": [], "cursor": 0, "primeira_em": None, "ultima_em": None}


def _carregar_agregado(chave):
    try:
        d = json.loads(_arquivo(chave).read_text())
        for k in ("c", "abrev", "formais", "vocativos", "saudacoes", "fechos", "palavras"):
            d[k] = Counter(d.get(k) or {})
        return d
    except Exception:
        return None


def _salvar_agregado(chave, ag):
    DIR.mkdir(parents=True, exist_ok=True)
    d = dict(ag)
    d["palavras"] = dict(Counter(ag["palavras"]).most_common(120))
    for k in ("c", "abrev", "formais", "vocativos", "saudacoes", "fechos"):
        d[k] = dict(ag[k])
    tmp = _arquivo(chave).with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False))
    tmp.replace(_arquivo(chave))


def _medir(ag, txt, ts_ms):
    t = txt.strip()
    low = t.lower()
    toks = re.findall(r"[\wÀ-ÿ]+", low)
    w = len(toks)
    ag["n"] += 1
    b = str(min(w, 40))
    ag["hist_palavras"][b] = ag["hist_palavras"].get(b, 0) + 1
    c = ag["c"]
    c["chars"] += len(t)
    c["ponto_final"] += t.endswith(".") and not t.endswith("...")
    c["pergunta"] += "?" in t
    c["exclamacao"] += "!" in t
    c["exclamacao_dupla"] += "!!" in t
    c["reticencias"] += "..." in t
    c["emoji"] += bool(EMOJI.search(t))
    c["risada"] += bool(RISADA.search(low))
    c["quebra_linha"] += "\n" in t
    c["maiuscula_inicial"] += t[:1].isupper()
    c["por_favor"] += bool(re.search(r"\bpor favor\b|\bpf\b|\bpfv\b", low))
    c["obrigado"] += bool(re.search(r"\bobrigad[oa]\b|\bvaleu\b|\bvlw\b|\bobg\b", low))
    for tk in toks:
        if tk in ABREV:
            ag["abrev"][tk] += 1
        if tk in FORMAIS:
            ag["formais"][tk] += 1
        if tk not in STOP and len(tk) > 2 and not tk.isdigit():
            ag["palavras"][tk] += 1
    # vocativo = termo de tratamento no COMEÇO (depois de saudação/confirmação) ou no FIM da mensagem; "seu/dona/dr..." só com nome próprio
    sl = "".join(ch for ch in unicodedata.normalize("NFD", t) if unicodedata.category(ch) != "Mn")  # sem acento, mantendo a caixa
    vistos = set()
    for v in VOCATIVOS:
        if _sem_acento(v) in vistos:  # "mãe"/"mae", "irmão"/"irmao": conta uma vez
            continue
        vv = re.escape(_sem_acento(v))
        titulo = _sem_acento(v) in ("seu", "dona", "dr", "dra", "sr", "sra")
        alvo = vv + (r"\.?\s+([A-Z][a-z]{2,})" if titulo else "")
        pos = re.search(r"^(?:(?:" + PREVOC + r")[\s,!.]+)?" + alvo + r"(?=[\s,!?.]|$)", sl, re.I)
        if not pos:
            pos = re.search(r"(?:^|[\s,])" + alvo + r"[\s!?.]*$", sl, re.I)
            antes = re.findall(r"\w+", sl[:pos.start()].lower()) if pos else []
            if pos and antes and antes[-1] in NAO_VOC and not sl[:pos.start() + 1].rstrip().endswith(","):
                pos = None  # "fala com sua mãe", "liga pro pai": é citação, não tratamento
        if not pos:
            continue
        if titulo:
            if not pos.group(1)[:1].isupper():
                continue
            nome_t = next((w for w in re.findall(r"[\wÀ-ÿ]+", t) if _sem_acento(w) == pos.group(1).lower()), pos.group(1))  # com acento, como ele escreveu
            v = f"{v} {nome_t}"
        vistos.add(_sem_acento(v.split()[0]))
        ag["vocativos"][v] += 1
    m = SAUDACOES.match(t)
    if m:
        forma = m.group(1).strip().capitalize()
        seg = (m.group(2) or "").strip()
        if seg and seg[:1].isupper():
            forma += " + nome"
        elif seg and _sem_acento(seg) in {_sem_acento(x) for x in VOCATIVOS}:
            forma += " " + seg.lower()
        ag["saudacoes"][forma] += 1
    fe = re.sub(r"[!.?\s]+$", "", low).strip()
    if fe in FECHOS:
        ag["fechos"][t.rstrip(".").strip()] += 1
    if 2 <= len(t) <= 90 and not re.search(r"\d{3,}|@|https?://|pix|cpf|senha|r\$", low):
        ag["exemplos"] = (ag["exemplos"] + [t.replace("\n", " / ")])[-8:]
    quando = datetime.fromtimestamp(ts_ms / 1000, TZ).date().isoformat()
    ag["primeira_em"] = ag["primeira_em"] or quando
    ag["ultima_em"] = quando


def _mediana_p90(hist):
    tot = sum(hist.values())
    if not tot:
        return 0, 0
    acc, med, p90 = 0, None, None
    for k in sorted(hist, key=int):
        acc += hist[k]
        if med is None and acc >= tot / 2:
            med = int(k)
        if p90 is None and acc >= tot * 0.9:
            p90 = int(k)
    return med, p90


def aprender(jids):
    """Lê só o que é novo (id > cursor) e atualiza o agregado. Devolve (chave, agregado, novas, ignoradas_conducao)."""
    chave, js = _expandir(_chave(jids)[1])
    ag = _carregar_agregado(chave)
    primeira = ag is None
    if primeira:
        ag = _novo_agregado()
    novas = ign = 0
    con = sqlite3.connect(f"file:{WA_DB}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        ph = ",".join("?" * len(js))
        if primeira:
            desde = int((_agora() - timedelta(days=JANELA_DIAS)).timestamp() * 1000)
            rows = con.execute(f"select id,ts_ms,direction,message_id,content,raw_json from messages where chat_jid in ({ph}) and direction='outbound' "
                               f"and ts_ms>? order by id desc limit ?", (*js, desde, MAX_PRIMEIRA * 3)).fetchall()[::-1]
        else:
            rows = con.execute(f"select id,ts_ms,direction,message_id,content,raw_json from messages where chat_jid in ({ph}) and direction='outbound' "
                               f"and id>? order by id asc limit ?", (*js, int(ag["cursor"]), LOTE)).fetchall()
        mx = con.execute(f"select max(id) from messages where chat_jid in ({ph})", js).fetchone()[0] or 0
    finally:
        con.close()
    for r in rows:
        if escrita_pelo_valmont(r):
            _medir(ag, r["content"], r["ts_ms"])
            novas += 1
        elif r["direction"] == "outbound" and str(r["message_id"] or "").upper().startswith("3EB0"):
            ign += 1
        ag["cursor"] = max(int(ag["cursor"]), int(r["id"]))
    if not rows or (rows and len(rows) < LOTE):
        ag["cursor"] = max(int(ag["cursor"]), int(mx))
    ag["jids"] = js
    _salvar_agregado(chave, ag)
    return chave, ag, novas, ign, primeira


# ---------- resumo compacto ----------
def _pct(x, n):
    return round(100 * x / n) if n else 0


def _tom(ag):
    n = ag["n"] or 1
    c = ag["c"]
    intimo = sum(ag["vocativos"][v] for v in ag["vocativos"] if v.split()[0] in {"filho", "filhão", "filha", "filhinha", "filhinho", "amor", "vida", "mozão", "neném", "bb", "mãe", "pai"})
    proximo = c["risada"] + sum(ag["vocativos"][v] for v in ag["vocativos"] if v in {"mano", "irmão", "cara", "parceiro", "brother", "amigo", "parça"})
    cortesia = c["por_favor"] + sum(ag["vocativos"][v] for v in ag["vocativos"] if v.split()[0] in {"dona", "seu", "dr", "dra", "doutor", "doutora", "sr", "sra"})
    if intimo / n >= 0.03:
        return "familiar/afetivo"
    if proximo / n >= 0.05:
        return "próximo e informal"
    if cortesia / n >= 0.05:
        return "cordial e respeitoso (cortesia explícita)"
    return "objetivo e direto"


def resumo(ag, nome=None):
    n = ag["n"]
    if not n:
        return "Sem mensagens digitadas pelo Valmont nesta conversa: use o perfil geral (subagents/conducao-estilo.md)."
    c = ag["c"]
    med, p90 = _mediana_p90(ag["hist_palavras"])
    partes = [f"Como o Valmont escreve para {nome or 'esta pessoa'} ({n} mensagens dele, {ag['primeira_em']} a {ag['ultima_em']}; "
              f"confiança {'baixa' if n < 20 else 'média' if n < 80 else 'alta'}). Tom: {_tom(ag)}."]
    partes.append(f"Tamanho: mediana {med} palavras, 90% até {p90}; quebra de linha {_pct(c['quebra_linha'], n)}%.")
    partes.append(f"Pontuação: ponto final {_pct(c['ponto_final'], n)}%, '?' {_pct(c['pergunta'], n)}%, '!' {_pct(c['exclamacao'], n)}%"
                  f"{' (às vezes !!)' if c['exclamacao_dupla'] >= 2 else ''}, reticências {_pct(c['reticencias'], n)}%, maiúscula inicial {_pct(c['maiuscula_inicial'], n)}%.")
    partes.append(f"Emoji {_pct(c['emoji'], n)}%; risada {_pct(c['risada'], n)}%; 'por favor/pf' {_pct(c['por_favor'], n)}%; agradece {_pct(c['obrigado'], n)}%.")
    ab = [f"{k} {v}x" for k, v in ag["abrev"].most_common(6) if v >= 2]
    fo = [f"{k} {v}x" for k, v in ag["formais"].most_common(4) if v >= 2]
    if ab or fo:
        partes.append("Abreviações: " + (", ".join(ab) or "quase nenhuma") + (f" (formas cheias: {', '.join(fo)})" if fo else "") + ".")
    vo = [f"'{k}' {v}x" for k, v in ag["vocativos"].most_common(5) if v >= 2]
    if vo:
        partes.append("Trata por: " + ", ".join(vo) + ".")
    sa = [k for k, v in ag["saudacoes"].most_common(3) if v >= 2]
    if sa:
        partes.append("Saudação: " + " / ".join(sa) + ".")
    fe = [k for k, v in ag["fechos"].most_common(5) if v >= 2]
    if fe:
        partes.append("Fecha/confirma com: " + ", ".join(fe) + ".")
    pa = [k for k, v in ag["palavras"].most_common(10) if v >= 3]
    if pa:
        partes.append("Vocabulário frequente: " + ", ".join(pa) + ".")
    if ag["exemplos"]:
        partes.append("Exemplos dele: " + " | ".join(ag["exemplos"][-5:]))
    return " ".join(partes)[:1800]


# ---------- memória governada ----------
def _mi_ro():
    con = sqlite3.connect(f"file:{MI_DB}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def _registros(js, source):
    con = _mi_ro()
    try:
        ph = ",".join("?" * len(js))
        return [dict(r) for r in con.execute(f"select id,text,kind,entity,source,created_at,evidence_json from memory_records where status='active' and source=? "
                                             f"and entity in ({ph}) order by created_at asc", (source, *[ENT + j for j in js])).fetchall()]
    finally:
        con.close()


def _mi_record(kind, entity, texto, source, evidencias=(), supersedes=None, importance=0.6, confidence=0.7):
    args = [sys.executable, MI_CLI, "record", "--kind", kind, "--entity", entity, "--text", texto, "--source", source, "--confirmed",
            "--importance", str(importance), "--confidence", str(confidence)]
    for e in evidencias:
        args += ["--evidence", e]
    if supersedes:
        args += ["--supersedes-id", supersedes]
    p = subprocess.run(args, capture_output=True, text=True, timeout=60)
    try:
        out = json.loads(p.stdout)
    except Exception:
        out = None
    if p.returncode != 0 or not out or not out.get("ok"):
        raise RuntimeError("persistência não confirmada: " + (p.stderr or p.stdout)[-300:])
    return out["record"]["id"]


def _sessao():
    try:
        return json.loads((COND_DIR / "ativo.json").read_text()).get("desde")
    except Exception:
        return None


def _pontuais(chave, sessao):
    """Ajuste pontual vale na mesma sessão de @conducao e por no máximo PONTUAL_HORAS (o modo pode ficar ligado por dias)."""
    out = []
    corte = _agora() - timedelta(hours=PONTUAL_HORAS)
    try:
        for ln in PONTUAIS.read_text().splitlines():
            e = json.loads(ln)
            if (e.get("chave") == chave and e.get("sessao") == sessao and not e.get("promovido")
                    and datetime.fromisoformat(e["em"]) > corte):
                out.append(e)
    except Exception:
        pass
    return out


def perfil(jids, nome=None):
    chave, ag, novas, ign, primeira = aprender(jids)
    js = ag["jids"]
    atual = _registros(js, SRC_PERFIL)
    ultimo = atual[-1] if atual else None
    gravado = False
    erro = None
    texto = resumo(ag, nome)
    n_salvo = 0
    try:
        n_salvo = next(int(e[2:]) for e in json.loads((ultimo or {}).get("evidence_json") or "[]") if str(e).startswith("n:"))
    except Exception:
        pass
    # regrava só com >= MIN_NOVAS mensagens dele desde a última versão gravada (ou se ainda não existe)
    precisa = ag["n"] > 0 and (ultimo is None or ag["n"] - n_salvo >= MIN_NOVAS)
    if precisa:
        try:
            conf = 0.5 if ag["n"] < 20 else 0.7 if ag["n"] < 80 else 0.85
            rid = _mi_record("preference", ENT + chave, texto, SRC_PERFIL, [f"cursor:{ag['cursor']}", f"n:{ag['n']}", "jids:" + ",".join(js)],
                             supersedes=ultimo["id"] if ultimo else None, confidence=conf)
            ultimo = {"id": rid, "text": texto}
            gravado = True
        except Exception as e:
            erro = str(e)
    prefs = _registros(js, SRC_PREF)
    pont = _pontuais(chave, _sessao())
    return {"ok": erro is None, "chave": chave, "chat_ids": js, "mensagens_do_valmont_medidas": ag["n"], "novas_nesta_leitura": novas,
            "primeira_leitura": primeira, "memoria_atualizada": gravado, "memoria_id": (ultimo or {}).get("id"),
            "perfil": texto,
            "preferencias_permanentes": [{"id": p["id"], "texto": p["text"]} for p in prefs],
            "ajustes_desta_sessao": [e["texto"] for e in pont],
            **({"erro": erro} if erro else {}),
            "como_usar": "Prioridade: ajustes desta sessão > preferências permanentes > perfil medido > perfil geral. O perfil decide só o COMO escrever; "
                         "o QUE comunicar continua sendo análise da Ísis (riscos e sugestões ao Valmont fora do rascunho)."}


def corrigir(jids, texto, escopo=None, nome=None):
    chave, js = _expandir(_chave(jids)[1])
    texto = re.sub(r"\s+", " ", str(texto or "")).strip()
    if len(texto) < 3:
        raise ValueError("texto da correção vazio")
    inferido = escopo is None
    escopo = escopo or ("permanente" if GERAL.search(texto) else "pontual")
    if escopo not in ("pontual", "permanente"):
        raise ValueError("escopo deve ser pontual ou permanente")
    rotulo = f"Com {nome}: " if nome and not texto.lower().startswith("com ") else ""
    n = _norm_ajuste(texto)
    for p in _registros(js, SRC_PREF):  # já é preferência permanente: não duplica (vale para pontual repetido depois da promoção)
        if _norm_ajuste(p["text"]).endswith(n):
            return {"ok": True, "escopo": "permanente", "inferido": inferido, "ja_existia": True, "id": p["id"], "chave": chave}
    if escopo == "permanente":
        rid = _mi_record("preference", ENT + chave, rotulo + texto, SRC_PREF, ["dito pelo Valmont no @conducao", "jids:" + ",".join(js)],
                         importance=0.8, confidence=0.95)
        return {"ok": True, "escopo": "permanente", "inferido": inferido, "id": rid, "chave": chave, "memoria_atualizada": True}
    sessao = _sessao()
    anteriores = []
    try:
        for ln in PONTUAIS.read_text().splitlines():
            e = json.loads(ln)
            if e.get("chave") == chave and e.get("norm") == n and not e.get("promovido"):
                anteriores.append(e)
    except Exception:
        pass
    DIR.mkdir(parents=True, exist_ok=True)
    reg = {"em": _agora().isoformat(timespec="seconds"), "chave": chave, "sessao": sessao, "texto": texto, "norm": n}
    # ocasião = sessão + dia: o modo pode ficar ligado por dias, então o mesmo ajuste em dias diferentes também conta como repetição
    ocasioes = {(e.get("sessao"), str(e.get("em", ""))[:10]) for e in anteriores} | {(sessao, reg["em"][:10])}
    promovido = None
    if len(ocasioes) >= 2:
        promovido = _mi_record("preference", ENT + chave, rotulo + texto, SRC_PREF,
                               ["promovido: mesmo ajuste pontual em 2 ocasiões do @conducao", "jids:" + ",".join(js)], importance=0.7, confidence=0.8)
        reg["promovido"] = promovido
    with PONTUAIS.open("a") as f:
        f.write(json.dumps(reg, ensure_ascii=False) + "\n")
    return {"ok": True, "escopo": "permanente" if promovido else "pontual", "inferido": inferido, "chave": chave,
            **({"promovido_id": promovido, "motivo": "ajuste repetido em 2 ocasiões (sessões ou dias): virou preferência permanente (reversível pelo id)"} if promovido else
               {"vale_ate": "o fim desta sessão de @conducao (@fim)"})}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("perfil"); p.add_argument("--jids", required=True); p.add_argument("--nome")
    p = sub.add_parser("corrigir"); p.add_argument("--jids", required=True); p.add_argument("--texto", required=True)
    p.add_argument("--escopo", choices=["pontual", "permanente"]); p.add_argument("--nome")
    a = ap.parse_args()
    try:
        js = [j for j in a.jids.split(",") if j.strip()]
        r = perfil(js, a.nome) if a.cmd == "perfil" else corrigir(js, a.texto, a.escopo, a.nome)
        print(json.dumps(r, ensure_ascii=False))
        sys.exit(0 if r.get("ok") else 2)
    except Exception as e:
        print(json.dumps({"ok": False, "erro": str(e)[:400]}, ensure_ascii=False))
        sys.exit(2)
