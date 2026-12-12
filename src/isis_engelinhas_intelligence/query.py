"""Consultas SOMENTE LEITURA (contratos JSON estáveis). O banco do motor é aberto em mode=ro +
PRAGMA query_only: nenhuma consulta escreve. Reconstrução 'como se sabia em' recalcula em memória
com corte de conhecimento (available_at <= corte), sem usar evidência posterior.

Contratos (campo 'contrato' em toda resposta):
  buscar_operacoes/1, consultar_operacao/1, reconstruir_caso/1, pendencias_conciliacao/1,
  cobertura/1, saude/1   (relatorio_periodo/1 fica em report.py)
Saídas mascaram contas/agências/chaves/CPF.
"""
import argparse
import json
import os
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone

from . import __version__, config, db, textnorm as tn

CONTRACT_VERSION = "1"


def connect_ro(path=None):
    p = path or config.DB_PATH
    c = sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA query_only=ON")
    return c


def _mask(obj):
    if isinstance(obj, str):
        return tn.mask_bank_data(obj)
    if isinstance(obj, list):
        return [_mask(x) for x in obj]
    if isinstance(obj, dict):
        return {k: _mask(v) for k, v in obj.items()}
    return obj


def _meta(c, scope):
    last_ing = c.execute("SELECT max(first_ingested_utc), max(available_at_utc) FROM source_message WHERE scope=?", (scope,)).fetchone()
    last_job = c.execute("SELECT job, finished_utc, status FROM job_run WHERE finished_utc IS NOT NULL ORDER BY id DESC LIMIT 1").fetchone()
    corr = db.get_meta(c, f"ultima_correlacao_{scope}")
    now = datetime.now(timezone.utc)
    stale = None
    if last_ing[1]:
        age_h = (now - datetime.strptime(last_ing[1][:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)).total_seconds() / 3600
        stale = {"horas_desde_ultima_mensagem_disponivel": round(age_h, 1), "fonte_possivelmente_parada": age_h > 48}
    return {"motor": __version__, "escopo": scope, "ultima_ingestao_utc": last_ing[0], "ultima_mensagem_disponivel_utc": last_ing[1],
            "ultima_correlacao_utc": corr, "ultimo_job": dict(last_job) if last_job else None, "frescor_fonte": stale,
            "modo": "sombra"}


def _envelope(c, scope, contrato, data, **extra):
    out = {"contrato": f"{contrato}/{CONTRACT_VERSION}", "gerado_em_utc": db.now_utc(), "meta": _meta(c, scope)}
    out.update(extra)
    out["dados"] = _mask(data)
    return out


def _op_summary(op):
    return {"id": op["id"], "natureza": op["natureza"], "titulo": op["titulo"], "status": op["status"],
            "primeira_evidencia": op.get("primeira_evidencia"), "ultima_evidencia": op.get("ultima_evidencia"),
            "componentes": [{"papel": cp["papel"], "valor": cp["valor_fmt"], "cambio": (cp.get("cambio") or {}).get("valor_fmt"),
                             "situacao": {k: v for k, v in cp["situacao"].items() if v}} for cp in op.get("componentes", [])],
            "achados": [{"regra": a["regra"], "materialidade": a["materialidade"], "titulo": a["titulo"]} for a in op.get("achados", [])],
            "n_evidencias": len(op.get("evidencias", []))}


def _load_ops(c, scope):
    return [json.loads(r["summary_json"]) for r in
            c.execute("SELECT summary_json FROM operation WHERE scope=? AND status<>'superada' ORDER BY first_evidence_utc", (scope,))]


# ------------------------------------------------------------------ buscar_operacoes
def buscar_operacoes(c, scope, termo=None, valor=None, natureza=None, desde=None, ate=None, limite=20):
    ops = _load_ops(c, scope)
    hits = []
    mids_fts = set()
    if termo:
        q = " ".join(f'"{t}"' for t in re.findall(r"\w+", tn.strip_accents(termo)) if len(t) >= 2)
        if q:
            for r in c.execute("""SELECT tu.source_message_id FROM text_fts f JOIN text_unit tu ON tu.id=f.rowid
                                  WHERE text_fts MATCH ? AND tu.scope=? LIMIT 2000""", (q, scope)):
                mids_fts.add(r[0])
    vminor = None
    if valor:
        vminor, _ = tn.parse_amount(str(valor))
    for op in ops:
        score = 0
        if termo:
            t = tn.norm(termo)
            if t in tn.norm(op["titulo"]) or any(t in tn.norm(p) for p in op.get("partes", [])):
                score += 5
            n = sum(1 for e in op["evidencias"] if e["mid"] in mids_fts)
            score += min(n, 5)
            if score == 0:
                continue
        if vminor is not None:
            if not any(cp["valor_minor"] == vminor or (cp.get("cambio") or {}).get("valor_minor") == vminor for cp in op["componentes"]):
                continue
            score += 3
        if natureza and op["natureza"] != natureza:
            continue
        if desde and (op.get("ultima_evidencia") or "") < tn.parse_iso_any(desde):
            continue
        if ate and (op.get("primeira_evidencia") or "") > tn.parse_iso_any(ate):
            continue
        hits.append((score, op))
    hits.sort(key=lambda x: (-x[0], x[1].get("ultima_evidencia") or ""), reverse=False)
    return _envelope(c, scope, "buscar_operacoes", [dict(_op_summary(op), relevancia=s) for s, op in hits[:limite]],
                     criterios={"termo": termo, "valor": valor, "natureza": natureza, "desde": desde, "ate": ate},
                     total=len(hits))


# ------------------------------------------------------------------ consultar_operacao
def _origin_map(c):
    return {r[0]: r[1] for r in c.execute("SELECT id, origin_row_id FROM source_message")}


def _detail(c, op):
    om = _origin_map(c)
    snippets = {}
    for e in op["evidencias"][:80]:
        r = c.execute("SELECT author_name, ts_event_utc, media_type, substr(coalesce(text_original,''),1,240) t FROM source_message WHERE id=?",
                      (e["mid"],)).fetchone()
        if r:
            snippets[e["origem_id"]] = {"autor": r["author_name"], "quando": tn.fmt_local(r["ts_event_utc"]), "midia": r["media_type"],
                                        "texto": r["t"], "forca": e["forca"], "motivo": e["motivo"]}
    op = dict(op)
    op.pop("_vinculos", None)
    op["evidencias_detalhe"] = snippets
    return op


def consultar_operacao(c, scope, op_id, ate=None, cfg=None):
    if ate:
        res = _compute(c, scope, tn.parse_iso_any(ate), cfg)
        op = next((o for o in res if o["id"] == op_id), None)
        return _envelope(c, scope, "consultar_operacao", _detail(c, op) if op else None, corte_conhecimento=tn.parse_iso_any(ate),
                         encontrada=bool(op), aviso=None if op else "operação ainda não existia (ou tinha outra identidade) nesse corte")
    r = c.execute("SELECT summary_json, version, status, superseded_by FROM operation WHERE id=? AND scope=?", (op_id, scope)).fetchone()
    if not r:
        return _envelope(c, scope, "consultar_operacao", None, encontrada=False)
    op = json.loads(r["summary_json"])
    hist = [dict(x) for x in c.execute("SELECT version, knowledge_cutoff_utc, reason, created_utc FROM operation_version WHERE operation_id=? ORDER BY version", (op_id,))]
    return _envelope(c, scope, "consultar_operacao", _detail(c, op), versao=r["version"], status=r["status"],
                     substituida_por=r["superseded_by"], historico_versoes=hist, encontrada=True)


def _compute(c, scope, cutoff, cfg=None):
    from . import correlate, thematic
    cfg = cfg or config.load()
    res = correlate.compute(c, cfg, scope, cutoff)
    th = thematic.compute(c, cfg, scope, cutoff, used_mids={e["mid"] for op in res["operacoes"] for e in op["evidencias"]})
    return res["operacoes"] + th["operacoes"]


# ------------------------------------------------------------------ reconstruir_caso
def reconstruir_caso(c, scope, mensagem=None, valor=None, termo=None, ate=None, cfg=None):
    cutoff = tn.parse_iso_any(ate) if ate else None
    ops = _compute(c, scope, cutoff, cfg) if cutoff else _load_ops(c, scope)
    target = None
    if mensagem:
        target = [o for o in ops if any(int(e["origem_id"]) == int(mensagem) for e in o["evidencias"])]
    elif valor:
        v, _ = tn.parse_amount(str(valor))
        target = [o for o in ops if any(cp["valor_minor"] == v or (cp.get("cambio") or {}).get("valor_minor") == v for cp in o["componentes"])]
    elif termo:
        t = tn.norm(termo)
        target = [o for o in ops if t in tn.norm(o["titulo"]) or any(t in tn.norm(p) for p in o.get("partes", []))]
    target = target or []
    out = []
    for op in target[:5]:
        d = _detail(c, op)
        d["leitura_executiva"] = _executive_reading(op)
        out.append(d)
    return _envelope(c, scope, "reconstruir_caso", out, corte_conhecimento=cutoff or "atual",
                     regra_temporal="somente evidências com disponibilidade <= corte; data do evento != data de conhecimento",
                     encontrados=len(target))


def _executive_reading(op):
    comps = op.get("componentes", [])
    lines = []
    for cp in comps:
        st = cp["situacao"]
        if cp["papel"] == "titulo_erp":
            cam = ""
            estado = ("baixado no ERP" if st.get("baixado") else "lançado no ERP, SEM baixa") + \
                ("; pagamento mencionado em relato (não comprovado)" if st.get("transferencia_relatada") else "")
            lines.append(f"{cp['papel']}: {cp['valor_fmt']} - {estado}")
            continue
        estado = ("liquidação verificada" if st.get("liquidacao_verificada") else "transferência comprovada" if st.get("transferencia_comprovada")
                  else "transferência só relatada" if st.get("transferencia_relatada") else "agendada/pendente no banco" if st.get("agendado")
                  else "lançada no ERP" if st.get("lancado") else "instruída" if st.get("instruido") else "documentada" if st.get("documentado")
                  else "informada")
        cam = f" (câmbio {cp['cambio']['valor_fmt']})" if cp.get("cambio") else ""
        lines.append(f"{cp['papel']}: {cp['valor_fmt']}{cam} - {estado}")
    for ch in op.get("checagens", []):
        lines.append(f"checagem {ch['regra']}: {ch['resultado']} - {ch.get('base', '')}")
    for a in op.get("achados", []):
        lines.append(f"[{a['materialidade']}] {a['titulo']}")
    if op.get("dimensoes", {}).get("integralmente_conciliada"):
        lines.append("Conciliação integral: verificada contra extrato/ERP importados e autorizados.")
    else:
        motivo = next((g.get("motivo") for g in op.get("lacunas", []) if str(g.get("tipo", "")).startswith("conciliacao_")), None)
        lines.append("Conciliação integral: NÃO verificada" + (f" ({motivo})." if motivo else "."))
    return lines


# ------------------------------------------------------------------ pendências
def pendencias_conciliacao(c, scope):
    rows = [dict(r) for r in c.execute("""SELECT f.id, f.operation_id, f.rule_id, f.materiality, f.title, f.proposed_action, f.first_seen_utc,
                                          f.updated_utc, o.title op_title FROM finding f LEFT JOIN operation o ON o.id=f.operation_id
                                          WHERE f.scope=? AND f.state='aberto'
                                          ORDER BY CASE f.materiality WHEN 'critico' THEN 0 WHEN 'acao_necessaria' THEN 1 ELSE 2 END, f.updated_utc DESC""",
                                       (scope,))]
    amb = [dict(r) for r in c.execute("SELECT id, kind, subject, detail_json, state FROM ambiguity_queue WHERE scope=? AND state='aberta'", (scope,))]
    return _envelope(c, scope, "pendencias_conciliacao", {"achados": rows, "ambiguidades": amb},
                     contagem=dict(Counter(r["materiality"] for r in rows)))


# ------------------------------------------------------------------ entidades
def entidades(c, scope, termo=None, limite=50):
    """Entidades com base documental, aliases (confirmado por CNPJ, grafia própria, candidato) e fila de ambiguidades.
    Alias candidato é só sugestão para decisão humana: não é usado para identidade, vínculo ou título."""
    from .claims import party_key
    t = (party_key(termo) or termo.lower()) if termo else None
    ents = []
    for r in c.execute("SELECT id, kind, canonical_name, cnpj FROM entity WHERE scope=? ORDER BY kind, canonical_name", (scope,)):
        al = [dict(x) for x in c.execute("SELECT alias_norm, status, basis FROM alias WHERE entity_id=? ORDER BY status, alias_norm", (r["id"],))]
        if t and t not in r["canonical_name"] and not any(t in a["alias_norm"] for a in al) and t not in (r["cnpj"] or ""):
            continue
        ents.append({"id": r["id"], "tipo": r["kind"], "nome": r["canonical_name"], "cnpj": tn.fmt_cnpj(r["cnpj"]) if r["cnpj"] else None,
                     "aliases": al})
    amb = [dict(r) for r in c.execute("SELECT id, kind, subject, detail_json, state, created_utc, updated_utc FROM ambiguity_queue"
                                      " WHERE scope=? ORDER BY state, kind, subject", (scope,))
           if not t or t in (r["subject"] or "") or t in (r["detail_json"] or "")]
    cont = {"entidades_por_tipo": dict(Counter(e["tipo"] for e in ents)),
            "aliases_por_status": dict(Counter(a["status"] for e in ents for a in e["aliases"])),
            "fila_por_tipo_e_estado": dict(Counter(f"{a['kind']}|{a['state']}" for a in amb))}
    return _envelope(c, scope, "entidades", {"entidades": ents[:limite], "ambiguidades": amb[:limite * 4]},
                     contagem=cont, total_entidades=len(ents), total_ambiguidades=len(amb))


# ------------------------------------------------------------------ cobertura
def cobertura(c, scope):
    msgs = {r["id"]: dict(r) for r in c.execute("SELECT id, media_type, text_original, origin_state FROM source_message WHERE scope=?", (scope,))}
    occ = {r["source_message_id"]: dict(r) for r in c.execute("SELECT source_message_id, availability, document_id FROM document_occurrence")}
    docs = {r["id"]: dict(r) for r in c.execute("SELECT id, kind, read_status FROM source_document")}
    ev = defaultdict(set)
    for r in c.execute("""SELECT oe.source_message_id, oe.strength, o.nature FROM operation_evidence oe JOIN operation o ON o.id=oe.operation_id
                          WHERE o.scope=? AND o.status<>'superada'""", (scope,)):
        ev[r[0]].add(("tematica" if r[2].startswith("tema_") else "financeira", r[1]))
    claims_by = defaultdict(set)
    colecao = set()
    for r in c.execute("SELECT source_message_id, field, role, method FROM claim WHERE scope=?", (scope,)):
        claims_by[r[0]].add(r[1])
        if (r[1] == "tipo_documento" and r[2] in ("planilha_caixa", "extrato_bancario", "lista_titulos_erp", "relatorio_fiscal")) \
                or str(r[3] or "").startswith(("xlsx", "csv")):
            colecao.add(r[0])
    cat = Counter()
    detail = {}
    for mid, m in msgs.items():
        if m["origin_state"] != "presente":
            k = "excluida_na_origem"
        elif ev.get(mid):
            kinds = {x[0] for x in ev[mid]}
            st = {x[1] for x in ev[mid]}
            k = ("operacao_financeira" if "financeira" in kinds else "operacao_tematica") + \
                ("_objeto" if "forte" in st else "_corroboracao" if "corroboracao" in st
                 else "_so_candidata_valor" if st == {"candidata_valor"}
                 else "_so_contexto_candidato" if st <= {"candidata_valor", "contexto_candidato"} else "_contexto")
        elif m["media_type"] and (occ.get(mid) or {}).get("availability") in ("ausente", "nao_suportado", "bloqueado_politica", "ilegivel", "alterado"):
            k = "midia_" + occ[mid]["availability"]
        elif mid in colecao:
            k = "documento_colecao_sem_item_correspondente"
        elif claims_by.get(mid, set()) & {"valor", "identificador", "tipo_documento", "instrucao", "declaracao"}:
            k = "conteudo_operacional_sem_operacao"
        elif m["media_type"]:
            d = docs.get((occ.get(mid) or {}).get("document_id"))
            k = "midia_lida_sem_conteudo_operacional" if d and d["read_status"] in ("extraida", "ok", "sem_texto", "parcial") else "midia_pendente_leitura"
        else:
            k = "conversa_sem_conteudo_operacional"
        cat[k] += 1
    total = len(msgs)
    queue = [dict(r) for r in c.execute("SELECT kind, state, count(*) n FROM extraction_queue GROUP BY 1,2 ORDER BY 1,2")]
    docst = [dict(r) for r in c.execute("SELECT kind, read_status, count(*) n FROM source_document GROUP BY 1,2 ORDER BY 1,2")]
    data = {"total_mensagens": total, "categorias": dict(sorted(cat.items())), "soma_categorias": sum(cat.values()),
            "fechamento_100pct": sum(cat.values()) == total,
            "percentuais": {k: round(100 * v / total, 2) for k, v in sorted(cat.items())} if total else {},
            "fila_extracao": queue, "documentos": docst}
    return _envelope(c, scope, "cobertura", data)


# ------------------------------------------------------------------ saúde
def saude(c, scope):
    jobs = [dict(r) for r in c.execute("SELECT job, started_utc, finished_utc, status, error FROM job_run ORDER BY id DESC LIMIT 12")]
    fails = c.execute("SELECT count(*) FROM job_run WHERE status='falha'").fetchone()[0]
    size = os.path.getsize(config.DB_PATH) if os.path.exists(config.DB_PATH) else None
    backlog = c.execute("SELECT count(*) FROM extraction_queue WHERE state IN ('pendente','adiado')").fetchone()[0]
    mig = [dict(r) for r in c.execute("SELECT version, applied_utc FROM schema_migrations ORDER BY version")]
    return _envelope(c, scope, "saude", {"ultimos_jobs": jobs, "jobs_com_falha_total": fails, "banco_bytes": size,
                                         "fila_pendente": backlog, "migracoes": mig,
                                         "travas": {"alertas": "sombra", "relatorios_ativos": False, "inferencia_externa": "inexistente no código",
                                                    "rede_do_worker": "PrivateNetwork=yes"}})


# ------------------------------------------------------------------ CLI
def main(argv=None):
    ap = argparse.ArgumentParser(prog="isis_engelinhas_intelligence consulta")
    ap.add_argument("comando")
    ap.add_argument("alvo", nargs="?")
    ap.add_argument("--scope", default="engelinhas")
    ap.add_argument("--db")
    ap.add_argument("--termo")
    ap.add_argument("--valor")
    ap.add_argument("--natureza")
    ap.add_argument("--desde")
    ap.add_argument("--ate")
    ap.add_argument("--mensagem")
    ap.add_argument("--limite", type=int, default=20)
    a = ap.parse_args(argv)
    c = connect_ro(a.db)
    if a.comando == "buscar":
        r = buscar_operacoes(c, a.scope, a.termo or a.alvo, a.valor, a.natureza, a.desde, a.ate, a.limite)
    elif a.comando == "operacao":
        r = consultar_operacao(c, a.scope, a.alvo, a.ate)
    elif a.comando == "reconstruir":
        r = reconstruir_caso(c, a.scope, a.mensagem, a.valor, a.termo or a.alvo, a.ate)
    elif a.comando == "pendencias":
        r = pendencias_conciliacao(c, a.scope)
    elif a.comando == "cobertura":
        r = cobertura(c, a.scope)
    elif a.comando == "saude":
        r = saude(c, a.scope)
    elif a.comando == "entidades":
        r = entidades(c, a.scope, a.termo or a.alvo, a.limite)
    elif a.comando == "relatorio":
        from . import report
        return report.main([a.alvo or "diario", "--scope", a.scope] + (["--ate", a.ate] if a.ate else []) + (["--db", a.db] if a.db else []))
    else:
        ap.error("comando desconhecido")
    print(json.dumps(r, ensure_ascii=False, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
