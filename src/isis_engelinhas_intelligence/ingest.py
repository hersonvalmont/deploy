"""Ingestão incremental e inventário de evidências (fonte somente leitura).

- Lê apenas os chats do escopo (filtro obrigatório por JID).
- Idempotente: chave (origin, origin_row_id) + fingerprint de conteúdo. Mudança de
  texto/transcrição/mídia gera nova versão (source_message_version), não sobrescreve
  em silêncio. Linha que some da origem vira origin_state='excluida_na_origem'.
- Não depende só do maior ID: faz reconciliação completa do escopo (barato: um grupo).
- Mídia: inventário por SHA-256 (sem copiar o arquivo). Mesmo arquivo em várias
  mensagens = 1 documento, N ocorrências.
"""
import hashlib
import json
import os
import re

from . import config, db, textnorm as tn

ORIGIN = "wa_memory"


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _raw(rj):
    try:
        return json.loads(rj) if rj else {}
    except Exception:
        return {}


def _msg_payload(raw):
    """Devolve (tipo, payload) do message Baileys, atravessando wrappers comuns."""
    m = raw.get("message") or {}
    for wrap in ("ephemeralMessage", "viewOnceMessage", "viewOnceMessageV2", "documentWithCaptionMessage"):
        if wrap in m and isinstance(m[wrap], dict):
            m = m[wrap].get("message") or m
    for k, v in m.items():
        if k.endswith("Message") and isinstance(v, dict):
            return k, v
    return None, {}


def author_map(src, chats):
    """participant -> nome, por co-ocorrência (pushName presente na mesma linha).
    Votação majoritária; também usa participantAlt do raw_json."""
    votes = {}
    alt = {}
    q = "SELECT participant, sender_name, raw_json FROM messages WHERE chat_jid IN (%s)" % ",".join("?" * len(chats))
    for part, name, rj in src.execute(q, chats):
        r = _raw(rj)
        key = r.get("key") or {}
        p = part or key.get("participant") or r.get("participant") or ""
        nm = (name or r.get("pushName") or "").strip()
        if key.get("participantAlt") and p:
            alt[key["participantAlt"]] = p
        if p and nm:
            votes.setdefault(p, {}).setdefault(nm, 0)
            votes[p][nm] += 1
    amap = {p: max(v.items(), key=lambda x: x[1])[0] for p, v in votes.items()}
    for a, p in alt.items():
        if p in amap and a not in amap:
            amap[a] = amap[p]
    return amap


def _author(row, raw, amap, cfg, scope):
    fromme = row["direction"] == "outbound" or (raw.get("key") or {}).get("fromMe") or raw.get("fromMe")
    part = row["participant"] or (raw.get("key") or {}).get("participant") or raw.get("participant") or ""
    if row["sender_name"]:
        return part or ("fromMe" if fromme else ""), row["sender_name"], "confirmado_pushname"
    if part and part in amap:
        return part, amap[part], "mapeado_participante"
    if fromme:
        return "fromMe", (cfg["escopos"][scope].get("conta_coletora_nome") or "conta coletora"), "conta_coletora_fromme"
    return part or "", None, "desconhecido"


def _mentions(text, amap):
    out = []
    for m in re.finditer(r"@(\d{8,16})", text or ""):
        num = m.group(1)
        nm = amap.get(num + "@lid") or amap.get(num + "@s.whatsapp.net")
        out.append({"id": num, "nome": nm})
    return out


def _media_meta(row, raw):
    kind, pl = _msg_payload(raw)
    media = raw.get("media") or {}
    fn = pl.get("fileName") or media.get("fileName") or ""
    mime = pl.get("mimetype") or media.get("mime") or ""
    pages = pl.get("pageCount")
    path = row["media_path"] or media.get("file") or ""
    ctx = pl.get("contextInfo") or {}
    quoted_id = ctx.get("stanzaId")
    quoted_text = None
    qm = ctx.get("quotedMessage") or {}
    for v in qm.values():
        if isinstance(v, dict):
            quoted_text = v.get("caption") or v.get("text") or quoted_text
        elif isinstance(v, str):
            quoted_text = v
    if not quoted_id:
        quoted_id = (raw.get("quoted") or {}).get("id")
    return {"filename": fn, "mime": mime, "pages": pages, "path": path, "quoted_id": quoted_id,
            "quoted_text": quoted_text, "caption": pl.get("caption")}


def _fingerprint(d):
    keys = ("text_original", "media_path", "transcript_preexisting", "media_type", "quoted_message_id", "ts_ms")
    return hashlib.sha256(json.dumps([d.get(k) for k in keys], ensure_ascii=False).encode()).hexdigest()


def _guess_kind(media_type, mime, filename):
    mime = (mime or "").lower()
    fn = (filename or "").lower()
    if media_type == "audio" or mime.startswith("audio/"):
        return "audio"
    if media_type in ("image", "sticker") or mime.startswith("image/"):
        return "image"
    if media_type == "video" or mime.startswith("video/"):
        return "video"
    if mime == "application/pdf" or fn.endswith(".pdf"):
        return "pdf"
    if "spreadsheetml" in mime or fn.endswith((".xlsx", ".xlsm", ".xltx")):
        return "xlsx"
    if mime in ("text/csv",) or fn.endswith(".csv"):
        return "csv"
    if fn.endswith(".ofx"):
        return "ofx"
    if "wordprocessingml" in mime or fn.endswith(".docx"):
        return "docx"
    if "presentationml" in mime or fn.endswith(".pptx"):
        return "pptx"
    if fn.endswith(".xls"):
        return "xls"
    return "outro"


SUPPORTED_KINDS = {"pdf", "image", "audio", "xlsx", "csv", "ofx", "docx"}


def _inventory_media(c, sm_id, row, meta, now):
    """Cria/atualiza ocorrência e documento (por hash). Nunca baixa mídia de novo."""
    path = meta["path"]
    kind = _guess_kind(row["media_type"], meta["mime"], meta["filename"] or path)
    mime = meta["mime"] or ""
    avail, reason, doc_id = "ausente", "sem caminho local associado na origem", None
    if path:
        if not config.media_permitida(path):
            avail, reason = "bloqueado_politica", "caminho fora da allowlist de mídia"
        elif not os.path.exists(path):
            avail, reason = "ausente", "arquivo referenciado não existe no disco"
        elif (mime.lower() in config.BLOQUEADOS_MIME and kind not in SUPPORTED_KINDS) or kind not in SUPPORTED_KINDS \
                or mime.lower() in ("application/x-pkcs12", "application/pkcs12"):
            if mime.lower() in ("application/x-pkcs12", "application/pkcs12") or \
                    (meta["filename"] or "").lower().endswith((".p12", ".pfx")):
                avail, reason = "bloqueado_politica", "certificado/segredo: não é aberto por segurança"
            else:
                avail, reason = "nao_suportado", f"tipo {kind or mime} fora do escopo de extração V1.1"
            sha = _sha256(path)
            doc_id = _upsert_doc(c, sha, mime, kind, os.path.getsize(path), meta.get("pages"), now,
                                 status="nao_suportado" if avail == "nao_suportado" else "bloqueado",
                                 reason=reason)
        else:
            try:
                sha = _sha256(path)
                doc_id = _upsert_doc(c, sha, mime, kind, os.path.getsize(path), meta.get("pages"), now)
                avail, reason = "disponivel", None
                c.execute("INSERT OR IGNORE INTO extraction_queue(document_id, kind, priority, state, updated_utc)"
                          " VALUES(?,?,?,?,?)", (doc_id, kind, {"pdf": 2, "image": 3, "audio": 4}.get(kind, 5),
                                                  "pendente", now))
            except OSError as e:
                avail, reason = "ilegivel", f"erro de leitura: {type(e).__name__}"
    prev = c.execute("SELECT document_id, availability FROM document_occurrence WHERE source_message_id=?",
                     (sm_id,)).fetchone()
    if prev and prev["document_id"] and doc_id and prev["document_id"] != doc_id:
        reason = (reason or "") + f" | arquivo alterado: documento anterior {prev['document_id']} preservado"
        avail = "alterado" if avail == "disponivel" else avail
    c.execute("""INSERT INTO document_occurrence(source_message_id, document_id, path, filename, mime, availability, reason, checked_utc)
                 VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(source_message_id) DO UPDATE SET document_id=excluded.document_id,
                 path=excluded.path, filename=excluded.filename, mime=excluded.mime, availability=excluded.availability,
                 reason=excluded.reason, checked_utc=excluded.checked_utc""",
              (sm_id, doc_id, path or None, meta["filename"] or None, mime or None, avail, reason, now))
    return avail


def _upsert_doc(c, sha, mime, kind, size, pages, now, status="pendente", reason=None):
    r = c.execute("SELECT id FROM source_document WHERE sha256=?", (sha,)).fetchone()
    if r:
        return r[0]
    cur = c.execute("""INSERT INTO source_document(sha256, mime, kind, size_bytes, pages, read_status, read_reason,
                       first_seen_utc, updated_utc) VALUES(?,?,?,?,?,?,?,?,?)""",
                    (sha, mime, kind, size, pages, status, reason, now, now))
    return cur.lastrowid


def run(c, cfg, scope="engelinhas", src_path=None, until_observed_utc=None):
    """Um ciclo de ingestão. until_observed_utc limita a primeira disponibilidade
    (usado em replays de homologação com corte de conhecimento)."""
    chats = config.scope_chats(cfg, scope)
    stats = {"lidas": 0, "novas": 0, "versionadas": 0, "inalteradas": 0, "excluidas_na_origem": 0,
             "midia": {}, "redigidas": 0}
    if not chats:  # falha fechada: sem grupo na configuração privada, nada é lido da fonte
        stats["sem_chats_configurados"] = True
        return stats
    src = db.open_source(src_path)
    now = db.now_utc()
    try:
        amap = author_map(src, chats)
        q = ("SELECT id, dedupe_key, ts_ms, observed_at, direction, chat_jid, message_id, sender_name, participant,"
             " content, media_type, media_path, raw_json, transcript, enriched_text FROM messages WHERE chat_jid IN (%s)"
             % ",".join("?" * len(chats)))
        rows = src.execute(q, chats).fetchall()
    finally:
        src.close()
    seen = set()
    for row in rows:
        avail_utc = (row["observed_at"] or "")[:19] + "Z" if row["observed_at"] else tn.utc_iso_from_ms(row["ts_ms"])
        if until_observed_utc and avail_utc > until_observed_utc:
            continue
        stats["lidas"] += 1
        seen.add(row["id"])
        raw = _raw(row["raw_json"])
        meta = _media_meta(row, raw)
        akey, aname, astatus = _author(row, raw, amap, cfg, scope)
        text = row["content"] or meta.get("caption") or raw.get("text") or ""
        text, red = tn.redact_secrets(text)
        stats["redigidas"] += int(red)
        tr = row["transcript"] or None
        d = {
            "scope": scope, "origin": ORIGIN, "origin_row_id": row["id"], "dedupe_key": row["dedupe_key"],
            "message_id": row["message_id"] or raw.get("messageId") or (raw.get("key") or {}).get("id"),
            "chat_jid": row["chat_jid"], "direction": row["direction"], "author_key": akey, "author_name": aname,
            "author_status": astatus, "text_original": text, "text_redacted": int(red),
            "quoted_message_id": meta["quoted_id"], "quoted_text": (meta["quoted_text"] or None),
            "mentions": json.dumps(_mentions(text, amap), ensure_ascii=False),
            "media_type": row["media_type"] or None, "media_path": meta["path"] or None,
            "media_filename": meta["filename"] or None, "media_mime": meta["mime"] or None, "media_pages": meta["pages"],
            "transcript_preexisting": tr,
            "transcript_origin": "coletor_preexistente (provedor externo do coletor; não reprocessado pelo motor)" if tr else None,
            "ts_ms": row["ts_ms"], "ts_event_utc": tn.utc_iso_from_ms(row["ts_ms"]), "available_at_utc": avail_utc,
        }
        fp = _fingerprint(d)
        prev = c.execute("SELECT id, fingerprint, version, origin_state FROM source_message WHERE origin=? AND origin_row_id=?",
                         (ORIGIN, row["id"])).fetchone()
        if prev is None:
            cols = list(d) + ["first_ingested_utc", "updated_utc", "fingerprint", "version"]
            vals = list(d.values()) + [now, now, fp, 1]
            cur = c.execute("INSERT INTO source_message(%s) VALUES(%s)" % (",".join(cols), ",".join("?" * len(cols))), vals)
            sm_id = cur.lastrowid
            c.execute("INSERT INTO source_message_version(source_message_id, version, fingerprint, changed_fields, snapshot_json, recorded_utc)"
                      " VALUES(?,?,?,?,?,?)", (sm_id, 1, fp, "inicial", json.dumps(d, ensure_ascii=False), now))
            stats["novas"] += 1
        elif prev["fingerprint"] != fp or prev["origin_state"] != "presente":
            sm_id = prev["id"]
            old = c.execute("SELECT * FROM source_message WHERE id=?", (sm_id,)).fetchone()
            changed = [k for k in d if k in old.keys() and old[k] != d[k]]
            ver = prev["version"] + 1
            sets = ",".join(f"{k}=?" for k in d) + ",updated_utc=?,fingerprint=?,version=?,origin_state='presente'"
            c.execute(f"UPDATE source_message SET {sets} WHERE id=?", list(d.values()) + [now, fp, ver, sm_id])
            c.execute("INSERT INTO source_message_version(source_message_id, version, fingerprint, changed_fields, snapshot_json, recorded_utc)"
                      " VALUES(?,?,?,?,?,?)", (sm_id, ver, fp, ",".join(changed), json.dumps(d, ensure_ascii=False), now))
            # texto/transcrição mudou: unidades de texto derivadas da mensagem serão refeitas
            c.execute("DELETE FROM claim WHERE source_message_id=? AND document_id IS NULL", (sm_id,))
            c.execute("DELETE FROM text_unit WHERE source_message_id=? AND document_id IS NULL", (sm_id,))
            stats["versionadas"] += 1
        else:
            sm_id = prev["id"]
            stats["inalteradas"] += 1
        if d["media_type"]:
            occ = c.execute("SELECT availability, path FROM document_occurrence WHERE source_message_id=?", (sm_id,)).fetchone()
            if occ is None or occ["path"] != d["media_path"] or occ["availability"] in ("ausente", "ilegivel") or \
                    (occ["availability"] == "disponivel" and d["media_path"] and not os.path.exists(d["media_path"])):
                a = _inventory_media(c, sm_id, row, meta, now)
            else:
                a = occ["availability"]
            stats["midia"][a] = stats["midia"].get(a, 0) + 1
    if not until_observed_utc:
        for r in c.execute("SELECT id, origin_row_id FROM source_message WHERE scope=? AND origin=? AND origin_state='presente'",
                           (scope, ORIGIN)).fetchall():
            if r["origin_row_id"] not in seen:
                c.execute("UPDATE source_message SET origin_state='excluida_na_origem', updated_utc=? WHERE id=?", (now, r["id"]))
                stats["excluidas_na_origem"] += 1
    db.set_meta(c, f"ultima_ingestao_{scope}", now)
    mx = max((r["observed_at"] or "" for r in rows), default="")
    db.set_meta(c, f"origem_ultima_observacao_{scope}", mx)
    c.execute("INSERT INTO job_checkpoint(job, cursor_json, updated_utc) VALUES(?,?,?) ON CONFLICT(job) DO UPDATE SET"
              " cursor_json=excluded.cursor_json, updated_utc=excluded.updated_utc",
              (f"ingest:{scope}", json.dumps({"max_origin_row_id": max(seen) if seen else None,
                                              "origem_ultima_observacao": mx, "reconciliacao": "completa"}), now))
    c.commit()
    return stats
