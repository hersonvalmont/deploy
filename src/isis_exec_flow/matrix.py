"""Mensagem-matriz com aprovacao humana unica de conjunto fechado, preservando R1: cada destino tem previa, ID, manifesto, reserva,
transporte e evidencia PROPRIOS. Sem a flag 'matrix' a aprovacao agregada nao existe e vale o contrato atual (previa e
confirmacao por destinatario). A aprovacao e um token assinado (HMAC) pelo canal autenticado; o plano e imutavel."""
import re, unicodedata
from .util import Blocked, Disabled, EFError, digest, sha, route_canonical, ROUTE_RE, is_individual, verify_auth_sig, CONTROL_ACTORS
from . import r1port

PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")
SIMPLE_FIELDS = ("nome",)   # unico campo derivavel demonstrado na UI
NAME_OK = re.compile(r"^[^\W\d_](?:[^\W\d_]|[ '.\-]){0,39}$", re.UNICODE)    # letras, espaco, apostrofo, ponto, hifen

class MatrixUnsupported(EFError):
    code = "EF_MATRIZ_NAO_SUPORTADA"

def _clean_name(v):
    v = unicodedata.normalize("NFC", str(v or "").strip())
    if not NAME_OK.match(v) or any(unicodedata.category(ch) in ("Cf", "Cc", "Zl", "Zp") for ch in v):
        return None
    return v

def _variant(template, dest):
    """Retorna (partes, None) ou (None, motivo). Placeholder fora de SIMPLE_FIELDS e erro de PLANO (nao de destino)."""
    parts = []
    for t in template:
        fields = PLACEHOLDER.findall(t)
        for f in fields:
            if f not in SIMPLE_FIELDS:
                raise MatrixUnsupported("campo '%s' nao e derivavel; use previa individual" % f)
        if fields:
            name = _clean_name(dest.get("nome"))
            if not name:
                return None, "nome_invalido"
            t = PLACEHOLDER.sub(lambda m: name, t)
        parts.append(t)
    return parts, None

def _manifest_id(m):
    return digest({k: m[k] for k in ("ckey", "route", "part_hashes", "author", "task_id", "task_rev", "approval_id")})[:24]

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
            excluded.append({"ckey": d["ckey"], "reason": "desmarcado"}); continue
        if not ROUTE_RE.fullmatch(route_canonical(d["route"])):
            excluded.append({"ckey": d["ckey"], "reason": "rota_invalida"}); continue
        if not is_individual(d["route"]):
            excluded.append({"ckey": d["ckey"], "reason": "modalidade_nao_homologada"}); continue    # grupo/difusao: fluxo legado (R07)
        reasons = guards.check(d["route"], d["ckey"], task_id)
        if reasons:
            excluded.append({"ckey": d["ckey"], "reason": ",".join(reasons)}); continue
        parts, why = _variant(template, d)
        if why:
            excluded.append({"ckey": d["ckey"], "reason": why}); continue
        try:
            r1port.guard_parts(parts)                                   # guard DEPOIS da substituicao, por destinatario
            aid = r1.save_preview(d["route"], task_id, parts)           # previa R1 individual (ID proprio)
        except EFError as e:
            excluded.append({"ckey": d["ckey"], "reason": e.code}); continue
        m = {"ckey": d["ckey"], "route": route_canonical(d["route"]), "parts": parts, "part_hashes": [sha(p) for p in parts],
             "author": author, "task_id": task_id, "task_rev": task_rev, "policy_rev": policy_rev, "approval_id": aid}
        m["manifest_id"] = _manifest_id(m)
        manifests.append(m)
    manifests.sort(key=lambda m: m["ckey"])
    plan = {"mission_id": mission_id, "task_id": task_id, "task_rev": task_rev, "basis_hash": basis_hash, "policy_rev": policy_rev,
            "manifests": manifests, "excluded": excluded, "created": now, "expires": now + r1port.TTL}
    plan["hash"] = plan_hash(plan)
    return plan

def plan_hash(plan):
    return digest({"m": plan["mission_id"], "t": plan["task_id"], "r": plan["task_rev"], "b": plan["basis_hash"], "p": plan["policy_rev"],
                   "man": [[m["manifest_id"], m["route"], m["parts"], m["part_hashes"], m["author"], m["approval_id"]] for m in plan["manifests"]],
                   "exp": plan["expires"]})

def plan_integrity(plan):
    """Recalcula tudo a partir do TEXTO: hashes dos baloes, manifest_id e hash do plano."""
    for m in plan["manifests"]:
        if m["part_hashes"] != [sha(p) for p in m["parts"]] or m["manifest_id"] != _manifest_id(m):
            return False
    return plan_hash(plan) == plan["hash"]

def view(plan):
    groups = {}
    for m in plan["manifests"]:
        groups.setdefault(tuple(m["parts"]), []).append(m["ckey"])
    return {"plan_hash": plan["hash"], "identical_groups": [{"parts": list(k), "ckeys": v} for k, v in groups.items()],
            "has_differences": len(groups) > 1, "excluded": plan["excluded"],
            "versions": {m["ckey"]: {"parts": m["parts"], "route": m["route"], "approval_id": m["approval_id"]} for m in plan["manifests"]}}

class Approvals:
    """Aprovacao agregada: token assinado pelo canal autenticado, nonce de uso unico PERSISTIDO, ligacao ao plano e a rota
    de cada contato, briefing vigente. Nao e aprovacao em branco: nada alem do plano exibido pode sair."""
    def __init__(self, store, flags, clock, key, task_view, verifier=None):
        self.store, self.flags, self.clock, self.key, self.task_view, self.verifier = store, flags, clock, key, task_view, verifier   # verifier: chave PUBLICA (Ed25519) do canal autenticado
    def approve(self, plan, auth):
        self.flags.require("matrix")
        if not isinstance(auth, dict) or auth.get("authenticated") is not True or auth.get("actor") not in CONTROL_ACTORS \
           or auth.get("channel") != "authenticated_ui" or not auth.get("nonce") or not (self.verifier(auth) if self.verifier else verify_auth_sig(self.key, auth)):
            raise Blocked("aprovacao nao autenticada", "EF_APROVACAO_INVALIDA")
        if not plan_integrity(plan) or auth.get("plan_hash") != plan["hash"]:
            raise Blocked("aprovacao nao corresponde ao plano exibido", "EF_APROVACAO_PLANO")
        if self.clock() > plan["expires"]:
            raise Blocked("aprovacao expirada", "EF_APROVACAO_EXPIRADA")
        if not plan["manifests"]:
            raise Blocked("plano sem destinatarios elegiveis", "EF_PLANO_VAZIO")
        mid = plan["mission_id"]
        tv = self.task_view()
        if tv["basis_hash"] != plan["basis_hash"] or tv["task_rev"] != plan["task_rev"]:
            raise Blocked("briefing/tarefa mudou desde a previa", "EF_BRIEFING_ALTERADO")
        if any(k == "matrix_approved" and p["plan_hash"] == plan["hash"] for k, _, p in self.store.events(mid)):
            raise Blocked("plano ja aprovado", "EF_APROVACAO_REPLAY")
        ms0 = self.store.mission(mid)
        if not ms0 or ms0["task_id"] != plan["task_id"] or any(m["task_id"] != ms0["task_id"] for m in plan["manifests"]):
            raise Blocked("plano de outra tarefa: nao pertence a esta missao", "EF_PLANO_OUTRA_TAREFA")
        with self.store.tx():                              # UNICO commit: nonce + missao + todos os contatos + evento agregado (tudo ou nada)
            for m in plan["manifests"]:                   # so aprova quem ainda nao teve efeito externo e cuja rota e a do contato
                c = self.store.contact(mid, m["ckey"])
                if not c or c["state"] != "AWAITING_APPROVAL":
                    raise Blocked("contato %s nao esta aguardando aprovacao" % m["ckey"], "EF_CONTATO_NAO_AGUARDA")
                if route_canonical(c["route"]) != m["route"]:
                    raise Blocked("rota do plano diverge da rota do contato %s" % m["ckey"], "EF_ROTA_DIVERGENTE")
            if not self.store.use_nonce(auth["nonce"], mid):
                raise Blocked("aprovacao ja utilizada (nonce)", "EF_APROVACAO_REPLAY")
            ms = self.store.mission(mid)
            approved = {"plan_hash": plan["hash"], "authority_hash": digest(ms["body"].get("authority")), "basis_hash": plan["basis_hash"],
                        "task_rev": plan["task_rev"], "actor": auth["actor"], "expires": plan["expires"]}
            self.store.update_mission(mid, ms["version"], body={**ms["body"], "approved": approved})
            self.store.faults.hit("approve_mid_tx")
            for m in plan["manifests"]:
                c = self.store.contact(mid, m["ckey"])
                self.store.update_contact(mid, m["ckey"], c["version"], state="APPROVED", data={**c["data"], "manifest": m, "plan_hash": plan["hash"], "expires": plan["expires"]},
                                          event=("matrix_approved_contact", {"manifest_id": m["manifest_id"], "approval_id": m["approval_id"], "part_hashes": m["part_hashes"], "route_sha": sha(m["route"])[:16]}))
            self.store.event(mid, None, "matrix_approved", plan_hash=plan["hash"], actor=auth["actor"], authority_hash=approved["authority_hash"],
                             basis_hash=plan["basis_hash"], task_rev=plan["task_rev"], ckeys=[m["ckey"] for m in plan["manifests"]],
                             manifest_ids=[m["manifest_id"] for m in plan["manifests"]])
        return {"approved": [m["ckey"] for m in plan["manifests"]], "human_actions": 1}

def legacy_individual(plan):
    """Contrato atual (matriz desligada): uma previa e uma confirmacao humana por destinatario."""
    return {"human_actions_required": len(plan["manifests"]),
            "previews": [{"ckey": m["ckey"], "route": m["route"], "parts": m["parts"], "approval_id": m["approval_id"]} for m in plan["manifests"]]}

def supersede(store, mission_id, reason):
    """Revisao material: invalida plano/aprovacao anteriores. So volta a AWAITING_APPROVAL quem NAO tem tentativa R1. O manifesto
    antigo e PRESERVADO na trilha (evento) antes de ser removido de contacts.data. Contato com tentativa nunca e reaberto."""
    n = 0
    for c in store.contacts(mission_id):
        if c["state"] in ("APPROVED", "BLOCKED", "OPENING_RESERVED") and not c["data"].get("attempt") and not c["data"].get("ids"):
            old = c["data"].get("manifest") or {}
            d = {k: v for k, v in c["data"].items() if k not in ("manifest", "plan_hash", "motivo", "handoff", "expires")}
            store.update_contact(mission_id, c["ckey"], c["version"], state="AWAITING_APPROVAL", data=d,
                                 event=("plan_superseded_contact", {"reason": reason, "manifest_id": old.get("manifest_id"), "approval_id": old.get("approval_id"),
                                                                    "part_hashes": old.get("part_hashes"), "plan_hash": c["data"].get("plan_hash"), "prev_state": c["state"]}))
            n += 1
    m = store.mission(mission_id)
    store.update_mission(mission_id, m["version"], body={**m["body"], "approved": None}, event=("plan_superseded", {"reason": reason, "reopened": n}))
    return n
