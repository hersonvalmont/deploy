#!/usr/bin/python3
"""AE-V1 (devolução GPT, AE-07): transporte canônico REAL da delegação (isis_delegation._send_whatsapp_impl) em infraestrutura
isolada. Só roda dentro do sandbox (tests/ae_sandbox.sh): usuário nobody, sem rede, /root em memória, estado sintético.

O que é real: o código de staging de _send_whatsapp_impl inteiro (travas locais, permissões de saída em arquivo, envelope
assinado, revalidação da AE antes de publicar, publicação por rename na fila em disco, espera e leitura da resposta).
O que é simulado e por quê (registrado em cada resultado):
- consumidor da fila no lugar do plugin do gateway (processo Node com socket do WhatsApp): lê o pedido publicado, confere o MAC
  do envelope com a chave e responde como o plugin responde;
- chave do envelope: SINTÉTICA, gerada no tmpfs do sandbox (a real não entra no sandbox);
- trava de destinatário (isis_destinatario_guard.verificar): depende das fichas reais de Pessoas, ausentes no sandbox;
- sincronização V2 (gateway_supports/prepare_send): gateway_supports exige o PID vivo do gateway; prepare_send depende do Control;
- isis_delegation.env_hub: lê um arquivo de segredos que não entra no sandbox (só define variáveis de ambiente do hub);
- isis_delegation._rota_certa: pode consultar o WhatsApp (onWhatsApp) para confirmar a forma do número; aqui devolve o próprio número.
Números e IDs são sintéticos. Cada teste registra entrada, esperado e observado em /tmp/out/cenarios.jsonl."""
import hashlib
import hmac
import json
import os
import sys
import threading
import time
import unittest
import uuid
from pathlib import Path

sys.path.insert(0, "/root/aev1")
import test_ae_v1_cenarios as T  # noqa: E402  (recusa fora do sandbox)

ae, P, r1 = T.ae, T.P, T.r1
import isis_delegation as D  # noqa: E402
import isis_envelope_envio as EV  # noqa: E402

BASE = Path("/root/.openclaw/workspace/state/isis_wa_envio")
SIMULADOS = ["consumidor_da_fila(plugin)", "chave_sintetica_do_envelope", "isis_destinatario_guard.verificar",
             "isis_sincronizacao_operacional.gateway_supports/prepare_send", "isis_delegation.env_hub", "isis_delegation._rota_certa"]


class Consumidor(threading.Thread):
    """Faz o papel do plugin: reivindica o pedido publicado (remove o arquivo), confere o MAC e responde."""

    def __init__(self, ao_pegar=None):
        super().__init__(daemon=True)
        self.ao_pegar, self.pegos, self.parar, self.mac_ok = ao_pegar, [], False, []

    def run(self):
        ped, resp = BASE / "pedidos", BASE / "respostas"
        while not self.parar:
            for f in sorted(ped.glob("*.json")):
                try:
                    raw = f.read_text()
                    f.unlink()
                except FileNotFoundError:
                    continue
                d = json.loads(raw)
                env = d.get("identity_envelope") or {}
                mac = hmac.new(EV.KEY.read_bytes(), (env.get("id", "") + "\n" + env.get("payload", "")).encode(), hashlib.sha256).hexdigest()
                self.mac_ok.append(hmac.compare_digest(mac, env.get("mac", "")))
                self.pegos.append({"rid": f.stem, "to": d.get("to"), "text": d.get("text")})
                if self.ao_pegar:
                    self.ao_pegar()
                (resp / (f.stem + ".json")).write_text(json.dumps({"ok": True, "messageId": "3EB0" + uuid.uuid4().hex[:16].upper(), "para": d.get("to")}))
            time.sleep(0.1)


def _preparar_infra():
    BASE.mkdir(parents=True, exist_ok=True)
    for sub in ("pedidos", "respostas"):
        (BASE / sub).mkdir(exist_ok=True)
        for f in (BASE / sub).glob("*"):
            f.unlink()
    if not EV.KEY.exists():
        EV.KEY.write_bytes(os.urandom(32))
        os.chmod(EV.KEY, 0o600)
    import isis_destinatario_guard as dg
    import isis_sincronizacao_operacional as so
    dg.verificar = lambda *a, **k: (True, None)
    so.gateway_supports = lambda *a, **k: True
    so.prepare_send = lambda *a, **k: {"ok": True, "snapshot": {"sintetico": True}}
    D.env_hub = lambda: None
    D._rota_certa = lambda p: p


def _concessao_consumida():
    pid, _ = T.plano_com_missao()
    g = ae.emitir_concessao(pid, "cobrar_previsao", T.SLOTS, T.FORN)
    assert g["ok"], g
    texto = g["texto"]
    ae.validar_concessao(g["grant_id"], T.FORN, T.TID, texto)
    cid = uuid.uuid4().hex[:12]
    ae.consumir_concessao(g["grant_id"], T.FORN, T.TID, texto, attempt_id=cid)
    os.environ["ISIS_AE_CONCESSAO"] = g["grant_id"]
    os.environ["ISIS_R1_ATTEMPT"] = cid
    return pid, g, texto, cid


class TransporteCanonico(unittest.TestCase):
    def setUp(self):
        T.reset()
        _preparar_infra()
        for k in ("ISIS_AE_CONCESSAO", "ISIS_R1_ATTEMPT", "ISIS_SEM_ENVIO"):
            os.environ.pop(k, None)
        with T.sqlite3.connect(T.TASKS) as c:
            T._ins(c, "task_context_refs", {"task_id": T.TID, "ref_type": "whatsapp", "ref_value": T.FORN + "@s.whatsapp.net", "created_at": "2026-12-11 22:00:00"})

    def _enviar(self, texto, consumidor, injetar_antes_de_publicar=None):
        import isis_hub_aula_experimental_watch as hub
        original = hub.grant_guard_permit
        if injetar_antes_de_publicar:
            def _grant(*a, **k):
                r = original(*a, **k)
                injetar_antes_de_publicar()
                return r
            hub.grant_guard_permit = _grant
        consumidor.start()
        try:
            ok, info = D._send_whatsapp_impl(T.FORN, texto, "ae-transporte-" + uuid.uuid4().hex[:6], task_id=T.TID, exato=True)
        finally:
            consumidor.parar = True
            hub.grant_guard_permit = original
        pend = sorted(p.name for p in (BASE / "pedidos").glob("*"))
        return ok, info, pend

    # T-1: nenhum evento na janela: a mensagem é publicada uma vez, o consumidor confere o envelope e responde
    def test_t1_publicacao_canonica_sem_evento(self):
        pid, g, texto, cid = _concessao_consumida()
        c = Consumidor()
        ok, info, pend = self._enviar(texto, c)
        obs = {"ok": ok, "codigo": info.get("codigo"), "bloqueado": info.get("bloqueado"), "pegos": len(c.pegos), "mac_ok": c.mac_ok, "fila_restante": pend,
               "simulados": SIMULADOS}
        T.registrar("T-1", {"concessao": "consumida", "evento_na_janela": None}, "publica uma vez; envelope confere; resposta lida", obs, "OBSERVADO")
        self.assertTrue(ok, obs)
        self.assertEqual(len(c.pegos), 1, obs)
        self.assertEqual(c.mac_ok, [True])
        self.assertEqual(pend, [])

    # T-2: revogação depois do consumo e antes da publicação (durante as permissões de saída): nada é publicado
    def test_t2_revogacao_antes_de_publicar(self):
        pid, g, texto, cid = _concessao_consumida()
        c = Consumidor()
        ok, info, pend = self._enviar(texto, c, lambda: ae.revogar_missao(pid, "wa:REVPUB00001", "titular cancelou na janela de publicação"))
        import isis_hub_aula_experimental_watch as hub
        obs = {"ok": ok, "codigo": info.get("codigo"), "nada_enviado": info.get("nada_enviado"), "bloqueado": info.get("bloqueado"), "pegos": len(c.pegos),
               "fila_restante": pend, "permissoes_de_saida_restantes": len(hub._guard_load_permits()), "simulados": SIMULADOS}
        T.registrar("T-2", {"injecao": "revogação entre o consumo e a publicação"}, "revalidação recusa antes do rename; fila vazia; nada enviado", obs, "OBSERVADO")
        self.assertFalse(ok, obs)
        self.assertEqual(info.get("codigo"), "AE_REVALIDACAO_PRE_TRANSPORTE", obs)
        self.assertTrue(info.get("nada_enviado"))
        self.assertEqual(len(c.pegos), 0, obs)
        self.assertEqual(pend, [], obs)
        self.assertEqual(obs["permissoes_de_saida_restantes"], 0, obs)

    # T-3: resposta do destinatário antes da publicação: nada é publicado
    def test_t3_resposta_do_destinatario_antes_de_publicar(self):
        pid, g, texto, cid = _concessao_consumida()
        c = Consumidor()
        ok, info, pend = self._enviar(texto, c, lambda: T.msg(T.agora_ms(), "inbound", T.FORN + "@s.whatsapp.net", "RESPPUB00001", "Já saiu, chega em 10 min"))
        obs = {"ok": ok, "codigo": info.get("codigo"), "bloqueado": info.get("bloqueado"), "pegos": len(c.pegos), "fila_restante": pend, "simulados": SIMULADOS}
        T.registrar("T-3", {"injecao": "resposta do destinatário entre o consumo e a publicação"}, "revalidação recusa; nada enviado", obs, "OBSERVADO")
        self.assertFalse(ok, obs)
        self.assertEqual(info.get("codigo"), "AE_REVALIDACAO_PRE_TRANSPORTE", obs)
        self.assertEqual(len(c.pegos), 0, obs)

    # T-4: janela residual: revogação DEPOIS da publicação (o consumidor já reivindicou): sai uma vez, sem repetição, e nada novo é concedido
    def test_t4_revogacao_depois_de_publicar_janela_residual(self):
        pid, g, texto, cid = _concessao_consumida()
        c = Consumidor(ao_pegar=lambda: ae.revogar_missao(pid, "wa:REVPUB00002", "titular cancelou depois da publicação"))
        ok, info, pend = self._enviar(texto, c)
        # O processo do remetente termina depois do transporte: a variável de ambiente da tentativa não sobrevive a ele.
        for k in ("ISIS_AE_CONCESSAO", "ISIS_R1_ATTEMPT"):
            os.environ.pop(k, None)
        depois = ae.emitir_concessao(pid, "cobrar_previsao", T.SLOTS, T.FORN)
        obs = {"ok": ok, "uncertain": info.get("uncertain"), "pegos": len(c.pegos), "fila_restante": pend,
               "nova_concessao": {k: depois.get(k) for k in ("ok", "motivos")}, "simulados": SIMULADOS}
        T.registrar("T-4", {"injecao": "revogação depois do rename, com o pedido já reivindicado"},
                    "residual medido: a mensagem publicada sai uma vez; nenhuma repetição; nenhuma concessão nova", obs, "OBSERVADO")
        self.assertEqual(len(c.pegos), 1, obs)
        self.assertTrue(ok, obs)
        self.assertFalse(depois["ok"], obs)

    # T-5: sem concessão operacional (modalidade A ou caminho comum): o gancho da AE não atua e o envio segue como antes
    def test_t5_sem_concessao_o_gancho_nao_atua(self):
        c = Consumidor()
        texto = "Oi! Tudo certo com o pedido 11937?"
        ok, info, pend = self._enviar(texto, c, lambda: None)
        obs = {"ok": ok, "codigo": info.get("codigo"), "bloqueado": info.get("bloqueado"), "pegos": len(c.pegos), "simulados": SIMULADOS}
        T.registrar("T-5", {"concessao": None}, "sem ISIS_AE_CONCESSAO nada muda no transporte", obs, "OBSERVADO")
        self.assertNotEqual(info.get("codigo"), "AE_REVALIDACAO_PRE_TRANSPORTE", obs)


if __name__ == "__main__":
    unittest.main(verbosity=2)
