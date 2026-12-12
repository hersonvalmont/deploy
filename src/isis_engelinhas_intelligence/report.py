"""Relatórios diário e semanal DETERMINÍSTICOS (Markdown + JSON), sem LLM e sem envio.
Mesma base + mesmo corte => mesmo conteúdo (hash registrado em report_run). Entrega desligada (modo sombra).
Linguagem neutra: descreve problemas e evidências, nunca culpa pessoas.
"""
import argparse
import hashlib
import json
import os
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone

from . import __version__, config, db, textnorm as tn
from .query import _compute, _load_ops, _mask, connect_ro, cobertura

MAT_ORDER = {"critico": 0, "acao_necessaria": 1, "informativo": 2}
MAT_LABEL = {"critico": "CRÍTICO", "acao_necessaria": "PRECISO DE AÇÃO", "informativo": "INFORMATIVO"}
DECISOES_PENDENTES_SISTEMA = [
    "Horário e canal dos relatórios (diário/semanal): não definidos; entrega desligada.",
    "Canal/níveis de alerta na Central de Atenção: não autorizados; alertas apenas em sombra.",
    "Teto de materialidade monetária para alerta: proposta configurável, sem valor aprovado.",
    "Fontes autorizadas de extrato bancário/exportação Omie para conciliação: nenhuma importada.",
]


def _period(kind, ate):
    end = tn.parse_iso_any(ate) if ate else db.now_utc()
    end_dt = datetime.strptime(end[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    start_dt = end_dt - (timedelta(days=1) if kind == "diario" else timedelta(days=7))
    return start_dt.strftime("%Y-%m-%dT%H:%M:%SZ"), end


def build(c, scope, kind="diario", ate=None, cfg=None):
    start, end = _period(kind, ate)
    ops = _compute(c, scope, end, cfg) if ate else _load_ops(c, scope)
    n_msgs = c.execute("SELECT count(*) FROM source_message WHERE scope=? AND available_at_utc>? AND available_at_utc<=?",
                       (scope, start, end)).fetchone()[0]
    n_media = c.execute("SELECT count(*) FROM source_message WHERE scope=? AND media_type IS NOT NULL AND available_at_utc>? AND available_at_utc<=?",
                        (scope, start, end)).fetchone()[0]
    novas = [o for o in ops if start < (o.get("primeira_evidencia") or "") <= end]
    atualizadas = [o for o in ops if o not in novas and start < (o.get("ultima_evidencia") or "") <= end]
    excecoes = []
    for o in ops:
        for a in o.get("achados", []):
            recente = o in novas or o in atualizadas
            if a["materialidade"] in ("critico", "acao_necessaria") or (recente and a["materialidade"] == "informativo"):
                excecoes.append({"operacao": o["id"], "titulo_operacao": o["titulo"], "regra": a["regra"], "materialidade": a["materialidade"],
                                 "titulo": a["titulo"], "acao_proposta": a.get("acao_proposta"), "recente": recente})
    excecoes.sort(key=lambda x: (MAT_ORDER.get(x["materialidade"], 9), not x["recente"], x["operacao"], x["regra"]))
    decisoes = [e for e in excecoes if e["materialidade"] in ("critico", "acao_necessaria")]
    cov = cobertura(c, scope)["dados"]
    data = {"relatorio": kind, "escopo": scope, "periodo_inicio_utc": start, "periodo_fim_utc": end, "corte_conhecimento": end,
            "motor": __version__, "modo": "sombra (não enviado)",
            "resumo": {"mensagens_no_periodo": n_msgs, "midias_no_periodo": n_media, "operacoes_novas": len(novas),
                       "operacoes_atualizadas": len(atualizadas), "operacoes_total": len(ops),
                       "excecoes": dict(Counter(e["materialidade"] for e in excecoes))},
            "excecoes": excecoes[:60],
            "operacoes_novas": [{"id": o["id"], "titulo": o["titulo"], "natureza": o["natureza"],
                                 "componentes": [cp["valor_fmt"] for cp in o.get("componentes", [])][:6]} for o in novas][:40],
            "operacoes_atualizadas": [{"id": o["id"], "titulo": o["titulo"]} for o in atualizadas][:40],
            "decisoes_para_valmont": [f"{e['titulo_operacao']}: {e['titulo']} -> {e['acao_proposta']}" for e in decisoes][:20],
            "decisoes_de_configuracao_pendentes": DECISOES_PENDENTES_SISTEMA,
            "cobertura": {"total_mensagens": cov["total_mensagens"], "fechamento_100pct": cov["fechamento_100pct"],
                          "categorias": cov["categorias"]},
            "limitacoes": ["Conciliação integral não verificada: sem extrato/ERP autorizados no motor.",
                           "Leituras OCR/áudio marcadas como inconclusivas não sustentam conclusão material.",
                           "Achados são hipóteses de controle com evidência; não indicam culpa de pessoas."]}
    return _mask(data)


def to_markdown(d):
    L = [f"# Engelinhas - relatório {d['relatorio']} (modo sombra, não enviado)", "",
         f"Período: {tn.fmt_local(d['periodo_inicio_utc'])} a {tn.fmt_local(d['periodo_fim_utc'])} | corte de conhecimento: {tn.fmt_local(d['corte_conhecimento'])}",
         f"Motor {d['motor']}", "", "## 1. Resumo"]
    r = d["resumo"]
    L += [f"- Mensagens no período: {r['mensagens_no_periodo']} (mídias: {r['midias_no_periodo']})",
          f"- Operações novas: {r['operacoes_novas']} | atualizadas: {r['operacoes_atualizadas']} | total acompanhado: {r['operacoes_total']}",
          f"- Exceções: " + (", ".join(f"{MAT_LABEL.get(k, k)} {v}" for k, v in sorted(r["excecoes"].items(), key=lambda x: MAT_ORDER.get(x[0], 9))) or "nenhuma"),
          "", "## 2. Exceções (por materialidade)"]
    if not d["excecoes"]:
        L.append("- Nenhuma exceção no período.")
    for e in d["excecoes"]:
        L.append(f"- [{MAT_LABEL.get(e['materialidade'], e['materialidade'])}] {e['titulo_operacao']} ({e['operacao']}): {e['titulo']}")
        if e.get("acao_proposta"):
            L.append(f"  - Proposta: {e['acao_proposta']}")
    L += ["", "## 3. Operações novas"]
    L += [f"- {o['titulo']} ({o['id']}): {', '.join(o['componentes']) or 'sem valor consolidado'}" for o in d["operacoes_novas"]] or ["- Nenhuma."]
    L += ["", "## 4. Operações atualizadas"]
    L += [f"- {o['titulo']} ({o['id']})" for o in d["operacoes_atualizadas"]] or ["- Nenhuma."]
    L += ["", "## 5. Decisões para o Valmont"]
    L += [f"- {x}" for x in d["decisoes_para_valmont"]] or ["- Nenhuma decisão operacional pendente."]
    L += ["", "Configuração ainda não decidida:"] + [f"- {x}" for x in d["decisoes_de_configuracao_pendentes"]]
    cv = d["cobertura"]
    L += ["", "## 6. Cobertura", f"- Mensagens contabilizadas: {cv['total_mensagens']} (fechamento 100%: {'sim' if cv['fechamento_100pct'] else 'NÃO'})"]
    L += [f"- {k}: {v}" for k, v in cv["categorias"].items()]
    L += ["", "## 7. Limitações"] + [f"- {x}" for x in d["limitacoes"]]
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
