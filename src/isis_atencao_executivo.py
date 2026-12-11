"""Attention Center V1.1 - camada executiva SOMENTE LEITURA sobre componentes existentes (P04 proactive follow-up, Foresight, tarefas).
Não cria motor, não agenda, não envia, não liga nada bloqueado. Lê os estados que eles já mantêm e devolve candidatos e um PLANO consultivo
(quando e com que nível um assunto mereceria atenção), para ser consumido pelos emissores/orquestradores existentes no momento da decisão.
Regras: investigar antes de cobrar (só vira candidato o que tem evidência na fonte); escalar só quando o risco CRESCE; um aviso por assunto;
retenção noturna 22h-07h (nível não crítico); teto de 'preciso' por janela, o excedente vira digest."""
import sqlite3, time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/Sao_Paulo")
WS = Path("/root/.openclaw/workspace")
COOLDOWN_H = {"critico": 0, "preciso": 4, "info": 24}
TETO_PRECISO_12H = 3


def _ro(p):
    return sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=3)


def _h(due, agora):
    try:
        d = datetime.fromisoformat(str(due).replace(" ", "T")[:25])
        if d.tzinfo is None: d = d.replace(tzinfo=TZ)
        return (d.timestamp() - agora) / 3600
    except Exception:
        return None


def bloqueios(ws=WS):
    """O que está deliberadamente desligado (não é contornado): wake executivo e P04 fora de ACTIVE_GOVERNED."""
    b = []
    if (ws / "state/executive/WAKE_DESLIGADO").exists(): b.append("wake_executivo_desligado")
    try:
        import json
        with open(ws / "state/proactive_followup_orchestrator/config.json") as f: modo = json.load(f).get("mode")
        if modo != "ACTIVE_GOVERNED": b.append("p04_fora_de_active_governed")
    except Exception:
        b.append("p04_config_ilegivel")
    return b


FECHADAS = ("concluida", "concluido", "cancelada", "cancelado", "arquivada", "arquivado")


def _abertas(taskdb):
    """Investigar antes de cobrar: ids de tarefas realmente abertas. None se não der para ler (então nada que dependa disso vira candidato)."""
    try:
        c = _ro(taskdb)
        try:
            return {r[0] for r in c.execute("select id from tasks where completed_at is null and hidden_at is null and status not in (%s)" % ",".join("?" * len(FECHADAS)), FECHADAS)}
        finally: c.close()
    except Exception:
        return None


def candidatos(ws=WS, taskdb="/root/isis-task-panel/data/tasks.sqlite3", agora=None):
    agora = agora or time.time(); out = []; abertas = _abertas(taskdb)
    try:
        c = _ro(ws / "state/proactive_followup_orchestrator/followup.sqlite3")
        for pid, conv, cat, resumo, tent, nxt, st, esc in c.execute(
                "select pending_id, conversation_key, category, ask_summary, attempts, next_due_at, status, escalated from followups where status='tracking'"):
            out.append({"chave": f"p04:{pid}", "fonte": "p04", "origem": "whatsapp", "origem_id": conv, "resumo": (resumo or "")[:120], "categoria": cat,
                        "tentativas": tent or 0, "escalado": bool(esc), "vence_em_h": _h(nxt, agora)})
        c.close()
    except Exception:
        pass
    try:
        c = _ro(ws / "state/isis_executive_foresight/foresight.sqlite3")
        for tid, hz, cat, due, trig, st, last in c.execute(
                "select task_id, horizon_hours, category, due_at, trigger_at, state, last_alert_at from milestones where state in ('pending','due')"):
            if abertas is None or tid not in abertas: continue          # milestone de tarefa fechada/oculta/ilegível não é compromisso aberto
            out.append({"chave": f"foresight:{tid}:{hz}", "fonte": "foresight", "origem": "tarefa", "origem_id": str(tid), "categoria": cat,
                        "tentativas": 1 if last else 0, "escalado": False, "vence_em_h": _h(due, agora), "gatilho_em_h": _h(trig, agora), "horizonte_h": hz})
        c.close()
    except Exception:
        pass
    try:
        c = _ro(taskdb)
        for tid, titulo, due, prio, na in c.execute(
                "select id,title,due_at,priority,next_action from tasks where status='aguardando_valmont' and hidden_at is null and completed_at is null"):
            out.append({"chave": f"tarefa:{tid}", "fonte": "tarefas", "origem": "tarefa", "origem_id": str(tid), "resumo": (titulo or "")[:120],
                        "tentativas": 0, "escalado": False, "vence_em_h": _h(due, agora), "prioridade": prio})
        c.close()
    except Exception:
        pass
    return out


def _janela(agora):
    """Retenção noturna 22h-07h: fora da janela o aviso espera até 07:00."""
    h = datetime.fromtimestamp(agora, TZ)
    if 7 <= h.hour < 22: return agora
    sete = h.replace(hour=7, minute=0, second=0, microsecond=0).timestamp()
    return sete + 86400 if h.hour >= 22 else sete


def planejar(cands, historico=None, agora=None):
    """Plano consultivo. historico: {chave: {"ts":, "nivel":, "tentativas":, "vence_em_h":}} do último aviso ao Valmont. Função pura."""
    agora = agora or time.time(); historico = historico or {}; plano = []; ja_preciso = sum(
        1 for h in historico.values() if h.get("nivel") == "preciso" and agora - h.get("ts", 0) < 12 * 3600)
    for c in sorted(cands, key=lambda x: (x.get("vence_em_h") is None, x.get("vence_em_h") or 0)):
        h = c.get("vence_em_h"); ant = historico.get(c["chave"])
        if c["fonte"] == "tarefas" and h is None and str(c.get("prioridade") or "").lower() not in ("urgente", "urgent", "critica", "crítica", "p0", "p1"):
            nivel, motivo = "info", "sem prazo nem prioridade"
        elif str(c.get("prioridade") or "").lower() in ("urgente", "urgent", "critica", "crítica", "p0", "p1"):
            nivel, motivo = "preciso", "prioridade urgente aguardando o Valmont"
        elif h is not None and h < -14 * 24 and not c.get("escalado"):
            nivel, motivo = "info", "vencido há mais de 14 dias: pertence ao resumo de atrasadas/anti-limbo"
        elif h is not None and h <= 0 or c.get("escalado"):
            nivel, motivo = "preciso", "vencido ou escalado pelo P04"
        elif h is not None and h <= 24 or c.get("tentativas", 0) >= 2:
            nivel, motivo = "preciso", "prazo em até 24h ou tentativas repetidas"
        else:
            nivel, motivo = "info", "acompanhamento sem risco crescente"
        crescente = ant is None or (h is not None and ant.get("vence_em_h") is not None and h < ant["vence_em_h"] - 6) or c.get("tentativas", 0) > ant.get("tentativas", 0)
        item = {"chave": c["chave"], "fonte": c["fonte"], "origem": c["origem"], "nivel": nivel, "motivo": motivo, "enviar": False, "quando": None, "agrupar": False}
        if ant and not crescente: item["motivo"] += "; já avisado sem aumento de risco"
        elif ant and agora - ant["ts"] < COOLDOWN_H[nivel] * 3600: item["motivo"] += "; em cooldown"
        elif nivel == "info": item["motivo"] += "; vira resumo, sem toque"
        else:
            if ja_preciso >= TETO_PRECISO_12H: item["agrupar"] = True; item["motivo"] += "; teto de 'preciso' atingido: entra no digest"
            else: item["enviar"] = True; ja_preciso += 1
            item["quando"] = _janela(agora)
        plano.append(item)
    return plano


def plano_atual(ws=None, taskdb=None, agora=None, limite=15):
    """Visão consultiva para o GPT (GET /atencao/plano): o que merece atenção agora, com contagens. Somente leitura; não envia nem agenda."""
    ws = ws or WS; taskdb = taskdb or "/root/isis-task-panel/data/tasks.sqlite3"; agora = agora or time.time()
    cands = {c["chave"]: c for c in candidatos(ws, taskdb, agora)}; plano = planejar(list(cands.values()), {}, agora)
    ordem = {"preciso": 0, "info": 1}
    itens = [dict(p, resumo=cands[p["chave"]].get("resumo"), vence_em_h=cands[p["chave"]].get("vence_em_h")) for p in plano if p["nivel"] == "preciso"]
    itens.sort(key=lambda x: (not x["enviar"], x["vence_em_h"] is None, x["vence_em_h"] or 0))
    cont = {"candidatos": len(plano), "preciso_enviar": sum(1 for p in plano if p["enviar"]), "preciso_digest": sum(1 for p in plano if p["agrupar"]),
            "info_resumo": sum(1 for p in plano if p["nivel"] == "info")}
    return {"somente_leitura": True, "bloqueios": bloqueios(ws), "contagens": cont, "itens": itens[:limite],
            "regra": "Plano consultivo: nada foi enviado nem agendado. Verifique cada item na fonte antes de cobrar ou agir."}
