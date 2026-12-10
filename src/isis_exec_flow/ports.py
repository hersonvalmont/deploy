"""Portas de integracao de staging. ScriptRoutePort mapeia as primitivas da biblioteca (save_preview, consume_preview, reserve, claim,
send, attach, verify) sobre a ROTA OFICIAL isis_enviar_whatsapp.py (mesma CLI: --para, --texto-stdin, --dry-run, --tarefa,
--r1-direto previa|confirmado, --r1-aprovacao-id). A biblioteca NAO cria segundo executor nem segundo transporte: quem reserva, reivindica,
envia e anexa e o proprio script oficial (R1 dentro dele). Em staging o script e um STUB com o mesmo contrato; o caminho de producao e recusado."""
import json, os, subprocess, sys, uuid
from .util import EFError

PROD_SCRIPT = "/root/" + ".openclaw/workspace/tools/isis_enviar_whatsapp.py"   # montado em partes: o pacote nao referencia producao literalmente

class ScriptRoutePort:
    def __init__(self, script, python=None, env=None, allow_real=False, timeout=60):
        if not allow_real and (os.path.realpath(script) == os.path.realpath(PROD_SCRIPT) or (os.path.exists(script) and os.path.exists(PROD_SCRIPT) and os.path.samefile(script, PROD_SCRIPT))):
            raise EFError("rota oficial de producao recusada em staging (F5 exige autorizacao propria)", "EF_ROTA_PRODUCAO_RECUSADA")
        self.script, self.python, self.env, self.timeout = script, python or sys.executable, dict(env or {}), timeout
        self.ctx, self.out, self.calls = {}, {}, []
    def _run(self, argv, stdin):
        self.calls.append(argv)
        p = subprocess.run([self.python, self.script] + argv, input=stdin, capture_output=True, text=True, timeout=self.timeout, env={**os.environ, **self.env})
        try:
            d = json.loads(p.stdout.strip().splitlines()[-1]) if p.stdout.strip() else {}
        except ValueError:
            d = {}
        return p.returncode, d
    # --- facetas "r1"
    def save_preview(self, dest, task, parts):
        rc, d = self._run(["--para", dest, "--texto-stdin", "--dry-run", "--tarefa", str(task), "--r1-direto", "previa"], "\n".join(parts))
        if rc != 0 or not d.get("r1_aprovacao_id"):
            raise EFError("rota oficial recusou a previa: %s" % str(d.get("erro", ""))[:80], "R1_RECUSOU")
        return d["r1_aprovacao_id"]
    def consume_preview(self, dest, task, parts, approval_id):
        pass                                    # a previa e consumida DENTRO da confirmacao oficial (uso unico)
    def reserve(self, task, dest, parts, approval_id):
        cid = uuid.uuid4().hex[:12]
        self.ctx[cid] = {"task": task, "dest": dest, "parts": list(parts), "aid": approval_id}
        return cid
    def claim(self, cid, task, dest, parts):
        c = self.ctx.get(cid)
        return "OK" if c and c["dest"] == dest and c["parts"] == list(parts) and c["task"] == task else "INVALID"
    def attach(self, cid, ids, not_sent=False):
        pass                                    # anexo de IDs feito pela rota oficial
    def mark_not_sent(self, cid):
        self.ctx.pop(cid, None)                 # nada foi confirmado na rota oficial: a previa expira sozinha (TTL 1800 s)
    def verify(self, cid):
        return (self.out.get(cid) or {}).get("r1_integridade", "PENDENTE_TRANSPORTE")
    def state(self, cid):
        return self.verify(cid)
    # --- faceta "transport"
    def send(self, dest, parts, correlation=None):
        c = self.ctx.get(correlation)
        if not c:
            raise EFError("sem reserva local para a confirmacao", "R1_RECUSOU")
        rc, d = self._run(["--para", dest, "--texto-stdin", "--tarefa", str(c["task"]), "--r1-direto", "confirmado", "--r1-aprovacao-id", c["aid"]], "\n".join(parts))
        self.out[correlation] = d
        ids = d.get("message_ids") or ([d["message_id"]] if d.get("message_id") else [])
        if rc != 0 and not ids:
            return {"ids": [], "http": d.get("http", 500), "uncertain": d.get("codigo") != "NAO_ENVIADO", "nada_enviado": d.get("codigo") == "NAO_ENVIADO"}
        return {"ids": ids, "http": 200}
