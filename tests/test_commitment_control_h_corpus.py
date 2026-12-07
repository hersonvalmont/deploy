"""Corpus rotulado (#2449): mede precisão/recall da captura. O corpus é público no repositório; os limites estão no relatório."""
import json, sys, unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import isis_commitment_control as cc  # noqa: E402

NOW = datetime(2026, 12, 7, 13, 0, tzinfo=timezone.utc)
C = json.loads((Path(__file__).parent / "corpus" / "compromissos_corpus.json").read_text(encoding="utf-8"))


def commitments(txt):
    return [s for s in cc.detect_all(txt, NOW) if s["class"] == "commitment"]


class Corpus(unittest.TestCase):
    def test_metricas(self):
        tp = fn = fp = tn = 0
        erros = []
        for txt, verb in C["positivos"]:
            got = [s["verb"] for s in commitments(txt)]
            if verb in [cc.verb_class(v) or v for v in got] or verb in got:
                tp += 1
            else:
                fn += 1; erros.append(("FN", txt, got))
        for txt in C["negativos"]:
            if commitments(txt):
                fp += 1; erros.append(("FP", txt, [s["verb"] for s in commitments(txt)]))
            else:
                tn += 1
        rec, pre = tp / (tp + fn), tp / max(1, tp + fp)
        print(f"\ncorpus: positivos={tp+fn} negativos={tn+fp} recall={rec:.3f} precisao={pre:.3f} erros={erros}")
        self.assertGreaterEqual(pre, 0.98, erros)     # cobrar o que não é compromisso é o pior erro
        self.assertGreaterEqual(rec, 0.95, erros)


if __name__ == "__main__":
    unittest.main(verbosity=2)
