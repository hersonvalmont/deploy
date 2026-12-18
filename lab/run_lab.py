#!/usr/bin/env python3
"""Executor reproduzivel da homologacao F2 (H01-H24) do laboratorio Uniplay + Isis.

Uso:  python3 lab/run_lab.py [--run-id ID]

Fase externa (sem guard): fotografa os hashes dos arquivos produtivos do repositorio, confirma que
`unshare -n` existe e reexecuta a si mesmo DENTRO de um namespace de rede sem interfaces externas,
com ambiente vazio (`env -i`) contendo apenas UNIPLAY_LAB_MODE=LAB e caminhos do run.
Se o namespace nao puder ser criado, PARA com ISOLAMENTO_NAO_ASSEGURADO (nenhum teste roda).
Fase interna: guard.activate() (fail-closed), roda H01-H24, grava resultados e evidencias.
Fase externa final: confere hashes produtivos de novo e gera o manifesto SHA-256."""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone

LAB = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(LAB)

CASOS = {
    "H01": ("Isolamento fail-closed", "guard"), "H02": ("Elegibilidade e rota", "D05"),
    "H03": ("Google TV/Android: P2P prioritario", "D06 D07"), "H04": ("Samsung/LG e foto do MAC no app", "D06"),
    "H05": ("Sistemas nao confirmados", "D06"),
    "H06": ("Catalogo, qualidade, viagem, replay, telas", "D02 D13 D19 D20 D21 D22"),
    "H07": ("Familia, controle parental, sugestoes", "D18 D23"), "H08": ("Precos e modalidade", "D01 D05 D07 D09"),
    "H09": ("Teste unico", "D04"), "H10": ("Prontidao antes do teste; alerta unico", "D03 D12"),
    "H11": ("Teste 14h -> 20h; entrega posterior", "D03 D04 D14"),
    "H12": ("Scheduler 22h -> 04h; janela; reinicio; concorrencia", "D03 D14 janela"),
    "H13": ("R1 e entrega; falha de entrega", "R1"), "H14": ("Retorno pos-teste", "D14"),
    "H15": ("Comprovante Pix; sem confirmacao Valmont", "D16"),
    "H16": ("Conversao no mesmo login; timeout/ambiguo/concorrencia", "D14 D16"),
    "H17": ("Duo/Familia, ativacao parcial, migracao", "D08 D09"), "H18": ("Lembrete de renovacao", "D15"),
    "H19": ("Retorno pos-vencimento", "D10"), "H20": ("Cancelamento", "D17"),
    "H21": ("Falha tecnica e compensacao", "D11 D12"), "H22": ("Resiliencia: crash, reinicio, replay", "idempotencia"),
    "H23": ("Privacidade dos artefatos", "privacidade"), "H24": ("Encerramento: efeitos externos e producao", "aceite"),
}


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def arquivos_produtivos():
    out = subprocess.run(["git", "-C", REPO, "ls-files"], capture_output=True, text=True, check=True).stdout.split()
    return {rel: sha(os.path.join(REPO, rel)) for rel in out if not rel.startswith("lab/")}


def externo(run_id):
    run_dir = os.path.join(LAB, "evidencias", run_id)
    if os.path.exists(run_dir):
        shutil.rmtree(run_dir)
    os.makedirs(run_dir)
    snap = {"repo": REPO, "arquivos": arquivos_produtivos(), "em": datetime.now(timezone.utc).isoformat()}
    json.dump(snap, open(os.path.join(run_dir, "prod_snapshot_pre.json"), "w"), indent=1)
    if not shutil.which("unshare") or subprocess.run(["unshare", "-n", "true"]).returncode != 0:
        json.dump({"veredito": "ISOLAMENTO_NAO_ASSEGURADO", "motivo": "unshare -n indisponivel"},
                  open(os.path.join(run_dir, "results.json"), "w"))
        print("ISOLAMENTO_NAO_ASSEGURADO: etapa interrompida, nenhum teste executado")
        return 3
    env_removidas = sorted(os.environ)
    cmd = ["unshare", "-n", "env", "-i", f"PATH={os.environ.get('PATH', '/usr/bin:/bin')}",
           "UNIPLAY_LAB_MODE=LAB", f"LAB_RUN_DIR={run_dir}", f"LAB_RUN_ID={run_id}", "LAB_IN_NETNS=1",
           f"HOME={run_dir}", "PYTHONHASHSEED=0", "PYTHONDONTWRITEBYTECODE=1", "TZ=America/Sao_Paulo",
           sys.executable, "-B", os.path.abspath(__file__), "--interno", "--run-id", run_id]
    json.dump({"comando": cmd[:4] + ["(PATH)"] + cmd[5:], "variaveis_do_shell_descartadas": len(env_removidas)},
              open(os.path.join(run_dir, "isolamento_externo.json"), "w"), indent=1)
    rc = subprocess.run(cmd).returncode
    pos = arquivos_produtivos()
    alterados = sorted(k for k in set(snap["arquivos"]) | set(pos) if snap["arquivos"].get(k) != pos.get(k))
    json.dump({"alterados": alterados, "total": len(pos)}, open(os.path.join(run_dir, "prod_snapshot_pos.json"), "w"), indent=1)
    if alterados:
        print("FALHA: arquivos produtivos alterados:", alterados)
        rc = rc or 4
    manifesto(run_dir)
    print(f"\nEvidencias: {os.path.relpath(run_dir, REPO)}  (rc={rc})")
    return rc


def manifesto(run_dir):
    linhas = []
    base = [os.path.join(LAB, p) for p in ("run_lab.py", "README.md")]
    for root, _, files in os.walk(LAB):
        if "__pycache__" in root or root.startswith(os.path.join(LAB, "evidencias")):
            continue
        for f in files:
            base.append(os.path.join(root, f))
    for root, _, files in os.walk(run_dir):
        for f in files:
            if f != "MANIFEST.sha256":
                base.append(os.path.join(root, f))
    for p in sorted(set(x for x in base if os.path.isfile(x))):
        linhas.append(f"{sha(p)}  {os.path.relpath(p, REPO)}")
    with open(os.path.join(run_dir, "MANIFEST.sha256"), "w") as f:
        f.write("\n".join(linhas) + "\n")


def interno(run_id):
    import unittest
    sys.path.insert(0, LAB)
    sys.path.insert(0, os.path.join(LAB, "tests"))
    run_dir = os.environ["LAB_RUN_DIR"]
    from uniplay_lab import guard
    try:
        ativ = guard.activate(run_dir, require_netns=True)
    except guard.IsolationError as e:
        json.dump({"veredito": "ISOLAMENTO_NAO_ASSEGURADO", "motivo": str(e)}, open(os.path.join(run_dir, "results.json"), "w"))
        print("ISOLAMENTO_NAO_ASSEGURADO:", e)
        return 3
    iso_ev = {"ativacao": ativ, "env_no_processo": sorted(os.environ), "sonda_kernel_inicial": guard.raw_kernel_probe()}
    import test_homologacao_h01_h24 as T

    class R(unittest.TextTestResult):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self.reg = {}

        def startTest(self, t):
            self._t0 = time.time()
            super().startTest(t)

        def _set(self, t, st, info=None):
            self.reg[t._testMethodName[5:8]] = {"teste": t._testMethodName, "resultado": st,
                                                "duracao_s": round(time.time() - self._t0, 3), "erro": info}

        def addSuccess(self, t):
            super().addSuccess(t); self._set(t, "APROVADO")

        def addFailure(self, t, err):
            super().addFailure(t, err); self._set(t, "REPROVADO", self._exc_info_to_string(err, t)[-1500:])

        def addError(self, t, err):
            super().addError(t, err); self._set(t, "ERRO", self._exc_info_to_string(err, t)[-1500:])

    suite = unittest.defaultTestLoader.loadTestsFromTestCase(T.TestHomologacao)
    res = unittest.TextTestRunner(verbosity=2, resultclass=R, stream=sys.stdout).run(suite)
    iso_ev["bloqueios_egress"] = guard.BLOCKS
    iso_ev["sonda_kernel_final"] = guard.raw_kernel_probe()
    iso_ev["netns_final"] = guard.netns_status()
    json.dump(iso_ev, open(os.path.join(run_dir, "isolamento_interno.json"), "w"), indent=1, ensure_ascii=False, default=str)
    aprov = sum(1 for v in res.reg.values() if v["resultado"] == "APROVADO")
    veredito = "APROVADO_24_24" if aprov == 24 and len(res.reg) == 24 else f"NAO_APROVADO_{aprov}_24"
    json.dump({"run_id": run_id, "veredito": veredito, "aprovados": aprov, "total": len(res.reg), "casos": res.reg,
               "contadores": T.RESUMOS}, open(os.path.join(run_dir, "results.json"), "w"), indent=1, ensure_ascii=False,
              default=str)
    with open(os.path.join(run_dir, "MATRIZ_H01_H24.md"), "w") as f:
        f.write(f"# Matriz H01-H24 - run `{run_id}`\n\nVeredito do run: **{veredito}** ({aprov}/24)\n\n")
        f.write("| Caso | Cenario | Decisoes | Resultado | Evidencia |\n|---|---|---|---|---|\n")
        for k, (titulo, dec) in CASOS.items():
            r = res.reg.get(k, {"resultado": "NAO_EXECUTADO"})
            f.write(f"| {k} | {titulo} | {dec} | {r['resultado']} | `cases/{k}/evidence.json` |\n")
    print("VEREDITO:", veredito)
    return 0 if veredito == "APROVADO_24_24" else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--interno", action="store_true")
    ap.add_argument("--run-id", default=datetime.now(timezone.utc).strftime("F2-%Y%m%dT%H%M%SZ"))
    a = ap.parse_args()
    sys.exit(interno(a.run_id) if a.interno else externo(a.run_id))
