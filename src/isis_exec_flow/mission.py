"""Consolidacao e persistencia da missao: Control primeiro (contexto operacional), depois a missao, memoria duradoura so quando
pertinente. Falha de persistencia operacional BLOQUEIA a abertura. O envelope guarda a AUTORIDADE aprovada (spec 4.1)."""
import re
from datetime import date
from .util import Blocked, EFError, digest
from .store import TERMINAL
from . import policy as P

DURABLE_REQUIRED = ("fact", "evidence", "valid_until", "scope", "authorized_by")
MEMORY_SCOPES = ("preferencia_titular", "decisao_titular", "fato_verificado", "restricao")      # injetavel em F5
SENSIVEL = re.compile(r"\b\d{3}\.?\d{3}\.?\d{3}-?\d{2}\b|\b\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}\b|\b\d{8,}\b")

def objective_key(owner, objective, scope):
    norm = " ".join(str(objective).lower().split())
    return digest({"o": owner, "obj": norm, "s": scope})

def find_or_create_task(control, owner, objective, scope, title):
    """Um objetivo por tarefa: reusa por chave estavel; duas frentes (objetivos distintos) viram duas tarefas."""
    key = objective_key(owner, objective, scope)
    tid = control.find_by_key(key)
    if tid:
        return tid, False
    return control.create_task(key, title), True

def classify_memory(candidates, today=None):
    """Memoria Governada: so fato duradouro com evidencia, validade FUTURA, escopo permitido, autorizado pelo titular, de origem
    nao-terceiro (ou confirmado) e sem dado pessoal sensivel. Transitorio fica no Control."""
    today = today or date.today()
    durable, transient = [], []
    for c in candidates or ():
        ok = c.get("durable") is True and all(c.get(k) for k in DURABLE_REQUIRED) and c["scope"] in MEMORY_SCOPES \
            and c.get("authorized_by") == "valmont" and not SENSIVEL.search(str(c.get("fact", "")))
        if ok:
            try:
                ok = date.fromisoformat(str(c["valid_until"])) >= today
            except ValueError:
                ok = False
        if ok and c.get("origin") == "terceiro" and not c.get("confirmed_by_valmont"):
            ok = False
        (durable if ok else transient).append(c)
    return durable, transient

def envelope_for(briefing, mid, task_id, task_rev, owner, contacts, policy_rev="p1"):
    f = briefing.fields
    return {"mission_id": mid, "task_id": task_id, "task_rev": task_rev, "briefing_revision": briefing.revision,
            "briefing_hash": briefing.hash, "basis_hash": briefing.basis_hash, "owner": owner, "contacts": [c["ckey"] for c in contacts],
            "objective": f.get("objetivo"), "priority": f.get("prioridade"), "deadline": f.get("prazo"),
            "completion_criteria": f.get("criterio_conclusao"), "author": f.get("autoria", "isis"), "scope": f.get("escopo"),
            "policy_revision": policy_rev, "followup_enabled": f.get("followup_enabled", True),
            "authority": P.authority_dict(f.get("acoes_permitidas"), f.get("acoes_proibidas")), "approved": None}

def persist(store, control, memory, briefing, owner, task_id, contacts, durable_candidates=(), task_rev=1, flags=None, today=None):
    """Retorna dict com mission_id e estado de memoria. Idempotente; revisao nova do briefing atualiza o envelope (CAS)."""
    if flags is not None:
        flags.require("briefing")
    mid = "m-" + briefing.mission_key[:12]
    envelope = envelope_for(briefing, mid, task_id, task_rev, owner, contacts)
    try:
        control.save_briefing(task_id, briefing.revision, {"hash": briefing.hash, "fields": briefing.fields})  # 1) operacional
    except Exception as e:
        store.event(mid, None, "persist_failed", stage="control", err=type(e).__name__)
        raise Blocked("persistencia operacional falhou; abertura bloqueada", "EF_PERSISTENCIA") from e
    store.faults.hit("after_control_save")
    mid, created = store.create_mission(mid, task_id, "idem:" + briefing.mission_key, envelope)
    if not created:
        m = store.mission(mid)
        if m["body"].get("briefing_revision", 0) < briefing.revision:      # revisao nova: atualiza e invalida aprovacao anterior
            store.update_mission(mid, m["version"], body={**envelope, "approved": None}, event=("briefing_revised", {"rev": briefing.revision, "hash": briefing.hash}))
    for c in contacts:
        store.add_contact(mid, c["ckey"], c["route"])
    store.event(mid, None, "briefing_persisted", rev=briefing.revision, hash=briefing.hash)
    durable, transient = classify_memory(durable_candidates, today)
    mem = {"saved": 0, "pending": 0, "transient_kept_in_control": len(transient)}
    for d in durable:
        try:
            memory.save(d)
            mem["saved"] += 1
        except Exception:
            mem["pending"] += 1
            store.event(mid, None, "memory_pending", fact_sha=digest(d["fact"])[:16])      # sem o texto do fato (minimizacao)
    mem["claim_success"] = mem["pending"] == 0
    return {"mission_id": mid, "created": created, "memory": mem}

def ensure_can_open(store, mission_id):
    m = store.mission(mission_id)
    if not m:
        raise Blocked("missao nao persistida", "EF_SEM_MISSAO")
    if m["state"] in TERMINAL:
        raise Blocked("missao encerrada", "EF_TERMINAL")
    if not any(k == "briefing_persisted" for k, _, _ in store.events(mission_id)):
        raise Blocked("briefing sem persistencia confirmada", "EF_PERSISTENCIA")
    return m
