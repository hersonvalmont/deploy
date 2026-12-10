import subprocess, shutil, os, sys
SRC="/home/user/deploy"; W="/tmp/qa-review/work"
M=[]
def m(i,f,old,new): M.append((i,f,old,new))
G="gate.py";D="dispatch.py";H="handoff.py";X="matrix.py";S="mission.py"
m("A01a",D,'if not self._set(mid, ckey, "OPENING_RESERVED", attempt=cid, reserved_at=self.clock()):','self._set(mid, ckey, "OPENING_RESERVED", attempt=cid, reserved_at=self.clock())\n        if False:')
m("A01b",G,'if version is not None and c["version"] != version:','if False:')
m("A01c",D,'version=cur["version"] if self._mine(cur, cid) else -1','version=None')
m("A01d",D,'''        if c0["state"] != "APPROVED":''','''        if False:''')
m("A02a",G,'''    if m["state"] in TERMINAL or c["state"] in TERMINAL:
            return ["encerrado"]''','''    if False:
            return ["encerrado"]''')
m("A02b",H,'''                if c["state"] not in TERMINAL:
                    in_flight''','''                if False:
                    in_flight''')
m("A03a",H,'if not approved or auth.envelope_hash != approved.get("authority_hash"):','if False:')
m("A03b",G,'r.append("sem_aprovacao_vigente")','pass')
m("A03c",G,'r.append("autoridade_diverge_do_aprovado")','pass')
m("A03d",H,'''            auth = self.h.authority(mid)                                 # lida AGORA (depois do decide): revisao no meio revoga (A03)''','''            auth = P.authority_from(self.s.mission(mid)["body"].get("authority") or {})''')
m("A04a",H,'reasons = ["acao_ja_executada_ou_em_curso"]','pass')
m("A04b",H,'''if not self.s.action_begin(akey, mid, ck, "followup"):''','''if False:''')
m("A04c",H,'''if done:
                    self.s.finish_inbound''','''if True:
                    self.s.finish_inbound''')
m("A05a",H,'''and re.search(r"(?<![\\d.,])" + re.escape(v) + r"(?![\\d])", inbound[ref])''','''and True''')
m("A05b",H,'if moeda == "BRL" and self.MONEY_RE.match(v)','if True')
m("A05c",H,'''elif k == "quote_obtained" and ref in inbound:''','''elif k == "quote_obtained" and ref in inbound and False:''')
m("A06a",G,'''if others:''','''if False:''')
m("A06b",H,'''target = "FOLLOWUP_RECONCILE"; self.s.action_set(akey, "UNKNOWN", cid)''','''target = "WAITING"; self.s.action_set(akey, "RECONCILED", cid)''')
m("A07a",X,'''if not is_individual(d["route"]):''','''if False:''')
m("A07b",S,'''if not is_individual(c["route"]):
            raise Blocked("rota nao''','''if False:
            raise Blocked("rota nao''')
m("A07c",G,'''if not is_individual(c["route"]):''','''if False:''')
m("A07d",H,'''if route_canonical(c["route"]) == route and c["state"] not in TERMINAL]''','''if True]''') if False else None
m("A08a",G,'self.g.check(c["route"], ck, m["task_id"])','self.g.check(c["route"], ck, None)')
m("A08b",G,'self.g.check(c["route"], ck, m["task_id"])','[]')
m("A09a",H,'reasons += P.validate_outbound(parts)','pass')
m("A09b",H,'reasons += why','pass')
m("A10a",X,'''or any(m["task_id"] != ms0["task_id"] for m in plan["manifests"]):''','''or False:''')
m("A10b",X,'if not ms0 or ms0["task_id"] != plan["task_id"]','if not ms0')
m("A10c",G,'if not (plan.get("task_id") == man.get("task_id") == m["task_id"]) if man else True:','if False:')
m("A10d",G,'if task_id_expected is not None and task_id_expected != m["task_id"]:','if False:')
m("A11a",H,'''            else:
                    self.s.release_inbound(msg["msg_id"], msg["scope"], owner)''','''            else:
                    self.s.finish_inbound(msg["msg_id"], msg["scope"], owner, "processed")''') if False else None
m("A11b",H,'''                done = bool(r.get("sent")) or r.get("state") == "NEEDS_DECISION" or r.get("why") == "sem_acao"''','''                done = True''')
m("A12a",G,'''if dl is not None and self.clock() > dl:''','''if False:''')
m("A12b",G,'''if self.clock() > ap.get("expires", 0) and c["state"] == "APPROVED":''','''if False:''')
m("A12c",S,'tzinfo=TZ_DEFAULT)\n    else','tzinfo=timezone.utc)\n    else') if False else None
m("A12d",S,'''d = d.replace(hour=23, minute=59, second=59, tzinfo=TZ_DEFAULT)''','''d = d.replace(hour=0, minute=0, second=0, tzinfo=TZ_DEFAULT)''')
m("A12e",S,'''if d.tzinfo is None:
            d = d.replace(tzinfo=TZ_DEFAULT)''','''if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)''')
m("A13a",H,'''        with self.s.tx():
            reasons = self.gate.followup(mid, ck, owner, fence, akey)
            if not reasons:
                self.s.action_set(akey, "SENT", cid)''','''        with self.s.tx():
            reasons = []
            if not reasons:
                self.s.action_set(akey, "SENT", cid)''')
m("A13b",G,'''f = self._flag("handoff")
        if f:
            return [f]
        c = self.s.contact''','''c = self.s.contact''')
m("A13c",H,'''        self.flags.require("handoff")                                   # rollback''','''        pass  # rollback''')
m("A13d",G,'''            return "flag_%s_ilegivel" % name           # falha fechada''','''            return None''')
m("A14a",H,'required = max([approved_kind] + ([required] if required else []), key=lambda k: EVIDENCE_RANK[k])','required = required or approved_kind')
m("A14b",S,'''    return "response_received" if t else "delivered"''','''    return "delivered"''')
m("A14c",S,'"completion_kind": completion_kind(f.get("criterio_conclusao"))','"completion_kind": "delivered"')
m("A14d",H,'''if approved_kind not in EVIDENCE_RANK or (required is not None and required not in EVIDENCE_RANK):''','''if False:''')
m("A15a",X,'''        with self.store.tx():                              # UNICO commit''','''        if True:                              # UNICO commit''')
m("A15b",X,'''            if not self.store.use_nonce(auth["nonce"], mid):''','''            if False:''')
# extras / lacunas
m("X01",G,'''briefing_alterado")
        if tv["task_rev"] != plan["task_rev"]:''','''briefing_alterado")
        if False:''') if False else None
m("X02",G,'''r.append("contato_em_duas_tarefas")''','''pass''')
m("X03",G,'''r.append("tarefa_revisada")
            if self.clock''','''pass
            if self.clock''')
m("X04",G,'''r.append("briefing_alterado")
            if tv["task_rev"]''','''pass
            if tv["task_rev"]''')
m("X05",G,'''r.append("continuidade_desabilitada")''','''pass''')
m("X06",G,'''r.append("fencing_invalido_ou_lease_expirado")''','''pass''')
m("X07",G,'''or c["data"].get("plan_hash") != plan["hash"] or (ap and ap.get("plan_hash") != plan["hash"]):''','''or False:''')
m("X08",G,'''if man and route_canonical(c["route"]) != man["route"]:''','''if False:''')
m("X09",G,'''if attempt is not None and c["data"].get("attempt") != attempt:''','''if False:''')
m("X10",G,'''if self.clock() > plan["expires"] and c["state"] == "APPROVED":''','''if False:''')
m("X11",D,'''if not self.s.action_begin(akey, mid, ckey, "opening"):''','''if False:''')
m("X12",D,'''MS.ensure_can_open(self.s, mid)''','''pass''')
m("X13",D,'''self.flags.require("matrix")                       # flag''','''pass  # flag''')
m("X14",D,'''if self.r1.claim(cid, man["task_id"], man["route"], man["parts"]) != "OK":''','''if False:''')
m("X15",D,'''            self._set(mid, ckey, "UNKNOWN", motivo="transporte_incerto")   # sem retry cego''','''            self._set(mid, ckey, "BLOCKED", motivo="transporte_incerto")''')
m("X16",D,'''if not ids:
            self._set(mid, ckey, "UNKNOWN", motivo="sem_ids"''','''if not ids:
            self._set(mid, ckey, "BLOCKED", motivo="sem_ids"''')
m("X17",D,'''if c["state"] == "OPENING_RESERVED":
                    self.s.update_contact(mid, ckey, c["version"], state="BLOCKED"''','''if True:
                    self.s.update_contact(mid, ckey, c["version"], state="BLOCKED"''')
m("X18",D,'''if c["state"] not in FROM.get(state, {state}):''','''if False:''')
m("X19",H,'''            if d0.get("pings", 0) >= self.fp.max_attempts:''','''            if False:''')
m("X20",H,'''if self.clock() - d0.get("last_ping", -1e18) < self.fp.min_interval_s:''','''if False:''')
m("X21",H,'''        if c["state"] in SUSPENDED:
            raise Blocked("estado %s impede''','''        if False:
            raise Blocked("estado %s impede''')
m("X22",H,'''if self.s.routes_in_other_missions(c["route"], mid):
            raise Blocked("contato em duas''','''if False:
            raise Blocked("contato em duas''')
m("X23",H,'''if valid and c["lease_owner"] != owner:''','''if False:''')
m("X24",H,'''fence = c["fence"] if renew else c["fence"] + 1''','''fence = c["fence"]''')
m("X25",H,'''if c["lease_owner"] != owner or c["fence"] != fence or (c["lease_exp"] or 0) < self.clock():
            raise Blocked("fencing''','''if False:
            raise Blocked("fencing''')
m("X26",H,'''if c["state"] not in ACTIVE:
            raise Blocked("contato suspenso''','''if False:
            raise Blocked("contato suspenso''')
m("X27",H,'''if flags.get("asks_private"): reasons.append''','''if False: reasons.append''')
m("X28",H,'''if flags.get("claims_authority"): reasons.append''','''if False: reasons.append''')
m("X29",H,'''if auth.classify(action.get("type")) != "OK":''','''if False:''')
m("X30",H,'''if c["state"] == "AMBIGUOUS" and not assign_orphans:''','''if False:''')
m("X31",H,'''self._actor(actor, TAKEOVER_ACTORS)''','''pass''')
m("X32",H,'''        if not human:
            self.check_fence''','''        if False:
            self.check_fence''')
m("X33",H,'''if EVIDENCE_RANK[required] >= EVIDENCE_RANK["service_contracted"] and not human:''','''if False:''')
m("X34",H,'''elif k == "response_received" and ref in inbound:''','''elif k == "response_received":''')
m("X35",H,'''if k == "delivered" and ref == c["data"].get("attempt") and''','''if k == "delivered" and''')
m("X36",H,'''if tv["basis_hash"] != body["basis_hash"] or tv["task_rev"] != body["task_rev"]:''','''if False:''')
m("X37",H,'''                    if len(owner) != 1:''','''                    if False:''') if False else None
m("X38",H,'''self.s.update_contact(mid, ck, c["version"], state=state, fence=c["fence"] + 1, lease_owner=None, lease_exp=None,
                                      data={**c["data"], "prev_state"''','''self.s.update_contact(mid, ck, c["version"], state=state, fence=c["fence"], lease_owner=c["lease_owner"], lease_exp=c["lease_exp"],
                                      data={**c["data"], "prev_state"''')
m("X39",X,'''if self.clock() > plan["expires"]:
            raise Blocked("aprovacao expirada"''','''if False:
            raise Blocked("aprovacao expirada"''')
m("X40",X,'''if not plan_integrity(plan) or auth.get("plan_hash") != plan["hash"]:''','''if False:''')
m("X41",X,'''if any(k == "matrix_approved" and p["plan_hash"] == plan["hash"] for k, _, p in self.store.events(mid)):''','''if False:''')
m("X42",X,'''if route_canonical(c["route"]) != m["route"]:
                    raise''','''if False:
                    raise''')
m("X43",X,'''if tv["basis_hash"] != plan["basis_hash"] or tv["task_rev"] != plan["task_rev"]:
            raise''','''if False:
            raise''')
m("X44",S,'''if not any(k == "briefing_persisted" for k, _, _ in store.events(mission_id)):''','''if False:''')
m("X45",G,'''SUSPENDED''','''SUSPENDED''') if False else None
M=[x for x in M if x]
only=sys.argv[1:] 
res=[]
for i,f,old,new in M:
    if only and i not in only: continue
    if os.path.exists(W): shutil.rmtree(W)
    shutil.copytree(SRC,W,ignore=shutil.ignore_patterns(".git","__pycache__"))
    p=f"{W}/src/isis_exec_flow/{f}"; s=open(p).read()
    if s.count(old)!=1: res.append((i,"NOAPPLY %d"%s.count(old),"")); continue
    open(p,"w").write(s.replace(old,new))
    out={}
    for mod in ("test_ef_v11","ALL"):
        mods=["test_ef_v11"] if mod=="test_ef_v11" else "test_ef_v1 test_ef_review test_ef_gaps test_ef_fuzz_replay test_ef_integracao".split()
        r=subprocess.run(["python3","-m","unittest"]+mods,cwd=W+"/tests",env={**os.environ,"PYTHONPATH":"../src:."},capture_output=True,text=True,timeout=300)
        tail=r.stderr.strip().splitlines()
        fails=[l for l in tail if l.startswith(("FAIL:","ERROR:"))]
        out[mod]=("KILLED %d"%len(fails)) if r.returncode else "SURVIVED"
        if mod=="test_ef_v11" and r.returncode: out["names"]=",".join(l.split()[1] for l in fails[:3])
    res.append((i,out["test_ef_v11"],out["ALL"]+" "+out.get("names","")))
    print(res[-1],flush=True)
