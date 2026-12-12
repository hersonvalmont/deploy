"""Homologação R1 de mídia (12/12/2026, #2535): aprovação nativa de arquivo, isolada.

Bancos temporários, transporte e provedor simulados: nada sai, nada toca o estado de produção.
Cobre: aprovação válida, expirada, divergente (destino, tarefa, legenda, bytes, nome) e reutilizada,
integridade SHA-256, destinatário, vínculo com a tarefa e não duplicação no transporte.
"""
import base64, hashlib, json, os, tempfile, time, unittest
from pathlib import Path
import isis_r1_native as N
import isis_r1_integridade_v1 as R

D = "5534999990001"          # destino fictício
D_OUTRO = "5534999990002"
TASK = 2535
T = "Bom dia! Segue a guia de teste, sem valor real."


def b64(b):
    return base64.b64encode(hashlib.sha256(b).digest()).decode()


class R1MidiaHomologacao(unittest.TestCase):
    def setUp(self):
        os.environ["ISIS_SEM_ENVIO"] = "1"
        self.tmp = tempfile.TemporaryDirectory(); self.d = Path(self.tmp.name)
        self.f = self.d / "DAS_TESTE.pdf"; self.f.write_bytes(b"%PDF-1.4 fixture homologacao r1")
        self.p = self.d / "previews.sqlite3"; self.l = self.d / "ledger.sqlite3"
        self.m = N.make_manifest(T, media=str(self.f), file_name="DAS_TESTE.pdf")

    def tearDown(self):
        self.tmp.cleanup()

    # --- aprovação válida --------------------------------------------------------------
    def test_valida_confirma_e_consome_uma_vez(self):
        aid = N.save(D, TASK, self.m, path=self.p)
        self.assertRegex(aid, r"^[a-f0-9]{32}$")
        self.assertEqual(N.save(D, TASK, self.m, path=self.p), aid, "mesma prévia viva devolve o mesmo ID (sem versão paralela)")
        self.assertTrue(N.confirm(aid, D, TASK, self.m, path=self.p))                 # checagem sem consumir
        self.assertFalse(N.claimed(aid, D, TASK, self.m, path=self.p))
        self.assertTrue(N.confirm(aid, D, TASK, self.m, path=self.p, consume=True))   # consumo único
        self.assertTrue(N.claimed(aid, D, TASK, self.m, path=self.p))

    # --- expirada ---------------------------------------------------------------------
    def test_expirada_recusada(self):
        t0 = time.time()
        aid = N.save(D, TASK, self.m, path=self.p, now=t0)
        self.assertTrue(N.confirm(aid, D, TASK, self.m, path=self.p, now=t0 + 1799))
        with self.assertRaises(ValueError):
            N.confirm(aid, D, TASK, self.m, path=self.p, now=t0 + 1801, consume=True)
        self.assertFalse(N.claimed(aid, D, TASK, self.m, path=self.p))

    # --- divergente -------------------------------------------------------------------
    def test_divergente_recusada_em_cada_dimensao(self):
        aid = N.save(D, TASK, self.m, path=self.p)
        f2 = self.d / "OUTRO.pdf"; f2.write_bytes(b"%PDF-1.4 outro conteudo")
        casos = {
            "destino": (D_OUTRO, TASK, self.m),
            "tarefa": (D, TASK + 1, self.m),
            "sem_tarefa": (D, 0, self.m),
            "legenda": (D, TASK, N.make_manifest(T.replace("guia", "guia nova"), media=str(self.f), file_name="DAS_TESTE.pdf")),
            "bytes": (D, TASK, N.make_manifest(T, media=str(f2), file_name="DAS_TESTE.pdf")),
            "nome": (D, TASK, N.make_manifest(T, media=str(self.f), file_name="OUTRO_NOME.pdf")),
        }
        for nome, (dest, task, man) in casos.items():
            with self.subTest(nome):
                with self.assertRaises(ValueError):
                    N.confirm(aid, dest, task, man, path=self.p, consume=True)
        with self.assertRaises(ValueError):
            N.confirm("0" * 32, D, TASK, self.m, path=self.p)                          # ID inexistente
        self.assertTrue(N.confirm(aid, D, TASK, self.m, path=self.p), "tentativas divergentes não consomem a prévia certa")

    # --- reutilizada --------------------------------------------------------------------
    def test_reutilizada_recusada_e_sem_nova_versao_paralela(self):
        aid = N.save(D, TASK, self.m, path=self.p)
        N.confirm(aid, D, TASK, self.m, path=self.p, consume=True)
        with self.assertRaises(ValueError):
            N.confirm(aid, D, TASK, self.m, path=self.p, consume=True)
        with self.assertRaises(ValueError):
            N.save(D, TASK, self.m, path=self.p)   # mesma prévia já consumida dentro da validade: não renasce

    # --- integridade SHA-256 ---------------------------------------------------------------
    def test_sha256_do_arquivo_e_troca_de_bytes_depois_da_previa(self):
        self.assertEqual(self.m["file"]["hash"], hashlib.sha256(self.f.read_bytes()).hexdigest())
        aid = N.save(D, TASK, self.m, path=self.p)
        self.f.write_bytes(b"%PDF-1.4 adulterado depois da previa")           # mesmo caminho, bytes trocados
        m2 = N.make_manifest(T, media=str(self.f), file_name="DAS_TESTE.pdf")
        self.assertNotEqual(m2["file"]["hash"], self.m["file"]["hash"])
        with self.assertRaises(ValueError):
            N.confirm(aid, D, TASK, m2, path=self.p, consume=True)
        # recibo: hash nativo diferente do aprovado vira DIVERGENCIA_ARQUIVO
        raw = json.dumps({"message": {"documentMessage": {"fileSha256": b64(b"%PDF-1.4 adulterado depois da previa"), "fileName": "DAS_TESTE.pdf", "caption": T}}})
        self.assertEqual(N.native_state(self.m, N.extract(raw, T)), "DIVERGENCIA_ARQUIVO")

    # --- destinatário -------------------------------------------------------------------
    def test_destinatario_forma_canonica_e_divergencia(self):
        aid = N.save(D, TASK, self.m, path=self.p)
        self.assertTrue(N.confirm(aid, "+" + D, TASK, self.m, path=self.p), "+DDI é o mesmo destino canônico")
        self.assertTrue(N.confirm(aid, D + "@s.whatsapp.net", TASK, self.m, path=self.p), "JID do mesmo número é o mesmo destino")
        sem9 = D[:4] + D[5:]
        with self.assertRaises(ValueError):
            N.confirm(aid, sem9, TASK, self.m, path=self.p)   # outra grafia do número: recusa (fail-closed)
        with self.assertRaises(ValueError):
            N.confirm(aid, "120363000000000000@g.us", TASK, self.m, path=self.p)

    # --- transporte: só com aprovação consumida; nunca duplica ----------------------------------
    def test_transporte_exige_aprovacao_consumida_e_nao_duplica(self):
        chamadas = []
        def transporte():
            chamadas.append(1); return True, {"messageId": "fixture-mid"}
        def prova(*a):
            raw = json.dumps({"message": {"documentMessage": {"fileSha256": b64(self.f.read_bytes()), "fileName": "DAS_TESTE.pdf", "caption": T}}})
            agora = int(time.time() * 1000)
            return {"observed": True, "accepted_ms": agora, "ts_ms": agora, "receipt": "ENTREGUE", "device": True, "native": N.extract(raw, T)}
        aid = N.save(D, TASK, self.m, path=self.p)
        # sem aprovação, aprovação de outro destino, ou aprovação ainda não consumida: transporte não roda
        for kw in ({}, {"approval_id": aid, "approval_dest": D_OUTRO}, {"approval_id": aid, "approval_dest": D}):
            ok, info = N.protected_native(transporte, D, T, TASK, self.m, path=self.l, preview_path=self.p, provider=prova, **kw)
            self.assertFalse(ok); self.assertTrue(info.get("nada_enviado")); self.assertEqual(chamadas, [])
        N.confirm(aid, D, TASK, self.m, path=self.p, consume=True)
        # legenda diferente do manifesto aprovado: barrado antes do transporte
        ok, info = N.protected_native(transporte, D, T + "!", TASK, self.m, path=self.l, preview_path=self.p, approval_id=aid, approval_dest=D, provider=prova)
        self.assertFalse(ok); self.assertEqual(info["codigo"], "R1_NATIVE_INVALIDO"); self.assertEqual(chamadas, [])
        # válida: um transporte, integridade comprovada pelo recibo simulado
        ok, info = N.protected_native(transporte, D, T, TASK, self.m, path=self.l, preview_path=self.p, approval_id=aid, approval_dest=D, provider=prova)
        self.assertTrue(ok); self.assertEqual(info["r1_integridade"], "INTEGRO_ENTREGUE"); self.assertEqual(chamadas, [1])
        # repetir a mesma aprovação não gera segundo transporte
        ok2, info2 = N.protected_native(transporte, D, T, TASK, self.m, path=self.l, preview_path=self.p, approval_id=aid, approval_dest=D, provider=prova)
        self.assertFalse(ok2); self.assertEqual(chamadas, [1])


if __name__ == "__main__":
    unittest.main()
