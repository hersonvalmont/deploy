// Logica pura do plugin de exclusividade do gateway (STAGING). Sem efeitos colaterais alem de auditoria opcional.
// Contrato: decide(event, ctx, opts) -> {suppress: bool, reason: string}. Falha fechada quando ha concessao ativa e a conversa nao pode ser identificada.
import fs from "node:fs";
import { createRequire } from "node:module";
const GATEWAY = "gateway_auto_reply";
const JID = /\d{8,}(?:-\d+)?@(?:s\.whatsapp\.net|lid|g\.us)/gi;
const DIGITS = /(?<!\d)\d{8,15}(?!\d)/g;

export function candidates(event, ctx) {
  const vals = [ctx?.sessionKey, ctx?.chatId, ctx?.senderId, event?.sessionKey, event?.chatId, event?.senderId, event?.from, event?.to, event?.peer,
    event?.conversationId, event?.threadId, event?.recipient, event?.payload?.chatId, event?.payload?.senderId, event?.payload?.from, event?.payload?.to,
    event?.message?.chatId, event?.message?.senderId, event?.message?.from, event?.message?.to].filter(v => v !== undefined && v !== null).map(String);
  const chans = [ctx?.channel, ctx?.messageProvider, event?.channel, event?.messageProvider].filter(Boolean).map(v => String(v).toLowerCase());
  const whatsapp = chans.some(c => c.includes("whatsapp")) || vals.some(v => /whatsapp|@s\.whatsapp\.net|@lid|@g\.us/i.test(v));
  const ids = new Set();
  for (const v of vals) {
    for (const m of v.match(JID) || []) ids.add(m.toLowerCase());
    for (const m of v.match(DIGITS) || []) ids.add(m);
  }
  return { whatsapp, ids: [...ids] };
}

const digitsOf = s => String(s).split("@")[0].replace(/\D/g, "");

export function activeLeases(registry, now, openDb) {
  // undefined = sem registro (legado); lanca = ilegivel
  if (!fs.existsSync(registry)) return undefined;
  const db = openDb(registry);
  try { return db.prepare("select chat, owner from lease where expires >= ?").all(now); } finally { db.close(); }
}

export function defaultOpen(registry) {
  const require = createRequire(import.meta.url);
  const { DatabaseSync } = require("node:sqlite");
  const db = new DatabaseSync(registry, { readOnly: true });
  db.exec("pragma busy_timeout=250");
  return db;
}

export function decide(event, ctx, opts = {}) {
  const registry = opts.registry, now = (opts.now ?? Date.now() / 1000), open = opts.openDb || defaultOpen;
  let leases;
  try { leases = activeLeases(registry, now, open); }
  catch (e) { return { suppress: true, reason: "registro_ilegivel:" + (e?.code || e?.name || "erro") }; }
  if (leases === undefined) return { suppress: false, reason: "sem_registro" };
  if (leases.length === 0) return { suppress: false, reason: "sem_concessao_ativa" };
  const { whatsapp, ids } = candidates(event, ctx);
  if (!whatsapp) return { suppress: false, reason: "fora_do_whatsapp" };
  if (ids.length === 0) return { suppress: true, reason: "conversa_nao_identificada_com_piloto_ativo" };
  for (const l of leases) {
    if (l.owner === GATEWAY) continue;
    const ld = digitsOf(l.chat);
    for (const id of ids) if (id === String(l.chat).toLowerCase() || (ld.length >= 8 && digitsOf(id) === ld)) return { suppress: true, reason: "conversa_em_piloto:" + l.owner };
  }
  return { suppress: false, reason: "livre" };
}

export function registerHooks(api, opts = {}) {
  const cfgc = api.pluginConfig || {};
  const o = { registry: opts.registry || cfgc.registry || process.env.ISIS_EXCLUSIVITY_REGISTRY || "/root/.openclaw/workspace/state/isis_exclusivity/registry.sqlite3", openDb: opts.openDb, now: opts.now };
  const audit = opts.audit || cfgc.auditFile && (rec => { try { fs.appendFileSync(cfgc.auditFile, JSON.stringify(rec) + "\n"); } catch (_) {} }) || (() => {});
  const handler = hook => (event, ctx) => {
    let d;
    try { d = decide(event, ctx, { ...o, now: o.now ? o.now() : undefined }); } catch (e) { d = { suppress: true, reason: "erro_inesperado:" + (e?.name || "erro") }; }
    if (d.suppress) { audit({ ts: Date.now() / 1000, hook, reason: d.reason }); return { cancel: true, cancelReason: "isis_exclusivity_pilot" }; }
  };
  for (const h of ["message_sending", "reply_payload_sending"]) api.on(h, handler(h), { priority: 2000 });
}
