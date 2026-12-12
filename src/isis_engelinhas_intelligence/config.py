"""Configuração do motor. Defaults seguros em código; sobreposição opcional em
state/isis_engelinhas_intelligence/config.json (somente chaves conhecidas).

Dados específicos da empresa (grupo monitorado, apelido da conta coletora, nomes de participantes,
cidades, termos de fornecedores) NÃO ficam no código versionado: vêm da configuração PRIVADA
state/isis_engelinhas_intelligence/config_privada.json (chmod 600, fora do repositório), ou do
caminho em ISIS_EI_PRIVATE_CONFIG. Sem esse arquivo o motor roda com padrões vazios: não coleta
nenhum grupo (falha fechada) e não usa nenhum termo específico.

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
            "chats": [],                  # vem da configuração privada
            "conta_coletora_nome": None,  # vem da configuração privada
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


# Configuração privada: só estas chaves são aceitas (o resto é ignorado e registrado em "ignoradas").
PRIVADA_PADRAO = {
    "escopos": {},                 # {escopo: {"chats": [...], "conta_coletora_nome": "..."}}
    "publicos_permitidos": [],     # termos já públicos (só a sentinela de publicação usa)
    "participantes_internos": [],  # primeiros nomes de participantes internos (o tema ignora como assunto)
    "cidade_sede": [],             # cidade(s) da própria empresa: não indicam local de operação
    "locais_operacionais": [],     # cidades onde a empresa opera (contexto de local comum)
    "termos_tema": {},             # {rótulo do tema: [termos específicos, ex.: nome do fornecedor do serviço]}
    "termos_antecipacao": [],      # nomes de parceiros de antecipação de recebíveis
}
_PRIV = {"path": None, "mtime": None, "cfg": None}


def private_path():
    return os.environ.get("ISIS_EI_PRIVATE_CONFIG") or os.path.join(STATE, "config_privada.json")


def privada():
    """Configuração privada normalizada (cache por caminho e mtime). Ausente => padrões vazios."""
    p = private_path()
    mt = os.path.getmtime(p) if os.path.exists(p) else None
    if _PRIV["cfg"] is not None and _PRIV["path"] == p and _PRIV["mtime"] == mt:
        return _PRIV["cfg"]
    cfg = copy.deepcopy(PRIVADA_PADRAO)
    cfg["ignoradas"] = []
    cfg["origem"] = "ausente"
    if mt is not None:
        with open(p, encoding="utf-8") as f:
            raw = json.load(f)
        for k, v in raw.items():
            if k in PRIVADA_PADRAO and isinstance(v, type(PRIVADA_PADRAO[k])):
                cfg[k] = v
            elif not k.startswith("_"):
                cfg["ignoradas"].append(k)
        cfg["origem"] = "arquivo"
    _PRIV.update(path=p, mtime=mt, cfg=cfg)
    return cfg


def load():
    cfg = copy.deepcopy(DEFAULTS)
    p = os.path.join(STATE, "config.json")
    if os.path.exists(p):
        with open(p) as f:
            _merge(cfg, json.load(f))
    for scope, over in privada()["escopos"].items():
        if scope in cfg["escopos"] and isinstance(over, dict):
            for k in ("chats", "conta_coletora_nome"):
                if k in over:
                    cfg["escopos"][scope][k] = over[k]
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
