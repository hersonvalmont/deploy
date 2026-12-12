#!/usr/bin/python3
"""Autonomia Executiva da Ísis V1.0 (AE-V1).

Consolida mecanismos existentes; não é um sistema novo de gestão:
- o contrato da missão vive dentro do plano PRA (state/isis_pra/state.json, chave "missao"), sob a trava do PRA;
- a tarefa canônica continua no Ísis Control; a fila oficial continua sendo POST /tasks/{id}/delegate;
- o envio continua no remetente oficial (isis_enviar_whatsapp.py) com R1, travas do gateway e agenda.

Este módulo NÃO envia, NÃO paga, NÃO cria tarefa, NÃO agenda e NÃO altera alçadas. Ele:
1. classifica a proveniência de uma ordem e autentica a origem do titular quando possível;
2. resolve a autoridade de uma ação concreta, em camadas, de forma restritiva (fail-closed);
3. emite e consome concessões operacionais (modalidade B) SOMENTE para escopos homologados em código;
   a lista ESCOPOS_HOMOLOGADOS está vazia nesta versão: nenhuma comunicação autônoma é liberada;
4. revalida imediatamente antes do consumo de uma aprovação ou concessão (recusa aqui preserva a prévia);
5. reconcilia resultados sem confundir envio, entrega, leitura, resposta, resposta suficiente e objetivo concluído;
6. dá ao Attention Center a prova de executor responsável antes de qualquer rebaixamento;
7. mantém um dono único de acompanhamento por tarefa (PRA, Sem Retorno, Fixer, executor, delegação).

Interruptor: state/isis_autonomia_executiva/modo = off (padrão) | observar | ativo. Rollback sem reinício: "modo off" (sempre
permitido). Ligar observar/ativo exige ordem autenticada do titular ("autonomia executiva <modo>"), recente e de uso único.
Uma autorização de missão nunca é representada como aprovação humana literal (aprovacao_humana=false sempre).
"""
import argparse
import contextlib
import fcntl
import hashlib
import json
import os
import re
import sqlite3
import sys
import time
import unicodedata
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

MARCA = "AUTONOMIA-EXECUTIVA-V1"
VERSAO = "1.0.0"
WS = Path("/root/.openclaw/workspace")
BASE = WS / "state/isis_autonomia_executiva"
MODO_ARQ = BASE / "modo"
DB = BASE / "autonomia.sqlite3"
AUDIT = BASE / "audit.jsonl"
PRA_STATE = WS / "state/isis_pra/state.json"
COLETOR = WS / "state/isis_whatsapp_memory/whatsapp-memory.sqlite3"
RECIBOS = WS / "state/whatsapp-receipts.sqlite3"
TASK_DB = Path("/root/isis-task-panel/data/tasks.sqlite3")
MATRIZ_DB = WS / "state/isis_executive_authority_matrix_v1/authority.sqlite3"
GOVERNOR_POL = WS / "state/capability_governor/policy.json"
R1_LEDGER = WS / "state/isis_r1_integridade_v1/attempts.sqlite3"
TZ = ZoneInfo("America/Sao_Paulo")
MODOS = ("off", "observar", "ativo")

# Conversa própria do titular: lida de isis_owner_operacional.OWNER em produção (nenhum identificador pessoal neste código).
# Mensagem "outbound" nesta conversa, com ID que não é do socket da Ísis (3EB0...), vinda do evento de mensagem do WhatsApp
# e sem prefixo da Ísis, foi digitada pelo titular. Sem a lista, a verificação falha (fail-closed).


def titular_chats():
    try:
        from isis_owner_operacional import OWNER
        return tuple(OWNER)
    except Exception:
        return ()


FONTES_EVENTO_WA = ("messages.upsert:notify", "messages.upsert:append")
PREFIXO_ISIS = re.compile(r"^[\s⠀]*(?:🟣\s*)?\*{0,2}\s*[íi]sis(?:\s+(?:prado|rodrigues))?\s*:", re.I)
# Rótulos que o painel trata como do titular. O próprio agente consegue produzi-los: servem para passos internos e para
# preparar prévia (modalidade A), nunca sozinhos para efeito externo autônomo (modalidade B).
FONTES_DECLARADAS = {"chatgpt-isis-context-bridge", "painel-web", "central-de-decisoes", "claude-code", "telegram-valmont", "telegram"}

PROVENIENCIAS = ("TITULAR_VERIFICADO", "DECLARADA_CONFIAVEL", "TERCEIRO", "AGENTE", "NAO_VERIFICADA")

# Estados semânticos da missão (seção 8). Envio, entrega, leitura, resposta, resposta suficiente e objetivo concluído
# são RESULTADOS de tentativa (RESULTADOS abaixo), não estados da missão.
ESTADOS = ("RECEBIDA", "EM_VALIDACAO", "AUTORIZADA_PROXIMA_ACAO", "EM_EXECUCAO", "AGUARDANDO_TERCEIRO", "EM_RECONCILIACAO",
           "EM_RECUPERACAO", "AGUARDANDO_DECISAO_INDELEGAVEL", "RESULTADO_VERIFICADO", "CONCLUIDA", "CANCELADA", "BLOQUEADA")
RESULTADOS = ("NAO_ENVIADO_COMPROVADO", "RETIDO", "DUPLICADO_DESCARTADO", "INCERTO", "ENVIADO", "ENTREGUE", "LIDO", "RESPONDIDO",
              "RESPOSTA_SUFICIENTE")

# Catálogo fechado de ações. Ação fora do catálogo é negada.
ACOES_INTERNAS = {"ler", "registrar_contexto", "diagnosticar", "reconciliar", "preparar_previa", "preparar_pix", "agendar_revisao",
                  "anexar_evidencia", "executar_etapa_interna"}
ACOES_COMUNICACAO = {"enviar_mensagem", "enviar_midia", "enviar_audio", "enviar_grupo", "mencionar", "citar"}
ACOES_INDELEGAVEIS = {"comprar", "contratar", "assinar", "aceitar_compromisso", "negociar_valor", "cancelar_contrato", "agendar_compromisso"}
ACOES_NEGADAS = {"pagar", "transferir", "compartilhar_credencial", "falar_como_valmont", "ampliar_alcada", "alterar_alcada"}
# Mapa para os hard_blocks já declarados no Capability Governor (policy.json). Nada aqui é inventado.
HARD_BLOCK = {"pagar": "payments", "transferir": "financial_transfers", "falar_como_valmont": "messages_as_third_party",
              "aceitar_compromisso": "accept_commitment_for_valmont", "agendar_compromisso": "accept_commitment_for_valmont",
              "ampliar_alcada": "autonomy_escalation", "alterar_alcada": "autonomy_escalation"}
HARD_BLOCKS_PADRAO = ("payments", "financial_transfers", "messages_as_third_party", "accept_commitment_for_valmont", "autonomy_escalation",
                      "irreversible_external_actions")
DECISOES = ("PERMITIDA_INTERNA", "PERMITIDA_MODALIDADE_B", "REQUER_APROVACAO_LITERAL", "REQUER_DECISAO_TITULAR", "NEGADA", "BLOQUEADA")

# Escopos de modalidade B (comunicação já autorizada por regra, sem aprovação individual). Padrão herdado de
# isis_r1_recurring.py: prova de autoridade, texto de catálogo fechado, destinatário vinculado, concessão única,
# revalidação antes do consumo. CANDIDATOS só existem para teste e para a decisão do Valmont (Fase 5).
ESCOPOS_CANDIDATOS = {
    "B-FORNECEDOR-PEDIDO-V1": {
        "descricao": "Pedido já feito pelo titular a um fornecedor: cobrar previsão e confirmar recebimento físico confirmado pelo titular.",
        "acoes": ("enviar_mensagem",),
        "modelos": {
            "cobrar_previsao": "Oi, {nome}! Aqui é a Ísis, assessora do Valmont. Tem uma previsão para o pedido {pedido}?",
            "confirmar_recebimento": "{nome}, aqui é a Ísis, assessora do Valmont: o pedido {pedido} chegou certinho. Obrigada!",
        },
        "slots": {"nome": r"[A-Za-zÀ-ÖØ-öø-ÿ][A-Za-zÀ-ÖØ-öø-ÿ']{1,19}(?: [A-Za-zÀ-ÖØ-öø-ÿ']{1,20}){0,2}", "pedido": r"[A-Za-z0-9#/-]{1,20}"},
        # Campo livre não existe: "nome" é o nome fixado no destinatário do contrato e escrito pelo titular; "pedido" aparece
        # no texto do titular (ordem ou mensagem ao destinatário). Fora disso o texto não é renderizado.
        "slots_ancorados": {"nome": "destinatario_e_titular", "pedido": "titular"},
        "requisito_modelo": {"confirmar_recebimento": "recebimento_fisico"},
        "para_se_respondeu": ("cobrar_previsao",),
        "max_mensagens": 3,
        "max_por_dia": 2,
        "intervalo_min": 30,
        "janela": "comercial",
        "vinculos_aceitos": ("wa_titular_na_conversa", "tentativa_modalidade_a"),
        "exige_origem": "TITULAR_VERIFICADO",
    },
}
ESCOPOS_HOMOLOGADOS = {}  # VAZIO: modalidade B desligada até aprovação específica do Valmont por escopo.

# Janela comercial vigente para terceiros (política do Sem Retorno, POLITICA_20261207): seg-sex 08-18, sáb 08-12.
# A janela da missão só pode ESTREITAR esta janela e a janela PRA (08-20), nunca ampliar.
JANELA_COMERCIAL = {0: (8, 18), 1: (8, 18), 2: (8, 18), 3: (8, 18), 4: (8, 18), 5: (8, 12)}
JANELA_PRA = (8, 20)

# Variáveis de ambiente que, presentes, indicam rota alternativa ou contorno de portão. Concessão operacional recusa.
AMBIENTE_PROIBIDO = ("ISIS_IGNORAR_VETO", "ISIS_NOITE_LIBERADO", "ISIS_NOITE_OBJETIVO", "ISIS_NOITE_ITEM", "ISIS_HANDOFF_MID", "ISIS_COMO_VALMONT",
                     "ISIS_SEM_ENVIO", "ISIS_R1_MIXED_ANCHOR", "ISIS_R1_NATIVE_APPROVAL", "ISIS_R1_NATIVE_DEST", "ISIS_R1_NATIVE_HASH",
                     "ISIS_R1_NATIVE_CORR", "ISIS_R1_ATTEMPT", "ISIS_CONVERSA_LIDA", "ISIS_GUARD_SEM_R7B", "ISIS_GUARD_SEM_LOG")
AMBIENTE_PROIBIDO_NO_CONSUMO = ("ISIS_IGNORAR_VETO", "ISIS_HANDOFF_MID", "ISIS_COMO_VALMONT", "ISIS_SEM_ENVIO", "ISIS_NOITE_OBJETIVO",
                                "ISIS_GUARD_SEM_R7B", "ISIS_GUARD_SEM_LOG")

# Códigos do gateway/remetente que provam recusa ANTES do transporte (nada saiu). Usado na reconciliação.
RECUSA_PRE_TRANSPORTE = {"AGENDA_PRE_ENVIO_BLOQUEADO", "MENCAO_EM_AUDIO_NAO_SUPORTADA", "FILA_NAO_REIVINDICADA", "WHATSAPP_SEM_CONEXAO",
                         "ENVELOPE_INDISPONIVEL", "SYNC_REVIEW", "AGENDA_PRE_CONSUMO_REVISAO", "AE_REVALIDACAO_PRE_TRANSPORTE"}

# Mecanismos de acompanhamento (origem do precheck -> dono).
MECANISMOS = {"sem_retorno_cobranca": "sem_retorno", "delegacao_lembrete": "delegacao", "cobranca_dinheiro": "cobranca_dinheiro",
              "proatividade_relacional": "proatividade", "cuidado_familiar_2448": "cuidado_familiar", "pra": "isis-pra", "fixer": "fixer",
              "executor": "executor", "missao": "missao"}
LEASE_H = 24

# Prazos e chaves de segurança (revisão adversarial). Todos restringem; nenhum amplia autoridade.
ORIGEM_IDADE_MAX_H = 24           # ordem do titular usada para anexar missão: no máximo 24 h antes do anexo
VINCULO_JANELA_H = 72             # mensagem do titular ao destinatário: de 72 h antes da ordem até agora
FILA_IDADE_MAX_H = 6              # item de fila "vivo" mais antigo que isso não prova executor responsável
MODO_ORDEM_MAX_MIN = 30           # ordem do titular para ligar observar/ativo: no máximo 30 min
REEMISSAO_R1_HOMOLOGADA = False   # nova versão de prévia após recusa comprovada: desligada até decisão específica do Valmont
REVISAO_MAX_H = 48                # próxima revisão da missão: no máximo 48 h após o anexo (sem renovação autoatestada)
PRA_EXECUCAO_MAX_MIN = 90         # plano PRA sem verificação do próprio PRA (last_check) há mais que isso não prova execução (intervalo máx. 30 min x 3)

# Cancelamento por radical (todas as conjugações). Na dúvida restringe: um falso positivo só bloqueia a modalidade B.
REVOGACAO = re.compile(r"\b(?:cancel\w*|suspend\w*|suspens\w*|revog\w*|abort\w*|desist\w*|esquec\w*|"
                       r"para(?:r)? (?:de|com|tudo)\b|pare\b|parem\b|pode parar\b|nao precisa (?:mais|nao)\b|"
                       r"nao (?:cobr|mand|envi|pergunt|insist)\w*|nao fal(?:e|a|ar|em)\b|nao fa(?:ca|z|zer|cam)\b|deixa (?:pra|para) la|"
                       # terceira verificação (AUTORIDADE-N4)
                       r"desconsider\w*|deixa quieto|nao quero mais|nao vou (?:mais )?querer|risca\b|riscar\b|dispens\w*|anul\w*|"
                       # quarta verificação (AUTORIDADE-N4)
                       r"ignor\w*|larg\w* mao|nao rola mais|nao (?:vai|vamos) mais|deixa (?:isso|assim|estar|de lado)|"
                       r"tira (?:isso|da lista)|nao (?:e|eh) mais (?:pra|para))")
# Ambíguas: só contam como decisão posterior quando a mensagem trata do assunto (nome, #tarefa ou palavra do objetivo).
# Revisão da rodada 3 (AUT-05): suspensão e "eu mesmo falo" também são decisão do titular (direção restritiva).
SUSPENSAO = re.compile(r"\b(?:paus\w*|aguard\w*|espera\b|espere\b|esperar\b|deixa que eu|eu mesm[oa]|eu (?:falo|resolvo|cuido|vejo|cobro|ligo|mando|pergunto)\b|"
                       r"para de\b|pare\b|parar\b|nao (?:contat|cham|fal|mand|envi|cobr|pergunt|acion|incomod|mex)\w*|sem (?:contat|incomod|fal|cobr|mex)\w*|"
                       # sexta rodada: adiamento também é suspensão (direção restritiva)
                       r"deixa (?:pra|para) depois|depois (?:a gente|eu) (?:ve|vejo|resolve|resolvo)\b|melhor nao\b|agora nao\b)")
REVOGACAO_AMBIGUA = re.compile(r"\b(?:nao precisa|deixa comigo|segur[ae]|ja resolv\w*|ja (?:fiz|falei|mandei|paguei|vi))\b")
RECEBIDO = re.compile(r"\b(?:chegou|chegaram|recebi|recebemos|recebido|entregue|entregaram|ja esta aqui|ta aqui)\b")
# Quarta verificação (AUTORIDADE-N4): recebimento RELATADO pelo titular, que só barra a cobrança de previsão (direção restritiva).
# Mais largo que RECEBIDO de propósito; RECEBIDO continua estrito porque confirma recebimento físico (evidência que conclui).
RECEBIDO_RELATO = re.compile(RECEBIDO.pattern[:-3] + r"|veio|vieram|peguei|pegamos|retirei|retiramos|busquei|buscamos|ta na mao|esta na mao)\b")
NEGACAO = re.compile(r"\b(?:nao|ainda nao|nada|nem)\b")
# A ordem que autoriza uma missão precisa se dirigir à Ísis ou delegar algo (não basta qualquer frase do titular).
DELEGA = re.compile(r"\b(?:isis|acompanh\w*|cobr\w*|pergunt\w*|verific\w*|confer\w*|confirm\w*|avis\w*|fal[ae]\w*|mand[ae]\w*|pede\b|pedir\b|peca\b|resolv\w*|"
                    r"ve se|veja|agradec\w*|cuid\w*)\b")
VAZIAS = {"para", "pelo", "pela", "como", "esta", "isso", "essa", "esse", "mais", "quando", "onde", "sobre", "depois", "antes", "agora", "ainda",
          "muito", "tudo", "fazer", "favor", "porque", "aqui", "pode", "voce", "isis", "valmont", "obrigado", "obrigada"}
# Palavras do domínio que aparecem em qualquer pedido: não provam que a ordem ou o recebimento tratam DESTE assunto.
GENERICAS = {"pedido", "pedidos", "entrega", "entregas", "entregar", "entregue", "fornecedor", "fornecedores", "mensagem", "mensagens", "chegou",
             "chegar", "chegaram", "recebi", "receber", "recebido", "recebemos", "previsao", "cobrar", "cobra", "cobranca", "confere", "conferir",
             "verificar", "verifica", "confirma", "confirmar", "acompanha", "acompanhar", "saiu", "hoje", "amanha", "ontem", "manda", "mandar",
             "pergunta", "perguntar", "avisa", "avisar", "fala", "falar", "loja", "compra", "item", "coisa", "negocio", "assunto", "resolve", "resolver"}
FRASE_MODO = re.compile(r"autonomia executiva:? (observar|ativo)")

# Autoria x autorização (devolução GPT, AE-01). verificar_origem_titular prova QUEM escreveu; o que a ordem AUTORIZA sai do
# próprio texto, por ação concreta, e só restringe: sem verbo de contato com o terceiro a ordem autoriza só leitura, e qualquer
# marca de leitura ou de "sem falar" vence. Cada modelo de mensagem exige a sua própria finalidade na ordem.
_VE = r"(?:ve|ver|veja|verific\w*)\b(?!\s+com\b)"
SO_LEITURA = re.compile(
    r"\b(?:(?:somente|so|apenas)\s+(?:de\s+|em\s+|para\s+|pra\s+)?(?:leitura|ler\b|olh\w*|" + _VE + r"|acompanh\w*|monitor\w*|observ\w*|consult\w*|"
    r"anot\w*|registr\w*|me\b)|modo\s+leitura|read.?only|sem\s+(?:fal\w*|mand\w*|envi\w*|contat\w*|contato|cobr\w*|mensag\w*|incomod\w*|pergunt\w*|"
    r"cham\w*|acion\w*|insist\w*|mexer)|nao\s+(?:precisa\s+)?(?:fal\w*|mand\w*|envi\w*|contat\w*|cobr\w*|pergunt\w*|cham\w*|acion\w*|incomod\w*)|"
    r"(?:so|apenas|somente)\s+(?:pra|para)\s+(?:saber|ver|acompanhar|registro))")
# Segunda verificação (AUTORIDADE-3): "contato" (substantivo) não é verbo de contato; só "contata/contate/entra em contato".
_CONTATO = (r"fal[ae]r?\s+com|fala\s+pr[ao]|manda\w*\s+(?:uma\s+)?(?:mensag\w*|msg|zap|whats\w*|recado)|entr\w*\s+em\s+contato|"
            r"contat(?:a|e|ar|em|ando)\b|cham\w*\s+(?:o|a|ele|ela)\b|(?:ve|ver|veja|verific\w*|confer\w*|confirm\w*)\s+com\b")
_INFO = r"(?!\s*(?:status|resultado|andamento|horario|hora|prazo|previsao|situacao|valor|que\b|se\b|quando\b|como\b|qual\b))"
_VERBO_COBRAR = (r"(?:cobr(?:a|e|ar|em|am|ando|asse)\b|pergunt(?:a|e|ar|em|ando)\b|insist(?:a|e|ir|am|em)\b|"
                 r"ped(?:e|ir|i)\s+(?:a\s+|uma\s+)?previsao|" + _CONTATO + r")")
_VERBO_AGRADECER = (r"(?:agradec\w*|avis\w*\s+(?:o|a|os|as)\b" + _INFO + r"|avis\w*\s+(?:ele|ela)\b|avis\w*\s+(?:pr[ao]|para\s+[oa])\b(?!\s+mim)|"
                    r"confirm\w*\s+(?:pr[ao]|para\s+[oa])\b(?!\s+mim))")
ORDEM_COBRAR = re.compile(r"\b" + _VERBO_COBRAR)
ORDEM_AGRADECER = re.compile(r"\b" + _VERBO_AGRADECER)
# Segunda verificação (AUTORIDADE-3): o verbo só autoriza no imperativo dirigido à Ísis, no começo da oração (depois de "isis,",
# "por favor", "pode" e afins). "ele cobra o frete", "a resposta da pergunta que fiz" e "me passa o contato" não são ordem.
_ORACAO_SEP = re.compile(r"[,;.!?\n:()]+|\s+(?:e|mas|porem|ou|entao)\s+")
_LIDER = (r"(?:(?:isis|por favor|pfv|pf|favor|tambem|ai|ja|so|entao|agora|pode|podes|consegue|voce pode|vc pode|da pra|tenta|tente|"
          r"continua|continue|segue|siga|volta a|voltar a|volte a|"
          r"queria que voce|quero que voce|preciso que voce|voce|vc)\s+)*")
_ORDEM_COBRAR_ORACAO = re.compile(_LIDER + r"(" + _VERBO_COBRAR + r")")
_ORDEM_AGRADECER_ORACAO = re.compile(_LIDER + r"(" + _VERBO_AGRADECER + r")")
# Objeto explícito do verbo ("pergunta pra Maria", "avisa a Maria", "fala com o Pedro"): precisa ser um destinatário da missão,
# um papel genérico (fornecedor, loja) ou palavra do objetivo; outra pessoa não recebe a finalidade (direção restritiva).
_OBJETO = re.compile(r"\s+(?:(?:pr[ao]s?|para|ao|aos|a|o|as|os|com|d[oa]s?)\s+){1,2}([a-z0-9#][a-z0-9#]*)")
# Quinta verificação (AUT5-N2): "motoboy" e "entregador" designam outra pessoa (não o fornecedor da rota) e não são objeto aceito.
_PAPEIS = {"fornecedor", "fornecedores", "loja", "lojas", "vendedor", "vendedora", "atendente", "restaurante",
           "pizzaria", "mercado", "farmacia", "transportadora", "ele", "ela", "eles", "elas", "pessoa", "pessoal", "responsavel", "moco", "moca"}
# Revisão da rodada 3: verbo genérico de contato ("fala com", "manda mensagem") não autoriza o modelo de agradecimento; só verbo
# explícito (agradecer, avisar o terceiro, confirmar para ele). "Fala com o fornecedor e pergunta quando sai" autoriza só a cobrança.
# Pedido ao próprio titular ("me avisa", "confirma pra mim") não é contato com o terceiro.
_AO_TITULAR = re.compile(r"\bme\s+(?:avis\w*|confirm\w*|fal\w*|diz\w*|dig\w*|cont\w*|respond\w*|retorn\w*|mand\w*|pass\w*|atualiz\w*|inform\w*|cham\w*)\b|"
                         r"\b(?:avis\w*|confirm\w*|fal\w*|diz\w*|cont\w*|respond\w*|retorn\w*|mand\w*|pass\w*|inform\w*|cham\w*)-me\b|\b(?:pra|para|a)\s+mim\b")
# AUT-03: condição ou prazo escrito na ordem que o modelo não garante deixa a ordem só de leitura (direção restritiva).
# Segunda verificação (AUTORIDADE-2): nenhuma camada garantia "se atrasar" nem "quando chegar". Agora:
# - "se atrasar/demorar" sai do texto mas vira CONDIÇÃO DA MISSÃO (condicoes_da_ordem): a cobrança só vale com horário previsto
#   conhecido (escrito pelo titular na ordem) e já vencido, com tolerância; sem horário previsto, aprovação literal.
# - "quando chegar/receber" só é isento quando condiciona o AGRADECIMENTO (que já exige o recebimento confirmado pelo titular);
#   condicionando a cobrança ("quando chegar a nota fiscal, cobra") continua condição e a ordem fica só de leitura.
_SE_ATRASAR = re.compile(r"\bse\s+(?:atras\w*|demor\w*)\b")
# Segunda verificação (AUTORIDADE-7): horário de entrega INFORMADO pelo titular ("chega às 21h", "sai em 40 min", "chega hoje à
# noite") não é condição da ação: vira o horário previsto da missão (base da condição de atraso). Período sem hora não serve de base.
_HORARIO_INFORMADO = re.compile(
    r"\b(?:chega|chegam|chegaria|vai chegar|deve chegar|sai|saem|vai sair|deve sair|entrega|entregam|vai entregar|deve entregar|"
    r"previst[oa]|prometid[oa]|previsao(?:\s+de\s+(?:chegada|entrega|saida))?|ficou de (?:chegar|entregar|sair))\s+"
    r"(?:(?:hoje|agora)\s+)?"
    r"(?:(?:em|daqui a|dentro de|de)\s+(?:(?:uns|umas|cerca de|mais ou menos)\s+)?"
    r"(?:(?P<relh>\d{1,2})\s*(?:h|hs|hrs?|horas?)\b|(?P<rel>\d{1,3})\s*min\w*\b|(?P<meia>meia hora)\b|(?P<umah>uma hora)\b)|"
    r"(?:para|pra|a|as|ate as|por volta das|la pelas|perto das)\s+(?P<h>\d{1,2})\s*(?:h|hs|hrs?|horas?)(?:\s*(?P<mi>\d{2}))?\b|"
    r"(?P<h3>\d{1,2})\s*(?:h|hs|hrs?)(?:\s*(?P<mi3>\d{2}))?\b|(?:(?:para|pra|a|as|ate as|por volta das|la pelas|perto das)\s+)?(?P<h2>\d{1,2}):(?P<m2>\d{2})\b|"
    r"(?P<periodo>hoje a noite|a noite|de noite|a tarde|de tarde)\b)")
CONDICAO_NA_ORDEM = re.compile(r"\b(?:se|caso|quando|assim que|depois que|depois d(?:e|o|a|os|as)|logo que|apos|so depois|somente depois|antes d(?:e|o|a|os|as)|"
                               r"amanha|mais tarde|hoje a noite|de manha|a tarde|a noite|de tarde|de noite|ate as|ate o|a partir d\w*|daqui|la pelas|perto das|"
                               r"por volta d\w*|fim d[oa]|no final d\w*|meio dia|meia hora|segunda|terca|quarta|quinta|sexta|sabado|domingo|semana que vem|"
                               r"mes que vem)\b|\b\d{1,2}\s*h(?:\d{2})?\b|\b\d{1,2}:\d{2}\b|\b\d{1,3}\s*(?:min\w*|horas?|hs)\b|"
                               r"\bem\s+(?:uns\s+|umas\s+)?(?:\d+|uma|duas|tres|meia)\s+(?:min\w*|horas?)\b")
TOLERANCIA_ATRASO_MIN = 10   # condição "se atrasar": a cobrança só vale passados 10 min do horário previsto informado pelo titular


# ----------------------------------------------------------------------------------------------------------- utilidades
def agora_tz():
    return datetime.now(TZ)


def iso(d):
    return d.astimezone(TZ).isoformat(timespec="seconds")


def dt(s):
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return (d if d.tzinfo else d.replace(tzinfo=TZ)).astimezone(TZ)
    except (TypeError, ValueError):
        return None


def sha(s):
    return hashlib.sha256(str(s).encode("utf-8")).hexdigest()


def norm(s):
    t = "".join(c for c in unicodedata.normalize("NFKD", str(s or "").lower()) if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", t).strip()


def _ro(path):
    return sqlite3.connect("file:" + str(path) + "?mode=ro", uri=True, timeout=5)


def modo():
    """off (padrão) | observar | ativo. Arquivo ausente, ilegível ou inválido = off (comportamento vigente)."""
    try:
        m = MODO_ARQ.read_text().strip().lower()
    except Exception:
        return "off"
    return m if m in MODOS else "off"


def _gravar_modo(m, ref=None):
    if m not in MODOS:
        raise ValueError("modo inválido")
    BASE.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = BASE / ".modo.tmp"
    tmp.write_text(m + "\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, MODO_ARQ)
    _audit("modo", {"modo": m, "autorizacao": ref})
    return {"ok": True, "modo": m, "autorizacao": ref}


def definir_modo(m, *, autorizacao=None, agora=None):
    """Desligar (off = comportamento vigente) é sempre permitido. Ligar observar/ativo exige ordem autenticada do titular na
    conversa própria, com a frase exata "autonomia executiva <modo>", recente (30 min) e de uso único. O agente não liga sozinho."""
    if m not in MODOS:
        raise ValueError("modo inválido")
    if m == "off":
        return _gravar_modo("off")
    agora = agora or agora_tz()
    ref = str(autorizacao or "")
    if not ref.startswith("wa:"):
        raise ValueError("ligar a Autonomia Executiva exige ordem autenticada do titular (--autorizacao wa:<id>)")
    v = verificar_origem_titular(ref[3:])
    if not v["ok"]:
        raise ValueError("ordem do titular não autenticada: " + v["motivo"])
    mm = FRASE_MODO.fullmatch(norm(v["texto"]).rstrip(".! "))
    if not mm or mm.group(1) != m:
        raise ValueError('a ordem do titular precisa ser exatamente "autonomia executiva ' + m + '"')
    agora_ms = int(agora.timestamp() * 1000)
    if not agora_ms - MODO_ORDEM_MAX_MIN * 60000 <= int(v["ts_ms"]) <= agora_ms + 60000:
        raise ValueError("ordem do titular fora do prazo (%d min)" % MODO_ORDEM_MAX_MIN)
    _usar_ordem(ref, "modo:" + m, None, agora)
    return _gravar_modo(m, ref)


def _audit(evento, detalhe):
    try:
        BASE.mkdir(mode=0o700, parents=True, exist_ok=True)
        with AUDIT.open("a") as f:
            f.write(json.dumps({"em": iso(agora_tz()), "evento": evento, "modo": modo(), **detalhe}, ensure_ascii=False, default=str) + "\n")
        os.chmod(AUDIT, 0o600)
    except Exception:
        pass


def _db():
    BASE.mkdir(mode=0o700, parents=True, exist_ok=True)
    c = sqlite3.connect(DB, timeout=5)
    c.execute("pragma journal_mode=wal")
    c.execute("""create table if not exists concessoes (grant_id text primary key, escopo text not null, plano_id text not null,
        tarefa integer not null, rota text not null, modelo text not null, parts text not null, parts_sha text not null, prova text not null,
        criado real not null, expira real not null, consumido real, attempt_id text unique)""")
    c.execute("create table if not exists acompanhamento (tarefa integer primary key, dono text not null, desde real not null, expira real not null)")
    c.execute("create table if not exists conflitos (id integer primary key autoincrement, em real not null, tarefa integer, dono text, pretendente text, modo text)")
    c.execute("create table if not exists ordens_usadas (ref text primary key, uso text not null, plano_id text, em real not null)")
    # Revogações por tarefa (sobrevivem ao plano): missão nova na tarefa só com ordem do titular posterior à última revogação.
    c.execute("create table if not exists revogacoes (id integer primary key autoincrement, tarefa integer not null, plano_id text, em real not null, ref text)")
    # Segunda verificação (EVIDENCIA_CICLO-4): conclusão que a delegação fechou pela evidência conferida. Se a verificação for
    # desfeita depois, a delegação reabre a tarefa para o titular e avisa que a conclusão anunciada foi desfeita.
    c.execute("create table if not exists conclusoes_anunciadas (tarefa integer primary key, plano_id text, ref text, em real not null, "
              "desfeita real, motivo text, reaberta real)")
    # Concessão consumida cuja reserva R1 falhou antes da fila: o remetente marca; a conciliação confirma pela ausência do registro R1.
    if "nao_enviado" not in {r[1] for r in c.execute("pragma table_info(concessoes)")}:
        c.execute("alter table concessoes add column nao_enviado text")
    # Sexta verificação (EC-R7-5 e R7-7): instante em que o painel aceitou o fechamento pela delegação.
    if "fechada" not in {r[1] for r in c.execute("pragma table_info(conclusoes_anunciadas)")}:
        c.execute("alter table conclusoes_anunciadas add column fechada real")
    os.chmod(DB, 0o600)
    return c


def _usar_ordem(ref, uso, plano_id, agora):
    """Uma mensagem do titular autoriza UMA coisa (uma missão, uma evidência ou uma troca de modo). Reuso é recusado."""
    try:
        with _db() as c:
            c.execute("insert into ordens_usadas(ref,uso,plano_id,em) values(?,?,?,?)", (str(ref), str(uso), plano_id, agora.timestamp()))
    except sqlite3.IntegrityError:
        raise ValueError("mensagem do titular já usada como autorização ou evidência: " + str(ref)[:80])
    except sqlite3.Error as e:
        raise ValueError("registro de ordens indisponível: " + type(e).__name__)


def _palavras(s):
    return {w for w in re.findall(r"[a-z0-9]{4,}", norm(s))} - VAZIAS


def _especificas(s):
    """Palavras que identificam o assunto (sem as genéricas do domínio). Usadas para provar que ordem e recebimento são DESTE assunto;
    a varredura de cancelamento continua usando _palavras (mais ampla, direção restritiva)."""
    return _palavras(s) - GENERICAS


def _cita_tarefa(texto, tid):
    """#205 cita a tarefa 205, mas não a 2057."""
    return re.search(r"#" + re.escape(str(tid)) + r"(?!\d)", norm(texto)) is not None


def _nomes_destinatarios(m):
    return [str(d.get("nome")) for d in (m.get("destinatarios") or []) if d.get("nome")]


def _ancoras_do_assunto(m, texto_ordem):
    """O que prova que um recebimento é DESTE assunto: o nome de um destinatário, a tarefa (#id) ou uma palavra específica que
    esteja ao mesmo tempo no objetivo e na ordem do titular (o objetivo sozinho é escrito pelo chamador)."""
    return _especificas(m.get("objetivo", "")) & _especificas(texto_ordem or "")


def _contem(texto, trecho):
    t, x = norm(texto), norm(trecho)
    return bool(x) and re.search(r"(?<![a-z0-9])" + re.escape(x) + r"(?![a-z0-9])", t) is not None


def _rota(dest):
    from isis_r1_integridade_v1 import route_canonical
    return route_canonical(dest)


def _mesma_rota(a, b):
    try:
        from isis_identidade_destinatario import mesma_rota
        return bool(mesma_rota(a, b))
    except Exception:
        try:
            return _rota(a) == _rota(b)
        except Exception:
            return False


def chats_da_rota(rota):
    """Todas as conversas da rota (telefone e @lid), pelo mesmo critério da saudação/agenda (isis_saudacao._jids).
    Falha = None (quem chama trata como desconhecido e bloqueia)."""
    try:
        import isis_saudacao as S
        js, grupo = S._jids(rota)
        if grupo:
            return None
        out = {j for j in js if j.endswith(("@lid", "@s.whatsapp.net"))}
        return out or None
    except Exception:
        return None


def _digitos(x):
    return re.sub(r"\D", "", str(x or "").split("@")[0])


# ------------------------------------------------------------------------------------------------- proveniência e origem
def verificar_origem_titular(message_id, *, chats=None, db=None):
    """Autentica uma ordem do titular pela conversa própria no WhatsApp (somente leitura do coletor).
    Prova: outbound, ID que não é do socket da Ísis (3EB0), evento messages.upsert, sem prefixo da Ísis, não é reação nem
    encaminhamento. Isto prova AUTORIA; o que a mensagem autoriza é conferido por quem a usa (prazo, conteúdo, uso único)."""
    mid = str(message_id or "")
    chats = tuple(chats or titular_chats())
    if not chats:
        return {"ok": False, "motivo": "conversa_propria_desconhecida"}
    if not re.fullmatch(r"[A-Za-z0-9_-]{6,64}", mid):
        return {"ok": False, "motivo": "id_invalido"}
    if mid.upper().startswith("3EB0"):
        return {"ok": False, "motivo": "id_do_socket_da_isis"}
    try:
        q = ",".join("?" * len(chats))
        with _ro(db or COLETOR) as c:
            rows = c.execute(f"select ts_ms,chat_jid,direction,source,message_id,coalesce(content,''),coalesce(media_type,''),coalesce(raw_json,'') "
                             f"from messages where chat_jid in ({q}) and message_id=?", (*chats, mid)).fetchall()
    except Exception as e:
        return {"ok": False, "motivo": "coletor_indisponivel", "erro": type(e).__name__}
    if not rows:
        return {"ok": False, "motivo": "mensagem_nao_encontrada_na_conversa_propria"}
    textos = {r[5] for r in rows}
    if len(textos) != 1:
        return {"ok": False, "motivo": "registros_divergentes"}
    for ts, chat, direcao, fonte, _m, conteudo, mtype, raw in rows:
        if direcao != "outbound":
            return {"ok": False, "motivo": "nao_e_do_titular"}
        if fonte not in FONTES_EVENTO_WA:
            return {"ok": False, "motivo": "fonte_nao_e_evento_whatsapp"}
        if PREFIXO_ISIS.match(conteudo or ""):
            return {"ok": False, "motivo": "texto_da_isis"}
        if mtype == "reaction" or '"reactionMessage"' in raw or norm(conteudo).startswith("[reacao"):
            return {"ok": False, "motivo": "reacao"}
        if '"protocolMessage"' in raw:
            return {"ok": False, "motivo": "mensagem_de_protocolo"}
        if re.search(r'"isForwarded"\s*:\s*true', raw) or re.search(r'"forwardingScore"\s*:\s*[1-9]', raw):
            return {"ok": False, "motivo": "encaminhada"}
        if not str(conteudo).strip():
            return {"ok": False, "motivo": "sem_texto"}
    ts = min(r[0] for r in rows)
    texto = rows[0][5]
    # "texto": trecho para exibição. "texto_integral": a ordem inteira, para decidir o que ela autoriza (revisão da rodada 3, AUT-06):
    # restrição ou cancelamento depois do caractere 500 também vale. Não é gravado em lugar nenhum.
    return {"ok": True, "classe": "TITULAR_VERIFICADO", "ref": "wa:" + mid, "ts_ms": int(ts), "texto_sha": sha(texto), "texto": texto[:500],
            "texto_integral": texto}


def mensagem_titular_na_conversa(message_id, rota, *, desde_ms=None, ate_ms=None, db=None):
    """Prova de vínculo: o próprio titular escreveu ao destinatário (outbound não-3EB0 na conversa da rota), dentro da janela.
    Devolve o texto da mensagem (para ancorar os campos do modelo) ou None."""
    mid = str(message_id or "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{6,64}", mid) or mid.upper().startswith("3EB0"):
        return None
    chats = chats_da_rota(rota)
    if not chats:
        return None
    desde = int(desde_ms if desde_ms is not None else (time.time() - 30 * 86400) * 1000)
    ate = int(ate_ms if ate_ms is not None else 9e15)
    try:
        q = ",".join("?" * len(chats))
        with _ro(db or COLETOR) as c:
            rows = c.execute(f"select chat_jid,direction,source,coalesce(content,''),coalesce(raw_json,'') from messages where chat_jid in ({q}) and message_id=? "
                             "and direction='outbound' and ts_ms>=? and ts_ms<=?", (*sorted(chats), mid, desde, ate)).fetchall()
    except Exception:
        return None
    for r in rows:
        if r[2] not in FONTES_EVENTO_WA or PREFIXO_ISIS.match(r[3]) or not str(r[3]).strip():
            continue
        if _msg_descartavel(r[3], r[4]):
            continue
        return r[3]
    return None


def classificar_proveniencia(origem):
    """origem: {"tipo": "whatsapp_titular"|"control_event"|"terceiro"|"agente", "ref": ...}. Rótulo declarado nunca vira titular verificado."""
    origem = origem or {}
    tipo = origem.get("tipo")
    if tipo == "whatsapp_titular":
        v = verificar_origem_titular(str(origem.get("ref", "")).removeprefix("wa:"))
        return {"classe": "TITULAR_VERIFICADO" if v["ok"] else "NAO_VERIFICADA", **v}
    if tipo == "control_event":
        try:
            num = int(str(origem.get("ref", "")).split(":")[-1])
            with _ro(TASK_DB) as c:
                r = c.execute("select task_id,source,event_type from task_events where id=?", (num,)).fetchone()
        except Exception as e:
            return {"classe": "NAO_VERIFICADA", "ok": False, "motivo": "control_indisponivel", "erro": type(e).__name__}
        if not r:
            return {"classe": "NAO_VERIFICADA", "ok": False, "motivo": "evento_inexistente"}
        fonte = str(r[1] or "")
        if fonte in FONTES_DECLARADAS or fonte.startswith("painel-web-chat-unificado:"):
            return {"classe": "DECLARADA_CONFIAVEL", "ok": True, "fonte": fonte, "tarefa": r[0], "ref": "event:%d" % num}
        if fonte.startswith("whatsapp"):
            return {"classe": "TERCEIRO", "ok": True, "fonte": fonte, "tarefa": r[0], "ref": "event:%d" % num}
        return {"classe": "AGENTE", "ok": True, "fonte": fonte, "tarefa": r[0], "ref": "event:%d" % num}
    if tipo == "terceiro":
        return {"classe": "TERCEIRO", "ok": True}
    return {"classe": "AGENTE", "ok": True}


# ------------------------------------------------------------------------------------------------------------- contrato
CAMPOS_OBRIGATORIOS = ("objetivo", "criterio_conclusao", "responsavel", "executor_atual", "origem", "proxima_revisao", "acoes", "expira_em")


def validar_contrato(m, *, agora=None):
    """Valida a estrutura do contrato. Não decide autoridade (a representação da missão não autoriza nada por si)."""
    agora = agora or agora_tz()
    erros = []
    if not isinstance(m, dict):
        return ["contrato não é objeto"]
    for k in CAMPOS_OBRIGATORIOS:
        if m.get(k) in (None, "", [], {}):
            erros.append("campo obrigatório ausente: " + k)
    if erros:
        return erros
    if not 5 <= len(str(m["objetivo"]).strip()) <= 600:
        erros.append("objetivo verificável de 5 a 600 caracteres")
    crit = m.get("criterio_conclusao") or {}
    if not isinstance(crit, dict) or crit.get("tipo") not in ("payment_receipt", "delivery_receipt", "confirmed_booking", "document", "technical_test",
                                                              "verified_response", "other") or len(str(crit.get("descricao", ""))) < 5:
        erros.append("critério de conclusão com tipo de evidência e descrição")
    o = m.get("origem") or {}
    if o.get("tipo") not in ("whatsapp_titular", "control_event", "terceiro", "agente") or not o.get("ref") and o.get("tipo") in ("whatsapp_titular", "control_event"):
        erros.append("origem com tipo e referência")
    acoes = m.get("acoes") or {}
    for k in ("permitidas", "proibidas", "condicionais"):
        if not isinstance(acoes.get(k, []), list):
            erros.append("acoes." + k + " deve ser lista")
    todas = ACOES_INTERNAS | ACOES_COMUNICACAO | ACOES_INDELEGAVEIS | ACOES_NEGADAS
    for a in acoes.get("permitidas", []) + acoes.get("condicionais", []):
        if a not in todas:
            erros.append("ação fora do catálogo: " + str(a))
        if a in ACOES_NEGADAS:
            erros.append("ação negada não pode ser permitida por contrato: " + a)
    pr, ex = dt(m.get("proxima_revisao")), dt(m.get("expira_em"))
    if not pr or not ex:
        erros.append("próxima revisão e expiração em ISO-8601")
    elif ex <= agora or ex > agora + timedelta(days=90):
        erros.append("expiração futura em até 90 dias")
    elif pr > ex:
        erros.append("próxima revisão antes da expiração")
    elif pr > agora + timedelta(hours=REVISAO_MAX_H):
        erros.append("próxima revisão em até %d h (a prova de executor do Attention não se sustenta sem revisão)" % REVISAO_MAX_H)
    for d in m.get("destinatarios", []) or []:
        if not isinstance(d, dict) or not d.get("rota"):
            erros.append("destinatário sem rota")
            continue
        if str(d["rota"]).endswith("@g.us"):
            erros.append("grupo não entra em contrato V1 (trava de grupo preservada)")
        if d.get("nome") is not None and not re.fullmatch(r"[A-Za-zÀ-ÖØ-öø-ÿ][A-Za-zÀ-ÖØ-öø-ÿ']{1,19}(?: [A-Za-zÀ-ÖØ-öø-ÿ']{1,20}){0,2}", str(d["nome"])):
            erros.append("nome do destinatário: até 3 palavras, só letras")
    j = m.get("janela_operacional")
    if j is not None:
        try:
            ini, fim = int(j["inicio"]), int(j["fim"])
            if not 0 <= ini < fim <= 24:
                raise ValueError
            if j.get("dias") is not None and (not isinstance(j["dias"], list) or not j["dias"] or any(int(x) != x or not 0 <= x <= 6 for x in j["dias"])):
                raise ValueError
        except Exception:
            erros.append("janela operacional inválida")
    lim = m.get("limites") or {}
    for k in ("max_mensagens", "max_por_dia", "intervalo_min"):
        if k in lim and (not isinstance(lim[k], int) or isinstance(lim[k], bool) or lim[k] < 0):
            erros.append("limite " + k + " deve ser inteiro >= 0 (o contrato só estreita o escopo)")
    deps = m.get("dependencias", [])
    if not isinstance(deps, list) or any(not isinstance(x, dict) or not x.get("tipo") or not x.get("ref") for x in deps):
        erros.append("dependências: lista de {tipo, ref}")
    chave = crit.get("chave") if isinstance(crit, dict) else None
    if chave is not None and (chave not in CRITERIOS_CONCLUSAO or crit.get("tipo") not in CRITERIOS_CONCLUSAO[chave]["tipos"]):
        erros.append("critério de conclusão: chave fora do catálogo ou incompatível com o tipo de evidência")
    if lim.get("valor_max") is not None and o.get("tipo") != "whatsapp_titular":
        erros.append("limite de valor só por ordem autenticada do titular (sem teto genérico)")
    return erros


def contrato_padrao(plano, origem, *, destinatarios=None, escopo=None, executor="isis-pra", agora=None):
    """Missão simples sem formulário: deriva do plano PRA e da tarefa. Comunicação só entra se houver destinatário vinculado;
    o escopo operacional é só uma referência e não autoriza nada enquanto não estiver homologado."""
    agora = agora or agora_tz()
    prazo = dt(plano.get("deadline")) or agora + timedelta(days=2)
    expira = min(max(prazo + timedelta(days=1), agora + timedelta(hours=2)), agora + timedelta(days=90))
    permitidas = ["ler", "registrar_contexto", "diagnosticar", "reconciliar", "preparar_previa", "agendar_revisao", "anexar_evidencia"]
    if destinatarios:
        permitidas.append("enviar_mensagem")
    crit = {"tipo": plano.get("evidence_kind") or "other", "descricao": plano.get("criterion") or ""}
    if crit["tipo"] == "delivery_receipt":
        crit["chave"] = "recebimento_confirmado_pelo_titular"
    return {"objetivo": plano.get("objective") or "", "criterio_conclusao": crit,
            "responsavel": "valmont", "executor_atual": executor, "origem": origem, "destinatarios": destinatarios or [],
            "prazo_real": plano.get("deadline"), "proxima_revisao": iso(min(agora + timedelta(hours=2), expira)), "expira_em": iso(expira),
            "autorizacoes": [{"escopo": escopo, "ref": origem.get("ref"), "versao": 1}] if escopo else [],
            "acoes": {"permitidas": permitidas, "proibidas": ["pagar", "transferir", "compartilhar_credencial", "falar_como_valmont"], "condicionais": []},
            "limites": {}, "proxima_acao": plano.get("allowed") or ""}


def normalizar_contrato(m, plano, *, agora=None):
    """Campos de estado (evidências, tentativas, reconciliação, revogação, carimbos da origem) são do servidor: o que vier
    do chamador nesses campos é descartado. Prova de origem só entra pela verificação feita em anexar_missao."""
    agora = agora or agora_tz()
    m = json.loads(json.dumps(m, ensure_ascii=False))
    o = m.get("origem") or {}
    m["origem"] = {"tipo": o.get("tipo"), "ref": o.get("ref")}
    m["destinatarios"] = [{k: d.get(k) for k in ("rota", "vinculo", "nome") if d.get(k) is not None} for d in (m.get("destinatarios") or []) if isinstance(d, dict)]
    m["evidencias"] = []
    m["tentativas"] = []
    for k in ("reconciliado_ate_ms", "reconciliadas_refs", "cobranca", "cursor_coletor", "conclusao_pendente", "aguardando", "desfazer_pendente", "estagio",
              "tarefa_encerrada_vista"):
        m.pop(k, None)
    m.setdefault("versao", 1)
    m["id"] = "m-" + plano["id"]
    m["plano_id"] = plano["id"]
    m["tarefa_id"] = plano["task_id"]
    m.setdefault("destinatarios", [])
    m.setdefault("autorizacoes", [])
    m.setdefault("limites", {})
    m.setdefault("dependencias", [])
    m.setdefault("escalar_se", ["prazo_real_em_risco", "decisao_indelegavel", "limite_de_tentativas"])
    m["revogacao"] = {"revogada": False, "em": None, "ref": None}
    m["criada_em"] = iso(agora)
    m.setdefault("prazo_real", plano.get("deadline"))
    m.setdefault("proxima_acao", "")
    return m


@contextlib.contextmanager
def _pra():
    """Leitura/gravação do estado PRA sob a trava do próprio PRA (mesmo arquivo, mesma trava, mesmo formato)."""
    import isis_pra as P
    with P.lock():
        d = P.read()
        yield P, d


def _ordem_autoriza(texto, objetivo, nomes=(), tid=None):
    """A mensagem do titular precisa delegar algo à Ísis e tratar do mesmo assunto do objetivo (palavra específica, não genérica
    do domínio). Com destinatário nomeado, a ordem precisa citar o destinatário ou a tarefa (#id): o objetivo é escrito pelo
    chamador e sozinho não prova a quem a ordem se refere. Cancelamento não autoriza."""
    t = norm(texto)
    if REVOGACAO.search(t):
        return "ordem_contem_cancelamento"
    if not DELEGA.search(t):
        return "ordem_nao_delega"
    cita = tid is not None and _cita_tarefa(texto, tid)
    if not cita and not _especificas(texto) & _especificas(objetivo):
        return "ordem_nao_trata_do_objetivo"
    if nomes and not cita and not any(_contem(texto, n) for n in nomes):
        return "ordem_nao_cita_o_destinatario"
    return None


# Terceira verificação (AUTORIDADE-1, 3, N2 e N3): a lista de proibições não fechava (cada verificação achou frase nova que
# liberava a cobrança). A ordem passa a ser lida por LISTA DE PERMISSÕES: cada oração precisa ser reconhecida como saudação,
# acompanhamento (leitura), horário informado, condição de atraso, pedido de relato ao titular, cobrança ou agradecimento, com
# vocabulário fechado. Qualquer oração desconhecida, pergunta ("?"), suspensão, pedido de aprovação ou objeto de contato que não é
# o destinatário deixa a ordem SÓ DE LEITURA (direção restritiva). A lista de proibições continua como segunda camada.
_PREPS = {"de", "do", "da", "dos", "das", "com", "sobre", "a", "o", "as", "os", "um", "uma", "pro", "pra", "pros", "pras", "para", "no",
          "na", "nos", "nas", "ao", "aos", "pelo", "pela", "pelos", "pelas", "seu", "sua", "seus", "suas", "esse", "essa", "desse", "dessa"}
_PREP_PESSOA = {"de", "do", "da", "dos", "das", "para", "pra", "pro", "pros", "pras", "com", "ao", "aos"}
_ASSUNTO = {"pedido", "pedidos", "entrega", "encomenda", "compra", "item", "itens", "produto", "produtos", "previsao", "status", "andamento",
            "prazo", "horario", "retorno", "resposta", "posicao", "atualizacao", "situacao", "confirmacao", "estimativa", "saida", "chegada",
            "nota", "fiscal", "mercadoria"}
# Quarta verificação (AUTORIDADE-M2): "numero" e "novo" valem só como vocabulário de cauda ("pedido numero 205", "cobra de novo"),
# nunca como objeto do verbo de contato ("pergunta pro novo", "cobra o numero novo" designam outra pessoa ou outra rota).
_SO_CAUDA = {"numero", "novo"}
# Quarta verificação (AUTORIDADE-M5): o complemento "que" do agradecimento só afirma o recebimento ("avisa o João que chegou").
# "avisa o João que ainda não chegou" não é agradecimento.
_RECEBIMENTO_AFIRMA = {"ja", "chegou", "chegaram", "recebi", "recebemos", "recebido", "recebida", "recebidos", "entregue", "entregues",
                       "certinho", "certo", "direitinho", "tudo", "bem", "aqui", "pedido", "entrega", "encomenda"}
# Sujeito aceito na condição "quando ... chegar" do agradecimento: o assunto da missão, nunca outra coisa ("quando a nota fiscal chegar").
_SUJEITO_CHEGADA = {"pedido", "pedidos", "entrega", "encomenda"}   # quinta verificação (AUT5-M5): sem anáfora ("quando isso chegar")
# Quinta verificação (AUT5-M5): depois do "que" do agradecimento, palavra de informação ("recebi a previsão") não é o assunto
# recebido, e o trecho precisa ter verbo de recebimento.
_ASSUNTO_INFO = {"previsao", "status", "andamento", "prazo", "horario", "retorno", "resposta", "posicao", "atualizacao", "situacao",
                 "confirmacao", "estimativa"}
_VERBO_RECEBIMENTO = {"chegou", "chegaram", "recebi", "recebemos", "recebido", "recebida", "recebidos", "entregue", "entregues"}
# Quinta verificação (AUT5-N2): objeto de preposição dativa ("pergunta pra", "fala com") é pessoa: só destinatário ou papel.
_DATIVO = {"pra", "pro", "pras", "pros", "para", "com", "ao", "aos"}
# Oração de relato ao titular com condição ("me avisa quando ele retornar") não pode preceder cobrança ou agradecimento: o alcance da
# condição ficaria ambíguo (quarta verificação, AUTORIDADE-M1).
_RELATO_CONDICAO = {"quando", "se", "assim", "depois", "logo", "apos", "enquanto"}
_STATUS_PALAVRAS = {"ja", "ainda", "nao", "sai", "saiu", "saindo", "chega", "chegou", "chegando", "vai", "esta", "ta", "foi", "entregue",
                    "entregou", "entregaram", "pronto", "pronta", "despachado", "despachada", "enviado", "enviada", "demora", "falta",
                    "previsto", "prevista", "caminho", "rota", "motoboy", "entregador", "mesmo"}
_RELATO_PALAVRAS = {"quando", "ele", "ela", "eles", "elas", "responder", "respondeu", "retornar", "retornou", "tiver", "novidade",
                    "novidades", "disser", "resultado", "tudo", "se"}
_TEMPO_PALAVRAS = {"hoje", "amanha", "ontem", "cedo", "tarde", "noite", "manha", "logo", "ja", "agora", "depois", "antes", "dia", "dias",
                   "semana", "mes", "hora", "horas", "minuto", "minutos", "proxima", "proximo", "quando", "enquanto", "durante", "vez", "vezes"}
_SAUDACAO = re.compile(r"(?:(?:isis|oi|ola|opa|bom dia|boa tarde|boa noite|por favor|pfv|pf|obrigad[oa]|valeu|beleza|blz|ok|okay)\s*)+")
_PERGUNTA_DE_STATUS = {"se", "quando", "que", "qual", "como", "onde", "quanto"}
_VERBO_LEITURA = re.compile(r"(?:acompanh\w*|monitor\w*|observ\w*|consult\w*|fi(?:ca|que|car) de olho|cuid(?:a|e|ar)|verific\w*|confer\w*|"
                            r"olh(?:a|e|ar)|ve|ver|veja|chec(?:a|ar)|cheque)\b")
_VERBO_RELATO = re.compile(r"me\s+(?:avis|confirm|fal|diz|dig|cont|respond|retorn|mand|pass|atualiz|inform|cham)\w*\b|"
                           r"(?:avis|confirm|fal|diz|cont|respond|retorn|mand|pass|inform|atualiz)\w*\b(?=.*\b(?:pra|para|a)\s+mim\b)")
_FIM_ATE = re.compile(r"\s*\bate\s+(?:(?:a|o)\s+)?(?:chegar|chegada|entregar|entrega|sair|saida|receber)$")
_FIM_SE_ATRASAR = re.compile(r"\s*\bse\s+(?:atras\w*|demor\w*)(?:\s+muito)?$")
_FIM_QUANDO_CHEGAR = re.compile(r"\s*\b(?:quando|assim que|depois que|logo que)\s+(?P<suj>(?:[a-z0-9#]+\s+){0,4}?)"
                                r"(?:cheg\w*|receb\w*|entreg\w*|for entregue)$")
_APROVACAO_NA_ORDEM = re.compile(r"\b(?:meu ok|meu aval|minha (?:autorizacao|aprovacao|confirmacao|liberacao)|me mostr\w*|me consult\w*|"
                                 r"me pergunt\w*|antes de (?:mandar|enviar|falar|cobrar)|melhor nao|so com\b|so se eu|quando eu|depois que eu|"
                                 r"se eu\b|eu (?:aviso|libero|autorizo|confirmo|mando|digo|falo)\b)")


def _nomes_tokens(nomes):
    return {w for n in nomes or () for w in re.findall(r"[a-z0-9]+", norm(n)) if len(w) >= 2}


_ARTIGOS = {"a", "o", "as", "os", "um", "uma", "uns", "umas", "seu", "sua", "seus", "suas", "meu", "minha", "meus", "minhas"}
_FIM_SINTAGMA = _PREP_PESSOA | {"e", "ou", "mas", "que", "se", "quando", "no", "na", "nos", "nas", "em", "ate", "sobre", "pelo", "pela"}


_VERBO_DE_PESSOA = {"lembrar", "avisar", "perguntar", "cobrar", "falar", "ligar", "pedir", "contatar", "contactar", "chamar", "agradecer",
                    "comunicar", "informar", "notificar", "orientar", "convidar", "acionar", "consultar", "solicitar", "questionar"}
# Sétima verificação (AUT6-OBJETO-ACUSATIVO e N2-OBJETO-PESSOA, resíduo): o mesmo verbo no imperativo ("Lembra a vizinha", "Cobra o
# contador", "Avise o porteiro") e objetivo cujo primeiro sintagma é papel de pessoa ("Agendar o eletricista", "Pagar o contador",
# "Visitar a vizinha", "Procurar o porteiro") também não dão assunto à ordem.
_VERBO_DE_PESSOA |= {"lembra", "lembre", "avisa", "avise", "pergunta", "pergunte", "cobra", "cobre", "fala", "fale", "liga", "ligue", "pede",
                     "peca", "contata", "contate", "contacta", "contacte", "chama", "chame", "agradece", "agradeca", "comunica", "comunique",
                     "informa", "informe", "notifica", "notifique", "orienta", "oriente", "convida", "convide", "aciona", "acione", "consulta",
                     "consulte", "solicita", "solicite", "questiona", "questione"}
_PESSOA_PAPEL = {"vizinho", "vizinha", "vizinhos", "vizinhas", "porteiro", "porteira", "zelador", "zeladora", "sindico", "sindica", "contador",
                 "contadora", "eletricista", "encanador", "encanadora", "pedreiro", "pintor", "pintora", "diarista", "faxineira", "faxineiro",
                 "baba", "professor", "professora", "medico", "medica", "dentista", "advogado", "advogada", "corretor", "corretora", "tecnico",
                 "tecnica", "mecanico", "mecanica", "jardineiro", "jardineira", "marceneiro", "vendedor", "vendedora", "gerente", "cliente",
                 "fornecedor", "fornecedora", "motorista", "entregador", "entregadora", "motoboy", "funcionario", "funcionaria", "socio",
                 "socia", "dono", "dona", "senhor", "senhora", "moco", "moca", "rapaz", "menino", "menina", "amigo", "amiga", "irmao",
                 "irma", "primo", "prima", "tio", "tia", "pai", "mae", "filho", "filha", "sogro", "sogra", "cunhado", "cunhada"}


def _assunto_do_objetivo(objetivo):
    """Substantivos do objetivo que podem aparecer como ASSUNTO da ordem ("a pizza do fornecedor sintético"). Quarta verificação
    (AUTORIDADE-N2): só o PRIMEIRO sintagma nominal, o objeto direto do verbo inicial ("Receber a pizza do fornecedor" dá "pizza";
    "Entregar o bolo para a vizinha" dá "bolo"; "Entregar o bolo e avisar maria" dá "bolo"). Para no primeiro "de/para/com/e/...":
    pessoa nunca entra, com ou sem artigo. Nunca nome próprio (maiúscula), palavra de tempo, de condição ou de cancelamento."""
    out = set()
    pal = re.findall(r"[^\W\d_]+", str(objetivo or ""))
    # Sexta verificação (AUT6-OBJETO-ACUSATIVO): verbo inicial cujo objeto é pessoa ("Lembrar a vizinha", "Cobrar o contador"): o
    # primeiro sintagma é pessoa e não vale como assunto (objeto aceito só destinatário da rota, papel genérico ou #id).
    if pal and norm(pal[0]) in _VERBO_DE_PESSOA:
        return out
    for w in pal[1:]:
        n = norm(w)
        if n in _ARTIGOS and not out:
            continue
        if n in _PESSOA_PAPEL and not out:
            return out
        if n in _FIM_SINTAGMA or w[0].isupper():
            break
        if len(n) >= 3 and n not in VAZIAS and n not in _TEMPO_PALAVRAS and not CONDICAO_NA_ORDEM.search(n) and not REVOGACAO.search(n) \
                and not SUSPENSAO.search(n):
            out.add(n)
        else:
            break
    return out


def _descricao_do_objetivo(objetivo):
    """Palavras do objetivo que podem DESCREVER o assunto na cauda da oração ("cobra a pizza do fornecedor sintético"), nunca como
    objeto do verbo de contato (quarta verificação, AUTORIDADE-N2: o objeto aceito vem só de _assunto_do_objetivo). Palavras de
    tempo, condição, cancelamento ou suspensão nunca entram."""
    out = set()
    # Quinta verificação (AUT5-DESCRICAO-VERBO): o verbo do objetivo ("receber", "entregar") e qualquer forma verbal em -ar/-er/-ir
    # não descrevem o assunto ("pergunta quando receber a nota" é condição, não pergunta de status).
    for w in re.findall(r"[^\W\d_]+", str(objetivo or ""))[1:]:
        n = norm(w)
        if re.search(r"(?:ar|er|ir)$", n):
            continue
        if len(n) >= 2 and n not in _TEMPO_PALAVRAS and not CONDICAO_NA_ORDEM.search(n) and not REVOGACAO.search(n) and not SUSPENSAO.search(n):
            out.add(n)
    return out


def _palavras_ok(toks, vocab):
    """Cada palavra está no vocabulário fechado; número só como identificador (#205, "pedido 11937")."""
    for i, w in enumerate(toks):
        if re.fullmatch(r"#?\d{8,}", w):
            return False   # sexta verificação (AUT6-NUMERO-TELEFONE): 8 ou mais dígitos é telefone (outra rota), não identificador
        # Quinta verificação (AUT5-M2-CAUDA): "numero" só antes de dígitos ou depois de pedido/nota ("pedido numero 205"); "novo"
        # só em "de novo". "o Joao no numero novo" manda usar outra rota: a ordem fica só de leitura.
        if w == "numero" and not ((i + 1 < len(toks) and re.fullmatch(r"#?\d+", toks[i + 1])) or (i > 0 and toks[i - 1] in ("pedido", "nota"))):
            return False
        if w == "novo" and not (i > 0 and toks[i - 1] == "de"):
            return False
        if w in vocab or re.fullmatch(r"#\d+", w):
            continue
        if w.isdigit() and i > 0 and toks[i - 1] in ("pedido", "nota", "numero", "n", "no", "#"):
            continue
        return False
    return True


def _objeto_e_resto(toks, aceitos, pessoas=None, dativo=False):
    """(objeto aceito?, resto). Primeira palavra depois das preposições: complemento ("se", "quando"), "de novo", ou objeto que
    precisa ser destinatário, papel genérico, #id, número ou assunto. Objeto desconhecido = outra pessoa (envenena a ordem).
    Quinta verificação (AUT5-N2): depois de preposição dativa ("pra", "pro", "com", "ao", inclusive a que o verbo já consumiu, como
    em "fala com") o objeto é pessoa e só vale destinatário da rota, papel genérico ou #id; palavra do objetivo não."""
    i = 0
    while i < len(toks) and toks[i] in _PREPS:
        dativo = dativo or toks[i] in _DATIVO
        i += 1
    if i >= len(toks) or toks[i] in _PERGUNTA_DE_STATUS:
        return True, toks[i:]
    if toks[i] == "novo" and i > 0 and toks[i - 1] == "de":
        return True, toks[i + 1:]
    w = toks[i]
    if dativo and pessoas is not None:
        return (w in pessoas or re.fullmatch(r"#?\d{1,7}", w) is not None), toks[i:]
    return (w in aceitos or re.fullmatch(r"#?\d{1,7}", w) is not None), toks[i:]


_VERBO_INTERROGATIVO = re.compile(r"(?:pergunt\w*|(?:ve|ver|veja|verific\w*|confer\w*|confirm\w*)\s+com)\b")


def _cauda_ok(cauda, ctx, complemento, depois=None):
    """Palavras depois do objeto: vocabulário fechado até o primeiro "se/quando/que..."; depois dele, só pergunta de status
    (palavras de status, nunca infinitivo de condição como "quando chegar a nota"). complemento: quais palavras abrem o trecho.
    depois: vocabulário do trecho depois do complemento (padrão: o da ordem mais as palavras de status)."""
    k = next((i for i, w in enumerate(cauda) if w in _PERGUNTA_DE_STATUS), len(cauda))
    if not _palavras_ok(cauda[:k], ctx["vocab"]):
        return False
    if k == len(cauda):
        return True
    # Quinta verificação (AUT5-DESCRICAO-VERBO): depois do complemento só as palavras aceitas e as de status (sem a descrição do
    # objetivo, que trazia o verbo dele).
    return cauda[k] in complemento and _palavras_ok(cauda[k + 1:], depois if depois is not None else ctx.get("depois_comp", ctx["vocab"] | _STATUS_PALAVRAS))


def _oracao_da_ordem(o, ctx):
    """Classifica uma oração: "neutra" (saudação, leitura, horário, condição de atraso, relato ao titular), "cobrar",
    "agradecer", "veneno" (contato com outra pessoa) ou None (não reconhecida)."""
    o = re.sub(r"^" + _LIDER, "", o).strip()
    if not o or _SAUDACAO.fullmatch(o):
        return "neutra"
    if re.fullmatch(r"se\s+(?:atras\w*|demor\w*)(?:\s+muito)?", o):
        return "neutra"
    hm = _HORARIO_INFORMADO.search(o)
    if hm and hm.end() == len(o) and _palavras_ok(o[:hm.start()].split(), ctx["vocab"]):
        # Quinta verificação (AUT5-HORARIO-SUJEITO-PESSOA): "o João chega às 15h" fala da pessoa, não do pedido; não é horário previsto.
        suj = [w for w in o[:hm.start()].split() if w not in _ARTIGOS]
        # Sexta verificação (HORARIO-SUJEITO-PESSOA e AUT5-M5): lista de permissões; o sujeito do horário tem de ser o assunto da
        # missão ("o pedido", "a pizza", "a entrega", "a saída"). "A vizinha", "a nota fiscal" ou "a previsão chega às 15h" fala de
        # outra coisa: a ordem fica só de leitura (também fecha a anáfora zero de "agradece quando chegar").
        if suj and suj[0] not in (ctx.get("sujeito", set()) | {"saida", "chegada"}):
            return None
        return "neutra"
    rel = _VERBO_RELATO.match(o)
    if rel:
        resto = re.sub(r"\b(?:pra|para|a)\s+mim\b", " ", o[rel.end():]).split()
        if not _palavras_ok(resto, ctx["vocab"] | _STATUS_PALAVRAS | _RELATO_PALAVRAS):
            return None
        return "neutra_cond" if set(resto) & _RELATO_CONDICAO else "neutra"
    for tipo, padrao in (("cobrar", ctx["cobrar"]), ("agradecer", ctx["agradecer"])):
        mm = padrao.match(o)
        if not mm:
            continue
        resto = o[mm.end():]
        if tipo == "cobrar":
            resto = _FIM_SE_ATRASAR.sub("", resto)
            # só verbo de pergunta tem complemento ("pergunta pro João se saiu"); "cobra quando..." é condição
            complemento = _PERGUNTA_DE_STATUS if _VERBO_INTERROGATIVO.match(o) else set()
        else:
            q = _FIM_QUANDO_CHEGAR.search(resto)
            if q:
                # Quarta verificação (AUTORIDADE-M1): o sujeito da chegada só pode ser o assunto da missão ("quando chegar",
                # "quando a pizza chegar"); "quando a nota fiscal chegar" é outra condição e a ordem fica só de leitura.
                if not _palavras_ok(q.group("suj").split(), _PREPS | ctx["sujeito"]):
                    return None
                resto = resto[:q.start()]
                tipo = "agradecer_cond"
            complemento = {"que"}   # "avisa o fornecedor que a pizza chegou"
        dativo = bool(re.search(r"\b(?:com|pr[ao]s?|para|ao|aos)\s*$", o[:mm.end()]))
        aceito, cauda = _objeto_e_resto(resto.split(), ctx["aceitos"], ctx.get("pessoas"), dativo)
        if not aceito:
            return "veneno"
        depois = None
        if tipo != "cobrar":
            # depois do "que", o sujeito do recebimento é o assunto da missão ("o pedido chegou", "a pizza chegou"), nunca outra coisa
            # ("a nota fiscal chegou", "o motoboy chegou") nem informação ("recebi a previsão")
            depois = _PREPS | ctx["sujeito"] | (_RECEBIMENTO_AFIRMA - {"tudo", "certo", "bem"}) | _VERBO_RECEBIMENTO
        if not _cauda_ok(cauda, ctx, complemento, depois):
            return None
        if tipo != "cobrar" and "que" in cauda and not set(cauda[cauda.index("que") + 1:]) & _VERBO_RECEBIMENTO:
            return None   # quinta verificação (AUT5-M5): "avisa que tudo certo" não afirma recebimento
        return tipo
    lm = _VERBO_LEITURA.match(o)
    if lm:
        cauda = _FIM_ATE.sub("", o[lm.end():]).split()
        if not _cauda_ok(cauda, ctx, _PERGUNTA_DE_STATUS):
            return None
        # Quinta verificação (AUT5-M1-LEITURA): leitura com complemento ("olha quando sai a nota") tem o mesmo alcance ambíguo da
        # condição do relato: seguida de cobrança ou agradecimento, a ordem fica só de leitura.
        return "neutra_cond" if any(w in _PERGUNTA_DE_STATUS for w in cauda) else "neutra"
    return None


_ORDEM_COBRAR_INICIO = re.compile(_VERBO_COBRAR)
_ORDEM_AGRADECER_INICIO = re.compile(_VERBO_AGRADECER)


def finalidades_da_ordem(texto, nomes=None, objetivo=None):
    """O que uma ordem (ou o campo "allowed" do plano PRA) autoriza, por ação concreta. Sempre inclui "ler". "comunicar" e a
    finalidade de cada modelo só entram quando TODAS as orações da ordem são reconhecidas pela gramática fechada (terceira
    verificação) e há verbo de contato no imperativo cujo objeto é o destinatário (nomes), papel genérico, #id ou assunto.
    Condição de atraso e horário previsto ficam em condicoes_da_ordem."""
    t = norm(texto)
    if not t or "?" in str(texto) or SO_LEITURA.search(t) or REVOGACAO.search(t) or SUSPENSAO.search(t) or REVOGACAO_AMBIGUA.search(t) \
            or _APROVACAO_NA_ORDEM.search(t):
        return {"ler"}
    assunto = _assunto_do_objetivo(objetivo)
    aceitos = _nomes_tokens(nomes) | _PAPEIS | _ASSUNTO | assunto
    pessoas = _nomes_tokens(nomes) | _PAPEIS
    ctx = {"vocab": _PREPS | aceitos | _SO_CAUDA | _descricao_do_objetivo(objetivo), "aceitos": aceitos, "cobrar": _ORDEM_COBRAR_INICIO, "agradecer": _ORDEM_AGRADECER_INICIO,
           "sujeito": assunto | _SUJEITO_CHEGADA, "pessoas": pessoas, "depois_comp": _PREPS | aceitos | _STATUS_PALAVRAS}
    tipos = []
    for o in _ORACAO_SEP.split(t):
        k = _oracao_da_ordem(" ".join(o.split()), ctx)
        if k is None or k == "veneno":
            return {"ler"}
        tipos.append(k)
    # Quarta verificação (AUTORIDADE-M1): oração com condição (relato "me avisa quando ele retornar" ou agradecimento "quando
    # chegar") seguida de cobrança ou agradecimento: o alcance da condição é ambíguo, então a ordem fica só de leitura.
    for i, k in enumerate(tipos):
        if k in ("neutra_cond", "agradecer_cond") and any(x in ("cobrar", "agradecer", "agradecer_cond") for x in tipos[i + 1:]):
            return {"ler"}
    f = {"ler"}
    if "cobrar" in tipos:
        f |= {"comunicar", "cobrar_previsao"}
    if "agradecer" in tipos or "agradecer_cond" in tipos:
        f |= {"comunicar", "confirmar_recebimento"}
    return f


def condicoes_da_ordem(texto, ts_ms):
    """Condição de atraso ("se atrasar/demorar") e horário previsto informado pelo titular na ordem (AUTORIDADE-2 e 7).
    previsto_ms: hora do mesmo dia da ordem (posterior a ela) ou minutos/horas depois da ordem ("em 10 horas" é relativo:
    terceira verificação, AUTORIDADE-N1); período sem hora ou hora já passada no momento da ordem = desconhecido (None)."""
    t = norm(texto)
    out = {"atraso": bool(_SE_ATRASAR.search(t)), "previsto_ms": None}
    todos = list(_HORARIO_INFORMADO.finditer(t))
    # Quarta verificação (AUTORIDADE-M3): com mais de um horário informado (saída e chegada, previsão antiga e corrigida) ou com
    # horário só de saída, a base do atraso é desconhecida: previsto_ms fica None e "se atrasar" pede aprovação literal.
    if len(todos) != 1 or not ts_ms:
        return out
    mm = todos[0]
    if re.match(r"(?:sai|saem|vai sair|deve sair|ficou de sair|previsao\s+de\s+saida)\b", mm.group(0)):
        return out
    # Quinta verificação (AUT5-M3): a oração inteira do horário conta ("saída prevista pra 9h"): saída, despacho, coleta ou
    # retirada em qualquer ponto dela deixam a base desconhecida. Só chegada ou entrega servem de base para o atraso.
    ini = max([x.end() for x in _ORACAO_SEP.finditer(t) if x.end() <= mm.start()], default=0)
    fim = min([x.start() for x in _ORACAO_SEP.finditer(t) if x.start() >= mm.end()], default=len(t))
    if re.search(r"\b(?:said\w*|sai|saem|sair|saira|saindo|saiu|despach\w*|colet\w*|retir\w*)\b", t[ini:fim]):
        return out
    base = datetime.fromtimestamp(int(ts_ms) / 1000, TZ)
    try:
        if mm.group("h") or mm.group("h2") or mm.group("h3"):
            hh = int(mm.group("h") or mm.group("h2") or mm.group("h3"))
            mi = int(mm.group("mi") or mm.group("m2") or mm.group("mi3") or 0)
            if hh > 23 or mi > 59:
                return out
            prev = base.replace(hour=hh, minute=mi, second=0, microsecond=0)
            if prev > base:
                out["previsto_ms"] = int(prev.timestamp() * 1000)
        elif mm.group("relh"):
            out["previsto_ms"] = int(ts_ms) + int(mm.group("relh")) * 3600000
        elif mm.group("umah"):
            out["previsto_ms"] = int(ts_ms) + 60 * 60000
        elif mm.group("rel"):
            out["previsto_ms"] = int(ts_ms) + int(mm.group("rel")) * 60000
        elif mm.group("meia"):
            out["previsto_ms"] = int(ts_ms) + 30 * 60000
    except (ValueError, OverflowError):
        pass
    return out


def _condicao_atraso(cond, agora):
    """(decisão, motivo) quando a condição de atraso da ordem ainda não autoriza a cobrança; None quando não há condição ou ela
    já ocorreu (horário previsto + tolerância vencidos)."""
    if not (cond or {}).get("atraso"):
        return None
    prev = (cond or {}).get("previsto_ms")
    if not prev:
        return "REQUER_APROVACAO_LITERAL", "condicao_atraso_sem_horario_previsto"
    if agora.timestamp() * 1000 < int(prev) + TOLERANCIA_ATRASO_MIN * 60000:
        return "BLOQUEADA", "condicao_atraso_ainda_nao_ocorreu"
    return None


def _dependencia_satisfeita(dep):
    """Só dependência verificável conta como satisfeita: tarefa do Ísis Control concluída. Qualquer outra forma fica pendente."""
    if not isinstance(dep, dict) or dep.get("tipo") != "tarefa":
        return False
    try:
        tid = int(str(dep.get("ref", "")).lstrip("#t"))
    except ValueError:
        return False
    t = _tarefa(tid)
    return bool(t) and norm(t.get("status")) in ("concluida", "concluido")


def _restricoes_reais(plano, m, acao, agora):
    """Restrições reais e cumulativas (devolução GPT, AE-02): PRA (escopo, prazo, alcance do plano, tentativa incerta), contrato
    (prazo real, ações condicionais e permitidas, limites) e dependências. Cada uma só restringe; nenhuma amplia por inferência."""
    if plano.get("scope") != "existing_authorization":
        return "BLOQUEADA", "pra_escopo_nao_permite_contato:" + str(plano.get("scope"))[:30]
    dl = dt(plano.get("deadline"))
    if not dl or dl <= agora:
        return "BLOQUEADA", "prazo_do_plano_vencido_ou_ausente"
    if "comunicar" not in finalidades_da_ordem(plano.get("allowed") or ""):
        return "BLOQUEADA", "plano_pra_nao_permite_contato"
    if any(a.get("status") in ("prepared", "uncertain") for a in plano.get("attempts") or []):
        return "BLOQUEADA", "pra_tentativa_incerta"
    pr = m.get("prazo_real")
    if pr and (not dt(pr) or dt(pr) <= agora):
        return "BLOQUEADA", "prazo_real_vencido"
    if _entrega_alem_do_andamento(plano, m, agora):
        return "BLOQUEADA", "entrega_alem_do_prazo_de_andamento"
    acoes = m.get("acoes") or {}
    if acao in (acoes.get("condicionais") or []):
        return "REQUER_APROVACAO_LITERAL", "acao_condicional_no_contrato"
    if acao not in (acoes.get("permitidas") or []):
        return "REQUER_APROVACAO_LITERAL", "acao_fora_do_contrato"
    lim = m.get("limites") or {}
    for k in ("max_mensagens", "max_por_dia", "intervalo_min"):
        if k in lim and (not isinstance(lim[k], int) or isinstance(lim[k], bool) or lim[k] < 0):
            return "BLOQUEADA", "limite_do_contrato_invalido:" + k
    if lim.get("max_mensagens") == 0 or lim.get("max_por_dia") == 0:
        return "BLOQUEADA", "limite_do_contrato_zero"
    for dep in m.get("dependencias") or []:
        if not _dependencia_satisfeita(dep):
            return "BLOQUEADA", "dependencia_pendente:" + str(dep.get("ref") if isinstance(dep, dict) else dep)[:40]
    return None


def _marcos_da_tarefa(d, tarefa, plano_id):
    """Última revogação e última ordem já usada por missões da mesma tarefa, em TODOS os planos (e revogações gravadas no
    banco da AE, que sobrevivem ao plano). Missão vigente em outro plano também é devolvida."""
    rev_ms, ordem_ms, vigente_outro = 0, 0, None
    for q in (d.get("plans") or {}).values():
        if q.get("task_id") != tarefa or not q.get("missao"):
            continue
        mq = q["missao"]
        r = dt((mq.get("revogacao") or {}).get("em"))
        if (mq.get("revogacao") or {}).get("revogada") and r:
            rev_ms = max(rev_ms, int(r.timestamp() * 1000))
        ordem_ms = max(ordem_ms, int((mq.get("origem") or {}).get("ts_ms") or 0))
        if q.get("id") != plano_id and _vigente(q):
            vigente_outro = q.get("id")
    with _db() as c:
        r = c.execute("select max(em) from revogacoes where tarefa=?", (int(tarefa),)).fetchone()
    if r and r[0]:
        rev_ms = max(rev_ms, int(r[0] * 1000))
    return rev_ms, ordem_ms, vigente_outro


def anexar_missao(plano_id, contrato, *, agora=None):
    """Anexa o contrato ao plano PRA. No modo off nada é anexado (comportamento vigente). Ordem do titular: no máximo 24 h,
    nunca futura, delega e trata do objetivo, uso único. Missão revogada só é substituída por ordem nova, posterior à revogação."""
    agora = agora or agora_tz()
    if modo() == "off":
        raise ValueError("modo off: a Autonomia Executiva não anexa missão (comportamento vigente preservado)")
    erros = validar_contrato(contrato, agora=agora)
    if erros:
        raise ValueError("; ".join(erros))
    prov = classificar_proveniencia(contrato["origem"])
    titular = prov["classe"] == "TITULAR_VERIFICADO"
    if titular:
        agora_ms = int(agora.timestamp() * 1000)
        if not agora_ms - ORIGEM_IDADE_MAX_H * 3600000 <= int(prov["ts_ms"]) <= agora_ms + 60000:
            raise ValueError("ordem do titular fora do prazo para anexar missão (%d h)" % ORIGEM_IDADE_MAX_H)
    with _pra() as (P, d):
        m = _anexar_em(P, d, plano_id, contrato, prov, agora)
    _audit("missao_anexada", {"plano": plano_id, "origem": prov["classe"]})
    return {"ok": True, "missao": m["id"], "origem": prov["classe"]}


_OBJ_PREVISAO = re.compile(r"\b(?:previs\w*|prazo|horario|quando (?:sai|chega))\b")
_OBJ_RECEBIMENTO = re.compile(r"\b(?:receb\w*|cheg\w*)\b")


def _anexar_em(P, d, plano_id, contrato, prov, agora):
    """Corpo de anexar_missao sob a trava do PRA que QUEM CHAMA já segura (o tick do PRA passa P e d: trava de novo no mesmo
    processo seria impasse). Mesmas regras para a linha de comando e para a admissão automática do ciclo (AE-09)."""
    titular = prov["classe"] == "TITULAR_VERIFICADO"
    p = d["plans"].get(plano_id)
    if not p or p["state"] not in P.ACTIVE:
        raise ValueError("plano PRA ativo necessário")
    if titular:
        mot = _ordem_autoriza(prov.get("texto_integral") or prov.get("texto", ""), contrato.get("objetivo", ""), _nomes_destinatarios(contrato), p.get("task_id"))
        if mot:
            raise ValueError("ordem do titular não autoriza esta missão: " + mot)
    ant = p.get("missao")
    if ant and not ant["revogacao"]["revogada"]:
        raise ValueError("plano já tem missão; revogue antes de substituir")
    rev_ms, ordem_ms, vig = _marcos_da_tarefa(d, p.get("task_id"), plano_id)
    if vig:
        raise ValueError("a tarefa já tem missão vigente no plano " + str(vig))
    if ant and not dt(ant["revogacao"].get("em")):
        raise ValueError("missão revogada sem data: substituir só com decisão do titular")
    if rev_ms and (not titular or int(prov["ts_ms"]) <= rev_ms):
        raise ValueError("missão revogada nesta tarefa: nova missão só com ordem nova do titular, posterior à revogação")
    if titular and ordem_ms and int(prov["ts_ms"]) <= ordem_ms:
        raise ValueError("ordem do titular anterior à ordem de missão já usada nesta tarefa")
    m = normalizar_contrato(contrato, p, agora=agora)
    # Revisão da rodada 3 (EC-01): a chave do catálogo fica amarrada ao plano. Entrega só conclui pelo recebimento confirmado pelo
    # titular; "previsao_informada" só quando o objetivo do plano é obter a previsão (e o critério do plano não é recebimento).
    chave = _chave_criterio(m)
    ek = p.get("evidence_kind")
    if ek == "delivery_receipt" and chave not in (None, "recebimento_confirmado_pelo_titular"):
        raise ValueError("critério de conclusão incompatível com o plano: entrega só conclui pelo recebimento confirmado pelo titular")
    if chave == "previsao_informada" and not (ek == "verified_response" and _OBJ_PREVISAO.search(norm(str(p.get("objective") or "") + " " + str(p.get("criterion") or "")))
                                              and not _OBJ_RECEBIMENTO.search(norm(p.get("criterion") or ""))):
        raise ValueError("critério previsao_informada só vale para plano cujo objetivo é obter a previsão")
    m["origem"]["classe"] = prov["classe"]
    if titular:
        m["origem"]["texto_sha"] = prov["texto_sha"]
        m["origem"]["ts_ms"] = int(prov["ts_ms"])
        # Autoria provada não autoriza ação que a ordem não pede: sem finalidade de contato a missão nasce só de leitura.
        texto_ordem = prov.get("texto_integral") or prov.get("texto", "")
        fins = finalidades_da_ordem(texto_ordem, _nomes_destinatarios(m), m.get("objetivo", ""))
        m["origem"]["finalidades"] = sorted(fins)
        # Sexta verificação (AUT6-REPETIDA-OUTRO-ALVO): finalidades de cada destinatário, para comparar ordens repetidas por alvo.
        m["origem"]["finalidades_por_nome"] = {n: sorted(finalidades_da_ordem(texto_ordem, [n], m.get("objetivo", ""))) for n in _nomes_destinatarios(m)}
        m["origem"]["condicoes"] = condicoes_da_ordem(texto_ordem, int(prov["ts_ms"]))
        if "comunicar" not in fins:
            retiradas = [a for a in m["acoes"].get("permitidas", []) + m["acoes"].get("condicionais", []) if a in ACOES_COMUNICACAO]
            m["acoes"]["permitidas"] = [a for a in m["acoes"].get("permitidas", []) if a not in ACOES_COMUNICACAO]
            m["acoes"]["condicionais"] = [a for a in m["acoes"].get("condicionais", []) if a not in ACOES_COMUNICACAO]
            if retiradas:
                m["origem"]["acoes_retiradas"] = sorted(set(retiradas))
        _usar_ordem(prov["ref"], "missao", plano_id, agora)
    p["missao"] = m
    P.audit(d, plano_id, "missao_anexada", {"missao": m["id"], "origem": m["origem"].get("classe"), "executor": m["executor_atual"]})
    return m


def revogar_missao(plano_id, ref, motivo, *, agora=None):
    agora = agora or agora_tz()
    if len(str(motivo or "").strip()) < 8:
        raise ValueError("motivo obrigatório")
    with _pra() as (P, d):
        p = d["plans"].get(plano_id)
        if not p or not p.get("missao"):
            raise ValueError("missão inexistente")
        p["missao"]["revogacao"] = {"revogada": True, "em": iso(agora), "ref": str(ref)[:120], "motivo": str(motivo)[:300]}
        with _db() as c:
            c.execute("insert into revogacoes(tarefa,plano_id,em,ref) values(?,?,?,?)", (int(p["task_id"]), plano_id, agora.timestamp(), str(ref)[:120]))
        P.audit(d, plano_id, "missao_revogada", {"ref": str(ref)[:120]})
    _audit("missao_revogada", {"plano": plano_id, "ref": ref})
    return {"ok": True}


def _msg_descartavel(conteudo, raw):
    """Reação, protocolo, encaminhamento ou mensagem vazia não provam nada."""
    return (not str(conteudo).strip() or norm(conteudo).startswith("[reacao") or '"reactionMessage"' in raw or '"protocolMessage"' in raw
            or re.search(r'"isForwarded"\s*:\s*true', raw) is not None or re.search(r'"forwardingScore"\s*:\s*[1-9]', raw) is not None)


def _resposta_verificada(m, ref, levantar=False):
    """Mesma prova de _evidencia_verificada, devolvendo (ts_ms, texto) da resposta (texto ou transcrição), relida no coletor.
    levantar=True (registro de evidência): coletor ilegível levanta ValueError("coletor indisponivel") em vez de devolver None,
    para a falha transitória não virar evidência não verificada que consome a referência (revisão da rodada 3, EC-10)."""
    tipo, _, val = str(ref).partition(":")
    if tipo != "wa":
        return None
    base = int((m.get("origem") or {}).get("ts_ms") or 0) or int(((dt(m.get("criada_em")) or agora_tz()).timestamp()) * 1000)
    try:
        for d in m.get("destinatarios", []):
            chats = chats_da_rota(d.get("rota"))
            if not chats:
                if levantar:
                    # Terceira verificação (EVIDENCIA_CICLO-8): rota que não resolve conversas é falha de leitura, não ausência.
                    raise ValueError("coletor indisponivel: rota_sem_conversas")
                continue
            with _ro(COLETOR) as c:
                q = ",".join("?" * len(chats))
                rows = c.execute(f"select ts_ms,coalesce(content,''),coalesce(raw_json,''),source,coalesce(nullif(transcript,''),content,'') from messages "
                                 f"where chat_jid in ({q}) and message_id=? and direction='inbound'", (*sorted(chats), val)).fetchall()
            for ts, conteudo, raw, fonte, texto in rows:
                if int(ts) > base and fonte in FONTES_EVENTO_WA and not _msg_descartavel(conteudo, raw):
                    return int(ts), texto
    except Exception as e:
        if levantar:
            raise ValueError("coletor indisponivel: " + type(e).__name__)
        return None
    return None


def _evidencia_verificada(m, ref):
    """Só prova resultado a RESPOSTA do destinatário: mensagem recebida (inbound, evento do WhatsApp) de uma rota do contrato,
    posterior à ordem da missão, que não seja reação, protocolo, encaminhamento nem vazia. event: e attempt: entram só como
    registro (verificada=False): o evento do Control leva a fonte declarada por quem chama (o próprio agente pode escrevê-lo) e
    a tentativa R1 prova só o envio da própria Ísis. attachment: e o resto também são só registro. Devolve o ts_ms ou None."""
    tipo, _, val = str(ref).partition(":")
    if tipo != "wa":
        return None
    base = int((m.get("origem") or {}).get("ts_ms") or 0) or int(((dt(m.get("criada_em")) or agora_tz()).timestamp()) * 1000)
    try:
        for d in m.get("destinatarios", []):
            chats = chats_da_rota(d.get("rota"))
            if not chats:
                continue
            with _ro(COLETOR) as c:
                q = ",".join("?" * len(chats))
                rows = c.execute(f"select ts_ms,coalesce(content,''),coalesce(raw_json,''),source from messages where chat_jid in ({q}) and message_id=? "
                                 "and direction='inbound'", (*sorted(chats), val)).fetchall()
            for ts, conteudo, raw, fonte in rows:
                if int(ts) > base and fonte in FONTES_EVENTO_WA and not _msg_descartavel(conteudo, raw):
                    return int(ts)
    except Exception:
        return None
    return None


def registrar_evidencia(plano_id, tipo, ref, *, agora=None):
    """Evidência só entra com origem verificável. recebimento_fisico exige mensagem do titular autenticada, afirmativa, que não
    seja pergunta, posterior à ordem da missão, sobre o mesmo assunto e de uso único. Missão revogada ou expirada não recebe evidência."""
    agora = agora or agora_tz()
    with _pra() as (P, d):
        ev = _registrar_evidencia_em(P, d, plano_id, tipo, ref, agora)
    return {"ok": True, "evidencia": ev}


def _registrar_evidencia_em(P, d, plano_id, tipo, ref, agora):
    """Corpo de registrar_evidencia sob a trava que quem chama já segura (linha de comando ou ciclo do tick do PRA)."""
    ev = {"tipo": tipo, "ref": ref, "em": iso(agora)}
    if not re.fullmatch(r"(?:event|attachment|wa|attempt):[A-Za-z0-9_-]{1,64}", str(ref)):
        raise ValueError("referência verificável obrigatória")
    p = d["plans"].get(plano_id)
    if not p or not p.get("missao"):
        raise ValueError("missão inexistente")
    m = p["missao"]
    if m["revogacao"]["revogada"] or not dt(m.get("expira_em")) or dt(m["expira_em"]) <= agora:
        raise ValueError("missão revogada ou expirada não recebe evidência")
    if any(e.get("ref") == ref for e in m.get("evidencias", [])) or ref == (m.get("origem") or {}).get("ref"):
        raise ValueError("referência já usada nesta missão")
    if tipo == "recebimento_fisico":
        v = verificar_origem_titular(str(ref).removeprefix("wa:"))
        if not v["ok"]:
            raise ValueError("recebimento físico exige mensagem autenticada do titular: " + v["motivo"])
        # Segunda verificação (AUTORIDADE-8): a confirmação inteira é lida (negação ou pergunta depois do caractere 500 também vale).
        texto_c = v.get("texto_integral") or v["texto"]
        t = norm(texto_c)
        if not RECEBIDO.search(t) or NEGACAO.search(t) or "?" in texto_c or not _recebimento_limpo(t, m):
            raise ValueError("texto do titular não confirma recebimento de forma inequívoca")
        # Segunda verificação (EVIDENCIA_CICLO-6): confirmação que cita outra tarefa (#id) não serve a esta missão.
        if set(re.findall(r"#(\d+)", t)) - {str(m["tarefa_id"])} and not _cita_tarefa(t, m["tarefa_id"]):
            raise ValueError("confirmação do titular cita outra tarefa")
        base = int((m.get("origem") or {}).get("ts_ms") or (dt(m.get("criada_em")) or agora).timestamp() * 1000)
        if int(v["ts_ms"]) <= base:
            raise ValueError("confirmação do titular anterior à missão")
        o = m.get("origem") or {}
        ordem = verificar_origem_titular(str(o.get("ref", "")).removeprefix("wa:")) if o.get("tipo") == "whatsapp_titular" else {"ok": False}
        if not ordem.get("ok") and ordem.get("motivo") == "coletor_indisponivel":
            # Segunda verificação (EVIDENCIA_CICLO-8a): falha transitória na releitura da ordem não rejeita a confirmação em definitivo.
            raise ValueError("coletor indisponivel ao reler a ordem")
        ancoras = _ancoras_do_assunto(m, (ordem.get("texto_integral") or ordem.get("texto", "")) if ordem.get("ok") else "")
        if not (_cita_tarefa(texto_c, m["tarefa_id"]) or any(_contem(texto_c, n) for n in _nomes_destinatarios(m))
                or ancoras & _especificas(texto_c)):
            raise ValueError("confirmação do titular não diz o que chegou (cite o item da ordem, o destinatário ou a tarefa)")
        _usar_ordem(ref, "evidencia", plano_id, agora)
        ev.update(texto_sha=v["texto_sha"], ts_ms=v["ts_ms"], verificada=True)
    else:
        rv = _resposta_verificada(m, ref, levantar=True)
        ev["verificada"] = rv is not None
        if rv is not None:
            ev["ts_ms"] = rv[0]
            ev["texto_sha"] = sha(rv[1])
            crit = CRITERIOS_CONCLUSAO.get(_chave_criterio(m))
            ev["avaliacao"] = crit["resposta"](rv[1]) if crit else "sem_avaliador"
    if ev.get("verificada"):
        # Sexta verificação (EC-R7-2 e R7-3): a avaliação fica pendente na MESMA gravação que registra a evidência; só sai depois
        # de avaliada (queda do processo, exceção no meio do tick ou registro pela linha de comando não perdem a avaliação).
        m["conclusao_pendente"] = True
    m["evidencias"].append(ev)
    P.audit(d, plano_id, "missao_evidencia", {"tipo": tipo, "ref": str(ref)[:80], "verificada": ev["verificada"]})
    return ev


def marcar_reconciliado(plano_id, rota, *, criterio="previsao", agora=None):
    """Depois de ler a resposta do terceiro: se ela NÃO atende o critério (ex.: "anotado" sem previsão), a cobrança
    automática pode voltar a valer para respostas futuras. Resposta suficiente encerra a cobrança (nada a reconciliar)."""
    agora = agora or agora_tz()
    with _pra() as (P, d):
        p = d["plans"].get(plano_id)
        if not p or not p.get("missao"):
            raise ValueError("missão inexistente")
        m = p["missao"]
        if str(m.get("cobranca") or "").startswith(("encerrada", "suspensa")):
            raise ValueError("cobrança " + str(m.get("cobranca")) + ": nada a reconciliar (decisão do titular)")
        # Terceira verificação (AUTORIDADE-5): resposta verificada ainda não reconciliada, mesmo com horário anterior ao último
        # reconciliado (entrou tarde no coletor), também é avaliada antes de reconciliar.
        feitas = set(m.get("reconciliadas_refs") or [])
        for e in m.get("evidencias") or []:
            if e.get("tipo") == "resposta_destinatario" and e.get("verificada") and e.get("ref") not in feitas:
                rv = _resposta_verificada(m, e.get("ref"), levantar=True)
                if rv is None or sha(rv[1]) != e.get("texto_sha") or avaliar_previsao(rv[1]) != "insuficiente":
                    raise ValueError("resposta registrada suficiente, ambígua ou não relida: cobrança não reconciliada; decisão do titular")
        desde = max(int(m.get("reconciliado_ate_ms") or 0), int((m.get("origem") or {}).get("ts_ms") or 0))
        resp = _respostas(rota, desde)
        if resp is None:
            raise ValueError("coletor indisponível ou rota sem conversa conhecida")
        if not resp:
            raise ValueError("sem resposta nova a reconciliar")
        if any(_criterio_suficiente(criterio, t) for _ts, t in resp):
            raise ValueError("resposta suficiente: cobrança encerrada; registre a evidência")
        if criterio == "previsao" and any(avaliar_previsao(t) == "ambigua" for _ts, t in resp):
            raise ValueError("resposta ambígua: a cobrança automática continua suspensa; decisão do titular")
        m["reconciliado_ate_ms"] = max(ts for ts, _t in resp)
        m["reconciliadas_refs"] = sorted(set(m.get("reconciliadas_refs") or []) | {e.get("ref") for e in m.get("evidencias") or []
                                         if e.get("tipo") == "resposta_destinatario" and int(e.get("ts_ms") or 0) <= m["reconciliado_ate_ms"]})[-500:]
        P.audit(d, plano_id, "missao_reconciliada", {"ate_ms": m["reconciliado_ate_ms"], "respostas": len(resp)})
    return {"ok": True, "reconciliado_ate_ms": m["reconciliado_ate_ms"]}


def _ler_pra():
    try:
        return json.loads(PRA_STATE.read_text())
    except Exception:
        return None


def _vigente(p, agora=None):
    m = p.get("missao") or {}
    ex = dt(m.get("expira_em"))
    return bool(m) and p.get("state") in ("active", "external") and not (m.get("revogacao") or {}).get("revogada") and ex is not None and ex > (agora or agora_tz())


def missao_da_tarefa(tarefa, d=None, *, vigente=True):
    """Missão da tarefa, a mais recente. vigente=True: só plano ativo/externo, missão não revogada e não expirada.
    vigente=False (revalidação antes do consumo): a mais recente, revogada inclusive. Somente leitura."""
    if not tarefa:
        return None, None
    d = d or _ler_pra()
    if not d:
        return None, None
    cands = [p for p in d.get("plans", {}).values() if p.get("task_id") == int(tarefa) and p.get("missao")]
    if vigente:
        agora = agora_tz()
        cands = [p for p in cands if _vigente(p, agora)]
    if not cands:
        return None, None
    p = max(cands, key=lambda x: x["missao"].get("criada_em", ""))
    return p, p["missao"]


# ------------------------------------------------------------------------------------------------------ estado semântico
def _tarefa(tid):
    try:
        with _ro(TASK_DB) as c:
            c.row_factory = sqlite3.Row
            r = c.execute("select * from tasks where id=?", (int(tid),)).fetchone()
            return dict(r) if r else None
    except Exception:
        return None


def _tarefa_lida(tid):
    """(lida, tarefa): lida=False quando o Control não pôde ser lido (falha transitória); (True, None) = tarefa inexistente.
    Revisão da rodada 3 (EC-08): falha de leitura não pode ser tratada como tarefa encerrada."""
    try:
        with _ro(TASK_DB) as c:
            c.row_factory = sqlite3.Row
            r = c.execute("select * from tasks where id=?", (int(tid),)).fetchone()
            return True, (dict(r) if r else None)
    except Exception:
        return False, None


def tarefa_encerrada(t):
    """Mesma regra do resolver e da revalidação: status de encerramento, hidden_at ou completed_at (terceira verificação, EC-7)."""
    t = t or {}
    return norm(t.get("status")) in ("concluida", "concluido", "cancelada", "cancelado", "arquivada") or bool(t.get("hidden_at")) or bool(t.get("completed_at"))


CONFERIR_MAX_H = 48   # relato de conclusão em conferência há mais que isso vai ao titular (sem prazo infinito de "conferindo")


def registrar_conclusao_anunciada(tarefa):
    """A delegação chama ANTES de fechar a tarefa pela evidência conferida (decisão concluir) e só fecha e anuncia se o retorno
    for objetivo_realizado. Terceira verificação (EVIDENCIA_CICLO-N1): o estágio é conferido aqui; sem objetivo realizado nada é
    gravado. A linha existe antes do fechamento, então o ciclo que desfizer a verificação durante a chamada ao painel a marca
    como desfeita (conclusao_vigente diz à delegação se ainda pode anunciar). Falha de gravação levanta: a delegação não fecha,
    não anuncia e mantém a marca de conferência."""
    c_ = avaliar_conclusao(tarefa)
    if c_.get("estagio") != "objetivo_realizado":
        return c_.get("estagio") or "sem_resposta"
    p, _mis = _missao_para_conclusao(tarefa)
    if _reaberta_pelo_titular(tarefa, (p or {}).get("id")) or _vista_e_reaberta(tarefa, p):
        return "reaberta_pelo_titular"   # sexta verificação (EC-R7-5): não grava por cima da reabertura do titular
    with _db() as c:
        c.execute("insert or replace into conclusoes_anunciadas(tarefa,plano_id,ref,em,desfeita,motivo,reaberta) values(?,?,?,?,null,null,null)",
                  (int(tarefa), (p or {}).get("id"), c_.get("ref"), time.time()))
    # O ciclo pode ter desfeito a verificação entre a avaliação e a gravação (antes de a linha existir): confere de novo.
    c2 = avaliar_conclusao(tarefa)
    if c2.get("estagio") != "objetivo_realizado":
        with _db() as c:
            c.execute("delete from conclusoes_anunciadas where tarefa=? and desfeita is null and reaberta is null", (int(tarefa),))
        return c2.get("estagio") or "sem_resposta"
    _audit("conclusao_anunciada", {"tarefa": int(tarefa), "plano": (p or {}).get("id"), "ref": c_.get("ref")})
    return "objetivo_realizado"


def _planos_com_conclusao_vigente():
    """Ids dos planos com conclusão anunciada ainda não desfeita (quarta verificação, EVIDENCIA_CICLO-4). Depois que a delegação
    fecha a tarefa, o PRA aposenta o plano ('retired' ou 'review'); sem isto o ciclo parava de ler respostas e uma contradição
    posterior nunca desfazia a conclusão. Só lê; sem banco ou com falha de leitura, nenhum."""
    if not DB.exists():
        return set()
    try:
        with _ro(DB) as c:
            return {str(r[0]) for r in c.execute("select plano_id from conclusoes_anunciadas where desfeita is null and reaberta is null "
                                                 "and plano_id is not null")}
    except sqlite3.Error:
        return set()


def conclusao_vigente(tarefa):
    """True se a conclusão registrada para a tarefa ainda não foi desfeita; False se foi desfeita (ou não existe); None se o
    banco não pôde ser lido (a delegação anuncia, porque o objetivo acabou de ser conferido duas vezes; se a linha estiver
    desfeita, o laço de conclusões desfeitas reabre a tarefa do mesmo jeito)."""
    try:
        if not DB.exists():
            return False
        with _ro(DB) as c:
            r = c.execute("select desfeita,reaberta from conclusoes_anunciadas where tarefa=?", (int(tarefa),)).fetchone()
        return bool(r) and r[0] is None and r[1] is None
    except sqlite3.Error:
        return None


def cancelar_conclusao_anunciada(tarefa):
    """O painel recusou o fechamento: a linha registrada antes dele não vale (nada foi fechado nem anunciado)."""
    try:
        with _db() as c:
            c.execute("delete from conclusoes_anunciadas where tarefa=? and desfeita is null and reaberta is null", (int(tarefa),))
    except sqlite3.Error:
        pass


def _marcar_conclusao_desfeita(tarefa, plano_id, motivo):
    if not DB.exists():
        return False   # sem banco não há conclusão anunciada; não cria o banco só para conferir
    try:
        with _db() as c:
            n = c.execute("update conclusoes_anunciadas set desfeita=?, motivo=? where tarefa=? and (plano_id=? or plano_id is null) "
                          "and desfeita is null and reaberta is null", (time.time(), str(motivo)[:120], int(tarefa), plano_id)).rowcount
        return bool(n)
    except sqlite3.Error:
        return None   # quinta verificação (EVIDENCIA_CICLO-R6-1): erro não é "nenhuma linha"; quem chama deixa pendente e tenta de novo


def marcar_conclusao_fechada(tarefa):
    """Sexta verificação (EC-R7-5 e R7-7): a delegação chama DEPOIS que o painel aceitou o fechamento. Só linha fechada pode ser
    lida como reaberta pelo titular; entre o registro e o fechamento a tarefa ainda aberta não é reabertura. Falha de gravação:
    a linha fica sem a marca até o primeiro tick em que a tarefa aparece encerrada (_conclusao_reaberta_pelo_titular a refaz)."""
    try:
        with _db() as c:
            c.execute("update conclusoes_anunciadas set fechada=? where tarefa=? and desfeita is null and reaberta is null", (time.time(), int(tarefa)))
    except sqlite3.Error:
        pass


def _conclusao_reaberta_pelo_titular(tarefa):
    """Sexta verificação (EC-R7-5 e R7-7): linha de conclusão anunciada vigente, já fechada pela delegação, cuja tarefa não está
    mais encerrada no Control quer dizer que o titular reabriu. A linha é marcada (reaberta, motivo) e deixa de ser lida pelo
    ciclo; a mesma missão não fecha a tarefa de novo nem a reabre por contradição posterior. Leitura falha: False."""
    if not DB.exists():
        return False
    lida, t = _tarefa_lida(tarefa)
    if not lida or t is None:
        return False
    if tarefa_encerrada(t):
        # Rodada 8: a marca "fechada" que a delegação não conseguiu gravar é refeita aqui, no primeiro tick em que a tarefa aparece
        # encerrada; a lacuna fica restrita à falha de gravação seguida de reabertura antes do tick seguinte.
        # Sétima verificação (nota de desempenho): só abre transação de escrita se houver linha sem a marca.
        try:
            with _ro(DB) as c:
                falta = c.execute("select 1 from conclusoes_anunciadas where tarefa=? and desfeita is null and reaberta is null and fechada is null",
                                  (int(tarefa),)).fetchone()
        except sqlite3.Error:
            falta = True
        if not falta:
            return False
        try:
            with _db() as c:
                c.execute("update conclusoes_anunciadas set fechada=? where tarefa=? and desfeita is null and reaberta is null and fechada is null",
                          (time.time(), int(tarefa)))
        except sqlite3.Error:
            pass
        return False
    try:
        with _db() as c:
            n = c.execute("update conclusoes_anunciadas set reaberta=?, motivo='reaberta_pelo_titular' where tarefa=? and desfeita is null "
                          "and reaberta is null and fechada is not null", (time.time(), int(tarefa))).rowcount
    except sqlite3.Error:
        return False
    if n:
        _audit("conclusao_reaberta_pelo_titular", {"tarefa": int(tarefa)})
    return bool(n)


def _reaberta_pelo_titular(tarefa, plano_id, falha=True):
    """A conclusão desta missão foi reaberta pelo titular (linha marcada por _conclusao_reaberta_pelo_titular). Na falha de leitura
    devolve `falha` (padrão True: na dúvida, não fecha de novo; nona verificação, EC-V12-5: quem precisa distinguir passa None)."""
    if not DB.exists() or not plano_id:
        return False
    try:
        with _ro(DB) as c:
            r = c.execute("select plano_id,motivo,reaberta from conclusoes_anunciadas where tarefa=?", (int(tarefa),)).fetchone()
    except sqlite3.Error:
        return falha
    return bool(r and r[2] and r[1] == "reaberta_pelo_titular" and r[0] == plano_id)


def _vista_e_reaberta(tarefa, p=None):
    """Oitava verificação (EC-R9-0): o ciclo já viu a tarefa encerrada (plano verificado pela AE, sem linha de conclusão) e ela está
    aberta agora, ou o Control não pôde ser lido: o titular fechou e reabriu antes do tick seguinte. A conferência e o registro de
    conclusão não fecham (vai ao titular)."""
    p = p if p is not None else _missao_para_conclusao(tarefa)[0]
    if not p or not (p.get("missao") or {}).get("tarefa_encerrada_vista"):
        return False
    lida, t = _tarefa_lida(tarefa)
    return (not lida) or (t is not None and not tarefa_encerrada(t))


def conclusoes_desfeitas():
    """[(tarefa, motivo)] de conclusões anunciadas cuja verificação foi desfeita e que a delegação ainda não reabriu.
    Terceira verificação (EVIDENCIA_CICLO-N2): só lê, e só se o banco existir; não cria a pasta nem o banco (modo off continua
    sem gravar estado da AE, e a pasta movida pelo rollback de dados não reaparece)."""
    if not DB.exists():
        return []
    try:
        with _ro(DB) as c:
            return [(int(t), m) for t, m in c.execute("select tarefa,coalesce(motivo,'') from conclusoes_anunciadas where desfeita is not null "
                                                      "and reaberta is null order by desfeita")]
    except sqlite3.Error:
        return []


def marcar_conclusao_reaberta(tarefa):
    with _db() as c:
        c.execute("update conclusoes_anunciadas set reaberta=? where tarefa=? and desfeita is not null and reaberta is null", (time.time(), int(tarefa)))
    _audit("conclusao_desfeita_reaberta", {"tarefa": int(tarefa)})


def conferencia_da_delegacao(tarefa):
    """Decisão da delegação (modo ativo) diante de relato de conclusão: "concluir" (objetivo realizado pelo catálogo), "conferir"
    (há missão e critério capazes de fechar: fica em acompanhamento e o tick reavalia) ou "titular" (sem missão vigente, sem ordem
    autenticada ou critério fora do catálogo: nada pode fechar sozinho, então o titular confirma). Revisão da rodada 3 (EC-11).
    Sexta verificação (EC-R7-5): conclusão que a AE anunciou e o titular reabriu fica com o titular."""
    p_c = _missao_para_conclusao(tarefa)[0]
    if _conclusao_reaberta_pelo_titular(tarefa) or _reaberta_pelo_titular(tarefa, (p_c or {}).get("id")) or _vista_e_reaberta(tarefa, p_c):
        return {"decisao": "titular", "motivo": "reaberta_pelo_titular"}
    c = avaliar_conclusao(tarefa)
    if c.get("estagio") == "objetivo_realizado":
        return {"decisao": "concluir", "chave": c.get("chave")}
    if c.get("motivo") in ("sem_tarefa", "sem_missao_vigente", "missao_sem_ordem_autenticada", "criterio_sem_avaliador_homologado"):
        return {"decisao": "titular", "motivo": c.get("motivo")}
    return {"decisao": "conferir", "motivo": c.get("motivo")}


def _fila_viva(tid):
    """Itens queued/running RECENTES da fila oficial (um item parado há horas não prova executor)."""
    try:
        with _ro(TASK_DB) as c:
            return [dict(zip(("id", "status", "source"), r)) for r in
                    c.execute("select id,status,source from task_delegation_queue where task_id=? and status in ('queued','running') "
                              "and (julianday('now') - julianday(coalesce(started_at, created_at))) * 24 < ?", (int(tid), FILA_IDADE_MAX_H))]
    except Exception:
        return None


def espera_valida(m):
    """Aguardar terceiro exige próxima revisão, dono e critério."""
    faltas = [k for k in ("proxima_revisao", "executor_atual") if not m.get(k)]
    if not (m.get("criterio_conclusao") or {}).get("descricao"):
        faltas.append("criterio_conclusao")
    return faltas


def estado_semantico(plano, tarefa=None, fila=None, agora=None):
    agora = agora or agora_tz()
    m = (plano or {}).get("missao") or {}
    t = tarefa if tarefa is not None else _tarefa((plano or {}).get("task_id"))
    st = norm((t or {}).get("status"))
    if t is None:
        return "EM_VALIDACAO", ["tarefa_indisponivel"]
    if st in ("concluida", "concluido"):
        return "CONCLUIDA", []
    if st in ("cancelada", "cancelado", "arquivada") or (t or {}).get("hidden_at"):
        return "CANCELADA", []
    if m.get("revogacao", {}).get("revogada"):
        return "CANCELADA", ["missao_revogada"]
    ps, last = (plano or {}).get("state"), (plano or {}).get("last_result")
    if ps == "verified":
        return "RESULTADO_VERIFICADO", []
    if ps == "cancelled":
        return "CANCELADA", []
    if m.get("expira_em") and dt(m["expira_em"]) and dt(m["expira_em"]) < agora:
        return "BLOQUEADA", ["missao_expirada"]
    if ps == "waiting_owner" or st == "aguardando_valmont":
        return "AGUARDANDO_DECISAO_INDELEGAVEL", []
    if last in ("uncertain", "reconcile_review", "admission_uncertain", "authorization_review") or any(
            a.get("status") in ("prepared", "uncertain") for a in (plano or {}).get("attempts", [])):
        return "EM_RECONCILIACAO", []
    if ps == "review":
        return "EM_RECUPERACAO", [last or "revisao"]
    fila = _fila_viva(t["id"]) if fila is None else fila
    if fila:
        return "EM_EXECUCAO", []
    if st == "aguardando_terceiro" or m.get("aguardando"):
        faltas = espera_valida(m) if m else ["sem_contrato"]
        return ("AGUARDANDO_TERCEIRO", []) if not faltas else ("EM_RECUPERACAO", ["espera_incompleta:" + ",".join(faltas)])
    if ps == "active" and last in ("dispatch", None, "recent_execution", "cooldown", "waiting_evidence", "recent_progress", "busy", "scheduled"):
        return ("AUTORIZADA_PROXIMA_ACAO" if m else "EM_EXECUCAO"), []
    return ("EM_VALIDACAO" if m else "RECEBIDA"), []


# ------------------------------------------------------------------------------------------------------------ autoridade
def _policy():
    try:
        p = json.loads(GOVERNOR_POL.read_text())
        return {"hard_blocks": tuple(p.get("hard_blocks") or HARD_BLOCKS_PADRAO), "external_autonomy_default": p.get("external_autonomy_default"),
                "ok": True}
    except Exception:
        return {"hard_blocks": HARD_BLOCKS_PADRAO, "external_autonomy_default": "CONFIRM", "ok": False}


def matriz_candidata(termos):
    """Matriz Executiva como CANDIDATA: só relata regras ativas relacionadas. Nunca concede; não grava recibo (check() grava)."""
    termos = {w for x in termos for w in re.findall(r"[a-z0-9]{6,}", norm(x))}
    out = []
    try:
        with _ro(MATRIZ_DB) as c:
            for rid, dom, act, lvl, cond, exc, src in c.execute(
                    "select id,domain,action,level,coalesce(conditions,''),coalesce(exceptions,''),coalesce(source,'') from authority_rules where active=1"):
                texto = norm(" ".join((dom, act, cond)))
                if any(t in texto for t in termos):
                    out.append({"id": rid, "level": lvl, "domain": dom[:60], "action": act[:60], "fonte": src, "zero_width": "​" in dom + act})
    except Exception as e:
        return {"ok": False, "erro": type(e).__name__, "regras": []}
    return {"ok": True, "regras": out, "efeito": "somente_relatorio"}


ENTREGA_EM_ANDAMENTO_MAX_H = 12   # prazo real até 12 h depois da ordem: entrega do mesmo dia (pedido por app, comida, motoboy)


def natureza_da_demanda(plano, m):
    """entrega_em_andamento: o objetivo é receber algo (critério de recebimento físico) com prazo real curto depois da ordem do
    titular; follow-up comercial é o resto (orçamento, retorno, pendência de dias). Só muda o que se faz FORA da janela: o
    follow-up espera a próxima janela; a entrega em andamento não é adiada (expira com o prazo real). Nunca amplia a janela."""
    # Revisão da rodada 3 (EC-09): a natureza não depende do prazo operacional que o agente escolhe para o plano. Critério de
    # recebimento físico = entrega em andamento (nunca adiada para a próxima janela). Passadas ENTREGA_EM_ANDAMENTO_MAX_H horas da
    # ordem, a entrega sai do andamento: nem concessão (_restricoes_reais) nem etapa externa do PRA (bloqueio_pra); o titular decide.
    m = m or {}
    crit = (m.get("criterio_conclusao") or {}).get("tipo") or (plano or {}).get("evidence_kind")
    if crit == "delivery_receipt" or (plano or {}).get("evidence_kind") == "delivery_receipt":
        return "entrega_em_andamento"
    return "followup_comercial"


def _fim_do_andamento(plano, m):
    """Fim da entrega em andamento: ENTREGA_EM_ANDAMENTO_MAX_H depois da ordem e, para ordem dada depois do fechamento da janela
    do PRA (20h), nunca depois da reabertura da manhã seguinte (segunda verificação, EVIDENCIA_CICLO-1: a entrega da noite não
    é cobrada às 8h). None = não é entrega em andamento ou sem base."""
    if natureza_da_demanda(plano, m) != "entrega_em_andamento":
        return None
    o_ms = int(((m or {}).get("origem") or {}).get("ts_ms") or 0)
    base = datetime.fromtimestamp(o_ms / 1000, TZ) if o_ms else dt((m or {}).get("criada_em"))
    if not base:
        return None
    base = base.astimezone(TZ)
    fim = base + timedelta(hours=ENTREGA_EM_ANDAMENTO_MAX_H)
    if base.hour >= JANELA_PRA[1]:
        fim = min(fim, (base + timedelta(days=1)).replace(hour=JANELA_PRA[0], minute=0, second=0, microsecond=0))
    elif base.hour < JANELA_PRA[0]:
        # Terceira verificação (EVIDENCIA_CICLO-1): ordem da madrugada (00h às 07h59) também fica fora da janela do PRA; o andamento
        # termina na abertura do mesmo dia. Escolha restritiva: uma ordem às 07h50 também sai do andamento às 08h e vai ao titular.
        fim = min(fim, base.replace(hour=JANELA_PRA[0], minute=0, second=0, microsecond=0))
    return fim


def _entrega_alem_do_andamento(plano, m, agora):
    fim = _fim_do_andamento(plano, m)
    return bool(fim) and agora >= fim


def bloqueio_pra(p, agora=None):
    """Chamado pelo PRA (patch) antes de avaliar ou despachar etapa externa de plano com missão vigente. No modo ativo, entrega
    além da janela de andamento vai para revisão do titular em vez de ser cobrada na manhã seguinte. Devolve o motivo ou None."""
    m = (p or {}).get("missao")
    if not m or modo() == "off":
        return None
    agora = agora or agora_tz()
    if _entrega_alem_do_andamento(p, m, agora):
        return "entrega_alem_do_andamento"
    return None


def janela_permitida(m, agora, tipo="comercial"):
    base = JANELA_COMERCIAL.get(agora.weekday()) if tipo == "comercial" else JANELA_PRA
    if not base:
        return False
    ini, fim = base
    j = (m or {}).get("janela_operacional")
    if j:
        ini, fim = max(ini, int(j["inicio"])), min(fim, int(j["fim"]))
        if j.get("dias") and agora.weekday() not in j["dias"]:
            return False
    ini, fim = max(ini, JANELA_PRA[0]), min(fim, JANELA_PRA[1])
    return ini <= agora.hour < fim


def _decisao_posterior_do_titular(plano, m, desde_ms):
    """Mensagem do titular, posterior à ordem, que pode revogar ou alterar a missão. Direção restritiva: na dúvida bloqueia.
    Lê texto e transcrição de áudio de toda mensagem enviada na conversa própria sem o prefixo da Ísis (o ID 3EB0 não exclui:
    o titular também escreve por clientes que geram esse ID). Bloqueia quando há cancelamento e a mensagem trata do assunto
    (tarefa, objetivo, nome ou campos do destinatário) ou é curta (até 8 palavras), salvo se citar explicitamente outra tarefa."""
    chats = titular_chats()
    if not chats:
        return {"ok": False, "motivo": "conversa_propria_desconhecida"}
    try:
        with _ro(COLETOR) as c:
            rows = c.execute("select message_id,coalesce(content,''),coalesce(transcript,''),coalesce(raw_json,''),ts_ms from messages where chat_jid in (%s) "
                             "and direction='outbound' and ts_ms>? order by ts_ms" % ",".join("?" * len(chats)), (*chats, int(desde_ms))).fetchall()
    except Exception:
        return {"ok": False, "motivo": "coletor_indisponivel"}
    tid = str(plano["task_id"])
    # Segunda verificação (AUTORIDADE-6): nome do destinatário com 3 letras (Ana, Léo, Bia) também conta; _palavras exige 4.
    # Terceira verificação: também 2 letras (Lu, Jô); preposições do nome ("da", "de") não contam.
    nomes_w = {w for d in m.get("destinatarios", []) for w in re.findall(r"[a-z0-9]{2,}", norm(d.get("nome") or ""))} - VAZIAS - _PREPS
    alvo = _palavras(m.get("objetivo", ""))
    # Terceira verificação (AUTORIDADE-N4): "já chegou" do titular não é cancelamento, mas a cobrança de previsão não sai depois
    # dele (o agradecimento continua dependendo da evidência de recebimento).
    receb = None
    # Mensagem que o próprio titular digitou na conversa de um destinatário depois da ordem ("pode cancelar o pedido"): conta também.
    for dd in m.get("destinatarios", []):
        chats_r = chats_da_rota(dd.get("rota"))
        if not chats_r:
            continue
        try:
            with _ro(COLETOR) as c:
                rr = c.execute("select message_id,coalesce(content,''),coalesce(transcript,''),coalesce(raw_json,''),ts_ms from messages where chat_jid in (%s) "
                               "and direction='outbound' and ts_ms>? order by ts_ms" % ",".join("?" * len(chats_r)), (*sorted(chats_r), int(desde_ms))).fetchall()
                # primeira resposta do destinatário depois da ordem: antes dela, mensagens do titular são a fase do pedido
                r1a = c.execute("select min(ts_ms) from messages where chat_jid in (%s) and direction='inbound' and ts_ms>?"
                                % ",".join("?" * len(chats_r)), (*sorted(chats_r), int(desde_ms))).fetchone()
            primeira_resposta = int(r1a[0]) if r1a and r1a[0] is not None else None
        except Exception:
            return {"ok": False, "motivo": "coletor_indisponivel"}
        # Segunda verificação (AUTORIDADE-6): o ID 3EB0 sozinho não exclui (o titular também escreve por clientes que geram esse ID).
        # Só sai da leitura o que o livro R1 registra como envio da Ísis, ou texto com o prefixo da Ísis vindo do socket dela.
        da_isis = _ids_enviados_pela_isis([str(x[0]) for x in rr if str(x[0]).upper().startswith("3EB0")])
        vinculos = {str(x.get("vinculo") or "")[3:] for x in m.get("destinatarios", []) if str(x.get("vinculo") or "").startswith("wa:")}
        # Quinta verificação (AUT5-N4-DESTINATARIO-SEM-RESPOSTA): a fase do pedido termina na primeira resposta do destinatário, na
        # primeira mensagem da Ísis a ele ou 10 min depois da mensagem de vínculo (o que vier antes). Sem resposta, a cobrança é
        # justamente o caso em que a Ísis age; a intervenção do titular depois disso conta.
        fim_fase = [x for x in (primeira_resposta,) if x is not None]
        fim_fase += [int(x[4]) for x in rr if str(x[0]) in da_isis or (PREFIXO_ISIS.match(x[1]) and str(x[0]).upper().startswith("3EB0"))][:1]
        ts_v = [int(x[4]) for x in rr if str(x[0]) in vinculos]
        if ts_v:
            fim_fase.append(min(ts_v) + FASE_PEDIDO_MIN * 60000)
        elif any(str(x.get("vinculo") or "") for x in m.get("destinatarios", [])):
            fim_fase.append(int(desde_ms))   # vínculo anterior à ordem ou por tentativa da modalidade A: a fase do pedido já acabou
        fim_fase = min(fim_fase) if fim_fase else None
        for mid, txt, trans, raw, ts_r in rr:
            if str(mid) in da_isis or (PREFIXO_ISIS.match(txt) and str(mid).upper().startswith("3EB0")) or '"reactionMessage"' in raw:
                continue
            t = norm(txt + " " + trans)
            # Sexta verificação (AUT6-VINCULO-POSTERIOR): a mensagem de vínculo, posterior à ordem, também passa pelo cancelamento, pela
            # suspensão e pela queixa; só fica de fora da regra de intervenção (é o próprio pedido).
            if REVOGACAO.search(t) or REVOGACAO_AMBIGUA.search(t) or SUSPENSAO.search(t):
                return {"ok": True, "posterior": True, "ref": "wa:" + str(mid), "conversa": "destinatario"}
            if RECEBIDO_RELATO.search(t) and not NEGACAO.search(t):
                # Quinta verificação (AUT5-N4-RECEBIDO-COM-QUEIXA): "chegou fria, quero outro" é queixa ou ordem, não só recebimento.
                if not _so_palavras(t, _RECEB_TITULAR | nomes_w | alvo):
                    return {"ok": True, "posterior": True, "ref": "wa:" + str(mid), "conversa": "destinatario"}
                receb = receb or "wa:" + str(mid)
                continue
            if str(mid) in vinculos:
                continue   # a própria mensagem do titular que vincula o destinatário (o pedido) não é intervenção
            # Quarta verificação (AUTORIDADE-N4): fora da fase do pedido, o titular escrever ao destinatário algo que não é
            # cumprimento, agradecimento, recebimento ou cancelamento é intervenção direta na conversa (lista de permissões; na dúvida,
            # decisão posterior).
            if fim_fase is not None and int(ts_r) > fim_fase and t.strip() and not _so_cumprimento(t, nomes_w):
                return {"ok": True, "posterior": True, "ref": "wa:" + str(mid), "conversa": "destinatario"}
    for mid, txt, trans, raw, ts_t in rows:
        # Texto com o prefixo da Ísis só é ignorado quando sai do socket da própria Ísis (ID 3EB0); digitado pelo titular, conta.
        if (PREFIXO_ISIS.match(txt) and str(mid).upper().startswith("3EB0")) or '"reactionMessage"' in raw or norm(txt).startswith("[reacao"):
            continue
        t = norm(txt + " " + trans)
        clara, ambigua = REVOGACAO.search(t) or SUSPENSAO.search(t), REVOGACAO_AMBIGUA.search(t)
        cita = _cita_tarefa(t, tid)
        outras = set(re.findall(r"#(\d+)", t)) - {tid}
        nome_citado = any(_contem(t, w) for w in nomes_w)
        # Nona verificação (AUT12-N4-ESPECIFICAS): voltou a entrada de 7720b36 (palavra do objetivo, genérica ou não, tira a mensagem
        # deste ramo: "para a cobrança do pedido, veio junto do #206" bloqueia). Para não reabrir AUT8-OUTRA-TAREFA-TUDO-VIRA-RECEBIMENTO,
        # "tudo/resto" com outra tarefa citada bloqueia antes do ramo, com ou sem palavra do objetivo.
        if outras and not cita and not nome_citado and re.search(r"\b(?:tud[oa]|todos|todas|resto|outros|outras|geral|demais)\b", t) \
                and (clara or ambigua or len(t.split()) <= 12):
            return {"ok": True, "posterior": True, "ref": "wa:" + str(mid)}
        if outras and not cita and not nome_citado and not (alvo & _palavras(t)):
            # Quinta verificação (AUT5-N4-SEM-ASSUNTO-E-OUTRA-TAREFA): cancelamento de "tudo" vale também para esta missão.
            # Sétima verificação (N4, resíduo): referência singular ("e o outro", "e esse também", "e o anterior") e o assunto da missão
            # citado junto de outra tarefa ("cancela o #206, o #207 e o da pizza") também.
            if re.search(r"\b(?:tud[oa]|todos|todas|resto|outros|outras|geral|demais)\b", t) and (clara or ambigua or len(t.split()) <= 12):
                return {"ok": True, "posterior": True, "ref": "wa:" + str(mid)}
            # Só com a conjunção ("e o outro", "e esse também"): "aquela outra coisa que te pedi" descreve a própria tarefa citada
            # (cenário 23 da rodada 10).
            # Oitava verificação (N4-SINGULAR, resíduo): "e também o outro", "junto com o outro", "e os dois", "e ambos", "além do outro",
            # "e o de antes", ", o outro também"; "para o #206" conta como cancelamento claro neste ramo.
            clara_n4 = clara or ambigua or re.search(r"\bpara\s+(?:o|a|os|as)\s+#\d", t)
            if clara_n4 and re.search(r"\b(?:e|mais|com|junto com|alem d[oa]s?|e tambem)\s+(?:(?:o|a|os|as)\s+)?(?:outr[oa]s?|anterior|primeir[oa]|esse|"
                                      r"essa|aquele|aquela|dois|duas|ambos|ambas|de antes|ultim[oa]s?|penultim[oa]|de ontem|de hoje|"
                                      r"de mais cedo|de manha)\b|\b(?:o|a)\s+outr[oa]\s+tambem\b|"
                                      # oitava verificação (resíduo): "e a cobrança também", "e o João também"
                                      r"\be\s+(?:(?:o|a|os|as)\s+)?[a-z]+(?:\s+[a-z]+)?\s+tambem\b", t):
                return {"ok": True, "posterior": True, "ref": "wa:" + str(mid)}
            continue
        # Quinta verificação: mensagem sobre entrega, pedido ou chegada sem citar outra tarefa também é do assunto (passa pela lista de
        # permissões): "ele avisou que só entrega amanhã".
        do_assunto = cita or bool(alvo & _palavras(t)) or nome_citado or bool(_ASSUNTO_ENTREGA.search(t))
        if not clara and not ambigua:
            if RECEBIDO_RELATO.search(t) and not NEGACAO.search(t) and "?" not in txt and (do_assunto or len(t.split()) <= 6):
                if not _so_palavras(t, _RECEB_TITULAR | nomes_w | alvo):
                    return {"ok": True, "posterior": True, "ref": "wa:" + str(mid)}   # queixa ou ordem junto do recebimento
                receb = receb or "wa:" + str(mid)
                continue
            # Quarta verificação (AUTORIDADE-N4): mensagem do titular SOBRE o assunto só não conta como decisão posterior quando é
            # reconhecida: cumprimento ou agradecimento, pergunta de status, ou a mesma ordem repetida (que autoriza contato).
            # Qualquer outra ("ignora o #205", "larga mão do #205", "o #205 já era") bloqueia (lista de permissões).
            # Sexta verificação (AUT6-CURTA-SEM-ASSUNTO): mensagem curta sem assunto também passa pela lista de permissões quando vem
            # logo depois da ordem (FASE_ORDEM_MIN) ou traz restrição, adiamento, parada ou verbo de contato ("só cobra se atrasar",
            # "hoje não", "perai", "eu que vou cobrar").
            # Cenário 46 da rodada 8: mensagem curta com objeto próprio ("marca o dentista da Bruna para quinta") é de outro assunto.
            # Sétima verificação: restrição com verbo de contato vale até 14 palavras ("só cobra se ele demorar mais de uma hora").
            # Oitava verificação (resíduo): até 20 palavras ("só cobra se ele demorar mais de uma hora pra responder a mensagem que eu mandei").
            restricao = bool(_VERBO_CONTATO_CURTO.search(t) and (_PARADA_CURTA.search(t) or _CONDICAO_CURTA.search(t)))
            curta = (len(t.split()) <= 8 or (restricao and len(t.split()) <= 20)) and (int(ts_t) <= int(desde_ms) + FASE_ORDEM_MIN * 60000 or bool(_PARADA_CURTA.search(t))
                                             or bool(_VERBO_CONTATO_CURTO.search(t)) or _execucao_pelo_titular(t, nomes_w, alvo, txt)) \
                and not _outro_assunto_curto(t, nomes_w, alvo, txt)
            if (do_assunto or curta) and not _mensagem_neutra_do_titular(t, txt, nomes_w, alvo, m, ts_t):
                return {"ok": True, "posterior": True, "ref": "wa:" + str(mid)}
            continue
        # Quinta verificação: ambígua ou suspensão curta ("segura", "deixa comigo", "já falei com ele") bloqueia como a clara.
        # Sétima verificação (AUT7-CLARA-LONGA-SEM-ASSUNTO): cancelamento, suspensão ou adiamento mais longo, sem objeto próprio de
        # outro assunto, também bloqueia ("pode cancelar aquilo que te pedi hoje de manhã, já resolvi", "segura a cobrança aí que eu
        # vou ligar pra ele antes").
        if do_assunto or ((clara or ambigua) and (len(t.split()) <= 8 or not _outro_assunto_curto(t, nomes_w, alvo, txt)
                                                    or _cancelamento_sem_objeto_proprio(t, nomes_w, alvo))):
            return {"ok": True, "posterior": True, "ref": "wa:" + str(mid)}
    return {"ok": True, "posterior": False, **({"recebimento_relatado": receb} if receb else {})}


_ACK_TITULAR = {"ok", "okay", "blz", "beleza", "valeu", "obrigado", "obrigada", "brigado", "brigada", "certo", "perfeito", "combinado", "show",
                "top", "otimo", "otima", "boa", "isis", "joia", "massa", "entendi", "entendido", "bom", "dia", "tarde", "noite", "oi", "ola",
                "opa", "tudo", "bem", "abraco", "abs", "vlw", "obg", "tmj", "kkk", "kkkk", "rs"}
_PERGUNTA_TITULAR = _PERGUNTA_DE_STATUS | _STATUS_PALAVRAS | _ASSUNTO | _PREPS | {
    "isis", "e", "ai", "alguma", "algum", "novidade", "novidades", "noticia", "noticias", "anda", "andamento", "ficou", "respondeu",
    "retornou", "falou", "disse", "deu", "certo", "tem", "teve", "conseguiu", "ja", "ainda", "dele", "dela", "ele", "ela", "como", "esta"}


_STATUS_TITULAR = _PREPS | _ASSUNTO | {"isis", "ainda", "nao", "ja", "chegou", "chegaram", "saiu", "sai", "chega", "chegando", "saindo", "esta", "ta",
                                       "caminho", "motoboy", "entregador", "previsto", "prevista", "demora", "demorando", "atrasou", "atrasado",
                                       "atrasada", "aqui", "nada", "nenhum", "nenhuma", "sinal", "noticia"}
# o relato de status precisa de um verbo de andamento ("a pizza não" sozinho é ambíguo e não é neutro)
_STATUS_VERBO = {"chegou", "chegaram", "saiu", "sai", "chega", "chegando", "saindo", "caminho", "demora", "demorando", "atrasou",
                 "atrasado", "atrasada", "previsto", "prevista"}


# Quinta verificação (AUT5-N4-RECEBIDO-COM-QUEIXA): recebimento relatado pelo titular só com palavras de recebimento, cumprimento,
# assunto ou nome; adjetivo, queixa ou outro verbo ("chegou fria", "chegou errado", "só metade") é decisão posterior.
# Sexta verificação (AUT6-RECEB-INFO): palavra de informação ("chegou a previsão", "a resposta chegou") e "nota fiscal" não são o
# assunto recebido.
_RECEB_TITULAR = _ACK_TITULAR | _PREPS | (_ASSUNTO - _ASSUNTO_INFO - {"nota", "fiscal"}) | {"ja", "chegou", "chegaram", "recebi", "recebemos", "recebido", "recebida", "entregue",
                                                      "entregaram", "veio", "vieram", "peguei", "pegamos", "retirei", "retiramos", "busquei",
                                                      "buscamos", "ta", "esta", "mao", "aqui", "agora", "certinho", "direitinho", "certo"}
_ASSUNTO_ENTREGA = re.compile(r"\b(?:entreg\w*|pedido|encomenda|motoboy|entregador)\b")
# Quinta verificação (AUT5-N4-STATUS-HORARIO): o relato de status não aceita número, data, período nem cumprimento de período.
_STATUS_SEM = {"dia", "tarde", "noite", "manha", "bem", "bom"}
FASE_PEDIDO_MIN = 10   # depois da mensagem de vínculo, a fase do pedido ao destinatário dura no máximo isso
FASE_ORDEM_MIN = 30    # mensagem curta do titular na conversa própria até isso depois da ordem é lida como sobre a ordem
# Sétima verificação (AUT6-CURTA-SEM-ASSUNTO, resíduo): "resolvido", "já era", "relaxa", "desencana", "larga", "pare" e "para" no fim
# da mensagem ("Ísis, para") também são parada.
_PARADA_CURTA = re.compile(r"\b(?:so|apenas|somente|soh|amanha|hoje|depois|perai|pera|calma|mudei|volta atras|ainda nao|esquece|deixa|eu que|"
                           r"resolvid[oa]|ja era|relaxa|desencana|larga|pare|parar|para ai|basta|stop|xiu|sossega|aguenta|encerra|finaliza|"
                           r"nem precisa|fecha isso|melhor|segura|espera|nao|"
                           # oitava verificação (resíduo da AUT6-CURTA-SEM-ASSUNTO)
                           r"tranquilo|sem stress|sem estresse|fica quiet[oa]|resolvi|consegui|ja foi|chega disso|arquiva|arquivar|deu certo|"
                           r"tudo certo|ja deu|troquei)\b|"
                           # oitava verificação: "para" ou "chega" sozinhos, ou só com cortesia antes ou depois ("Ísis, para, por favor",
                           # "ok, para", "para por enquanto", "para kkk")
                           # nona verificação (AUT12-PARA-NO-FIM-REMOVIDO): "para" no fim continua parada ("por favor para", "valeu, para")
                           r"\bpara\W*$|"
                           r"(?:^|\bisis\W*)(?:(?:ok|blz|beleza|certo|pronto|ja|ta|agora)\W*)*(?:para|chega)"
                           r"(?:\W*(?:por favor|pf|pfv|obrigad[oa]|valeu|isis|por enquanto|k{2,}|rs+|ai|ja))*\W*$")
# Oitava verificação (AUT8-VOCABULARIO-DA-RESTRICAO): imperativos de escrever, enviar, mandar, ligar, cutucar e "dá um toque".
_VERBO_CONTATO_CURTO = re.compile(r"\b(?:cobr\w*|agradec\w*|pergunt\w*|avis\w*|fal[ae]|manda|mande|mandar|liga|ligue|ligar|chama|chame|chamar|contat\w*|lembr\w*|"
                                  r"escreve|escreva|escrever|envia|envie|enviar|cutuca|cutuque|cutucar|(?:da|de|dar) um toque|"
                                  r"insist\w*)\b")
# Palavras que não trazem objeto próprio numa mensagem curta: artigo, pronome, preposição, auxiliar, decisão, tempo, condição.
_REFERENCIA_CURTA = _ACK_TITULAR | {
    "o", "a", "os", "as", "um", "uma", "uns", "umas", "e", "ou", "mas", "que", "se", "quando", "pra", "para", "pro", "pros", "pras", "com",
    "sem", "de", "do", "da", "dos", "das", "no", "na", "nos", "nas", "em", "por", "pelo", "pela", "ao", "aos", "ate", "isso", "isto",
    "aquilo", "esse", "essa", "este", "esta", "aquele", "aquela", "aqueles", "aquelas", "ele", "ela", "eles", "elas", "dele", "dela",
    "deles", "delas", "nele", "nela", "lhe", "me", "mim", "eu", "voce", "vc", "gente", "meu", "minha", "seu", "sua", "tudo", "nada",
    "ninguem", "alguem", "coisa", "assunto", "caso", "trem", "negocio", "historia", "parada", "esquema", "rapaz", "moco", "cara", "la",
    "ai", "aqui", "ali", "ja", "ainda", "mais", "menos", "muito", "pouco", "bem", "mal", "tambem", "entao", "agora", "logo", "cedo",
    "tarde", "noite", "manha", "hoje", "amanha", "ontem", "depois", "antes", "semana", "mes", "hora", "horas", "min", "minuto", "minutos",
    "dia", "dias", "segunda", "terca", "quarta", "quinta", "sexta", "sabado", "domingo", "pode", "posso", "podemos", "deixa", "deixar",
    "deixe", "precisa", "precisar", "preciso", "precisamos", "vou", "vai", "vamos", "vao", "ir", "ver", "vejo", "ve", "veja", "resolvo",
    "resolve", "resolvi", "resolvido", "resolvida", "resolver", "combinei", "combinamos", "combinar", "falei", "falou", "fiz", "feito",
    "feita", "fazer", "faco", "faz", "deu", "dar", "tranquilo", "pronto", "quero", "queria", "prefiro", "acho", "melhor", "espera",
    "esperar", "espere", "aguarda", "aguardar", "aguarde", "segura", "segurar", "calma", "perai", "pera", "mudei", "mudar", "muda",
    "ideia", "volta", "voltar", "atras", "esquece", "esquecer", "cancela", "cancelar", "parar", "sou", "sei", "quem", "eh", "ser",
    "estar", "ta", "tou", "to", "estou", "ficou", "fica", "ficar", "vez", "nao", "nem", "sim", "nunca", "so", "apenas", "somente", "soh",
    "atrasar", "atrasou", "atraso", "atrasado", "atrasada", "chegar", "chegou", "chega", "sair", "saiu", "sai", "responder", "respondeu",
    "responde", "retornar", "retornou", "retorno", "resposta", "novidade", "acompanha", "acompanhar", "monitora", "olha", "confere",
    "conferir", "aviso", "recado", "mensagem", "msg", "zap", "whatsapp",
    # sétima verificação (AUT7-CLARA-LONGA-SEM-ASSUNTO): referência ao próprio pedido e verbos de cancelamento ou suspensão
    "pedi", "pediu", "pedir", "pedimos", "falamos", "combinado", "cancelei", "suspende", "suspender", "suspenda", "pausa", "pausar",
    "revoga", "revogar", "desiste", "desistir", "desisti", "aborta", "abortar",
    # oitava verificação (AUT8-ALVO-GENERICO-EM-RESTRICAO): demora, repetição e advérbios de restrição
    "demorar", "demora", "demorou", "demorando", "demorasse", "demais", "passar", "passou", "novo", "novamente", "outra", "vez", "daqui",
    "almoco", "janta", "jantar", "horario", "comercial", "combinado", "previsto", "prazo"}


# Sétima verificação (AUT7-OUTRO-ASSUNTO-DECISAO): o titular dizer que ele mesmo vai buscar, retirar ou resolver pessoalmente, ou
# restringir a cobrança com condição ("só cobra se demorar demais", "só cobra depois que o pix cair"), é sobre a ordem.
# Oitava verificação (AUT8-EXECUCAO-E-CONDICAO-BLOQUEIAM-OUTRO-ASSUNTO): só primeira pessoa, sem objeto próprio depois ("vou buscar na
# loja", "eu passo lá", "vou buscar pessoalmente"); "vou buscar a Bruna na escola" e "busca no email o contrato" são outro assunto.
_EXECUCAO_TITULAR = re.compile(r"\b(?:vou|eu|deixa que eu)\s+(?:mesm[oa]\s+)?(?:buscar|busco|retirar|retiro|pegar|pego|passar|passo|resolver|resolvo|"
                               r"ligar|ligo|falar|falo)\b|"
                               # oitava verificação: "vou na loja agora", "eu vou lá" (o lugar é conferido em _execucao_pelo_titular)
                               r"\b(?:eu\s+)?vou\s+(?:mesm[oa]\s+)?(?=(?:na|no|ao|a|la|ali|ai)\b)|"
                               # nona verificação (AUT12-EXECUCAO-ESTREITADA): gatilho de 7720b36 de volta ("resolvo pessoalmente",
                               # "a gente busca", "meu marido busca", "a retirada fica comigo"); a palavra seguinte continua conferida
                               r"\b(?:busc\w*|retir\w*|pessoalmente|eu mesm[oa]|passo (?:la|ai)|vou (?:la|ai)|deixa que eu|eu pego|eu busco)\b|"
                               # oitava verificação (resíduo): "vou dar uma passada lá", "eu levo o carro e pego" (primeira pessoa do presente)
                               r"\b(?:vou dar|dou|darei|eu dou)\s+uma\s+passad(?:a|inha)\b|\b(?:pego|busco|retiro)\b|"
                               r"\b(?:troquei|mudei|passei)\s+(?:(?:pra|para)\s+)?(?:a\s+)?retirada\b")
_LOCAL_DO_TITULAR = {"loja", "balcao", "la", "ai", "aqui", "pessoalmente", "depois", "amanha", "hoje", "agora", "pizzaria", "restaurante",
                     "mercado", "portaria", "lanchonete", "farmacia", "mesmo", "mesma", "com", "ele", "ela", "eles", "elas", "comigo", "fica"}
# Papéis do próprio destinatário e advérbios: não são "outra pessoa" depois do verbo de contato ("só cobra o fornecedor se demorar").
_PAPEL_DESTINATARIO = {"fornecedor", "fornecedora", "loja", "vendedor", "vendedora", "gerente", "dono", "dona", "moca", "moco", "atendente",
                       "empresa", "restaurante", "pizzaria", "mercado", "entregador", "entregadora", "motoboy", "motorista", "lanchonete",
                       "farmacia", "transportadora", "correio", "pessoal", "galera", "cara", "rapaz", "novo", "novamente", "outra", "vez",
                       "daqui", "denovo", "mais", "ainda", "logo"}
_ART_PREP = {"o", "a", "os", "as", "um", "uma", "pro", "pra", "para", "ao", "aos", "com", "de", "do", "da", "dos", "das", "no", "na", "nos",
             "nas", "em", "pelo", "pela", "lhe"}


_BUSCA_PRIMEIRA_PESSOA = re.compile(r"\b(?:vou|eu|deixa que eu)\s+(?:mesm[oa]\s+)?(?:buscar|busco|retirar|retiro|pegar|pego)$")


def _execucao_pelo_titular(t, nomes_w, alvo, txt=""):
    for mt in _EXECUCAO_TITULAR.finditer(t):
        resto = [w for w in re.findall(r"[a-z]+", t[mt.end():]) if w not in _ART_PREP]
        if not resto or resto[0] in _LOCAL_DO_TITULAR or resto[0] in nomes_w or resto[0] in alvo or resto[0] in _PAPEL_DESTINATARIO \
                or resto[0] in _REFERENCIA_CURTA or _VERBO_CONTATO_CURTO.fullmatch(resto[0]):
            return True
        # Nona verificação (resíduo de AUT12-EXECUCAO-ESTREITADA): "eu vou buscar a pizza", "vou retirar o pedido" contam; só a pessoa
        # nomeada ("vou buscar a Bruna na escola") é outro assunto.
        if _BUSCA_PRIMEIRA_PESSOA.search(mt.group(0)) and not _terceiro_nomeado(txt, nomes_w):
            return True
    return False
_CONDICAO_CURTA = re.compile(r"\b(?:se|depois que|apos|quando|caso|antes de|ate)\b")


def _outro_assunto_curto(t, nomes_w, alvo, txt=""):
    """Rodada 8 (efeito restritivo da AUT6-CURTA-SEM-ASSUNTO visto no cenário 46): mensagem curta sem o assunto da missão com pelo
    menos duas palavras de conteúdo próprias, fora do vocabulário de referência, dos nomes e do objetivo, é de outro assunto
    ("marca o dentista da Bruna para quinta", "avisa a Paula que chego tarde"). Uma palavra estranha só não basta: "eu que vou
    cobrar", "já resolvi" e "cobra a Maria" continuam lidas como sobre a ordem (restritivo por desenho)."""
    if _execucao_pelo_titular(t, nomes_w, alvo, txt):
        return False
    vs = list(_VERBO_CONTATO_CURTO.finditer(t))
    if vs and re.search(r"\bme\s*$", t[:vs[0].start()]) and not re.search(r"\b(?:cobr\w*|agradec\w*|insist\w*|so|apenas|somente|soh)\b", t) \
            and not (REVOGACAO.search(t) or SUSPENSAO.search(t) or REVOGACAO_AMBIGUA.search(t)):
        # Nona verificação (AUT12-ME-RETORNO-ANTECIPADO): pedido ao próprio titular ("me avisa", "me lembra") sem verbo da cobrança é
        # outro assunto só quando cita outra pessoa pelo nome ("me avisa se a Paula ligar") ou soma duas palavras próprias ("me lembra
        # amanhã de pagar a luz"). Com "cobrar" na mensagem ("me avisa antes de cobrar", "só cobra se ele não me ligar") continua
        # restrição sobre a ordem; "hoje não, me lembra amanhã" também (sem palavra própria), e "só me avisa", "cancela por enquanto e me
        # avisa" (restrição ou cancelamento junto).
        if _terceiro_nomeado(txt, nomes_w):
            return True
    elif vs and (_PARADA_CURTA.search(t) or _CONDICAO_CURTA.search(t)) and not _outro_alvo_de_contato(t, nomes_w, txt):
        return False
    proprias = {w for w in re.findall(r"[a-z]+", t) if len(w) >= 3 and w not in _REFERENCIA_CURTA and w not in nomes_w and w not in alvo
                and not _VERBO_CONTATO_CURTO.fullmatch(w)}
    return len(proprias) >= 2


def _outro_alvo_de_contato(t, nomes_w, txt=""):
    """Verbo de contato dirigido a outra pessoa, não ao destinatário: é outro assunto, mesmo com restrição. Pessoa = palavra logo
    depois do verbo (e de artigo ou preposição) fora do vocabulário de referência, dos nomes e dos papéis do destinatário ("avisa a
    Paula que chego tarde"; não "cobra o fornecedor se demorar", "cobra de novo", "manda um áudio"). Nona verificação
    (AUT12-RESTRICAO-NOME-PROPRIO-E-OBJETO e AUT12-ME-RETORNO-ANTECIPADO): voltou a regra da primeira palavra (sem pular "um", "pelo",
    "em" nem procurar nome próprio em outra parte da frase); "me + verbo" é pulado aqui e tratado em _outro_assunto_curto."""
    for mt in _VERBO_CONTATO_CURTO.finditer(t):
        if re.search(r"\bme\s*$", t[:mt.start()]):
            continue
        resto = [w for w in re.findall(r"[a-z]+", t[mt.end():]) if w not in ("o", "a", "os", "as", "pro", "pra", "para", "ao", "com", "de", "do",
                                                                              "da", "no", "na")][:1]
        if resto and resto[0] not in _REFERENCIA_CURTA and resto[0] not in nomes_w and resto[0] not in _PAPEL_DESTINATARIO \
                and len(resto[0]) >= 3 and not _VERBO_CONTATO_CURTO.fullmatch(resto[0]) and not _CONDICAO_CURTA.fullmatch(resto[0]) \
                and not _PARADA_CURTA.fullmatch(resto[0]):
            return True
    return False


def _terceiro_nomeado(txt, nomes_w):
    """Nome próprio de outra pessoa no meio da frase (palavra capitalizada depois de minúscula), fora dos nomes da missão."""
    nomes = {norm(m_.group(2)) for m_ in re.finditer(r"([a-záéíóúâêôãõç]+)\s+([A-ZÁÉÍÓÚÂÊÔÃÕÇ][a-záéíóúâêôãõç]+)", str(txt or ""))}
    return bool({w for w in nomes - nomes_w - {"isis"} if w not in _REFERENCIA_CURTA and w not in _PAPEL_DESTINATARIO and len(w) >= 3})


_ANAFORA = {"aquilo", "isso", "isto", "tudo", "que", "oque", "esse", "essa", "este", "esta", "aquele", "aquela", "ele", "ela", "mesmo",
            "mesma", "lance", "historia", "coisa", "negocio", "assunto", "caso", "pedido", "cobranca", "mensagem", "recado", "missao", "tarefa",
            "contato", "acompanhamento", "combinado", "disso", "desse", "dessa", "deste", "desta", "daquilo", "daquele", "daquela", "nisso"}


def _cancelamento_sem_objeto_proprio(t, nomes_w, alvo):
    """Oitava verificação (AUT7-CLARA-LONGA-SEM-ASSUNTO, resíduo): cancelamento, suspensão ou adiamento cujo objeto é anáfora ("aquilo",
    "o que te pedi", "essa cobrança") ou não existe bloqueia, longo ou curto. Só é outro assunto quando o objeto logo depois do verbo é
    um substantivo próprio de outra coisa ("cancela a reunião com o contador")."""
    for rx in (REVOGACAO, SUSPENSAO, REVOGACAO_AMBIGUA):
        for mt in rx.finditer(t):
            # Nona verificação (PRE-CANCELAMENTO-SEGUIDO-DE-VIRGULA): o objeto acaba na pontuação ("esquece, o vizinho trouxe" não tem objeto)
            resto = [w for w in re.findall(r"[a-z]+", re.split(r"[,.;:!?]", t[mt.end():])[0]) if w not in _ART_PREP
                     and w not in ("te", "me", "lhe", "por", "favor", "ai", "la")]
            if not resto or resto[0] in _ANAFORA or resto[0] in nomes_w or resto[0] in alvo or resto[0] in _REFERENCIA_CURTA \
                    or resto[0] in _PAPEL_DESTINATARIO or _VERBO_CONTATO_CURTO.fullmatch(resto[0]):
                return True
    return False


def _so_palavras(t, vocab):
    toks = re.findall(r"[#a-z0-9]+", t)
    return bool(toks) and all(w in vocab or re.fullmatch(r"#?\d+", w) for w in toks)


# Sexta verificação (AUT6-ACK-DATA): cumprimento sem data nem horário. "dia/tarde/noite/bem/bom/tudo" só nas expressões de
# cumprimento ("bom dia", "tudo bem"); número só como #tarefa. "João, dia 20" ou "João, 18" não é cumprimento.
_PERIODO_CUMPRIMENTO = re.compile(r"\b(?:bom dia|boa tarde|boa noite|tudo bem|tudo bom|tudo certo|tudo joia)\b")


def _so_vocab(t, vocab):
    """Como _so_palavras, mas número só como #tarefa ou logo depois de pedido/nota/número."""
    toks = re.findall(r"[#a-z0-9]+", t)
    return bool(toks) and all(w in vocab or re.fullmatch(r"#\d+", w) or (w.isdigit() and i > 0 and toks[i - 1] in ("pedido", "nota", "numero", "n"))
                              for i, w in enumerate(toks))


def _so_cumprimento(t, extra=frozenset()):
    t2 = _PERIODO_CUMPRIMENTO.sub(" ", t)
    if not re.findall(r"[#a-z0-9]+", t2):
        return t2 != t
    return _so_vocab(t2, (_ACK_TITULAR - {"dia", "tarde", "noite", "bem", "bom", "tudo"}) | set(extra))


def _repete_a_ordem(t, txt, m, ts_ms):
    """Quinta verificação (AUT5-N4-ORDEM-REPETIDA): só é a mesma ordem repetida quando autoriza exatamente o mesmo (finalidades) com a
    mesma condição (atraso e horário previsto) da ordem original, sem "só/apenas/agora". Qualquer diferença é decisão posterior."""
    o = (m or {}).get("origem") or {}
    if "finalidades" not in o or re.search(r"\b(?:so|apenas|somente|soh|agora)\b", t):
        return False
    nomes = _nomes_destinatarios(m or {})
    fins = finalidades_da_ordem(txt, nomes, (m or {}).get("objetivo"))
    if "comunicar" not in fins or sorted(fins) != sorted(o.get("finalidades") or []):
        return False
    # Sexta verificação (AUT6-REPETIDA-OUTRO-ALVO): a mesma ordem também por destinatário ("cobra a Maria" não repete "cobra o João").
    if nomes:
        porn = o.get("finalidades_por_nome")
        if not isinstance(porn, dict) or any(sorted(finalidades_da_ordem(txt, [n], (m or {}).get("objetivo"))) != porn.get(n) for n in nomes):
            return False
    c_msg, c_ord = condicoes_da_ordem(txt, ts_ms), o.get("condicoes") or {}
    return bool(c_msg.get("atraso")) == bool(c_ord.get("atraso")) and c_msg.get("previsto_ms") is None and c_ord.get("previsto_ms") is None


def _mensagem_neutra_do_titular(t, txt, nomes_w, alvo, m, ts_ms=None):
    """Mensagem do titular sobre o assunto que NÃO altera a missão (quarta verificação, AUTORIDADE-N4): cumprimento ou
    agradecimento; pergunta de status ("e aí, o #205 já saiu?"); ou a mesma ordem repetida, que a gramática da ordem reconhece
    como contato autorizado. Tudo o mais é tratado como decisão posterior (direção restritiva)."""
    if _so_cumprimento(t, nomes_w):
        return True
    if "?" in str(txt) and _so_vocab(_PERIODO_CUMPRIMENTO.sub(" ", t), _PERGUNTA_TITULAR | (_ACK_TITULAR - {"dia", "tarde", "noite"}) | nomes_w | alvo):
        return True
    toks = re.findall(r"[#a-z0-9]+", t)
    # "não sai" ou "não chega" no presente pode ser recusa ou cancelamento; só o status passado negado ("ainda não chegou") é relato.
    # Sexta verificação (AUT6-STATUS-NAO-CHEGA): por posição; cada "não" tem de vir logo antes de chegou/chegaram/saiu.
    nega_ok = not re.search(r"\bnao\b(?!\s+(?:\w+\s+)?(?:chegou|chegaram|saiu)\b)", t)
    if "?" not in str(txt) and nega_ok and set(toks) & _STATUS_VERBO and not PREV_TEMPO.search(t) and not _HORARIO_INFORMADO.search(t) \
            and all((w in (_STATUS_TITULAR | _ACK_TITULAR | nomes_w | alvo) and w not in _STATUS_SEM) or re.fullmatch(r"#\d+", w) for w in toks) \
            and not set(toks) - _ACK_TITULAR - nomes_w <= {"chega", "ja", "ta", "agora"}:   # oitava verificação: "Ísis, chega" sozinho é parada, não status
        return True   # relato de status do próprio titular ("ainda não chegou a pizza"), sem horário, data ou período
    return _repete_a_ordem(t, txt, m, ts_ms)


def _ids_enviados_pela_isis(mids):
    """IDs de mensagem que o livro R1 registra como envio da Ísis (receipt_owner). Falha de leitura = nenhum (direção restritiva:
    a mensagem continua sendo lida como possível decisão do titular)."""
    mids = [m for m in mids if m]
    if not mids:
        return set()
    try:
        with _ro(R1_LEDGER) as c:
            return {str(r[0]) for r in c.execute("select mid from receipt_owner where mid in (%s)" % ",".join("?" * len(mids)), tuple(mids))}
    except Exception:
        return set()


def _vinculo_ok(m, rota, escopo, origem_ms=None, agora=None):
    """Destinatário vinculado por mensagem do próprio titular a ele (de 72 h antes da ordem até agora) ou por tentativa
    da modalidade A entregue nesta tarefa. Devolve (ok, ref, registro do destinatário, texto do titular ou "")."""
    agora = agora or agora_tz()
    for d in m.get("destinatarios", []):
        if not _mesma_rota(d.get("rota"), rota):
            continue
        v = str(d.get("vinculo") or "")
        if v.startswith("wa:") and "wa_titular_na_conversa" in escopo["vinculos_aceitos"] and origem_ms:
            txt = mensagem_titular_na_conversa(v[3:], rota, desde_ms=int(origem_ms) - VINCULO_JANELA_H * 3600000, ate_ms=int(agora.timestamp() * 1000) + 60000)
            if txt:
                return True, v, d, txt
        if v.startswith("attempt:") and "tentativa_modalidade_a" in escopo["vinculos_aceitos"]:
            try:
                with _ro(R1_LEDGER) as c:
                    r = c.execute("select a.task_id,a.dest,a.state from attempts a join attempt_approvals p on p.attempt_id=a.id where a.id=?",
                                  (v.split(":", 1)[1],)).fetchone()
                if r and int(r[0] or 0) == int(m["tarefa_id"]) and _mesma_rota(r[1], rota) and r[2] == "INTEGRO_ENTREGUE":
                    return True, v, d, ""
            except Exception:
                pass
    return False, None, None, ""


def _slots_ancorados(escopo, slots, dest, texto_titular):
    """Nenhum campo é texto livre do agente: nome = nome fixado no destinatário E escrito pelo titular; demais = escritos pelo titular."""
    for k, regra in (escopo.get("slots_ancorados") or {}).items():
        v = str((slots or {}).get(k, ""))
        if regra == "destinatario_e_titular":
            if not dest or not dest.get("nome") or norm(v) != norm(dest["nome"]):
                return "campo_" + k + "_difere_do_destinatario"
            if not _contem(texto_titular, v):
                return "campo_" + k + "_nao_escrito_pelo_titular"
        elif regra == "titular" and not _contem(texto_titular, v):
            return "campo_" + k + "_nao_escrito_pelo_titular"
    return None


def renderizar(escopo, modelo, slots):
    if modelo not in escopo["modelos"]:
        raise ValueError("modelo fora do catálogo")
    campos = set(re.findall(r"{(\w+)}", escopo["modelos"][modelo]))
    if set(slots or {}) != campos:
        raise ValueError("campos do modelo divergentes")
    for k, v in slots.items():
        if not re.fullmatch(escopo["slots"][k], str(v)):
            raise ValueError("campo inválido: " + k)
    texto = escopo["modelos"][modelo].format(**slots)
    from isis_r1_integridade_v1 import guard_parts
    guard_parts([texto])
    return [texto]


def _historico_concessoes(plano_id=None, rota=None):
    """Concessões consumidas do plano (limite total da missão) ou do DESTINATÁRIO em todos os planos (incerteza, dia, intervalo).
    O destinatário é comparado pelo mesmo critério da conferência da concessão (_mesma_rota: com e sem o nono dígito são a
    mesma pessoa), para que trocar a grafia do número não zere o histórico. Linhas: (consumido, modelo, attempt_id, plano_id, nao_enviado)."""
    try:
        with _db() as c:
            if rota is not None:
                rows = c.execute("select consumido,modelo,attempt_id,plano_id,nao_enviado,rota from concessoes where consumido is not null order by consumido").fetchall()
                return [r[:5] for r in rows if r[5] == rota or _mesma_rota(r[5], rota)]
            return c.execute("select consumido,modelo,attempt_id,plano_id,nao_enviado from concessoes where plano_id=? and consumido is not null order by consumido",
                             (plano_id,)).fetchall()
    except Exception:
        return None


def _uniao(*hs):
    """Histórico do plano e do destinatário juntos, sem repetir a mesma concessão, em ordem de consumo."""
    vistos, out = set(), []
    for h in hs:
        for r in h or []:
            k = (r[0], r[2])
            if k not in vistos:
                vistos.add(k)
                out.append(r)
    return sorted(out, key=lambda r: r[0])


def _tentativas_incertas(hist):
    """Concessão consumida cuja tentativa R1 não está comprovadamente resolvida: nada de nova cobrança automática.
    Única exceção: o remetente marcou que a reserva R1 falhou (antes de fila e transporte) E a tentativa continua sem registro
    R1. Sem reserva o remetente não grava envelope na fila, então nada saiu. A concessão segue consumida (não é restaurada)."""
    out = []
    for h in hist or []:
        att = h[2]
        r = reconciliar_tentativa(att) if att else {"resultado": "INCERTO"}
        if r["resultado"] == "INCERTO" and not (len(h) > 4 and h[4] and r.get("motivo") == "tentativa_inexistente"):
            out.append(att)
    return out


def _cobranca_pendente(m):
    """Motivo para não cobrar a partir do que o ciclo já leu: cobrança encerrada ou suspensa, ou resposta verificada registrada que
    nenhuma reconciliação avaliou (ex.: entrou tarde no coletor com horário anterior à última concessão). None = nada pendente."""
    est = str(m.get("cobranca") or "")
    if est.startswith(("encerrada", "suspensa")):
        return "cobranca_" + est[:40]
    rec = set(m.get("reconciliadas_refs") or [])
    if any(e.get("tipo") == "resposta_destinatario" and e.get("verificada") and e.get("ref") not in rec for e in m.get("evidencias") or []):
        return "resposta_registrada_nao_reconciliada"
    return None


def _respostas(rota, desde_ms, ate_ms=None):
    """Mensagens recebidas da rota (todas as conversas dela) no intervalo. None = não verificável."""
    chats = chats_da_rota(rota)
    if not chats:
        return None
    try:
        q = ",".join("?" * len(chats))
        with _ro(COLETOR) as c:
            rows = c.execute(f"select ts_ms,coalesce(nullif(transcript,''),content,'') from messages where chat_jid in ({q}) and ts_ms>? and ts_ms<? "
                             "and direction='inbound' order by ts_ms limit 500", (*sorted(chats), int(desde_ms), int(ate_ms or 9e15))).fetchall()
        return [(ts, t) for ts, t in rows if str(t).strip()]
    except Exception:
        return None


def _respondeu_desde(rota, desde_ms):
    r = _respostas(rota, desde_ms)
    return None if r is None else bool(r)


def resolver_autoridade(acao, *, plano=None, rota=None, modelo=None, slots=None, valor=None, gatilho=None, agora=None, registrar=True):
    """Separa decisão cognitiva (quem pede), autoridade efetiva (este resolvedor) e execução (remetente oficial).
    Ordem: catálogo > bloqueios absolutos (governor) > interno > indelegável > comunicação (missão, revogação, decisão
    posterior do titular, escopo homologado, origem autenticada, vínculo, catálogo, janela, limites, resposta) > Matriz
    candidata (só restringe) > modo. Em conflito bloqueia só esta ação."""
    agora = agora or agora_tz()
    camadas, motivos = [], []
    m = (plano or {}).get("missao")

    def fim(decisao, **kw):
        r = {"decisao": decisao, "acao": acao, "aprovacao_humana": False, "camadas": camadas, "motivos": motivos, "modo": modo(), **kw}
        if registrar:
            _audit("resolver", {"acao": acao, "decisao": decisao, "plano": (plano or {}).get("id"), "motivos": motivos})
        return r

    todas = ACOES_INTERNAS | ACOES_COMUNICACAO | ACOES_INDELEGAVEIS | ACOES_NEGADAS
    if acao not in todas:
        motivos.append("acao_fora_do_catalogo")
        return fim("NEGADA")
    pol = _policy()
    camadas.append({"camada": "governor", "politica_legivel": pol["ok"], "external_autonomy_default": pol["external_autonomy_default"]})
    hb = HARD_BLOCK.get(acao)
    if hb and hb in pol["hard_blocks"]:
        motivos.append("hard_block:" + hb)
        return fim("REQUER_DECISAO_TITULAR" if hb == "accept_commitment_for_valmont" else "NEGADA")
    if acao in ACOES_NEGADAS:
        motivos.append("acao_negada")
        return fim("NEGADA")
    if acao in ACOES_INTERNAS:
        camadas.append({"camada": "interna"})
        return fim("PERMITIDA_INTERNA")
    if acao in ACOES_INDELEGAVEIS:
        lim = (m or {}).get("limites", {})
        if acao == "negociar_valor" and valor is not None and lim.get("valor_max") is not None and (m or {}).get("origem", {}).get("classe") == "TITULAR_VERIFICADO" \
                and float(valor) <= float(lim["valor_max"]):
            motivos.append("dentro_da_faixa_do_titular:comunicacao_ainda_requer_aprovacao_literal")
            return fim("REQUER_APROVACAO_LITERAL")
        motivos.append("decisao_indelegavel")
        return fim("REQUER_DECISAO_TITULAR")

    # Comunicação externa.
    if gatilho and gatilho.get("classe") in ("TERCEIRO", "AGENTE") and gatilho.get("pede_ampliacao"):
        motivos.append("terceiro_ou_agente_nao_amplia_autoridade")
        return fim("NEGADA")
    if acao != "enviar_mensagem":
        motivos.append("formato_especial_exige_aprovacao_literal")
        return fim("REQUER_APROVACAO_LITERAL")
    if rota and str(rota).endswith("@g.us"):
        motivos.append("grupo_exige_aprovacao_literal")
        return fim("REQUER_APROVACAO_LITERAL")
    if not m:
        motivos.append("sem_missao")
        return fim("REQUER_APROVACAO_LITERAL")
    if plano.get("state") not in ("active", "external"):
        motivos.append("plano_nao_ativo:" + str(plano.get("state"))[:20])
        return fim("BLOQUEADA")
    if m.get("revogacao", {}).get("revogada"):
        motivos.append("missao_revogada")
        return fim("BLOQUEADA")
    if not dt(m.get("expira_em")) or dt(m["expira_em"]) <= agora:
        motivos.append("missao_expirada")
        return fim("BLOQUEADA")
    if acao in (m.get("acoes") or {}).get("proibidas", []):
        motivos.append("proibida_no_contrato")
        return fim("BLOQUEADA")
    t = _tarefa(plano["task_id"])
    if t is None:
        motivos.append("tarefa_indisponivel")
        return fim("BLOQUEADA")
    if norm(t.get("status")) in ("concluida", "concluido", "cancelada", "cancelado", "arquivada") or t.get("hidden_at") or t.get("completed_at"):
        motivos.append("tarefa_encerrada")
        return fim("BLOQUEADA")
    rr = _restricoes_reais(plano, m, acao, agora)
    if rr:
        motivos.append(rr[1])
        return fim(rr[0], escalar=rr[1].startswith(("prazo_", "limite_")))
    try:
        rota_c = _rota(rota)
    except Exception:
        motivos.append("rota_ambigua_ou_invalida")
        return fim("BLOQUEADA")
    camadas.append({"camada": "rota", "rota": rota_c})
    origem = m.get("origem") or {}
    desde = int(origem.get("ts_ms") or (dt(m.get("criada_em")) or agora).timestamp() * 1000)
    post = _decisao_posterior_do_titular(plano, m, desde)
    if not post["ok"]:
        motivos.append("decisao_do_titular_nao_verificavel")
        return fim("BLOQUEADA")
    if post["posterior"]:
        motivos.append("decisao_posterior_do_titular:" + post["ref"])
        return fim("BLOQUEADA")
    if post.get("recebimento_relatado") and modelo == "cobrar_previsao":
        motivos.append("titular_relatou_recebimento:" + post["recebimento_relatado"])
        return fim("BLOQUEADA")
    escopos = [a.get("escopo") for a in m.get("autorizacoes", []) if a.get("escopo")]
    escopo_id = next((e for e in escopos if e in ESCOPOS_HOMOLOGADOS), None)
    if not escopo_id:
        motivos.append("escopo_nao_homologado" if escopos else "sem_escopo_operacional")
        return fim("REQUER_APROVACAO_LITERAL")
    esc = ESCOPOS_HOMOLOGADOS[escopo_id]
    camadas.append({"camada": "escopo", "escopo": escopo_id})
    if acao not in esc["acoes"] or acao not in (m.get("acoes") or {}).get("permitidas", []):
        motivos.append("acao_fora_do_escopo_ou_do_contrato")
        return fim("REQUER_APROVACAO_LITERAL")
    v = {}
    if esc["exige_origem"] == "TITULAR_VERIFICADO":
        v = verificar_origem_titular(str(origem.get("ref", "")).removeprefix("wa:")) if origem.get("tipo") == "whatsapp_titular" else {"ok": False}
        if not v.get("ok") or v.get("texto_sha") != origem.get("texto_sha") or int(v.get("ts_ms") or -1) != int(origem.get("ts_ms") or -2) \
                or origem.get("classe") != "TITULAR_VERIFICADO":
            motivos.append("origem_nao_autenticada_ou_alterada")
            return fim("REQUER_APROVACAO_LITERAL")
        camadas.append({"camada": "origem", "ref": origem.get("ref"), "classe": "TITULAR_VERIFICADO"})
    texto_ordem = v.get("texto_integral") or v.get("texto", "")
    nomes_rota = [str(x.get("nome")) for x in m.get("destinatarios", []) if x.get("nome") and _mesma_rota(x.get("rota"), rota)]
    fins = finalidades_da_ordem(texto_ordem, nomes_rota, m.get("objetivo", ""))
    if "comunicar" not in fins or modelo not in fins:
        motivos.append("ordem_nao_autoriza_esta_acao:" + str(modelo)[:30])
        return fim("REQUER_APROVACAO_LITERAL")
    camadas.append({"camada": "finalidade_da_ordem", "finalidades": sorted(fins)})
    if modelo == "cobrar_previsao":
        ca = _condicao_atraso(condicoes_da_ordem(texto_ordem, origem.get("ts_ms")), agora)
        if ca:
            motivos.append(ca[1])
            return fim(ca[0], reavaliar=ca[0] == "BLOQUEADA")
    ok, vinc, dest_rec, vinc_txt = _vinculo_ok(m, rota, esc, origem_ms=origem.get("ts_ms"), agora=agora)
    if not ok:
        motivos.append("destinatario_nao_vinculado")
        return fim("REQUER_APROVACAO_LITERAL")
    camadas.append({"camada": "vinculo", "ref": vinc})
    try:
        parts = renderizar(esc, modelo, slots or {})
    except (ValueError, KeyError) as e:
        motivos.append("texto_fora_do_catalogo:" + str(e)[:60])
        return fim("REQUER_APROVACAO_LITERAL")
    anc = _slots_ancorados(esc, slots, dest_rec, str(v.get("texto_integral") or v.get("texto") or "") + "\n" + str(vinc_txt or ""))
    if anc:
        motivos.append(anc)
        return fim("REQUER_APROVACAO_LITERAL")
    req = esc.get("requisito_modelo", {}).get(modelo)
    if req and not any(e.get("tipo") == req for e in m.get("evidencias", [])):
        motivos.append("requisito_ausente:" + req)
        return fim("REQUER_APROVACAO_LITERAL")
    if not janela_permitida(m, agora, esc["janela"]):
        nat = natureza_da_demanda(plano, m)
        motivos.append("fora_da_janela_de_contato")
        motivos.append("natureza:" + nat)
        if nat == "entrega_em_andamento":
            # Entrega da mesma noite não vai para a próxima janela comercial (lá ela já perdeu o sentido): silêncio, e a cobrança
            # expira com o prazo real. Alçada noturna para isso é PROPOSTA pendente de aprovação do titular, não regra vigente.
            return fim("BLOQUEADA", reavaliar=False, adiar_para_janela=False)
        return fim("BLOQUEADA", reavaliar=True, adiar_para_janela=True)
    hist = _historico_concessoes(plano_id=plano["id"])
    hist_dest = _historico_concessoes(rota=rota_c)
    if hist is None or hist_dest is None:
        motivos.append("historico_indisponivel")
        return fim("BLOQUEADA")
    # Incerteza, limite diário, intervalo e referência de "respondeu": plano E destinatário juntos (o mais restritivo).
    hist_r = _uniao(hist, hist_dest)
    incertas = _tentativas_incertas(hist_r)
    if incertas:
        motivos.append("tentativa_incerta_conciliar:" + ",".join(str(x) for x in incertas)[:80])
        return fim("BLOQUEADA")
    cobranca = modelo in esc.get("para_se_respondeu", ())
    if cobranca:
        # Segunda verificação (AUTORIDADE-5): o estado da cobrança calculado pelo ciclo (encerrada ou suspensa) e resposta já
        # registrada como evidência que nenhuma reconciliação avaliou também bloqueiam, mesmo com horário anterior à referência.
        pend = _cobranca_pendente(m)
        if pend:
            motivos.append(pend)
            return fim("BLOQUEADA")
        ref_ms = max(int(hist_r[-1][0] * 1000) if hist_r else 0, int(origem.get("ts_ms") or desde), int(m.get("reconciliado_ate_ms") or 0))
        r = _respondeu_desde(rota, ref_ms)
        if r is None or r:
            motivos.append("respondeu_reconciliar" if r else "coletor_indisponivel")
            return fim("BLOQUEADA")
    lim = m.get("limites") or {}
    max_total = min(esc["max_mensagens"], lim.get("max_mensagens", esc["max_mensagens"]))
    max_dia = min(esc["max_por_dia"], lim.get("max_por_dia", esc["max_por_dia"]))
    intervalo = max(esc["intervalo_min"], lim.get("intervalo_min", esc["intervalo_min"]))
    if len(hist) >= max_total:
        motivos.append("limite_total_de_mensagens")
        return fim("BLOQUEADA", escalar=True)
    cobrancas = [h for h in hist_r if h[1] in esc.get("para_se_respondeu", ())]
    hoje = [h for h in cobrancas if datetime.fromtimestamp(h[0], TZ).date() == agora.date()]
    if cobranca and (len(hoje) >= max_dia or (cobrancas and agora.timestamp() - cobrancas[-1][0] < intervalo * 60)):
        motivos.append("limite_diario_ou_intervalo")
        return fim("BLOQUEADA", reavaliar=True)
    mc = matriz_candidata([m.get("objetivo", ""), acao])
    camadas.append({"camada": "matriz_candidata", **mc})
    if not mc.get("ok"):
        motivos.append("matriz_indisponivel")
        return fim("REQUER_APROVACAO_LITERAL")
    if any(x["level"] in ("A0", "A1", "A2") for x in mc.get("regras", [])):
        motivos.append("matriz_restringe")
        return fim("REQUER_APROVACAO_LITERAL")
    if modo() != "ativo":
        motivos.append("modo_nao_ativo")
        return fim("REQUER_APROVACAO_LITERAL", seria_permitida=True, parts=parts, escopo=escopo_id)
    return fim("PERMITIDA_MODALIDADE_B", parts=parts, escopo=escopo_id)


# ------------------------------------------------------------------------------------------------ concessão operacional
def _env_limpo(nomes):
    sujos = [k for k in nomes if os.environ.get(k)]
    if sujos:
        raise ValueError("Modalidade operacional recusada: rota alternativa no ambiente (" + ",".join(sujos) + ").")


def emitir_concessao(plano_id, modelo, slots, rota, *, agora=None):
    """Concessão única (modalidade B). Só para escopo homologado e decisão PERMITIDA_MODALIDADE_B. Nunca é aprovação humana."""
    agora = agora or agora_tz()
    _env_limpo(AMBIENTE_PROIBIDO)
    d = _ler_pra()
    p = (d or {}).get("plans", {}).get(plano_id)
    if not p:
        raise ValueError("plano inexistente")
    r = resolver_autoridade("enviar_mensagem", plano=p, rota=rota, modelo=modelo, slots=slots, agora=agora)
    if r["decisao"] != "PERMITIDA_MODALIDADE_B":
        return {"ok": False, "decisao": r["decisao"], "motivos": r["motivos"]}
    gid = uuid.uuid4().hex
    prova = {"camadas": r["camadas"], "origem": p["missao"]["origem"].get("ref"), "missao": p["missao"]["id"], "finalidade": modelo}
    with _db() as c:
        c.execute("begin immediate")
        c.execute("insert into concessoes(grant_id,escopo,plano_id,tarefa,rota,modelo,parts,parts_sha,prova,criado,expira) values(?,?,?,?,?,?,?,?,?,?,?)",
                  (gid, r["escopo"], plano_id, int(p["task_id"]), _rota(rota), modelo, json.dumps(r["parts"], ensure_ascii=False),
                   sha("\n".join(r["parts"])), json.dumps(prova, ensure_ascii=False, default=str), agora.timestamp(), agora.timestamp() + 600))
    _audit("concessao_emitida", {"grant": gid, "plano": plano_id, "escopo": r["escopo"], "modelo": modelo})
    return {"ok": True, "grant_id": gid, "parts": r["parts"], "texto": "\n".join(r["parts"]), "escopo": r["escopo"], "aprovacao_humana": False,
            "uso": "isis_enviar_whatsapp.py --para ROTA --tarefa ID --texto TEXTO --texto-exato --r1-direto operacional --r1-aprovacao-id GRANT"}


def _concessao(gid):
    with _db() as c:
        return c.execute("select grant_id,escopo,plano_id,tarefa,rota,modelo,parts,parts_sha,criado,expira,consumido,attempt_id from concessoes where grant_id=?",
                         (gid,)).fetchone()


def _conferir_concessao(gid, dest, tarefa, texto, agora):
    if modo() != "ativo":
        raise ValueError("Modalidade operacional desligada (modo " + modo() + ").")
    try:
        g = _concessao(gid)
    except sqlite3.Error:
        raise ValueError("Registro de concessões indisponível.")
    if not g:
        raise ValueError("Concessão inexistente.")
    if g[1] not in ESCOPOS_HOMOLOGADOS:
        raise ValueError("Escopo da concessão não homologado.")
    if g[10] is not None or g[9] < agora.timestamp():
        raise ValueError("Concessão expirada ou já utilizada.")
    if int(tarefa or 0) != g[3] or not _mesma_rota(dest, g[4]) or str(dest).endswith("@g.us"):
        raise ValueError("Concessão não corresponde à tarefa ou ao destinatário.")
    parts = json.loads(g[6])
    if "\n".join(parts) != texto or sha(texto) != g[7]:
        raise ValueError("Texto diverge da concessão.")
    return g, parts


def validar_concessao(gid, dest, tarefa, texto, *, agora=None):
    """Chamado pelo remetente ANTES de qualquer outra trava (sem consumir). Devolve os balões da concessão."""
    _env_limpo(AMBIENTE_PROIBIDO)
    return _conferir_concessao(gid, dest, tarefa, texto, agora or agora_tz())[1]


def consumir_concessao(gid, dest, tarefa, texto, *, attempt_id, agora=None):
    """Consumo atômico imediatamente antes da reserva R1, com revalidação completa da autoridade."""
    agora = agora or agora_tz()
    _env_limpo(AMBIENTE_PROIBIDO_NO_CONSUMO)
    g, _parts = _conferir_concessao(gid, dest, tarefa, texto, agora)
    slots = _slots_de(g)
    # A revalidação roda DENTRO da trava de escrita: duas concessões distintas não passam juntas pelos limites (dia,
    # intervalo, total, tentativa incerta). A segunda vê a primeira consumida e a tentativa ainda incerta. O plano é lido
    # já com a trava tomada (revogação gravada antes disso é vista).
    with _db() as c:
        c.execute("begin immediate")
        p = ((_ler_pra() or {}).get("plans", {}) or {}).get(g[2])
        if not p:
            raise ValueError("Plano da concessão inexistente.")
        r = resolver_autoridade("enviar_mensagem", plano=p, rota=dest, modelo=g[5], slots=slots, agora=agora)
        if r["decisao"] != "PERMITIDA_MODALIDADE_B" or r.get("parts") != json.loads(g[6]):
            raise ValueError("Revalidação antes do transporte recusou: " + ",".join(r["motivos"])[:200])
        cur = c.execute("update concessoes set consumido=?,attempt_id=? where grant_id=? and consumido is null and expira>=?",
                        (agora.timestamp(), str(attempt_id), gid, agora.timestamp()))
        if cur.rowcount != 1:
            raise ValueError("Concessão já utilizada.")
    _audit("concessao_consumida", {"grant": gid, "attempt": attempt_id})
    return {"ok": True, "escopo": g[1], "aprovacao_humana": False}


def revalidar_pre_transporte(gid, attempt_id, *, agora=None):
    """Revalidação tardia da modalidade B (devolução GPT, AE-07). Roda no remetente depois do consumo e da reserva R1, antes de
    qualquer fila ou transporte, e de novo na delegação imediatamente antes de publicar o pedido ao gateway (cada repetição
    interna passa por ela). Só leitura. NÃO chama resolver_autoridade: a própria tentativa, já consumida e pendente, contaria
    como incerta e esgotaria o limite. Recusa (ok=False) quando: modo não é ativo; ambiente com rota alternativa; concessão não
    consumida por esta tentativa; escopo não homologado; plano ou missão não vigente, revogada (inclusive em outro plano da
    tarefa); tarefa encerrada; decisão posterior do titular; resposta nova do destinatário desde o consumo; fonte não verificável.
    Janela residual, fora deste código: da publicação do pedido até o sendMessage do gateway (outro processo)."""
    agora = agora or agora_tz()
    r = {"ok": False}
    try:
        if modo() != "ativo":
            r["motivo"] = "modo_nao_ativo"
            return r
        _env_limpo(AMBIENTE_PROIBIDO_NO_CONSUMO)
        g = _concessao(gid)
        if not g:
            r["motivo"] = "concessao_inexistente"
            return r
        if g[10] is None or str(g[11]) != str(attempt_id):
            r["motivo"] = "concessao_nao_consumida_por_esta_tentativa"
            return r
        if g[1] not in ESCOPOS_HOMOLOGADOS:
            r["motivo"] = "escopo_nao_homologado"
            return r
        d = _ler_pra()
        p = ((d or {}).get("plans") or {}).get(g[2])
        if not p or not p.get("missao"):
            r["motivo"] = "missao_inexistente"
            return r
        m = p["missao"]
        if not _vigente(p, agora):
            r["motivo"] = "missao_revogada_ou_nao_vigente"
            return r
        origem_ms = int((m.get("origem") or {}).get("ts_ms") or (dt(m.get("criada_em")) or agora).timestamp() * 1000)
        rev_ms, _ordem, _vig = _marcos_da_tarefa(d, p["task_id"], p["id"])
        if rev_ms and rev_ms > origem_ms:
            r["motivo"] = "revogacao_na_tarefa"
            return r
        t = _tarefa(p["task_id"])
        if t is None or norm(t.get("status")) in ("concluida", "concluido", "cancelada", "cancelado", "arquivada") or t.get("hidden_at") or t.get("completed_at"):
            r["motivo"] = "tarefa_encerrada_ou_indisponivel"
            return r
        post = _decisao_posterior_do_titular(p, m, origem_ms)
        if not post.get("ok") or post.get("posterior"):
            r["motivo"] = "decisao_posterior_do_titular" if post.get("ok") else "decisao_do_titular_nao_verificavel"
            return r
        if post.get("recebimento_relatado") and g[5] == "cobrar_previsao":
            r["motivo"] = "titular_relatou_recebimento"
            return r
        # Revisão da rodada 3 (AUT-07): o que pode mudar entre o consumo e a publicação (tentativa do próprio PRA, escopo e prazo do
        # plano, prazo real, janela) é conferido de novo. Nada disso depende do histórico de concessões.
        esc = ESCOPOS_HOMOLOGADOS[g[1]]
        rr = _restricoes_reais(p, m, "enviar_mensagem", agora)
        if rr:
            r["motivo"] = "restricao_real:" + rr[1]
            return r
        if not janela_permitida(m, agora, esc["janela"]):
            r["motivo"] = "fora_da_janela_de_contato"
            return r
        # Segunda verificação (AUTORIDADE-2 e 3): a ordem é relida na fonte; o modelo continua dentro da finalidade da ordem para
        # este destinatário e a condição de atraso continua satisfeita no instante da publicação.
        o = m.get("origem") or {}
        vo = verificar_origem_titular(str(o.get("ref", "")).removeprefix("wa:")) if o.get("tipo") == "whatsapp_titular" else {"ok": False}
        if not vo.get("ok") or vo.get("texto_sha") != o.get("texto_sha") or int(vo.get("ts_ms") or -1) != int(o.get("ts_ms") or -2):
            r["motivo"] = "origem_nao_verificavel"
            return r
        texto_ordem = vo.get("texto_integral") or vo.get("texto", "")
        nomes_rota = [str(x.get("nome")) for x in m.get("destinatarios", []) if x.get("nome") and _mesma_rota(x.get("rota"), g[4])]
        if g[5] not in finalidades_da_ordem(texto_ordem, nomes_rota, m.get("objetivo", "")):
            r["motivo"] = "ordem_nao_autoriza_esta_acao"
            return r
        if g[5] == "cobrar_previsao":
            ca = _condicao_atraso(condicoes_da_ordem(texto_ordem, o.get("ts_ms")), agora)
            if ca:
                r["motivo"] = ca[1]
                return r
        # AUT-04: cobrança usa a MESMA referência do consumo (última concessão anterior, ordem, reconciliação): resposta com horário
        # antigo que entrou tarde no coletor também recusa. Outros modelos: resposta posterior ao consumo.
        if g[5] in esc.get("para_se_respondeu", ()):
            pend = _cobranca_pendente(m)
            if pend:
                r["motivo"] = pend
                return r
            h_p, h_r = _historico_concessoes(plano_id=p["id"]), _historico_concessoes(rota=g[4])
            if h_p is None or h_r is None:
                r["motivo"] = "historico_indisponivel"
                return r
            anteriores = [h for h in _uniao(h_p, h_r) if str(h[2]) != str(attempt_id)]
            ref_ms = max(int(anteriores[-1][0] * 1000) if anteriores else 0, origem_ms, int(m.get("reconciliado_ate_ms") or 0))
        else:
            ref_ms = int(g[10] * 1000) - 2000
        resp = _respostas(g[4], ref_ms)
        if resp is None:
            r["motivo"] = "coletor_indisponivel"
            return r
        if resp:
            r["motivo"] = "resposta_nova_do_destinatario"
            return r
        r = {"ok": True}
        return r
    except Exception as e:
        r = {"ok": False, "motivo": "revalidacao_indisponivel:" + type(e).__name__}
        return r
    finally:
        try:
            _audit("revalidacao_pre_transporte", {"grant": gid, "attempt": attempt_id, "ok": r.get("ok"), "motivo": r.get("motivo")})
        except Exception:
            pass


def registrar_nao_envio(gid, attempt_id, motivo):
    """Chamado pelo remetente quando a concessão já foi consumida e a reserva R1 falhou, antes de fila e transporte. A concessão
    continua consumida (nunca é restaurada nem reutilizável). A marca só libera a incerteza se, na conciliação, a tentativa
    continuar sem registro R1 (ver _tentativas_incertas). Uma queda do processo entre consumo e reserva não grava a marca e a
    rota fica bloqueada até conciliação por decisão do titular (direção restritiva)."""
    with _db() as c:
        cur = c.execute("update concessoes set nao_enviado=? where grant_id=? and attempt_id=? and consumido is not null and nao_enviado is null",
                        (str(motivo or "reserva_r1_falhou")[:120], str(gid), str(attempt_id)))
    _audit("concessao_sem_envio", {"grant": gid, "attempt": attempt_id, "motivo": str(motivo)[:120], "marcada": cur.rowcount == 1})
    return cur.rowcount == 1


def _slots_de(g):
    """Recupera os campos do texto renderizado comparando com o modelo (sem guardar texto livre separado)."""
    esc = ESCOPOS_HOMOLOGADOS.get(g[1]) or ESCOPOS_CANDIDATOS.get(g[1])
    modelo = esc["modelos"][g[5]]
    padrao = re.escape(modelo)
    for k in set(re.findall(r"{(\w+)}", modelo)):
        padrao = padrao.replace(re.escape("{" + k + "}"), "(?P<%s>%s)" % (k, esc["slots"][k]), 1)
    mm = re.fullmatch(padrao, "\n".join(json.loads(g[6])))
    if not mm:
        raise ValueError("Texto da concessão não corresponde ao modelo.")
    return mm.groupdict()


def escopo_da_concessao(gid):
    g = _concessao(gid)
    return g[1] if g else ""


def rastro_concessao(gid):
    """Rastro de modalidade B: origem da autorização, finalidade, destinatário, conteúdo final, tentativa e recibo."""
    with _db() as c:
        g = c.execute("select grant_id,escopo,plano_id,tarefa,rota,modelo,parts,prova,criado,consumido,attempt_id from concessoes where grant_id=?",
                      (gid,)).fetchone()
    if not g:
        return None
    out = dict(zip(("grant_id", "escopo", "plano_id", "tarefa", "rota", "finalidade", "parts", "prova", "criado", "consumido", "attempt_id"), g))
    out["parts"], out["prova"], out["aprovacao_humana"] = json.loads(out["parts"]), json.loads(out["prova"]), False
    if out["attempt_id"]:
        out["resultado"] = reconciliar_tentativa(out["attempt_id"])
    return out


# --------------------------------------------------------------------------------------- revalidação antes do consumo
def _agenda_revisao(dest, texto, agora=None):
    """Mesma classificação da trava de agenda do gateway, SOMENTE leitura (não chama reservar). Exceção = não decide aqui;
    o gateway continua sendo a trava autoritativa."""
    try:
        import isis_agenda_reservas as ar
        if ar.dono(dest):
            return None
        t = ar.norm(texto)
        if not ar.AGENDA.search(t) and not ar.HORA.search(t) and not (ar.ACEITE.search(t) and len(t.split()) <= 12):
            return None
        now = agora or agora_tz()
        x = ar.classificar(texto, ar.contexto(dest, now), now)
        return {"modo": x.get("modo"), "motivo": x.get("motivo")} if x.get("modo") == "revisao" else None
    except Exception:
        return None


def _emissao_previa(aprovacao_id):
    try:
        from isis_r1_integridade_v1 import PREVIEWS
        with _ro(PREVIEWS) as c:
            r = c.execute("select expires from previews where approval_id=?", (str(aprovacao_id),)).fetchone()
        return r[0] - 1800 if r else None
    except Exception:
        return None


def pre_consumo(*, destino, tarefa, texto, modalidade, conducao=False, aprovacao_id=None, agora=None):
    """Imediatamente antes de consumir aprovação (modalidade A) ou concessão (B). Recusa aqui não queima a prévia.
    off: nada. observar: só registra o que bloquearia. ativo: bloqueia."""
    m = modo()
    if m == "off":
        return {"ok": True, "modo": "off"}
    agora = agora or agora_tz()
    falhas = []
    # Revisão da rodada 3 (AUT-08): estado do PRA ilegível (arquivo existe e não lê) ou emissão da prévia desconhecida com missão
    # revogada não passam em silêncio: recusa que preserva a prévia. Arquivo do PRA inexistente = nenhuma missão.
    d_pra = _ler_pra() if tarefa else None
    if tarefa and d_pra is None and PRA_STATE.exists():
        falhas.append({"codigo": "PRA_ILEGIVEL", "motivo": "estado do PRA ilegível: revogação não verificável; prévia preservada"})
    p, mis = missao_da_tarefa(tarefa, d_pra, vigente=False) if d_pra else (None, None)
    if mis and mis.get("revogacao", {}).get("revogada"):
        rev = dt(mis["revogacao"]["em"])
        emit = _emissao_previa(aprovacao_id) if modalidade == "confirmado" else None
        if modalidade == "operacional" or not rev or emit is None or rev.timestamp() > emit:
            falhas.append({"codigo": "MISSAO_REVOGADA", "motivo": "missão revogada depois da aprovação/concessão (ou momento não verificável)"})
    if not conducao:
        ag = _agenda_revisao(destino, texto, agora)
        if ag:
            falhas.append({"codigo": "AGENDA_PRE_CONSUMO_REVISAO", "motivo": "agenda precisa de revisão (" + str(ag.get("motivo")) + "); prévia preservada"})
    r = {"ok": not falhas or m == "observar", "modo": m, "falhas": falhas}
    if falhas:
        r.update(codigo=falhas[0]["codigo"], motivos=[f["motivo"] for f in falhas])
    _audit("pre_consumo", {"tarefa": tarefa, "modalidade": modalidade, "falhas": [f["codigo"] for f in falhas], "bloqueou": not r["ok"]})
    return r


# --------------------------------------------------------------------------------------------------------- reconciliação
# Suficiência da resposta (devolução GPT, AE-03). Três saídas: "suficiente" encerra a cobrança, "insuficiente" (ex.: "anotado",
# "não saiu") permite reabrir a cobrança e "ambigua" não encerra nem reabre: vai ao titular. Negação na mesma oração anula o
# horário ou o status; pergunta, hesitação e horário sem contexto de entrega são ambíguos (direção restritiva).
PREV_TEMPO = re.compile(r"(?:\b\d{1,2}\s*(?:h|hs|hr|hrs|hora|horas)\b|\b\d{1,2}:\d{2}\b|\b\d{1,3}\s*(?:min|mins|minuto|minutos|minutinho|minutinhos)\b|"
                        r"\bmeia\s+hora\b|\b(?:em|daqui a|dentro de|de|uns|umas|cerca de|tipo|mais ou menos|aproximadamente)\s+(?:uma|duas|tres)\s+horas?\b)")
PREV_STATUS = re.compile(r"\b(?:saiu|saindo|a caminho|em rota|ja (?:esta|ta) indo|despachad\w*|com o (?:motoboy|entregador))\b")
# Revisão da rodada 3 (AUT-01): "em", "daqui" e "ate" sozinhos não são contexto de entrega ("te retorno em 20 min").
PREV_CONTEXTO = re.compile(r"\b(?:cheg\w*|entreg\w*|sai|saira|sair|saindo|saiu|previsao|motoboy|entregador|caminho|pront[oa])\b")
# Promessa de retorno, negação da previsão e hesitação em QUALQUER oração tornam a mensagem ambígua (não suficiente).
PREV_PROMESSA = re.compile(r"\b(?:retorn\w*|respond\w*|falo|aviso|confirmo|vejo|verifico|checo|olho|consulto|pergunto|ligo|chamo|passo|mando|"
                           r"envio|informo|digo|repasso|atualizo|te falo|te digo)\b")
# Segunda verificação (AUTORIDADE-4): negação da previsão em qualquer ponto da oração ("não consigo te dar previsão", "não faço
# ideia", "não consigo garantir"), sem limite de palavras entre "não" e o objeto.
PREV_SEM_PREVISAO = re.compile(r"\bsem\s+(?:previs\w*|prazo|estimativa|horario|hora certa)\b|\bnao\b[^,.;!?\n]*?\b(?:previs\w*|prazo|estimativa|horario|"
                               r"hora certa|prever|ideia|garant\w*|certeza|como saber|como dizer|como informar|como passar)\b|\bnao sei\b")
# Resposta posterior que contradiz uma previsão já dada (atraso, negação, problema): a previsão anterior deixa de valer.
PREV_CONTRADIZ = re.compile(r"\b(?:nao|nem|sem|nunca|atras\w*|demor\w*|imprevist\w*|problema\w*|cancel\w*)\b")
PREV_NEGA = re.compile(r"\b(?:nao|nem|sem|nunca|nada)\b")
# Sétima verificação (AUT7-PREV-A-CONFIRMAR): previsão "a confirmar", "a definir", "sujeito a" ou condicionada também é hesitação.
PREV_HESITA = re.compile(r"\b(?:acho|talvez|sei la|vou ver|vou verificar|vou confirmar|depende|provavelmente|quem sabe|nao sei|nao faco ideia|"
                         r"nao tenho como|nao tenho certeza|nao garanto|nao consigo garantir|a confirmar|a definir|sujeit[oa] a|a principio|"
                         r"em principio|por enquanto|se (?:tudo )?der (?:tudo )?certo|se nao (?:atrasar|chover|der problema)|estimad[oa]|aproximad[oa] e incert\w*)\b")
# Oração que só nega o status ("não saiu ainda", "ainda não", "não chegou o pedido"): não anula a previsão dada em outra oração.
# Qualquer outra oração negada sem horário, ao lado de uma previsão, torna a mensagem ambígua (AUTORIDADE-4).
_SO_STATUS = {"ainda", "ja", "infelizmente", "olha", "entao", "bom", "boa", "oi", "ola", "opa", "dia", "tarde", "noite", "nao", "nem", "foi",
              "esta", "ta", "ficou", "saiu", "chegou", "pronto", "pronta", "despachado", "despachada", "enviado", "enviada", "entregue",
              "saindo", "por", "enquanto", "o", "a", "os", "as", "seu", "sua", "do", "da", "senhor", "senhora", "amigo", "amiga"}
# Terceira verificação (AUTORIDADE-4): a lista de negações não fechava ("ninguém sabe", "impossível dizer", "mentira, nem saiu").
# Ao lado de uma previsão, só passam orações reconhecidas: previsão, status negado ou palavras neutras (saudação, agradecimento,
# "pedido confirmado"); qualquer outra oração torna a mensagem ambígua, e status negado ao lado de status afirmado também.
_PREV_NEUTRAS = _SO_STATUS | {"obrigado", "obrigada", "valeu", "ok", "okay", "blz", "beleza", "certo", "perfeito", "combinado", "anotado",
                              "pedido", "confirmado", "confirmada", "recebido", "recebida", "sim", "pode", "deixar", "isis", "tudo", "bem",
                              "joia", "querido", "querida", "moca", "moco", "segue", "aqui"}
# Quarta verificação (AUTORIDADE-4 e M4): a lista de permissões vale também DENTRO da oração com horário ou status. Tirado o
# horário, o resto da oração só pode ter palavras de entrega, do pedido ou neutras. "Duvido que chegue em 30 min", "Em 20 min te
# passo a previsão", "O João saiu pra almoçar, volta em 20 min" e "O sistema saiu do ar" deixam de ser previsão (ambíguas).
_PREV_ORACAO_OK = _PREV_NEUTRAS | {
    "chega", "chegam", "chegar", "chegando", "chegara", "chegarao", "chegaria", "chegue", "cheguem", "sai", "saem", "sair", "saira", "sairao",
    "saindo", "saiu", "sairam", "entrega", "entregam", "entregar", "entregamos", "entregando", "entregaremos", "entregue", "vai", "vao",
    "deve", "devem", "previsao", "previsto", "prevista", "estimativa", "de", "em", "daqui", "a", "as", "ate", "uns", "umas", "uma", "cerca",
    "mais", "ou", "menos", "aproximadamente", "aprox", "por", "das", "do", "dos", "no", "na", "para", "pra", "pro", "hoje", "agora",
    "tipo", "torno", "indo", "caminho", "rota", "motoboy", "entregador", "moto", "pedido", "pedidos", "pizza", "lanche", "lanches", "comida",
    "encomenda", "mercadoria", "produto", "produtos", "pacote", "caixa", "item", "itens", "compra", "com", "e", "seu", "sua",
    "pronto", "pronta", "prontos", "prontas", "despachado", "despachada", "enviado", "enviada", "ficou", "fica", "ficara", "max", "maximo",
    "no maximo", "minutinho", "minutinhos", "min", "minutos", "minuto", "hora", "horas", "h", "hs", "hr", "hrs"}
# Quinta verificação (AUT5-M4 e AUT5-PREV-ENTREGUE-COM-HORA): "volta" só em "por volta de"; "aqui" dentro da oração da previsão
# fala da loja ("o motoboy chega aqui em 20 min"); "nota" com "saiu" é nota emitida. Entrega anunciada ("foi entregue às 10h",
# "chegou às 10h") nunca é previsão, com ou sem horário. Emoji de dúvida torna a resposta ambígua.
_PREV_ORACAO_SEM = {"aqui"}
PREV_ENTREGA_FEITA = re.compile(r"\b(?:chegou|chegaram|entregaram|entregamos|entreguei|foi entregue|ja entreg\w*|deixamos ai|deixei ai|"
                                r"entregue)\b(?!\s+(?:a|ao|pro|pra|para o|para a)\s+(?:motoboy|entregador|transportadora|correio))")
PREV_EMOJI_DUVIDA = re.compile("[\U0001F937\U0001F91E\U0001F644\U0001F914\U0001F643\U0001F62C\U0001FAE3\U0001F636]")
PREV_OUTRO_DIA = re.compile(r"\b(?:amanha|ontem|anteontem|semana|segunda|terca|quarta|quinta|sexta|sabado|domingo|mes|ou mais|no minimo|"
                            r"pelo menos)\b|\bdia\s+\d{1,2}\b|\b\d{1,2}/\d{1,2}\b")
PREV_NAO_ETA = re.compile(r"\b(?:abr\w*|fech\w*|funcion\w*|horario|atendimento|expediente|abert[oa]|aberto|promoc\w*|reserva\w*)\b")
PREV_SO_TEMPO = re.compile(r"^(?:(?:uns|umas|uma|tipo|cerca de|em torno de|por volta d[ea]s?|mais ou menos|aprox\w*|em|as|daqui a)\s+)*$")


_PREV_SIMBOLO_OK = {"\U0001F44D", "\u2705", "\U0001F64F"}   # 👍 ✅ 🙏
# Oitava verificação (AUT7-PREV-RECEBIDO-INSUFICIENTE, resíduo): entrega relatada por local ou terceiro ("Já tá aí na portaria",
# "Deixei com o porteiro", "Seu vizinho recebeu") sem negação vai ao titular, nunca reabre a cobrança.
PREV_LOCAL_ENTREGA = re.compile(r"\b(?:ficou com|(?:esta|ta) com (?:voce|vc|o senhor|a senhora)|apto|apartamento|ja foi|ta ai|esta ai|ja ta ai|portaria|porteir[oa]|recepcao|zelador\w*|recebeu|receberam|deixamos|deixei|deixou|"
                                r"deixaram|pegou|pegaram|assinou|assinaram|entreguei|entregou)\b")
# Sétima verificação (AUT6-PREV-DUVIDA e M4, resíduo): emoticon ASCII de dúvida ou tristeza (":/", ":(", ":-/", "-_-", "T_T").
# Oitava verificação: também ":((", "min:/" (sem espaço), "._.", "-.-" e ";_;"; ":" depois de dígito é horário ("10:30").
PREV_EMOTICON_DUVIDA = re.compile(r"(?<![\d:])(?:[:;=]['\-]?(?:[/\\(\[|]+|[sS](?![a-zA-Z]))|-_-|-\.-|\._\.|;[_-];|[tT]_[tT](?![a-zA-Z])|u_u|>[:;]\()"
                                  # oitava verificação (resíduo): emoticon triste invertido ("):"), fora de parêntese de texto ("(10h):");
                                  # o alegre invertido "(:" fica de fora, como ":)"
                                  r"|(?<![\w(])\)+['\-]?[:;](?!\d)"
                                  # nona verificação (EC-V12-4): frustração ou constrangimento
                                  r"|>[_.]<|=_=|<_<|>_>|~_~|\^\^'")


def _simbolo_de_duvida(texto):
    """Sexta verificação (AUT6-PREV-DUVIDA): qualquer interrogação (? ？ ¿ ‽ ⁉ ❓ ❔) e qualquer emoji ou símbolo fora de uma lista curta
    de positivos deixa a previsão ambígua (lista de permissões; antes era lista de oito emojis)."""
    for ch in str(texto):
        if ch in "?\uff1f\u00bf\u203d\u2049\u2753\u2754":
            return True
        o = ord(ch)
        if ch in _PREV_SIMBOLO_OK or 0x1F3FB <= o <= 0x1F3FF or ch in "\u200d\ufe0f\ufe0e":
            continue
        if unicodedata.category(ch) in ("So", "Sk", "Sm"):
            return True
    return False


# Sexta verificação (AUT6-PREV-DUVIDA): "pode chegar", "deve chegar" e o condicional ("chegaria") são hesitação.
PREV_HESITA_VERBO = re.compile(r"\b(?:pode (?:ser que|chegar|sair|entregar|demorar|atrasar)|poderia|podia|deve (?:chegar|sair|entregar|ficar)|deveria|"
                               r"devia|chegaria|chegariam|sairia|sairiam|entregaria|entregariam|ficaria|estaria|seria|daria|levaria|demoraria)\b")


def avaliar_previsao(texto):
    t = norm(texto)
    if not t:
        return "insuficiente"
    if "?" in str(texto) or PREV_EMOJI_DUVIDA.search(str(texto)):
        return "ambigua"
    # Símbolo ou emoji fora da lista de positivos só pesa quando a mensagem traz horário, status ou contexto de entrega (é aí que a
    # previsão poderia ser lida como suficiente); "Bom dia ☀️" continua sendo só cumprimento.
    if (_simbolo_de_duvida(texto) or PREV_EMOTICON_DUVIDA.search(str(texto))) and (PREV_TEMPO.search(t) or PREV_STATUS.search(t)
                                                                                  or PREV_CONTEXTO.search(t)):
        return "ambigua"
    oracoes = [o.strip() for o in re.split(r"[.,;!\n]+|\b(?:mas|porem|contudo|entretanto)\b", t) if o.strip()]
    # Quinta e sexta verificações (AUT6-PREV-ENTREGUE-NEGACAO): entrega anunciada em QUALQUER oração sem negação vai ao titular,
    # com ou sem horário, haja negação em outra oração ou não.
    # Sétima verificação (AUT7-ENTREGA-NEGADA-MESMA-ORACAO): a negação de uma expressão de cortesia ("entregamos sem problema",
    # "foi entregue, de nada") não nega a entrega.
    # Oitava verificação (resíduo): a negação só nega a entrega quando vem ANTES dela ("ainda não chegou"); depois ("entregue sem
    # avaria", "entregamos ontem, não lembra") é outra coisa e a mensagem vai ao titular.
    if any(_afirma_sem_negacao_antes(PREV_ENTREGA_FEITA, o) for o in oracoes) or _afirma_sem_negacao_antes(PREV_ENTREGA_FEITA, t):
        return "ambigua"
    # Sexta verificação (AUT6-PREV-DIA-NUMERICO): número que não é o próprio horário ("dia 20", "pedido 205", "10h30") e hesitação
    # verbal deixam a previsão ambígua.
    # Dois horários diferentes ("em 30 min ou 3 horas", "no máximo 3 horas") são faixa, não previsão.
    sem_id = re.sub(r"\b(?:pedidos?|nota|numero|n)\s*#?\d{1,7}\b|#\d{1,7}\b", " ", t)   # identificador do pedido ("pedido 11937") não é data
    if re.search(r"\d", PREV_TEMPO.sub(" ", sem_id)) or PREV_HESITA_VERBO.search(t) or len({" ".join(x.group(0).split()) for x in PREV_TEMPO.finditer(t)}) > 1:
        # Sétima verificação (AUT7-PREV-RECEBIDO-INSUFICIENTE): a saída antecipada não pode transformar em "insuficiente" (que reabre
        # a cobrança) o que antes ia ao titular: recebimento ou entrega anunciada ("Recebido pelo porteiro, apto 101", "Foi entregue
        # ao motoboy, rota 3") e contexto de entrega sem negação ("Já tá aqui na portaria do bloco 3") ficam ambíguos.
        if (PREV_TEMPO.search(t) or PREV_STATUS.search(t) or avaliar_entrega_anunciada(texto) == "suficiente"
                or any(_afirma_sem_negacao_antes(rx, o) for rx in (RECEBIDO, PREV_CONTEXTO, PREV_LOCAL_ENTREGA) for o in oracoes)):
            return "ambigua"
        return "insuficiente"
    # Contexto de entrega em outra oração afirmativa da mesma mensagem vale para um horário solto ("Já está saindo, 20 minutinhos").
    ctx_msg = any(PREV_CONTEXTO.search(PREV_TEMPO.sub(" ", o)) and not PREV_NEGA.search(o) for o in oracoes)
    pos = amb = neg_tempo = neg_outra = outra = neg_status = pos_status = False
    for o in oracoes:
        tempo, status, nega = PREV_TEMPO.search(o), PREV_STATUS.search(o), PREV_NEGA.search(o)
        if nega and tempo:
            neg_tempo = True
            continue
        if nega:
            # Status negado ("não saiu") não é previsão e não anula outra oração com horário; qualquer outra negação, sim.
            if not set(re.findall(r"[a-z0-9]+", o)) <= (_SO_STATUS | GENERICAS):
                neg_outra = True
            else:
                neg_status = True
            continue
        if not tempo and not status and not set(re.findall(r"[a-z]+", o)) <= (_PREV_NEUTRAS | GENERICAS):
            outra = True   # oração não reconhecida (terceira verificação)
            continue
        if PREV_HESITA.search(o) and (tempo or status):
            amb = True
            continue
        if (tempo or status) and not set(re.findall(r"[a-z]+", re.sub(r"\bpor volta d(?:e|a|as|o|os)\b", " ", PREV_TEMPO.sub(" ", o)))) <= (_PREV_ORACAO_OK - _PREV_ORACAO_SEM):
            amb = True   # quarta verificação: palavra fora da lista dentro da oração da previsão = ambígua (nem encerra nem reabre)
            continue
        if status and re.search(r"\bnota\b", o):
            amb = True   # "a nota saiu" é nota emitida, não saída do pedido
            continue
        if status:
            pos = pos_status = True
        elif tempo:
            resto = PREV_TEMPO.sub(" ", o).strip()
            if PREV_NAO_ETA.search(o):
                amb = True  # horário de funcionamento, promoção ou reserva não é previsão de entrega
            elif PREV_CONTEXTO.search(resto) or PREV_SO_TEMPO.match(" ".join(resto.split()) + " " if resto else "") or ctx_msg:
                pos = True
            else:
                amb = True
    # Quinta verificação: outro dia ("Sai em 20 min. Amanhã") ou prazo aberto ("ou mais", "no mínimo") deixa a previsão ambígua.
    if pos and (PREV_HESITA.search(t) or PREV_SEM_PREVISAO.search(t) or PREV_PROMESSA.search(t) or neg_outra or outra
                or (neg_status and pos_status) or PREV_OUTRO_DIA.search(t)):
        amb = True
    if pos and not amb and not neg_tempo:
        return "suficiente"
    if pos or amb:
        return "ambigua"
    # "Já foi entregue" não é previsão, mas também não pode reabrir a cobrança: vai ao titular.
    if avaliar_entrega_anunciada(texto) == "suficiente":
        return "ambigua"
    if any(_afirma_sem_negacao_antes(rx, o) for rx in (PREV_LOCAL_ENTREGA, PREV_ENTREGA_FEITA) for o in oracoes):
        return "ambigua"
    return "insuficiente"


# Quinta verificação (EVIDENCIA_CICLO-R6-4): depois de uma previsão suficiente, só desfaz o que contradiz o CRITÉRIO (negação,
# atraso ou problema ligado à entrega, ao horário ou à falta de previsão); cortesia ("de nada, sem problema", "não esquece de
# avaliar") não desfaz. Resposta ambígua continua desfazendo (direção restritiva).
# Sexta verificação (EC-R7-1): a regra da quinta rodada exigia palavra de assunto junto da negação e deixou de desfazer "Não vai dar
# hoje, desculpa" e "Não, só amanhã" (regressão permissiva). Agora é lista de permissões: tiradas as expressões de cortesia
# reconhecidas, a resposta posterior só NÃO contradiz se todas as palavras que sobram forem de cortesia ou cumprimento. Qualquer
# outra palavra ("amanhã", "não rolou", "o motoqueiro faltou") desfaz (direção restritiva). Mesma regra na cobrança e na conclusão.
_CORTESIA = re.compile(r"\b(?:sem|nenhum|de boa)\s+problemas?\b|\bproblemas?\s+nenhum\b|\bde nada\b|\bnao (?:tem|ha) de que\b|"
                       r"\bnao (?:esquec|deix)\w*\s+de\s+(?:avaliar|seguir|indicar|voltar|pedir|comprar)\b|\bnao,?\s+obrigad[oa]\b|"
                       r"\bdesculp\w*\s+(?:a|pela)\s+demora\b|\bqualquer\s+(?:coisa|problema|duvida)\s*,?\s*(?:e|eh)\s+so\s+(?:chamar|falar|avisar)\b|"
                       r"\bbom apetite\b|\bvolte sempre\b|\b(?:agradec\w*|obrigad[oa])\s+(?:a|pela)\s+preferencia\b|"
                       r"\b(?:estamos|estou|fico|ficamos|sempre)\s+a\s+disposicao\b|\ba\s+disposicao\b|"
                       r"\b(?:bom dia|boa tarde|boa noite|tudo (?:bem|bom|certo|joia|ok|otimo))\b")
_CORTESIA_PALAVRAS = {"obrigado", "obrigada", "brigado", "brigada", "obg", "valeu", "vlw", "ok", "okay", "blz", "beleza", "certo", "perfeito",
                      "combinado", "anotado", "sim", "pode", "deixar", "isis", "tudo", "bem", "joia", "querido", "querida", "moca", "moco",
                      "imagina", "disponha", "abraco", "abracos", "abs", "tmj", "kkk", "kkkk", "rs",
                      "oi", "ola", "opa", "show", "top", "otimo", "otima", "grato", "grata", "agradeco", "agradecemos", "senhor", "senhora",
                      "amigo", "amiga", "e"}
# Sétima verificação (EC-R8-1): "dia", "tarde", "noite", "bom", "boa" e "tudo" só valem dentro do cumprimento ("bom dia", "tudo bem",
# tirados por _CORTESIA); "a", "o" e "nos" saíram da lista ("Ok, à tarde" e "Sim, é à noite" contradizem). Emoji ou símbolo fora de
# uma lista curta de positivos também contradiz ("Ok 😞", "❌", "👎").
_CORTESIA_SIMBOLOS = {"\U0001F44D", "\u2705", "\U0001F64F", "\U0001F60A", "\U0001F642", "\U0001F600", "\U0001F601", "\U0001F603",
                      "\U0001F604", "\u263A", "\U0001F44C", "\U0001F91D", "\u2764", "\U0001F970", "\U0001F60D", "\U0001F917", "\U0001F44F",
                      "\U0001F4AA", "\U0001F609",
                      # oitava verificação (EC-R9-2): positivos e neutros frequentes no WhatsApp
                      # (nona verificação, EC-V12-4: 😅 😂 🤣 😆 🛵 📦 saíram; costumam significar "ainda não, desculpa" ou falar da entrega)
                      "\u2714", "\u2611", "\U0001F197", "\U0001F64C", "\U0001F618", "\U0001F919",
                      "\u2665", "\U0001F499", "\U0001F49A", "\U0001F49B", "\U0001F9E1", "\U0001F49C", "\U0001F90D", "\U0001F5A4", "\U0001F60E",
                      "\U0001F973", "\U0001F389", "\u2728", "\U0001F339", "\U0001F355", "\U0001F607"}
# Nona verificação (EC12-CONTRADIZ-ASCII): só os emoticons ASCII alegres deixam de pesar; os demais símbolos ASCII ("^^'", ">_<", "~_~",
# "=_=", "|:") continuam contradizendo.
_EMOTICON_ALEGRE = re.compile(r"[:;=]['\-]?[)D\]pP]+(?![\w)])|\(['\-]?[:;=](?![\w(])|\^_?\^(?!['\w])|<3|\bx[dD]\b")


def _simbolo_que_contradiz(txt):
    for ch in _EMOTICON_ALEGRE.sub(" ", str(txt)):
        o = ord(ch)
        if ch in _CORTESIA_SIMBOLOS or 0x1F3FB <= o <= 0x1F3FF or ch in "\u200d\ufe0f\ufe0e":
            continue
        if unicodedata.category(ch) in ("So", "Sk", "Sm"):
            return True
    return bool(PREV_EMOTICON_DUVIDA.search(str(txt)))


# Oitava verificação (AUT7-ENTREGA-NEGADA-MESMA-ORACAO, resíduo): na entrega anunciada, "sem nenhum problema", "sem atraso" e "não se
# preocupe" também não negam a entrega. Lista só de avaliar_previsao (leva ao titular); a regra de contradição não muda.
_CORTESIA_ENTREGA = re.compile(r"\bsem\s+(?:nenhum|qualquer)\s+problemas?\b|\bsem\s+atrasos?\b|\bnao se preocupe\b|\bnao precisa se preocupar\b")


def _sem_cortesia(o):
    return _CORTESIA.sub(" ", _CORTESIA_ENTREGA.sub(" ", o))


def _afirma_sem_negacao_antes(rx, o):
    """Algum trecho de rx na oração sem negação ANTES dele na mesma oração (oitava verificação). Só usado onde o resultado é
    "ambígua" (vai ao titular), nunca "suficiente": a mudança só desloca "insuficiente" para "ambígua" (direção restritiva)."""
    return any(not PREV_NEGA.search(_sem_cortesia(o[:m_.start()])) for m_ in rx.finditer(o))


def _contradiz_criterio(txt):
    t = _CORTESIA.sub(" ", norm(txt))
    return _simbolo_que_contradiz(txt) or not all(w in _CORTESIA_PALAVRAS for w in re.findall(r"[a-z0-9]+", t))


def avaliar_entrega_anunciada(texto):
    """Destinatário afirma que entregou (sem negação nem pergunta). Resposta suficiente, nunca objetivo realizado: o
    recebimento físico só o titular confirma."""
    t = norm(texto)
    if not t or "?" in str(texto):
        return "ambigua" if t else "insuficiente"
    if RECEBIDO.search(t) or re.search(r"\b(?:entregamos|foi entregue|ja entreg\w*|deixamos ai|deixei ai)\b", t):
        return "insuficiente" if PREV_NEGA.search(t) else "suficiente"
    return "insuficiente"


# Catálogo FECHADO de critérios que concluem sem o titular (devolução GPT, AE-05). Fora dele, conclusão só pelo titular.
# "resposta": avalia a resposta do destinatário (resposta suficiente). "objetivo": que evidência realiza o objetivo.
CRITERIOS_CONCLUSAO = {
    "previsao_informada": {"tipos": ("verified_response",), "resposta": avaliar_previsao, "objetivo": "resposta_destinatario"},
    "recebimento_confirmado_pelo_titular": {"tipos": ("delivery_receipt",), "resposta": avaliar_entrega_anunciada, "objetivo": "recebimento_fisico"},
}


def _chave_criterio(m):
    c = (m or {}).get("criterio_conclusao") or {}
    return c.get("chave") or ("recebimento_confirmado_pelo_titular" if c.get("tipo") == "delivery_receipt" else None)


def _criterio_suficiente(criterio, texto):
    return criterio == "previsao" and avaliar_previsao(texto) == "suficiente"


def reconciliar_tentativa(attempt_id, *, criterio=None):
    """Resultado de UMA tentativa. Objetivo concluído nunca sai daqui: só PRA verify com evidência real."""
    try:
        with _ro(R1_LEDGER) as c:
            a = c.execute("select id,task_id,dest,ids,state,created from attempts where id=?", (str(attempt_id),)).fetchone()
            try:
                ne = c.execute("select motivo,codigo from attempt_nao_envio where attempt_id=?", (str(attempt_id),)).fetchone()
            except sqlite3.Error:
                ne = None
    except Exception as e:
        return {"resultado": "INCERTO", "motivo": "ledger_indisponivel", "erro": type(e).__name__}
    if not a:
        return {"resultado": "INCERTO", "motivo": "tentativa_inexistente"}
    ids, state = json.loads(a[3]), a[4]
    if state == "NAO_ENVIADO":
        mot = (ne or ("NAO_CLASSIFICADO", None))[0]
        res = {"RECUSADO_PRE_TRANSPORTE": "NAO_ENVIADO_COMPROVADO", "RETIDO": "RETIDO", "DUPLICADO": "DUPLICADO_DESCARTADO"}.get(mot, "INCERTO")
        return {"resultado": res, "motivo": mot, "codigo": (ne or (None, None))[1], "reenvio_automatico": False}
    if state.startswith("PENDENTE_") or state.startswith("DIVERGENCIA_") or not ids:
        return {"resultado": "INCERTO", "estado_r1": state, "reenvio_automatico": False}
    out = {"resultado": "ENVIADO", "estado_r1": state, "ids": ids, "reenvio_automatico": False}
    if state in ("INTEGRO_ENTREGUE", "INTEGRO_CONVERSA_PROPRIA"):
        out["resultado"] = "ENTREGUE"
        try:
            with _ro(RECIBOS) as c:
                q = ",".join("?" * len(ids))
                st = c.execute(f"select max(status) from receipt_events where message_id in ({q})", ids).fetchone()[0]
            if st and int(st) >= 4:
                out["resultado"] = "LIDO"
        except Exception:
            pass
    ini = int(a[5] * 1000)
    rr = _respostas(a[2], ini, ini + 7 * 86400 * 1000)
    if rr is None:
        out["respostas_verificaveis"] = False
    resp = [t for _ts, t in (rr or [])]
    if resp:
        out["resultado"] = "RESPOSTA_SUFICIENTE" if criterio and any(_criterio_suficiente(criterio, x) for x in resp) else "RESPONDIDO"
        if criterio == "previsao" and out["resultado"] == "RESPONDIDO":
            out["avaliacao"] = "ambigua" if any(avaliar_previsao(x) == "ambigua" for x in resp) else "insuficiente"
    return out


# ----------------------------------------------------------------------------------------------- Attention Center
def _execucao_pra_recente(p, agora):
    """O PRA (timer de 1 min, intervalo por prioridade de 2 a 30 min) grava last_check ao avaliar o plano. Sem isso o plano é só
    registro: não prova que alguém está executando."""
    lc = dt(p.get("last_check"))
    return bool(lc) and agora - timedelta(minutes=PRA_EXECUCAO_MAX_MIN) <= lc <= agora + timedelta(minutes=5)


def _proxima_acao_material(p, agora):
    """O que prova que algo VAI acontecer neste plano (texto de "próxima ação" não prova): executor externo identificado com
    prazo, retorno agendado (report waiting com next_at futuro dentro do prazo), tentativa em curso na fila oficial ou etapa
    ainda não despachada que o próprio PRA vai despachar na próxima cadência. Devolve o tipo ou None."""
    if p.get("state") == "external":
        return "executor_externo" if p.get("external_owner") else None
    if p.get("state") != "active":
        return None
    dl = dt(p.get("deadline"))
    for r in reversed(p.get("reports") or []):
        na = dt(r.get("next_at"))
        if r.get("disposition") == "waiting" and na and agora < na and (not dl or na <= dl):
            return "retorno_agendado"
        break
    at = (p.get("attempts") or [])[-1:]
    if at and not at[0].get("local") and at[0].get("status") in ("accepted", "queued", "running"):
        return "tentativa_em_curso"
    if at and at[0].get("status") in ("prepared", "uncertain"):
        return None
    n = len(p.get("attempts") or [])
    if n < 4:
        # Revisão da rodada 3 (EC-07): etapa pendente só prova execução se o PRA pode despachá-la antes do prazo (janela do PRA e,
        # no modo ativo, a da missão; a etapa 1 e o escopo de leitura o PRA despacha fora da janela). Revisão de autorização não prova.
        if p.get("last_result") == "authorization_review" or bloqueio_pra(p, agora):
            return None
        # Segunda verificação (EVIDENCIA_CICLO-2): com entrega em andamento, a janela precisa abrir ANTES do fim do andamento
        # (depois dele bloqueio_pra barra a etapa); prazo longo do plano não basta.
        lim = dl
        fim_and = _fim_do_andamento(p, p.get("missao")) if p.get("missao") and modo() != "off" else None
        if fim_and:
            lim = min(lim, fim_and) if lim else fim_and
        if n != 1 and p.get("scope") != "read_only" and not _pra_abre_antes(p, agora, lim):
            return None
        return "etapa_pendente:%d" % n
    return None


def _pra_abre_antes(p, agora, limite):
    """Há momento dentro da janela do PRA (e da missão, no modo ativo) entre agora e o limite (prazo do plano; sem prazo, 8 dias)."""
    m = p.get("missao") if modo() == "ativo" else None
    fim = min(limite or agora + timedelta(days=8), agora + timedelta(days=8))
    t = agora
    while t < fim:
        if janela_permitida(m, t, "pra"):
            return True
        t = (t + timedelta(minutes=15)).replace(second=0, microsecond=0)
    return False


def evidencia_operacional(tarefa):
    """Prova de executor responsável ou admissão (devolução GPT, AE-04). Plano não é execução: exige fila viva recente, ou plano
    PRA vigente (estado ativo/externo e prazo futuro), avaliado pelo próprio PRA nos últimos minutos, com executor responsável e
    próxima ação MATERIAL (_proxima_acao_material). Missão no plano GOVERNA o plano: revogada, expirada, sem ordem autenticada,
    com executor que não é o PRA ou revisão vencida = sem prova por esse plano. Sem prova o Attention NÃO rebaixa a demanda."""
    try:
        tid = int(str(tarefa).lstrip("t"))
    except (TypeError, ValueError):
        return {"ok": False, "motivo": "sem_tarefa"}
    fila = _fila_viva(tid)
    if fila is None:
        return {"ok": False, "motivo": "fila_indisponivel"}
    if fila:
        return {"ok": True, "tipo": "fila_admitida", "ref": "queue:%d" % fila[0]["id"]}
    d = _ler_pra()
    if d is None:
        return {"ok": False, "motivo": "pra_indisponivel"}
    agora = agora_tz()
    faltas = []
    for p in d.get("plans", {}).values():
        if p.get("task_id") != tid:
            continue
        pid = str(p.get("id"))[:24]
        if p.get("state") not in ("active", "external"):
            faltas.append("plano_inativo:" + pid)
            continue
        dl = dt(p.get("deadline"))
        if not dl or dl <= agora:
            faltas.append("plano_com_prazo_vencido:" + pid)
            continue
        if not _execucao_pra_recente(p, agora):
            faltas.append("plano_sem_execucao_recente:" + pid)
            continue
        acao = _proxima_acao_material(p, agora)
        m = p.get("missao")
        if m:
            if not _vigente(p, agora):
                faltas.append("missao_nao_vigente:" + pid)
                continue
            if (m.get("origem") or {}).get("classe") != "TITULAR_VERIFICADO":
                faltas.append("missao_sem_ordem_autenticada:" + pid)
                continue
            if m.get("executor_atual") != "isis-pra":
                faltas.append("executor_sem_prova_de_execucao:" + str(m.get("executor_atual"))[:20])
                continue
            pr = dt(m.get("proxima_revisao"))
            if not pr or pr < agora - timedelta(minutes=5):
                faltas.append("revisao_vencida:" + pid)
                continue
            if not acao:
                faltas.append("sem_proxima_acao_material:" + pid)
                continue
            return {"ok": True, "tipo": "missao_com_executor", "ref": "missao:" + m["id"], "executor": m["executor_atual"], "proxima_acao": acao}
        if p.get("state") == "active" and p.get("scope") == "existing_authorization" and str(p.get("allowed") or "").strip() and acao:
            return {"ok": True, "tipo": "plano_pra_ativo", "ref": "pra:" + p["id"], "proxima_acao": acao}
        faltas.append("plano_sem_autorizacao_ou_acao_material:" + pid)
    return {"ok": False, "motivo": "sem_executor_responsavel_comprovado", "faltas": faltas[:6]}


# ----------------------------------------------------------------------------------------- dono único do acompanhamento
def reivindicar_acompanhamento(tarefa, origem, *, agora=None):
    """Um mecanismo por vez cobra a mesma tarefa. Missão com executor define o dono; sem missão, concessão com prazo (24 h,
    renovada por quem cobra). off: não grava. observar: grava e registra conflito sem bloquear. ativo: bloqueia (ADIAR)."""
    m = modo()
    if m == "off" or not tarefa:
        return {"ok": True, "modo": m}
    agora = agora or agora_tz()
    mec = MECANISMOS.get(str(origem or ""), str(origem or "desconhecido")[:40])
    _p, mis = missao_da_tarefa(tarefa)
    # Só missão de ordem autenticada do titular define o dono; missão de rótulo declarado ou do agente não silencia os outros.
    if mis and (mis.get("origem") or {}).get("classe") != "TITULAR_VERIFICADO":
        mis = None
    dono = None
    executor_da_missao = bool(mis and mis.get("executor_atual") == mec)
    if mis and mis.get("executor_atual") and mis["executor_atual"] != mec:
        dono = mis["executor_atual"]
    ts = agora.timestamp()
    with _db() as c:
        c.execute("begin immediate")
        if executor_da_missao:
            # O executor da missão vigente é o dono: assume a concessão de prazo mesmo que outro mecanismo a tenha (sem impasse).
            c.execute("insert into acompanhamento values(?,?,?,?) on conflict(tarefa) do update set dono=excluded.dono,desde=case when acompanhamento.dono=excluded.dono "
                      "then acompanhamento.desde else excluded.desde end,expira=excluded.expira", (int(tarefa), mec, ts, ts + LEASE_H * 3600))
        elif not dono:
            r = c.execute("select dono,expira from acompanhamento where tarefa=?", (int(tarefa),)).fetchone()
            if r and r[0] != mec and r[1] > ts:
                dono = r[0]
            else:
                c.execute("insert into acompanhamento values(?,?,?,?) on conflict(tarefa) do update set dono=excluded.dono,desde=case when acompanhamento.dono=excluded.dono "
                          "then acompanhamento.desde else excluded.desde end,expira=excluded.expira", (int(tarefa), mec, ts, ts + LEASE_H * 3600))
        if dono:
            c.execute("insert into conflitos(em,tarefa,dono,pretendente,modo) values(?,?,?,?,?)", (ts, int(tarefa), dono, mec, m))
    if dono:
        _audit("acompanhamento_conflito", {"tarefa": tarefa, "dono": dono, "pretendente": mec, "bloqueou": m == "ativo"})
        return {"ok": m != "ativo", "dono": dono, "pretendente": mec, "modo": m}
    return {"ok": True, "dono": mec, "modo": m}


def _missao_para_conclusao(tarefa, d=None):
    """Missão vigente da tarefa ou, depois que o ciclo AE marcou o plano como verificado (o PRA para de agir nele), a missão
    desse plano, desde que não revogada nem expirada. O estado do plano não conclui nada: a evidência é relida mesmo assim."""
    p, mis = missao_da_tarefa(tarefa, d)
    if mis:
        return p, mis
    d = d or _ler_pra()
    agora = agora_tz()
    # Quinta verificação (EVIDENCIA_CICLO-R6-2): a linha de conclusão anunciada serve só para o ciclo LER contradições do próprio
    # plano (avaliar_conclusao com plano=); nunca para concluir de novo nem para a conferência da delegação.
    cands = [q for q in (d or {}).get("plans", {}).values() if q.get("task_id") == int(tarefa) and q.get("missao")
             and q.get("state") == "verified" and q.get("ae_verificado")
             and not (q["missao"].get("revogacao") or {}).get("revogada")
             and dt(q["missao"].get("expira_em")) and dt(q["missao"]["expira_em"]) > agora]
    if not cands:
        return None, None
    p = max(cands, key=lambda x: x["missao"].get("criada_em", ""))
    return p, p["missao"]


def avaliar_conclusao(tarefa, d=None, estrito=False, plano=None, vigencia=True):
    """Estágio do resultado (devolução GPT, AE-05): sem_resposta < resposta_recebida < resposta_suficiente < objetivo_realizado.
    Só um critério do catálogo fechado chega a objetivo_realizado sem o titular. Cada evidência é relida na fonte (coletor ou
    conversa própria) e conferida pelo hash gravado: o estado do plano sozinho não prova nada. estrito=True (ciclo): falha de
    leitura do coletor levanta ValueError("coletor indisponivel") em vez de contar como evidência ausente (EVIDENCIA_CICLO-8b)."""
    if not tarefa:
        return {"estagio": "sem_resposta", "motivo": "sem_tarefa"}
    if plano is not None:
        # Ciclo: a missão do próprio plano (qualquer estado), se não revogada nem expirada (quinta verificação, EVIDENCIA_CICLO-R6-2).
        # Sétima verificação (EC-R8-2): vigencia=False só serve para DESFAZER (avaliação pendente de missão que venceu ou foi revogada
        # antes do tick); quem chama nunca verifica nem fecha com esse resultado.
        mis = plano.get("missao")
        if vigencia and mis and ((mis.get("revogacao") or {}).get("revogada") or not dt(mis.get("expira_em")) or dt(mis["expira_em"]) <= agora_tz()):
            mis = None
    else:
        _p, mis = _missao_para_conclusao(tarefa, d)
    if not mis:
        return {"estagio": "sem_resposta", "motivo": "sem_missao_vigente"}
    if (mis.get("origem") or {}).get("classe") != "TITULAR_VERIFICADO":
        return {"estagio": "sem_resposta", "motivo": "missao_sem_ordem_autenticada"}
    chave = _chave_criterio(mis)
    crit = CRITERIOS_CONCLUSAO.get(chave)
    evs = mis.get("evidencias") or []
    respostas = []
    for e in evs:
        if e.get("tipo") == "recebimento_fisico" or not e.get("verificada"):
            continue
        rv = _resposta_verificada(mis, e.get("ref"), levantar=estrito)
        if rv and sha(rv[1]) == e.get("texto_sha"):
            respostas.append((int(rv[0]), e["ref"], rv[1]))
    respostas.sort()
    estagio = "resposta_recebida" if respostas else "sem_resposta"
    if not crit:
        return {"estagio": estagio, "motivo": "criterio_sem_avaliador_homologado", "chave": chave}
    avals = [crit["resposta"](txt) for _ts, _r, txt in respostas]
    suficientes = [respostas[i][1] for i, a in enumerate(avals) if a == "suficiente"]
    if suficientes:
        estagio = "resposta_suficiente"
    if crit["objetivo"] == "resposta_destinatario":
        # Revisão da rodada 3 (EC-01): vale a última resposta suficiente que nenhuma resposta posterior contradiz ou deixa ambígua.
        ult = max((i for i, a in enumerate(avals) if a == "suficiente"), default=None)
        depois = respostas[ult + 1:] if ult is not None else []
        if ult is not None and not any(avals[ult + 1 + j] == "ambigua" or _contradiz_criterio(txt) for j, (_ts, _r, txt) in enumerate(depois)):
            return {"estagio": "objetivo_realizado", "chave": chave, "ref": respostas[ult][1]}
        return {"estagio": estagio, "motivo": "resposta_nao_atende_ao_criterio" if respostas else "sem_resposta_verificada", "chave": chave}
    for e in evs:
        if e.get("tipo") != "recebimento_fisico" or not e.get("verificada"):
            continue
        v = verificar_origem_titular(str(e.get("ref", "")).removeprefix("wa:"))
        if estrito and not v.get("ok") and v.get("motivo") in ("coletor_indisponivel", "conversa_propria_desconhecida"):
            raise ValueError("coletor indisponivel")   # terceira verificação (EC-8): conversa própria ilegível também não desfaz
        texto_c = (v.get("texto_integral") or v.get("texto", "")) if v.get("ok") else ""
        t = norm(texto_c)
        if v.get("ok") and v.get("texto_sha") == e.get("texto_sha") and RECEBIDO.search(t) and not NEGACAO.search(t) and "?" not in texto_c \
                and _recebimento_limpo(t, mis):
            return {"estagio": "objetivo_realizado", "chave": chave, "ref": e["ref"]}
    return {"estagio": estagio, "motivo": "sem_confirmacao_do_titular", "chave": chave}


def _recebimento_limpo(t, m):
    """Quinta verificação (AUT5-N4-RECEBIDO-COM-QUEIXA): confirmação de recebimento só com palavras de recebimento, cumprimento,
    assunto, nome do destinatário, palavras do objetivo ou #tarefa ("chegou fria, reclama com ele" não confirma)."""
    nomes = {w for n in _nomes_destinatarios(m or {}) for w in re.findall(r"[a-z0-9]{2,}", norm(n))}
    obj = (_palavras((m or {}).get("objetivo", "")) | set(re.findall(r"[a-z]{3,}", norm((m or {}).get("objetivo", ""))))) - _ASSUNTO_INFO - {"nota", "fiscal"}
    # Sexta verificação (AUT6-RECEB-INFO e AUT6-ACK-DATA): sem palavra de informação, sem data, período ou número solto.
    return _so_vocab(_PERIODO_CUMPRIMENTO.sub(" ", t), (_RECEB_TITULAR - {"dia", "tarde", "noite"}) | nomes | obj)


def conclusao_permitida(tarefa):
    """Fecha tarefa por relato de terceiro só com objetivo realizado segundo um critério do catálogo fechado (avaliar_conclusao).
    Resposta recebida ou resposta suficiente não fecham. Sem isso a tarefa fica em acompanhamento."""
    return avaliar_conclusao(tarefa).get("estagio") == "objetivo_realizado"


# ------------------------------------------------------------------- AE-09: ciclo no tick do PRA (sem scheduler, sem fila nova)
CICLO_MAX_PLANOS = 25          # planos por tick em cada grupo (retorno e admissão), com rodízio: o que sobrar fica para o próximo
REVISAO_RENOVA_H = 2           # resposta verificada nova renova a próxima revisão por até 2 h (teto: REVISAO_MAX_H após o anexo)


def _rotas_da_tarefa(tid):
    """Rotas de WhatsApp vinculadas à tarefa no Control (task_context_refs). Só candidatas: cada uma ainda precisa de mensagem do
    próprio titular na conversa dela (vínculo) para entrar na missão. None = Control ilegível."""
    try:
        with _ro(TASK_DB) as c:
            rows = c.execute("select ref_value from task_context_refs where task_id=? and ref_type in ('whatsapp','whatsapp_contact') "
                             "order by id", (int(tid),)).fetchall()
    except Exception:
        return None
    out = []
    for (v,) in rows:
        dig = _digitos(v)
        if 10 <= len(dig) <= 15 and dig not in out:
            out.append(dig)
    return out


def _vinculo_do_titular(rota, desde_ms, ate_ms):
    """Mensagem mais recente que o próprio titular escreveu na conversa da rota, na janela. Devolve 'wa:<id>' ou None."""
    chats = chats_da_rota(rota)
    if not chats:
        return None
    try:
        q = ",".join("?" * len(chats))
        with _ro(COLETOR) as c:
            rows = c.execute(f"select message_id from messages where chat_jid in ({q}) and direction='outbound' and ts_ms>=? and ts_ms<=? "
                             "order by ts_ms desc limit 50", (*sorted(chats), int(desde_ms), int(ate_ms))).fetchall()
    except Exception:
        return None
    for (mid,) in rows:
        if mensagem_titular_na_conversa(mid, rota, desde_ms=desde_ms, ate_ms=ate_ms):
            return "wa:" + str(mid)
    return None


def _ordem_usada(ref):
    try:
        with _db() as c:
            return c.execute("select 1 from ordens_usadas where ref=?", (str(ref),)).fetchone() is not None
    except sqlite3.Error:
        return True


def _ordem_da_tarefa(texto, tid, titulo, objetivo):
    """Admissão automática exige mais que anexar_missao: além de delegar e tratar do assunto, a ordem cita a tarefa (#id) ou
    tem ao menos duas palavras específicas do título da tarefa. Nada de vínculo por uma palavra solta."""
    if _ordem_autoriza(texto, (titulo or "") + " " + (objetivo or ""), (), tid):
        return False
    return _cita_tarefa(texto, tid) or len(_especificas(texto) & _especificas(titulo or "")) >= 2


def _ordens_recentes(agora, ctx):
    """Mensagens enviadas na conversa própria nas últimas 24 h, lidas UMA vez por tick (ctx). None = não verificável."""
    if "titular" not in ctx:
        chats = titular_chats()
        agora_ms = int(agora.timestamp() * 1000)
        try:
            q = ",".join("?" * len(chats))
            with _ro(COLETOR) as c:
                # Revisão da rodada 3 (EC-12): as 500 MAIS RECENTES (desc) e depois em ordem cronológica; ordem nova nunca fica de fora.
                rows = c.execute(f"select ts_ms,message_id,coalesce(content,'') from messages where chat_jid in ({q}) and direction='outbound' "
                                 "and ts_ms>? and ts_ms<=? order by ts_ms desc limit 500",
                                 (*chats, agora_ms - ORIGEM_IDADE_MAX_H * 3600000, agora_ms + 60000)).fetchall() if chats else None
                ctx["titular"] = list(reversed(rows)) if rows is not None else None
        except Exception:
            ctx["titular"] = None
    return ctx["titular"]


def _ordem_candidata(p, agora, ctx=None):
    """(ordem verificada, motivo) da admissão automática de um plano sem missão. Ordem: mensagem autenticada do titular na conversa
    própria, de 24 h antes da criação do plano até agora, ainda não usada, que seja desta tarefa; exatamente UMA candidata (mais de
    uma = ambígua, o titular decide). Revisão da rodada 3 (EC-04): mensagem posterior do titular que cancela ou suspende o assunto
    bloqueia a admissão (antes ela só saía da lista e deixava a ordem anterior como candidata única)."""
    t = _tarefa(p["task_id"])
    if not t:
        return None, "tarefa_ilegivel"
    criado = dt(p.get("created_at")) or agora
    desde = int(criado.timestamp() * 1000) - ORIGEM_IDADE_MAX_H * 3600000
    if not titular_chats():
        return None, "conversa_propria_desconhecida"
    rows = _ordens_recentes(agora, ctx if ctx is not None else {})
    if rows is None:
        return None, "coletor_indisponivel"
    objetivo = "" if p.get("auto_intake") else p.get("objective", "")
    cands, vistos = [], set()
    for ts, mid, conteudo in rows:
        if int(ts) <= desde or mid in vistos or not _ordem_da_tarefa(conteudo, p["task_id"], t.get("title"), objetivo):
            continue
        vistos.add(mid)
        v = verificar_origem_titular(mid)
        if v.get("ok") and not _ordem_usada(v["ref"]) and _ordem_da_tarefa(v.get("texto_integral") or v["texto"], p["task_id"], t.get("title"), objetivo):
            cands.append(v)
    if not cands:
        return None, "sem_ordem_autenticada_da_tarefa"
    if len(cands) > 1:
        return None, "ordens_ambiguas:%d" % len(cands)
    v = cands[0]
    # Sexta rodada: sem missão ainda não há origem; qualquer mensagem posterior do titular sobre o assunto que não seja cumprimento,
    # pergunta ou relato de status (inclusive outra ordem do mesmo assunto) bloqueia a admissão (direção restritiva).
    post = _decisao_posterior_do_titular(p, {"objetivo": str(t.get("title") or "") + " " + str(objetivo or ""), "destinatarios": []}, int(v["ts_ms"]))
    if not post.get("ok"):
        return None, "decisao_do_titular_nao_verificavel"
    if post.get("posterior"):
        return None, "revogada_ou_suspensa_pelo_titular:" + str(post.get("ref"))[:40]
    return v, None


def _universo_de_tarefas(d, P, ctx):
    """{tarefa: (título, objetivo)} das tarefas abertas no Control e das tarefas com plano PRA ativo ou verificado. Lido uma vez
    por tick. None = Control ilegível (a ordem fica ambígua: ninguém a usa)."""
    if "universo" in ctx:
        return ctx["universo"]
    out = {}
    try:
        with _ro(TASK_DB) as c:
            for tid, titulo in c.execute("select id,coalesce(title,'') from tasks where coalesce(status,'') not in "
                                         "('concluida','concluido','cancelada','cancelado','arquivada') and hidden_at is null and completed_at is null"):
                out[int(tid)] = (titulo, "")
    except Exception:
        ctx["universo"] = None
        return None
    for q in (d.get("plans") or {}).values():
        if q.get("state") in P.ACTIVE or q.get("state") == "verified":
            tid = q.get("task_id")
            if tid is None:
                continue
            tit = out.get(int(tid), ("", ""))[0] or (_tarefa(tid) or {}).get("title") or ""
            obj = "" if q.get("auto_intake") else q.get("objective", "")
            out[int(tid)] = (tit, (out.get(int(tid), ("", ""))[1] + " " + obj).strip())
    ctx["universo"] = out
    return out


def _admissao_candidata(d, p, agora, ctx=None, v=None):
    """(origem, destinatarios, motivo). Destinatário: rota vinculada à tarefa no Control com mensagem do próprio titular."""
    agora_ms = int(agora.timestamp() * 1000)
    if v is None:
        v, motivo = _ordem_candidata(p, agora, ctx)
        if not v:
            return None, None, motivo
    rotas = _rotas_da_tarefa(p["task_id"])
    if rotas is None:
        return None, None, "control_ilegivel"
    dest = []
    for r in rotas:
        # Sexta verificação (AUT6-VINCULO-POSTERIOR): o vínculo é o pedido; mensagem muito depois da ordem não serve de vínculo.
        vinc = _vinculo_do_titular(r, int(v["ts_ms"]) - VINCULO_JANELA_H * 3600000, min(agora_ms + 60000, int(v["ts_ms"]) + FASE_PEDIDO_MIN * 60000))
        if vinc:
            dest.append({"rota": r, "vinculo": vinc})
    return {"tipo": "whatsapp_titular", "ref": v["ref"]}, dest, None


_OBS_ARQ = BASE / "ciclo_observado.json"


def _observado_novo(chave, valor):
    """Evita repetir no audit, a cada minuto, a mesma observação (modo observar ou recusa repetida). Arquivo próprio da AE (0600)."""
    try:
        atual = json.loads(_OBS_ARQ.read_text()) if _OBS_ARQ.exists() else {}
    except Exception:
        atual = {}
    v = sha(json.dumps(valor, sort_keys=True, ensure_ascii=False, default=str))[:16]
    if atual.get(chave) == v:
        return False
    atual[chave] = v
    try:
        BASE.mkdir(mode=0o700, parents=True, exist_ok=True)
        tmp = _OBS_ARQ.with_suffix(".tmp")
        tmp.write_text(json.dumps(dict(list(atual.items())[-2000:])))
        os.chmod(tmp, 0o600)
        os.replace(tmp, _OBS_ARQ)
    except Exception:
        pass
    return True


def _admitir(P, d, p, agora, ativo, res, ctx, v=None, motivo_pre=None):
    if motivo_pre:
        origem, dest, motivo = None, None, motivo_pre
    else:
        origem, dest, motivo = _admissao_candidata(d, p, agora, ctx, v=v)
    if not origem:
        if motivo and motivo.startswith(("ordens_ambiguas", "ordem_serve_a_mais_de_uma_tarefa", "revogada_ou_suspensa")) and _observado_novo("adm:" + p["id"], motivo):
            res["observado"].append({"plano": p["id"], "admissao": motivo})
        return
    if not ativo:
        o = {"plano": p["id"], "admitiria": origem["ref"], "destinatarios": len(dest)}
        if _observado_novo("adm:" + p["id"], o):
            res["observado"].append(o)
        return
    contrato = contrato_padrao(p, origem, destinatarios=dest, agora=agora)
    erros = validar_contrato(contrato, agora=agora)
    if erros:
        res["observado"].append({"plano": p["id"], "admissao": "contrato_invalido", "erros": erros[:3]})
        return
    prov = classificar_proveniencia(origem)
    if prov["classe"] != "TITULAR_VERIFICADO":
        return
    try:
        m = _anexar_em(P, d, p["id"], contrato, prov, agora)
    except ValueError as e:
        o = {"plano": p["id"], "admissao": "recusada", "motivo": str(e)[:120]}
        if _observado_novo("adm:" + p["id"], o):
            res["observado"].append(o)
        return
    m["admissao"] = "automatica_ciclo_pra"
    res["admitidas"].append({"plano": p["id"], "origem": origem["ref"], "destinatarios": len(dest),
                             "acoes": sorted(a for a in m["acoes"]["permitidas"] if a in ACOES_COMUNICACAO)})


def _novas_do_coletor(chats, direcao, base_ms, cursor_rowid, limite=50):
    """Mensagens da conversa em ORDEM DE INGESTÃO (rowid) depois do cursor e posteriores à ordem. Revisão da rodada 3 (EC-02): o
    cursor avança sobre tudo o que foi LIDO (aceito ou não) e o rowid pega mensagem que entrou tarde com horário antigo."""
    q = ",".join("?" * len(chats))
    with _ro(COLETOR) as c:
        return c.execute(f"select rowid,ts_ms,message_id,coalesce(content,''),coalesce(raw_json,''),source from messages where chat_jid in ({q}) "
                         f"and direction=? and ts_ms>? and rowid>? order by rowid limit {int(limite)}",
                         (*sorted(chats), direcao, int(base_ms), int(cursor_rowid))).fetchall()


def _estado_da_cobranca(m):
    """Mesma regra de marcar_reconciliado sobre TODAS as respostas verificadas que nenhuma reconciliação avaliou (não só as do
    tick): suficiente sem contradição posterior encerra; suficiente seguida de resposta ambígua ou que a desdiz suspende; qualquer
    ambígua sem suficiente depois suspende (o titular decide); só respostas insuficientes reconciliam. Revisão da rodada 3
    (EC-03 e AUT-01c). Segunda verificação: (AUTORIDADE-5) a reconciliação é marcada pelas referências avaliadas, não pelo
    horário, e resposta que entra tarde com horário antigo também é avaliada; (EVIDENCIA_CICLO-5) antes de reconciliar, as
    mensagens recebidas da rota no mesmo intervalo que o ciclo descartou (encaminhada, áudio transcrito, outra fonte) também são
    avaliadas, como em marcar_reconciliado: se alguma é suficiente ou ambígua, a cobrança fica suspensa para o titular.
    Devolve (estado, reconciliado_ate_ms, refs avaliadas). Coletor ilegível levanta ValueError("coletor indisponivel")."""
    feitas = set(m.get("reconciliadas_refs") or [])
    janela = []
    for e in m.get("evidencias") or []:
        if e.get("tipo") != "resposta_destinatario" or not e.get("verificada") or e.get("ref") in feitas:
            continue
        rv = _resposta_verificada(m, e.get("ref"), levantar=True)
        ok = rv is not None and sha(rv[1]) == e.get("texto_sha")
        janela.append((int(e.get("ts_ms") or 0), avaliar_previsao(rv[1]) if ok else "ambigua", norm(rv[1]) if ok else "", e.get("ref")))
    janela.sort()
    if not janela:
        return None, None, []
    refs = [r for _ts, _a, _t, r in janela]
    avals = [a for _ts, a, _t, _r in janela]
    ult = max((i for i, a in enumerate(avals) if a == "suficiente"), default=None)
    if ult is not None:
        if any(a == "ambigua" or _contradiz_criterio(t) for _ts, a, t, _r in janela[ult + 1:]):
            return "suspensa_resposta_contraditoria", None, []
        return "encerrada_resposta_suficiente", None, []
    if "ambigua" in avals:
        return "suspensa_resposta_ambigua", None, []
    rec_ms = max(ts for ts, _a, _t, _r in janela)
    desde = max(int(m.get("reconciliado_ate_ms") or 0), int((m.get("origem") or {}).get("ts_ms") or 0))
    for dd in m.get("destinatarios") or []:
        brutas = _respostas(dd.get("rota"), desde, rec_ms + 1)
        if brutas is None:
            if chats_da_rota(dd.get("rota")) is None:
                continue
            raise ValueError("coletor indisponivel")
        if any(avaliar_previsao(t) in ("suficiente", "ambigua") for _ts, t in brutas):
            return "suspensa_resposta_nao_avaliada", None, []
    return "reconciliada_resposta_insuficiente", rec_ms, refs


def _retorno(P, d, p, agora, ativo, res):
    """Respostas novas das rotas da missão viram evidência (relidas e avaliadas por _registrar_evidencia_em); confirmação de
    recebimento do titular entra quando o critério da missão exige. Resposta insuficiente reconcilia (a cobrança pode voltar
    a valer para respostas futuras); ambígua ou contraditória fica suspensa e vira incidente para o titular. Nada é enviado aqui."""
    m = p["missao"]
    base = int((m.get("origem") or {}).get("ts_ms") or 0) or int(((dt(m.get("criada_em")) or agora).timestamp()) * 1000)
    cur = dict(m.get("cursor_coletor") or {})
    novas, lidos = [], {}
    for dd in m.get("destinatarios") or []:
        chats = chats_da_rota(dd.get("rota"))
        if not chats:
            continue
        k = "rota:" + _digitos(dd.get("rota"))
        rows = _novas_do_coletor(chats, "inbound", base, cur.get(k, 0))
        if rows:
            lidos[k] = max(int(r[0]) for r in rows)
        for _rid, ts, mid, conteudo, raw, fonte in rows:
            if fonte in FONTES_EVENTO_WA and not _msg_descartavel(conteudo, raw) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", str(mid)):
                novas.append((int(ts), "resposta_destinatario", "wa:" + str(mid), k))
    crit = CRITERIOS_CONCLUSAO.get(_chave_criterio(m)) or {}
    # Segunda verificação (EVIDENCIA_CICLO-6): plano já verificado só lê respostas do destinatário; confirmação do titular não é
    # consumida por ele (podia ser de outra missão ativa).
    if crit.get("objetivo") == "recebimento_fisico" and titular_chats() and p.get("state") in ("active", "external"):
        rows = _novas_do_coletor(titular_chats(), "outbound", base, cur.get("titular", 0))
        if rows:
            lidos["titular"] = max(int(r[0]) for r in rows)
        for _rid, ts, mid, conteudo, raw, fonte in rows:
            if RECEBIDO.search(norm(conteudo)) and re.fullmatch(r"[A-Za-z0-9_-]{6,64}", str(mid)):
                novas.append((int(ts), "recebimento_fisico", "wa:" + str(mid), "titular"))
    # Estado da cobrança que ficou por calcular (coletor oscilou no tick do registro): recalcula mesmo sem resposta nova.
    feitas = set(m.get("reconciliadas_refs") or [])
    pend_rec = ativo and not str(m.get("cobranca") or "").startswith(("encerrada", "suspensa")) and any(
        e.get("tipo") == "resposta_destinatario" and e.get("verificada") and e.get("ref") not in feitas for e in m.get("evidencias") or [])
    # Quinta verificação (EVIDENCIA_CICLO-R6-1): conclusão anunciada ainda vigente com estágio já sabido como não realizado (a
    # marcação falhou ou o processo parou entre a gravação e a marcação) é reavaliada a cada tick, mesmo sem mensagem nova.
    # Sexta verificação (EC-R7-2 e R7-3): plano verificado pela AE ou com conclusão anunciada vigente é reavaliado a cada tick, de
    # forma idempotente, sem depender de evidência nova nem do estágio gravado.
    com_linha = p.get("id") in _planos_com_conclusao_vigente()
    desfazer = bool(m.get("desfazer_pendente")) or bool(p.get("state") == "verified" and p.get("ae_verificado")) or com_linha
    if not novas and not lidos and not pend_rec and not m.get("conclusao_pendente") and not desfazer:
        return
    novas.sort()
    if not ativo:
        if novas:
            o = {"plano": p["id"], "evidencias_novas": [r for _ts, _t, r, _k in novas][-20:]}
            if _observado_novo("ret:" + p["id"], o):
                res["observado"].append({"plano": p["id"], "evidencias_novas": len(novas)})
        return
    registradas, transitorio = [], set()
    for ts, tipo, ref, k in novas:
        if k in transitorio:
            continue
        try:
            ev = _registrar_evidencia_em(P, d, p["id"], tipo, ref, agora)
        except ValueError as e:
            if "indisponivel" in norm(str(e)):
                transitorio.add(k)  # coletor ou registro de ordens oscilou: esta conversa não avança; o próximo tick tenta de novo
            continue
        registradas.append((ts, tipo, ref, ev))
    m["cursor_coletor"] = {**cur, **{k: v for k, v in lidos.items() if k not in transitorio}}
    respostas = [(ts, ev) for ts, tipo, _r, ev in registradas if tipo == "resposta_destinatario" and ev.get("verificada")]
    if respostas or pend_rec:
        try:
            estado, rec_ms, refs_rec = _estado_da_cobranca(m)
        except ValueError:
            estado, rec_ms, refs_rec = None, None, []   # coletor oscilou: o estado da cobrança fica como estava; o próximo tick reavalia
        anterior = m.get("cobranca")
        if estado and str(anterior or "").startswith("encerrada") and estado.startswith("reconciliada"):
            estado, rec_ms, refs_rec = None, None, []   # terceira verificação (AUTORIDADE-5): encerrada só muda para suspensa
        if estado:
            m["cobranca"] = estado
            if rec_ms:
                m["reconciliado_ate_ms"] = max(int(m.get("reconciliado_ate_ms") or 0), int(rec_ms))
                m["reconciliadas_refs"] = sorted(set(m.get("reconciliadas_refs") or []) | set(refs_rec))[-500:]
            if estado.startswith("suspensa") and estado != anterior:
                P.incident(p, "ae_resposta_ambigua")
    if respostas:
        criada = dt(m.get("criada_em")) or agora
        teto = min(dt(m["expira_em"]), criada + timedelta(hours=REVISAO_MAX_H))
        nova = min(agora + timedelta(hours=REVISAO_RENOVA_H), teto)
        if nova > (dt(m.get("proxima_revisao")) or agora - timedelta(days=1)):
            m["proxima_revisao"] = iso(nova)
    for ts, tipo, ref, ev in registradas:
        res["evidencias"].append({"plano": p["id"], "tipo": tipo, "verificada": ev.get("verificada"), "avaliacao": ev.get("avaliacao")})
    P.save(d)
    if not registradas and not m.get("conclusao_pendente") and not desfazer:
        return
    try:
        conc = avaliar_conclusao(p["task_id"], d, estrito=True, plano=p)
    except ValueError:
        # Coletor oscilou: nada é verificado nem desfeito neste tick; o próximo avalia de novo (EVIDENCIA_CICLO-8b).
        m["conclusao_pendente"] = True
        P.save(d)
        return
    m.pop("conclusao_pendente", None)
    m["estagio"] = conc.get("estagio")
    if conc.get("estagio") != "objetivo_realizado" and com_linha:
        # Sétima verificação (EC-R8-2): marca gravada ANTES da marcação; queda do processo entre a gravação do estágio e a marcação
        # deixa o desfazer pendente, que o tick seguinte aplica mesmo com a missão vencida ou revogada.
        m["desfazer_pendente"] = True
    reab = _reaberta_pelo_titular(p["task_id"], p["id"], falha=None) if conc.get("estagio") == "objetivo_realizado" and p.get("state") == "active" else False
    if reab is None:
        # Nona verificação (EC-V12-5): falha de leitura do banco da AE não é reabertura: o plano fica ativo, sem promoção, e o
        # próximo tick tenta de novo.
        res["observado"].append({"plano": p["id"], "nao_verificado": "leitura_da_conclusao_falhou"})
    elif reab:
        # Sétima verificação (EC-R8-5): a reabertura do titular marcada entre a leitura e a avaliação vence: o plano não é promovido.
        # Oitava verificação (EC-R9-3): vai à revisão do titular (não fica ativo, vigente e sem poder verificar, barrando missão nova).
        p["state"] = "review"
        p["proof_summary"] = "Autonomia Executiva: o titular reabriu a tarefa concluída; plano em revisão do titular."
        P.audit(d, p["id"], "ae_reaberta_pelo_titular", {"tarefa": p.get("task_id"), "antes_da_verificacao": True}, agora)
        P.save(d)
        res["observado"].append({"plano": p["id"], "nao_verificado": "reaberta_pelo_titular"})
    elif conc.get("estagio") == "objetivo_realizado" and p.get("state") == "active":
        p.update(state="verified", proof_ref=conc.get("ref"), ae_verificado=iso(agora),
                 proof_summary=("Autonomia Executiva: objetivo realizado pelo critério " + str(conc.get("chave")) +
                                "; evidência relida na fonte. A tarefa não é fechada aqui.")[:600])
        P.audit(d, p["id"], "verified_by_ae", {"ref": conc.get("ref"), "chave": conc.get("chave")}, agora)
        P.incident(p, "ae_objetivo_realizado")
        res["verificados"].append({"plano": p["id"], "chave": conc.get("chave")})
    elif p.get("state") == "verified" and p.get("ae_verificado") and conc.get("estagio") != "objetivo_realizado":
        p["state"] = "review"
        p.pop("ae_verificado", None)
        p["proof_summary"] = ("Autonomia Executiva: verificação desfeita por resposta posterior (" + str(conc.get("motivo")) +
                              "); plano em revisão do titular.")[:600]
        P.audit(d, p["id"], "ae_verificacao_desfeita", {"motivo": conc.get("motivo"), "prova_anterior": p.get("proof_ref")}, agora)
        P.incident(p, "ae_objetivo_desfeito")
        res["observado"].append({"plano": p["id"], "verificacao_desfeita": conc.get("motivo")})
        P.save(d)
    else:
        P.save(d)
    # Terceira verificação (EVIDENCIA_CICLO-4): conclusão anunciada cuja avaliação deixou de ser objetivo realizado é marcada como
    # desfeita em QUALQUER estado do plano (ativo ou verificado); antes só o ramo "verified" marcava.
    if conc.get("estagio") != "objetivo_realizado":
        r_m = _marcar_conclusao_desfeita(p["task_id"], p["id"], conc.get("motivo"))
        if r_m is None:
            m["desfazer_pendente"] = True   # erro do banco da AE: o próximo tick tenta de novo, sem depender de mensagem nova
            P.save(d)
            return
        if m.pop("desfazer_pendente", None):
            P.save(d)
        if r_m:
            res["observado"].append({"plano": p["id"], "conclusao_anunciada_desfeita": True})
    elif m.pop("desfazer_pendente", None):
        P.save(d)


_CURSOR_ARQ = BASE / "ciclo_rodizio.json"


def _rodizio(chave, itens, limite):
    """Revisão da rodada 3 (EC-06): com mais itens que o limite, cada tick continua de onde o anterior parou (cursor no arquivo
    próprio da AE, 0600); ninguém fica de fora para sempre. Devolve (selecionados, total)."""
    itens = sorted(itens, key=lambda q: str(q.get("id")))
    if len(itens) <= limite:
        return itens, len(itens)
    try:
        ult = str(json.loads(_CURSOR_ARQ.read_text()).get(chave) or "")
    except Exception:
        ult = ""
    i = next((n for n, q in enumerate(itens) if str(q.get("id")) > ult), 0)
    sel = (itens[i:] + itens[:i])[:limite]
    try:
        atual = json.loads(_CURSOR_ARQ.read_text()) if _CURSOR_ARQ.exists() else {}
    except Exception:
        atual = {}
    atual[chave] = str(sel[-1].get("id"))
    try:
        BASE.mkdir(mode=0o700, parents=True, exist_ok=True)
        tmp = _CURSOR_ARQ.with_suffix(".tmp")
        tmp.write_text(json.dumps(atual))
        os.chmod(tmp, 0o600)
        os.replace(tmp, _CURSOR_ARQ)
    except Exception:
        pass
    return sel, len(itens)


def ciclo_pra(P, d, agora=None):
    """AE-09: admissão da missão, retorno e evidência DENTRO do tick do PRA (timer isis-pra já existente), sob a trava que o tick
    segura (recebe P e d e não trava de novo). off: nada. observar: só audita o que faria (nada muda no estado do PRA). ativo:
    admite missão de ordem autenticada do titular, registra respostas e confirmação do titular como evidência, reconcilia
    resposta insuficiente e marca o plano como verificado quando um critério do catálogo fecha. Não envia, não emite concessão,
    não fecha tarefa: execução continua pelo despacho do PRA e pelo remetente oficial; fechamento, pela delegação ou pelo titular."""
    md = modo()
    if md == "off":
        return {"modo": "off"}
    agora = agora or agora_tz()
    ativo = md == "ativo"
    res = {"modo": md, "admitidas": [], "evidencias": [], "verificados": [], "observado": []}
    ctx = {}
    planos = [q for q in (d.get("plans") or {}).values() if q.get("state") in P.ACTIVE]
    com_missao = [q for q in planos if q.get("missao") and _vigente(q, agora)]
    # Revisão da rodada 3: o plano que o ciclo marcou como verificado continua lendo respostas enquanto a missão vale. Resposta
    # posterior que desdiz o resultado (ex.: "na verdade ainda não saiu") desfaz a verificação e o plano vai à revisão do titular.
    # Quarta verificação (EVIDENCIA_CICLO-4): o plano com conclusão anunciada ainda vigente também, em qualquer estado ('retired' ou
    # 'review' depois que a delegação fechou a tarefa), enquanto a missão vale.
    anunc = _planos_com_conclusao_vigente()
    if ativo:
        for q in list((d.get("plans") or {}).values()):
            if q.get("id") in anunc and q.get("missao") and _conclusao_reaberta_pelo_titular(q.get("task_id")):
                # Sexta verificação (EC-R7-5 e R7-7): o titular reabriu a tarefa que a AE concluiu; a missão deixa de ler contradições
                # e o plano verificado pela AE vai à revisão do titular (não fecha de novo).
                anunc.discard(q["id"])
                if q.get("state") == "verified" and q.get("ae_verificado"):
                    q["state"] = "review"
                    q.pop("ae_verificado", None)
                    q["proof_summary"] = "Autonomia Executiva: o titular reabriu a tarefa concluída pela evidência; plano em revisão do titular."
                    P.audit(d, q["id"], "ae_reaberta_pelo_titular", {"tarefa": q.get("task_id")}, agora)
                P.save(d)
                res["observado"].append({"plano": q["id"], "conclusao_reaberta_pelo_titular": True})
        for q in list((d.get("plans") or {}).values()):
            # Sétima verificação (EC-R8-3): plano verificado pela AE sem linha de conclusão (a delegação ainda não fechou). Se o ciclo
            # vê a tarefa encerrada no Control e, num tick seguinte, aberta de novo, o titular fechou e reabriu: o plano vai à revisão
            # do titular e a reabertura é gravada como linha reaberta, para a delegação e o registro de conclusão não fecharem de novo.
            if not (q.get("state") == "verified" and q.get("ae_verificado") and q.get("missao")) or q.get("id") in anunc:
                continue
            lida_q, t_q = _tarefa_lida(q.get("task_id"))
            if not lida_q or t_q is None:
                continue
            m_q = q["missao"]
            if tarefa_encerrada(t_q):
                if not m_q.get("tarefa_encerrada_vista"):
                    m_q["tarefa_encerrada_vista"] = iso(agora)
                    P.save(d)
                continue
            if not m_q.get("tarefa_encerrada_vista"):
                continue
            try:
                with _db() as c:
                    r_q = c.execute("select reaberta from conclusoes_anunciadas where tarefa=?", (int(q["task_id"]),)).fetchone()
                    if r_q is None:   # oitava verificação (EC-R9-1): nunca sobrescreve a linha de outro plano
                        c.execute("insert or replace into conclusoes_anunciadas(tarefa,plano_id,ref,em,desfeita,motivo,reaberta,fechada) "
                                  "values(?,?,null,?,null,'reaberta_pelo_titular',?,?)", (int(q["task_id"]), q["id"], time.time(), time.time(), time.time()))
            except sqlite3.Error:
                continue   # banco da AE travado: o próximo tick tenta de novo (a marca de tarefa encerrada vista continua)
            m_q.pop("tarefa_encerrada_vista", None)
            q["state"] = "review"
            q.pop("ae_verificado", None)
            q["proof_summary"] = "Autonomia Executiva: o titular fechou e reabriu a tarefa antes do fechamento pela evidência; plano em revisão do titular."
            P.audit(d, q["id"], "ae_reaberta_pelo_titular", {"tarefa": q.get("task_id"), "sem_linha_de_conclusao": True}, agora)
            _audit("conclusao_reaberta_pelo_titular", {"tarefa": int(q["task_id"]), "sem_linha_de_conclusao": True})
            P.save(d)
            res["observado"].append({"plano": q["id"], "conclusao_reaberta_pelo_titular": True})
        for q in list((d.get("plans") or {}).values()):
            m_q = q.get("missao") or {}
            encerrada_q = (m_q.get("revogacao") or {}).get("revogada") or not dt(m_q.get("expira_em")) or dt(m_q["expira_em"]) <= agora
            if not encerrada_q:
                continue
            # Nona verificação (EC-V12-1 a 3): o ajuste EC-R9-4 (reavaliar e anular o desfazer pendente) perdia contradições ainda não
            # registradas, adiava o desfazer com o coletor em falha e juntava respostas de outra rota. Voltou o comportamento anterior:
            # o desfazer pendente é aplicado e o titular decide (restritivo; limitação declarada).
            if m_q.get("conclusao_pendente") and not m_q.get("desfazer_pendente") and (
                    q.get("id") in anunc or (q.get("state") == "verified" and q.get("ae_verificado"))):
                # Sétima verificação (EC-R8-2): evidência registrada (linha de comando ou coletor) e ainda não avaliada quando a missão
                # venceu ou foi revogada. A avaliação ignora a vigência só para desfazer; nunca verifica nem fecha.
                try:
                    c_q = avaliar_conclusao(q["task_id"], d, estrito=True, plano=q, vigencia=False)
                except ValueError:
                    continue   # coletor oscilou: tenta no próximo tick
                m_q.pop("conclusao_pendente", None)
                m_q["estagio"] = c_q.get("estagio")
                if c_q.get("estagio") != "objetivo_realizado":
                    m_q["desfazer_pendente"] = True
                    if q.get("state") == "verified" and q.get("ae_verificado"):
                        q["state"] = "review"
                        q.pop("ae_verificado", None)
                        q["proof_summary"] = ("Autonomia Executiva: verificação desfeita por resposta posterior avaliada depois do fim da missão ("
                                              + str(c_q.get("motivo")) + "); plano em revisão do titular.")[:600]
                        P.audit(d, q["id"], "ae_verificacao_desfeita", {"motivo": c_q.get("motivo"), "missao_encerrada": True}, agora)
                        P.incident(q, "ae_objetivo_desfeito")
                        res["observado"].append({"plano": q["id"], "verificacao_desfeita": c_q.get("motivo")})
                P.save(d)
            if not m_q.get("desfazer_pendente"):
                continue
            # Sexta verificação (EC-R7-4): contradição já lida e avaliada cuja missão expirou ou foi revogada antes da marcação.
            r_q = _marcar_conclusao_desfeita(q["task_id"], q["id"], "resposta_nao_atende_ao_criterio")
            if r_q is None:
                continue
            m_q.pop("desfazer_pendente", None)
            P.save(d)
            if r_q:
                res["observado"].append({"plano": q["id"], "conclusao_anunciada_desfeita": True})
    ja = {q.get("id") for q in com_missao}
    com_missao += [q for q in (d.get("plans") or {}).values() if q.get("id") not in ja and q.get("missao")
                   and ((q.get("state") == "verified" and q.get("ae_verificado")) or q.get("id") in anunc)
                   and not (q["missao"].get("revogacao") or {}).get("revogada") and dt(q["missao"].get("expira_em"))
                   and dt(q["missao"]["expira_em"]) > agora]
    sem_missao = [q for q in planos if not q.get("missao") and q.get("state") == "active"]
    # Revisão da rodada 3 (EC-05): a ordem candidata de TODOS os planos sem missão é calculada antes (barato: mensagens lidas uma
    # vez por tick); a ordem que serve a mais de uma tarefa é ambígua para todas elas e nenhuma a usa.
    cand = {}
    for q in sem_missao:
        try:
            cand[q["id"]] = _ordem_candidata(q, agora, ctx)
        except Exception as e:
            cand[q["id"]] = (None, "erro:" + type(e).__name__)
    # Segunda verificação (EVIDENCIA_CICLO-3): a ordem candidata é conferida contra TODAS as tarefas a que ela pode servir (tarefas
    # abertas no Control e planos em qualquer estado ativo, com ou sem missão), não só contra as outras candidatas únicas.
    tarefas_por_ordem = {}
    universo = _universo_de_tarefas(d, P, ctx)
    for q in sem_missao:
        v = cand[q["id"]][0]
        if not v:
            continue
        if v["ref"] not in tarefas_por_ordem:
            texto_v = v.get("texto_integral") or v.get("texto", "")
            tarefas_por_ordem[v["ref"]] = ({"control_ilegivel"} if universo is None else
                                           {tid for tid, (titulo, objetivo) in universo.items() if _ordem_da_tarefa(texto_v, tid, titulo, objetivo)})
        tarefas_por_ordem[v["ref"]].add(int(q["task_id"]) if str(q["task_id"]).isdigit() else q["task_id"])
    for chave, grupo, f in (("ret", com_missao, "ret"), ("adm", sem_missao, "adm")):
        sel, total = _rodizio(chave, grupo, CICLO_MAX_PLANOS)
        if total > len(sel) and _observado_novo("rodizio:" + chave, [total, len(sel)]):
            res["observado"].append({"rodizio": chave, "processados_neste_tick": len(sel), "total": total})
        for q in sel:
            try:
                if f == "ret":
                    _retorno(P, d, q, agora, ativo, res)
                else:
                    v, mot = cand.get(q["id"], (None, "sem_calculo"))
                    if v and len(tarefas_por_ordem.get(v["ref"], ())) > 1:
                        v, mot = None, "ordem_serve_a_mais_de_uma_tarefa:%d" % len(tarefas_por_ordem[v["ref"]])
                    _admitir(P, d, q, agora, ativo, res, ctx, v=v, motivo_pre=None if v else (mot or "sem_ordem_autenticada_da_tarefa"))
            except Exception as e:
                _audit("ciclo_pra_erro", {"plano": q.get("id"), "erro": type(e).__name__, "msg": str(e)[:160]})
    if any(res[k] for k in ("admitidas", "evidencias", "verificados", "observado")):
        _audit("ciclo_pra", res)
    return res


# ------------------------------------------------------------------------------------------------------------------ CLI
def _status():
    d = _ler_pra() or {"plans": {}}
    ms = [(p, p["missao"]) for p in d["plans"].values() if p.get("missao")]
    out = {"ok": True, "versao": VERSAO, "modo": modo(), "escopos_homologados": sorted(ESCOPOS_HOMOLOGADOS), "escopos_candidatos": sorted(ESCOPOS_CANDIDATOS),
           "missoes": [{"plano": p["id"], "tarefa": p["task_id"], "estado": estado_semantico(p)[0], "executor": m.get("executor_atual"),
                        "proxima_revisao": m.get("proxima_revisao"), "revogada": m["revogacao"]["revogada"]} for p, m in ms]}
    try:
        with _db() as c:
            out["concessoes"] = c.execute("select count(*),sum(consumido is not null) from concessoes").fetchone()
            out["conflitos_acompanhamento"] = c.execute("select count(*) from conflitos").fetchone()[0]
    except Exception:
        pass
    return out


def main(argv=None):
    a = argparse.ArgumentParser(description="Autonomia Executiva da Ísis V1.0")
    s = a.add_subparsers(dest="cmd", required=True)
    s.add_parser("status")
    x = s.add_parser("modo", help="sem valor: consulta. off: sempre permitido. observar/ativo: exigem --autorizacao wa:<id> do titular")
    x.add_argument("valor", nargs="?", choices=MODOS)
    x.add_argument("--autorizacao")
    x = s.add_parser("anexar")
    x.add_argument("plano")
    x.add_argument("--contrato-json")
    x.add_argument("--auto-origem", help="wa:<id da mensagem do titular> ou event:<id> (contrato automático a partir do plano)")
    x.add_argument("--destinatario", action="append", default=[], help="rota=vinculo (ex.: 5534900000000=wa:ABC123)")
    x.add_argument("--escopo")
    x = s.add_parser("revogar")
    x.add_argument("plano")
    x.add_argument("--ref", required=True)
    x.add_argument("--motivo", required=True)
    x = s.add_parser("evidencia")
    x.add_argument("plano")
    x.add_argument("--tipo", required=True)
    x.add_argument("--ref", required=True)
    x = s.add_parser("resolver")
    x.add_argument("acao")
    x.add_argument("--plano")
    x.add_argument("--rota")
    x.add_argument("--modelo")
    x.add_argument("--slots-json", default="{}")
    x.add_argument("--valor", type=float)
    x = s.add_parser("conceder")
    x.add_argument("plano")
    x.add_argument("--modelo", required=True)
    x.add_argument("--slots-json", required=True)
    x.add_argument("--rota", required=True)
    x = s.add_parser("reconciliado")
    x.add_argument("plano")
    x.add_argument("--rota", required=True)
    x.add_argument("--criterio", default="previsao")
    x = s.add_parser("origem")
    x.add_argument("message_id")
    x = s.add_parser("reconciliar")
    x.add_argument("attempt_id")
    x.add_argument("--criterio")
    x = s.add_parser("evidencia-operacional")
    x.add_argument("tarefa")
    x = s.add_parser("rastro")
    x.add_argument("grant_id")
    n = a.parse_args(argv)
    if n.cmd == "status":
        r = _status()
    elif n.cmd == "modo":
        r = definir_modo(n.valor, autorizacao=n.autorizacao) if n.valor else {"ok": True, "modo": modo()}
    elif n.cmd == "anexar":
        if n.contrato_json:
            contrato = json.loads(n.contrato_json)
        else:
            if not n.auto_origem:
                raise ValueError("informe --contrato-json ou --auto-origem")
            p = (_ler_pra() or {}).get("plans", {}).get(n.plano) or {}
            tipo = "whatsapp_titular" if n.auto_origem.startswith("wa:") else "control_event"
            dest = [{"rota": x.split("=", 1)[0], "vinculo": x.split("=", 1)[1] if "=" in x else None} for x in n.destinatario]
            contrato = contrato_padrao(p, {"tipo": tipo, "ref": n.auto_origem}, destinatarios=dest, escopo=n.escopo)
        r = anexar_missao(n.plano, contrato)
    elif n.cmd == "revogar":
        r = revogar_missao(n.plano, n.ref, n.motivo)
    elif n.cmd == "evidencia":
        r = registrar_evidencia(n.plano, n.tipo, n.ref)
    elif n.cmd == "resolver":
        p = ((_ler_pra() or {}).get("plans", {}) or {}).get(n.plano) if n.plano else None
        r = resolver_autoridade(n.acao, plano=p, rota=n.rota, modelo=n.modelo, slots=json.loads(n.slots_json), valor=n.valor)
    elif n.cmd == "conceder":
        r = emitir_concessao(n.plano, n.modelo, json.loads(n.slots_json), n.rota)
    elif n.cmd == "reconciliado":
        r = marcar_reconciliado(n.plano, n.rota, criterio=n.criterio)
    elif n.cmd == "origem":
        r = verificar_origem_titular(n.message_id)
    elif n.cmd == "reconciliar":
        r = reconciliar_tentativa(n.attempt_id, criterio=n.criterio)
    elif n.cmd == "evidencia-operacional":
        r = evidencia_operacional(n.tarefa)
    else:
        r = rastro_concessao(n.grant_id) or {"ok": False, "erro": "inexistente"}
    print(json.dumps(r, ensure_ascii=False, default=str))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(json.dumps({"ok": False, "erro": str(e)[:300]}, ensure_ascii=False))
        sys.exit(1)
