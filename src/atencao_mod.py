"""Painel Ísis Control: GET /atencao/{ref} (SOMENTE LEITURA). O conector (painel_consultar) descobre a função pelo OpenAPI ao vivo.
Devolve o contexto mínimo e as ferramentas para o GPT recuperar o estado ATUAL da origem (tarefa, decisão, agenda, documento, WhatsApp, Pix, sistema).
Não executa nada, não envia, não altera estado."""
import os
import re
import sys

from fastapi import APIRouter, HTTPException

router = APIRouter()
_TOOLS = os.environ.get("ISIS_TOOLS_DIR", "/root/.openclaw/workspace/tools")


@router.get("/atencao/plano", summary="O que merece atenção agora (somente leitura)",
            description="Plano consultivo da camada executiva sobre P04, Foresight e tarefas aguardando o Valmont: itens 'preciso' ordenados por urgência, contagens e bloqueios ativos. Não envia nem agenda nada.")
def atencao_plano():
    if _TOOLS not in sys.path:
        sys.path.insert(0, _TOOLS)
    import isis_atencao_executivo as x
    return x.plano_atual()


@router.get("/atencao/{ref}", summary="Contexto de uma notificação do Attention Center (somente leitura)",
            description="Resolve uma referência opaca AT-XXXXXXXX (vinda do botão 'Resolver com Ísis' do Pushover) para origem, estado e as ferramentas que recuperam o contexto atual. Somente leitura.")
def atencao(ref: str):
    if not re.fullmatch(r"AT-[0-9A-F]{8}", ref):
        raise HTTPException(status_code=400, detail="referência inválida")
    if _TOOLS not in sys.path:
        sys.path.insert(0, _TOOLS)
    import isis_atencao as at
    r = at.resolver(ref)
    if not r.get("ok"):
        raise HTTPException(status_code=404, detail=r.get("motivo", "não encontrada"))
    return r
