"""Mensagem-matriz com aprovacao humana unica de conjunto fechado, preservando R1: cada destino tem previa, ID,
manifesto, reserva, transporte e evidencia PROPRIOS. Sem a flag 'matrix' a aprovacao agregada nao existe e vale o
contrato atual (previa e confirmacao por destinatario)."""
import re
from dataclasses import dataclass
from .util import Blocked, Disabled, EFError, digest, sha, route_canonical, ROUTE_RE
from . import r1port

PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")
SIMPLE_FIELDS = ("nome",)   # unico campo derivavel demonstrado na UI
APPROVERS = ("valmont",)

class MatrixUnsupported(EFError):
    code = "EF_MATRIZ_NAO_SUPORTADA"

def _variant(template, dest):
    parts = []
    for t in template:
        def sub(m):
            f = m.group(1)
            if f not in SIMPLE_FIELDS:
                raise MatrixUnsupported("campo '%s' nao e derivavel; use previa individual" % f)
            v = str(dest.get(f) or "").strip()
            if not v or "{" in v or "\n" in v:
                raise MatrixUnsupported("campo '%s' ausente ou ambiguo para %s" % (f, dest["ckey"]))
            return v
        parts.append(PLACEHOLDER.sub(sub, t))
    return parts

def build_plan(r1, guards, *, mission_id, task_id, task_rev, basis_hash, template, destinations, selected=None,
               author="isis", media=None, mentions=None, quote=None, policy_rev="p1", now=0.0):
    if author != "isis":
        raise MatrixUnsupported("autoria diferente de Isis (ex.: @conducao/como_valmont) nao entra na matriz")
    if media or mentions or quote:
        raise MatrixUnsupported("midia, mencao e citacao usam o fluxo nativo individual do R1")
    r1port.guard_parts(list(template))
    manifests, excluded = [], []
    sel = set(selected) if selected is not None else {d["ckey"] for d in destinations}
    for d in destinations:
        if d["ckey"] not in sel:
            excluded.append({"ckey": d["ckey"], "reason": "desmarcado"})
            continue
        if not ROUTE_RE.fullmatch(route_canonical(d["route"])):
            excluded.append({"ckey": d["ckey"], "reason": "rota_invalida"})
            continue
        reasons = guards.check(d["route"], d["ckey"], task_id)
        if reasons:
            excluded.append({"ckey": d["ckey"], "reason": ",".join(reasons)})
            continue
        parts = _variant(template, d)
        aid = r1.save_preview(d["route"], task_id, parts)          # previa R1 individual (ID proprio)
        manifests.append({"ckey": d["ckey"], "route": route_canonical(d["route"]), "parts": parts,
                          "part_hashes": [sha(p) for p in parts], "author": author, "task_id": task_id,
                          "task_rev": task_rev, "policy_rev": policy_rev, "approval_id": aid})
    for m in manifests:
        m["manifest_id"] = digest({k: m[k] for k in ("ckey", "route", "part_hashes", "author", "task_id", "task_rev", "approval_id")})[:24]
    manifests.sort(key=lambda m: m["ckey"])
    plan = {"mission_id": mission_id, "task_id": task_id, "task_rev": task_rev, "basis_hash": basis_hash, "policy_rev": policy_rev,
            "manifests": manifests, "excluded": excluded, "created": now, "expires": now + r1port.TTL}
    plan["hash"] = plan_hash(plan)
    return plan

def plan_hash(plan):
    return digest({"m": plan["mission_id"], "t": plan["task_id"], "r": plan["task_rev"], "b": plan["basis_hash"], "p": plan["policy_rev"],
                   "man": [[m["manifest_id"], m["route"], m["part_hashes"], m["author"], m["approval_id"]] for m in plan["manifests"]],
                   "exp": plan["expires"]})

def view(plan):
    """Exibicao para o titular: grupos identicos, diferencas, excluidos e expansao de cada versao exata."""
    groups = {}
    for m in plan["manifests"]:
        groups.setdefault(tuple(m["parts"]), []).append(m["ckey"])
    return {"plan_hash": plan["hash"], "identical_groups": [{"parts": list(k), "ckeys": v} for k, v in groups.items()],
            "has_differences": len(groups) > 1, "excluded": plan["excluded"],
            "versions": {m["ckey"]: {"parts": m["parts"], "route": m["route"], "approval_id": m["approval_id"]} for m in plan["manifests"]}}

class Approvals:
    """Ledger de aprovacoes agregadas: nonce de uso unico, ligacao ao plano, sem aprovacao em branco."""
    def __init__(self, store, flags, clock):
        self.store, self.flags, self.clock = store, flags, clock
        self.used_nonces = set()
    def approve(self, plan, auth):
        self.flags.require("matrix")
        if not isinstance(auth, dict) or auth.get("authenticated") is not True or auth.get("actor") not in APPROVERS \
           or auth.get("channel") != "authenticated_ui" or not auth.get("nonce"):
            raise Blocked("aprovacao nao autenticada", "EF_APROVACAO_INVALIDA")
        if auth.get("plan_hash") != plan["hash"] or plan_hash(plan) != plan["hash"]:
            raise Blocked("aprovacao nao corresponde ao plano exibido", "EF_APROVACAO_PLANO")
        if self.clock() > plan["expires"]:
            raise Blocked("aprovacao expirada", "EF_APROVACAO_EXPIRADA")
        if auth["nonce"] in self.used_nonces or any(k == "matrix_approved" and p["plan_hash"] == plan["hash"]
                                                   for k, _, p in self.store.events(plan["mission_id"])):
            raise Blocked("aprovacao ja utilizada", "EF_APROVACAO_REPLAY")
        if not plan["manifests"]:
            raise Blocked("plano sem destinatarios elegiveis", "EF_PLANO_VAZIO")
        mid = plan["mission_id"]
        for m in plan["manifests"]:                       # so aprova quem ainda nao teve efeito externo
            c = self.store.contact(mid, m["ckey"])
            if not c or c["state"] != "AWAITING_APPROVAL":
                raise Blocked("contato %s nao esta aguardando aprovacao (%s)" % (m["ckey"], c and c["state"]), "EF_CONTATO_NAO_AGUARDA")
        self.used_nonces.add(auth["nonce"])
        for m in plan["manifests"]:
            c = self.store.contact(mid, m["ckey"])
            self.store.update_contact(mid, m["ckey"], c["version"], state="APPROVED",
                                      data={**c["data"], "manifest": m, "plan_hash": plan["hash"]})
        self.store.event(mid, None, "matrix_approved", plan_hash=plan["hash"], actor=auth["actor"], nonce_hash=sha(auth["nonce"]),
                         ckeys=[m["ckey"] for m in plan["manifests"]])
        return {"approved": [m["ckey"] for m in plan["manifests"]], "human_actions": 1}

def legacy_individual(plan):
    """Contrato atual (matriz desligada): uma previa e uma confirmacao humana por destinatario."""
    return {"human_actions_required": len(plan["manifests"]),
            "previews": [{"ckey": m["ckey"], "route": m["route"], "parts": m["parts"], "approval_id": m["approval_id"]} for m in plan["manifests"]]}

def supersede(store, mission_id, reason):
    """Revisao material: invalida o plano/aprovacao anteriores. So volta a AWAITING_APPROVAL quem NAO tem tentativa R1
    (nada reservado nem enviado). Contato com tentativa fica como esta e exige revisao humana: nunca reabre envio."""
    n = 0
    for c in store.contacts(mission_id):
        if c["state"] in ("APPROVED", "BLOCKED", "OPENING_RESERVED") and not c["data"].get("attempt") and not c["data"].get("ids"):
            d = {k: v for k, v in c["data"].items() if k not in ("manifest", "plan_hash", "motivo", "handoff")}
            store.update_contact(mission_id, c["ckey"], c["version"], state="AWAITING_APPROVAL", data=d)
            n += 1
    store.event(mission_id, None, "plan_superseded", reason=reason, reopened=n)
    return n
