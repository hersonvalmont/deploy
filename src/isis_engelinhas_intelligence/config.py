"""Configuração do motor. Defaults seguros em código; sobreposição opcional em
state/isis_engelinhas_intelligence/config.json (somente chaves conhecidas).

Nenhum horário/canal definitivo de relatório ou alerta foi escolhido pelo
Valmont: tudo nasce DESLIGADO (modo sombra).
"""
import copy
import json
import os

WS = os.environ.get("ISIS_EI_WORKSPACE", "/root/.openclaw/workspace")
STATE = os.environ.get("ISIS_EI_STATE", os.path.join(WS, "state", "isis_engelinhas_intelligence"))
SOURCE_DB = os.environ.get("ISIS_EI_SOURCE_DB",
                           os.path.join(WS, "state", "isis_whatsapp_memory", "whatsapp-memory.sqlite3"))
DB_PATH = os.environ.get("ISIS_EI_DB", os.path.join(STATE, "engelinhas_intel.sqlite3"))
WHISPER_MODEL = "/root/.cache/whisper/small.pt"
TZ_APRESENTACAO = "America/Sao_Paulo"

# Diretórios de mídia aceitos (allowlist). Arquivo fora daqui não é aberto.
MEDIA_ALLOW = [
    os.path.join(WS, "state", "isis_whatsapp_memory", "media"),
    "/root/.openclaw/workspace-vigilante/state/baileys-media",
]
IMPORTS_DIR = os.path.join(STATE, "imports")  # importações autorizadas (Omie/OFX/CSV) entram aqui

DEFAULTS = {
    "escopos": {
        "engelinhas": {
            "descricao": "Engelinhas / Board (piloto V1.1)",
            "chats": ["120363419011068052@g.us"],
            "conta_coletora_nome": "Valmont BL",
        }
    },
    "limites": {
        "ocr_threads": 2,
        "whisper_threads": 2,
        "audio_simultaneo": 1,
        "pdf_max_paginas": 40,
        "pdf_max_bytes": 40 * 1024 * 1024,
        "imagem_max_pixels": 12_000_000,
        "xlsx_max_linhas_por_aba": 3000,
        "xlsx_max_abas": 12,
        "tentativas_max": 3,
        "lote_extracao": 400,
        "pausa_loadavg": 7.0,
        "pausa_mem_disponivel_mb": 3000,
        "timeout_ocr_s": 120,
        "timeout_audio_s": 900,
    },
    "correlacao": {
        "janela_rajada_s": 180,
        "janela_segmento_s": 900,
        "subconjunto_max_componentes": 12,
    },
    "materialidade": {
        # PROPOSTA para validação do Valmont: nenhum teto monetário foi aprovado.
        "teto_monetario_alerta_brl": None,
        "dias_prazo_critico": 3,
        "dias_prazo_acao": 10,
    },
    "relatorios": {"ativo": False, "diario_hora": None, "semanal_dia_hora": None, "canal": None},
    "alertas": {"modo": "sombra", "canal": None, "janela_silencio_h": 24},
    "embeddings": {"ativo": False, "motivo": "não homologado na V1.1; busca lexical FTS5 é a base"},
    "conciliacao": {
        # Segregação empresarial: só extrato de conta AUTORIZADA para o escopo concilia (máscara '****NN').
        # Vazio = nenhuma conta autorizada = nada é conciliado (decisão do Valmont).
        "contas_autorizadas": {"engelinhas": []},
        "janela_execucao_dias": [1, 3],   # extrato pode vir 1 dia antes ou até 3 depois da data do comprovante
        "janela_vencimento_dias": 5,      # quando só há vencimento/previsão
        "janela_titulo_omie_dias": 5,     # previsão/vencimento do título x linha do Omie
    },
}

BLOQUEADOS_MIME = {  # nunca abrir (segurança): certificados, executáveis, compactados
    "application/x-pkcs12", "application/pkcs12", "application/x-msdownload",
    "application/zip", "application/x-zip-compressed", "application/x-rar-compressed",
    "application/x-7z-compressed", "application/octet-stream", "text/html",
}


def _merge(base, over):
    for k, v in over.items():
        if k in base and isinstance(base[k], dict) and isinstance(v, dict):
            _merge(base[k], v)
        elif k in base:
            base[k] = v
    return base


def load():
    cfg = copy.deepcopy(DEFAULTS)
    p = os.path.join(STATE, "config.json")
    if os.path.exists(p):
        with open(p) as f:
            _merge(cfg, json.load(f))
    # travas: estas chaves não podem ser ligadas por arquivo durante a V1.1 sombra
    cfg["alertas"]["modo"] = "sombra" if cfg["alertas"].get("modo") != "sombra" and not os.path.exists(
        os.path.join(STATE, "ATIVACAO_AUTORIZADA")) else cfg["alertas"]["modo"]
    if not os.path.exists(os.path.join(STATE, "ATIVACAO_AUTORIZADA")):
        cfg["relatorios"]["ativo"] = False
    return cfg


def scope_chats(cfg, scope):
    return list(cfg["escopos"][scope]["chats"])


def media_permitida(path):
    if not path:
        return False
    rp = os.path.realpath(path)
    return any(rp.startswith(os.path.realpath(d) + os.sep) for d in MEDIA_ALLOW)
