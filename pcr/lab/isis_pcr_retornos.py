#!/usr/bin/env python3
"""PCR-V1.0 (15/12/2026, laboratório): seção condicional "Retornos pessoais" do fechamento das 21h. SÓ LEITURA, sem modelo, sem custo, sem envio.
Lê state/isis_indisponivel/pcr.json (gravado pelo plugin do WhatsApp quando alguém pede EXPLICITAMENTE para falar com o Valmont) e reavalia
cada item antes de mostrar:
  - resolvido: o próprio Valmont escreveu (texto ou áudio) na MESMA conversa direta depois do pedido. Prova de autoria: mensagem de saída SEM id do
    servidor da Ísis (3EB0...) e SEM o prefixo "Ísis:". Mensagem da Ísis, texto em condução (@conducao), figurinha, reação ou "lido" NÃO resolvem.
    Grupo nunca é resolvido automaticamente (não há como provar que a fala dele responde àquela pessoa).
  - dispensado: decisão expressa do titular gravada no arquivo.
  - expirado: fora da janela de exibição (72 h). Ligação telefônica não aparece no coletor: fica como não verificável, nunca como resolvida.
Sem item elegível, a seção não existe e o fechamento sai idêntico ao de antes. Qualquer falha de fonte = sem seção (nunca afirma resolução)."""
import json, os, sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

WS = Path(os.environ.get("ISIS_WS", "/root/.openclaw/workspace"))
ARQ = WS / "state/isis_indisponivel/pcr.json"
COLETOR = WS / "state/isis_whatsapp_memory/whatsapp-memory.sqlite3"
TZ = ZoneInfo("America/Sao_Paulo")
JANELA_EXIBICAO_H = 72
MAX_ITENS = 5


def _ler(arq):
    try:
        d = json.loads(Path(arq).read_text("utf-8"))
        return d["episodios"] if d.get("versao") == 1 and isinstance(d.get("episodios"), list) else None
    except FileNotFoundError:
        return []
    except Exception:
        return None


def respondeu_pessoalmente(c, ep):
    """True só com prova: saída do celular dele (não 3EB0, sem prefixo da Ísis), texto ou áudio, mesma conversa direta, depois do pedido."""
    if ep.get("grupo"):
        return False
    jids = [j for j in ep.get("jids", []) if isinstance(j, str) and j and not j.endswith("@g.us")]
    if not jids:
        return False
    q = ",".join("?" * len(jids))
    r = c.execute(
        f"select 1 from messages where chat_jid in ({q}) and direction='outbound' and ts_ms>? "
        "and coalesce(message_id,'')<>'' and coalesce(message_id,'') not like '3EB0%' "
        "and substr(coalesce(content,''),1,14) not like '%sis:%' "
        "and ((trim(coalesce(content,''))<>'' and coalesce(media_type,'') not in ('sticker','reaction')) or media_type='audio') limit 1",
        (*jids, int(ep.get("ultimo_ts", 0)))).fetchone()
    return bool(r)


def _rotulo(ep):
    nome = (ep.get("nome") or "").strip()
    if nome:
        return nome
    for j in ep.get("jids", []):
        d = "".join(ch for ch in j.split("@")[0] if ch.isdigit())
        if j.endswith("@s.whatsapp.net") and len(d) >= 8:
            return f"contato final {d[-4:]}"
    return "um contato"


def elegiveis(agora=None, arq=None, coletor=None):
    agora = agora or datetime.now(TZ)
    arq, coletor = arq or ARQ, coletor or COLETOR
    ms = int(agora.timestamp() * 1000)
    eps = _ler(arq)
    if not eps:
        return []
    cand = [e for e in eps if e.get("estado") == "pendente" and 0 <= ms - int(e.get("ultimo_ts", 0)) < JANELA_EXIBICAO_H * 3600e3]
    if not cand:
        return []
    c = sqlite3.connect(f"file:{coletor}?mode=ro", uri=True)
    try:
        return [e for e in cand if not respondeu_pessoalmente(c, e)]
    finally:
        c.close()


def secao(agora=None, arq=None, coletor=None):
    """Lista de linhas para o fechamento; [] quando não há nada (seção omitida)."""
    try:
        itens = sorted(elegiveis(agora, arq, coletor), key=lambda e: e.get("ultimo_ts", 0))
    except Exception:
        return []
    if not itens:
        return []
    linhas = [f"Retornos pessoais: {len(itens)}"]
    for e in itens[:MAX_ITENS]:
        quando = datetime.fromtimestamp(int(e["ultimo_ts"]) / 1000, TZ).strftime("%d/%m %H:%M")
        extra = " e não quis tratar com a Ísis" if e.get("tipo") == "recusa" else ""
        onde = " (no grupo)" if e.get("grupo") else ""
        linhas.append(f"• {_rotulo(e)} pediu para falar diretamente com você{onde}{extra} ({quando})")
    if len(itens) > MAX_ITENS:
        linhas.append(f"• e mais {len(itens) - MAX_ITENS}")
    return linhas


if __name__ == "__main__":
    print("\n".join(secao()) or "(sem retornos pessoais)")
