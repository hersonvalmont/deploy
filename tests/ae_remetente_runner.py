#!/usr/bin/python3
"""AE-V1.0: executa o main() REAL do remetente oficial (staging) com o gateway simulado. Só dentro do sandbox.
AE_GATEWAY: ok | agenda (recusa antes do transporte, nada enviado) | incerto (sem resposta do plugin).
AE_INJETAR (devolução GPT, AE-07): evento na janela entre o consumo da concessão e o transporte, gravado no estado sintético:
  revoga_apos_consumo | resposta_apos_consumo | titular_cancela_apos_consumo (logo depois do consumo, antes da reserva R1)
  revoga_no_transporte | resposta_no_transporte (dentro do gateway simulado, depois de todas as travas: janela residual).
AE_PRE_CONSUMO_FALHA=1: a revalidação antes do consumo (ae.pre_consumo) levanta exceção dentro do gancho real do remetente.
Cada chamada ao gateway simulado é registrada em /tmp/ae_gw_calls.jsonl."""
import json
import os
import sys
import uuid
from pathlib import Path

if os.geteuid() == 0 or not Path("/root/aev1/SANDBOX").exists():
    raise SystemExit("recusa: só dentro do sandbox")
sys.path.insert(0, "/root/.openclaw/workspace/tools")
import isis_delegation as D  # noqa: E402


INJ = os.environ.get("AE_INJETAR", "")


def _injetar():
    sys.path.insert(0, "/root/aev1")
    import test_ae_v1_cenarios as T
    if INJ.startswith("revoga"):
        T.ae.revogar_missao(os.environ["AE_INJ_PLANO"], "wa:REVJANELA0001", "titular cancelou a cobrança na janela")
    elif INJ.startswith("resposta"):
        T.msg(T.agora_ms(), "inbound", T.FORN + "@s.whatsapp.net", "RESPJANELA0001", "Já está saindo, uns 15 minutos")
    elif INJ.startswith("titular_cancela"):
        T.msg(T.agora_ms(), "outbound", T.owner_chat(), "CANCJANELA0001", "Ísis, cancela a cobrança da pizza")
    with open("/tmp/ae_injecao.jsonl", "a") as f:
        f.write(json.dumps({"injecao": INJ}) + "\n")


def _gateway(phone, text, key, *a, **k):
    modo = os.environ.get("AE_GATEWAY", "ok")
    if INJ.endswith("no_transporte"):
        _injetar()
    with open("/tmp/ae_gw_calls.jsonl", "a") as f:
        f.write(json.dumps({"phone": phone, "text": text, "key": str(key), "modo": modo, "parts": a[11] if len(a) > 11 else None}, ensure_ascii=False) + "\n")
    if modo == "ok":
        return True, {"direto": True, "ok": True, "messageId": "3EB0" + uuid.uuid4().hex[:16].upper(), "para": str(phone).split("@")[0] + "@s.whatsapp.net"}
    if modo == "agenda":
        return False, {"direto": True, "ok": False, "codigo": "AGENDA_PRE_ENVIO_BLOQUEADO", "nada_enviado": True, "erro": "Agenda precisa de revisão antes de assumir horário"}
    return False, {"direto": True, "uncertain": True, "erro": "sem resposta do plugin; confira o WhatsApp antes de reenviar"}


D._send_whatsapp_impl = _gateway
# Homologação e janela integral SÓ neste processo de teste (o módulo continua com ESCOPOS_HOMOLOGADOS vazio).
import isis_autonomia_executiva as ae  # noqa: E402
if os.environ.get("AE_HOMOLOGAR") in ae.ESCOPOS_CANDIDATOS:
    ae.ESCOPOS_HOMOLOGADOS = {os.environ["AE_HOMOLOGAR"]: ae.ESCOPOS_CANDIDATOS[os.environ["AE_HOMOLOGAR"]]}
if os.environ.get("AE_JANELA_INTEGRAL") == "1":
    ae.JANELA_COMERCIAL = {d: (0, 24) for d in range(7)}
    ae.JANELA_PRA = (0, 24)
# Relógio da trava noturna SÓ neste processo de teste: AE_NOITE=1 (dentro da noite) ou 0 (fora).
if os.environ.get("AE_NOITE") in ("0", "1"):
    import isis_noite  # noqa: E402
    isis_noite.em_janela = lambda dt=None: os.environ["AE_NOITE"] == "1"
# Segunda verificação (TESTES_INFRA-7, item 2): AE_PRE_CONSUMO_FALHA=1 faz a revalidação antes do consumo levantar exceção dentro
# do gancho REAL do remetente (o except do hunk decide pelo modo).
if os.environ.get("AE_PRE_CONSUMO_FALHA") == "1":
    def _pre_consumo_falha(**k):
        raise RuntimeError("falha provocada na revalidação antes do consumo")
    ae.pre_consumo = _pre_consumo_falha
if INJ.endswith("apos_consumo"):
    _consumir_original = ae.consumir_concessao

    def _consumir_e_injetar(*a, **k):
        r = _consumir_original(*a, **k)
        _injetar()
        return r
    ae.consumir_concessao = _consumir_e_injetar
import isis_enviar_whatsapp as S  # noqa: E402

sys.argv = ["isis_enviar_whatsapp.py"] + sys.argv[1:]
S.main()
