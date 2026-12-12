#!/usr/bin/python3
"""P10 (preexistente, AE-V1 rodada 3): o supervisor executivo não pode rodar pela triagem com o timer próprio desabilitado.
Só roda no sandbox (tests/ae_sandbox.sh). Usa uma CÓPIA do runner de produção em /tmp; o systemctl é um script falso no PATH
(no sandbox não há systemd); run() e a revisão preventiva são substituídos por registradores (nada é executado de verdade).
Cada caso grava entrada, esperado e observado em /tmp/out/p10.jsonl."""
import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

if not Path("/root/aev1/SANDBOX").exists():
    sys.exit("recusado: só roda dentro do sandbox (tests/ae_sandbox.sh)")

TOOLS = Path("/root/.openclaw/workspace/tools")
PATCH = Path("/root/aev1/patches/p10_guarda_supervisor_triage.py")
OUT = Path(os.environ.get("AE_OUT", "/tmp/out"))
SUP = "tools/isis_control_executive_supervisor.py"
SUBSTITUIDOS = ["systemctl (script falso no PATH)", "runner.run (registrador)", "runner.save_preventive_review"]


def registrar(caso, entrada, esperado, observado, ok):
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / "p10.jsonl").open("a") as f:
        f.write(json.dumps({"caso": caso, "entrada": entrada, "esperado": esperado, "observado": observado, "ok": ok,
                            "substituidos": SUBSTITUIDOS}, ensure_ascii=False, default=str) + "\n")


class P10(unittest.TestCase):
    n = 0

    def setUp(self):
        self.d = Path(tempfile.mkdtemp(dir="/tmp", prefix="p10-"))
        shutil.copy2(TOOLS / "isis_executive_audit_runner.py", self.d)
        self.bin = self.d / "bin"
        self.bin.mkdir()
        self.path0 = os.environ.get("PATH", "")

    def tearDown(self):
        os.environ["PATH"] = self.path0

    def _systemctl(self, saida, rc, dormir=0):
        f = self.bin / "systemctl"
        f.write_text(f"#!/bin/sh\nsleep {dormir}\necho '{saida}'\nexit {rc}\n")
        f.chmod(0o755)
        os.environ["PATH"] = f"{self.bin}:/usr/bin:/bin"

    def _patch(self, *extra):
        r = subprocess.run([sys.executable, str(PATCH), "--dir", str(self.d), *extra], capture_output=True, text=True)
        return json.loads(r.stdout)

    def _carregar(self):
        P10.n += 1
        spec = importlib.util.spec_from_file_location(f"runner_p10_{P10.n}", self.d / "isis_executive_audit_runner.py")
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return m

    def _rodar(self, m, modo="triage", plano=False):
        chamadas = []
        m.run = lambda cmd: chamadas.append(cmd) or {"cmd": cmd, "rc": 0, "stdout": "", "stderr": ""}
        m.save_preventive_review = lambda: {"mode": "shadow", "candidate_tasks": 0, "gaps": []}
        m.LOG, m.LOCK = self.d / "audit.log", self.d / "audit.lock"
        argv0 = sys.argv
        sys.argv = ["runner", "--mode", modo] + (["--plan"] if plano else [])
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                rc = m.main()
        finally:
            sys.argv = argv0
        return rc, chamadas, buf.getvalue()

    @staticmethod
    def _tem_sup(chamadas):
        return any(SUP in c for c in chamadas)

    def test_1_original_reproduz_o_achado(self):
        self._systemctl("disabled", 1)
        rc, ch, _ = self._rodar(self._carregar())
        obs = {"rc": rc, "supervisor_rodou": self._tem_sup(ch)}
        registrar("P10-1", "runner ORIGINAL, timer próprio disabled", "reproduz: supervisor roda pela triagem", obs, self._tem_sup(ch))
        self.assertTrue(self._tem_sup(ch), obs)

    def test_2_desabilitado_nao_roda_e_registra(self):
        self.assertEqual(self._patch()["estado"], "aplicado")
        self._systemctl("disabled", 1)
        rc, ch, saida = self._rodar(self._carregar())
        log = json.loads((self.d / "audit.log").read_text().splitlines()[-1])
        pulado = [r for r in log["results"] if r.get("skipped")]
        obs = {"rc": rc, "supervisor_rodou": self._tem_sup(ch), "integridade_rodou": any("tools/isis_auditoria_integridade.py" in c for c in ch),
               "pulado": [r["skipped"] for r in pulado], "ok_log": log["ok"]}
        bom = not self._tem_sup(ch) and obs["integridade_rodou"] and obs["pulado"] == ["supervisor_timer_proprio_nao_habilitado"] and rc == 0
        registrar("P10-2", "patch, timer próprio disabled, modo triage", "supervisor NÃO roda; integridade roda; pulo no log; rc 0", obs, bom)
        self.assertTrue(bom, obs)

    def test_3_habilitado_roda(self):
        self._patch()
        self._systemctl("enabled", 0)
        rc, ch, _ = self._rodar(self._carregar())
        registrar("P10-3", "patch, timer próprio enabled", "supervisor roda como antes", {"supervisor_rodou": self._tem_sup(ch)}, self._tem_sup(ch))
        self.assertTrue(self._tem_sup(ch))

    def test_4_fail_closed(self):
        self._patch()
        casos = {"sem_systemctl": None, "enabled_runtime_rc0": ("enabled-runtime", 0), "enabled_rc1": ("enabled", 1), "masked": ("masked", 1),
                 "erro_vazio": ("", 1)}
        obs = {}
        for nome, arg in casos.items():
            if arg is None:
                (self.bin / "systemctl").unlink(missing_ok=True)
                os.environ["PATH"] = str(self.bin)
            else:
                self._systemctl(*arg)
            rc, ch, _ = self._rodar(self._carregar())
            obs[nome] = self._tem_sup(ch)
        bom = not any(obs.values())
        registrar("P10-4", list(casos), "nenhum caso duvidoso roda o supervisor", obs, bom)
        self.assertTrue(bom, obs)

    def test_5_timeout_do_systemctl(self):
        self._patch()
        self._systemctl("enabled", 0, dormir=15)
        m = self._carregar()
        rc, ch, _ = self._rodar(m)
        registrar("P10-5", "systemctl demora mais que o limite (10 s)", "não roda", {"supervisor_rodou": self._tem_sup(ch)}, not self._tem_sup(ch))
        self.assertFalse(self._tem_sup(ch))

    def test_6_plan_nao_executa(self):
        self._patch()
        self._systemctl("disabled", 1)
        rc, ch, saida = self._rodar(self._carregar(), plano=True)
        p = json.loads(saida)
        bom = ch == [] and p["supervisor"].startswith("pulado") and not any(SUP in c for c in p["comandos"]) and not (self.d / "audit.log").exists()
        registrar("P10-6", "--plan com timer disabled", "mostra o plano, não executa nada, não grava log", {"plano": p, "chamadas": ch}, bom)
        self.assertTrue(bom, p)

    def test_7_deep_mantem_auditoria_ampla(self):
        self._patch()
        self._systemctl("disabled", 1)
        rc, ch, _ = self._rodar(self._carregar(), modo="deep")
        obs = {"supervisor_rodou": self._tem_sup(ch), "ampla_rodou": any("tools/wide_operational_audit.py" in c for c in ch)}
        bom = not obs["supervisor_rodou"] and obs["ampla_rodou"]
        registrar("P10-7", "modo deep, timer disabled", "auditoria ampla roda; supervisor não", obs, bom)
        self.assertTrue(bom, obs)

    def test_8_idempotencia_e_reversao(self):
        a1 = self._patch()["estado"]
        a2 = self._patch()["estado"]
        rv = self._patch("--reverter")
        f = self.d / "isis_executive_audit_runner.py"
        f.write_text(f.read_text() + "\n# alterado\n")
        a3 = self._patch()["estado"]
        obs = {"aplicar": a1, "reaplicar": a2, "reverter": rv.get("estado"), "confere_original": rv.get("confere_original"), "sobre_alterado": a3}
        bom = (a1, a2, rv.get("estado"), rv.get("confere_original"), a3) == ("aplicado", "ja_aplicado", "revertido", True, "recusado_original_diverge")
        registrar("P10-8", "aplicar, reaplicar, reverter, aplicar sobre arquivo alterado", "idempotente; reversão volta ao sha original; recusa alterado", obs, bom)
        self.assertTrue(bom, obs)


if __name__ == "__main__":
    unittest.main(verbosity=2)
