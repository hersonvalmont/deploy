"""Testes automatizados do motor (unidade + cenários negativos sintéticos).
Rodam num banco TEMPORÁRIO (nunca no banco do motor nem na fonte). Sem rede.
Uso: PYTHONPATH=tools python3 -m unittest isis_engelinhas_intelligence.tests.test_motor -v
"""
import ast
import hashlib
import json
import os
import re
import tempfile
import unittest

TMP = tempfile.mkdtemp(prefix="isis_ei_test_")
os.environ["ISIS_EI_STATE"] = TMP
os.environ["ISIS_EI_DB"] = os.path.join(TMP, "teste.sqlite3")

from isis_engelinhas_intelligence import alerts, claims, config, correlate, db, extract, imports, textnorm as tn  # noqa: E402

# Isolamento também quando a suíte roda por 'cli testes' (config já importado com os caminhos reais):
# todo caminho de escrita do motor passa a apontar para o diretório temporário.
config.STATE = TMP
config.DB_PATH = os.environ["ISIS_EI_DB"]
config.IMPORTS_DIR = os.path.join(TMP, "imports")
assert config.STATE.startswith(tempfile.gettempdir()), "testes nunca escrevem no estado real do motor"

PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCOPE = "engelinhas"


class Fixture:
    def __init__(self, name):
        self.path = os.path.join(TMP, name + ".sqlite3")
        self.c = db.connect(self.path)
        self.n = 0

    def msg(self, ts, author, text="", doc=None, avail=None, author_status="confirmado_pushname", doc_sha=None, reply_to=None):
        self.n += 1
        oid = 900000 + self.n
        ms = int(__import__("datetime").datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=__import__("datetime").timezone.utc).timestamp() * 1000)
        avail = avail or ts
        mid_s = f"MSG{oid}"
        cur = self.c.execute("""INSERT INTO source_message(scope, origin, origin_row_id, message_id, chat_jid, author_key, author_name, author_status,
                text_original, quoted_message_id, media_type, ts_ms, ts_event_utc, available_at_utc, first_ingested_utc, updated_utc, fingerprint)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                             (SCOPE, "teste", oid, mid_s, "x@g.us", author, author if author_status != "desconhecido" else None, author_status,
                              text, reply_to, "document" if doc else None, ms, ts, avail, avail, avail, hashlib.sha1(f"{oid}{text}".encode()).hexdigest()))
        sid = cur.lastrowid
        if doc:
            sha = doc_sha or hashlib.sha256(doc.encode()).hexdigest()
            r = self.c.execute("SELECT id FROM source_document WHERE sha256=?", (sha,)).fetchone()
            if r:
                did = r[0]
            else:
                did = self.c.execute("""INSERT INTO source_document(sha256, mime, kind, read_status, first_seen_utc, updated_utc)
                                        VALUES(?,?,?,?,?,?)""", (sha, "application/pdf", "pdf", "extraida", avail, avail)).lastrowid
            # como o extrator real: unidades de texto por ocorrência (disponibilidade da mensagem que trouxe o arquivo)
            self.c.execute("""INSERT INTO text_unit(scope, source_message_id, document_id, page_no, unit_kind, method, method_version, text,
                              quality, available_at_utc, created_utc) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                           (SCOPE, sid, did, 1, "documento", "pdf_nativo", "pdf-test", doc, "[]", avail, avail))
            self.c.execute("""INSERT INTO document_occurrence(source_message_id, document_id, availability, checked_utc)
                              VALUES(?,?,?,?)""", (sid, did, "disponivel", avail))
        self.c.commit()
        return oid

    def build(self, cutoff=None):
        extract.build_message_units(self.c, SCOPE)
        claims.run(self.c, SCOPE)
        self.c.commit()
        return correlate.compute(self.c, config.load(), SCOPE, cutoff)


def boleto(benef, valor, venc, linha="23790.12345 60000.123456 12345.678901 1 12340000123456"):
    return f"Beneficiário: {benef}\nVencimento: {venc}\nValor do Documento: {valor}\nLinha digitável {linha}\nPAGÁVEL EM QUALQUER BANCO"


def ted(fav, valor, data, aut):
    return (f"Comprovante TED\nFavorecido: {fav}\nData da Transferência: {data}\nValor a Transferir: {valor}\n"
            f"Autenticação: {aut}\nNúmero de Controle: {aut[:8]}")


def ops_with(res, oid):
    return [o for o in res["operacoes"] if any(int(e["origem_id"]) == oid for e in o["evidencias"])]


class T01Unidades(unittest.TestCase):
    def test_valores_em_centavos(self):
        self.assertEqual(tn.parse_amount("69.000,00")[0], 6900000)
        self.assertEqual(tn.parse_amount("12.345,67")[0], 1234567)
        self.assertIsNone(tn.parse_amount("5,226")[0])  # ambíguo: não inventa
        self.assertEqual(tn.fmt_brl(7037034), "R$ 70.370,34")
        self.assertEqual(1234567 + 2345678 + 3456789, 7037034)
        self.assertEqual(7037034 - 6900000, 137034)

    def test_mascaramento(self):
        out = tn.mask_bank_data("Conta Origem 48151-6 agência: 0001 chave pix: 48151377000178 CPF 123.456.789-09")
        self.assertNotIn("48151-6", out)
        self.assertNotIn("48151377000178", out)
        self.assertNotIn("123.456.789", out)

    def test_redacao_segredo(self):
        t, hit = tn.redact_secrets("senha: Abc12345 do portal")
        self.assertTrue(hit)
        self.assertNotIn("Abc12345", t)


class T02Negativos(unittest.TestCase):
    def test_mesmo_valor_duas_operacoes(self):
        f = Fixture("mesmo_valor")
        a = f.msg("2026-10-01T13:00:00Z", "Autor Financeiro", doc=boleto("ALFA PECAS LTDA", "2.345,67", "05/10/2026"))
        b = f.msg("2026-11-20T13:00:00Z", "Autor Financeiro", doc=boleto("BETA SERVICOS LTDA", "2.345,67", "25/11/2026",
                                                                linha="34191.09008 61234.567890 12345.678901 2 99990000234567"))
        res = f.build()
        self.assertNotEqual(ops_with(res, a)[0]["id"], ops_with(res, b)[0]["id"])

    def test_mesmo_fornecedor_duas_faturas(self):
        f = Fixture("mesmo_fornecedor")
        a = f.msg("2026-10-01T13:00:00Z", "Autor Financeiro", doc=boleto("GAMA TRANSPORTES LTDA", "1.111,11", "10/10/2026"))
        b = f.msg("2026-10-01T13:05:00Z", "Autor Compras", doc=boleto("GAMA TRANSPORTES LTDA", "2.222,22", "10/10/2026",
                                                                   linha="34191.09008 61234.567890 12345.678901 2 99990000222222"))
        res = f.build()
        self.assertNotEqual(ops_with(res, a)[0]["id"], ops_with(res, b)[0]["id"], "dois boletos do mesmo fornecedor não podem fundir")

    def test_pdf_duplicado_reenvio(self):
        f = Fixture("pdf_dup")
        doc = boleto("DELTA LTDA", "3.333,33", "12/10/2026")
        a = f.msg("2026-10-02T13:00:00Z", "Autor Financeiro", doc=doc)
        b = f.msg("2026-10-03T13:00:00Z", "Autor Compras", doc=doc)  # mesmo arquivo (mesmo SHA)
        res = f.build()
        op = ops_with(res, a)[0]
        self.assertEqual(op["id"], ops_with(res, b)[0]["id"])
        self.assertEqual(len([cp for cp in op["componentes"] if cp["valor_minor"] == 333333]), 1, "sem dupla contagem")

    def test_ted_outra_moeda_nao_casa(self):
        f = Fixture("outra_moeda")
        a = f.msg("2026-10-05T13:00:00Z", "Autor Compras", doc="PROFORMA INVOICE\nInvoice No: 99-ABC-1\nTotal: USD 5,000.00\nBeneficiary: OMEGA CO., LTD")
        b = f.msg("2026-10-06T13:00:00Z", "Autor Financeiro", doc=ted("BANCO XYZ", "5.000,00", "06/10/2026", "AAAA.BBBB.CCCC.DDDD"))
        res = f.build()
        self.assertNotEqual(ops_with(res, a)[0]["id"], ops_with(res, b)[0]["id"], "USD 5.000 não é R$ 5.000")

    def test_instrucao_sem_comprovante(self):
        f = Fixture("instr")
        a = f.msg("2026-10-07T13:00:00Z", "Autor Compras", "pode pagar hoje R$ 3.210,55 para o fornecedor Zeta")
        res = f.build()
        regras = [x["regra"] for x in ops_with(res, a)[0]["achados"]]
        self.assertIn("instrucao_sem_comprovante", regras)

    def test_cancelamento_contraditorio(self):
        f = Fixture("cancel")
        a = f.msg("2026-10-08T13:00:00Z", "Autor Compras", "pagar R$ 4.321,09 da Kappa hoje")
        f.msg("2026-10-08T13:01:00Z", "Autor Compras", "não pague, cancela esse de R$ 4.321,09")
        res = f.build()
        regras = [x["regra"] for x in ops_with(res, a)[0]["achados"]]
        self.assertIn("instrucao_contraditoria", regras)

    def test_mensagem_sem_autor(self):
        f = Fixture("sem_autor")
        a = f.msg("2026-10-09T13:00:00Z", "?", "transferir R$ 7.654,32 amanhã", author_status="desconhecido")
        res = f.build()
        self.assertTrue(ops_with(res, a), "mensagem sem autor identificado ainda é contabilizada")
        blob = json.dumps(res, ensure_ascii=False)
        self.assertNotIn("culpa", blob.lower())

    def test_referencia_incompleta_nao_e_identidade(self):
        f = Fixture("ref_incompleta")
        a = f.msg("2026-10-10T13:00:00Z", "Autor Compras", doc="PROFORMA INVOICE\nInvoice No: 4821377-12-I-3\nTotal: USD 1,000.00")
        b = f.msg("2026-12-01T13:00:00Z", "Autor Financeiro", doc="COMMERCIAL INVOICE\nInvoice No: 4821377\nTotal: USD 2,000.00")
        res = f.build()
        self.assertNotEqual(ops_with(res, a)[0]["id"], ops_with(res, b)[0]["id"])

    def test_pagamento_duplicado_potencial(self):
        f = Fixture("duplicado")
        a = f.msg("2026-10-11T13:00:00Z", "Autor Financeiro", doc=ted("EPSILON LTDA", "9.876,54", "11/10/2026", "1111.2222.3333.4444"))
        f.msg("2026-10-11T15:00:00Z", "Autor Financeiro", doc=ted("EPSILON LTDA", "9.876,54", "11/10/2026", "5555.6666.7777.8888"))
        res = f.build()
        regras = [x["regra"] for o in ops_with(res, a) for x in o["achados"]]
        self.assertIn("pagamento_duplicado_potencial", regras)

    def test_corte_temporal(self):
        f = Fixture("temporal")
        a = f.msg("2026-09-21T13:00:00Z", "Autor Compras", "coloque essa TED de R$ 12.345,67 hoje", avail="2026-09-22T10:00:00Z")
        f.msg("2026-12-11T13:00:00Z", "Autor Financeiro", doc=ted("BANCO R", "12.345,67", "21/09/2026", "9999.8888.7777.6666"))
        before = f.build("2026-09-30T00:00:00Z")
        self.assertTrue(all(not cp["situacao"]["transferencia_comprovada"] for o in ops_with(before, a) for cp in o["componentes"]),
                        "comprovante recebido em dezembro não pode aparecer no corte de setembro")
        early = f.build("2026-09-21T23:00:00Z")
        self.assertFalse(ops_with(early, a), "mensagem disponível só em 22/09 não existe no corte de 21/09")
        after = f.build()
        self.assertTrue(any(cp["situacao"]["transferencia_comprovada"] for o in ops_with(after, a) for cp in o["componentes"]))

    def test_idempotencia(self):
        f = Fixture("idem")
        f.msg("2026-10-12T13:00:00Z", "Autor Financeiro", doc=boleto("ETA LTDA", "1.234,56", "20/10/2026"))
        r1 = json.dumps(f.build("2026-12-01T00:00:00Z"), sort_keys=True, default=str)
        r2 = json.dumps(f.build("2026-12-01T00:00:00Z"), sort_keys=True, default=str)
        self.assertEqual(hashlib.sha256(r1.encode()).hexdigest(), hashlib.sha256(r2.encode()).hexdigest())


class T04TiposDocumento(unittest.TestCase):
    def _tipos(self, f, oid):
        return {r[0] for r in f.c.execute("""SELECT cl.role FROM claim cl JOIN source_message s ON s.id=cl.source_message_id
                                            WHERE s.origin_row_id=? AND cl.field='tipo_documento'""", (oid,))}

    def test_guia_e_boleto_com_qr_pix_nao_sao_comprovante(self):
        f = Fixture("tipos")
        darf = f.msg("2026-10-16T13:00:00Z", "Autor Financeiro", doc=("Documento de Arrecadação de Receitas Federais\nCNPJ 48.151.377/0001-78\n"
                     "Data de Vencimento 20/10/2026\nValor Total do Documento 1.111,11\nPague com o Pix qrCode PIX\nAutenticação Mecânica"))
        bol = f.msg("2026-10-16T13:01:00Z", "Autor Financeiro", doc=("COBRANÇA\nRECIBO DO PAGADOR Autenticação Mecânica\nBeneficiário MU LTDA\n"
                    "Representação numérica: 00191.11111 22222.333332 44444.555559 3 16350000010946\nqrCode PIX\nValor 109,46"))
        pix = f.msg("2026-10-16T13:02:00Z", "Autor Financeiro", doc=("Comprovante de Pix\nValor R$ 222,22\nFavorecido NU LTDA\n"
                    "ID da transação E00000000202610161302abcdef12345"))
        f.build()
        self.assertIn("guia_tributo", self._tipos(f, darf))
        self.assertIn("boleto", self._tipos(f, bol))
        self.assertIn("comprovante_pix", self._tipos(f, pix))
        self.assertNotIn("comprovante_pix", self._tipos(f, darf) | self._tipos(f, bol))

    def test_valor_em_milhar_e_conta_negativa(self):
        f = Fixture("milhar")
        k = f.msg("2026-10-19T13:00:00Z", "Autor Financeiro", "para sexta tem R$ 127k previsto")
        n = f.msg("2026-10-19T14:00:00Z", "Autor Financeiro", "Conta esta negativa R$ 6.700")
        res = f.build()
        vk = [(r[0], r[1]) for r in f.c.execute("""SELECT cl.role, cl.amount_minor FROM claim cl JOIN source_message s ON s.id=cl.source_message_id
                                                  WHERE s.origin_row_id=? AND cl.field='valor'""", (k,))]
        self.assertEqual(vk, [("valor_aproximado", 12700000)], "127k = R$ 127.000 aproximado, nunca R$ 127,00")
        self.assertEqual(ops_with(res, k), [])
        self.assertEqual(ops_with(res, n), [], "saldo negativo não é operação")

    def test_captura_de_lista_omie_e_colecao(self):
        f = Fixture("lista")
        li = f.msg("2026-10-18T13:00:00Z", "Autor Financeiro", doc=("Contas a Pagar O Incluir Importar Planilha Q Monitoramento\n"
                   "Arraste uma ou mais colunas aqui para agrupar\nXI LTDA 18/10/2026 R$ 1.111,11\nFGTS 18/10/2026 R$ 2.222,22\n"
                   "PI LTDA 18/10/2026 R$ 3.333,33"))
        res = f.build()
        self.assertIn("lista_titulos_erp", self._tipos(f, li))
        self.assertEqual(ops_with(res, li), [], "lista sozinha não cria operação; só corrobora")

    def test_saldo_bancario_nao_vira_operacao_e_saldo_de_fornecedor_sim(self):
        f = Fixture("saldo")
        sb = f.msg("2026-10-17T13:00:00Z", "Autor Financeiro", "PDC de 17/10 a 20/10... saldo de R$ 12.345,67 no banco.")
        sf = f.msg("2026-10-17T14:00:00Z", "Autor Financeiro", "pagar hoje o saldo de US$ 7.868,70 da proforma da Omicron")
        res = f.build()
        roles = {r[0] for r in f.c.execute("""SELECT cl.role FROM claim cl JOIN source_message s ON s.id=cl.source_message_id
                                             WHERE s.origin_row_id=? AND cl.field='valor'""", (sb,))}
        self.assertEqual(roles, {"saldo_bancario"})
        self.assertEqual(ops_with(res, sb), [], "saldo bancário não é operação")
        roles_f = {r[0] for r in f.c.execute("""SELECT cl.role FROM claim cl JOIN source_message s ON s.id=cl.source_message_id
                                               WHERE s.origin_row_id=? AND cl.field='valor'""", (sf,))}
        self.assertNotIn("saldo_bancario", roles_f)


class T03SombraEImportacao(unittest.TestCase):
    def test_alertas_sombra_dedupe_e_backfill(self):
        f = Fixture("alertas")
        f.msg("2026-10-13T13:00:00Z", "Autor Compras", "pagar R$ 5.555,55 da Teta hoje")
        f.msg("2026-10-13T13:01:00Z", "Autor Compras", "não pague, cancela o de R$ 5.555,55")
        f.build()
        cfg = config.load()
        correlate.run(f.c, cfg, SCOPE)
        s1 = alerts.run(f.c, cfg, SCOPE, backfill=True)
        self.assertEqual(s1["enviados"], 0)
        self.assertGreaterEqual(s1["suprimidos_backfill"], 1)
        s2 = alerts.run(f.c, cfg, SCOPE, backfill=False)
        self.assertEqual(s2["novos"], 0, "sem mudança material: não gera novo candidato")
        self.assertEqual(cfg["alertas"]["modo"], "sombra")

    def test_alerta_retroativo_por_troca_de_regra_e_novo_por_fato_novo(self):
        f = Fixture("retro")
        f.msg("2026-10-15T13:00:00Z", "Autor Compras", "pagar R$ 4.444,44 da Kapa hoje")
        f.msg("2026-10-15T13:01:00Z", "Autor Compras", "não pague, cancela o de R$ 4.444,44")
        f.build()
        cfg = config.load()
        correlate.run(f.c, cfg, SCOPE)
        alerts.run(f.c, cfg, SCOPE, backfill=True)
        op = f.c.execute("SELECT id FROM operation WHERE scope=? AND superseded_by IS NULL LIMIT 1", (SCOPE,)).fetchone()[0]
        now = db.now_utc()
        # simula achado criado por NOVA VERSÃO DE REGRA, sem evidência nova na operação
        f.c.execute("""INSERT INTO finding(id, scope, operation_id, rule_id, rule_version, kind, materiality, title, detail_json,
                       proposed_action, state, first_seen_utc, updated_utc, knowledge_cutoff_utc, fingerprint)
                       VALUES('F-TESTE-RETRO',?,?,'regra_nova','v-teste','lacuna','acao_necessaria','Achado de regra nova','{}',NULL,'aberto',?,?,?,'fp1')""",
                    (SCOPE, op, now, now, now))
        f.c.commit()
        s1 = alerts.run(f.c, cfg, SCOPE, backfill=False)
        self.assertEqual(s1["novos"], 0, "troca de regra sem fato novo não vira alerta")
        self.assertGreaterEqual(s1["suprimidos_retroativos"], 1)
        # fato novo (evidência disponível depois da última execução) vira candidato
        f.msg("2030-01-02T13:00:00Z", "Autor Compras", "pagar R$ 3.333,33 da Lambda hoje", avail="2030-01-02T13:00:00Z")
        f.msg("2030-01-02T13:01:00Z", "Autor Compras", "não pague, cancela o de R$ 3.333,33", avail="2030-01-02T13:01:00Z")
        f.build()
        correlate.run(f.c, cfg, SCOPE)
        s2 = alerts.run(f.c, cfg, SCOPE, backfill=False)
        self.assertGreaterEqual(s2["novos"], 1)
        self.assertEqual(s2["enviados"], 0)
        lb = alerts.rebaseline(f.c, cfg, SCOPE)
        vivos = f.c.execute("SELECT count(*) FROM alert_candidate WHERE state IN ('sombra','sombra_atualizado') AND level<>'critico'").fetchone()[0]
        self.assertEqual(vivos, 0)
        self.assertGreaterEqual(lb["rebaixados_para_retroativo"], 1)

    def test_importacao_extrato_e_conciliacao(self):
        f = Fixture("import")
        a = f.msg("2026-10-14T13:00:00Z", "Autor Financeiro", doc=ted("IOTA LTDA", "8.765,43", "14/10/2026", "ABCD.EF01.2345.6789"))
        os.makedirs(config.IMPORTS_DIR, exist_ok=True)
        p = os.path.join(config.IMPORTS_DIR, "extrato_teste.ofx")
        with open(p, "w") as fh:
            fh.write("<OFX><ACCTID>481516<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20261014<TRNAMT>-8765.43<FITID>X1<NAME>TED IOTA</STMTTRN></OFX>")
        r = imports.importar(f.c, SCOPE, p, "extrato_ofx")
        self.assertEqual(r["linhas"], 1)
        self.assertEqual(imports.importar(f.c, SCOPE, p, "extrato_ofx")["status"], "ja_importado")
        with self.assertRaises(PermissionError):
            imports.importar(f.c, SCOPE, "/etc/hostname", "extrato_csv")
        res = f.build()
        cp = ops_with(res, a)[0]["componentes"][0]
        self.assertTrue(cp["situacao"]["conciliado"])
        acct = f.c.execute("SELECT account_masked FROM import_file").fetchone()[0]
        self.assertNotIn("1923", acct)


class T04ZeroInferencia(unittest.TestCase):
    PROIBIDOS = ("requests", "urllib", "httpx", "aiohttp", "socket", "http.client", "anthropic", "openai", "groq",
                 "isis_llm", "wa_audio_transcriber", "isis_alerta_critico", "isis_atencao", "smtplib", "paramiko")

    def test_sem_imports_de_rede_ou_llm(self):
        for fn in os.listdir(PKG):
            if not fn.endswith(".py"):
                continue
            with open(os.path.join(PKG, fn), encoding="utf-8") as fh:
                tree = ast.parse(fh.read())
            for node in ast.walk(tree):
                names = []
                if isinstance(node, ast.Import):
                    names = [n.name for n in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    names = [node.module]
                for n in names:
                    self.assertFalse(any(n == p or n.startswith(p + ".") for p in self.PROIBIDOS), f"{fn} importa {n}")

    def test_sem_chamadas_a_cli_externa(self):
        for fn in os.listdir(PKG):
            if fn.endswith(".py"):
                with open(os.path.join(PKG, fn), encoding="utf-8") as fh:
                    src = fh.read()
                self.assertIsNone(re.search(r"['\"](claude|curl|wget|ollama)['\"]", src), f"{fn} chama CLI externa")
                self.assertNotIn("api.groq.com", src)
                self.assertNotIn("api.anthropic.com", src)
                self.assertNotIn("api.openai.com", src)


if __name__ == "__main__":
    unittest.main()
