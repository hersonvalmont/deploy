#!/usr/bin/python3
"""AE-V1.0: o remetente oficial REAL (staging) nas modalidades operacional (B) e confirmado (A), com gateway simulado.
Só no sandbox. Reaproveita o estado sintético da suíte de cenários."""
import json
import os
import sqlite3
import subprocess
import sys
import unittest
from pathlib import Path

import test_ae_v1_cenarios as T  # recusa fora do sandbox

ae, r1 = T.ae, T.r1
RUNNER = str(Path(__file__).with_name("ae_remetente_runner.py"))
CALLS = Path("/tmp/ae_gw_calls.jsonl")


def chamadas():
    return [json.loads(l) for l in CALLS.read_text().splitlines()] if CALLS.exists() else []


def remetente(args, gateway="ok", env_extra=None):
    env = {k: v for k, v in os.environ.items() if k not in ae.AMBIENTE_PROIBIDO}
    env.update({"AE_GATEWAY": gateway, "AE_HOMOLOGAR": next(iter(ae.ESCOPOS_HOMOLOGADOS), ""), "AE_JANELA_INTEGRAL": "1", "AE_NOITE": "0", **(env_extra or {})})
    p = subprocess.run([sys.executable, RUNNER] + args, capture_output=True, text=True, timeout=120, env=env, cwd="/root/.openclaw/workspace")
    linhas = [l for l in p.stdout.strip().splitlines() if l.startswith("{")]
    try:
        res = json.loads(linhas[-1]) if linhas else {}
    except ValueError:
        res = {}
    return p.returncode, res, (p.stdout + p.stderr)[-1500:]


def ledger():
    if not Path(r1.LEDGER).exists():
        return [], 0, []
    with sqlite3.connect(r1.LEDGER) as c:
        if not c.execute("select 1 from sqlite_master where name='attempts'").fetchone():
            return [], 0, []
        tent = c.execute("select id,state from attempts").fetchall()
        aprov = c.execute("select count(*) from attempt_approvals").fetchone()[0]
        try:
            ne = c.execute("select attempt_id,motivo,codigo from attempt_nao_envio").fetchall()
        except sqlite3.Error:
            ne = []
    return tent, aprov, ne


def op_args(g):
    return ["--para", T.FORN, "--texto", g["texto"], "--tarefa", str(T.TID), "--r1-direto", "operacional", "--r1-aprovacao-id", g["grant_id"]]


class Remetente(unittest.TestCase):
    def setUp(self):
        T.reset()
        CALLS.unlink(missing_ok=True)
        # Estado próprio do remetente (intenções, fila noturna, travas de destino) também começa limpo em cada cenário.
        import shutil
        for d in list((T.WS / "state").glob("isis_enviar_whatsapp*")) + list((T.WS / "state").glob("isis_noite*")) + list((T.WS / "state").glob("isis_destinatario*")):
            shutil.rmtree(d, ignore_errors=True)

    def _missao(self, **kw):
        pid, _ = T.plano_com_missao(**kw)
        # Trava R5 existente do remetente: só envia por uma tarefa a quem está em "Contatos desta tarefa".
        with sqlite3.connect(T.TASKS) as c:
            T._ins(c, "task_context_refs", {"task_id": T.TID, "ref_type": "whatsapp", "ref_value": T.FORN + "@s.whatsapp.net", "created_at": "2026-12-11 22:00:00"})
        return pid

    def test_r1_operacional_entrega_sem_aprovacao_humana(self):
        pid = self._missao()
        g = ae.emitir_concessao(pid, "cobrar_previsao", T.SLOTS, T.FORN)
        rc, res, saida = remetente(op_args(g))
        tent, aprov, _ne = ledger()
        rastro = ae.rastro_concessao(g["grant_id"])
        rec = ae.reconciliar_tentativa(res.get("r1_attempt") or "", criterio="previsao")
        T.registrar("R-1", {"remetente": "real", "modalidade": "operacional"},
                    "sai uma vez pelo gateway, origem regra_operacional, sem aprovação humana; sem o coletor confirmar, fica para conciliar (não 'entregue', sem reenvio)",
                    {"rc": rc, "res": {k: res.get(k) for k in ("ok", "codigo", "erro", "r1_origem_aprovacao", "aprovacao_humana", "r1_integridade", "veredito_entrega", "nada_enviado")},
                     "gateway": len(chamadas()), "tentativas": tent, "aprovacoes": aprov, "reconciliacao": rec, "rastro": rastro, "saida": saida[-600:]}, "OBSERVADO")
        self.assertEqual(len(chamadas()), 1)
        self.assertIs(res.get("aprovacao_humana"), False)
        self.assertTrue(str(res.get("r1_origem_aprovacao", "")).startswith("regra_operacional:"), res)
        self.assertEqual(aprov, 0)
        self.assertEqual(len(tent), 1)
        self.assertIsNotNone(ae._concessao(g["grant_id"])[10])
        self.assertIn(res.get("veredito_entrega"), ("ENTREGUE", "AGUARDANDO_CONCILIACAO_R1"), res)
        self.assertNotEqual(rec.get("resultado"), "NAO_ENVIADO_COMPROVADO")
        self.assertFalse(rec.get("reenvio_automatico"))
        rc2, res2, saida2 = remetente(op_args(g))
        T.registrar("R-2", {"remetente": "real", "repeticao_da_concessao": True}, "segunda chamada com a mesma concessão não sai",
                    {"rc": rc2, "res": res2, "gateway": len(chamadas())}, "OBSERVADO")
        self.assertFalse(res2.get("ok"))
        self.assertEqual(len(chamadas()), 1)

    def test_r3_bypass_por_ambiente_recusado(self):
        pid = self._missao()
        g = ae.emitir_concessao(pid, "cobrar_previsao", T.SLOTS, T.FORN)
        out = {}
        for var in ("ISIS_IGNORAR_VETO", "ISIS_NOITE_LIBERADO", "ISIS_COMO_VALMONT", "ISIS_CONVERSA_LIDA", "ISIS_GUARD_SEM_R7B"):
            rc, res, _s = remetente(op_args(g), env_extra={var: "1"})
            out[var] = [res.get("codigo"), res.get("erro")]
            self.assertFalse(res.get("ok"), var)
        rc, res, _s = remetente(op_args(g) + ["--dry-run"])
        out["--dry-run"] = [res.get("codigo"), res.get("erro")]
        self.assertFalse(res.get("ok"))
        rc, res, _s = remetente(op_args(g) + ["--como-valmont"])
        out["--como-valmont"] = [res.get("codigo"), res.get("erro")]
        self.assertFalse(res.get("ok"))
        for extra in (["--citar", "1"], ["--mencionar", "Fornecedor"], ["--liberado-retido"], ["--retorno-de", T.OUTRO + "@s.whatsapp.net"],
                      ["--baloes-aprovados", json.dumps([g["texto"]], ensure_ascii=False)], ["--arquivo", "/etc/hostname"],
                      ["--conversa-lida"], ["--manter-tratamento"]):
            rc, res, _s = remetente(op_args(g) + extra)
            out[extra[0]] = [res.get("codigo"), res.get("erro")]
            self.assertFalse(res.get("ok"), extra)
        T.registrar("R-3", {"tentativas_de_contorno": list(out)}, "nenhuma variável de ambiente, modo especial, anexo, menção, citação, balões, retorno, liberação de retido ou desligamento de proteção passa pela modalidade operacional",
                    {"respostas": out, "gateway": len(chamadas())}, "OBSERVADO")
        self.assertEqual(len(chamadas()), 0)
        self.assertIsNone(ae._concessao(g["grant_id"])[10])

    def test_r4_revogada_depois_da_concessao(self):
        pid = self._missao()
        g = ae.emitir_concessao(pid, "cobrar_previsao", T.SLOTS, T.FORN)
        msg_ref = "wa:REVOGAREM0001"
        T.msg(T.agora_ms(1), "outbound", T.owner_chat(), "REVOGAREM0001", "Ísis, cancela a cobrança da pizza")
        ae.revogar_missao(pid, msg_ref, "titular cancelou a cobrança")
        rc, res, saida = remetente(op_args(g))
        T.registrar("R-4", {"revogacao": "entre a concessão e o remetente"}, "nada sai; concessão não consumida",
                    {"res": res, "gateway": len(chamadas()), "consumida": ae._concessao(g["grant_id"])[10]}, "OBSERVADO")
        self.assertFalse(res.get("ok"))
        self.assertEqual(len(chamadas()), 0)
        self.assertIsNone(ae._concessao(g["grant_id"])[10])

    def test_r5_texto_trocado(self):
        pid = self._missao()
        g = ae.emitir_concessao(pid, "cobrar_previsao", T.SLOTS, T.FORN)
        args = op_args(g)
        args[3] = g["texto"] + " Pode me mandar o Pix?"
        rc, res, _s = remetente(args)
        T.registrar("R-5", {"texto": "diferente do concedido"}, "nada sai", {"res": res, "gateway": len(chamadas())}, "OBSERVADO")
        self.assertFalse(res.get("ok"))
        self.assertEqual(len(chamadas()), 0)

    def test_r6_modo_off_e_rollback(self):
        pid = self._missao()
        g = ae.emitir_concessao(pid, "cobrar_previsao", T.SLOTS, T.FORN)
        ae.definir_modo("off")
        rc, res, _s = remetente(op_args(g))
        T.registrar("R-6", {"modo": "off"}, "modalidade operacional indisponível; nada sai", {"res": res, "gateway": len(chamadas())}, "OBSERVADO")
        self.assertFalse(res.get("ok"))
        self.assertEqual(len(chamadas()), 0)

    def test_r7_modalidade_a_recusa_do_gateway_e_nova_versao(self):
        self._missao(homologar=False)
        texto = "Oi! Como está o pedido 11937?"
        rc0, prev, s0 = remetente(["--para", T.FORN, "--texto", texto, "--tarefa", str(T.TID), "--r1-direto", "previa", "--dry-run"])
        aid = prev.get("r1_aprovacao_id") or prev.get("aprovacao_id") or prev.get("approval_id")
        if not aid:
            aid = r1.save_preview(T.FORN, T.TID, [texto])
        rc, res, saida = remetente(["--para", T.FORN, "--texto", texto, "--tarefa", str(T.TID), "--r1-direto", "confirmado", "--r1-aprovacao-id", aid], gateway="agenda")
        tent, aprov, ne = ledger()
        try:
            sem_homologacao = r1.save_preview(T.FORN, T.TID, [texto])
        except ValueError as e:
            sem_homologacao = "recusada: " + str(e)[:80]
        ae.REEMISSAO_R1_HOMOLOGADA = True  # só neste processo de teste; em produção depende de decisão específica do Valmont
        nova = None
        try:
            nova = r1.save_preview(T.FORN, T.TID, [texto])
        except ValueError as e:
            nova = "recusada: " + str(e)[:80]
        finally:
            ae.REEMISSAO_R1_HOMOLOGADA = False
        T.registrar("R-7", {"remetente": "real", "modalidade": "A", "gateway": "AGENDA_PRE_ENVIO_BLOQUEADO"},
                    "não enviado comprovado com motivo; sem homologação nada de nova versão; com homologação, nova versão da prévia (exige nova confirmação literal pelo protocolo R1)",
                    {"previa": {k: prev.get(k) for k in ("ok", "codigo")}, "res": {k: res.get(k) for k in ("ok", "codigo", "codigo_origem", "erro", "nada_enviado")},
                     "tentativas": tent, "aprovacoes": aprov, "nao_envio": ne, "sem_homologacao": sem_homologacao, "nova_versao": nova, "saida": saida[-600:]}, "OBSERVADO")
        self.assertFalse(res.get("ok"))
        self.assertEqual(len(chamadas()), 1)
        self.assertTrue(ne and ne[0][1] == "RECUSADO_PRE_TRANSPORTE", (ne, saida))
        self.assertTrue(str(sem_homologacao).startswith("recusada"), sem_homologacao)
        self.assertTrue(isinstance(nova, str) and len(nova) == 32 and nova != aid, nova)

    def test_r8_operacional_nao_fica_retida_na_noite(self):
        pid = self._missao()
        g = ae.emitir_concessao(pid, "cobrar_previsao", T.SLOTS, T.FORN)
        rc, res, saida = remetente(op_args(g), env_extra={"AE_NOITE": "1"})
        import isis_noite
        try:
            itens = isis_noite._ler().get("itens", {})
        except Exception:
            itens = {}
        T.registrar("R-8", {"trava_noturna": "ativa"}, "modalidade B recusa em vez de reter (a fila noturna reenviaria sem a concessão)",
                    {"res": {k: res.get(k) for k in ("ok", "codigo", "erro", "retencao_id")}, "itens_retidos": len(itens), "gateway": len(chamadas()),
                     "consumida": ae._concessao(g["grant_id"])[10]}, "OBSERVADO")
        self.assertFalse(res.get("ok"))
        self.assertIsNone(res.get("retencao_id"))
        self.assertEqual(len(itens), 0)
        self.assertEqual(len(chamadas()), 0)
        self.assertIsNone(ae._concessao(g["grant_id"])[10])

    def test_r9_recusa_da_autoridade_no_consumo_tem_codigo_proprio(self):
        pid = self._missao()
        g = ae.emitir_concessao(pid, "cobrar_previsao", T.SLOTS, T.FORN)
        T.msg(T.agora_ms(1), "outbound", T.owner_chat(), "CANCELAPOS001", "Ísis, cancela a cobrança da pizza")
        rc, res, saida = remetente(op_args(g))
        T.registrar("R-9", {"decisao_posterior_do_titular": "depois da concessão, sem revogação formal"},
                    "a revalidação dentro da trava recusa; código próprio (não é falha do registro R1); nada consumido, nada sai",
                    {"res": {k: res.get(k) for k in ("ok", "codigo", "erro", "nada_enviado")}, "gateway": len(chamadas()),
                     "consumida": ae._concessao(g["grant_id"])[10], "saida": saida[-400:]}, "OBSERVADO")
        self.assertFalse(res.get("ok"))
        self.assertEqual(res.get("codigo"), "AE_CONCESSAO_RECUSADA", res)
        self.assertEqual(len(chamadas()), 0)
        self.assertIsNone(ae._concessao(g["grant_id"])[10])

    def test_r10_reserva_r1_falha_depois_do_consumo(self):
        pid = self._missao()
        g = ae.emitir_concessao(pid, "cobrar_previsao", T.SLOTS, T.FORN)
        r1.reserve("pendenteA0001", T.TID, T.FORN, g["parts"])  # mesmo texto ainda pendente de uma tentativa anterior
        rc, res, saida = remetente(op_args(g))
        hist = ae._historico_concessoes(plano_id=pid)
        incertas = ae._tentativas_incertas(hist)
        T.registrar("R-10", {"reserva_r1": "recusada depois do consumo (tentativa anterior não conciliada)"},
                    "nada sai; concessão consumida e marcada sem envio; a ausência do registro R1 prova o não envio e não há bloqueio permanente",
                    {"res": {k: res.get(k) for k in ("ok", "codigo", "erro", "nada_enviado")}, "gateway": len(chamadas()),
                     "historico": [list(h) for h in hist], "incertas": incertas, "saida": saida[-400:]}, "OBSERVADO")
        self.assertFalse(res.get("ok"))
        self.assertEqual(res.get("codigo"), "R1_LEDGER_INDISPONIVEL", res)
        self.assertEqual(len(chamadas()), 0)
        self.assertIsNotNone(ae._concessao(g["grant_id"])[10])
        self.assertEqual(hist[0][4], "reserva_r1_falhou", hist)
        self.assertEqual(incertas, [])

    # R-11 a R-13 (devolução GPT, AE-07): evento logo depois do consumo, antes da reserva e do transporte
    def _janela(self, injecao, rotulo):
        pid = self._missao()
        g = ae.emitir_concessao(pid, "cobrar_previsao", T.SLOTS, T.FORN)
        rc, res, saida = remetente(op_args(g), env_extra={"AE_INJETAR": injecao, "AE_INJ_PLANO": pid})
        tent, _aprov, ne = ledger()
        att = res.get("r1_attempt") or (tent[0][0] if tent else "")
        rec = ae.reconciliar_tentativa(att)
        incertas = ae._tentativas_incertas(ae._historico_concessoes(plano_id=pid))
        obs = {"res": {k: res.get(k) for k in ("ok", "codigo", "erro", "nada_enviado")}, "gateway": len(chamadas()), "tentativas": tent, "nao_envio": ne,
               "reconciliacao": rec.get("resultado"), "consumida": ae._concessao(g["grant_id"])[10] is not None, "incertas": incertas, "saida": saida[-300:]}
        T.registrar(rotulo, {"injecao": injecao, "momento": "depois do consumo, antes da reserva R1 e do transporte"},
                    "revalidação tardia recusa: nada sai, tentativa NAO_ENVIADO comprovada, concessão consumida (não restaurada), sem incerteza pendurada", obs, "OBSERVADO")
        self.assertFalse(res.get("ok"))
        self.assertEqual(res.get("codigo"), "AE_REVALIDACAO_PRE_TRANSPORTE", (res, saida[-600:]))
        self.assertEqual(len(chamadas()), 0)
        self.assertEqual(rec["resultado"], "NAO_ENVIADO_COMPROVADO", rec)
        self.assertTrue(obs["consumida"])
        self.assertEqual(incertas, [])
        return obs

    def test_r11_revogacao_depois_do_consumo(self):
        self._janela("revoga_apos_consumo", "R-11")

    def test_r12_resposta_do_destinatario_depois_do_consumo(self):
        self._janela("resposta_apos_consumo", "R-12")

    def test_r13_titular_cancela_depois_do_consumo(self):
        self._janela("titular_cancela_apos_consumo", "R-13")

    # R-14 (AE-07): janela residual medida (evento DEPOIS de todas as travas, dentro do gateway simulado)
    def test_r14_janela_residual_no_transporte(self):
        pid = self._missao()
        g = ae.emitir_concessao(pid, "cobrar_previsao", T.SLOTS, T.FORN)
        rc, res, saida = remetente(op_args(g), env_extra={"AE_INJETAR": "revoga_no_transporte", "AE_INJ_PLANO": pid})
        depois = ae.emitir_concessao(pid, "cobrar_previsao", T.SLOTS, T.FORN)
        tent, _aprov, _ne = ledger()
        obs = {"res": {k: res.get(k) for k in ("ok", "codigo", "nada_enviado")}, "gateway": len(chamadas()), "tentativas": tent,
               "nova_concessao_apos_revogar": {k: depois.get(k) for k in ("ok", "motivos")}}
        T.registrar("R-14", {"injecao": "revogação dentro do gateway, depois de todas as travas"},
                    "janela residual: a mensagem já publicada sai uma vez; nenhum reenvio; depois da revogação nenhuma nova concessão",
                    obs, "OBSERVADO")
        self.assertEqual(len(chamadas()), 1)
        self.assertFalse(depois["ok"])
        self.assertTrue(any("revogada" in x for x in depois.get("motivos", [])), depois)

    # R-15 (AE-07): concorrência na janela, duas concessões distintas para a mesma rota em paralelo
    def test_r15_duas_concessoes_em_paralelo_no_remetente(self):
        import concurrent.futures as cf
        pid = self._missao()
        g1 = ae.emitir_concessao(pid, "cobrar_previsao", T.SLOTS, T.FORN)
        g2 = ae.emitir_concessao(pid, "cobrar_previsao", T.SLOTS, T.FORN)
        self.assertTrue(g1["ok"] and g2["ok"], (g1, g2))
        with cf.ThreadPoolExecutor(2) as ex:
            rs = list(ex.map(lambda g: remetente(op_args(g)), (g1, g2)))
        codigos = sorted(str(r[1].get("codigo")) for r in rs)
        obs = {"codigos": codigos, "ok": [r[1].get("ok") for r in rs], "gateway": len(chamadas())}
        T.registrar("R-15", {"concessoes": 2, "processos": 2, "rota": "mesma"}, "no máximo uma sai; a outra é recusada antes do transporte", obs, "OBSERVADO")
        self.assertLessEqual(len(chamadas()), 1, obs)
        # A que saiu fica para conciliar (o coletor do sandbox não confirma, como em R-1); a outra é recusada explicitamente.
        self.assertTrue(any(r[1].get("ok") is False for r in rs), obs)
        recusas = {"BALOES_RECONCILIAR", "AE_CONCESSAO_RECUSADA", "AE_REVALIDACAO_PRE_TRANSPORTE", "R1_PREVIA_DIRETA"}
        for r in rs:
            if r[1].get("ok") is False:
                self.assertIn(r[1].get("codigo"), recusas, obs)
        # Cada transmissão corresponde a exatamente um processo que ficou para conciliar; nenhum reenvio.
        self.assertEqual(sum(1 for r in rs if r[1].get("codigo") == "R1_CONCILIAR"), len(chamadas()), obs)


    # R-16 (segunda verificação, TESTES_INFRA-7 item 2, AUT-08): exceção na revalidação dentro do gancho REAL do remetente
    def test_r16_falha_da_revalidacao_no_modo_ativo_recusa_e_preserva_a_previa(self):
        self._missao(homologar=False)   # modo ativo
        texto = "Oi! Como está o pedido 11937?"
        aid = r1.save_preview(T.FORN, T.TID, [texto])
        rc, res, saida = remetente(["--para", T.FORN, "--texto", texto, "--tarefa", str(T.TID), "--r1-direto", "confirmado", "--r1-aprovacao-id", aid],
                                   env_extra={"AE_PRE_CONSUMO_FALHA": "1"})
        try:
            r1.load_preview(T.FORN, T.TID, texto, expected_id=aid)
            previa = "preservada"
        except Exception as e:
            previa = "perdida: " + str(e)[:80]
        tent, aprov, _ne = ledger()
        T.registrar("R-16", {"modo": "ativo", "modalidade": "confirmado", "revalidacao": "exceção"},
                    "recusa com AE_REVALIDACAO_INDISPONIVEL, nada sai, prévia preservada, nenhuma tentativa no livro R1",
                    {"res": {k: res.get(k) for k in ("ok", "codigo", "erro", "nada_enviado", "previa_preservada")}, "gateway": len(chamadas()),
                     "previa": previa, "tentativas": tent, "aprovacoes": aprov, "saida": saida[-400:]}, "OBSERVADO")
        self.assertFalse(res.get("ok"), (res, saida))
        self.assertEqual(res.get("codigo"), "AE_REVALIDACAO_INDISPONIVEL", (res, saida))
        self.assertEqual(len(chamadas()), 0)
        self.assertEqual(previa, "preservada")
        self.assertEqual(tent, [])

    # R-17 (segunda verificação, TESTES_INFRA-7 item 2, AUT-08): missão revogada e emissão da prévia desconhecida = recusa
    def test_r17_missao_revogada_com_emissao_da_previa_desconhecida(self):
        pid = self._missao(homologar=False)
        texto = "Oi! Como está o pedido 11937?"
        ae.revogar_missao(pid, "wa:REVOGA170001", "titular encerrou a cobrança")
        desconhecida = ae.pre_consumo(destino=T.FORN, tarefa=T.TID, texto=texto, modalidade="confirmado", aprovacao_id="0" * 32)
        aid = r1.save_preview(T.FORN, T.TID, [texto])   # prévia emitida DEPOIS da revogação: momento conhecido e posterior
        posterior = ae.pre_consumo(destino=T.FORN, tarefa=T.TID, texto=texto, modalidade="confirmado", aprovacao_id=aid)
        T.registrar("R-17", {"missao": "revogada", "previa": ["emissão desconhecida", "emitida depois da revogação"]},
                    "emissão desconhecida recusa com MISSAO_REVOGADA; prévia emitida depois da revogação não é recusada por ela",
                    {"desconhecida": desconhecida, "posterior": posterior}, "OBSERVADO")
        self.assertFalse(desconhecida["ok"], desconhecida)
        self.assertEqual(desconhecida.get("codigo"), "MISSAO_REVOGADA", desconhecida)
        self.assertNotIn("MISSAO_REVOGADA", [f["codigo"] for f in posterior.get("falhas", [])], posterior)

if __name__ == "__main__":
    unittest.main()
