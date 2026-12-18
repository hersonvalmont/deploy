"""Relogio virtual, base SQLite independente, eventos estruturados, redacao e idempotencia."""
import hashlib
import json
import os
import re
import sqlite3
import threading
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from . import guard

TZ = ZoneInfo("America/Sao_Paulo")


class VirtualClock:
    def __init__(self, start):
        if start.tzinfo is None:
            start = start.replace(tzinfo=TZ)
        self._now = start
        self._lock = threading.Lock()

    def now(self):
        with self._lock:
            return self._now

    def set(self, dt):
        with self._lock:
            self._now = dt if dt.tzinfo else dt.replace(tzinfo=TZ)

    def advance(self, **kw):
        with self._lock:
            self._now = self._now + timedelta(**kw)
        return self._now


def iso(dt):
    return dt.astimezone(TZ).isoformat(timespec="seconds") if dt else None


def parse(s):
    return datetime.fromisoformat(s) if s else None


def h(texto, n=12):
    return hashlib.sha256(str(texto).encode()).hexdigest()[:n]


# ------------------------------------------------------------------ redacao
_RX_SENHA = re.compile(r"LABPW-[A-Za-z0-9]+")
_RX_MAC = re.compile(r"\b([0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b")
_CHAVES_SENSIVEIS = {"senha", "password", "pin", "mac", "token", "segredo", "chave_pix"}


def redact(obj):
    if isinstance(obj, dict):
        return {k: ("[REDIGIDO]" if k.lower() in _CHAVES_SENSIVEIS else redact(v)) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [redact(v) for v in obj]
    if isinstance(obj, str):
        return _RX_MAC.sub("[MAC_REDIGIDO]", _RX_SENHA.sub("[CREDENCIAL_REDIGIDA]", obj))
    return obj


SCHEMA = """
CREATE TABLE IF NOT EXISTS clientes(
  id TEXT PRIMARY KEY, nome TEXT, vinculo TEXT, indicado_por TEXT, rota TEXT, rota_norm TEXT,
  rota_status TEXT, estado TEXT, plano TEXT, opt_out INTEGER DEFAULT 0, cancelado INTEGER DEFAULT 0,
  manter_ate_fim INTEGER DEFAULT 0, ultimo_contato_in TEXT, atendimento_aberto INTEGER DEFAULT 0,
  desistiu INTEGER DEFAULT 0, criado_em TEXT);
CREATE TABLE IF NOT EXISTS contas(
  id TEXT PRIMARY KEY, cliente_id TEXT, idx INTEGER, modalidade TEXT, app TEXT, aparelho TEXT,
  usuario TEXT, mac_ref TEXT, status TEXT, vigencia_ate TEXT, UNIQUE(cliente_id, idx));
CREATE TABLE IF NOT EXISTS testes(
  id TEXT PRIMARY KEY, cliente_id TEXT, conta_id TEXT, rota_norm TEXT, mac_ref TEXT, status TEXT,
  solicitado_em TEXT, gerado_em TEXT, entregue_em TEXT, expira_em TEXT, usuario TEXT,
  followup TEXT DEFAULT 'pendente', UNIQUE(cliente_id));
CREATE TABLE IF NOT EXISTS pagamentos(
  id TEXT PRIMARY KEY, cliente_id TEXT, comprovante_ref TEXT UNIQUE, valor_centavos INTEGER,
  plano TEXT, recebido_em TEXT, status TEXT, confirmado_em TEXT, tipo TEXT, ciclo TEXT);
CREATE TABLE IF NOT EXISTS outbox(
  id TEXT PRIMARY KEY, idem TEXT UNIQUE, cliente_id TEXT, destino TEXT, tipo TEXT, texto_redigido TEXT,
  texto_hash TEXT, aprovacao_id TEXT, status TEXT, tentativas INTEGER DEFAULT 0, criado_em TEXT,
  liberar_em TEXT, recibo TEXT, precondicao TEXT, ref TEXT);
CREATE TABLE IF NOT EXISTS alertas(
  id TEXT PRIMARY KEY, idem TEXT UNIQUE, tipo TEXT, texto TEXT, status TEXT, recibo TEXT, criado_em TEXT,
  tentativas INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS idem(
  chave TEXT PRIMARY KEY, tipo TEXT, status TEXT, resultado TEXT, criado_em TEXT, atualizado_em TEXT);
CREATE TABLE IF NOT EXISTS ops(
  id TEXT PRIMARY KEY, idem TEXT UNIQUE, tipo TEXT, cliente_id TEXT, conta_id TEXT, status TEXT,
  payload TEXT, resultado TEXT, criado_em TEXT, atualizado_em TEXT);
CREATE TABLE IF NOT EXISTS pedidos(
  id TEXT PRIMARY KEY, idem TEXT UNIQUE, tipo TEXT, cliente_id TEXT, status TEXT, dados TEXT, criado_em TEXT);
CREATE TABLE IF NOT EXISTS sugestoes(
  chave TEXT PRIMARY KEY, titulo TEXT, ano TEXT, temporada TEXT, pedidos INTEGER, status TEXT);
CREATE TABLE IF NOT EXISTS eventos(
  seq INTEGER PRIMARY KEY AUTOINCREMENT, em TEXT, run_id TEXT, correlation_id TEXT, idem TEXT,
  tipo TEXT, cliente_id TEXT, estado_ant TEXT, estado_novo TEXT, regra TEXT, detalhe TEXT);
"""


class DB:
    """Conexao SQLite unica e serializada; cada `tx()` e BEGIN IMMEDIATE."""

    def __init__(self, path, schema=SCHEMA):
        guard.check_path(path)
        self.path = path
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=10)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(schema)

    def tx(self):
        db = self

        class _Tx:
            def __enter__(self_):
                db._lock.acquire()
                db.conn.execute("BEGIN IMMEDIATE")
                return db.conn

            def __exit__(self_, et, ev, tb):
                try:
                    db.conn.execute("COMMIT" if et is None else "ROLLBACK")
                finally:
                    db._lock.release()
                return False
        return _Tx()

    def x(self, sql, args=()):
        with self._lock:
            return self.conn.execute(sql, args)

    def q(self, sql, args=()):
        with self._lock:
            return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def one(self, sql, args=()):
        r = self.q(sql, args)
        return r[0] if r else None

    def close(self):
        with self._lock:
            self.conn.close()


class EventLog:
    def __init__(self, db, clock, run_id, jsonl_path):
        guard.check_path(jsonl_path)
        self.db, self.clock, self.run_id, self.path = db, clock, run_id, jsonl_path
        self._lock = threading.Lock()

    def log(self, tipo, cliente_id=None, estado_ant=None, estado_novo=None, regra=None,
            idem=None, correlation_id=None, **detalhe):
        ev = {"em": iso(self.clock.now()), "run_id": self.run_id,
              "correlation_id": correlation_id or cliente_id or "-", "idem": idem, "tipo": tipo,
              "cliente_id": cliente_id, "estado_ant": estado_ant, "estado_novo": estado_novo,
              "regra": regra, "detalhe": redact(detalhe)}
        with self._lock, self.db._lock:
            self.db.conn.execute(
                "INSERT INTO eventos(em,run_id,correlation_id,idem,tipo,cliente_id,estado_ant,estado_novo,regra,detalhe)"
                " VALUES(?,?,?,?,?,?,?,?,?,?)",
                (ev["em"], ev["run_id"], ev["correlation_id"], idem, tipo, cliente_id, estado_ant,
                 estado_novo, regra, json.dumps(ev["detalhe"], ensure_ascii=False)))
            with open(self.path, "a") as f:
                f.write(json.dumps(ev, ensure_ascii=False) + "\n")
        return ev

    def of(self, tipo=None, cliente_id=None):
        sql, a = "SELECT * FROM eventos WHERE 1=1", []
        if tipo:
            sql += " AND tipo=?"; a.append(tipo)
        if cliente_id:
            sql += " AND cliente_id=?"; a.append(cliente_id)
        return self.db.q(sql + " ORDER BY seq", a)


class Idem:
    """Controle de idempotencia persistente. claim() e atomico (INSERT com PK)."""

    def __init__(self, db, clock):
        self.db, self.clock = db, clock

    def claim(self, chave, tipo):
        with self.db.tx() as c:
            row = c.execute("SELECT * FROM idem WHERE chave=?", (chave,)).fetchone()
            if row:
                return False, dict(row)
            now = iso(self.clock.now())
            c.execute("INSERT INTO idem VALUES(?,?,?,?,?,?)", (chave, tipo, "EM_ANDAMENTO", None, now, now))
            return True, None

    def finish(self, chave, status, resultado=None):
        with self.db.tx() as c:
            c.execute("UPDATE idem SET status=?, resultado=?, atualizado_em=? WHERE chave=?",
                      (status, json.dumps(redact(resultado), ensure_ascii=False) if resultado is not None else None,
                       iso(self.clock.now()), chave))

    def get(self, chave):
        return self.db.one("SELECT * FROM idem WHERE chave=?", (chave,))


_IDS = {"n": 0, "lock": threading.Lock()}


def reset_ids():
    with _IDS["lock"]:
        _IDS["n"] = 0


def new_id(prefix):
    """Ids deterministicos por contexto (reprodutibilidade das evidencias)."""
    with _IDS["lock"]:
        _IDS["n"] += 1
        return f"{prefix}-{_IDS['n']:05d}"
