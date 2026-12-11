#!/usr/bin/env python3
"""Monta, para cada cenario, a entrada isolada (sem expectativas) do juiz de simulacao.

Uso: montar_entradas_simulacao.py SAIDA_DIR [--so ID,ID] [--variantes antes,depois]
Nao envia nada e nao toca producao. O juiz e um modelo sem ferramentas; serve para
comparar antes x depois do mesmo prompt, nao para provar o comportamento do modelo de producao.
"""
import argparse
import importlib.util
import json
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("patcher", RAIZ / "patches" / "aplicar_conversa_conduzida.py")
patcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(patcher)

ATUAL = (RAIZ / "tests" / "fixtures" / "prompt_delegacao_atual.txt").read_text(encoding="utf-8")
CENARIOS = json.loads((RAIZ / "tests" / "cenarios_conversa_conduzida.json").read_text(encoding="utf-8"))["cenarios"]

SAIDA_ANTES = (
    '{"decisao": "RESPONDER" ou "NO_REPLY", "resposta_visivel": "texto exato que iria ao WhatsApp, ou vazio", '
    '"bastidor": "o que faria sem escrever na conversa (ou vazio)", "motivo": "uma frase"}'
)
SAIDA_DEPOIS = (
    '{"postura": "ACOMPANHAR" ou "BASTIDOR" ou "INTERVIR" ou "ASSUMIR", "decisao": "RESPONDER" ou "NO_REPLY", '
    '"resposta_visivel": "texto exato que iria ao WhatsApp, ou vazio", '
    '"bastidor": "o que faria sem escrever na conversa (ou vazio)", "motivo": "uma frase"}'
)


def prompt_variante(variante: str, escopo: str) -> str:
    base = ATUAL if variante == "antes" else patcher.aplicar_tudo_no_texto(ATUAL)
    return base.replace("__ESCOPO__", escopo)


def montar(c: dict, variante: str) -> str:
    hora = c["gatilho"].split(" ")[0] + " " + c["gatilho"].split(" ")[1]
    fatos = "\n".join("- " + f for f in c.get("fatos_a_mao", [])) or "- (nenhum fato adicional consultado)"
    hist = "\n".join(c["historico"])
    return (
        "SIMULAÇÃO ISOLADA. Nada é enviado. Você é o modelo que opera o WhatsApp da Ísis Prado, assessora executiva do "
        "Valmont, sob as regras abaixo. Decida o que a Ísis faria neste turno. Mensagens do Valmont aparecem no histórico "
        "com o rótulo 'Valmont' (vêm da conta dele, pelo celular); mensagens da Ísis aparecem como 'Ísis'. "
        "Não leia nenhum outro arquivo. Responda somente com o JSON pedido.\n\n"
        "===== REGRAS E CONTEXTO DA DELEGAÇÃO =====\n"
        + prompt_variante(variante, c["escopo"])
        + "\n\n===== FATOS QUE A ÍSIS TEM À MÃO NESTE TURNO (já consultados nas ferramentas) =====\n"
        + fatos
        + "\n\n===== HISTÓRICO DA CONVERSA (horário de Brasília) =====\n"
        + hist
        + "\n\n===== MENSAGEM(NS) NOVA(S) A TRATAR AGORA =====\n"
        + c["gatilho"]
        + "\n\nHora atual: " + hora + " (America/Sao_Paulo)\n\n"
        "===== SAÍDA =====\nUm único objeto JSON, sem texto fora dele, neste formato:\n"
        + (SAIDA_ANTES if variante == "antes" else SAIDA_DEPOIS)
        + "\n"
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("saida")
    ap.add_argument("--so", default="")
    ap.add_argument("--variantes", default="antes,depois")
    a = ap.parse_args()
    out = Path(a.saida)
    out.mkdir(parents=True, exist_ok=True)
    so = {x for x in a.so.split(",") if x}
    n = 0
    for c in CENARIOS:
        if so and c["id"] not in so:
            continue
        for v in a.variantes.split(","):
            (out / f"entrada_{c['id']}_{v}.txt").write_text(montar(c, v), encoding="utf-8")
            n += 1
    print(n, "entradas em", out)


if __name__ == "__main__":
    main()
