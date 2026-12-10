import shutil, subprocess, sys, os, re
ROOT = "/home/user/deploy"; W = "/tmp/claude-0/s/346344942826/scratchpad/mut"
M = [
 ("N03 rota do manifesto nao comparada", "src/isis_exec_flow/dispatch.py", 'raise Blocked("rota do manifesto diverge da rota do contato", "EF_ROTA_DIVERGENTE")', 'pass'),
 ("N12 fencing nao conferido", "src/isis_exec_flow/handoff.py", 'or c["fence"] != fence or', 'or False or'),
 ("N24a aprovacao sem conferir basis", "src/isis_exec_flow/matrix.py", 'if tv["basis_hash"] != plan["basis_hash"] or tv["task_rev"] != plan["task_rev"]:', 'if tv["task_rev"] != plan["task_rev"]:'),
 ("N24b aprovacao sem conferir task_rev", "src/isis_exec_flow/matrix.py", 'if tv["basis_hash"] != plan["basis_hash"] or tv["task_rev"] != plan["task_rev"]:', 'if tv["basis_hash"] != plan["basis_hash"]:'),
 ("N25 aprovacao aceita qualquer ator", "src/isis_exec_flow/matrix.py", 'or auth.get("actor") not in CONTROL_ACTORS', 'or False'),
 ("N29 saida: dinheiro nao barrado", "src/isis_exec_flow/policy.py", 'if MONEY.search(n): why.append("dinheiro_ou_pagamento")', 'pass'),
 ("N30 saida: link nao barrado", "src/isis_exec_flow/policy.py", 'if URL.search(n): why.append("link")', 'pass'),
 ("N31 saida: autoria do Valmont", "src/isis_exec_flow/policy.py", 'if IMPERSONATION.search(n): why.append("autoria_valmont")', 'pass'),
 ("N32 saida: dado privado soletrado", "src/isis_exec_flow/policy.py", 'if PRIVATE.search(n) or spelled(n) & {"cpf", "cnpj", "senha", "pix", "cvv", "token"}: why', 'if PRIVATE.search(n): why'),
 ("N39 saida: dado pessoal/contato", "src/isis_exec_flow/policy.py", 'if LONG_DIGITS.search(p) or EMAIL.search(p): why.append("dado_pessoal_ou_contato")', 'pass'),
 ("N40 saida: balao longo", "src/isis_exec_flow/policy.py", 'if len(p) > 600: why.append("balao_longo")', 'pass'),
]
surv = []
for name, f, old, new in M:
    shutil.rmtree(W, ignore_errors=True); shutil.copytree(ROOT, W, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    p = os.path.join(W, f); s = open(p).read()
    if old not in s: print("NAO APLICOU:", name); surv.append(name + " (nao aplicou)"); continue
    open(p, "w").write(s.replace(old, new, 1))
    r = subprocess.run([sys.executable, "-m", "unittest", "test_ef_v1", "test_ef_fuzz_replay", "test_ef_gaps", "test_ef_review"], cwd=W + "/tests", capture_output=True, text=True, timeout=300)
    tail = (r.stderr.strip().splitlines() or [""])[-1]
    morto = r.returncode != 0
    print(("MORTO     " if morto else "SOBREVIVEU ") + name + " | " + tail)
    if not morto: surv.append(name)
print("\nMUTANTES: %d | mortos: %d | sobreviventes: %d" % (len(M), len(M) - len(surv), len(surv)))
for x in surv: print("  sobreviveu:", x)
