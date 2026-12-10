import shutil, subprocess, sys, os, re
ROOT = "/home/user/deploy"; W = "/tmp/claude-0/s/346344942826/scratchpad/mut"
M = [
 ("N01 sem revalidacao de travas no despacho", "src/isis_exec_flow/dispatch.py", 'reasons = list(self.g.check(man["route"], ckey, man["task_id"]))', 'reasons = []'),
 ("N02 sem checar integridade do plano no despacho", "src/isis_exec_flow/dispatch.py", 'if not man or not MX.plan_integrity(plan) or', 'if not man or False or'),
 ("N03 rota do manifesto nao comparada", "src/isis_exec_flow/dispatch.py", 'raise Blocked("rota do manifesto diverge da rota do contato", "EF_ROTA_DIVERGENTE")', 'pass'),
 ("N04 task_rev nao revalidado no despacho", "src/isis_exec_flow/dispatch.py", 'if tv["task_rev"] != man["task_rev"]:', 'if False:'),
 ("N05 basis_hash nao revalidado no despacho", "src/isis_exec_flow/dispatch.py", 'if tv["basis_hash"] != plan["basis_hash"]:', 'if False:'),
 ("N06 expiracao ignorada no despacho", "src/isis_exec_flow/dispatch.py", 'if self.clock() > plan["expires"]:\n            reasons.append', 'if False:\n            reasons.append'),
 ("N07 recuperacao de IDs sem espera de 120 s", "src/isis_exec_flow/dispatch.py", 'RECOVER_AFTER_S = 120.0', 'RECOVER_AFTER_S = 0.0'),
 ("N08 recuperacao exige >120 em vez de >=", "src/isis_exec_flow/dispatch.py", '>= RECOVER_AFTER_S', '> RECOVER_AFTER_S'),
 ("N09 relogio de alerta reinicia na familia de abertura", "src/isis_exec_flow/dispatch.py", 'keep_since=(c["state"] in fam and state in fam),', 'keep_since=False,'),
 ("N10 executor ignora flag handoff", "src/isis_exec_flow/handoff.py", 'self.flags.require("handoff")                                   # rollback', 'pass                                   # rollback'),
 ("N11 executor ignora estado suspenso", "src/isis_exec_flow/handoff.py", 'if c["state"] not in ACTIVE:\n            raise Blocked("contato suspenso', 'if False:\n            raise Blocked("contato suspenso'),
 ("N12 fencing nao conferido", "src/isis_exec_flow/handoff.py", 'or c["fence"] != fence or', 'or False or'),
 ("N13 autoridade nao conferida com a aprovada", "src/isis_exec_flow/handoff.py", 'raise Blocked("autoridade da missao nao corresponde ao aprovado", "EF_AUTORIDADE")', 'pass'),
 ("N14 retomar sem exigir confirmacao de orfaos", "src/isis_exec_flow/handoff.py", 'if c["state"] == "AMBIGUOUS" and not assign_orphans:', 'if False:'),
 ("N15 intervalo minimo exclusivo (<=)", "src/isis_exec_flow/handoff.py", 'd0.get("last_ping", -1e18) < self.fp.min_interval_s:', 'd0.get("last_ping", -1e18) <= self.fp.min_interval_s:'),
 ("N16 intervalo minimo ignorado", "src/isis_exec_flow/handoff.py", 'if self.clock() - d0.get("last_ping", -1e18) < self.fp.min_interval_s:', 'if False:'),
 ("N17 take-over nao suspende o envio em curso", "src/isis_exec_flow/handoff.py", 'self.s.event(mid, ck, "post_send_suspended"', 'self.s.event(mid, ck, "post_send_suspended_off"'),
 ("N18 aprovacao sem verificar assinatura", "src/isis_exec_flow/matrix.py", 'or not verify_auth_sig(self.key, auth):', 'or False:'),
 ("N19 aprovacao sem integridade do plano", "src/isis_exec_flow/matrix.py", 'if not plan_integrity(plan) or auth.get("plan_hash") != plan["hash"]:', 'if auth.get("plan_hash") != plan["hash"]:'),
 ("N20 aprovacao sem expiracao", "src/isis_exec_flow/matrix.py", 'if self.clock() > plan["expires"]:\n            raise Blocked("aprovacao expirada"', 'if False:\n            raise Blocked("aprovacao expirada"'),
 ("N21 aprovacao sem conferir rota do contato", "src/isis_exec_flow/matrix.py", 'if route_canonical(c["route"]) != m["route"]:', 'if False:'),
 ("N22 aprovacao sem exigir AWAITING_APPROVAL", "src/isis_exec_flow/matrix.py", 'if not c or c["state"] != "AWAITING_APPROVAL":', 'if not c:'),
 ("N23 aprovacao sem nonce persistido", "src/isis_exec_flow/matrix.py", 'if not self.store.use_nonce(auth["nonce"], mid):', 'if False:'),
 ("N24 aprovacao sem conferir task_rev/basis", "src/isis_exec_flow/matrix.py", 'if tv["basis_hash"] != plan["basis_hash"] or tv["task_rev"] != plan["task_rev"]:', 'if False:'),
 ("N25 aprovacao aceita qualquer ator", "src/isis_exec_flow/matrix.py", 'or auth.get("actor") not in CONTROL_ACTORS', 'or False'),
 ("N26 nonce nao persistido (sempre novo)", "src/isis_exec_flow/store.py", 'except sqlite3.IntegrityError:', 'except ZeroDivisionError:'),
 ("N27 CAS sem versao", "src/isis_exec_flow/store.py", 'where mission_id=? and ckey=? and version=?" % ",".join(cols),', 'where mission_id=? and ckey=? and version>=?" % ",".join(cols),'),
 ("N28 entrada sem deduplicacao", "src/isis_exec_flow/store.py", 'insert into inbound values', 'insert or replace into inbound values'),
 ("N29 saida livre: dinheiro nao barrado", "src/isis_exec_flow/policy.py", 'if MONEY.search(n): why.append("dinheiro_ou_pagamento")', 'pass'),
 ("N30 saida livre: link nao barrado", "src/isis_exec_flow/policy.py", 'if URL.search(n): why.append("link")', 'pass'),
 ("N31 saida livre: autoria do Valmont", "src/isis_exec_flow/policy.py", 'if IMPERSONATION.search(n): why.append("autoria_valmont")', 'pass'),
 ("N32 saida livre: dado privado soletrado", "src/isis_exec_flow/policy.py", 'or spelled(n) & {"cpf", "cnpj", "senha", "pix", "cvv", "token"}): why', 'or False): why'),
 ("N33 saida livre: autorizacao afirmada", "src/isis_exec_flow/policy.py", 'if AUTH_CLAIM.search(n): why.append("afirma_autorizacao")', 'pass'),
 ("N34 alcada sempre OK", "src/isis_exec_flow/policy.py", 'return "OK" if action_type in self.allowed else "NEEDS_DECISION"', 'return "OK"'),
 ("N35 previa R1 nao consumida", "src/isis_exec_flow/r1port.py", '        row["consumed"] = True\n    def reserve', '        pass\n    def reserve'),
 ("N36 guard aceita travessao/marcador", "src/isis_exec_flow/r1port.py", "    if any(x in p for x in", "    if False and any(x in p for x in"),
 ("N37 adaptador nao converte IntegrityError", "src/isis_exec_flow/r1port.py", 'if type(e).__name__ == "IntegrityError" and', 'if False and'),
 ("N38 mission persist ignora flag briefing", "src/isis_exec_flow/mission.py", 'raise Blocked("briefing sem persistencia confirmada", "EF_PERSISTENCIA")', 'pass'),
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
