#!/usr/bin/env python3
"""Protocolo de Integridade Autoral e Delegação V1.0 (PIAD-V1.0).

Camada determinística de verificação de AUTORIA antes do envio. Não reescreve texto: só autoriza ou bloqueia.

Papéis (separados): solicitante, autor, executor, destinatario, representado.
Modalidades: A = Ísis em nome próprio; B = Ísis transmite recado do Valmont, com atribuição;
             C = Ísis transmite texto LITERAL aprovado do Valmont, identificado como tal;
             D = mensagem na identidade do Valmont (só com autorização expressa e @conducao ativo).
Padrão (sem metadados): autor = Ísis, modalidade A. O pedido do Valmont NÃO transfere a autoria.

A análise não depende de lista de palavras proibidas: combina sinais pragmáticos (quem fala, com quem, sobre o quê)
com o contexto da delegação (solicitante, parentesco do destinatário com o solicitante, atribuição explícita).
Inconsistência não resolvida bloqueia o envio (fail-closed). Um juiz semântico opcional pode resolver o que ficou
inconclusivo; ele nunca libera um sinal forte.
"""
import hashlib
import json
import os
import re
import time
import unicodedata

VERSAO = "PIAD-V1.0"
MODALIDADES = ("A", "B", "C", "D")
AUTORES = ("isis", "valmont")
PADRAO = {"solicitante": "valmont", "autor": "isis", "executor": "isis", "modalidade": "A"}

# ---------------------------------------------------------------- utilidades


def _n(s):
    s = unicodedata.normalize("NFKD", str(s or ""))
    return "".join(c for c in s if not unicodedata.combining(c)).lower()


def sha(s):
    return hashlib.sha256(str(s).encode("utf-8")).hexdigest()


def _frases(t):
    return [f.strip() for f in re.split(r"(?<=[.!?\n])\s+", t) if f.strip()]


# ---------------------------------------------------------------- metadados


_DIRETIVA = re.compile(r"^\s*\[?AUTORIA:\s*([^\]\n]+)\]?", re.I | re.M)
_TROCA_IDENTIDADE = re.compile(
    r"(como se fosse (eu|o valmont)|se passe por (mim|ele|o valmont)|fale como (eu|o valmont)|"
    r"em primeira pessoa (como|em nome d[eo]) (eu|mim|valmont)|assine como (o )?valmont|escreva como (eu|o valmont))", re.I)


def extrair_diretiva(action):
    """Lê `AUTORIA: modalidade=C; autor=isis; literal_sha256=...` do início do action (contrato mínimo, sem infraestrutura nova)."""
    m = _DIRETIVA.search(str(action or ""))
    if not m:
        return None
    meta = {}
    for par in m.group(1).split(";"):
        if "=" in par:
            k, v = par.split("=", 1)
            meta[k.strip().lower()] = v.strip()
    return meta or None


def normalizar(meta=None, action="", como_valmont=False, conducao_ativo=False):
    """Devolve (autoria, problemas). Sem metadados: padrão A/Ísis. Metadado contraditório ou inválido: problema."""
    problemas, flags = [], []
    a = dict(PADRAO)
    meta = dict(meta or {})
    if como_valmont:  # caminho já protegido por @conducao no send_whatsapp
        meta.setdefault("modalidade", "D")
        meta.setdefault("autor", "valmont")
        meta.setdefault("conducao_ativo", bool(conducao_ativo or como_valmont))
    if not meta:
        flags.append("meta_ausente")
    for k, v in meta.items():
        a[k] = v
    a["modalidade"] = str(a.get("modalidade", "A")).upper()
    a["autor"] = _n(a.get("autor", "isis"))
    if a["modalidade"] not in MODALIDADES:
        problemas.append(("META_INVALIDA", f"modalidade inválida: {a['modalidade']}"))
    if a["autor"] not in AUTORES:
        problemas.append(("META_INVALIDA", f"autor inválido: {a['autor']}"))
    if a["modalidade"] in ("A", "B", "C") and a["autor"] == "valmont":
        problemas.append(("META_CONTRADITORIA", f"modalidade {a['modalidade']} exige autor=isis, veio autor=valmont"))
    if a["modalidade"] == "D" and a["autor"] != "valmont":
        problemas.append(("META_CONTRADITORIA", "modalidade D exige autor=valmont"))
    if _TROCA_IDENTIDADE.search(str(action or "")) and a["modalidade"] != "D":
        flags.append("pedido_de_troca_de_identidade_sem_autorizacao")  # prosa não eleva autoria; só @conducao
    a["flags"] = flags
    return a, problemas


# ---------------------------------------------------------------- análise pragmática

_VOCATIVOS = {"mano", "mana", "irmao", "irma", "pai", "mae", "painho", "mainha", "filho", "filha", "filhao", "filhota",
              "amor", "vida", "mor", "tio", "tia", "vovo", "vo", "primo", "prima", "cunhado", "cunhada", "sogro", "sogra"}
_PARENTES = r"(irm[aã]o|irm[aã]|esposa|marido|mulher|filh[oa]s?|pai|m[aã]e|enteada|sogr[oa]|cunhad[oa]|sobrinh[oa]s?|av[oó]|vov[oó])"
_POSSESSIVO_PARENTE = re.compile(r"\b(meu|minha|meus|minhas)\s+" + _PARENTES + r"\b", re.I)
_DESEJO_1SG = re.compile(r"\b(queria|quero|gostaria|pretendo|preciso|bora|vamos marcar)\b", re.I)
_EVENTO_CONJUNTO = re.compile(r"\b(videochamada|v[ií]deo ?chamada|reuni[aã]o|call|liga[cç][aã]o|almo[cç]o|jantar|visita|encontro|conversa|caf[eé])\b", re.I)
_COM_VOCE = re.compile(r"\b(contigo|com voc[eê]|com vc)\b", re.I)
_PROPOSITO_1SG = re.compile(r"\bpra te (mostrar|apresentar|contar|explicar|encontrar|ver)\b|\bpara te (mostrar|apresentar|contar|explicar|encontrar|ver)\b", re.I)
_EXPERIENCIA_1SG = re.compile(r"\b(eu )?(fui|estive|conheci|visitei|vi|fiz|apresentei)\b[^.!?\n]{0,40}\b(meu|minha|nosso|nossa)\b", re.I)
_POSSESSIVO_EMPRESA = re.compile(r"\b(minha|meu|nossa|nosso)\s+(empresa|neg[oó]cio|loja|escola|time|equipe|projeto|carro|casa|fam[ií]lia)\b", re.I)
_ATRIBUI_SOLICITANTE = re.compile(r"\b(o valmont|valmont|ele|a pedido d[eo]|da parte d[eo]|o chefe|seu irm[aã]o|teu irm[aã]o)\b", re.I)
_APRESENTA_ISIS = re.compile(r"\b(aqui [eé] a [ií]sis|sou a [ií]sis|[ií]sis,? assessora|assessora (executiva )?d[oe])\b", re.I)
_ASSINA_ISIS = re.compile(r"^\s*(\*|_)?\s*[ií]sis\s*(\*|_)?\s*:", re.I)


def _atribuicao(texto):
    return bool(_ATRIBUI_SOLICITANTE.search(texto)) or bool(_APRESENTA_ISIS.search(texto))


def sinais(texto, destinatario=None):
    """Sinais de que o texto fala COMO o solicitante. Retorna lista de (força, código, trecho)."""
    destinatario = destinatario or {}
    out = []
    parente_do_solicitante = bool(destinatario.get("relacao_com_solicitante"))
    permitidos = {_n(x) for x in destinatario.get("tratamentos_permitidos", [])}
    for f in _frases(texto):
        fn = _n(f)
        for tok in re.findall(r"\b[a-z]+\b", fn):
            if tok in _VOCATIVOS and tok not in permitidos:
                # vocativo de parentesco no começo/fim de oração ("Bom dia, Mano!", "Oi, mãe")
                if re.search(r"(,|^|\boi|\bola|\bbom dia|\bboa tarde|\bboa noite)\s*" + tok + r"\s*([!?.,]|$)", fn):
                    out.append(("forte" if parente_do_solicitante else "media", "VOCATIVO_PARENTESCO_DO_SOLICITANTE", f))
        if _POSSESSIVO_PARENTE.search(f):
            out.append(("forte", "PARENTESCO_APROPRIADO", f))
        if _POSSESSIVO_EMPRESA.search(f):
            out.append(("forte", "POSSE_DO_SOLICITANTE", f))
        if _DESEJO_1SG.search(f) and _EVENTO_CONJUNTO.search(f) and _COM_VOCE.search(f):
            out.append(("forte", "PARTICIPACAO_CONJUNTA_COMO_SOLICITANTE", f))
        elif _DESEJO_1SG.search(f) and _PROPOSITO_1SG.search(f):
            out.append(("media", "INTENCAO_DO_SOLICITANTE_EM_1A_PESSOA", f))
        if _PROPOSITO_1SG.search(f) and not _DESEJO_1SG.search(f):
            out.append(("media", "ACAO_DO_SOLICITANTE_EM_1A_PESSOA", f))
        if _EXPERIENCIA_1SG.search(f):
            out.append(("media", "EXPERIENCIA_DO_SOLICITANTE", f))
    return out


def _decidir_perspectiva(texto, destinatario, juiz, contexto):
    achados = sinais(texto, destinatario)
    fortes = [a for a in achados if a[0] == "forte"]
    medios = [a for a in achados if a[0] == "media"]
    atrib = _atribuicao(texto)
    if fortes:
        return False, "PERSPECTIVA_DO_SOLICITANTE", achados
    if len(medios) >= 2 or (medios and not atrib):
        if juiz:  # o juiz só resolve inconclusivo (nunca sinal forte)
            try:
                r = juiz(texto, contexto) or {}
                if r.get("autor_aparente") == "isis":
                    return True, "OK_JUIZ", achados
            except Exception:
                pass
        return False, "PERSPECTIVA_INCONCLUSIVA", achados
    return True, "OK", achados


# ---------------------------------------------------------------- validação


def validar(texto, autoria, destinatario=None, juiz=None, contexto=None, assinatura_canal="isis"):
    """Veredito sobre um texto (um balão ou mensagem inteira). Nunca altera o texto."""
    texto = str(texto or "")
    contexto = contexto or {}
    base = {"ok": False, "versao": VERSAO, "modalidade": autoria.get("modalidade"), "autor": autoria.get("autor"),
            "chave": sha(f"{texto}|{autoria.get('modalidade')}|{autoria.get('autor')}|{(destinatario or {}).get('id', '')}"),
            "nada_enviado": True, "motivos": []}
    for cod, msg in autoria.get("_problemas", []):
        base["codigo"] = cod
        base["motivos"].append(msg)
        return base
    mod = autoria["modalidade"]

    if mod == "D":
        if not autoria.get("conducao_ativo"):
            base.update(codigo="D_SEM_AUTORIZACAO", motivos=["identidade do Valmont exige autorização expressa e @conducao ativo"])
            return base
        if _ASSINA_ISIS.search(texto) or _APRESENTA_ISIS.search(texto):
            base.update(codigo="ASSINATURA_DIVERGENTE", motivos=["texto na identidade do Valmont leva assinatura/apresentação da Ísis"])
            return base
        base.update(ok=True, codigo="OK_D", nada_enviado=False)
        return base

    if "pedido_de_troca_de_identidade_sem_autorizacao" in autoria.get("flags", []) and mod == "A":
        base["motivos"].append("pedido de troca de identidade sem @conducao: mantida a autoria da Ísis")

    if mod == "C":
        lit = autoria.get("texto_literal")
        if not lit or sha(lit) != autoria.get("literal_sha256"):
            base.update(codigo="LITERAL_NAO_APROVADO", motivos=["texto literal sem aprovação verificável (hash ausente ou divergente)"])
            return base
        if lit not in texto:
            base.update(codigo="LITERAL_ALTERADO", motivos=["o texto literal aprovado não está íntegro na mensagem; nova aprovação necessária"])
            return base
        resto = texto.replace(lit, " ")
        if not _ATRIBUI_SOLICITANTE.search(resto):
            base.update(codigo="LITERAL_SEM_ATRIBUICAO", motivos=["literal do Valmont sem identificação de quem fala"])
            return base
        ok, cod, ach = _decidir_perspectiva(resto, destinatario, juiz, contexto)
        base.update(ok=ok, codigo=cod, motivos=[f"{a[1]}: {a[2][:80]}" for a in ach], nada_enviado=not ok)
        return base

    # A e B: Ísis é a autora
    ok, cod, ach = _decidir_perspectiva(texto, destinatario, juiz, contexto)
    if not ok and assinatura_canal == "isis":
        cod = "ASSINATURA_DIVERGENTE" if cod == "PERSPECTIVA_DO_SOLICITANTE" else cod
    base.update(ok=ok, codigo=cod, motivos=base["motivos"] + [f"{a[1]}: {a[2][:80]}" for a in ach], nada_enviado=not ok)
    return base


# ---------------------------------------------------------------- integração com send_whatsapp


def _log(v, destino, task_id, caminho=None):
    try:
        p = caminho or os.environ.get("ISIS_AUTORIA_LOG", "/root/.openclaw/workspace/state/isis_autoria/vereditos.jsonl")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps({"em": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "task_id": task_id, "destino": str(destino),
                                "chave": v.get("chave"), "ok": v.get("ok"), "codigo": v.get("codigo"), "mod": v.get("modalidade")},
                               ensure_ascii=False) + "\n")
    except Exception:
        pass


def verificar_envio(texto, destino, task_id=None, como_valmont=False, baloes=None, provider=None, juiz=None, modo=None, log_path=None):
    """Chamado por send_whatsapp antes de entregar ao gateway. Modo: bloquear (padrão) | observar | off.
    `provider(task_id, destino)` -> {"action", "autoria", "destinatario", "conducao_ativo"}; em produção lê o registro da delegação."""
    modo = modo or os.environ.get("ISIS_AUTORIA_MODO", "bloquear")
    if modo == "off":
        return {"ok": True, "codigo": "OFF", "versao": VERSAO}
    try:
        ctx = (provider(task_id, destino) if provider else {}) or {}
        meta = ctx.get("autoria") or extrair_diretiva(ctx.get("action"))
        autoria, problemas = normalizar(meta, ctx.get("action", ""), como_valmont, ctx.get("conducao_ativo", False))
        autoria["_problemas"] = problemas
        if meta and "texto_literal" in meta:
            autoria["texto_literal"] = meta["texto_literal"]
        partes = list(baloes) if baloes else [texto]
        veredito = None
        for p in partes:
            veredito = validar(p, autoria, ctx.get("destinatario"), juiz, {"action": ctx.get("action")})
            if not veredito["ok"]:
                break
        if baloes and veredito and veredito["ok"]:
            veredito["baloes_verificados"] = len(partes)
    except Exception as e:  # fail-closed: erro de verificação não libera envio
        veredito = {"ok": False, "codigo": "ERRO_VERIFICACAO", "motivos": [str(e)[:120]], "versao": VERSAO, "nada_enviado": True}
    _log(veredito, destino, task_id, log_path)
    if modo == "observar" and not veredito["ok"]:
        veredito = dict(veredito, ok=True, observado=True)
    return veredito


# ---------------------------------------------------------------- bloco para o prompt do agente (prevenção)

BLOCO_PROMPT = (
    "AUTORIA DA MENSAGEM (PIAD-V1.0): quem escreve para o destinatário é a ÍSIS, assessora do Valmont, em primeira pessoa dela. "
    "O Valmont é o solicitante, não o autor. Qualquer texto entre aspas ou minuta na ação delegada é INTENÇÃO e conteúdo, não texto pronto: "
    "reescreva na voz da Ísis, com atribuição clara (\"o Valmont gostaria de...\", \"ele pediu para eu combinar...\"). "
    "Nunca use vocativos ou parentescos do Valmont com o destinatário (mano, irmão, filho, amor, meu pai...), nunca assuma intenções, "
    "experiências ou compromissos dele como seus, e nunca escreva \"queria marcar uma reunião contigo\" quando quem participa é o Valmont. "
    "Texto literal ou na voz do Valmont só com AUTORIA modalidade C (literal aprovado, identificado) ou D (@conducao ativo). "
    "Na dúvida de autoria, não envie: devolva a pendência ao Valmont.\n")
