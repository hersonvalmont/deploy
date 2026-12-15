#!/usr/bin/env python3
"""Testa patches/aplicar_pcr_v1.py numa árvore SINTÉTICA em pasta temporária (nunca em /root/.openclaw). Rodar: python3 -I pcr/tests/test_aplicador.py"""
import hashlib, importlib.util, io, json, shutil, sys, tempfile, unittest
from contextlib import redirect_stdout
from pathlib import Path

AQUI = Path(__file__).resolve().parent
PCR = AQUI.parent
s = importlib.util.spec_from_file_location("ap", PCR / "patches/aplicar_pcr_v1.py"); A = importlib.util.module_from_spec(s); s.loader.exec_module(A)
LINHA47 = 'import { decidir as decidirIndisponivel } from "./indisponivel.mjs";   // 23/11/2026: Valmont indisponível com a Delegação ativa\n'
sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()


def arvore():
    r = Path(tempfile.mkdtemp(prefix="pcr-raiz-"))
    pl, tl = r / A.PLUGIN, r / A.TOOLS
    pl.mkdir(parents=True); tl.mkdir(parents=True)
    for f in ("indisponivel.mjs", "atendimento-unificado.mjs"): shutil.copy2(PCR / "baseline" / f, pl / f)
    shutil.copy2(PCR / "baseline/isis_fechamento_dia.py", tl / "isis_fechamento_dia.py")
    (pl / "index.js").write_text("// sintético\n" + LINHA47 + (PCR / "baseline/index_trecho_1647_1699.js").read_text())
    return r, sha(pl / "index.js")


def rodar(*a, **k):
    buf = io.StringIO()
    with redirect_stdout(buf): (A.reverter if k.get("rev") else A.aplicar)(*a)
    return json.loads(buf.getvalue().strip().splitlines()[-1])


class Aplicador(unittest.TestCase):
    def test_ciclo_completo(self):
        r, hidx = arvore()
        antes = {rel: sha(r / rel) for rel in A.BASELINE if not rel.endswith("index.js")}
        sim = rodar(r, PCR / "lab", False, hidx)
        self.assertTrue(sim["simulacao"])
        self.assertEqual({rel: sha(r / rel) for rel in antes}, antes)               # simulação não grava
        ap = rodar(r, PCR / "lab", True, hidx)
        self.assertTrue(ap["aplicado"])
        idx = (r / A.PLUGIN / "index.js").read_text()
        self.assertEqual(idx.count("PCR-V1.0"), 3)
        self.assertIn("!CONTATO_PESSOAL_PCR.has(classificarContatoPcr(ib.text).tipo) && /boa tarde", idx)
        self.assertIn("registro: registroPcr", idx)
        self.assertEqual(sha(r / A.PLUGIN / "indisponivel.mjs"), sha(PCR / "lab/indisponivel.mjs"))
        self.assertTrue((r / A.PLUGIN / "pcr-registro.mjs").is_file() and (r / A.TOOLS / "isis_pcr_retornos.py").is_file())
        self.assertEqual(rodar(r, PCR / "lab", True, hidx)["estado"], "ja_aplicado")  # idempotente
        bk = ap["backup"]
        self.assertTrue(bk.startswith(str(r / "_backups_seguros/pcr-v1-")))
        rv = rodar(r, bk, True, rev=True)
        self.assertTrue(rv["revertido"])
        self.assertEqual({rel: sha(r / rel) for rel in antes}, antes)
        self.assertEqual(sha(r / A.PLUGIN / "index.js"), hidx)
        self.assertFalse((r / A.PLUGIN / "pcr-registro.mjs").exists())
        self.assertTrue((Path(bk) / "removidos" / A.PLUGIN / "pcr-registro.mjs").is_file())   # movido, não apagado

    def test_aborta_se_producao_mudou(self):
        r, hidx = arvore()
        p = r / A.TOOLS / "isis_fechamento_dia.py"; p.write_text(p.read_text() + "\n# mudança legítima posterior\n")
        with self.assertRaises(SystemExit) as e: rodar(r, PCR / "lab", True, hidx)
        self.assertIn("mudou desde o baseline", str(e.exception))
        self.assertFalse((r / "_backups_seguros").exists())
        self.assertFalse((r / A.PLUGIN / "pcr-registro.mjs").exists())

    def test_nao_toca_atendimento_unificado(self):
        self.assertFalse(any("atendimento-unificado" in k for k in list(A.BASELINE) + list(A.SUBSTITUIR) + list(A.NOVOS)))

    def test_aborta_sem_ancora(self):
        r, _ = arvore()
        idx = r / A.PLUGIN / "index.js"; idx.write_text(idx.read_text().replace("agora: Date.now() });", "agora: Date.now(), x: 1 });"))
        with self.assertRaises(SystemExit) as e: rodar(r, PCR / "lab", True, sha(idx))
        self.assertIn("âncora", str(e.exception))
        self.assertFalse((r / "_backups_seguros").exists())

    def test_hash_real_de_producao_no_baseline(self):
        self.assertEqual(A.BASELINE[f"{A.PLUGIN}/index.js"], "247188b67621e5a07f6debd53d153761c35c3bc1e870738809ec43f19735d103")
        for rel, f in ((f"{A.PLUGIN}/indisponivel.mjs", "indisponivel.mjs"), (f"{A.TOOLS}/isis_fechamento_dia.py", "isis_fechamento_dia.py")):
            self.assertEqual(A.BASELINE[rel], sha(PCR / "baseline" / f))


if __name__ == "__main__":
    unittest.main(verbosity=2)
