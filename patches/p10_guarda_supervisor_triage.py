#!/usr/bin/env python3
"""P10 (preexistente, AE-V1 rodada 3): o supervisor executivo (com os patches do Commitment Control #2449) roda a cada 3 h por
dentro da triagem executiva (isis-executive-triage.timer > isis_executive_audit_runner.py --mode triage > supervisor run
--no-notify), embora o timer PRÓPRIO do supervisor esteja desabilitado.

Correção mínima e separada, só no runner: o supervisor passa a rodar por ele apenas quando o timer próprio
(isis-control-executive-supervisor.timer) responde "enabled" ao systemctl. Fail-closed: erro, ausência do systemctl ou qualquer
outra resposta = não roda (o pulo fica registrado no log). A auditoria de integridade, a revisão preventiva e o modo deep seguem
como antes; a triagem executiva NÃO é desligada. Opção nova --plan: mostra o que rodaria, sem rodar nada.

Efeito colateral conhecido: attention.json e attention.md do supervisor deixam de ser atualizados enquanto o timer próprio
estiver desabilitado; a revisão preventiva passa a apontar a fonte "supervisor" como desatualizada (isso é verdade).

Uso: p10_guarda_supervisor_triage.py --dir PASTA [--reverter] [--verificar]
Não toca produção por conta própria (a pasta é sempre informada) e não reinicia serviço. Backup .bak-p10 ao lado do alvo."""
import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

ALVO = "isis_executive_audit_runner.py"
MARCA = "P10-SUPERVISOR-GUARD"
BAK = ".bak-p10"
SHA_ORIGINAL = "320260d53cdd73551e2f10ef4fb4a43403b201726c2d9bf54b8346ed2722b0c1"

HUNKS = [
    ('''def run(cmd):
    p=subprocess.run(cmd,cwd=ROOT,text=True,capture_output=True,timeout=180)
    return {'cmd':cmd,'rc':p.returncode,'stdout':p.stdout[-4000:],'stderr':p.stderr[-2000:]}
''', '''def run(cmd):
    p=subprocess.run(cmd,cwd=ROOT,text=True,capture_output=True,timeout=180)
    return {'cmd':cmd,'rc':p.returncode,'stdout':p.stdout[-4000:],'stderr':p.stderr[-2000:]}

# P10-SUPERVISOR-GUARD (AE-V1 rodada 3): o supervisor executivo só roda por este runner quando o timer PRÓPRIO dele está
# habilitado. Fail-closed: erro, ausência do systemctl ou resposta diferente de "enabled" = não roda. A auditoria de
# integridade, a revisão preventiva e o modo deep seguem como antes.
SUPERVISOR_TIMER='isis-control-executive-supervisor.timer'
SUPERVISOR_CMD=['/usr/bin/python3','tools/isis_control_executive_supervisor.py','run','--no-notify']
def supervisor_habilitado():
    try:
        p=subprocess.run(['systemctl','is-enabled',SUPERVISOR_TIMER],text=True,capture_output=True,timeout=10)
        return p.returncode==0 and p.stdout.strip()=='enabled'
    except Exception:
        return False
def plano(mode):
    sup=supervisor_habilitado()
    cmds=([SUPERVISOR_CMD] if sup else [])+[['/usr/bin/python3','tools/isis_auditoria_integridade.py','run']]
    if mode=='deep':cmds.append(['/usr/bin/python3','tools/wide_operational_audit.py'])
    return {'mode':mode,'supervisor':'executa' if sup else 'pulado:timer_proprio_nao_habilitado','comandos':cmds,'revisao_preventiva':True}
'''),
    ('''ap.add_argument('--risk-review',action='store_true'); a=ap.parse_args()
    if a.risk_review: print(json.dumps(preventive_review(),ensure_ascii=False)); return 0
''', '''ap.add_argument('--risk-review',action='store_true'); ap.add_argument('--plan',action='store_true'); a=ap.parse_args()
    if a.risk_review: print(json.dumps(preventive_review(),ensure_ascii=False)); return 0
    if a.plan: print(json.dumps(plano(a.mode),ensure_ascii=False)); return 0
'''),
    ('''        results.append(run(['/usr/bin/python3','tools/isis_control_executive_supervisor.py','run','--no-notify']))
''', '''        if supervisor_habilitado():
            results.append(run(SUPERVISOR_CMD))
        else:
            results.append({'cmd':SUPERVISOR_CMD,'rc':0,'skipped':'supervisor_timer_proprio_nao_habilitado','stdout':'','stderr':''})
'''),
]


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def aplicar(pasta, verificar=False):
    f = Path(pasta) / ALVO
    s = f.read_text(encoding="utf-8")
    if MARCA in s:
        return {"arquivo": str(f), "estado": "ja_aplicado", "sha256": sha(f)}
    if sha(f) != SHA_ORIGINAL:
        return {"arquivo": str(f), "estado": "recusado_original_diverge", "sha256": sha(f)}
    for antes, _depois in HUNKS:
        if s.count(antes) != 1:
            return {"arquivo": str(f), "estado": "recusado_ancora", "ancora": antes[:80], "ocorrencias": s.count(antes)}
    novo = s
    for antes, depois in HUNKS:
        novo = novo.replace(antes, depois, 1)
    compile(novo, str(f), "exec")
    if verificar:
        return {"arquivo": str(f), "estado": "aplicavel"}
    shutil.copy2(f, str(f) + BAK)
    f.write_text(novo, encoding="utf-8")
    return {"arquivo": str(f), "estado": "aplicado", "sha256_antes": SHA_ORIGINAL, "sha256_depois": sha(f), "backup": str(f) + BAK}


def reverter(pasta):
    f = Path(pasta) / ALVO
    b = Path(str(f) + BAK)
    if not b.exists():
        return {"arquivo": str(f), "estado": "sem_backup", "sha256": sha(f)}
    if sha(b) != SHA_ORIGINAL:
        return {"arquivo": str(f), "estado": "backup_diverge_do_original", "sha256_backup": sha(b)}
    shutil.copy2(b, f)
    b.unlink()
    return {"arquivo": str(f), "estado": "revertido", "sha256": sha(f), "confere_original": sha(f) == SHA_ORIGINAL}


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--dir", required=True)
    a.add_argument("--reverter", action="store_true")
    a.add_argument("--verificar", action="store_true")
    o = a.parse_args()
    r = reverter(o.dir) if o.reverter else aplicar(o.dir, o.verificar)
    print(json.dumps(r, ensure_ascii=False, indent=1))
    return 0 if r["estado"] in ("aplicado", "ja_aplicado", "aplicavel", "revertido") else 2


if __name__ == "__main__":
    sys.exit(main())
