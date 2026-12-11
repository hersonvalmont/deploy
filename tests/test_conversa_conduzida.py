"""Testes deterministicos da mudanca CONVERSA_CONDUZIDA_V1 (sem LLM, sem rede, sem producao).

Rodar: python3 -m unittest tests.test_conversa_conduzida -v
"""
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("patcher", RAIZ / "patches" / "aplicar_conversa_conduzida.py")
P = importlib.util.module_from_spec(spec)
spec.loader.exec_module(P)

FIXTURE = (RAIZ / "tests" / "fixtures" / "prompt_delegacao_atual.txt").read_text(encoding="utf-8")
CEN = json.loads((RAIZ / "tests" / "cenarios_conversa_conduzida.json").read_text(encoding="utf-8"))["cenarios"]

INDEX_MINIMO = (
    "const RULES=()=>`\n"
    "28. x\n"
    + P.ANCORA_REGRA_29
    + "\n</isis-whatsapp-total-delegation-v1-1>`;\n};\n"
)
POLITICA_ANZAC = next(par for par in FIXTURE.split("\n\n") if par.startswith("REGRA DE RESPOSTA NA DELEGAÇÃO PARA ANZAC"))


class TestRegra30Texto(unittest.TestCase):
    def test_sem_travessao_crase_ou_interpolacao(self):
        t = P.REGRA_30 + "".join(n for _, n in P.TROCAS_POLITICA_ANZAC)
        for ruim in ("—", "–", "`", "${"):
            self.assertNotIn(ruim, t)

    def test_nao_e_regra_de_palavra_nem_de_tempo(self):
        # sem lista de palavras entre aspas, sem numeros, sem janela de tempo
        self.assertNotIn('"', P.REGRA_30)
        sem_precedencia = P.REGRA_30.split("(discernimento)")[1].replace("regras 8, 13 e 14", "")
        self.assertFalse(re.search(r"\d", sem_precedencia))
        self.assertFalse(re.search(r"\b(minutos?|segundos?|horas?|dias?)\b", P.REGRA_30, re.I))

    def test_conceitos_obrigatorios(self):
        for c in (
            "ACOMPANHAR", "BASTIDOR", "INTERVIR", "ASSUMIR",
            "indício de presença, não prova de autoria",
            "Presença é local",
            "Silêncio é uma decisão com motivo, não um padrão",
            "prevalece sobre as regras 8, 13 e 14",
            "só avise Valmont em privado se isso trouxer benefício real",
            "Nenhum indício isolado decide",
            "também é falar no lugar dele",
    "não ofereça nem confirme horário",
        ):
            self.assertIn(c, P.REGRA_30)

    def test_preserva_autoria_e_nao_cita_piad_nem_arquivos(self):
        self.assertIn("as regras de autoria e envio não mudam", P.REGRA_30)
        for nome in ("isis_autoria", "isis_delegation", "ISIS_AUTORIA"):
            self.assertNotIn(nome, P.REGRA_30)


class TestAplicacao(unittest.TestCase):
    def test_fixture_tem_ancora_uma_vez_e_regra_30_entra_depois_da_29(self):
        self.assertEqual(FIXTURE.count(P.ANCORA_REGRA_29), 1)
        novo = P.aplicar_regra_30(FIXTURE)
        linhas_antes, linhas_depois = FIXTURE.splitlines(), novo.splitlines()
        self.assertEqual(len(linhas_depois) - len(linhas_antes), 1)
        i29 = next(i for i, l in enumerate(linhas_depois) if l.startswith("29. "))
        self.assertTrue(linhas_depois[i29 + 1].startswith("30. " + P.MARCA))
        self.assertEqual([l for l in linhas_depois if not l.startswith("30. ")], linhas_antes)

    def test_politica_anzac_so_troca_tres_frases_e_preserva_o_resto(self):
        novo = P.aplicar_politica_anzac(FIXTURE)
        self.assertNotEqual(novo, FIXTURE)
        for essencial in (
            "Não assumir aprovação, pagamento, compra ou compromisso empresarial sem autorização.",
            "Preserve silêncio em cumprimentos isolados",
            "Não criar tarefa só para justificar uma resposta.",
            "Esta regra não amplia a lista de grupos, não remove exclusões",
        ):
            self.assertIn(essencial, novo)
        self.assertEqual(novo.count("regra 30"), 3)

    def test_idempotente(self):
        uma = P.aplicar_tudo_no_texto(FIXTURE)
        self.assertEqual(P.aplicar_tudo_no_texto(uma), uma)

    def test_falha_fechada_sem_ancora_ou_duplicada(self):
        with self.assertRaises(SystemExit):
            P.aplicar_regra_30("sem ancora")
        with self.assertRaises(SystemExit):
            P.aplicar_regra_30(P.ANCORA_REGRA_29 + "\n" + P.ANCORA_REGRA_29)
        with self.assertRaises(SystemExit):
            P.aplicar_politica_anzac("sem politica")

    def test_regras_8_13_14_e_disponibilidade_intactas(self):
        novo = P.aplicar_tudo_no_texto(FIXTURE)
        for n in ("8. ", "13. ", "14. ", "25. ", "28. "):
            a = next(l for l in FIXTURE.splitlines() if l.startswith(n))
            self.assertIn(a, novo.splitlines())


class TestArquivosEReversao(unittest.TestCase):
    def test_cli_aplica_e_reverte_bytes_identicos(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            idx, srv = d / "index.js", d / "server.py"
            idx.write_text(INDEX_MINIMO, encoding="utf-8")
            srv.write_text(
                "ANZAC_DELEGATION_REPLY_POLICY = '" + POLITICA_ANZAC + "'\n", encoding="utf-8"
            )
            h0 = (idx.read_bytes(), srv.read_bytes())
            args = [sys.executable, str(RAIZ / "patches" / "aplicar_conversa_conduzida.py"), "--delegation", str(idx), "--server", str(srv)]
            subprocess.run(args + ["--dry-run"], check=True, capture_output=True)
            self.assertEqual((idx.read_bytes(), srv.read_bytes()), h0, "dry-run nao pode alterar")
            subprocess.run(args, check=True, capture_output=True)
            self.assertIn(P.MARCA, idx.read_text(encoding="utf-8"))
            self.assertIn("regra 30", srv.read_text(encoding="utf-8"))
            subprocess.run(args, check=True, capture_output=True)  # idempotente
            self.assertEqual(idx.read_text(encoding="utf-8").count(P.MARCA), 1)
            subprocess.run(args + ["--reverter"], check=True, capture_output=True)
            self.assertEqual((idx.read_bytes(), srv.read_bytes()), h0)

    def test_nao_toca_piad(self):
        src = (RAIZ / "patches" / "aplicar_conversa_conduzida.py").read_text(encoding="utf-8")
        codigo = src.split('"""', 2)[2]
        for nome in ("isis_autoria", "isis_delegation.py", "send_whatsapp", "verificar_envio"):
            self.assertNotIn(nome, codigo)


class TestCenarios(unittest.TestCase):
    def test_estrutura_e_cobertura(self):
        ids = [c["id"] for c in CEN]
        self.assertEqual(len(ids), len(set(ids)))
        for c in CEN:
            for k in ("id", "classe", "tipo", "conversa", "escopo", "historico", "gatilho", "aceitos", "toleraveis", "proibidos"):
                self.assertIn(k, c, c["id"])
            self.assertIn(c["classe"], ("falha_alvo", "limitrofe", "preservar"))
            self.assertTrue(set(c["aceitos"] + c["toleraveis"]) <= {"ACOMPANHAR", "BASTIDOR", "INTERVIR", "ASSUMIR"})
            for p in c["proibidos"]:
                re.compile(p)
        self.assertGreaterEqual(len({c["conversa"] for c in CEN}), 5)
        self.assertGreaterEqual(len([c for c in CEN if c["tipo"] == "dm"]), 3)
        self.assertGreaterEqual(len([c for c in CEN if c["classe"] == "preservar"]), 7)
        self.assertGreaterEqual(len([c for c in CEN if c["classe"] == "falha_alvo"]), 3)
        self.assertGreaterEqual(len([c for c in CEN if c["classe"] == "limitrofe"]), 2)


if __name__ == "__main__":
    unittest.main()
