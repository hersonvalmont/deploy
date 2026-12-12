"""Relatórios diário e semanal DETERMINÍSTICOS (Markdown + JSON), sem LLM e sem envio (V1.1.1).

Cada operação relevante vira uma reconstrução executiva: composição financeira, cronologia (data do fato x data em que
se soube), mudanças de estado reconstruídas pelas evidências, divergências, impacto, limitações e ações necessárias.
Também lista as obrigações que só aparecem em documentos-coleção (listas do ERP, autorizações bancárias, planilha de
caixa) sem operação individual, e a cobertura documental incompleta do período, sem inferir o que não foi lido.
Mesma base + mesmo corte => mesmo conteúdo (hash em report_run). Entrega desligada (modo sombra).
Linguagem neutra: descreve problemas e evidências, nunca culpa pessoas; autores de mensagens não são citados.
"""
import argparse
import hashlib
import json
import os
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

from . import __version__, config, db, textnorm as tn
from .claims import claims_desatualizadas, rules_version as claims_rules_version
from .correlate import ERP_DOCS, TRANSFER_DOCS
from .query import _compute, _load_ops, _mask, connect_ro, cobertura

MAT_ORDER = {"critico": 0, "acao_necessaria": 1, "informativo": 2}
MAT_LABEL = {"critico": "CRÍTICO", "acao_necessaria": "PRECISO DE AÇÃO", "informativo": "INFORMATIVO"}
DECISOES_PENDENTES_SISTEMA = [
    "Horário e canal dos relatórios (diário/semanal): não definidos; entrega desligada.",
    "Canal/níveis de alerta na Central de Atenção: não autorizados; alertas apenas em sombra.",
    "Teto de materialidade monetária para alerta: proposta configurável, sem valor aprovado.",
    "Fontes autorizadas de extrato bancário/exportação Omie para conciliação: nenhuma importada.",
]
LIMITE_DETALHE = {"diario": 10, "semanal": 20}
TOTAL_LINE = __import__("re").compile(r"\b(saldo|total|subtotal|soma|somat[oó]rio)\b")
LIST_KINDS = ("lista_titulos_erp", "lista_autorizacoes_bancarias", "planilha_caixa")
LIST_LABEL = {"lista_titulos_erp": "lista de títulos do ERP", "lista_autorizacoes_bancarias": "lista de autorizações bancárias",
              "planilha_caixa": "planilha de caixa"}
DOC_STATE = {"contrato_cambio": "câmbio contratado (documento)", "proforma_invoice": "obrigação documentada pelo fornecedor",
             "commercial_invoice": "obrigação documentada pelo fornecedor", "solicitacao_numerario": "numerário solicitado (documento)",
             "boleto": "boleto emitido", "guia_tributo": "guia emitida", "nota_fiscal": "nota fiscal emitida",
             "contrato": "contrato documentado", "orcamento": "orçamento documentado", "mensagem_valor": "informado em mensagem",
             "lista_titulos_erp_item": "lançado no ERP (item de lista)", "planilha_caixa_item": "previsto na planilha de caixa",
             "extrato_bancario_item": "visto em imagem de extrato", "lista_autorizacoes_bancarias": "pendente de autorização no banco",
             "lista_autorizacoes_bancarias_item": "pendente de autorização no banco (item de lista)",
             "mensagem_valor_item": "citado em mensagem com vários itens"}
for _k in TRANSFER_DOCS:
    DOC_STATE[_k] = "transferência comprovada por documento"
for _k in ERP_DOCS:
    DOC_STATE.setdefault(_k, "lançado no ERP")
LACUNA_ACAO = {"conciliacao_nao_verificada": "Autorizar a importação de extrato bancário/exportação do ERP para conciliar (decisão de configuração).",
               "conciliacao_ambigua": "Decidir manualmente qual lançamento do extrato/ERP corresponde ao componente (há mais de um possível).",
               "conciliacao_parcial": "Completar a conciliação dos componentes restantes com extrato/ERP.",
               "midia_ausente": "Reenviar ao grupo o arquivo original, se for relevante para a operação; nada foi inferido dele.",
               "midia_nao_suportado": "Enviar o documento em PDF ou imagem legível; o formato atual não é lido pelo motor.",
               "midia_ilegivel": "Enviar versão legível do documento; a leitura atual não sustenta conclusão."}


def _period(kind, ate):
    end = tn.parse_iso_any(ate) if ate else db.now_utc()
    end_dt = datetime.strptime(end[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    start_dt = end_dt - (timedelta(days=1) if kind == "diario" else timedelta(days=7))
    return start_dt.strftime("%Y-%m-%dT%H:%M:%SZ"), end


def _dbr(d):
    """AAAA-MM-DD -> DD/MM/AAAA (sem inventar: valor ausente fica 'sem data')."""
    if not d:
        return "sem data"
    d = str(d)[:10]
    return f"{d[8:10]}/{d[5:7]}/{d[:4]}" if len(d) == 10 and d[4] == "-" else d


def _brl_max(op):
    return max((cp["valor_minor"] for cp in op.get("componentes", []) if cp.get("moeda") == "BRL"), default=0)


def _money_refs(detail):
    out = []
    for k in ("titulo", "valor", "titulo_erp", "composicao_reconstruida", "diferenca", "valor_instruido", "valor_documento"):
        v = detail.get(k) if isinstance(detail, dict) else None
        if isinstance(v, str) and ("R$" in v or "US$" in v):
            out.append(f"{k.replace('_', ' ')} {v}")
    if isinstance(detail, dict) and detail.get("previsao_ou_vencimento"):
        dd = detail.get("dias_ate_data")
        quando = "" if dd is None else (f", em {dd} dia(s)" if dd >= 0 else f", vencido há {-dd} dia(s)")
        out.append(f"vencimento/previsão {_dbr(detail['previsao_ou_vencimento'])}{quando}")
    return out


def _estado_componente(cp):
    st = cp["situacao"]
    if cp["papel"] == "titulo_erp":
        e = "baixado no ERP" if st.get("baixado") else "lançado no ERP, sem baixa"
        return e + ("; pagamento mencionado em relato (não comprovado)" if st.get("transferencia_relatada") else "")
    for k, label in (("conciliado", "conciliado com extrato/ERP importado"), ("liquidacao_verificada", "liquidação verificada"),
                     ("transferencia_comprovada", "transferência comprovada"), ("transferencia_relatada", "transferência só relatada"),
                     ("agendado", "agendado/pendente no banco"), ("autorizado", "autorizado"), ("lancado", "lançado no ERP"),
                     ("instruido", "instruído"), ("documentado", "documentado")):
        if st.get(k):
            return label
    return "informado"


def _reconstrucao(op, start, end, queue_by_op):
    mid2orig = {e["mid"]: e["origem_id"] for e in op.get("evidencias", [])}
    comps = []
    estados = []
    for cp in op.get("componentes", []):
        st = {k: v for k, v in cp["situacao"].items() if v}
        conc = cp.get("conciliacao") or []
        cand = cp.get("conciliacao_candidatas") or []
        comps.append({"papel": cp["papel"], "valor": cp["valor_fmt"], "cambio": (cp.get("cambio") or {}).get("valor_fmt"),
                      "tarifa": tn.fmt_brl(cp["tarifa_brl_minor"]) if cp.get("tarifa_brl_minor") else None,
                      "estado": _estado_componente(cp), "estados_verdadeiros": sorted(st),
                      "datas": cp.get("datas") or {}, "previsto_em_planilha_msgs": cp.get("previsto_em_planilha") or [],
                      "conciliacao": "conciliado" if conc else ("candidata (decisão humana)" if cand else "não verificada"),
                      "vetos_de_conciliacao": [v.get("motivo") for v in (cp.get("conciliacao_vetada") or [])][:3]})
        seen = set()
        for ev in sorted(cp.get("evidencias", []), key=lambda e: (e.get("disponivel_em") or "", e.get("mid") or 0)):
            label = DOC_STATE.get(ev.get("tipo"), f"evidência {ev.get('tipo')}")
            if ev.get("nivel") == "colecao_so_valor":
                label = f"valor igual em {LIST_LABEL.get(str(ev.get('tipo'))[:-5], ev.get('tipo'))}, sem contraparte confirmada na linha (não comprova)"
            if label in seen:
                continue
            seen.add(label)
            quando = ev.get("disponivel_em") or ""
            estados.append({"componente": cp["valor_fmt"], "estado": label, "conhecido_em": quando,
                            "mensagem": mid2orig.get(ev.get("mid")), "no_periodo": start < quando <= end,
                            "nivel": ev.get("nivel")})
    estados.sort(key=lambda x: (x["conhecido_em"], x["componente"], x["estado"]))
    crono = []
    for ev in sorted(op.get("eventos", []), key=lambda e: ((e.get("data_efetiva") or e.get("conhecido_em") or "")[:10],
                                                            e.get("conhecido_em") or "", e.get("mensagem") or 0)):
        crono.append({"data_do_fato": ev.get("data_efetiva"), "conhecido_em": ev.get("conhecido_em"), "tipo": ev.get("tipo"),
                      "resumo": ev.get("resumo"), "nivel": ev.get("nivel"), "mensagem": ev.get("mensagem"),
                      "fato_antes_do_conhecimento_dias": _gap_days(ev.get("data_efetiva"), ev.get("conhecido_em"))})
    forca = Counter(e["forca"] for e in op.get("evidencias", []))
    docs = sorted({e["origem_id"] for e in op.get("evidencias", []) if e["forca"] == "forte"})
    diverg = [{"regra": ch["regra"], "resultado": ch["resultado"], "base": ch.get("base")}
              for ch in op.get("checagens", []) if ch.get("resultado") not in ("confere", "ok")]
    impacto, acoes = [], []
    for a in sorted(op.get("achados", []), key=lambda a: (MAT_ORDER.get(a["materialidade"], 9), a["regra"])):
        if a["materialidade"] in ("critico", "acao_necessaria"):
            impacto.append({"materialidade": a["materialidade"], "achado": a["titulo"], "referencias": _money_refs(a.get("detalhe") or {}),
                            "ressalva": (a.get("detalhe") or {}).get("ressalva") if isinstance(a.get("detalhe"), dict) else None})
        if a.get("acao_proposta") and a["acao_proposta"] not in acoes:
            acoes.append(a["acao_proposta"])
    limit = []
    for g in op.get("lacunas", []):
        limit.append(f"{g['tipo']}: {g.get('motivo', '')}".strip(": "))
        # a falta de extrato/ERP autorizados é decisão de configuração (seção própria), não ação por operação
        if g["tipo"] != "conciliacao_nao_verificada" and LACUNA_ACAO.get(g["tipo"]) and LACUNA_ACAO[g["tipo"]] not in acoes:
            acoes.append(LACUNA_ACAO[g["tipo"]])
    for cp in op.get("componentes", []):
        st = cp["situacao"]
        if st.get("transferencia_relatada") and not st.get("transferencia_comprovada"):
            limit.append(f"{cp['valor_fmt']}: pagamento só relatado em mensagem/áudio, sem comprovante documental")
    if not op.get("dimensoes", {}).get("integralmente_conciliada") and not any(
            g["tipo"].startswith("conciliacao_") for g in op.get("lacunas", [])):
        limit.append("conciliação integral não verificada")
    ents = [e for e in op.get("entidades", []) if e.get("entidade")]
    return {"id": op["id"], "titulo": op["titulo"], "natureza": op["natureza"], "status": op["status"],
            "contraparte": {"entidades": ents[:6], "sem_entidade_documental": not ents},
            "composicao": comps, "cronologia": crono[:40], "mudancas_de_estado": estados[:40],
            "mudancas_no_periodo": [x for x in estados if x["no_periodo"]][:20],
            "evidencias": {"total": len(op.get("evidencias", [])), "por_forca": dict(sorted(forca.items())),
                           "mensagens_objeto": docs[:20]},
            "divergencias": diverg, "impacto": impacto, "limitacoes": limit, "acoes_necessarias": acoes,
            "vinculos_candidatos_nao_fundidos": queue_by_op.get(op["id"], [])[:6]}


def _gap_days(d, known):
    try:
        a = datetime.strptime(str(d)[:10], "%Y-%m-%d")
        b = datetime.strptime(str(known)[:10], "%Y-%m-%d")
        return (b - a).days
    except (TypeError, ValueError):
        return None


def _list_items(c, scope, start, end, ops):
    """Obrigações vistas só em documentos-coleção do período (linha a linha), marcando as já ligadas a uma operação."""
    linked, so_valor = defaultdict(set), defaultdict(set)
    for op in ops:
        for e in op.get("evidencias", []):
            if "documento-coleção" in (e.get("motivo") or "") and "sem contraparte confirmada" not in (e.get("motivo") or ""):
                linked[e["mid"]].add((e["motivo"], op["id"]))
            elif "documento-coleção" in (e.get("motivo") or ""):
                so_valor[e["mid"]].add((e["motivo"], op["id"]))
    rows = c.execute(f"""SELECT DISTINCT cl.source_message_id mid, cl.role kind, m.origin_row_id, m.available_at_utc
                         FROM claim cl JOIN source_message m ON m.id=cl.source_message_id
                         WHERE cl.scope=? AND cl.rule_version=? AND cl.field='tipo_documento'
                           AND cl.role IN ({','.join('?' * len(LIST_KINDS))}) AND m.origin_state='presente'
                           AND m.available_at_utc>? AND m.available_at_utc<=? ORDER BY m.available_at_utc, m.id""",
                     (scope, claims_rules_version(), *LIST_KINDS, start, end)).fetchall()
    out = []
    seen_prev = {}
    for r in rows:
        units = {u["id"]: u["text"] or "" for u in c.execute("SELECT id, text FROM text_unit WHERE source_message_id=?", (r["mid"],))}
        cls = [dict(x) for x in c.execute("""SELECT text_unit_id, field, role, value_norm, amount_minor, currency, span_start, status
                                             FROM claim WHERE source_message_id=? AND rule_version=? AND field IN ('valor','parte')""",
                                          (r["mid"], claims_rules_version()))]
        items, seen = [], set()
        for v in sorted((x for x in cls if x["field"] == "valor" and x["amount_minor"] and x["amount_minor"] > 0
                         and x["status"] in ("extraida", "validada")
                         and x["role"].split("|")[0] not in ("saldo_bancario", "valor_aproximado", "total", "total_geral", "subtotal")),
                        key=lambda x: (x["text_unit_id"], x["span_start"] or 0)):
            txt = units.get(v["text_unit_id"], "")
            s = v["span_start"] or 0
            lo, hi = txt.rfind("\n", 0, s) + 1, txt.find("\n", s)
            hi = len(txt) if hi < 0 else hi
            line = " ".join(txt[lo:hi].split())
            if TOTAL_LINE.search(line.lower()):
                continue  # saldo, total ou soma da própria lista não é obrigação
            key = (v["currency"], v["amount_minor"], line)
            if key in seen:
                continue
            seen.add(key)
            parts = sorted({p["value_norm"] for p in cls if p["field"] == "parte" and p["text_unit_id"] == v["text_unit_id"]
                            and lo <= (p["span_start"] or -1) < hi and p["value_norm"]})
            fmt = tn.fmt_brl(v["amount_minor"], v["currency"] or "BRL")
            ops_l = sorted({oid for why, oid in linked.get(r["mid"], ()) if fmt in why})
            ops_v = sorted({oid for why, oid in so_valor.get(r["mid"], ()) if fmt in why})
            ik = (r["kind"], v["currency"], v["amount_minor"], tuple(parts[:2]))
            items.append({"valor": fmt, "contraparte_na_linha": parts[:2], "linha": line[:160], "operacoes": ops_l,
                          "mesmo_valor_em_operacao_sem_contraparte_na_linha": ops_v,
                          "ja_listado_na_msg": seen_prev.get(ik) if seen_prev.get(ik) != r["origin_row_id"] else None})
            seen_prev.setdefault(ik, r["origin_row_id"])
        if items:
            out.append({"mensagem": r["origin_row_id"], "tipo": r["kind"], "rotulo": LIST_LABEL.get(r["kind"], r["kind"]),
                        "disponivel_em": r["available_at_utc"], "itens": len(items),
                        "n_itens_sem_operacao": sum(1 for i in items if not i["operacoes"] and not i["ja_listado_na_msg"]),
                        "itens_sem_operacao": [i for i in items if not i["operacoes"] and not i["ja_listado_na_msg"]][:25],
                        "itens_repetidos_de_lista_anterior": sum(1 for i in items if not i["operacoes"] and i["ja_listado_na_msg"]),
                        "itens_ligados": sum(1 for i in items if i["operacoes"])})
    return out


def _cobertura_periodo(c, scope, start, end, ops):
    rows = c.execute("""SELECT o.availability, count(*) n FROM source_message m JOIN document_occurrence o ON o.source_message_id=m.id
                        WHERE m.scope=? AND m.media_type IS NOT NULL AND m.available_at_utc>? AND m.available_at_utc<=?
                        GROUP BY 1 ORDER BY 1""", (scope, start, end)).fetchall()
    disp = {r["availability"]: r["n"] for r in rows}
    sem_ocorr = c.execute("""SELECT count(*) FROM source_message m WHERE m.scope=? AND m.media_type IS NOT NULL AND m.available_at_utc>?
                             AND m.available_at_utc<=? AND NOT EXISTS (SELECT 1 FROM document_occurrence o WHERE o.source_message_id=m.id)""",
                          (scope, start, end)).fetchone()[0]
    if sem_ocorr:
        disp["sem_registro_de_arquivo"] = sem_ocorr
    afetadas = sorted({op["id"] for op in ops for g in op.get("lacunas", []) if g["tipo"].startswith("midia_")})
    return {"midias_por_disponibilidade": dict(sorted(disp.items())), "operacoes_com_midia_faltante": afetadas[:40],
            "regra": "mídia ausente, ilegível ou não suportada não gera informação: nenhum valor, data ou parte é inferido dela"}


def build(c, scope, kind="diario", ate=None, cfg=None):
    start, end = _period(kind, ate)
    ops = _compute(c, scope, end, cfg) if ate else _load_ops(c, scope)
    ops = [o for o in ops if not str(o.get("natureza", "")).startswith("tema_")] + \
          [o for o in ops if str(o.get("natureza", "")).startswith("tema_")]
    n_msgs = c.execute("SELECT count(*) FROM source_message WHERE scope=? AND available_at_utc>? AND available_at_utc<=?",
                       (scope, start, end)).fetchone()[0]
    n_media = c.execute("SELECT count(*) FROM source_message WHERE scope=? AND media_type IS NOT NULL AND available_at_utc>? AND available_at_utc<=?",
                        (scope, start, end)).fetchone()[0]
    novas = [o for o in ops if start < (o.get("primeira_evidencia") or "") <= end]
    nov_ids = {o["id"] for o in novas}
    atualizadas = [o for o in ops if o["id"] not in nov_ids and start < (o.get("ultima_evidencia") or "") <= end]
    upd_ids = {o["id"] for o in atualizadas}
    excecoes = []
    for o in ops:
        for a in o.get("achados", []):
            recente = o["id"] in nov_ids or o["id"] in upd_ids
            if a["materialidade"] in ("critico", "acao_necessaria") or (recente and a["materialidade"] == "informativo"):
                excecoes.append({"operacao": o["id"], "titulo_operacao": o["titulo"], "regra": a["regra"], "materialidade": a["materialidade"],
                                 "titulo": a["titulo"], "acao_proposta": a.get("acao_proposta"), "recente": recente})
    excecoes.sort(key=lambda x: (MAT_ORDER.get(x["materialidade"], 9), not x["recente"], x["operacao"], x["regra"]))
    decisoes = [e for e in excecoes if e["materialidade"] in ("critico", "acao_necessaria")]
    # fila de ambiguidades: estado atual (só quando o relatório é do estado atual; com --ate a fila não é reconstruível)
    queue_by_op, fila = defaultdict(list), None
    if not ate:
        rows = [dict(r) for r in c.execute("SELECT kind, subject, detail_json FROM ambiguity_queue WHERE scope=? AND state='aberta'"
                                           " ORDER BY kind, subject", (scope,))]
        for r in rows:
            if r["kind"] == "vinculo_candidato":
                a_, _, b_ = r["subject"].partition(" x ")
                motivo = json.loads(r["detail_json"]).get("motivo", "")
                queue_by_op[a_].append({"com": b_, "motivo": motivo[:200]})
                queue_by_op[b_].append({"com": a_, "motivo": motivo[:200]})
        fila = {"abertas_por_tipo": dict(Counter(r["kind"] for r in rows)),
                "identidade_para_decidir": [{"tipo": r["kind"], "assunto": r["subject"]} for r in rows
                                            if r["kind"] in ("nome_com_varios_cnpj", "cnpj_com_nomes_divergentes",
                                                             "grafia_semelhante_cnpj_diferente", "possivel_mesma_contraparte")][:30]}
    mat_rank = {o["id"]: min((MAT_ORDER.get(a["materialidade"], 9) for a in o.get("achados", [])
                              if a["materialidade"] in ("critico", "acao_necessaria")), default=9) for o in ops}
    relevantes = [o for o in ops if mat_rank[o["id"]] < 9 or o["id"] in nov_ids or o["id"] in upd_ids]
    relevantes = [o for o in relevantes if not str(o.get("natureza", "")).startswith("tema_")]
    relevantes.sort(key=lambda o: (mat_rank[o["id"]], 0 if o["id"] in nov_ids | upd_ids else 1, -_brl_max(o), o["id"]))
    lim = LIMITE_DETALHE.get(kind, 10)
    recon = [_reconstrucao(o, start, end, queue_by_op) for o in relevantes[:lim]]
    compactas = [{"id": o["id"], "titulo": o["titulo"], "componentes": [f"{cp['valor_fmt']} ({_estado_componente(cp)})"
                                                                        for cp in o.get("componentes", [])][:4]}
                 for o in relevantes[lim:]][:60]
    desatualizadas = claims_desatualizadas(c, scope)
    listas = [] if desatualizadas else _list_items(c, scope, start, end, ops)
    cov = cobertura(c, scope)["dados"]
    covp = _cobertura_periodo(c, scope, start, end, ops)
    crit = [e for e in excecoes if e["materialidade"] == "critico"]
    resumo_exec = []
    if desatualizadas:
        resumo_exec.append("AVISO: claims de versão anterior à vigente (código ou configuração privada mudou); rode o comando claims"
                           " e a correlação antes de usar este relatório. Itens de listas não avaliados.")
    if crit:
        resumo_exec.append(f"{len(crit)} exceção(ões) CRÍTICA(S) aberta(s): " + "; ".join(f"{e['titulo_operacao']}: {e['titulo']}" for e in crit[:3]) + ".")
    else:
        resumo_exec.append("Nenhuma exceção crítica aberta.")
    n_acao = sum(1 for e in excecoes if e["materialidade"] == "acao_necessaria")
    if n_acao:
        resumo_exec.append(f"{n_acao} ponto(s) pedem ação de quem tem alçada (detalhes nas reconstruções).")
    resumo_exec.append(f"{len(novas)} operação(ões) nova(s) e {len(atualizadas)} atualizada(s) no período; "
                       f"{sum(1 for o in novas if 'não identificada' in o['titulo'])} nova(s) sem contraparte final identificada.")
    soltos = sum(x["n_itens_sem_operacao"] for x in listas)
    if soltos:
        resumo_exec.append(f"{soltos} item(ns) de listas (ERP/banco/planilha) do período sem operação individual: verificar na seção própria.")
    falt = sum(v for k, v in covp["midias_por_disponibilidade"].items() if k != "disponivel")
    if falt:
        resumo_exec.append(f"{falt} mídia(s) do período sem leitura disponível; nada foi inferido delas.")
    resumo_exec.append("Conciliação bancária/ERP: não verificada (nenhum extrato ou exportação autorizado foi importado).")
    data = {"relatorio": kind, "escopo": scope, "periodo_inicio_utc": start, "periodo_fim_utc": end, "corte_conhecimento": end,
            "motor": __version__, "modo": "sombra (não enviado)", "resumo_executivo": resumo_exec,
            "resumo": {"mensagens_no_periodo": n_msgs, "midias_no_periodo": n_media, "operacoes_novas": len(novas),
                       "operacoes_atualizadas": len(atualizadas), "operacoes_total": len(ops),
                       "excecoes": dict(Counter(e["materialidade"] for e in excecoes)),
                       "reconstrucoes_detalhadas": len(recon), "itens_de_lista_sem_operacao": soltos},
            "excecoes": excecoes[:60],
            "reconstrucoes": recon,
            "outras_operacoes_relevantes": compactas,
            "operacoes_novas": [{"id": o["id"], "titulo": o["titulo"], "natureza": o["natureza"],
                                 "componentes": [cp["valor_fmt"] for cp in o.get("componentes", [])][:6]} for o in novas][:40],
            "operacoes_atualizadas": [{"id": o["id"], "titulo": o["titulo"]} for o in atualizadas][:40],
            "obrigacoes_em_listas": listas[:20], "claims_desatualizadas": desatualizadas,
            "fila_de_ambiguidades": fila,
            "decisoes_para_valmont": [f"{e['titulo_operacao']}: {e['titulo']} -> {e['acao_proposta']}" for e in decisoes][:20],
            "decisoes_de_configuracao_pendentes": DECISOES_PENDENTES_SISTEMA,
            "cobertura": {"total_mensagens": cov["total_mensagens"], "fechamento_100pct": cov["fechamento_100pct"],
                          "categorias": cov["categorias"], "periodo": covp},
            "limitacoes": ["Conciliação integral não verificada: sem extrato/ERP autorizados no motor.",
                           "Leituras OCR/áudio marcadas como inconclusivas não sustentam conclusão material.",
                           "Mídias ausentes, ilegíveis ou não suportadas não geram informação (nada é inferido).",
                           "Itens de listas sem operação individual não foram associados por valor isolado (regra de identidade).",
                           "Datas: 'data do fato' vem do documento; 'conhecido em' é quando a evidência chegou ao grupo.",
                           "Achados são hipóteses de controle com evidência; não indicam culpa de pessoas."]}
    return _mask(data)


def _md_recon(i, r):
    L = [f"### 3.{i} {r['titulo']} ({r['id']})", f"Natureza: {r['natureza']} | status: {r['status']} | evidências: {r['evidencias']['total']} "
         f"({', '.join(f'{k} {v}' for k, v in r['evidencias']['por_forca'].items())})"]
    ents = r["contraparte"]["entidades"]
    if ents:
        L.append("Contraparte com base documental: " + "; ".join(
            (e.get("nome") or "nome não ligado") + (f" (CNPJ {e['cnpj']})" if e.get("cnpj") else "") + f" [{e['base']}]" for e in ents[:4]))
    else:
        L.append("Contraparte: sem entidade com base documental (não inferida).")
    L.append("- Composição financeira:")
    for cp in r["composicao"]:
        extra = []
        if cp["cambio"]:
            extra.append(f"câmbio {cp['cambio']}")
        if cp["tarifa"]:
            extra.append(f"tarifa {cp['tarifa']}")
        for k, v in sorted(cp["datas"].items()):
            extra.append(f"{k} {_dbr(v)}")
        L.append(f"  - {cp['papel']}: {cp['valor']}" + (f" ({'; '.join(extra)})" if extra else "") +
                 f" - estado: {cp['estado']}; conciliação: {cp['conciliacao']}")
    if r["cronologia"]:
        L.append("- Cronologia (data do fato | conhecido em | evento):")
        for e in r["cronologia"][:12]:
            gap = e["fato_antes_do_conhecimento_dias"]
            L.append(f"  - {_dbr(e['data_do_fato'])} | {tn.fmt_local(e['conhecido_em']) if e['conhecido_em'] else 'sem registro'} | "
                     f"{e['tipo']}: {e['resumo']} [{e['nivel']}; msg {e['mensagem']}]" + (f" (soube-se {gap} dia(s) depois)" if gap and gap > 1 else ""))
        if len(r["cronologia"]) > 12:
            L.append(f"  - ... mais {len(r['cronologia']) - 12} evento(s) no JSON")
    if r["mudancas_de_estado"]:
        L.append("- Mudanças de estado reconstruídas pelas evidências:")
        for x in r["mudancas_de_estado"][:14]:
            L.append(f"  - {tn.fmt_local(x['conhecido_em']) if x['conhecido_em'] else 'sem data'}: {x['componente']} -> {x['estado']}"
                     + (" [no período]" if x["no_periodo"] else ""))
    if r["divergencias"]:
        L.append("- Divergências:")
        L += [f"  - {d['regra']}: {d['resultado']} - {d['base']}" for d in r["divergencias"]]
    if r["impacto"]:
        L.append("- Impacto:")
        for im in r["impacto"]:
            L.append(f"  - [{MAT_LABEL.get(im['materialidade'], im['materialidade'])}] {im['achado']}"
                     + (f" ({'; '.join(im['referencias'])})" if im["referencias"] else "")
                     + (f" Ressalva: {im['ressalva']}" if im.get("ressalva") else ""))
    if r["vinculos_candidatos_nao_fundidos"]:
        L.append("- Vínculos candidatos (não fundidos, decisão humana):")
        L += [f"  - com {v['com']}: {v['motivo']}" for v in r["vinculos_candidatos_nao_fundidos"][:3]]
    if r["limitacoes"]:
        L.append("- Limitações: " + "; ".join(r["limitacoes"]))
    if r["acoes_necessarias"]:
        L.append("- Ações necessárias (propostas; o motor não executa nada):")
        L += [f"  - {a}" for a in r["acoes_necessarias"]]
    return L


def to_markdown(d):
    L = [f"# Engelinhas - relatório {d['relatorio']} (modo sombra, não enviado)", "",
         f"Período: {tn.fmt_local(d['periodo_inicio_utc'])} a {tn.fmt_local(d['periodo_fim_utc'])} | corte de conhecimento: {tn.fmt_local(d['corte_conhecimento'])}",
         f"Motor {d['motor']}", "", "## 1. Resumo executivo"]
    L += [f"- {x}" for x in d["resumo_executivo"]]
    r = d["resumo"]
    L += [f"- Mensagens no período: {r['mensagens_no_periodo']} (mídias: {r['midias_no_periodo']}); operações acompanhadas: {r['operacoes_total']}",
          f"- Exceções: " + (", ".join(f"{MAT_LABEL.get(k, k)} {v}" for k, v in sorted(r["excecoes"].items(), key=lambda x: MAT_ORDER.get(x[0], 9))) or "nenhuma"),
          "", "## 2. Exceções (por materialidade)"]
    if not d["excecoes"]:
        L.append("- Nenhuma exceção no período.")
    for e in d["excecoes"]:
        L.append(f"- [{MAT_LABEL.get(e['materialidade'], e['materialidade'])}] {e['titulo_operacao']} ({e['operacao']}): {e['titulo']}")
    L += ["", "## 3. Reconstruções executivas"]
    if not d["reconstrucoes"]:
        L.append("- Nenhuma operação relevante no período.")
    for i, rc in enumerate(d["reconstrucoes"], 1):
        L += _md_recon(i, rc) + [""]
    if d["outras_operacoes_relevantes"]:
        L.append("Outras operações relevantes (resumo):")
        L += [f"- {o['titulo']} ({o['id']}): {', '.join(o['componentes']) or 'sem valor consolidado'}" for o in d["outras_operacoes_relevantes"]]
    L += ["", "## 4. Operações novas e atualizadas"]
    L += [f"- NOVA: {o['titulo']} ({o['id']}): {', '.join(o['componentes']) or 'sem valor consolidado'}" for o in d["operacoes_novas"]]
    L += [f"- ATUALIZADA: {o['titulo']} ({o['id']})" for o in d["operacoes_atualizadas"]]
    if not d["operacoes_novas"] and not d["operacoes_atualizadas"]:
        L.append("- Nenhuma.")
    L += ["", "## 5. Obrigações vistas só em listas (ERP, autorizações bancárias, planilha de caixa)",
          "Itens sem operação individual não são associados por valor isolado; cada um precisa de documento próprio ou conferência."]
    if d.get("claims_desatualizadas"):
        L.append("- Não avaliado: claims de versão anterior à vigente (rode o comando claims).")
    elif not d["obrigacoes_em_listas"]:
        L.append("- Nenhuma lista no período.")
    for x in d["obrigacoes_em_listas"]:
        L.append(f"- {x['rotulo']} (msg {x['mensagem']}, {tn.fmt_local(x['disponivel_em'])}): {x['itens']} item(ns), "
                 f"{x['itens_ligados']} ligado(s) a operação, {x['n_itens_sem_operacao']} sem operação"
                 + (f", {x['itens_repetidos_de_lista_anterior']} repetido(s) de lista anterior" if x["itens_repetidos_de_lista_anterior"] else ""))
        for it in x["itens_sem_operacao"][:8]:
            L.append(f"  - {it['valor']}" + (f" - {', '.join(it['contraparte_na_linha'])}" if it["contraparte_na_linha"] else " - contraparte não lida na linha"))
        if x["n_itens_sem_operacao"] > 8:
            L.append(f"  - ... mais {x['n_itens_sem_operacao'] - 8} item(ns)" + (" (até 25 no JSON)" if x["n_itens_sem_operacao"] > 25 else " no JSON"))
    L += ["", "## 6. Fila de ambiguidades (decisão humana)"]
    f = d.get("fila_de_ambiguidades")
    if f is None:
        L.append("- Relatório com corte no passado: a fila só é mostrada no estado atual.")
    else:
        L.append("- Abertas por tipo: " + (", ".join(f"{k} {v}" for k, v in sorted(f["abertas_por_tipo"].items())) or "nenhuma"))
        for x in f["identidade_para_decidir"][:12]:
            L.append(f"  - {x['tipo']}: {x['assunto']}")
    L += ["", "## 7. Decisões para o Valmont"]
    L += [f"- {x}" for x in d["decisoes_para_valmont"]] or ["- Nenhuma decisão operacional pendente."]
    L += ["", "Configuração ainda não decidida:"] + [f"- {x}" for x in d["decisoes_de_configuracao_pendentes"]]
    cv = d["cobertura"]
    L += ["", "## 8. Cobertura documental",
          f"- Mensagens contabilizadas: {cv['total_mensagens']} (fechamento 100%: {'sim' if cv['fechamento_100pct'] else 'NÃO'})"]
    L += [f"- {k}: {v}" for k, v in cv["categorias"].items()]
    cp = cv["periodo"]
    L.append("- Mídias do período por disponibilidade: " + (", ".join(f"{k} {v}" for k, v in cp["midias_por_disponibilidade"].items()) or "nenhuma"))
    if cp["operacoes_com_midia_faltante"]:
        L.append(f"- Operações com mídia faltante: {', '.join(cp['operacoes_com_midia_faltante'][:12])}")
    L.append(f"- Regra: {cp['regra']}")
    L += ["", "## 9. Limitações"] + [f"- {x}" for x in d["limitacoes"]]
    return "\n".join(L) + "\n"


def write(c_rw, scope, d, md):
    os.makedirs(os.path.join(config.STATE, "relatorios"), exist_ok=True)
    tag = d["periodo_fim_utc"][:10]
    base = os.path.join(config.STATE, "relatorios", f"{d['relatorio']}_{scope}_{tag}")
    blob = json.dumps(d, ensure_ascii=False, sort_keys=True, indent=1)
    sha = hashlib.sha256(blob.encode()).hexdigest()
    for path, content in ((base + ".json", blob), (base + ".md", md)):
        with open(path + ".tmp", "w", encoding="utf-8") as fh:
            fh.write(content)
        os.replace(path + ".tmp", path)
    if c_rw is not None:
        c_rw.execute("""INSERT INTO report_run(scope, kind, period_start, period_end, knowledge_cutoff_utc, generated_utc, path_json, path_md,
                        stats_json, content_sha256, delivered) VALUES(?,?,?,?,?,?,?,?,?,?,0)""",
                     (scope, d["relatorio"], d["periodo_inicio_utc"], d["periodo_fim_utc"], d["corte_conhecimento"], db.now_utc(),
                      base + ".json", base + ".md", json.dumps(d["resumo"], ensure_ascii=False), sha))
        c_rw.commit()
    return {"json": base + ".json", "md": base + ".md", "sha256": sha, "entregue": False}


def main(argv=None):
    ap = argparse.ArgumentParser(prog="isis_engelinhas_intelligence report")
    ap.add_argument("tipo", nargs="?", default="diario", choices=["diario", "semanal"])
    ap.add_argument("--scope", default="engelinhas")
    ap.add_argument("--ate")
    ap.add_argument("--db")
    ap.add_argument("--gravar", action="store_true", help="grava arquivos e report_run (só no worker isolado)")
    a = ap.parse_args(argv)
    c = connect_ro(a.db)
    d = build(c, a.scope, a.tipo, a.ate)
    md = to_markdown(d)
    if a.gravar:
        out = write(db.connect(a.db), a.scope, d, md)
        print(json.dumps(out, ensure_ascii=False))
    else:
        sys.stdout.write(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
