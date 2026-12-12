"""Candidatos de alerta em MODO SOMBRA.

Este módulo NÃO envia nada: não importa WhatsApp, Pushover, e-mail, Central de Atenção nem rede.
Ele só registra em alert_candidate o que seria alertado, com:
  - nível da Central de Atenção: critico | preciso | info;
  - deduplicação por (operação, regra) + impressão digital material (mudança material = novo candidato);
  - janela de silêncio (repetição sem mudança material não vira candidato);
  - supressão de retroativos no backfill (exceto risco crítico ainda acionável, que fica como sombra);
  - supressão de retroativos FORA do backfill: achado novo ou alterado cuja operação não recebeu evidência
    disponível depois da execução anterior de alertas existe só por mudança de regra/versão, não por fato novo
    (fica 'suprimido_retroativo', salvo crítico ainda acionável);
  - texto neutro (ataca o problema, não pessoas) e dados bancários mascarados.
A ativação real exige autorização expressa do Valmont + adaptador próprio (fora da V1.1).
"""
import hashlib
import json
import os
from datetime import datetime, timedelta, timezone

from . import config, db, textnorm as tn

VERSION = "alertas-sombra-1.1.1"
LEVEL = {"critico": "critico", "acao_necessaria": "preciso", "informativo": "info"}
ESTADOS = ("sombra", "sombra_atualizado", "suprimido_backfill", "suprimido_retroativo", "silenciado_repeticao", "superado")
FORBIDDEN_IMPORTS = ("isis_alerta_critico", "isis_atencao", "isis_llm", "wa_audio_transcriber", "requests", "urllib", "socket")


def _h(*p):
    return hashlib.sha1("|".join(map(str, p)).encode()).hexdigest()[:16]


def _text(f, op):
    d = json.loads(f["detail_json"] or "{}")
    partes = [f"[{LEVEL.get(f['materiality'], 'info').upper()}] {op['title'] if op else 'Operação'}",
              f"Ponto: {f['title']}"]
    if f["rule_id"] == "titulo_aberto_com_desembolso_previo":
        partes.append(f"Título {d.get('titulo')} com previsão/vencimento {d.get('previsao_ou_vencimento')} "
                      f"({d.get('dias_ate_data')} dia(s)); desembolsos comprovados: {', '.join(d.get('desembolsos_comprovados') or []) or 'nenhum'}; "
                      f"relatados: {', '.join(d.get('desembolsos_so_relatados') or []) or 'nenhum'}.")
    elif f["rule_id"] == "diferenca_nominal_titulo_composicao":
        partes.append(f"Composição {d.get('composicao_reconstruida') or ''} x título {d.get('titulo_erp') or ''}: diferença a esclarecer "
                      "(pode ser câmbio, tarifa, tributo ou complemento; não é erro presumido).")
    if f["proposed_action"]:
        partes.append("Proposta: " + f["proposed_action"])
    partes.append("Fonte: Board Engelinhas (evidências na operação " + (op["id"] if op else "?") + ").")
    return tn.mask_bank_data("\n".join(partes))


def run(c, cfg, scope, backfill=False, now=None):
    if cfg["alertas"].get("modo") != "sombra":
        # V1.1: mesmo com arquivo de ativação, este módulo continua só registrando (adaptador de envio não existe).
        pass
    now = now or db.now_utc()
    now_dt = datetime.strptime(now[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    silence = timedelta(hours=float(cfg["alertas"].get("janela_silencio_h") or 24))
    today_local = tn.to_local(now).date()
    prev_run = db.get_meta(c, f"alertas_ultima_execucao_{scope}")
    if prev_run is None:  # bancos anteriores à 1.1.1: última execução registrada nos próprios candidatos
        prev_run = c.execute("SELECT max(last_utc) FROM alert_candidate WHERE scope=?", (scope,)).fetchone()[0]
    stats = {"novos": 0, "atualizados": 0, "repetidos_silenciados": 0, "suprimidos_backfill": 0, "suprimidos_retroativos": 0, "superados": 0,
             "por_nivel": {"critico": 0, "preciso": 0, "info": 0}, "enviados": 0, "modo": "sombra"}
    ops = {r["id"]: dict(r) for r in c.execute("SELECT id, title, status, last_evidence_utc FROM operation WHERE scope=?", (scope,))}
    live = set()
    c.execute("BEGIN")
    try:
        for f in c.execute("SELECT * FROM finding WHERE scope=? AND state='aberto' ORDER BY id", (scope,)).fetchall():
            f = dict(f)
            lvl = LEVEL.get(f["materiality"], "info")
            aid = "ALR-" + _h(scope, f["operation_id"], f["rule_id"], f["id"])
            live.add(aid)
            op = ops.get(f["operation_id"])
            text = _text(f, op)
            mfp = f["fingerprint"]
            prev = c.execute("SELECT * FROM alert_candidate WHERE id=?", (aid,)).fetchone()
            d = json.loads(f["detail_json"] or "{}")
            acionavel = True
            if d.get("previsao_ou_vencimento"):
                try:
                    acionavel = datetime.strptime(d["previsao_ou_vencimento"], "%Y-%m-%d").date() >= today_local
                except ValueError:
                    pass
            retro = bool(prev_run and op and (op.get("last_evidence_utc") or "") <= prev_run)
            if prev is None:
                if backfill and not (lvl == "critico" and acionavel):
                    state = "suprimido_backfill"
                    stats["suprimidos_backfill"] += 1
                elif retro and not (lvl == "critico" and acionavel):
                    state = "suprimido_retroativo"
                    stats["suprimidos_retroativos"] += 1
                else:
                    state = "sombra"
                    stats["novos"] += 1
                    stats["por_nivel"][lvl] += 1
                c.execute("""INSERT INTO alert_candidate(id, scope, operation_id, finding_id, rule_id, level, title, text, state, material_fp,
                             first_utc, last_utc, occurrences, receipt) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,1,NULL)""",
                          (aid, scope, f["operation_id"], f["id"], f["rule_id"], lvl, f["title"], text, state, mfp, now, now))
            elif prev["material_fp"] != mfp:
                keep = lvl == "critico" and acionavel
                state = ("suprimido_backfill" if backfill and not keep else
                         "suprimido_retroativo" if retro and not keep else "sombra_atualizado")
                stats[{"sombra_atualizado": "atualizados", "suprimido_backfill": "suprimidos_backfill",
                       "suprimido_retroativo": "suprimidos_retroativos"}[state]] += 1
                if state == "sombra_atualizado":
                    stats["por_nivel"][lvl] += 1
                c.execute("""UPDATE alert_candidate SET level=?, title=?, text=?, state=?, material_fp=?, last_utc=?, occurrences=occurrences+1
                             WHERE id=?""", (lvl, f["title"], text, state, mfp, now, aid))
            else:
                last = datetime.strptime(prev["last_utc"][:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
                if now_dt - last < silence:
                    stats["repetidos_silenciados"] += 1
                else:
                    c.execute("UPDATE alert_candidate SET last_utc=? WHERE id=?", (now, aid))
                    stats["repetidos_silenciados"] += 1
        for r in c.execute("SELECT id FROM alert_candidate WHERE scope=? AND state NOT IN ('superado')", (scope,)).fetchall():
            if r["id"] not in live:
                c.execute("UPDATE alert_candidate SET state='superado', last_utc=? WHERE id=?", (now, r["id"]))
                stats["superados"] += 1
        db.set_meta(c, f"alertas_ultima_execucao_{scope}", now)
        c.execute("COMMIT")
    except Exception:
        c.execute("ROLLBACK")
        raise
    _write_outbox(c, scope, now)
    return stats


def rebaseline(c, cfg, scope, now=None):
    """Linha de base antes da ativação (ou após troca de versão de regras): candidatos vivos em sombra que NÃO são
    crítico ainda acionável passam a 'suprimido_retroativo'. Só UPDATE de estado; nada é apagado nem enviado."""
    now = now or db.now_utc()
    today_local = tn.to_local(now).date()
    n = {"rebaixados_para_retroativo": 0, "mantidos_critico_acionavel": 0}
    c.execute("BEGIN")
    try:
        for r in c.execute("""SELECT a.id, a.level, f.detail_json FROM alert_candidate a LEFT JOIN finding f ON f.id=a.finding_id
                              WHERE a.scope=? AND a.state IN ('sombra','sombra_atualizado')""", (scope,)).fetchall():
            d = json.loads(r["detail_json"] or "{}")
            acionavel = True
            if d.get("previsao_ou_vencimento"):
                try:
                    acionavel = datetime.strptime(d["previsao_ou_vencimento"], "%Y-%m-%d").date() >= today_local
                except ValueError:
                    pass
            if r["level"] == "critico" and acionavel:
                n["mantidos_critico_acionavel"] += 1
                continue
            c.execute("UPDATE alert_candidate SET state='suprimido_retroativo', last_utc=? WHERE id=?", (now, r["id"]))
            n["rebaixados_para_retroativo"] += 1
        db.set_meta(c, f"alertas_ultima_execucao_{scope}", now)
        db.set_meta(c, f"alertas_linha_de_base_{scope}", now)
        c.execute("COMMIT")
    except Exception:
        c.execute("ROLLBACK")
        raise
    _write_outbox(c, scope, now)
    return n


def _write_outbox(c, scope, now):
    """Fila de SAÍDA SIMULADA (arquivo local). Nenhum processo lê esta fila na V1.1."""
    rows = [dict(r) for r in c.execute("""SELECT id, operation_id, rule_id, level, title, text, state, first_utc, last_utc
                                          FROM alert_candidate WHERE scope=? AND state IN ('sombra','sombra_atualizado')
                                          ORDER BY CASE level WHEN 'critico' THEN 0 WHEN 'preciso' THEN 1 ELSE 2 END, id""", (scope,))]
    os.makedirs(os.path.join(config.STATE, "sombra"), exist_ok=True)
    path = os.path.join(config.STATE, "sombra", f"outbox_alertas_{scope}.json")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"gerado_em": now, "modo": "sombra", "enviado": False,
                   "aviso": "Nada aqui foi enviado. Fila simulada para homologação.", "candidatos": rows}, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)
    return path
