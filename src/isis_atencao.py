"""Ísis Attention Center V1.0: camada de classificação por NECESSIDADE DE ATENÇÃO sobre o AC.enviar existente.
Não envia nada, não agenda nada, não cria banco novo: é consultada por isis_alerta_critico.enviar (gancho de poucas linhas).
Modos (arquivo state/isis_atencao/modo ou env ISIS_ATENCAO_MODO): off (padrão, comportamento atual) | observar (só loga a classificação) | ativo.
Três níveis expostos: critico | preciso | info. A riqueza interna (chave, origem, app antigo) fica no log e na referência.
Invariantes (testadas): nunca rebaixa prioridade 2; nunca silencia o que era >=1; a URL nunca leva dado sensível (só referência opaca);
um clique só LÊ contexto (resolver) e registra estado; não executa envio, pagamento nem exclusão."""
import json, os, re, secrets, time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

WS = Path(os.environ.get("ISIS_WS", "/root/.openclaw/workspace"))
ST = WS / "state/isis_atencao"
TZ = ZoneInfo("America/Sao_Paulo")
TTL_REF = 7 * 86400
GPT_BASE = "https://chatgpt.com/"
NIVEIS = ("critico", "preciso", "info")
ROTULO_APP = {"critico": "🔴 Ísis | Críticos", "preciso": "🟠 Ísis | Preciso de você", "info": "🔵 Ísis | Informativo"}

# Prefixos de chave (origem interna) -> (nível, rótulo da ação). Tabela explícita vence a regra geral por prioridade.
TABELA = (
    ("sistema-queda", "critico", "Diagnosticar com Ísis"), ("wa-socket-queda", "critico", "Diagnosticar com Ísis"),
    ("porta:", "critico", "Resolver com Ísis"), ("bloqueio", "critico", "Decidir com Ísis"),
    ("despertar-", "critico", "Resolver com Ísis"),
    ("dec-vencida", "preciso", "Resolver com Ísis"), ("dec-pac", "preciso", "Resolver com Ísis"),
    ("contato-", "preciso", "Escolher contatos com Ísis"), ("pessoas-confirmar", "preciso", "Confirmar com Ísis"),
    ("pix-preparado", "preciso", "Revisar Pix com Ísis"), ("radar-sem-resposta", "preciso", "Preparar resposta"),
    ("noite-push", "preciso", "Decidir com Ísis"), ("maratoninha", "preciso", "Organizar reagendamento"),
    ("agenda-pendencia", "preciso", "Organizar reagendamento"), ("deleg-", "preciso", "Resolver com Ísis"),
    ("hub-doc", "info", "Analisar documento"),
    ("tarefa:", "info", "Resolver com Ísis"), ("amanha", "info", "Organizar o dia com Ísis"), ("atrasadas", "info", "Organizar o dia com Ísis"),
    ("sistema-volta", "info", "Ver com Ísis"), ("wa-socket-volta", "info", "Ver com Ísis"),
)


def modo():
    m = os.environ.get("ISIS_ATENCAO_MODO")
    if not m:
        try: m = (ST / "modo").read_text().strip()
        except Exception: m = "off"
    return m if m in ("off", "observar", "ativo") else "off"


def _log(**k):
    try:
        ST.mkdir(parents=True, exist_ok=True)
        with open(ST / "log.jsonl", "a") as f:
            f.write(json.dumps({"ts": datetime.now(TZ).isoformat(timespec="seconds"), **k}, ensure_ascii=False) + "\n")
    except Exception:
        pass


def classificar(chave, prioridade, titulo=""):
    """Devolve (nivel, rotulo_acao, motivo). Pura e determinística."""
    chave = chave or ""
    if prioridade == 2:                                   # crítico autorizado nunca é rebaixado
        r = next((t for t in TABELA if chave.startswith(t[0]) and t[1] == "critico"), None)
        return "critico", (r[2] if r else "Resolver com Ísis"), "prioridade2"
    for pref, nivel, rot in TABELA:
        if chave.startswith(pref):
            if prioridade is not None and prioridade >= 1 and nivel == "info": nivel = "preciso"   # nunca silenciar o que era alta
            return nivel, rot, f"tabela:{pref}"
    if prioridade is not None and prioridade >= 1: return "preciso", "Resolver com Ísis", "prioridade1"
    return "info", "Ver com Ísis", "padrao"


def _refs():
    try: return json.loads((ST / "refs.json").read_text())
    except Exception: return {}


def _grava_refs(d):
    ST.mkdir(parents=True, exist_ok=True)
    tmp = ST / "refs.json.tmp"; tmp.write_text(json.dumps(d, ensure_ascii=False)); tmp.chmod(0o600); os.replace(tmp, ST / "refs.json")


def criar_ref(chave, nivel, rotulo, tarefa=None, agora=None):
    """Referência opaca AT-XXXXXXXX. Mesma chave no mesmo dia reaproveita a referência (deduplicação). Sem texto da mensagem aqui."""
    agora = agora or time.time(); dia = datetime.fromtimestamp(agora, TZ).strftime("%Y%m%d"); d = _refs()
    for r, v in d.items():
        if v.get("chave") == chave and v.get("dia") == dia and agora - v["em"] < TTL_REF: return r
    r = "AT-" + secrets.token_hex(4).upper()
    d = {k: v for k, v in d.items() if agora - v["em"] < TTL_REF}
    d[r] = {"chave": chave, "dia": dia, "nivel": nivel, "rotulo": rotulo, "tarefa": tarefa, "em": agora, "estado": "enviado", "hist": [["enviado", agora]]}
    _grava_refs(d); return r


# Enviado != ciente != decidido != delegado != resolvido. Só avança; resolvido exige evidência.
ORDEM = {"enviado": 0, "ciente": 1, "decidido": 2, "delegado": 3, "resolvido": 4}


def marcar(ref, estado, evidencia=None, agora=None):
    d = _refs(); v = d.get(ref)
    if not v or estado not in ORDEM: return False
    if ORDEM[estado] <= ORDEM[v["estado"]] and estado != v["estado"]: return False
    if estado == "resolvido" and not evidencia: return False
    v["estado"] = estado; v["hist"].append([estado, agora or time.time(), (evidencia or "")[:200]]); _grava_refs(d); return True


def resolver(ref, agora=None):
    """Chamado pelo conector (somente leitura): devolve o contexto mínimo para o GPT recuperar o assunto atualizado. Não executa nada."""
    v = _refs().get(ref or "")
    if not v or (agora or time.time()) - v["em"] > TTL_REF: return {"ok": False, "motivo": "referencia_invalida_ou_expirada"}
    return {"ok": True, "ref": ref, "nivel": v["nivel"], "acao": v["rotulo"], "tarefa": v["tarefa"], "chave": v["chave"], "estado": v["estado"],
            "regra": "Ler o estado atual na fonte (read_task etc.). Propor; qualquer envio, Pix, exclusão ou mudança exige o fluxo e a confirmação normais."}


def url_gpt(ref, rotulo):
    from urllib.parse import quote
    return GPT_BASE + "?q=" + quote(f"{rotulo}: referência {ref} (Ísis Attention Center)")


def _tarefa(chave, url):
    m = re.match(r"tarefa:(\d+)", chave or "") or re.search(r"[?&/]t(?:arefa)?[=/](\d+)", url or "")
    return int(m.group(1)) if m else None


def preparar(titulo, texto, chave, url, url_titulo, prioridade, app, cfg):
    """Gancho de AC.enviar. off -> None. observar -> loga e devolve None. ativo -> dict com os campos finais."""
    m = modo()
    if m == "off": return None
    nivel, rot, motivo = classificar(chave, prioridade, titulo)
    _log(ev="classificado", modo=m, chave=(chave or "")[:60], nivel=nivel, prio_orig=prioridade, app_orig=app, motivo=motivo)
    if m != "ativo": return None
    p = prioridade
    if nivel == "info" and (p is None or p > -1) and (cfg or {}).get("info_silencioso", True): p = -1   # só informativo vira silencioso
    app_n = nivel if (cfg or {}).get("apps", {}).get(nivel) else app                                    # sem token do app novo: mantém o atual
    ref = criar_ref(chave, nivel, rot, _tarefa(chave, url))
    ctrl = url
    novo_url = url_gpt(ref, rot) if (cfg or {}).get("acao_gpt", False) else url                         # ação GPT só se ligada em config
    corpo = texto
    if novo_url != url and ctrl:                                                                        # fallback: Control continua acessível
        corpo = (texto[:880] + "\nControl: " + ctrl)[:1000]
    return {"prioridade": p, "app": app_n, "url": novo_url, "url_titulo": rot if novo_url != url else url_titulo,
            "texto": corpo, "titulo": (titulo if app_n != app else f"{ROTULO_APP[nivel].split(' ')[0]} {titulo}")[:250], "ref": ref, "nivel": nivel}
