"""Consolidacao e persistencia da missao: Control primeiro (contexto operacional), depois armazenamento da missao,
memoria duradoura so quando pertinente. Falha de persistencia operacional BLOQUEIA a abertura."""
from .util import Blocked, EFError, digest
from .store import TERMINAL

DURABLE_REQUIRED = ("fact", "evidence", "valid_until", "scope", "authorized_by")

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

def classify_memory(candidates):
    """Memoria Governada: so fato duradouro, com evidencia, validade, escopo e autorizacao. Transitorio fica no Control."""
    durable, transient = [], []
    for c in candidates or ():
        (durable if c.get("durable") is True and all(c.get(k) for k in DURABLE_REQUIRED) else transient).append(c)
    return durable, transient

def persist(store, control, memory, briefing, owner, task_id, contacts, durable_candidates=(), memory_required=False):
    """Retorna dict com mission_id e estado de memoria. Idempotente (reexecutar apos falha nao duplica)."""
    mid = "m-" + briefing.mission_key[:12]
    envelope = {"mission_id": mid, "task_id": task_id, "briefing_revision": briefing.revision, "briefing_hash": briefing.hash,
                "basis_hash": briefing.basis_hash, "owner": owner, "contacts": [c["ckey"] for c in contacts],
                "objective": briefing.fields.get("objetivo"), "priority": briefing.fields.get("prioridade")}
    try:
        control.save_briefing(task_id, briefing.revision, {"hash": briefing.hash, "fields": briefing.fields})  # 1) operacional
    except Exception as e:
        store.event(mid, None, "persist_failed", stage="control", err=type(e).__name__)
        raise Blocked("persistencia operacional falhou; abertura bloqueada", "EF_PERSISTENCIA") from e
    store.faults.hit("after_control_save")
    mid, created = store.create_mission(mid, task_id, "idem:" + briefing.mission_key, envelope)
    for c in contacts:
        store.add_contact(mid, c["ckey"], c["route"])
    store.event(mid, None, "briefing_persisted", rev=briefing.revision, hash=briefing.hash)
    durable, transient = classify_memory(durable_candidates)
    mem = {"saved": 0, "pending": 0, "transient_kept_in_control": len(transient)}
    for d in durable:
        try:
            memory.save(d)
            mem["saved"] += 1
        except Exception:
            mem["pending"] += 1
            store.event(mid, None, "memory_pending", fact=d["fact"][:60])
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
