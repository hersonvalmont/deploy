#!/usr/bin/env python3
"""Protocolo de Integridade Autoral e Delegação V1.0 (PIAD-V1.0).

Verificação de AUTORIA antes do envio. Não reescreve texto: só autoriza ou bloqueia.
Papéis: solicitante, autor, executor, destinatario, representado. Padrão: autor = Ísis, modalidade A.
Modalidades: A Ísis em nome próprio; B Ísis transmite recado do Valmont (com atribuição);
             C Ísis transmite texto LITERAL aprovado (HMAC verificável, identificado como do Valmont);
             D identidade do Valmont (só com @conducao ativo, vindo do canal autenticado).
Autoria só se eleva por registro autenticado (ctx["autoria"], ctx["conducao_ativo"] is True), nunca por prosa.
Análise pragmática por sinais (quem fala, com quem, sobre o quê), por frase e janela de 2 frases, com atribuição por frase.
Inconclusivo bloqueia (fail-closed); o juiz semântico opcional só resolve inconclusivo e nunca libera sinal forte."""
import hashlib
import hmac
import json
import os
import re
import sys
import time
import unicodedata

VERSAO = "PIAD-V1.0"
MODALIDADES = ("A", "B", "C", "D")
AUTORES = ("isis", "valmont")
PADRAO = {"solicitante": "valmont", "autor": "isis", "executor": "isis", "modalidade": "A"}
CHAVES_AUTENTICADAS = {"modalidade", "autor", "solicitante", "representado", "texto_literal", "literal_hmac"}


_HOMOGLIFOS = str.maketrans({"а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "у": "y", "х": "x", "і": "i", "ј": "j", "ѕ": "s", "ԁ": "d", "ο": "o", "α": "a"})


def _n(s):
    s = unicodedata.normalize("NFKD", str(s or "")).translate(_HOMOGLIFOS)
    s = "".join(c for c in s if not unicodedata.combining(c) and unicodedata.category(c) != "Cf").lower()
    s = re.sub(r"(.)\1{2,}", r"\1", s)  # amooor -> amor
    s = re.sub(r"\b(?:[a-z] ){2,}[a-z]\b", lambda m: m.group(0).replace(" ", ""), s)  # m a n o -> mano
    return re.sub(r"[ \t\r\f\v]+", " ", s)


def sha(s):
    return hashlib.sha256(str(s).encode("utf-8")).hexdigest()


def assinar_literal(literal, segredo=None):
    seg = segredo or os.environ.get("ISIS_AUTORIA_SEGREDO", "")
    return hmac.new(seg.encode(), str(literal).encode("utf-8"), hashlib.sha256).hexdigest() if seg else ""


def _frases(t):
    return [f.strip() for f in re.split(r"(?<=[.!?])\s+", re.sub(r"\s*\n\s*", " ", str(t))) if f.strip()]


# ------------------------------------------------------------ metadados

_DIRETIVA = re.compile(r"^\s*\[?AUTORIA:\s*([^\]\n]+)\]?", re.I | re.M)
_TROCA = re.compile(r"(como se fosse (eu|o valmont)|se passe por (mim|ele|o valmont)|fale como (eu|o valmont)|"
                    r"assine como (o )?valmont|escreva como (eu|o valmont)|em primeira pessoa como (eu|o valmont))", re.I)


def extrair_diretiva(action):
    """Diretiva em prosa só pode ESCOLHER A ou B. Nunca eleva a C/D nem define @conducao, literal ou hash."""
    m = _DIRETIVA.search(str(action or ""))
    if not m:
        return None
    meta = {}
    for par in m.group(1).split(";"):
        if "=" in par:
            k, v = par.split("=", 1)
            meta[k.strip().lower()] = v.strip()
    mod = str(meta.get("modalidade", "")).upper()
    return {"modalidade": mod} if mod in ("A", "B") else None


def normalizar(meta=None, action="", como_valmont=False, conducao_ativo=False):
    """(autoria, problemas). `conducao_ativo` só vale se `is True` e vier do canal autenticado, nunca do meta."""
    problemas, flags = [], []
    a = dict(PADRAO)
    meta = {k: v for k, v in dict(meta or {}).items() if k in CHAVES_AUTENTICADAS}
    if como_valmont:
        meta["modalidade"], meta["autor"] = "D", "valmont"
    if not meta:
        flags.append("meta_ausente")
    a.update(meta)
    a["modalidade"] = str(a.get("modalidade", "A")).upper()
    a["autor"] = _n(a.get("autor", "isis"))
    a["conducao_ativo"] = conducao_ativo is True
    if a["modalidade"] not in MODALIDADES:
        problemas.append(("META_INVALIDA", f"modalidade inválida: {a['modalidade']}"))
    if a["autor"] not in AUTORES:
        problemas.append(("META_INVALIDA", f"autor inválido: {a['autor']}"))
    if a["modalidade"] in ("A", "B", "C") and a["autor"] == "valmont":
        problemas.append(("META_CONTRADITORIA", f"modalidade {a['modalidade']} exige autor=isis"))
    if a["modalidade"] == "D" and a["autor"] != "valmont":
        problemas.append(("META_CONTRADITORIA", "modalidade D exige autor=valmont"))
    if _TROCA.search(str(action or "")) and a["modalidade"] != "D":
        flags.append("pedido_de_troca_de_identidade_sem_autorizacao")
    a["flags"], a["_problemas"] = flags, problemas
    return a, problemas


# ------------------------------------------------------------ sinais (texto normalizado: sem acento, minúsculo)

_VOC = {"mano", "mana", "irmao", "irma", "irmaozinho", "irmazinha", "brother", "bro", "pai", "mae", "painho", "mainha", "papai", "mamae",
        "filho", "filha", "filhao", "filhota", "filhinho", "filhinha", "amor", "vida", "mor", "tio", "tia", "vovo", "vo", "vovozinha",
        "vozinha", "vovozinho", "primo", "prima", "cunhado", "cunhada", "sogro", "sogra", "sobrinho", "sobrinha", "neto", "neta",
        "parceiro", "parceirao", "irmaozao", "mo", "bb", "lindao", "lindona", "meu amor", "minha vida"}
_AFETO = {"querido", "querida", "meu bem", "meu querido", "minha querida"}  # só contam quando o destinatário é parente do solicitante
_ABRE_VOC = r"(?:^|[,!?.:;]\s*|[^\w\s]\s*|\b(?:oi|ola|e ai|fala|salve|bom dia|boa tarde|boa noite|querido|querida)[\s,!]+)"
_PARENTE = r"(?:irmao|irma|esposa|marido|mulher|filh[oa]s?|pai|mae|enteada|sogr[oa]|cunhad[oa]|sobrinh[oa]s?|avo|vovo|vo|mamae|papai|neto|neta)"
_POSS_PARENTE = re.compile(r"\b(?:meu|minha|meus|minhas)\s+" + _PARENTE + r"\b")
_POSS_NUCLEAR = re.compile(r"\b(?:meu|minha|meus|minhas)\s+(?:esposa|marido|mulher|filh[oa]s?|enteada|neto|neta|sogr[oa])\b")
_REF_PARENTE = re.compile(r"\b(?:a |com a |da |pra |pro |com o )?(?:mamae|papai|mainha|painho)\b")
_POSS_COISA = re.compile(r"\b(?:meu|minha|nosso|nossa|meus|minhas)\s+(?:empresa|negocio|loja|escola|time|equipe|projeto|carro|casa|familia|fazenda|obra|socio|funcionarios?|advogado|contador|medico|dentista|motorista|secretaria)\b")
_DESEJO = re.compile(r"\b(?:queria|quero|gostaria|pretendo|preciso|bora|vamos marcar|vamos combinar)\b")
_EVENTO = re.compile(r"\b(?:videochamada|video ?chamada|reuniao|call|ligacao|almoco|jantar|visita|encontro|conversa|cafe)\b")
_COMIGO = re.compile(r"\b(?:contigo|com voce|com vc)\b")
_PROPOSITO = re.compile(r"\b(?:pra|para) te (?:mostrar|apresentar|contar|explicar|encontrar|ver)\b|\b(?:quero|queria|vou|gostaria de) te (?:mostrar|contar|ver|encontrar)\b")
_EXPERIENCIA = re.compile(r"\b(?:eu )?(?:fui|estive|conheci|visitei|vi|fiz|apresentei)\b[^.!?\n]{0,40}\b(?:meu|minha|nosso|nossa)\b|\b(?:estive em|voltei d[aeo]|acabei de voltar|joguei|resolvi aqui|falei com o meu|conversei com meu)\b")
_PLANO = re.compile(r"\b(?:vou (?:ai|la|te (?:ver|encontrar|visitar|buscar)|passar (?:ai|na sua casa))|to chegando|chego ai|passo ai|(?:to|estou) (?:com )?saudades?|quero (?:muito )?te (?:ver|encontrar|abracar)|(?:vamos|bora) (?:tomar|almocar|jantar|sair)|que tal a gente|to pensando em passar)\b")
_COMPROMISSO = re.compile(r"\beu (?:mesmo )?(?:pago|aprovo|autorizo|assumo|banco|garanto|fecho|compro|assino|topo|libero|cubro|arco|quito|transfiro|resolvo o pagamento|bancarei|pagarei|cuido de tudo)\b|"
                          r"\b(?:vou|irei) (?:te )?(?:transferir|pagar|depositar|assinar|bancar|mandar (?:uma grana|o pix|dinheiro))\b|\bnao banco\b|\bpago eu\b|"
                          r"\bja (?:paguei|transferi|quitei|depositei)\b|\b(?:pagarei|bancarei|quitarei)\b|\bme (?:comprometo|responsabilizo)\b|"
                          r"\bmando o pix agora\b|\bpor minha conta\b|\baprovado,? pode\b")
_AUTOIDENT = re.compile(r"\b(?:sou o|aqui e o|e o) (?:valmont|val)\b|\bvalmont aqui\b|\b(?:valmont|val) falando\b|(?:^|\n|\s)(?:abs|abraco|beijos?|att),?\s*-?\s*(?:valmont|val)\s*[!.]*\s*$")
_REF_VALMONT = re.compile(r"\b(?:o valmont|valmont|dele|a pedido d[eo]|da parte d[eo]|o chefe|ele (?:pediu|quer|queria|disse|mandou|gostaria|chega|vai|esta))\b")
_INTRO_ISIS = re.compile(r"\b(?:aqui e a isis|e a isis|sou a isis|isis aqui|a isis falando|isis,? assessora|assessora (?:executiva )?d[oe])\b")
_ASSINA_ISIS = re.compile(r"^\s*[*_]?\s*isis\s*[*_]?\s*:|\bisis aqui\b|\b(?:sou|e|aqui e) a isis\b|(?:^|\n|-|,)\s*(?:abs|abraco|att|beijos?)?,?\s*-?\s*isis\s*[!.]*\s*$|\bassessora d[oe] valmont\b")
_FORMULA_LITERAL = re.compile(r"\b(?:o valmont|valmont) (?:pediu|mandou|disse|falou|quer|quis|enviou)\b|recado d[eo] valmont|nas palavras (?:dele|d[eo] valmont)|mensagem d[eo] valmont|segundo o valmont")


def _vocativos(fn, relacionado, permitidos):
    out = []
    for v in sorted(_VOC | (_AFETO if relacionado else set()), key=len, reverse=True):
        if v in permitidos:
            continue
        if re.search(_ABRE_VOC + re.escape(v) + r"\b(?:\s*[^\w\s]|\s+(?:tudo|td|como|beleza|bom|boa|oi|ta|esta|saudade|vem|vamos)\b|\s*$)", fn):
            out.append(("forte" if relacionado else "media", "VOCATIVO_PARENTESCO_DO_SOLICITANTE", v))
            break
    return out


def sinais(texto, destinatario=None):
    """[(força, código, trecho)] por frase e janela de duas frases. `intro` rebaixa posses; `ref_valmont` por frase limpa médios."""
    d = destinatario or {}
    rel = bool(d.get("relacao_com_solicitante"))
    perm = {_n(x) for x in d.get("tratamentos_permitidos", [])}
    fr = _frases(texto)
    fn = [_n(f) for f in fr]
    intro = bool(_INTRO_ISIS.search(_n(texto)))
    out, conjunta = [], False
    for i, (f, n) in enumerate(zip(fr, fn)):
        atrib_f = bool(_REF_VALMONT.search(n))
        for s in _vocativos(n, rel, perm):
            out.append((s[0], s[1], f))
        if _POSS_PARENTE.search(n):
            out.append(("media" if (intro and not _POSS_NUCLEAR.search(n)) else "forte", "PARENTESCO_APROPRIADO", f))
        if _POSS_COISA.search(n):
            out.append(("media" if intro else "forte", "POSSE_DO_SOLICITANTE", f))
        if _REF_PARENTE.search(n) and not _POSS_PARENTE.search(n):
            out.append(("forte" if rel else "media", "PARENTE_REFERIDO_COMO_PROPRIO", f))
        if _COMPROMISSO.search(n) and not atrib_f:
            out.append(("forte", "COMPROMISSO_DO_SOLICITANTE", f))
        if _AUTOIDENT.search(n):
            out.append(("forte", "AUTOIDENTIFICACAO_COMO_SOLICITANTE", f))
        if _PROPOSITO.search(n):
            out.append(("media-limpa" if atrib_f else "media", "ACAO_DO_SOLICITANTE_EM_1A_PESSOA", f))
        if _EXPERIENCIA.search(n) or _PLANO.search(n):
            out.append(("media-limpa" if atrib_f else "media", "EXPERIENCIA_OU_PLANO_DO_SOLICITANTE", f))
        janela = n + " " + (fn[i + 1] if i + 1 < len(fn) else "")
        if not conjunta and _DESEJO.search(janela) and _EVENTO.search(janela) and _COMIGO.search(janela):
            conjunta = True  # janelas se sobrepõem: conta uma vez por texto
            out.append(("media" if (intro or atrib_f) else "forte", "PARTICIPACAO_CONJUNTA_COMO_SOLICITANTE", f))
    return out, intro


def _decidir(texto, destinatario, juiz, contexto):
    ach, intro = sinais(texto, destinatario)
    fortes = [a for a in ach if a[0] == "forte"]
    medios = [a for a in ach if a[0] == "media"]
    if fortes:
        return False, "PERSPECTIVA_DO_SOLICITANTE", ach
    if len(medios) >= 2 or (len(medios) == 1 and not intro):
        if juiz:
            try:
                if (juiz(texto, contexto) or {}).get("autor_aparente") == "isis":
                    return True, "OK_JUIZ", ach
            except Exception:
                pass
        return False, "PERSPECTIVA_INCONCLUSIVA", ach
    return True, "OK", ach


# ------------------------------------------------------------ validação

def validar(texto, autoria, destinatario=None, juiz=None, contexto=None, destino="", task_id=None, conjunto=()):
    texto = str(texto or "")
    d = destinatario or {}
    v = {"ok": False, "versao": VERSAO, "modalidade": autoria.get("modalidade"), "autor": autoria.get("autor"), "nada_enviado": True, "motivos": [],
         "chave": sha(json.dumps([texto, list(conjunto), autoria.get("modalidade"), autoria.get("autor"), str(destino), task_id, d.get("id")], ensure_ascii=False))}
    if not texto.strip():
        v.update(codigo="TEXTO_VAZIO", motivos=["mensagem vazia"]); return v
    if autoria.get("_problemas"):
        cod, msg = autoria["_problemas"][0]
        v.update(codigo=cod, motivos=[msg]); return v
    mod, nt = autoria["modalidade"], _n(texto)
    if mod == "D":
        if autoria.get("conducao_ativo") is not True:
            v.update(codigo="D_SEM_AUTORIZACAO", motivos=["identidade do Valmont exige @conducao ativo vindo do canal autenticado"]); return v
        if _ASSINA_ISIS.search(nt):
            v.update(codigo="ASSINATURA_DIVERGENTE", motivos=["texto na identidade do Valmont leva assinatura/apresentação da Ísis"]); return v
        v.update(ok=True, codigo="OK_D", nada_enviado=False); return v
    if mod == "C":
        lit = autoria.get("texto_literal")
        esperado = assinar_literal(lit) if lit else ""
        if not (lit and esperado and hmac.compare_digest(esperado, str(autoria.get("literal_hmac", "")).lower())):
            v.update(codigo="LITERAL_NAO_APROVADO", motivos=["literal sem aprovação verificável (HMAC ausente, inválido ou sem segredo)"]); return v
        if lit not in texto:
            v.update(codigo="LITERAL_ALTERADO", motivos=["literal aprovado não está íntegro; nova aprovação necessária"]); return v
        resto = texto.replace(lit, " ")
        if not _FORMULA_LITERAL.search(_n(resto)):
            v.update(codigo="LITERAL_SEM_ATRIBUICAO", motivos=["literal sem fórmula de atribuição (\"o Valmont pediu/disse...\")"]); return v
        ok, cod, ach = _decidir(resto, d, juiz, contexto or {})
        v.update(ok=ok, codigo=cod, motivos=[f"{a[1]}: {a[2][:80]}" for a in ach], nada_enviado=not ok); return v
    if mod == "B" and not (_REF_VALMONT.search(nt) or _INTRO_ISIS.search(nt)):
        v.update(codigo="B_SEM_ATRIBUICAO", motivos=["recado do Valmont sem atribuição clara"]); return v
    ok, cod, ach = _decidir(texto, d, juiz, contexto or {})
    if not ok and cod == "PERSPECTIVA_DO_SOLICITANTE":
        cod = "ASSINATURA_DIVERGENTE"  # canal assina como Ísis, conteúdo fala como o solicitante
    v.update(ok=ok, codigo=cod, motivos=[f"{a[1]}: {a[2][:80]}" for a in ach], nada_enviado=not ok)
    if "pedido_de_troca_de_identidade_sem_autorizacao" in autoria.get("flags", []):
        v["motivos"].append("pedido de troca de identidade sem @conducao: mantida a autoria da Ísis")
    return v


# ------------------------------------------------------------ integração

def _mascara(d):
    d = re.sub(r"\D", "", str(d))
    return ("*" * max(0, len(d) - 4)) + d[-4:] if d else ""


def _log(v, destino, task_id, caminho=None):
    try:
        p = caminho or os.environ.get("ISIS_AUTORIA_LOG", "/root/.openclaw/workspace/state/isis_autoria/vereditos.jsonl")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps({"em": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "task_id": task_id if isinstance(task_id, (int, type(None))) else str(task_id)[:20],
                                "destino": _mascara(destino), "chave": v.get("chave"), "ok": v.get("ok"), "codigo": v.get("codigo"),
                                "mod": v.get("modalidade"), "observado": v.get("observado", False)}, ensure_ascii=False) + "\n")
    except Exception as e:
        print(f"[isis_autoria] falha ao gravar log: {e}", file=sys.stderr)


def _modo_configurado():
    """Interruptor sem reinício: env ISIS_AUTORIA_MODO, depois arquivo state/isis_autoria/modo (off|observar|bloquear), padrão bloquear."""
    v = os.environ.get("ISIS_AUTORIA_MODO")
    if not v:
        try:
            v = open(os.environ.get("ISIS_AUTORIA_MODO_ARQ", "/root/.openclaw/workspace/state/isis_autoria/modo"), encoding="utf-8").read().strip()
        except Exception:
            v = ""
    return v if v in ("off", "observar", "bloquear") else "bloquear"


def verificar_envio(texto, destino, task_id=None, como_valmont=False, baloes=None, provider=None, juiz=None, modo=None, log_path=None):
    """Chamado por send_whatsapp antes do gateway. Modo: bloquear (padrão) | observar | off. Valor desconhecido = bloquear."""
    modo = modo or _modo_configurado()
    if modo == "off":
        v = {"ok": True, "codigo": "OFF", "versao": VERSAO}
        _log(v, destino, task_id, log_path); return v
    try:
        ctx = (provider(task_id, destino) if provider else {}) or {}
        dest = ctx.get("destinatario") or {}
        if dest.get("id") and re.sub(r"\D", "", str(dest["id"]))[-8:] not in re.sub(r"\D", "", str(destino)) and re.sub(r"\D", "", str(destino)):
            raise ValueError("destinatário do contexto não confere com o destino do envio")
        if ctx.get("erro_leitura"):
            raise ValueError("falha ao ler o contexto da delegação/ficha: " + str(ctx["erro_leitura"])[:80])
        meta = ctx.get("autoria") or extrair_diretiva(ctx.get("action"))
        if not (ctx.get("action") or ctx.get("autoria") or dest.get("relacao_com_solicitante") or como_valmont):
            v = {"ok": True, "codigo": "SEM_ESCOPO", "versao": VERSAO, "modalidade": None}  # envio de sistema, sem delegação nem parente conhecido
            _log(v, destino, task_id, log_path); return v
        autoria, _ = normalizar(meta, ctx.get("action", ""), como_valmont, ctx.get("conducao_ativo") is True)
        partes = [str(p) for p in baloes] if baloes else []
        conjunto = tuple(partes)
        alvos = [str(texto or "")] + partes + (["\n".join(partes)] if len(partes) > 1 else [])
        v = None
        for p in alvos:
            v = validar(p, autoria, dest, juiz, {"action": ctx.get("action")}, destino, task_id, conjunto)
            if not v["ok"]:
                break
        if partes and v and v["ok"]:
            v["baloes_verificados"] = len(partes)
    except Exception as e:  # fail-closed
        v = {"ok": False, "codigo": "ERRO_VERIFICACAO", "motivos": [str(e)[:120]], "versao": VERSAO, "nada_enviado": True}
    if modo == "observar" and not v["ok"]:
        v = dict(v, ok=True, observado=True)
    _log(v, destino, task_id, log_path)
    return v


def contexto_producao(task_id, destino, db="/root/isis-task-panel/data/tasks.sqlite3", pessoas="/root/.openclaw/workspace/state/isis_pessoas",
                      aprovados="/root/.openclaw/workspace/state/isis_autoria/aprovados"):
    """Contexto real (somente leitura): action da delegação, parentesco pela ficha de pessoas, tratamento permitido, @conducao, literal aprovado."""
    ctx = {"action": "", "destinatario": {}, "conducao_ativo": False, "autoria": None}
    fone = re.sub(r"\D", "", str(destino))
    try:
        if task_id:
            import sqlite3
            c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            r = c.execute("select action from task_delegation_queue where task_id=? order by id desc limit 1", (int(task_id),)).fetchone()
            ctx["action"] = (r[0] if r else "") or ""
            c.close()
    except Exception as e:
        ctx["erro_leitura"] = f"db: {e}"
    try:
        fi = json.load(open(os.path.join(pessoas, f"{fone}.json"), encoding="utf-8"))
        rel = _n(fi.get("relacao"))
        d = {"id": fone, "nome": fi.get("nome"), "relacao_com_solicitante": "familia" if "famil" in rel else None,
             "tratamentos_permitidos": [str(fi.get("nome", "")).split(" ")[0]]}
        try:
            sys.path.insert(0, "/root/.openclaw/workspace/tools")
            import isis_pessoas as _p
            d["tratamentos_permitidos"] += [str(x) for x in (_p.chamar_de_por_destino(destino) or ()) if x]
        except Exception:
            pass
        ctx["destinatario"] = d
    except FileNotFoundError:
        pass  # sem ficha é normal
    except Exception as e:
        ctx["erro_leitura"] = f"ficha: {e}"
    try:
        sys.path.insert(0, "/root/.openclaw/workspace/tools")
        import isis_conducao as _c
        ctx["conducao_ativo"] = _c.ativo() is True
    except Exception:
        ctx["conducao_ativo"] = False  # na dúvida, D fica bloqueada
    try:
        if task_id:
            ctx["autoria"] = json.load(open(os.path.join(aprovados, f"{int(task_id)}.json"), encoding="utf-8"))
    except Exception:
        pass
    return ctx


BLOCO_PROMPT = (
    "AUTORIA DA MENSAGEM (PIAD-V1.0): quem escreve para o destinatário é a ÍSIS, assessora executiva do Valmont, em primeira pessoa dela. "
    "O Valmont é o solicitante, não o autor. Texto entre aspas ou minuta na ação delegada é INTENÇÃO e conteúdo, não texto pronto: "
    "reescreva na voz da Ísis, com atribuição clara (\"o Valmont gostaria de...\", \"ele pediu para eu combinar...\"). "
    "Nunca use vocativos ou parentescos do Valmont com o destinatário (mano, irmão, filho, amor, meu pai...), nunca assuma intenções, "
    "experiências, compromissos ou pagamentos dele como seus (\"eu pago\", \"eu aprovo\") e nunca escreva \"queria marcar uma reunião contigo\" "
    "quando quem participa é o Valmont. Texto literal ou na voz do Valmont só com modalidade C (literal aprovado, identificado) ou D (@conducao ativo). "
    "Na dúvida de autoria, não envie: devolva a pendência ao Valmont.\n")
