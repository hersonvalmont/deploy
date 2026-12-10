"""Adaptador HTTP do Control (formato de control-delegate.js: POST /tasks/{id}/context). Verifica o ACK (ok + eco da chave de idempotencia)
antes de considerar persistido; qualquer outra resposta e falha (a abertura fica bloqueada, EF_PERSISTENCIA). Sem credenciais no codigo:
o token vem de um provedor injetado. Em staging so fala com um servidor local falso."""
import json, urllib.parse, urllib.request, urllib.error
from .util import digest

class ControlHttp:
    def __init__(self, base_url, token_provider, timeout=10, allowed_hosts=None):
        u = urllib.parse.urlparse(base_url)
        if u.hostname not in (allowed_hosts or ("127.0.0.1", "localhost")) or u.scheme not in ("http", "https") or u.username or u.password \
           or (u.scheme == "http" and u.hostname not in ("127.0.0.1", "localhost")):
            raise ValueError("url nao permitida")
        self.base, self.tok, self.timeout = base_url.rstrip("/"), token_provider, timeout
    def _post(self, path, body, idem):
        req = urllib.request.Request(self.base + path, data=json.dumps(body, ensure_ascii=False).encode(), method="POST",
                                     headers={"content-type": "application/json", "authorization": "Bearer " + self.tok(), "idempotency-key": idem})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return r.status, json.loads(r.read().decode() or "{}")
        except urllib.error.HTTPError as e:
            return e.code, {}
    def save_briefing(self, task_id, rev, payload):
        idem = digest(["briefing", task_id, rev, payload.get("hash")])
        st, d = self._post("/tasks/%d/context" % task_id, {"kind": "briefing", "rev": rev, **payload}, idem)
        if st != 200 or d.get("ok") is not True or d.get("idempotency_key") != idem:
            raise RuntimeError("Control nao confirmou a persistencia (status %s)" % st)       # ACK ausente/divergente = nao persistido
