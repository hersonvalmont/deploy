// Harness de STAGING do plugin de exclusividade do gateway (sem gateway, sem rede). Uso: node gw_harness.mjs '<json>'
import { registerHooks, decide, warm } from "../src/isis_exec_flow_pilot/staging_integration/gateway_plugin/exclusivity_logic.mjs";
const a = JSON.parse(process.argv[2]);
const hooks = {};
const api = { pluginConfig: { registry: a.registry, auditFile: a.auditFile }, on(name, fn, opts) { hooks[name] = { fn, opts }; } };
if (a.mode === "register") { registerHooks(api); console.log(JSON.stringify({ hooks: Object.keys(hooks), priorities: Object.values(hooks).map(h => h.opts?.priority) })); }
if (a.mode === "cases") {
  registerHooks(api);
  console.log(JSON.stringify(a.cases.map(c => { const r = hooks[c.hook || "message_sending"].fn(c.event, c.ctx || {}); return r ? { cancel: r.cancel === true, why: r.cancelReason } : { cancel: false }; })));
}
if (a.mode === "loop") {
  if (a.warm !== false) warm();                                   // o plugin aquece no registro; a primeira decisao e medida a parte
  const t = []; const reasons = {}; let thrown = 0;
  const end = Date.now() + (a.ms || 0);
  for (let i = 0; i < (a.n || 0) || Date.now() < end; i++) {
    const t0 = process.hrtime.bigint();
    try { const d = decide(a.event, a.ctx || {}, { registry: a.registry }); const k = d.reason.split(":")[0]; reasons[k] = (reasons[k] || 0) + 1; } catch (e) { thrown++; }
    t.push(Number(process.hrtime.bigint() - t0) / 1e6);
    if (a.ms && i > 200000) break;
  }
  const first = t[0]; t.sort((x, y) => x - y);
  console.log(JSON.stringify({ n: t.length, first_ms: first, p50: t[Math.floor(t.length * 0.5)], p99: t[Math.floor(t.length * 0.99)], max: t[t.length - 1], reasons, thrown }));
}
