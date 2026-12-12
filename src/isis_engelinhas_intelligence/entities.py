"""Resolução de entidades, aliases e ambiguidades (V1.1.1), determinística e só com evidência.

Regras (nenhuma contraparte é inventada):
- Entidade PJ nasce de um CNPJ válido (dígito verificador) que não é da própria empresa. O nome canônico é o nome
  de parte LIGADO ao CNPJ no mesmo documento (mesma linha ou linha vizinha, sem outro CNPJ/parte concorrente);
  sem ligação, o nome canônico fica "CNPJ <número>" (não se adivinha razão social).
- Entidade de nome nasce de uma parte rotulada (fornecedor, favorecido, beneficiário, emitente, cliente, empresa citada)
  sem CNPJ ligado. Banco do pagador/destinatário (instituição bancária) não é contraparte.
- Alias confirmado: grafias diferentes ligadas ao MESMO CNPJ. Alias candidato: grafias parecidas (prefixo/abreviação,
  mesmo 1º nome distintivo e 2+ palavras longas em comum) SEM CNPJ comum: fica na fila de ambiguidades, nunca é usado
  para identidade nem para título.
- Ambiguidades: nome ligado a vários CNPJs; CNPJ com nomes sem palavra em comum; grafias parecidas com CNPJs diferentes;
  alias candidato; objeto com mais de um grupo possível; vínculo candidato por valor entre operações; conciliação candidata.
"""
import hashlib
import json
import re
from collections import defaultdict

from . import textnorm as tn

VERSION = "entidades-1.1.1"
COUNTERPARTY_ROLES = {"fornecedor", "favorecido", "beneficiario", "emitente", "cliente", "empresa_mencionada", "pagador"}
OWN_TOKENS = {"engelinhas"}
GENERIC = {"transportes", "comercio", "comercial", "servicos", "engenharia", "solucoes", "logistica", "construcoes",
           "construcao", "materiais", "material", "industria", "locacoes", "locacao", "associados", "contabeis", "contadores",
           "administracao", "gestao", "financeira", "tecnologia", "seguros", "banco", "brasil", "participacoes",
           "empreendimentos", "distribuidora", "apoio", "administrativo", "central", "federal"}


BANKISH = r"\b(?:banco|bco|sicredi|sicoob|bradesco|itau|caixa|santander|inter|cooperativa de credito|nubank|picpay)\b"


def _h(*parts):
    return hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()


def stable_id(*parts):
    """id inteiro estável (cabe no INTEGER do SQLite) derivado da chave da entidade."""
    return int(_h(*parts)[:13], 16)


def _toks(name):
    return {t for t in name.split() if len(t) >= 4 and t not in GENERIC}


def _similar(a, b):
    """Mesma contraparte provável por grafia: um é prefixo-abreviação do outro, ou 1º token distintivo igual + 2 longos em comum."""
    ta, tb = a.split(), b.split()
    if not ta or not tb or ta[0] != tb[0] or len(ta[0]) < 4 or ta[0] in GENERIC:
        return False
    short, long_ = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    if all(long_[i].startswith(short[i]) for i in range(len(short))) and len(short) >= 2:
        return True
    # todas as palavras distintivas do nome curto aparecem (ou abreviadas) no longo; palavra distintiva própria de cada
    # lado (primeira x segunda, csll x irrf, cidade diferente) indica entidades diferentes e não gera candidato
    ds, dl = _toks(" ".join(short)), _toks(" ".join(long_))
    return len(ds) >= 2 and all(any(t == u or (len(t) >= 3 and u.startswith(t)) for u in dl) for t in ds)


def resolve(claims, own_cnpj):
    """claims: {mid: [claim dict]} (já filtrado pelo corte de conhecimento). Retorna entidades, aliases e ambiguidades."""
    by_unit = defaultdict(list)
    for mid, cls in claims.items():
        for c in cls:
            if c["field"] in ("parte", "cnpj") and c["status"] in ("extraida", "validada"):
                by_unit[c["text_unit_id"]].append(c)
    bind = defaultdict(lambda: defaultdict(set))   # cnpj -> nome -> {unit}
    names = defaultdict(set)                       # nome -> {unit}
    cnpjs = defaultdict(set)                       # cnpj -> {unit}
    for uid in sorted(by_unit):
        cls = sorted(by_unit[uid], key=lambda c: (c["span_start"] or 0, c["id"]))
        parts = [c for c in cls if c["field"] == "parte" and c["role"] in COUNTERPARTY_ROLES and c["value_norm"]
                 and not (set(c["value_norm"].split()) & OWN_TOKENS)]
        cns = [c for c in cls if c["field"] == "cnpj" and c["value_norm"] and c["value_norm"] not in own_cnpj]
        for p in parts:
            names[p["value_norm"]].add(uid)
        for cn in cns:
            cnpjs[cn["value_norm"]].add(uid)
        # ligação nome<->CNPJ: vizinhos a até 160 caracteres, sem outra parte/CNPJ no meio, par único na janela.
        # Só em documento unitário (até 2 CNPJs e 3 partes distintas): em extrato, lista do ERP ou planilha a linha
        # vizinha é de outro lançamento (caso real: CNPJ da Receita ao lado do nome de um colaborador numa lista).
        if len({x["value_norm"] for x in cns}) > 2 or len({x["value_norm"] for x in parts}) > 3:
            continue
        for cn in cns:
            s = cn["span_start"] or 0
            near = [p for p in parts if abs((p["span_start"] or 0) - s) <= 160]
            if len(near) != 1:
                continue
            p = near[0]
            lo, hi = sorted(((p["span_start"] or 0), s))
            between = [x for x in cls if lo < (x["span_start"] or 0) < hi and x["field"] in ("parte", "cnpj") and x is not p and x is not cn]
            if between:
                continue
            others = [x for x in cns if x is not cn and abs((x["span_start"] or 0) - (p["span_start"] or 0)) <= 160]
            if others:
                continue
            bind[cn["value_norm"]][p["value_norm"]].add(uid)
    entities, aliases, amb = [], [], []
    name_entity = {}
    cnpj_entity = {}
    bound_names = defaultdict(set)
    for cn in sorted(cnpjs):
        nm = bind.get(cn, {})
        ranked = sorted(nm.items(), key=lambda kv: (-len(kv[1]), len(kv[0]), kv[0]))
        canonical = ranked[0][0] if ranked else f"CNPJ {tn.fmt_cnpj(cn)}"
        eid = stable_id("pj", cn)
        entities.append({"id": eid, "kind": "pj_cnpj", "canonical_name": canonical, "cnpj": cn,
                         "basis": f"CNPJ válido em {len(cnpjs[cn])} unidade(s) de texto; nome ligado em {len(ranked[0][1]) if ranked else 0}"})
        cnpj_entity[cn] = eid
        for n, units in ranked:
            aliases.append({"entity_id": eid, "alias_norm": n, "status": "confirmado_cnpj",
                            "basis": f"nome ao lado do CNPJ {tn.fmt_cnpj(cn)} no mesmo documento ({len(units)} ocorrência(s))"})
            bound_names[n].add(cn)
        # CNPJ com nomes sem palavra em comum (razão social x fantasia, ou leitura errada): decisão humana
        if len(ranked) >= 2:
            base = _toks(ranked[0][0])
            div = [n for n, _ in ranked[1:] if not (_toks(n) & base)]
            if div:
                amb.append({"kind": "cnpj_com_nomes_divergentes", "subject": tn.fmt_cnpj(cn),
                            "detail": {"cnpj": tn.fmt_cnpj(cn), "nomes": [ranked[0][0]] + div}})
    for n in sorted(bound_names):
        if len(bound_names[n]) >= 2:
            amb.append({"kind": "nome_com_varios_cnpj", "subject": n,
                        "detail": {"nome": n, "cnpjs": sorted(tn.fmt_cnpj(x) for x in bound_names[n])}})
    for n in sorted(names):
        if n in bound_names:
            name_entity[n] = cnpj_entity[sorted(bound_names[n])[0]] if len(bound_names[n]) == 1 else None
            continue
        eid = stable_id("nome", n)
        entities.append({"id": eid, "kind": "contraparte_nome", "canonical_name": n, "cnpj": None,
                         "basis": f"parte rotulada em {len(names[n])} unidade(s) de texto, sem CNPJ ligado"})
        aliases.append({"entity_id": eid, "alias_norm": n, "status": "nome_proprio", "basis": "a própria grafia observada"})
        name_entity[n] = eid
    # grafias parecidas: alias candidato (sem CNPJ comum) ou conflito (CNPJs diferentes)
    allnames = sorted(names)
    first = defaultdict(list)
    for n in allnames:
        first[n.split()[0]].append(n)
    for k in sorted(first):
        grp = first[k]
        for i in range(len(grp)):
            for j in range(i + 1, len(grp)):
                a, b = grp[i], grp[j]
                if not _similar(a, b):
                    continue
                ca, cb = bound_names.get(a, set()), bound_names.get(b, set())
                if ca and cb and not (ca & cb):
                    amb.append({"kind": "grafia_semelhante_cnpj_diferente", "subject": f"{a} x {b}",
                                "detail": {"nomes": [a, b], "cnpjs": sorted(tn.fmt_cnpj(x) for x in ca | cb)}})
                elif not (ca & cb):
                    tgt = name_entity.get(b if len(b) >= len(a) else a)
                    src = a if len(b) >= len(a) else b
                    if tgt:
                        aliases.append({"entity_id": tgt, "alias_norm": src, "status": "candidato_grafia",
                                        "basis": "grafia parecida (abreviação/variação) sem CNPJ comum: não usado para identidade"})
                    amb.append({"kind": "possivel_mesma_contraparte", "subject": f"{a} x {b}",
                                "detail": {"nomes": [a, b], "motivo": "grafia parecida, sem CNPJ que confirme"}})
    # mesmo nome ligado a CNPJs diferentes (matriz/filial ou homônimos): entidades distintas, nome desambiguado pelo CNPJ
    dup = defaultdict(list)
    for e in entities:
        dup[(e["kind"], e["canonical_name"])].append(e)
    for es in dup.values():
        if len(es) > 1:
            for e in es:
                e["canonical_name"] = f"{e['canonical_name']} (CNPJ {tn.fmt_cnpj(e['cnpj'])})"
    seen = set()
    uniq_alias = []
    for al in aliases:
        key = (al["entity_id"], al["alias_norm"])
        if key in seen:
            continue
        seen.add(key)
        uniq_alias.append(al)
    # nome por CNPJ só é usado (título) quando a ligação é limpa: sem nomes divergentes no CNPJ, nome ligado a um só CNPJ
    # e não é banco/cooperativa de crédito (instituição financeira não é a contraparte do pagamento)
    unsafe = {a["detail"]["cnpj"] for a in amb if a["kind"] == "cnpj_com_nomes_divergentes"}
    multi = {n for n in bound_names if len(bound_names[n]) >= 2}
    safe_name = {}
    for e in entities:
        if not e["cnpj"] or e["canonical_name"].startswith("CNPJ ") or tn.fmt_cnpj(e["cnpj"]) in unsafe:
            continue
        base = next((n for n, cs in bound_names.items() if e["cnpj"] in cs and e["canonical_name"].startswith(n)), None)
        if base is None or base in multi or re.search(BANKISH, base) or not _toks(base):  # nome só genérico não identifica
            continue
        safe_name[e["cnpj"]] = base
    return {"versao": VERSION, "entidades": entities, "aliases": uniq_alias, "ambiguidades": amb,
            "nome_para_entidade": name_entity, "cnpj_para_entidade": cnpj_entity, "cnpj_nome": safe_name}


def persist(c, scope, res, op_ambiguities, now):
    """Grava a camada derivada (mesma transação da correlação). Entidades/aliases são recalculados; a fila de ambiguidades
    preserva created_utc e marca como 'obsoleta' o que deixou de existir (histórico mantido)."""
    c.execute("DELETE FROM alias WHERE entity_id IN (SELECT id FROM entity WHERE scope=?)", (scope,))
    c.execute("DELETE FROM entity WHERE scope=?", (scope,))
    for e in res["entidades"]:
        c.execute("INSERT INTO entity(id, scope, kind, canonical_name, cnpj, created_utc) VALUES(?,?,?,?,?,?)",
                  (e["id"], scope, e["kind"], e["canonical_name"], e["cnpj"], now))
    for al in res["aliases"]:
        c.execute("INSERT OR IGNORE INTO alias(entity_id, alias_norm, status, basis) VALUES(?,?,?,?)",
                  (al["entity_id"], al["alias_norm"], al["status"], al["basis"]))
    items = res["ambiguidades"] + op_ambiguities
    live = set()
    for it in items:
        aid = "AMB-" + _h(scope, it["kind"], it["subject"])[:12].upper()
        live.add(aid)
        dj = json.dumps(it["detail"], ensure_ascii=False, sort_keys=True)
        row = c.execute("SELECT detail_json, state FROM ambiguity_queue WHERE id=?", (aid,)).fetchone()
        if row is None:
            c.execute("INSERT INTO ambiguity_queue(id, scope, kind, subject, detail_json, state, created_utc, updated_utc) VALUES(?,?,?,?,?,?,?,?)",
                      (aid, scope, it["kind"], it["subject"][:300], dj, "aberta", now, now))
        elif row[0] != dj or row[1] != "aberta":
            c.execute("UPDATE ambiguity_queue SET detail_json=?, state='aberta', updated_utc=? WHERE id=?", (dj, now, aid))
    for (aid,) in c.execute("SELECT id FROM ambiguity_queue WHERE scope=? AND state='aberta'", (scope,)).fetchall():
        if aid not in live:
            c.execute("UPDATE ambiguity_queue SET state='obsoleta', updated_utc=? WHERE id=?", (now, aid))
    kinds = defaultdict(int)
    for it in items:
        kinds[it["kind"]] += 1
    return {"entidades": len(res["entidades"]), "aliases": len(res["aliases"]),
            "ambiguidades_abertas": len(live), "por_tipo": dict(sorted(kinds.items()))}
