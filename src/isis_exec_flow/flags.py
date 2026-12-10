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
    def _read(self):
        if self.override is not None:
            return dict(self.override)
        try:
            data = json.loads(self.path.read_text())
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}  # ausente/ilegivel = tudo desligado (falha fechada)
    def on(self, name):
        if name not in NAMES:
            raise KeyError(name)
        return self._read().get(name) is True  # so o booleano true liga ("true"/1 nao ligam)
    def require(self, name):
        if not self.on(name):
            raise Disabled("flag '%s' desligada" % name)
