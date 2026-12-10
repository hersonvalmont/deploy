"""Memoria Governada via OUTBOX durável: a missao nunca depende da memoria estar no ar; fato duradouro fica pendente e e reenviado
idempotentemente. A ligacao real a Memoria Governada NAO esta integrada em staging (sink injetado); declarado no relatorio."""
import sqlite3
from .util import digest

class OutboxMemory:
    def __init__(self, path, sink=None):
        self.c = sqlite3.connect(path, isolation_level=None); self.sink = sink
        self.c.execute("create table if not exists outbox(k text primary key, fact text not null, sent int not null default 0)")
    def save(self, d):
        self.c.execute("insert or ignore into outbox(k,fact) values(?,?)", (digest(d), repr(sorted(d.items()))))
        self.flush()
    def flush(self):
        if not self.sink:
            return 0
        n = 0
        for k, fact in self.c.execute("select k,fact from outbox where sent=0").fetchall():
            try:
                self.sink(k, fact)
            except Exception:
                break
            self.c.execute("update outbox set sent=1 where k=?", (k,)); n += 1
        return n
    def pending(self):
        return self.c.execute("select count(*) from outbox where sent=0").fetchone()[0]
