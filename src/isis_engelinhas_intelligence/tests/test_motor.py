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

from isis_engelinhas_intelligence import alerts, claims, config, correlate, db, entities, extract, imports, report, textnorm as tn  # noqa: E402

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
                    "Representação numérica: 00191.11111 22222.333332 44444.555559 3 16350000010496\nqrCode PIX\nValor 104,96"))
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
        self.assertFalse(cp["situacao"].get("conciliado"), "sem conta autorizada para a empresa nada concilia")
        antes = config.DEFAULTS["conciliacao"]["contas_autorizadas"]
        config.DEFAULTS["conciliacao"]["contas_autorizadas"] = {SCOPE: ["****16"]}
        try:
            res = f.build()
        finally:
            config.DEFAULTS["conciliacao"]["contas_autorizadas"] = antes
        cp = ops_with(res, a)[0]["componentes"][0]
        self.assertTrue(cp["situacao"]["conciliado"])
        acct = f.c.execute("SELECT account_masked FROM import_file").fetchone()[0]
        self.assertNotIn("1923", acct)


class T05ConciliacaoEstrita(unittest.TestCase):
    """Testes negativos da conciliação (auditoria V1.1.1): valor coincidente, sozinho, nunca concilia."""

    def setUp(self):
        import copy
        self._conf = copy.deepcopy(config.DEFAULTS["conciliacao"])
        config.DEFAULTS["conciliacao"]["contas_autorizadas"] = {SCOPE: ["****16", "****47"]}

    def tearDown(self):
        config.DEFAULTS["conciliacao"] = self._conf

    def _ofx(self, f, nome, acct, linhas, scope=SCOPE):
        os.makedirs(config.IMPORTS_DIR, exist_ok=True)
        p = os.path.join(config.IMPORTS_DIR, f"{f.path.rsplit('/', 1)[-1]}_{nome}.ofx")
        body = "".join(f"<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>{d}<TRNAMT>{v}<FITID>{fid}<NAME>{n}</STMTTRN>" for d, v, fid, n in linhas)
        with open(p, "w") as fh:
            fh.write(f"<OFX><ACCTID>{acct}{body}</OFX>")
        return imports.importar(f.c, scope, p, "extrato_ofx")

    def _omie(self, f, nome, linhas):
        os.makedirs(config.IMPORTS_DIR, exist_ok=True)
        p = os.path.join(config.IMPORTS_DIR, f"{f.path.rsplit('/', 1)[-1]}_{nome}.csv")
        with open(p, "w") as fh:
            fh.write("Fornecedor;Previsão;Valor da Conta;Situação;Nota Fiscal\n")
            for forn, prev, val, sit, nf in linhas:
                fh.write(f"{forn};{prev};{val};{sit};{nf}\n")
        return imports.importar(f.c, SCOPE, p, "omie_titulos_csv")

    @staticmethod
    def _comp(res, oid, valor):
        return [cp for o in ops_with(res, oid) for cp in o["componentes"] if cp["valor_minor"] == valor]

    def test_a_outra_empresa_outra_conta_mesmo_valor_nao_concilia(self):
        f = Fixture("conc_a")
        a = f.msg("2026-10-14T13:00:00Z", "Autor Financeiro", doc=ted("IOTA LTDA", "8.765,43", "14/10/2026", "ABCD.EF01.2345.6789"))
        r = self._ofx(f, "outra_conta", "554411", [("20261014", "-8765.43", "Y1", "TED IOTA")])
        self.assertEqual(r["status"], "importado_conta_nao_autorizada")
        self._ofx(f, "outra_empresa", "481516", [("20261014", "-8765.43", "Y2", "TED IOTA")], scope="outra_empresa")
        res = f.build()
        cp = self._comp(res, a, 876543)[0]
        self.assertFalse(cp["situacao"].get("conciliado"))
        self.assertFalse(cp.get("conciliacao"))
        self.assertTrue(any("não autorizada" in v["motivo"] for v in cp.get("conciliacao_vetada", [])))
        op = ops_with(res, a)[0]
        self.assertFalse(op["dimensoes"]["integralmente_conciliada"])

    def test_a2_conta_de_origem_do_comprovante_difere(self):
        f = Fixture("conc_a2")
        a = f.msg("2026-10-14T13:00:00Z", "Autor Financeiro",
                  doc=ted("IOTA LTDA", "8.765,43", "14/10/2026", "ABCD.EF01.2345.6789") + "\nConta Origem 48151-6")
        self._ofx(f, "conta47", "998847", [("20261014", "-8765.43", "Y3", "TED IOTA")])
        res = f.build()
        cp = self._comp(res, a, 876543)[0]
        self.assertFalse(cp["situacao"].get("conciliado"))
        self.assertTrue(any("conta de origem" in v["motivo"] for v in cp.get("conciliacao_vetada", [])))

    def test_b_mesma_conta_outra_contraparte_veta(self):
        f = Fixture("conc_b")
        a = f.msg("2026-10-14T13:00:00Z", "Autor Financeiro", doc=ted("IOTA LTDA", "8.765,43", "14/10/2026", "ABCD.EF01.2345.6789"))
        self._ofx(f, "outra_cp", "481516", [("20261014", "-8765.43", "Y4", "TED OMEGA ENGENHARIA")])
        res = f.build()
        cp = self._comp(res, a, 876543)[0]
        self.assertFalse(cp["situacao"].get("conciliado"))
        self.assertTrue(any("contraparte" in v["motivo"] for v in cp.get("conciliacao_vetada", [])))

    def test_c_duas_linhas_iguais_sem_contraparte_ficam_candidatas(self):
        f = Fixture("conc_c")
        a = f.msg("2026-10-14T13:00:00Z", "Autor Financeiro", doc=ted("IOTA LTDA", "8.765,43", "14/10/2026", "ABCD.EF01.2345.6789"))
        self._ofx(f, "duas", "481516", [("20261014", "-8765.43", "Y5", "PIX ENVIADO"), ("20261014", "-8765.43", "Y6", "PIX ENVIADO")])
        res = f.build()
        cp = self._comp(res, a, 876543)[0]
        self.assertFalse(cp["situacao"].get("conciliado"))
        self.assertEqual(len(cp.get("conciliacao_candidatas", [])), 2)
        op = ops_with(res, a)[0]
        self.assertIn("conciliacao_ambigua", [g["tipo"] for g in op["lacunas"]])

    def test_d_titulo_omie_de_outra_contraparte_nao_baixa(self):
        f = Fixture("conc_d")
        a = f.msg("2026-10-10T13:00:00Z", "Autor Financeiro", doc=("Contas a Pagar\nFornecedor: IOTA LTDA\nCategoria: Serviços\n"
                                                         "Previsão de Pagamento: 14/10/2026\nValor da Conta: 8.765,43"))
        self._omie(f, "outra_cp", [("OMEGA ENGENHARIA LTDA", "14/10/2026", "8.765,43", "Pago", "")])
        res = f.build()
        cps = self._comp(res, a, 876543)
        self.assertTrue(cps and cps[0]["papel"] == "titulo_erp", cps)
        self.assertFalse(cps[0]["situacao"].get("baixado"))
        self.assertFalse(cps[0].get("conciliacao"))

    def test_e_titulo_omie_mesma_contraparte_data_distante_nao_casa(self):
        f = Fixture("conc_e")
        a = f.msg("2026-10-10T13:00:00Z", "Autor Financeiro", doc=("Contas a Pagar\nFornecedor: IOTA LTDA\nCategoria: Serviços\n"
                                                         "Previsão de Pagamento: 14/10/2026\nValor da Conta: 8.765,43"))
        self._omie(f, "data_longe", [("IOTA LTDA", "13/11/2026", "8.765,43", "Pago", "")])
        res = f.build()
        cp = self._comp(res, a, 876543)[0]
        self.assertFalse(cp["situacao"].get("baixado"))
        self.assertTrue(any("previsão" in v["motivo"] for v in cp.get("conciliacao_vetada", [])))

    def test_f_um_lancamento_dois_componentes_iguais_fica_ambiguo(self):
        f = Fixture("conc_f")
        a = f.msg("2026-10-14T13:00:00Z", "Autor Financeiro", doc=ted("IOTA LTDA", "8.765,43", "14/10/2026", "ABCD.EF01.2345.6789"))
        b = f.msg("2026-10-14T15:00:00Z", "Autor Compras", doc=ted("IOTA LTDA", "8.765,43", "14/10/2026", "WXYZ.9876.5432.1000"))
        self._ofx(f, "um", "481516", [("20261014", "-8765.43", "Y7", "TED IOTA")])
        res = f.build()
        cps = self._comp(res, a, 876543) + [cp for cp in self._comp(res, b, 876543) if cp not in self._comp(res, a, 876543)]
        conc = [cp for cp in cps if cp["situacao"].get("conciliado")]
        if len(cps) >= 2:
            self.assertEqual(conc, [], "um lançamento não pode conciliar dois componentes iguais")
            self.assertTrue(all(cp.get("conciliacao_candidatas") for cp in cps))
        else:
            self.assertLessEqual(len(conc), 1)

    def test_g_sentido_credito_contra_pagamento_veta(self):
        f = Fixture("conc_g")
        a = f.msg("2026-10-14T13:00:00Z", "Autor Financeiro", doc=ted("IOTA LTDA", "8.765,43", "14/10/2026", "ABCD.EF01.2345.6789"))
        self._ofx(f, "credito", "481516", [("20261014", "8765.43", "Y8", "TED IOTA")])
        res = f.build()
        cp = self._comp(res, a, 876543)[0]
        self.assertFalse(cp["situacao"].get("conciliado"))
        self.assertTrue(any("sentido" in v["motivo"] for v in cp.get("conciliacao_vetada", [])))

    def test_g2_data_fora_da_janela_veta(self):
        f = Fixture("conc_g2")
        a = f.msg("2026-10-14T13:00:00Z", "Autor Financeiro", doc=ted("IOTA LTDA", "8.765,43", "14/10/2026", "ABCD.EF01.2345.6789"))
        self._ofx(f, "longe", "481516", [("20261030", "-8765.43", "Y9", "TED IOTA")])
        res = f.build()
        cp = self._comp(res, a, 876543)[0]
        self.assertFalse(cp["situacao"].get("conciliado"))

    def test_h_controle_positivo_extrato_e_omie(self):
        f = Fixture("conc_h")
        a = f.msg("2026-10-14T13:00:00Z", "Autor Financeiro", doc=ted("IOTA LTDA", "8.765,43", "14/10/2026", "ABCD.EF01.2345.6789"))
        t = f.msg("2026-10-10T13:00:00Z", "Autor Financeiro", doc=("Contas a Pagar\nFornecedor: KAPPA LTDA\nCategoria: Serviços\n"
                                                         "Previsão de Pagamento: 20/10/2026\nValor da Conta: 1.234,56"))
        self._ofx(f, "ok", "481516", [("20261014", "-8765.43", "Y10", "TED IOTA")])
        self._omie(f, "ok", [("KAPPA LTDA", "20/10/2026", "1.234,56", "Pago", "")])
        res = f.build()
        cp = self._comp(res, a, 876543)[0]
        self.assertTrue(cp["situacao"]["conciliado"])
        self.assertIn("conta autorizada da empresa", cp["conciliacao"][0]["criterios"])
        tc = self._comp(res, t, 123456)[0]
        self.assertTrue(tc["situacao"].get("baixado"), tc)
        self.assertEqual(res["estatisticas"]["conciliacao"]["conciliados"], 1)
        self.assertEqual(res["estatisticas"]["conciliacao"]["titulos_confirmados"], 1)


def _cl(i, unit, field, role, value, span):
    return {"id": i, "text_unit_id": unit, "field": field, "role": role, "value_norm": value, "span_start": span, "status": "extraida"}


class T06Entidades(unittest.TestCase):
    """Resolução de entidades: só com evidência; alias candidato nunca vira identidade; nada é inventado."""
    X, Y, Z = "11222333000181", "11444777000161", "90517263000165"

    def _res(self, rows):
        cl = {}
        for r in rows:
            cl.setdefault(r["text_unit_id"], []).append(r)
        return entities.resolve(cl, own_cnpj=set())

    def test_a_cnpj_ligado_ao_nome_no_mesmo_documento(self):
        r = self._res([_cl(1, 1, "parte", "beneficiario", "alfa locacoes", 0), _cl(2, 1, "cnpj", "cnpj", self.X, 40)])
        pj = [e for e in r["entidades"] if e["cnpj"] == self.X]
        self.assertEqual(len(pj), 1)
        self.assertEqual(pj[0]["canonical_name"], "alfa locacoes")
        self.assertEqual(r["nome_para_entidade"]["alfa locacoes"], pj[0]["id"])
        self.assertEqual(r["cnpj_nome"][self.X], "alfa locacoes")
        self.assertTrue(any(a["status"] == "confirmado_cnpj" and a["alias_norm"] == "alfa locacoes" for a in r["aliases"]))

    def test_b_lista_com_varios_cnpjs_nao_liga_nome(self):
        rows = [_cl(1, 7, "parte", "fornecedor", "joao pereira", 0), _cl(2, 7, "cnpj", "cnpj", self.X, 30),
                _cl(3, 7, "parte", "fornecedor", "beta transportes", 200), _cl(4, 7, "cnpj", "cnpj", self.Y, 230),
                _cl(5, 7, "cnpj", "cnpj", self.Z, 400), _cl(6, 7, "parte", "fornecedor", "gama pecas", 430)]
        r = self._res(rows)
        for e in r["entidades"]:
            if e["cnpj"]:
                self.assertTrue(e["canonical_name"].startswith("CNPJ "), e)
        self.assertEqual(r["cnpj_nome"], {})

    def test_c_alias_candidato_nao_funde_entidades(self):
        r = self._res([_cl(1, 1, "parte", "fornecedor", "omegasul apoio adm", 0),
                       _cl(2, 2, "parte", "fornecedor", "omegasul apoio administrativo", 0)])
        a, b = r["nome_para_entidade"]["omegasul apoio adm"], r["nome_para_entidade"]["omegasul apoio administrativo"]
        self.assertNotEqual(a, b, "grafia parecida sem CNPJ não pode virar a mesma entidade")
        self.assertTrue(any(x["status"] == "candidato_grafia" for x in r["aliases"]))
        self.assertTrue(any(x["kind"] == "possivel_mesma_contraparte" for x in r["ambiguidades"]))

    def test_d_palavra_distintiva_diferente_nao_gera_candidato(self):
        r = self._res([_cl(1, 1, "parte", "fornecedor", "aurora usina fotovoltaica primeira spe", 0),
                       _cl(2, 2, "parte", "fornecedor", "aurora usina fotovoltaica segunda spe", 0),
                       _cl(3, 3, "parte", "fornecedor", "prefeitura municipal vale sereno", 0),
                       _cl(4, 4, "parte", "fornecedor", "prefeitura municipal monte alvorada", 0)])
        self.assertEqual([x for x in r["ambiguidades"] if x["kind"] == "possivel_mesma_contraparte"], [])

    def test_e_nome_com_dois_cnpjs_e_ambiguo(self):
        r = self._res([_cl(1, 1, "parte", "fornecedor", "tetra controladoria", 0), _cl(2, 1, "cnpj", "cnpj", self.X, 30),
                       _cl(3, 2, "parte", "fornecedor", "tetra controladoria", 0), _cl(4, 2, "cnpj", "cnpj", self.Y, 30)])
        self.assertTrue(any(x["kind"] == "nome_com_varios_cnpj" for x in r["ambiguidades"]))
        self.assertIsNone(r["nome_para_entidade"]["tetra controladoria"])
        self.assertNotIn(self.X, r["cnpj_nome"])
        self.assertNotIn(self.Y, r["cnpj_nome"])

    def test_f_banco_nao_vira_contraparte_por_cnpj(self):
        r = self._res([_cl(1, 1, "parte", "favorecido", "banco sicoob", 0), _cl(2, 1, "cnpj", "cnpj", self.Z, 30)])
        self.assertNotIn(self.Z, r["cnpj_nome"])

    def test_g_persistencia_idempotente_e_historico_da_fila(self):
        fx = Fixture("t06g")
        fx.msg("2026-11-03T12:00:00Z", "Autora Comercial", doc=boleto("ALFA LOCACOES LTDA\nCNPJ: 11.222.333/0001-81", "R$ 1.234,56", "10/11/2026"))
        fx.msg("2026-11-04T12:00:00Z", "Autora Comercial", doc=boleto("OMEGASUL APOIO ADM", "R$ 777,10", "12/11/2026"))
        fx.msg("2026-11-05T12:00:00Z", "Autora Comercial", doc=boleto("OMEGASUL APOIO ADMINISTRATIVO", "R$ 888,20", "13/11/2026"))
        extract.build_message_units(fx.c, SCOPE)
        claims.run(fx.c, SCOPE)
        fx.c.commit()
        s1 = correlate.run(fx.c, config.load(), SCOPE)
        e1 = fx.c.execute("SELECT id, kind, canonical_name, cnpj FROM entity WHERE scope=? ORDER BY id", (SCOPE,)).fetchall()
        q1 = fx.c.execute("SELECT id, kind, state, created_utc FROM ambiguity_queue WHERE scope=? ORDER BY id", (SCOPE,)).fetchall()
        self.assertTrue(any(r["cnpj"] == self.X and r["canonical_name"] == "alfa locacoes" for r in e1), [dict(r) for r in e1])
        self.assertTrue(any(r["kind"] == "possivel_mesma_contraparte" for r in q1))
        self.assertGreater(fx.c.execute("SELECT COUNT(*) FROM alias").fetchone()[0], 0)
        s2 = correlate.run(fx.c, config.load(), SCOPE)
        e2 = fx.c.execute("SELECT id, kind, canonical_name, cnpj FROM entity WHERE scope=? ORDER BY id", (SCOPE,)).fetchall()
        q2 = fx.c.execute("SELECT id, kind, state, created_utc FROM ambiguity_queue WHERE scope=? ORDER BY id", (SCOPE,)).fetchall()
        self.assertEqual([tuple(r) for r in e1], [tuple(r) for r in e2])
        self.assertEqual([tuple(r) for r in q1], [tuple(r) for r in q2], "fila preserva id e created_utc entre recálculos")
        self.assertEqual(s1["entidades"]["ambiguidades_abertas"], s2["entidades"]["ambiguidades_abertas"])
        op = [o for o in correlate.compute(fx.c, config.load(), SCOPE)["operacoes"] if "ALFA" in o["titulo"]]
        self.assertTrue(op and any(e.get("cnpj") == "11.222.333/0001-81" for e in op[0]["entidades"]), op and op[0]["entidades"])


class T07RelatorioExecutivo(unittest.TestCase):
    """Relatório reconstrói a operação (composição, cronologia, estados, impacto, ações), é determinístico com corte,
    não cita autores e não associa item de lista por valor isolado."""

    def test_reconstrucao_executiva_deterministica(self):
        fx = Fixture("t07")
        fx.msg("2026-11-03T12:00:00Z", "Fulano Autor", doc=boleto("KAPPA PECAS LTDA", "R$ 4.321,09", "10/11/2026"))
        fx.msg("2026-11-03T12:01:00Z", "Fulano Autor", "pagar esse boleto da KAPPA hoje")
        fx.msg("2026-11-04T12:00:00Z", "Beltrana Autora", doc=ted("KAPPA PECAS LTDA", "R$ 4.321,09", "04/11/2026", "AB12CD34EF56GH78"))
        fx.msg("2026-11-05T12:00:00Z", "Beltrana Autora", doc=(
            "Situação: A vencer | Fornecedor (Nome Fantasia): OMEGA SERVICOS | Previsão de Pagamento: 20/11/2026 | Valor da Conta: R$ 4.321,09\n"
            "Situação: A vencer | Fornecedor (Nome Fantasia): SIGMA LTDA | Previsão de Pagamento: 21/11/2026 | Valor da Conta: R$ 980,00\n"
            "Total: R$ 5.301,09"))
        extract.build_message_units(fx.c, SCOPE)
        claims.run(fx.c, SCOPE)
        fx.c.commit()
        correlate.run(fx.c, config.load(), SCOPE)
        d1 = report.build(fx.c, SCOPE, "semanal", ate="2026-11-06T00:00:00Z")
        d2 = report.build(fx.c, SCOPE, "semanal", ate="2026-11-06T00:00:00Z")
        self.assertEqual(json.dumps(d1, sort_keys=True), json.dumps(d2, sort_keys=True), "mesmo corte => mesmo relatório")
        rc = [r for r in d1["reconstrucoes"] if "KAPPA" in r["titulo"]]
        self.assertTrue(rc, [r["titulo"] for r in d1["reconstrucoes"]])
        r = rc[0]
        for k in ("composicao", "cronologia", "mudancas_de_estado", "evidencias", "divergencias", "impacto", "limitacoes", "acoes_necessarias"):
            self.assertIn(k, r)
        self.assertTrue(any(cp["valor"] == "R$ 4.321,09" for cp in r["composicao"]))
        self.assertTrue(any("transferência comprovada" in x["estado"] for x in r["mudancas_de_estado"]))
        self.assertTrue(all(e["data_do_fato"] is None or len(e["data_do_fato"]) == 10 for e in r["cronologia"]))
        md = report.to_markdown(d1)
        for sec in ("Resumo executivo", "Reconstruções executivas", "Obrigações vistas só em listas", "Cobertura documental", "Limitações"):
            self.assertIn(sec, md)
        self.assertNotIn("Fulano", md)
        self.assertNotIn("Beltrana", md)
        # item de lista com o mesmo valor e outra contraparte não é ligado à operação da KAPPA nem some do relatório
        itens = [i for x in d1["obrigacoes_em_listas"] for i in x["itens_sem_operacao"]]
        self.assertTrue(any(i["valor"] == "R$ 4.321,09" and "omega" in i["contraparte_na_linha"] and not i["operacoes"] for i in itens), itens)
        self.assertFalse(any("5.301,09" in i["valor"] for i in itens), "linha de total não é obrigação")


class T08ValorIsoladoEmColecao(unittest.TestCase):
    """Linha de planilha/lista com o mesmo valor e sem contraparte na linha: candidata_valor, nunca evidência de identidade."""

    def test_linha_de_planilha_so_por_valor_nao_consolida_nem_muda_estado(self):
        fx = Fixture("t08")
        b = fx.msg("2026-11-10T12:00:00Z", "Fulano", doc=boleto("ZETA FERRAGENS LTDA", "R$ 7.777,77", "20/11/2026"))
        p = fx.msg("2026-11-11T12:00:00Z", "Fulano", doc=("Posição diária de caixa\nData Descrição Valor\n"
                                                         "20/11/2026 Pagamentos diversos R$ 7.777,77\n21/11/2026 Folha R$ 1.000,00\n"
                                                         "Saldo final R$ 9.999,99"))
        res = fx.build()
        ops = ops_with(res, b)
        self.assertEqual(len(ops), 1)
        op = ops[0]
        ev = {int(e["origem_id"]): e["forca"] for e in op["evidencias"]}
        self.assertEqual(ev.get(b), "forte")
        self.assertIn(ev.get(p), (None, "candidata_valor"), "valor coincidente em coleção não é evidência media/forte")
        self.assertEqual(op["status"], "provisoria", "candidata_valor não conta para consolidar")
        cps = [cp for cp in op["componentes"] if cp["valor_minor"] == 777777]
        self.assertTrue(cps)
        for cp in cps:
            self.assertEqual(cp["previsto_em_planilha"], [], "linha sem contraparte não muda estado")
            self.assertFalse(cp["situacao"]["lancado"])
            self.assertFalse(cp["situacao"]["transferencia_comprovada"])
            niveis = {x["nivel"] for x in cp["evidencias"] if x["tipo"].endswith("_item")}
            self.assertTrue(niveis <= {"colecao_so_valor"}, niveis)


class T09RegrasDaAmostraCega(unittest.TestCase):
    """Padrões de erro achados na amostra cega 1 (regras gerais, nenhuma específica de caso)."""

    def _op_ids(self, res, oid):
        return {o["id"] for o in res["operacoes"] if any(int(e["origem_id"]) == oid and e["forca"] == "forte" for e in o["evidencias"])}

    def test_a_boletos_com_linha_digitavel_diferente_nao_fundem(self):
        fx = Fixture("t09a")
        b1 = fx.msg("2026-07-10T12:00:00Z", "Fulano", doc=boleto("LUMEN ADMINISTRADORA CONSORCIOS LTDA", "R$ 654,32", "20/07/2026",
                                                               "03397.07077 12121.343433 56565.787878 4 15130000065432"))
        b2 = fx.msg("2026-07-10T12:00:30Z", "Fulano", doc=boleto("LUMEN ADMINISTRADORA CONSORCIOS LTDA", "R$ 654,32", "20/07/2026",
                                                               "03397.07077 12121.343433 98989.101013 1 15130000065432"))
        res = fx.build()
        o1, o2 = self._op_ids(res, b1), self._op_ids(res, b2)
        self.assertTrue(o1 and o2)
        self.assertFalse(o1 & o2, "mesmo valor, vencimento e emissor, mas cotas/linhas diferentes: documentos distintos")

    def test_b_comprovante_em_lote_nao_funde_guias_entre_si(self):
        fx = Fixture("t09b")
        g1 = fx.msg("2026-08-18T12:00:00Z", "Fulano", doc=("Documento de Arrecadação Estadual - DAE\nTrimestre/Ano Referência 1º TRIMESTRE/2025\n"
                                                         "Vencimento 18/08/2026\nValor Total R$ 387,31\nTaxa de fiscalização"))
        g2 = fx.msg("2026-08-18T12:00:20Z", "Fulano", doc=("Documento de Arrecadação Estadual - DAE\nTrimestre/Ano Referência 2º TRIMESTRE/2025\n"
                                                         "Vencimento 18/08/2026\nValor Total R$ 377,30\nTaxa de fiscalização"))
        lt = fx.msg("2026-08-18T12:30:00Z", "Fulano", doc=(
            "Comprovante\nPagamento com Código de Barras em Lote\nTributos\nNúmero de Controle: 7100000001\nData do Pagamento: 18/08/2026\n"
            "Valor Total (R$): 387,31\nAutenticação Eletrônica: A1B2.C3D4.E5F6.0718.293A.4B5C.6D7E.8F90\nTributos\n"
            "Número de Controle: 7100000002\nData do Pagamento: 18/08/2026\nValor Total (R$): 377,30\n"
            "Autenticação Eletrônica: 0F1E.2D3C.4B5A.6978.8796.A5B4.C3D2.E1F0"))
        res = fx.build()
        o1, o2 = self._op_ids(res, g1), self._op_ids(res, g2)
        self.assertTrue(o1 and o2)
        self.assertFalse(o1 & o2, "o lote não pode servir de ponte entre guias de períodos diferentes")
        self.assertFalse(self._op_ids(res, lt), "comprovante em lote é coleção, não objeto de uma operação")

    def test_c_mensagem_sobre_recorrencia_nao_entra_na_parcela(self):
        fx = Fixture("t09c")
        t = fx.msg("2026-11-19T12:00:00Z", "Fulano", doc=ted("ZEPHYR LOCACOES LTDA", "R$ 20.000,00", "19/11/2026", "AB12CD34EF56GH78"))
        r = fx.msg("2026-12-04T12:00:00Z", "Fulano", "Aproveitando, da ZEPHYR LOCACOES. Continua lançando mensalmente o aluguel R$ 20.000,00 ?")
        res = fx.build()
        self.assertFalse(self._op_ids(res, t) & self._op_ids(res, r), "a série/contrato não é a parcela de novembro")

    def test_d_contexto_incompativel_nao_se_liga_e_controle_positivo(self):
        fx = Fixture("t09d")
        b = fx.msg("2026-10-02T14:00:00Z", "Fulano", doc=boleto("GAMMA PECAS LTDA", "R$ 3.000,55", "02/10/2026"))
        p = fx.msg("2026-10-02T14:00:20Z", "Fulano", "Pagar")
        h = fx.msg("2026-10-02T14:01:00Z", "Fulano", "Já lancei no banco", doc=(
            "Autorizações Vencimento Tipo Estado Valor\n02/10/2026 Transferências Pendente R$ 4.560,00\n"
            "02/10/2026 Transferências Pendente R$ 4.187,57\n02/10/2026 Pagamentos Pendente R$ 3.996,48"))
        res = fx.build()
        op = [o for o in res["operacoes"] if any(int(e["origem_id"]) == b for e in o["evidencias"])][0]
        ev = {int(e["origem_id"]): e["forca"] for e in op["evidencias"]}
        self.assertEqual(ev.get(p), "contexto", "instrução curta logo após o boleto é contexto dele")
        self.assertNotIn(h, ev, "tela com outros valores não é contexto do boleto (a declaração refere-se à tela)")

    def test_e_tabela_de_teds_em_imagem_e_colecao(self):
        fx = Fixture("t09e")
        li = fx.msg("2026-11-19T15:00:00Z", "Fulano", doc=(
            "TED Outra OMEGA LTDA 19/11/2026 R$ 3.000,00\nTED Outra DELTA COMERCIO LTDA 19/11/2026 R$ 20.000,00\n"
            "TED Outra SIGMA SERVICOS LTDA 19/11/2026 R$ 2.450,00\nTED Outra KAPPA LTDA 19/11/2026 R$ 10.000,00\n"
            "TED Outra RHO LTDA 19/11/2026 R$ 5.250,00"))
        res = fx.build()
        self.assertFalse(self._op_ids(res, li), "lista de transferências a várias contrapartes não é uma operação")


class T10ContextoPorProximidade(unittest.TestCase):
    """corr-1.1.4 (amostra 2): proximidade temporal ou rajada não comprova identidade; lista não é contexto de uma obrigação."""

    def _ev(self, res, oid_forte):
        op = [o for o in res["operacoes"] if any(int(e["origem_id"]) == oid_forte and e["forca"] == "forte" for e in o["evidencias"])][0]
        return op, {int(e["origem_id"]): e["forca"] for e in op["evidencias"]}

    def test_a_rajada_com_assunto_proprio_fica_candidata_e_nao_muda_estado(self):
        fx = Fixture("t10a")
        b = fx.msg("2026-10-05T14:00:00Z", "Fulano", doc=boleto("OMICRON PECAS LTDA", "R$ 1.234,56", "05/10/2026"))
        p = fx.msg("2026-10-05T14:00:20Z", "Fulano", "Pagar só depois da vistoria")
        res = fx.build()
        op, ev = self._ev(res, b)
        self.assertEqual(ev.get(p), "contexto_candidato", "assunto próprio sem nada em comum: proximidade não comprova")
        for cp in op["componentes"]:
            self.assertFalse(cp["situacao"]["instruido"], "vínculo candidato não muda estado")
        self.assertEqual(op["status"], "provisoria", "vínculo candidato não conta para consolidar")

    def test_b_instrucao_referencialmente_vazia_continua_contexto(self):
        fx = Fixture("t10b")
        b = fx.msg("2026-10-06T14:00:00Z", "Fulano", doc=boleto("OMICRON PECAS LTDA", "R$ 2.345,67", "06/10/2026"))
        p = fx.msg("2026-10-06T14:00:20Z", "Fulano", "Coloque essa TED")
        res = fx.build()
        _op, ev = self._ev(res, b)
        self.assertEqual(ev.get(p), "contexto", "forma conjugada de verbo de rotina não é assunto próprio")

    def test_c_lista_com_instrucao_plural_nao_e_contexto_de_obrigacao_unica(self):
        fx = Fixture("t10c")
        li = fx.msg("2026-10-07T14:00:00Z", "Beltrano", "Lance estes todos", doc=(
            "TED Outra OMEGA LTDA 07/10/2026 R$ 3.000,00\nTED Outra DELTA COMERCIO LTDA 07/10/2026 R$ 20.000,00\n"
            "TED Outra SIGMA SERVICOS LTDA 07/10/2026 R$ 2.450,00\nTED Outra KAPPA LTDA 07/10/2026 R$ 10.000,00"))
        b = fx.msg("2026-10-07T14:02:00Z", "Fulano", doc=boleto("PSI FERRAGENS LTDA", "R$ 3.000,00", "07/10/2026"))
        res = fx.build()
        _op, ev = self._ev(res, b)
        self.assertNotIn(li, ev, "lista com vários valores: o valor coincidente não liga a instrução a esta obrigação")

    def _titulo_com_relato(self, nome, relato):
        fx = Fixture(nome)
        t = fx.msg("2026-10-12T13:00:00Z", "Autor Financeiro", doc=("Contas a Pagar\nFornecedor: IOTA LTDA\nCategoria: Serviços\n"
                                                          "Previsão de Pagamento: 14/10/2026\nValor da Conta: 8.765,43"))
        fx.msg("2026-10-12T13:00:20Z", "Autor Financeiro", relato)
        res = fx.build("2026-10-12T15:00:00Z")
        op = [o for o in res["operacoes"] if any(int(e["origem_id"]) == t for e in o["evidencias"])][0]
        return [a for a in op["achados"] if a["id"] and "duplicidade" in a["titulo"]]

    def test_d_relato_so_por_proximidade_nao_sustenta_alerta_critico(self):
        fs = self._titulo_com_relato("t10d", "Já paguei")
        self.assertTrue(fs, "o risco continua sinalizado")
        self.assertEqual(fs[0]["materialidade"], "acao_necessaria", "proximidade sozinha não sustenta alerta crítico")
        self.assertTrue(fs[0]["detalhe"].get("base_so_por_proximidade"))

    def test_e_relato_com_o_valor_do_titulo_continua_critico(self):
        fs = self._titulo_com_relato("t10e", "Já paguei os 8.765,43")
        self.assertTrue(fs)
        self.assertEqual(fs[0]["materialidade"], "critico", "valor do título no relato: vínculo por conteúdo, não só proximidade")
        self.assertFalse(fs[0]["detalhe"].get("base_so_por_proximidade"))


class T11GeneralizacaoSemDicionarioDeLugares(unittest.TestCase):
    """corr-1.1.6 / claims-1.1.15: a cadeia de importação se forma pela contraparte distintiva e pelo valor em moeda
    estrangeira, sem lista de cidades. Fornecedores, cidades e identificadores são INVENTADOS e trocados entre rodadas."""

    def _cadeia(self, nome, fornecedor, cidade, invoice, ref, usd, brl_titulo, exportador_no_numerario=False):
        fx = Fixture(nome)
        pi = fx.msg("2026-10-01T13:00:00Z", "Autor Compras", doc=(
            f"PROFORMA INVOICE\nInvoice No.: {invoice}\nSeller: {fornecedor} CO., LTD\nAddress: Industrial Park, {cidade}\n"
            f"Description: sensor kit\nTotal (USD): USD {usd}"))
        sn = fx.msg("2026-10-20T13:00:00Z", "Autor Despachante", doc=(
            f"SOLICITAÇÃO DE NUMERÁRIO\nSolicitação de Numerário: 77120\nReferência: {ref}\n"
            + (f"Exportador: {fornecedor} CO., LTD\n" if exportador_no_numerario else "")
            + f"Origem: {cidade}\nValor FOB: USD {usd}\nArmazenagem: R$ 1.230,55\nTotal do numerário: R$ 9.871,33"))
        ti = fx.msg("2026-11-03T13:00:00Z", "Autor Financeiro", doc=(
            f"Contas a Pagar\nFornecedor: {fornecedor} CO., LTD\nCategoria: Importação\n"
            f"Previsão de Pagamento: 10/11/2026\nValor da Conta: {brl_titulo}"))
        res = fx.build()
        return fx, res, (pi, sn, ti)

    def _estrutura(self, res, oids):
        ops = [ops_with(res, o) for o in oids]
        return [len(x) for x in ops], len({x[0]["id"] for x in ops if x}), [x[0]["natureza"] for x in ops if x]

    def test_a_cadeia_com_cidade_e_fornecedor_ineditos_forma_uma_operacao(self):
        fx, res, oids = self._cadeia("t11a", "QORVANE TELEMETRY INSTRUMENTS", "Valdoria", "PI-7781-QX", "9931-0002/26-IMP",
                                     "23,456.00", "127.654,32")
        self.assertEqual(self._estrutura(res, oids), ([1, 1, 1], 1, ["importacao"] * 3),
                         "proforma, numerário e título da mesma contraparte rara: uma operação, sem depender de lugar")
        n_local = fx.c.execute("SELECT count(*) FROM claim WHERE field='local'").fetchone()[0]
        self.assertEqual(n_local, 0, "sem configuração privada nenhuma cidade vira claim de local")

    def test_b_substituicao_de_nomes_e_identificadores_preserva_a_estrutura(self):
        base = None
        for i, (forn, cid, inv, ref, usd, brl) in enumerate([
                ("QORVANE TELEMETRY INSTRUMENTS", "Valdoria", "PI-7781-QX", "9931-0002/26-IMP", "23,456.00", "127.654,32"),
                ("MIRELTH HYDRAULIC COMPONENTS", "Port Kessaly", "INV-55120-B", "4417-0009/26-IMP", "48,910.50", "264.311,08"),
                ("TOVASK OPTICAL DEVICES", "Brennholt", "QX/2026/0098", "6620-0001/26-IMP", "9,875.25", "53.402,77")]):
            _fx, res, oids = self._cadeia(f"t11b{i}", forn, cid, inv, ref, usd, brl)
            est = self._estrutura(res, oids)
            base = base or est
            self.assertEqual(est, base, f"rodada {i}: trocar fornecedor/cidade/identificadores não muda o resultado")
        self.assertEqual(base, ([1, 1, 1], 1, ["importacao"] * 3))

    def test_c_valor_em_moeda_estrangeira_liga_numerario_sem_nome_do_exportador(self):
        _fx, res, (pi, sn, _ti) = self._cadeia("t11c", "QORVANE TELEMETRY INSTRUMENTS", "Valdoria", "PI-7781-QX",
                                               "9931-0002/26-IMP", "23,456.00", "127.654,32")
        self.assertEqual(ops_with(res, pi)[0]["id"], ops_with(res, sn)[0]["id"])
        ev = {int(e["origem_id"]): e for e in ops_with(res, sn)[0]["evidencias"]}
        self.assertEqual(ev[sn]["forca"], "forte")

    def test_d_contraparte_recorrente_nao_liga_titulo_por_nome(self):
        fx = Fixture("t11d")
        pi = fx.msg("2026-10-01T13:00:00Z", "Autor Compras", doc=(
            "PROFORMA INVOICE\nInvoice No.: PI-1100-ZZ\nSeller: ZENTRIQ FILTRATION SYSTEMS CO., LTD\nTotal (USD): USD 12,345.00"))
        tits = []
        for d, v in (("2026-10-10", "11.111,11"), ("2026-11-10", "22.222,22"), ("2026-12-10", "33.333,33")):
            tits.append(fx.msg(f"{d}T13:00:00Z", "Autor Financeiro", doc=(
                "Contas a Pagar\nFornecedor: ZENTRIQ FILTRATION SYSTEMS CO., LTD\nCategoria: Serviços\n"
                f"Previsão de Pagamento: {d[8:]}/{d[5:7]}/2026\nValor da Conta: {v}")))
        res = fx.build()
        op_pi = ops_with(res, pi)[0]["id"]
        self.assertFalse(any(ops_with(res, t)[0]["id"] == op_pi for t in tits),
                         "contraparte em 4 objetos é recorrente: o nome sozinho não liga título a proforma")

    def test_e_mesma_moeda_valores_diferentes_nao_liga_por_nome(self):
        fx = Fixture("t11e")
        nf = fx.msg("2026-10-01T13:00:00Z", "Autor Compras", doc=(
            "DANFE\nNOTA FISCAL ELETRÔNICA\nEmitente: KORVALEN INSTRUMENTACAO INDUSTRIAL LTDA\nValor Total da Nota: R$ 10.450,00"))
        ti = fx.msg("2026-11-03T13:00:00Z", "Autor Financeiro", doc=(
            "Contas a Pagar\nFornecedor: KORVALEN INSTRUMENTACAO INDUSTRIAL LTDA\nCategoria: Serviços\n"
            "Previsão de Pagamento: 10/11/2026\nValor da Conta: 12.765,43"))
        res = fx.build()
        self.assertNotEqual(ops_with(res, nf)[0]["id"], ops_with(res, ti)[0]["id"],
                            "mesma moeda e nenhum valor em comum: outra parcela/operação da contraparte")

    def test_f_duas_proformas_com_mesmo_valor_e_invoices_diferentes_nao_fundem(self):
        fx = Fixture("t11f")
        a = fx.msg("2026-10-01T13:00:00Z", "Autor Compras", doc=(
            "PROFORMA INVOICE\nInvoice No.: PI-2001-AA\nSeller: DRAVEN COIL WORKS CO., LTD\nTotal (USD): USD 7,777.70"))
        b = fx.msg("2026-10-02T13:00:00Z", "Autor Compras", doc=(
            "PROFORMA INVOICE\nInvoice No.: PI-2002-BB\nSeller: OSTRAVEL MOTOR PARTS CO., LTD\nTotal (USD): USD 7,777.70"))
        res = fx.build()
        self.assertNotEqual(ops_with(res, a)[0]["id"], ops_with(res, b)[0]["id"], "invoices diferentes vetam a fusão")


class T12ConfiguracaoPrivada(unittest.TestCase):
    """Dados da empresa vêm de arquivo privado fora do repositório; sem ele, padrões vazios e coleta fechada."""

    def setUp(self):
        self.priv = os.path.join(TMP, "config_privada_sintetica.json")
        with open(self.priv, "w", encoding="utf-8") as f:
            json.dump({"escopos": {SCOPE: {"chats": ["grupo-sintetico@g.us"], "conta_coletora_nome": "Conta Sintetica"}},
                       "participantes_internos": ["Fulanoteste"], "cidade_sede": ["Cidade Sede Sintetica"],
                       "locais_operacionais": ["Vila Aurora Sintetica"],
                       "termos_tema": {"Departamento pessoal": ["dpsintetico"]}, "termos_antecipacao": ["antecipadorax"],
                       "chave_desconhecida": 1}, f)

    def tearDown(self):
        os.environ.pop("ISIS_EI_PRIVATE_CONFIG", None)

    def test_a_sem_arquivo_padroes_vazios_e_caminho_temporario(self):
        self.assertTrue(config.private_path().startswith(tempfile.gettempdir()), "testes nunca leem a configuração real")
        p = config.privada()
        self.assertEqual(p["origem"], "ausente")
        self.assertEqual(config.load()["escopos"][SCOPE]["chats"], [])
        self.assertEqual(claims.rules_version(), claims.RULES_VERSION)

    def test_b_arquivo_privado_alimenta_escopo_locais_e_tema(self):
        os.environ["ISIS_EI_PRIVATE_CONFIG"] = self.priv
        p = config.privada()
        self.assertEqual(p["origem"], "arquivo")
        self.assertIn("chave_desconhecida", p["ignoradas"])
        cfg = config.load()
        self.assertEqual(cfg["escopos"][SCOPE]["chats"], ["grupo-sintetico@g.us"])
        self.assertEqual(cfg["escopos"][SCOPE]["conta_coletora_nome"], "Conta Sintetica")
        self.assertTrue(claims.rules_version().startswith(claims.RULES_VERSION + "+cfg"),
                        "mudar os locais privados muda a versão efetiva e força reextração")
        from isis_engelinhas_intelligence import thematic
        self.assertIn("fulanoteste", thematic._members())
        self.assertTrue(any("dpsintetico" in rx for _c, n, rx in thematic._topics() if n == "Departamento pessoal"))
        fx = Fixture("t12b")
        m = fx.msg("2026-10-05T13:00:00Z", "Autor", "Equipe segue para a obra de Vila Aurora Sintetica, R$ 1.234,56")
        fx.build()
        loc = fx.c.execute("SELECT value_norm, rule_id FROM claim WHERE field='local' AND source_message_id="
                           "(SELECT id FROM source_message WHERE origin_row_id=?)", (m,)).fetchall()
        self.assertEqual([tuple(r) for r in loc], [("vila aurora sintetica", "place.config")])

    def test_c_coleta_fechada_sem_grupo_configurado(self):
        from isis_engelinhas_intelligence import ingest
        st = ingest.run(db.connect(os.path.join(TMP, "t12c.sqlite3")), config.load(), SCOPE, src_path="/caminho/inexistente.sqlite3")
        self.assertTrue(st.get("sem_chats_configurados"), "sem grupo na configuração privada nada é lido da fonte")
        self.assertEqual(st["lidas"], 0)

    def test_d_mudanca_de_configuracao_trava_correlacao_ate_reextrair_claims(self):
        from isis_engelinhas_intelligence import report
        fx = Fixture("t12d")
        fx.msg("2026-10-05T13:00:00Z", "Autor", "Equipe segue para a obra de Vila Aurora Sintetica, R$ 1.234,56")
        fx.build()
        correlate.run(fx.c, config.load(), SCOPE)
        antes = {r[0]: r[1] for r in fx.c.execute("SELECT id, status FROM operation WHERE scope=?", (SCOPE,))}
        self.assertTrue(antes)
        os.environ["ISIS_EI_PRIVATE_CONFIG"] = self.priv  # configuração privada mudou: versão efetiva das claims muda
        self.assertTrue(claims.claims_desatualizadas(fx.c, SCOPE))
        with self.assertRaises(RuntimeError):
            correlate.run(fx.c, config.load(), SCOPE)
        self.assertEqual({r[0]: r[1] for r in fx.c.execute("SELECT id, status FROM operation WHERE scope=?", (SCOPE,))}, antes,
                         "a trava não altera nada")
        d = report.build(fx.c, SCOPE, "diario")
        self.assertTrue(d["claims_desatualizadas"])
        self.assertIn("claims de versão anterior", report.to_markdown(d))
        claims.run(fx.c, SCOPE)
        self.assertFalse(claims.claims_desatualizadas(fx.c, SCOPE))
        correlate.run(fx.c, config.load(), SCOPE)
        depois = {r[0]: r[1] for r in fx.c.execute("SELECT id, status FROM operation WHERE scope=?", (SCOPE,))}
        self.assertEqual(set(depois), set(antes))
        self.assertNotIn("superada", depois.values())


class T13SentinelaDePublicacao(unittest.TestCase):
    """Nenhum dado real no que é versionado. Positivos montados em tempo de execução (o fonte do teste fica limpo)."""

    @staticmethod
    def _com_dv(base, pesos_list):
        d = list(base)
        for pesos in pesos_list:
            s = sum(int(n) * p for n, p in zip(d, pesos)) % 11
            d.append(str(0 if s < 2 else 11 - s))
        return "".join(d)

    def _positivos(self):
        cpf = self._com_dv("987654321", [range(10, 1, -1), range(11, 1, -1)])
        p1 = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
        cnpj = self._com_dv("765432100001", [p1, [6] + p1])
        return {
            "cpf": f"CPF {cpf[:3]}.{cpf[3:6]}.{cpf[6:9]}-{cpf[9:]}",
            "cnpj": "CNPJ " + cnpj,
            "boleto": "linha " + "8" * 5 + "." + "7" * 5 + " " + "6" * 5 + "." + "5" * 6 + " " + "4" * 5 + "." + "3" * 6 + " 2 " + "1" * 14,
            "jid_whatsapp": "grupo " + "1203" + "6" * 12 + "@" + "g.us",
            "telefone": "fone +" + "55 " + "11 " + "9" + "8765-4321",
            "email": "contato " + "fulano.real" + "@" + "dominio-real.com.br",
            "agencia_bancaria": "ag" + "ência: " + "4321",
            "conta_bancaria": "con" + "ta corrente " + "12345-6",
            "segredo": "token " + "gh" + "p_" + "Ab1" * 12,
            "url_com_senha": "https://" + "usuario:" + "senha123" + "@" + "host.exemplo",
        }

    def test_a_detecta_cada_categoria_sem_imprimir_o_valor(self):
        from isis_engelinhas_intelligence import privacidade as pv
        for cat, linha in self._positivos().items():
            cats = [c for c, _v in pv.achados_genericos(linha)]
            self.assertIn(cat, cats, f"{cat} não detectado")
            bloq, _avis, rel = pv.verificar([("arq.py", 1, linha)], [])
            self.assertGreaterEqual(bloq, 1)
            for _c, v in pv.achados_genericos(linha):
                self.assertNotIn(v, rel, "o relatório nunca traz o valor (log de CI é público)")

    def test_b_sinteticos_permitidos_e_dv_invalido_nao_bloqueiam(self):
        from isis_engelinhas_intelligence import privacidade as pv
        self.assertEqual(pv.achados_genericos("CNPJ 11.222.333/0001-81 CPF 123.456.789-09"), [])
        self.assertEqual(pv.achados_genericos("CNPJ 11.222.333/0001-82 e 12345678900"), [], "DV inválido não é documento")
        self.assertEqual(pv.achados_genericos("contato@example.com, x@g.us, valor R$ 1.234,56 em 14/10/2026"), [])
        self.assertEqual(pv.arquivos_de_dados(["a/b.py", "docs/x.md"]), [])
        self.assertEqual(len(pv.arquivos_de_dados(["dados/extrato.ofx", "s/engelinhas_intel.sqlite3", "config_privada.json"])), 3)

    def test_c_pacote_e_documentacao_sem_dado_real(self):
        from isis_engelinhas_intelligence import privacidade as pv
        alvos = [PKG]
        docs = os.path.join(os.path.dirname(os.path.dirname(PKG)), "docs")
        if os.path.isdir(docs):  # no repositório; na VPS só o pacote existe
            alvos += [os.path.join(docs, f) for f in os.listdir(docs) if f.startswith("ISIS_ENGELINHAS")]
        linhas, nomes = pv._fonte_arquivos(alvos)
        nomes = [n for n in nomes if "__pycache__" not in n]
        bloq, _avis, rel = pv.verificar(linhas, nomes)
        self.assertEqual(bloq, 0, rel)

    def test_d_termos_privados_e_numeros_do_banco_bloqueiam(self):
        from isis_engelinhas_intelligence import privacidade as pv
        priv = os.path.join(TMP, "t13_privada.json")
        with open(priv, "w", encoding="utf-8") as fh:
            json.dump({"participantes_internos": ["Fulanoteste Sintetico", "Titularpublico"], "locais_operacionais": ["Vila Aurora Sintetica"],
                       "publicos_permitidos": ["Titularpublico"], "_aviso": "ignorado"}, fh)
        banco = os.path.join(TMP, "t13.sqlite3")
        c = db.connect(banco)
        c.execute("INSERT INTO entity(scope, kind, canonical_name, cnpj, created_utc) VALUES(?,?,?,?,?)",
                  (SCOPE, "pj_cnpj", "zorvik sintetica comercio", "76543210000189", "2026-12-12T00:00:00Z"))
        c.commit()
        c.close()
        t = pv.TermosPrivados(priv, banco)
        casos = {"reunião com fulanoteste sintetico amanhã": "termo_privado_config",
                 "obra em VILA AURORA SINTÉTICA": "termo_privado_config",
                 "pagar ZORVIK Sintética Comércio": "termo_privado_banco",
                 "doc 76.543.210/0001-89": "numero_do_corpus"}
        for linha, cat in casos.items():
            bloq, _a, rel = pv.verificar([("x.md", 3, linha)], [], t)
            self.assertGreaterEqual(bloq, 1, linha)
            self.assertIn(cat, rel)
            self.assertNotIn("zorvik sintetica", rel)
        self.assertEqual(pv.verificar([("x.md", 1, "texto neutro sobre ignorado")], [], t)[0], 0)
        self.assertEqual(pv.verificar([("x.md", 1, "decisões para Titularpublico")], [], t)[:2], (0, 0), "termo público permitido")
        self.assertEqual(pv.verificar([("x.md", 1, "apoio administrativo e conta corrente")], [], t)[0], 0, "frase genérica")

    def test_e_leitura_de_diff_pega_so_linhas_adicionadas(self):
        from isis_engelinhas_intelligence import privacidade as pv
        diff = "diff --git a/x.py b/x.py\n--- a/x.py\n+++ b/x.py\n@@ -3,0 +4,2 @@\n+linha nova\n+outra\n@@ -9 +11 @@\n-velha\n+trocada\n"
        self.assertEqual(pv.linhas_adicionadas(diff), [("x.py", 4, "linha nova"), ("x.py", 5, "outra"), ("x.py", 11, "trocada")])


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
