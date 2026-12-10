"""Tres flags independentes, todas DESLIGADAS por padrao. Fonte: arquivo JSON (rollback sem reinicio)."""
import json, os
from pathlib import Path
from .util import Disabled

NAMES = ("briefing", "matrix", "handoff")
DEFAULT_PATH = Path(os.environ.get("ISIS_EF_FLAGS_FILE", "/root/.openclaw/workspace/state/isis_exec_flow/flags.json"))

class Flags:
    def __init__(self, path=None, override=None):
        self.path = Path(path) if path else DEFAULT_PATH
        self.override = override  # so testes
    last_error = None
    def _read(self):
        if self.override is not None:
            return dict(self.override)
        try:
            data = json.loads(self.path.read_text())
            self.last_error = None if isinstance(data, dict) else "conteudo nao e objeto JSON"
            return data if isinstance(data, dict) else {}
        except FileNotFoundError:
            self.last_error = None
            return {}
        except (OSError, ValueError) as e:
            self.last_error = type(e).__name__   # ilegivel/corrompido = tudo desligado (falha fechada), mas VISIVEL em health()
            return {}
    def health(self):
        vals = {n: self.on(n) for n in NAMES}
        return {"ok": self.last_error is None, "error": self.last_error, "flags": vals}
    def on(self, name):
        if name not in NAMES:
            raise KeyError(name)
        return self._read().get(name) is True  # so o booleano true liga ("true"/1 nao ligam)
    def require(self, name):
        if not self.on(name):
            raise Disabled("flag '%s' desligada" % name)
