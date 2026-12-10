"""Operacao: varredor periodico (reconcilia, expira, alerta contato preso/lease vencido), consolidacao do estado da missao e
metricas por missao/rota. Nada aqui envia mensagem: so le evidencia R1 e atualiza estado."""
import time
from .util import EFError
from .store import TERMINAL, CONTROL_STATUS, Conflict

TRANSIENT = ("OPENING_RESERVED", "OPENING_RECONCILE", "UNKNOWN")
STUCK_STATES = TRANSIENT + ("FOLLOWUP_RECONCILE", "PARTIAL", "NEEDS_DECISION", "MANUAL_HOLD", "AMBIGUOUS", "BLOCKED")
PRIORITY = ("NEEDS_DECISION", "UNKNOWN", "FOLLOWUP_RECONCILE", "PARTIAL", "BLOCKED", "MANUAL_HOLD", "AMBIGUOUS", "FOLLOWUP_ACTIVE", "WAITING", "FOLLOWUP_READY",
            "OPENING_RECONCILE", "OPENING_RESERVED", "APPROVED", "AWAITING_APPROVAL")

def rollup(store, mid):
    """Estado da missao a partir dos contatos (nunca declara a missao inteira pronta por um envio)."""
    cs = store.contacts(mid)
    if not cs:
        return None
    states = [c["state"] for c in cs]
    if all(s in TERMINAL for s in states):
        new = "DONE" if "DONE" in states else ("EXPIRED" if all(s == "EXPIRED" for s in states) else "CANCELLED")
    else:
        live = [s for s in states if s not in TERMINAL]
        new = next((p for p in PRIORITY if p in live), "PERSISTED")
        if new in ("FOLLOWUP_READY", "WAITING"):
            new = "FOLLOWUP_ACTIVE" if any(s in ("FOLLOWUP_ACTIVE", "WAITING", "FOLLOWUP_READY") for s in live) else new
    m = store.mission(mid)
    if m["state"] != new and m["state"] not in ("CANCELLED", "EXPIRED"):
        try:
            store.update_mission(mid, m["version"], state=new, event=("mission_state", {"state": new, "control": CONTROL_STATUS.get(new)}))
        except Conflict:
            pass
    return new

def reconcile_followup(store, r1, mid, ck, recover=None):
    """Concilia as acoes de CONTINUIDADE abertas (FOLLOWUP_RECONCILE) so por evidencia R1; nunca envia. Sem tentativa registrada = nada saiu
    (acao ABORTED, contato volta a acompanhamento com fencing novo); com tentativa: OK -> WAITING; divergencia -> decisao humana."""
    c = store.contact(mid, ck)
    if c["state"] != "FOLLOWUP_RECONCILE":
        return {"ckey": ck, "state": c["state"]}
    keys = store.actions_open(mid, ck, "followup")
    to, st, errors = None, None, []
    with store.tx():
        for k in keys:
            act = store.action(k)
            if not act["attempt"]:
                store.action_set(k, "ABORTED"); to = to or "FOLLOWUP_ACTIVE"; continue
            st = r1.verify(act["attempt"])
            if st in ("PENDENTE_TRANSPORTE", "PENDENTE_IDS") and recover:
                ids = list(recover(act["attempt"]) or [])
                have = set(next((f.get("ids") or [] for f in (c["data"].get("followups") or []) if f.get("attempt") == act["attempt"]), []))
                if ids and not set(ids) <= have:                 # idempotente: so reanexa o que a evidencia persistida ainda nao tem
                    try:
                        r1.attach(act["attempt"], ids); st = r1.verify(act["attempt"])
                    except EFError as e:                         # R1 recusou (ex.: recibo ja vinculado): erro registrado por contato, estado mantido, nada novo sai
                        store.event(mid, ck, "reconcile_error", code=e.code, attempt=act["attempt"])
                        errors.append(e.code); continue
            if st in ("INTEGRO_ENTREGUE", "INTEGRO_CONVERSA_PROPRIA"):
                store.action_set(k, "RECONCILED", act["attempt"]); to = "WAITING" if to != "NEEDS_DECISION" else to
            elif st.startswith("DIVERGENCIA_"):
                store.action_set(k, "RECONCILED", act["attempt"]); to = "NEEDS_DECISION"
        if to:
            store.update_contact(mid, ck, c["version"], state=to, fence=c["fence"] + 1 if to == "FOLLOWUP_ACTIVE" else c["fence"], lease_owner=None if to == "FOLLOWUP_ACTIVE" else c["lease_owner"],
                                 lease_exp=None if to == "FOLLOWUP_ACTIVE" else c["lease_exp"], event=("followup_reconciled", {"to": to, "r1_state": st}))
    return {"ckey": ck, "state": to or c["state"], "r1": st, "errors": errors}

def _stuck_followup_to_reconcile(store, c, now, stuck_after_s):
    """Acao de continuidade aberta ha tempo (processo morreu apos o portao) ou UNKNOWN de continuidade: vai a FOLLOWUP_RECONCILE (bloqueia envio novo)."""
    mid, ck, st = c["mission_id"], c["ckey"], c["state"]
    if st not in ("FOLLOWUP_ACTIVE", "WAITING", "UNKNOWN") or not c["data"].get("followups"):
        return c
    keys = store.actions_open(mid, ck, "followup")
    if not keys or (st != "UNKNOWN" and now - min(store.action(k)["ts"] for k in keys) < stuck_after_s):
        return c
    try:
        store.update_contact(mid, ck, c["version"], state="FOLLOWUP_RECONCILE", event=("followup_open_action_to_reconcile", {"from": st, "actions": len(keys)}))
    except Conflict:
        pass
    return store.contact(mid, ck)

def sweep(store, disp, clock, stuck_after_s=900.0):
    """Chamar periodicamente (cron/timer homologado em F5). Idempotente: alerta uma vez por permanencia em um estado."""
    now, rep = clock(), {"reconciled": [], "stuck": [], "lease_expired": [], "expired": []}
    for c in store.all_contacts():
        mid, ck, st = c["mission_id"], c["ckey"], c["state"]
        c = _stuck_followup_to_reconcile(store, c, now, stuck_after_s); st = c["state"]
        if st in TRANSIENT:
            r = disp.reconcile(mid, ck)
            rep["reconciled"].append((ck, r["state"]))
            c = store.contact(mid, ck); st = c["state"]
        if st == "FOLLOWUP_RECONCILE":
            try:
                r = reconcile_followup(store, disp.r1, mid, ck, recover=getattr(disp, "recover", None))
                if r.get("errors"):
                    rep.setdefault("errors", []).append((mid, ck, r["errors"]))
                rep["reconciled"].append((ck, r["state"]))
                c = store.contact(mid, ck); st = c["state"]
            except Conflict:
                pass
            except EFError as e:                                   # R1 indisponivel/recusou na verificacao: registra por contato e segue a varredura
                store.event(mid, ck, "reconcile_error", code=e.code)
                rep.setdefault("errors", []).append((mid, ck, [e.code]))
        if st == "APPROVED" and c["data"].get("expires") and now > c["data"]["expires"] and not c["data"].get("attempt"):
            try:
                store.update_contact(mid, ck, c["version"], state="EXPIRED", event=("approval_expired", {"expires": c["data"]["expires"]}))
                rep["expired"].append(ck)
            except Conflict:
                pass
            continue
        if st in STUCK_STATES and now - c["since"] >= stuck_after_s and c["data"].get("alerted_since") != c["since"]:
            try:
                store.update_contact(mid, ck, c["version"], data={**c["data"], "alerted_since": c["since"]},
                                     event=("stuck_alert", {"state": st, "age_s": int(now - c["since"])}))
                rep["stuck"].append((mid, ck, st, int(now - c["since"])))
            except Conflict:
                pass
        if st in ("FOLLOWUP_ACTIVE", "WAITING") and c["lease_owner"] and c["lease_exp"] and c["lease_exp"] < now and c["data"].get("lease_alert") != c["lease_exp"]:
            try:
                store.update_contact(mid, ck, c["version"], data={**c["data"], "lease_alert": c["lease_exp"]}, event=("lease_expired", {"owner": c["lease_owner"]}))
                rep["lease_expired"].append((mid, ck))
            except Conflict:
                pass
    for (mid,) in store.c.execute("select mission_id from missions").fetchall():
        rollup(store, mid)
    return rep

class Metrics:
    """Metricas correlacionadas por missao e rota (direta x delegada). Registra somente o que e medido; nao estima tokens nem custo."""
    def __init__(self):
        self.rows = []
    def record(self, mission_id, route, stage, seconds, simulated=True):
        self.rows.append({"mission": mission_id, "route": route, "stage": stage, "s": seconds, "simulated": simulated})
    def summary(self):
        out = {}
        for r in self.rows:
            out.setdefault((r["route"], r["stage"]), []).append(r["s"])
        q = lambda v, p: sorted(v)[min(len(v) - 1, int(len(v) * p))]
        return {"%s/%s" % k: {"n": len(v), "p50_s": q(v, .5), "p95_s": q(v, .95)} for k, v in out.items()}
    def by_mission(self, mission_id):
        return [r for r in self.rows if r["mission"] == mission_id]
