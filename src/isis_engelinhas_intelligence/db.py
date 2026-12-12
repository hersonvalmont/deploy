"""Banco dedicado (SQLite + FTS5), esquema versionado e migrações reversíveis.

Somente o banco novo é escrito. A fonte do coletor é aberta por open_source()
em mode=ro + PRAGMA query_only (sem immutable=1, para enxergar o WAL vivo).
"""
import os
import sqlite3
import time

from . import config

MIGRATIONS = [
    (1, "esquema inicial V1.1", r"""
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS source_message(
  id INTEGER PRIMARY KEY,
  scope TEXT NOT NULL, origin TEXT NOT NULL, origin_row_id INTEGER NOT NULL,
  dedupe_key TEXT, message_id TEXT, chat_jid TEXT NOT NULL, direction TEXT,
  author_key TEXT, author_name TEXT, author_status TEXT NOT NULL,
  text_original TEXT, text_redacted INTEGER NOT NULL DEFAULT 0,
  quoted_message_id TEXT, quoted_text TEXT, mentions TEXT,
  media_type TEXT, media_path TEXT, media_filename TEXT, media_mime TEXT, media_pages INTEGER,
  transcript_preexisting TEXT, transcript_origin TEXT,
  ts_ms INTEGER NOT NULL, ts_event_utc TEXT NOT NULL,
  available_at_utc TEXT NOT NULL, first_ingested_utc TEXT NOT NULL, updated_utc TEXT NOT NULL,
  fingerprint TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1,
  origin_state TEXT NOT NULL DEFAULT 'presente',
  UNIQUE(origin, origin_row_id)
);
CREATE INDEX IF NOT EXISTS ix_sm_scope_ts ON source_message(scope, ts_ms);
CREATE INDEX IF NOT EXISTS ix_sm_msgid ON source_message(message_id);
CREATE INDEX IF NOT EXISTS ix_sm_avail ON source_message(scope, available_at_utc);

CREATE TABLE IF NOT EXISTS source_message_version(
  id INTEGER PRIMARY KEY, source_message_id INTEGER NOT NULL, version INTEGER NOT NULL,
  fingerprint TEXT NOT NULL, changed_fields TEXT, snapshot_json TEXT NOT NULL, recorded_utc TEXT NOT NULL,
  UNIQUE(source_message_id, version)
);

CREATE TABLE IF NOT EXISTS source_document(
  id INTEGER PRIMARY KEY, sha256 TEXT NOT NULL UNIQUE, mime TEXT, kind TEXT, size_bytes INTEGER,
  pages INTEGER, doc_type TEXT, doc_type_rule TEXT, doc_identity TEXT,
  read_status TEXT NOT NULL DEFAULT 'pendente', read_reason TEXT, attempts INTEGER NOT NULL DEFAULT 0,
  coverage_json TEXT, extractor_version TEXT, first_seen_utc TEXT NOT NULL, updated_utc TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_doc_identity ON source_document(doc_identity);

CREATE TABLE IF NOT EXISTS document_occurrence(
  id INTEGER PRIMARY KEY, source_message_id INTEGER NOT NULL UNIQUE, document_id INTEGER,
  path TEXT, filename TEXT, mime TEXT, availability TEXT NOT NULL, reason TEXT,
  checked_utc TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_occ_doc ON document_occurrence(document_id);

CREATE TABLE IF NOT EXISTS document_page(
  document_id INTEGER NOT NULL, page_no INTEGER NOT NULL, method TEXT NOT NULL,
  text TEXT, char_count INTEGER, mean_conf REAL, status TEXT NOT NULL, detail_json TEXT,
  PRIMARY KEY(document_id, page_no, method)
);

CREATE TABLE IF NOT EXISTS extraction_queue(
  id INTEGER PRIMARY KEY, document_id INTEGER NOT NULL UNIQUE, kind TEXT NOT NULL, priority INTEGER NOT NULL DEFAULT 5,
  state TEXT NOT NULL DEFAULT 'pendente', attempts INTEGER NOT NULL DEFAULT 0,
  next_attempt_utc TEXT, last_error TEXT, updated_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS text_unit(
  id INTEGER PRIMARY KEY, scope TEXT NOT NULL, source_message_id INTEGER NOT NULL, document_id INTEGER,
  page_no INTEGER, unit_kind TEXT NOT NULL, method TEXT NOT NULL, method_version TEXT NOT NULL,
  text TEXT NOT NULL, quality TEXT, available_at_utc TEXT NOT NULL, created_utc TEXT NOT NULL,
  UNIQUE(source_message_id, unit_kind, page_no, method_version)
);
CREATE VIRTUAL TABLE IF NOT EXISTS text_fts USING fts5(text, content='text_unit', content_rowid='id',
  tokenize='unicode61 remove_diacritics 2');
CREATE TRIGGER IF NOT EXISTS tu_ai AFTER INSERT ON text_unit BEGIN
  INSERT INTO text_fts(rowid, text) VALUES (new.id, new.text); END;
CREATE TRIGGER IF NOT EXISTS tu_ad AFTER DELETE ON text_unit BEGIN
  INSERT INTO text_fts(text_fts, rowid, text) VALUES ('delete', old.id, old.text); END;
CREATE TRIGGER IF NOT EXISTS tu_au AFTER UPDATE ON text_unit BEGIN
  INSERT INTO text_fts(text_fts, rowid, text) VALUES ('delete', old.id, old.text);
  INSERT INTO text_fts(rowid, text) VALUES (new.id, new.text); END;

CREATE TABLE IF NOT EXISTS claim(
  id INTEGER PRIMARY KEY, scope TEXT NOT NULL, text_unit_id INTEGER NOT NULL, source_message_id INTEGER NOT NULL,
  document_id INTEGER, page_no INTEGER, field TEXT NOT NULL, role TEXT, value_original TEXT, value_norm TEXT,
  currency TEXT, amount_minor INTEGER, span_start INTEGER, span_end INTEGER, snippet TEXT,
  method TEXT NOT NULL, rule_id TEXT NOT NULL, rule_version TEXT NOT NULL, evidence_level TEXT NOT NULL,
  status TEXT NOT NULL, status_reason TEXT, available_at_utc TEXT NOT NULL, created_utc TEXT NOT NULL,
  UNIQUE(text_unit_id, field, role, value_norm, span_start)
);
CREATE INDEX IF NOT EXISTS ix_claim_msg ON claim(source_message_id);
CREATE INDEX IF NOT EXISTS ix_claim_amount ON claim(scope, field, currency, amount_minor);
CREATE INDEX IF NOT EXISTS ix_claim_value ON claim(scope, field, value_norm);

CREATE TABLE IF NOT EXISTS entity(
  id INTEGER PRIMARY KEY, scope TEXT NOT NULL, kind TEXT NOT NULL, canonical_name TEXT NOT NULL,
  cnpj TEXT, created_utc TEXT NOT NULL, UNIQUE(scope, kind, canonical_name)
);
CREATE TABLE IF NOT EXISTS alias(
  id INTEGER PRIMARY KEY, entity_id INTEGER NOT NULL, alias_norm TEXT NOT NULL, status TEXT NOT NULL,
  basis TEXT, UNIQUE(entity_id, alias_norm)
);

CREATE TABLE IF NOT EXISTS operation(
  id TEXT PRIMARY KEY, scope TEXT NOT NULL, nature TEXT NOT NULL, title TEXT NOT NULL,
  anchor_kind TEXT, anchor_value TEXT, status TEXT NOT NULL, dimensions_json TEXT NOT NULL,
  summary_json TEXT NOT NULL, first_evidence_utc TEXT, last_evidence_utc TEXT, last_event_date TEXT,
  version INTEGER NOT NULL DEFAULT 1, fingerprint TEXT NOT NULL, superseded_by TEXT,
  created_utc TEXT NOT NULL, updated_utc TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_op_scope ON operation(scope, status, last_evidence_utc);
CREATE TABLE IF NOT EXISTS operation_version(
  operation_id TEXT NOT NULL, version INTEGER NOT NULL, snapshot_json TEXT NOT NULL,
  knowledge_cutoff_utc TEXT NOT NULL, reason TEXT, created_utc TEXT NOT NULL,
  PRIMARY KEY(operation_id, version)
);
CREATE TABLE IF NOT EXISTS operation_evidence(
  operation_id TEXT NOT NULL, source_message_id INTEGER NOT NULL, strength TEXT NOT NULL,
  reasons_json TEXT NOT NULL, available_at_utc TEXT NOT NULL,
  PRIMARY KEY(operation_id, source_message_id)
);
CREATE INDEX IF NOT EXISTS ix_opev_msg ON operation_evidence(source_message_id);
CREATE TABLE IF NOT EXISTS operation_link(
  op_a TEXT NOT NULL, op_b TEXT NOT NULL, kind TEXT NOT NULL, reasons_json TEXT NOT NULL, created_utc TEXT NOT NULL,
  PRIMARY KEY(op_a, op_b, kind)
);
CREATE TABLE IF NOT EXISTS operation_event(
  id INTEGER PRIMARY KEY, operation_id TEXT NOT NULL, kind TEXT NOT NULL, effective_date TEXT,
  known_at_utc TEXT NOT NULL, source_message_id INTEGER, claim_ids TEXT, summary TEXT NOT NULL,
  evidence_level TEXT NOT NULL, UNIQUE(operation_id, kind, source_message_id, summary)
);
CREATE TABLE IF NOT EXISTS financial_component(
  id TEXT PRIMARY KEY, operation_id TEXT NOT NULL, role TEXT NOT NULL, currency TEXT NOT NULL,
  amount_minor INTEGER NOT NULL, fx_currency TEXT, fx_amount_minor INTEGER, fee_minor INTEGER,
  payee TEXT, account_masked TEXT, effective_date TEXT, situation_json TEXT NOT NULL,
  match_group TEXT, evidence_json TEXT NOT NULL, known_at_utc TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_fc_op ON financial_component(operation_id);

CREATE TABLE IF NOT EXISTS finding(
  id TEXT PRIMARY KEY, scope TEXT NOT NULL, operation_id TEXT, rule_id TEXT NOT NULL, rule_version TEXT NOT NULL,
  kind TEXT NOT NULL, materiality TEXT NOT NULL, title TEXT NOT NULL, detail_json TEXT NOT NULL,
  proposed_action TEXT, state TEXT NOT NULL, first_seen_utc TEXT NOT NULL, updated_utc TEXT NOT NULL,
  knowledge_cutoff_utc TEXT NOT NULL, fingerprint TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ambiguity_queue(
  id TEXT PRIMARY KEY, scope TEXT NOT NULL, kind TEXT NOT NULL, subject TEXT NOT NULL, detail_json TEXT NOT NULL,
  state TEXT NOT NULL, created_utc TEXT NOT NULL, updated_utc TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS alert_candidate(
  id TEXT PRIMARY KEY, scope TEXT NOT NULL, operation_id TEXT, finding_id TEXT, rule_id TEXT NOT NULL,
  level TEXT NOT NULL, title TEXT NOT NULL, text TEXT NOT NULL, state TEXT NOT NULL, material_fp TEXT NOT NULL,
  first_utc TEXT NOT NULL, last_utc TEXT NOT NULL, occurrences INTEGER NOT NULL DEFAULT 1, receipt TEXT
);
CREATE TABLE IF NOT EXISTS job_checkpoint(job TEXT PRIMARY KEY, cursor_json TEXT NOT NULL, updated_utc TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS job_run(
  id INTEGER PRIMARY KEY, job TEXT NOT NULL, started_utc TEXT NOT NULL, finished_utc TEXT, status TEXT NOT NULL,
  stats_json TEXT, error TEXT, engine_version TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS report_run(
  id INTEGER PRIMARY KEY, scope TEXT NOT NULL, kind TEXT NOT NULL, period_start TEXT, period_end TEXT,
  knowledge_cutoff_utc TEXT NOT NULL, generated_utc TEXT NOT NULL, path_json TEXT, path_md TEXT,
  stats_json TEXT, content_sha256 TEXT, delivered INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS import_file(
  id INTEGER PRIMARY KEY, scope TEXT NOT NULL, kind TEXT NOT NULL, path TEXT NOT NULL, sha256 TEXT NOT NULL UNIQUE,
  account_masked TEXT, period_start TEXT, period_end TEXT, rows INTEGER, status TEXT NOT NULL, detail_json TEXT,
  imported_utc TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ledger_entry(
  id INTEGER PRIMARY KEY, import_id INTEGER NOT NULL, source_kind TEXT NOT NULL, entry_date TEXT,
  amount_minor INTEGER NOT NULL, currency TEXT NOT NULL, description TEXT, counterparty TEXT, document_ref TEXT,
  external_id TEXT, account_masked TEXT, status TEXT, row_hash TEXT NOT NULL, UNIQUE(import_id, row_hash)
);
""", """
DROP TABLE IF EXISTS ledger_entry; DROP TABLE IF EXISTS import_file; DROP TABLE IF EXISTS report_run;
DROP TABLE IF EXISTS job_run; DROP TABLE IF EXISTS job_checkpoint; DROP TABLE IF EXISTS alert_candidate;
DROP TABLE IF EXISTS ambiguity_queue; DROP TABLE IF EXISTS finding; DROP TABLE IF EXISTS financial_component;
DROP TABLE IF EXISTS operation_event; DROP TABLE IF EXISTS operation_link; DROP TABLE IF EXISTS operation_evidence;
DROP TABLE IF EXISTS operation_version; DROP TABLE IF EXISTS operation; DROP TABLE IF EXISTS alias;
DROP TABLE IF EXISTS entity; DROP TABLE IF EXISTS claim; DROP TRIGGER IF EXISTS tu_ai; DROP TRIGGER IF EXISTS tu_ad;
DROP TRIGGER IF EXISTS tu_au; DROP TABLE IF EXISTS text_fts; DROP TABLE IF EXISTS text_unit;
DROP TABLE IF EXISTS extraction_queue; DROP TABLE IF EXISTS document_page; DROP TABLE IF EXISTS document_occurrence;
DROP TABLE IF EXISTS source_document; DROP TABLE IF EXISTS source_message_version; DROP TABLE IF EXISTS source_message;
DROP TABLE IF EXISTS meta;
"""),
]


def now_utc():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def connect(path=None):
    p = path or config.DB_PATH
    os.makedirs(os.path.dirname(p), exist_ok=True)
    c = sqlite3.connect(p, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("PRAGMA busy_timeout=30000")
    migrate(c)
    return c


def migrate(c, target=None):
    c.execute("CREATE TABLE IF NOT EXISTS schema_migrations(version INTEGER PRIMARY KEY, description TEXT NOT NULL,"
              " applied_utc TEXT NOT NULL, down_sql TEXT NOT NULL)")
    done = {r[0] for r in c.execute("SELECT version FROM schema_migrations")}
    for v, desc, up, down in MIGRATIONS:
        if v in done or (target is not None and v > target):
            continue
        c.executescript("BEGIN;" + up + "COMMIT;")
        c.execute("INSERT INTO schema_migrations(version, description, applied_utc, down_sql) VALUES(?,?,?,?)",
                  (v, desc, now_utc(), down))
        c.commit()


def rollback_to(c, target):
    """Reverte migrações acima de target (somente banco novo)."""
    rows = c.execute("SELECT version, down_sql FROM schema_migrations WHERE version>? ORDER BY version DESC",
                     (target,)).fetchall()
    for v, down in rows:
        c.executescript("BEGIN;" + down + "COMMIT;")
        c.execute("DELETE FROM schema_migrations WHERE version=?", (v,))
        c.commit()
    return [r[0] for r in rows]


def schema_version(c):
    r = c.execute("SELECT max(version) FROM schema_migrations").fetchone()
    return r[0] or 0


def open_source(path=None):
    """Fonte do coletor: somente leitura, sem immutable (respeita WAL vivo)."""
    p = path or config.SOURCE_DB
    c = sqlite3.connect("file:%s?mode=ro" % p, uri=True, timeout=10)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA query_only=ON")
    return c


def get_meta(c, k, default=None):
    r = c.execute("SELECT value FROM meta WHERE key=?", (k,)).fetchone()
    return r[0] if r else default


def set_meta(c, k, v):
    c.execute("INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, str(v)))
