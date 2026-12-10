// Adaptador de STAGING para o gancho de envio do gateway (ja existe um gancho que cancela respostas: "cancelled_by_reply_payload_sending_hook").
// NAO esta instalado no gateway. Contrato: shouldSuppress({chat, processor}) -> true = cancelar o envio.
// Falha fechada: qualquer erro, timeout ou saida inesperada do verificador = suprimir.
const { spawnSync } = require("child_process");
const path = require("path");
function shouldSuppress(ctx, opts = {}) {
  const gate = opts.gate || path.join(__dirname, "isis_exclusivity_gate.py");
  const args = [gate, "--chat", String(ctx.chat || ""), "--processor", String(ctx.processor || "gateway_auto_reply")];
  if (opts.registry) args.push("--registry", opts.registry);
  if (!ctx.chat) return true;
  const r = spawnSync(opts.python || "python3", args, { timeout: opts.timeoutMs || 3000, encoding: "utf8" });
  if (r.error || r.status === null) return true;
  return r.status !== 0;
}
module.exports = { shouldSuppress };
