#!/usr/bin/env python3
"""Fechamento do dia (ideia 3, Valmont 31/10/2026). Versão em texto, sem modelo e sem custo.
Mostra o que vence hoje, o que vence amanhã e o que está esperando você. Uso: --agora imprime, sem enviar."""
import sqlite3, sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
sys.path.insert(0, "/root/.openclaw/workspace/tools")
TZ = ZoneInfo("America/Sao_Paulo")
PAINEL = "/root/isis-task-panel/data/tasks.sqlite3"


def montar(agora=None):
    agora = agora or datetime.now(TZ)
    hoje = agora.date().isoformat()
    amanha = (agora + timedelta(days=1)).date().isoformat()
    c = sqlite3.connect(f"file:{PAINEL}?mode=ro", uri=True)
    def lista(dia):
        return c.execute("select id, substr(title,1,80) from tasks where status not in ('concluida','cancelada') and substr(due_at,1,10)=? order by due_at", (dia,)).fetchall()
    venc_hoje, venc_amanha = lista(hoje), lista(amanha)
    esperando = c.execute("select count(*) from tasks where status='aguardando_valmont' and status not in ('concluida','cancelada')").fetchone()[0]
    c.close()
    linhas = [f"🌙 Fechamento de {agora:%d/%m}"]
    linhas.append(f"Vence hoje: {len(venc_hoje)}" + ("" if not venc_hoje else ""))
    linhas += [f"• #{i} {t}" for i, t in venc_hoje[:8]] or ["• nada"]
    linhas.append(f"Vence amanhã: {len(venc_amanha)}")
    linhas += [f"• #{i} {t}" for i, t in venc_amanha[:8]] or ["• nada"]
    linhas.append(f"Esperando você decidir: {esperando} tarefa(s)")
    try:  # PCR-V1.0: seção condicional "Retornos pessoais" (só leitura; sem item ou com falha, saída idêntica à anterior)
        import isis_pcr_retornos as _pcr
        linhas += _pcr.secao(agora)
    except Exception:
        pass
    return "\n".join(linhas)


if __name__ == "__main__":
    print(montar())
