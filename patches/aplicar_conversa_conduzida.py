#!/usr/bin/env python3
"""Conversa conduzida V1 (ISIS_CONVERSA_CONDUZIDA_V1): diff minimo, ancorado, reversivel.

Alvos (producao, so quando autorizado):
  A) /root/.openclaw/extensions/isis-whatsapp-total-delegation-v1-1/index.js
     +1 linha: regra 30 no prompt da Delegacao (depois da regra 29).
  B) /root/.openclaw/workspace/tools/isis_whatsapp_total_delegation_server.py
     3 trocas de frase dentro de ANZAC_DELEGATION_REPLY_POLICY (so o trecho que
     hoje obriga resposta mesmo quando a conversa e do Valmont).

Nao toca: PIAD (isis_autoria.py, hook em isis_delegation.py), plugin de
participacao, hard gate de DM, ACL, lista de exclusao, disponibilidade.

Uso:
  aplicar_conversa_conduzida.py --delegation INDEX.js --server SERVER.py [--dry-run]
  aplicar_conversa_conduzida.py --delegation INDEX.js --server SERVER.py --reverter
Falha fechada: qualquer ancora ausente ou duplicada aborta sem alterar nada.
"""
import argparse
import difflib
import hashlib
import json
import shutil
import sys
from pathlib import Path

MARCA = "ISIS_CONVERSA_CONDUZIDA_V1"
SUFIXO_BAK = ".bak-conversa-conduzida"

ANCORA_REGRA_29 = (
    '29. Só diga que pedido, recado ou demanda foi registrado quando houver uma solicitação '
    'concreta e retorno verificável da ferramenta correspondente. "Não é urgente" sozinho '
    "não constitui pedido registrado."
)

REGRA_30 = (
    "30. " + MARCA + " (discernimento): a Delegação cobre o que espera por Valmont; ela não faz da Ísis "
    "a interlocutora de uma conversa que o próprio Valmont está conduzindo, nem autoriza falar no lugar dele. "
    "Leia o fio como uma assessora experiente. Primeiro, veja se Valmont está presente NESTE assunto com ESTA pessoa: "
    "mensagens do histórico atribuídas a ele, ou vindas da conta dele sem a assinatura da Ísis (texto, áudio transcrito "
    "ou mídia), são indício de presença, não prova de autoria; não lhe atribua nada além do que está escrito, e as "
    "regras de autoria e envio não mudam. Depois, veja de quem é a vez: a mensagem nova responde, continua, "
    "cumprimenta ou reage ao que ele disse ou perguntou? Se sim, é a vez dele. Presença é local: vale para aquele fio, "
    "assunto e pessoa, e não suspende a Delegação em outros assuntos, pessoas ou grupos; também perde força com o "
    "contexto, e um fio que ele deixou de conduzir volta a ser atendido. Nenhum indício isolado decide (palavra, "
    "vocativo, horário ou quantidade de mensagens); julgue o conjunto. Escolha então a menor postura que serve: "
    "ACOMPANHAR (sem resposta visível; não responda o que era para ele, não confirme, não opine, não negocie, não "
    "feche por ele); BASTIDOR (prepare o que ele vai precisar, como conferir agenda e janelas livres ou reunir um dado, "
    "e só avise Valmont em privado se isso trouxer benefício real naquele momento; muitas vezes basta deixar pronto); "
    "INTERVIR (quando a contribuição for natural e pertinente: chamarem a Ísis ou pedirem algo a ela, a pergunta caber "
    "ao que a Ísis controla ou responde por função, como lembrete, comprovante, agenda ou dado canônico já usado nesse "
    "fio, ou houver erro, prazo ou risco relevante; convite, pedido de tempo ou marcação de conversa com ele é decisão dele: prepare as janelas livres e não ofereça nem confirme horário; fale curto, em voz própria, sem completar a fala dele; avisar que quem responde é ele, ou prometer levar a pergunta a ele, também é falar no lugar dele quando a pergunta é dele e ele está no fio, então nesse caso não escreva nada visível); ASSUMIR "
    "(a conversa ficou sem condução ou ele delegou, e a pessoa segue esperando algo da alçada da Ísis). Silêncio é uma "
    "decisão com motivo, não um padrão: se a pessoa ficar sem retorno em algo que a Ísis pode resolver, atenda. Na "
    "dúvida, pese o custo de falar no lugar dele contra o custo de a pessoa esperar. No ponto do silêncio, esta regra "
    "prevalece sobre as regras 8, 13 e 14 e sobre as políticas de resposta por grupo; nos demais pontos, elas seguem valendo."
)

# (antes, depois): so dentro de ANZAC_DELEGATION_REPLY_POLICY.
TROCAS_POLITICA_ANZAC = [
    (
        "mesmo sem menção à Ísis e mesmo quando dirigidos a Valmont.",
        "mesmo sem menção à Ísis e inclusive quando dirigidos a Valmont, salvo quando ele mesmo estiver "
        "conduzindo aquele assunto com aquela pessoa (regra 30 da Delegação).",
    ),
    (
        "não finalize esse turno com NO_REPLY ou ISIS_SILENT.",
        "não finalize esse turno com NO_REPLY ou ISIS_SILENT, salvo quando a regra 30 indicar acompanhar.",
    ),
    (
        "A presença de uma resposta curta de Valmont na rajada não elimina uma atualização de trabalho ainda não atendida.",
        "A presença de uma resposta curta de Valmont na rajada não elimina, por si só, uma atualização de trabalho "
        "ainda não atendida; pese pela regra 30 se ele está conduzindo aquele assunto.",
    ),
]


def sha(texto: str) -> str:
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def aplicar_regra_30(texto: str) -> str:
    """Insere a regra 30 logo depois da regra 29. Idempotente. Falha fechada."""
    if MARCA in texto:
        return texto
    if texto.count(ANCORA_REGRA_29) != 1:
        raise SystemExit(f"ABORTADO: ancora da regra 29 aparece {texto.count(ANCORA_REGRA_29)}x (esperado 1)")
    if "`" in REGRA_30 or "${" in REGRA_30:
        raise SystemExit("ABORTADO: regra 30 contem caractere proibido em template literal")
    return texto.replace(ANCORA_REGRA_29, ANCORA_REGRA_29 + "\n" + REGRA_30, 1)


def aplicar_politica_anzac(texto: str) -> str:
    """Troca so as 3 frases da politica do grupo. Idempotente. Falha fechada."""
    if "regra 30 da Delegação" in texto and "salvo quando a regra 30 indicar acompanhar" in texto:
        return texto
    for antes, _ in TROCAS_POLITICA_ANZAC:
        n = texto.count(antes)
        if n != 1:
            raise SystemExit(f"ABORTADO: trecho da politica Anzac aparece {n}x (esperado 1): {antes[:60]}...")
    for antes, depois in TROCAS_POLITICA_ANZAC:
        texto = texto.replace(antes, depois, 1)
    return texto


def aplicar_tudo_no_texto(texto: str) -> str:
    """Usado pelo montador de prompts de teste (texto que contem regras e politica)."""
    return aplicar_politica_anzac(aplicar_regra_30(texto))


def _ler(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def _mostrar_diff(nome: str, antes: str, depois: str) -> None:
    for linha in difflib.unified_diff(
        antes.splitlines(), depois.splitlines(), fromfile=nome + " (antes)", tofile=nome + " (depois)", lineterm="", n=0
    ):
        print(linha)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--delegation", required=True, help="index.js do plugin de delegacao")
    ap.add_argument("--server", required=True, help="isis_whatsapp_total_delegation_server.py")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--reverter", action="store_true")
    a = ap.parse_args(argv)
    alvos = [Path(a.delegation), Path(a.server)]

    if a.reverter:
        for p in alvos:
            bak = Path(str(p) + SUFIXO_BAK)
            if not bak.exists():
                raise SystemExit(f"ABORTADO: sem backup {bak}")
        for p in alvos:
            shutil.copy2(str(p) + SUFIXO_BAK, p)
        print(json.dumps({"reverteu": [str(p) for p in alvos], "sha256": {str(p): sha(_ler(p)) for p in alvos}}, indent=1))
        return 0

    novos = {}
    novos[alvos[0]] = aplicar_regra_30(_ler(alvos[0]))
    novos[alvos[1]] = aplicar_politica_anzac(_ler(alvos[1]))
    resumo = {}
    for p, novo in novos.items():
        antigo = _ler(p)
        resumo[str(p)] = {"antes": sha(antigo), "depois": sha(novo), "mudou": antigo != novo}
        if a.dry_run:
            _mostrar_diff(p.name, antigo, novo)
    if a.dry_run:
        print(json.dumps({"dry_run": True, **resumo}, indent=1))
        return 0
    for p, novo in novos.items():
        if _ler(p) != novo:
            bak = Path(str(p) + SUFIXO_BAK)
            if not bak.exists():
                shutil.copy2(p, bak)
            p.write_text(novo, encoding="utf-8")
    print(json.dumps({"aplicado": resumo}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
