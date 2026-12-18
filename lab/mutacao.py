#!/usr/bin/env python3
"""Teste de mutacao: prova que a matriz H01-H24 detecta defeitos plantados.

Para cada mutacao, copia lab/ para um diretorio temporario, aplica UMA alteracao que quebra uma trava,
roda a fase interna (mesmo isolamento: unshare -n + env -i + guard) e exige que ao menos um caso
esperado reprove. Uso: python3 lab/mutacao.py <dir_saida>"""
import json
import os
import shutil
import subprocess
import sys

LAB = os.path.dirname(os.path.abspath(__file__))

MUTACOES = [
    ("M01", "despacho sem claim atomico (envio duplicado)", "uniplay_lab/engine.py",
     "        if cur.rowcount != 1:", "        if False:", {"H12"}),
    ("M02", "sem checagem de teste unico D04", "uniplay_lab/engine.py",
     "        if ant:\n            mesmo", "        if False:\n            mesmo", {"H09"}),
    ("M03", "ativa sem confirmacao do Pix", "uniplay_lab/engine.py",
     '        if p["status"] != "CONFIRMADO":  # nunca ativa', '        if False:  # nunca ativa', {"H15"}),
    ("M04", "sem retencao da janela noturna", "uniplay_lab/engine.py",
     "        if policy.em_janela_noturna(self.now()) and not self._conversa_ativa(cid):",
     "        if False:", {"H12", "H14", "H20"}),
    ("M05", "conversao cria usuario novo em vez de renovar o mesmo", "uniplay_lab/engine.py",
     '        if conta["usuario"]:  # D14', '        if False:  # D14', {"H16", "H17"}),
    ("M06", "sem bloqueio de socket", "uniplay_lab/guard.py",
     "        _install_socket_block()", "        pass", {"H01"}),
    ("M07", "senha da credencial gravada no outbox", "uniplay_lab/engine.py",
     'red = texto.replace(segredo, "[CREDENCIAL_REDIGIDA]") if segredo else texto\n        red = redact(red)',
     "red = texto", {"H11", "H23"}),
    ("M08", "lembrete 2 dias antes do vencimento", "uniplay_lab/engine.py",
     "if venc and venc.date() == agora.date():  # D15",
     "if venc and venc.date() == (agora + timedelta(days=2)).date():  # D15", {"H18"}),
    ("M09", "compensacao sem minimo de 1 dia", "uniplay_lab/policy.py",
     "dias_ofertaveis = max(1, math.ceil(horas_integrais / 24))",
     "dias_ofertaveis = int(horas_integrais // 24)", {"H21"}),
    ("M10", "retorno pos-teste ignora quem ja pagou", "uniplay_lab/engine.py",
     '            return False, "contratou_ou_pagamento_em_analise"', "            pass", {"H14"}),
]


def main(out):
    os.makedirs(out, exist_ok=True)
    relatorio = []
    for mid, desc, arq, antes, depois, esperados in MUTACOES:
        tmp = os.path.join(out, mid)
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.copytree(LAB, os.path.join(tmp, "lab"), ignore=shutil.ignore_patterns("evidencias", "__pycache__"))
        alvo = os.path.join(tmp, "lab", arq)
        src = open(alvo).read()
        assert src.count(antes) == 1, (mid, "ancora da mutacao nao encontrada ou ambigua")
        open(alvo, "w").write(src.replace(antes, depois))
        run_dir = os.path.join(tmp, "run")
        os.makedirs(run_dir)
        json.dump({"repo": tmp, "arquivos": {}}, open(os.path.join(run_dir, "prod_snapshot_pre.json"), "w"))
        cmd = ["unshare", "-n", "env", "-i", f"PATH={os.environ.get('PATH')}", "UNIPLAY_LAB_MODE=LAB",
               f"LAB_RUN_DIR={run_dir}", f"LAB_RUN_ID={mid}", f"HOME={run_dir}", "PYTHONHASHSEED=0",
               sys.executable, "-B", os.path.join(tmp, "lab", "run_lab.py"), "--interno", "--run-id", mid]
        subprocess.run(cmd, capture_output=True)
        res = json.load(open(os.path.join(run_dir, "results.json")))
        reprovados = sorted(k for k, v in res["casos"].items() if v["resultado"] != "APROVADO")
        detectada = bool(set(reprovados) & esperados)
        relatorio.append({"mutacao": mid, "descricao": desc, "casos_esperados": sorted(esperados),
                          "casos_reprovados": reprovados, "detectada": detectada})
        print(f"{mid} {'DETECTADA' if detectada else 'NAO DETECTADA'}: {desc} -> reprovados {reprovados}")
        shutil.rmtree(os.path.join(tmp, "lab"))
    json.dump(relatorio, open(os.path.join(out, "mutacao.json"), "w"), indent=1, ensure_ascii=False)
    ok = all(r["detectada"] for r in relatorio)
    print("MUTACAO:", "10/10 detectadas" if ok else "HA MUTACOES NAO DETECTADAS")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
