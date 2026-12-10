import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from isis_exec_flow.flags import Flags
from isis_exec_flow.store import Store, Faults
from isis_exec_flow.r1port import SimR1
from isis_exec_flow.sim import Clock, SimTransport, SimGuards, SimControl, SimMemory
from isis_exec_flow.briefing import Briefing
from isis_exec_flow import mission as MS, matrix as MX
from isis_exec_flow.dispatch import Dispatcher
from isis_exec_flow.handoff import Handoff, Executor
from isis_exec_flow.policy import FollowupPolicy
from isis_exec_flow.util import sign_auth

ALL_ON = {"briefing": True, "matrix": True, "handoff": True}
KEY = b"chave-sintetica-de-teste"   # F5: pertence ao canal autenticado, nunca a agentes/LLM
def route(i):
    return "55349990000%02d@s.whatsapp.net" % i

class World:
    """Sistemas externos (R1, transporte, Control, Memoria, travas) sobrevivem a 'reabrir'; o Store e recarregado do arquivo."""
    def __init__(self, flags=None):
        self.tmp = tempfile.mkdtemp(prefix="ef-")
        self.path = os.path.join(self.tmp, "mission.db")
        self.clock, self.faults = Clock(), Faults()
        self.flag_values = dict(ALL_ON if flags is None else flags)
        self.flags = Flags(override=None); self.flags._read = lambda: dict(self.flag_values)
        self.r1 = SimR1(self.clock)
        self.transport = SimTransport(self.r1)
        self.guards, self.control, self.memory = SimGuards(), SimControl(), SimMemory()
        self.taskview = {"task_rev": 1, "basis_hash": None}
        self.fp = FollowupPolicy(max_attempts=2, min_interval_s=100.0)   # SINTETICO (teste)
        self.reopen()
    def reopen(self):
        try:
            self.store.close()
        except Exception:
            pass
        self.store = Store(self.path, faults=self.faults, clock=self.clock)
        self.approvals = MX.Approvals(self.store, self.flags, self.clock, KEY, lambda: dict(self.taskview))
        self.disp = Dispatcher(self.store, self.r1, self.transport, self.guards, self.flags, self.clock,
                               lambda: dict(self.taskview), recover=lambda cid: self.transport.log.get(cid))
        self.ho = Handoff(self.store, self.flags, self.clock)
    def mission(self, n=3, key="k1", objetivo="Orcamento de aliancas", extra=None, allowed=("ask_question", "followup_ping")):
        fields = {"objetivo": objetivo, "escopo": "orcamento", "destinatarios": [route(i) for i in range(1, n + 1)],
                  "alcada": "sem_gasto", "prioridade": "P2", "acoes_permitidas": list(allowed), "acoes_proibidas": [], "autoria": "isis", **(extra or {})}
        self.briefing = Briefing(key, fields)
        self.taskview["basis_hash"] = self.briefing.basis_hash
        tid, _ = MS.find_or_create_task(self.control, "valmont", objetivo, "orcamento", objetivo)
        self.contacts = [{"ckey": "c%d" % i, "route": route(i), "nome": ["Ana", "Bia", "Caio", "Davi", "Edu"][i - 1]} for i in range(1, n + 1)]
        out = MS.persist(self.store, self.control, self.memory, self.briefing, "valmont", tid, self.contacts, task_rev=self.taskview["task_rev"])
        self.mid, self.tid = out["mission_id"], tid
        return out
    def plan(self, template=("Oi, tudo bem?", "Preciso de um orcamento."), selected=None, **kw):
        self.p = MX.build_plan(self.r1, self.guards, mission_id=self.mid, task_id=self.tid, task_rev=self.taskview["task_rev"],
                               basis_hash=self.taskview["basis_hash"], template=list(template), destinations=self.contacts,
                               selected=selected, now=self.clock(), **kw)
        return self.p
    def auth(self, plan=None, nonce="n1", key=KEY, **over):
        plan = plan or self.p
        a = {"actor": "valmont", "authenticated": True, "channel": "authenticated_ui", "nonce": nonce, "plan_hash": plan["hash"], **over}
        a["sig"] = sign_auth(key, a)
        return a
    def revise(self, **changes):
        """Revisao do briefing: persiste a nova revisao (envelope atualizado, aprovacao anterior limpa) e atualiza a visao da tarefa."""
        self.briefing = self.briefing.revise(**changes)
        self.taskview["basis_hash"] = self.briefing.basis_hash
        MS.persist(self.store, self.control, self.memory, self.briefing, "valmont", self.tid, self.contacts, task_rev=self.taskview["task_rev"])
        return self.briefing
    def approve(self, plan=None, **kw):
        return self.approvals.approve(plan or self.p, self.auth(plan, **kw))
    def ready(self, n=3, **plan_kw):
        self.mission(n); self.plan(**plan_kw); self.approve()
        return [self.disp.dispatch(self.p, c["ckey"]) for c in self.contacts]
    def executor(self):
        return Executor(self.ho, self.store, self.transport, self.r1, self.guards, self.fp, self.clock, lambda: dict(self.taskview))


class RealWorld(World):
    """Mesma ordem de mundo, mas com o R1 REAL (copia/ledger temporarios; so VPS). Transporte e provedor continuam sinteticos."""
    def __init__(self, flags=None):
        import sys as _s
        _s.path.insert(0, os.environ.get("EF_R1_DIR", "/root/.openclaw/workspace/tools"))
        import isis_r1_integridade_v1 as R
        from isis_exec_flow.r1port import RealR1Adapter
        from isis_exec_flow.sim import real_r1_provider
        super().__init__(flags)
        self.transport = SimTransport(None)
        self.r1 = RealR1Adapter(os.path.join(self.tmp, "attempts.sqlite3"), os.path.join(self.tmp, "previews.sqlite3"), module=R, provider=real_r1_provider(self.transport))
        self.reopen()

def real_available():
    import sys as _s
    _s.path.insert(0, os.environ.get("EF_R1_DIR", "/root/.openclaw/workspace/tools"))
    try:
        import isis_r1_integridade_v1  # noqa
        return True
    except Exception:
        return False
