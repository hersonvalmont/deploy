// Envio em duplicidade no caminho do AGENTE (Valmont, 05/11/2026, caso Kate). Mesmo critério de tools/isis_envio_duplo.py (v2, regra leve):
//  - DESCARTA em silêncio só a duplicata óbvia: resposta do agente quase idêntica (>= 85% das palavras de conteúdo) ao que a Ísis JÁ mandou à mesma pessoa
//    há menos de 2 min (por qualquer caminho, inclusive envio do sistema ainda em voo) e sem que a pessoa tenha escrito depois;
//  - dá ao agente, como contexto, o que a Ísis já disse à pessoa nos últimos 12 min, para ele não repetir.
// Falha de leitura = não mexe em nada.
import fs from "node:fs";
import { DatabaseSync } from "node:sqlite";
import { jidsDaConversa } from "./conversa.mjs";
import { comandoConducao, solicitacaoExplicitaIsis } from "./comandos-conducao.mjs";

const WS = "/root/.openclaw/workspace";

// 17/11/2026 (@conducao): mensagens enviadas a pedido do Valmont pelo Claude/GPT saem SEM prefixo e pelo servidor (id 3EB0...), mas são FALA DELE.
// state/isis_conducao/enviados.jsonl guarda esses ids; id "3EB0..." que está lá conta como do dono.
import { readFileSync as _rf } from "node:fs";
export function idsConducao({ desdeMs = Date.now() - 48 * 3600e3, limite = 500 } = {}) {
  try {
    const corte = Number(desdeMs), s = new Set();
    const linhas = _rf(`${process.env.ISIS_CONDUCAO_DIR || WS + "/state/isis_conducao"}/enviados.jsonl`, "utf8").split("\n");
    for (const l of linhas.slice(limite > 0 ? -limite : 0)) {
      if (!l.trim()) continue;
      try { const e = JSON.parse(l); if (e.id && Date.parse(e.em) >= corte) s.add(String(e.id)); } catch {}
    }
    return s;
  } catch { return new Set(); }
}
export const naoIsisSql = () => { const ids = [...idsConducao()].filter((x) => /^[A-Za-z0-9]+$/.test(x)).slice(-200); return `(coalesce(message_id,'') not like '3EB0%'${ids.length ? ` or message_id in (${ids.map((x) => `'${x}'`).join(",")})` : ""})`; };
export const COLETOR = `${WS}/state/isis_whatsapp_memory/whatsapp-memory.sqlite3`;
const REGISTRO = `${WS}/state/isis_envio_duplo/recentes.json`;
export const DESCARTE_MS = 120 * 1000, JANELA_MS = 12 * 60 * 1000, DESCARTE_COB = 0.85, MIN_TOKENS = 3;
const STOP = new Set(`a o as os de da do das dos e em no na nos nas um uma uns umas para pra por com sem que se ao aos ele ela eles elas seu sua seus suas isso esse essa esses essas
este esta estes estas neste nesta nesse nessa so mais muito ja nao tambem the of and ate como tem sao foi era vou voce voces meu minha lhe te me boa tarde noite bom dia ola oi obrigada obrigado desculpa desculpas tudo bem abraco abracos combinado certo beleza entendi perfeito otimo`.split(/\s+/));   // 06/11: saudação e cortesia não são conteúdo
const PREFIXO = /^[\s\u2800]*(?:🟣\s*)?\*{0,2}\s*[ÍI]sis(?:\s+(?:[Pp]rado|[Rr]odrigues))?\s*:\s*\*{0,2}\s*/i;

export function tokens(texto) {
  let t = String(texto || "").replace(PREFIXO, "");
  t = t.replace(/^\s*[A-ZÀ-Ý][\wÀ-ÿ'-]*[,!]\s+/, "");     // vocativo no começo: não conta como assunto
  t = t.normalize("NFKD").replace(/[̀-ͯ]/g, "").toLowerCase();
  return new Set((t.match(/[a-z0-9]{3,}/g) || []).filter((w) => !STOP.has(w)));
}
export function cobertura(novo, existentes) {
  const n = tokens(novo);
  if (n.size < MIN_TOKENS) return { cob: 0, n };
  let c = 0; for (const w of n) if (existentes.has(w)) c++;
  return { cob: c / n.size, n };
}

function conversa(db, to) {
  const jids = jidsDaConversa(db, to);
  if (to.endsWith("@g.us")) return { jids, chaves: [to] };
  // Chaves curtas ficam apenas para ler o registro legado de deduplicação.
  const chaves = [...new Set(jids.map((j) => j.endsWith("@lid") ? j.split("@")[0] : j.split("@")[0].slice(-8)))];
  return { jids, chaves };
}

// { msgs: [{ts, texto}] da Ísis nos últimos 12 min, ultimoIn: ts (ms) da última mensagem DA PESSOA (texto ou mídia), chaves }
export function recentes(to, { agora = Date.now(), dbPath = COLETOR } = {}) {
  const db = new DatabaseSync(dbPath, { readOnly: true });
  try {
    const { jids, chaves } = conversa(db, to);
    const q = jids.map(() => "?").join(",");
    const msgs = db.prepare(`select ts_ms ts, content texto from messages where chat_jid in (${q}) and direction='outbound' and ts_ms>? and ts_ms<=? and substr(content,1,14) like '%sis:%' order by ts_ms`)
      .all(...jids, agora - JANELA_MS, agora);
    const r = db.prepare(`select max(ts_ms) m from messages where chat_jid in (${q}) and direction='inbound' and (coalesce(content,'')<>'' or media_type is not null) and ts_ms<=?`).get(...jids, agora);
    return { msgs: msgs.map((m) => ({ ts: Number(m.ts), texto: String(m.texto || "") })), ultimoIn: Number(r?.m || 0), chaves };
  } finally { try { db.close(); } catch {} }
}

function doRegistro(chaves, agora, registro = REGISTRO) {
  try {
    const l = JSON.parse(fs.readFileSync(registro, "utf8"));
    return l.filter((x) => agora - x.ts * 1000 < DESCARTE_MS && (x.chaves || []).some((k) => chaves.includes(k))).map((x) => ({ ts: x.ts * 1000, texto: String(x.texto || "") }));
  } catch { return []; }
}

// null | { ts, texto, cob }  (só a duplicata óbvia)
export function duplicata(texto, to, opts = {}) {
  try {
    const agora = opts.agora ?? Date.now();
    if (tokens(texto).size < MIN_TOKENS) return null;
    const r = recentes(to, opts);
    const todas = [...r.msgs.filter((m) => agora - m.ts < DESCARTE_MS), ...doRegistro(r.chaves, agora, opts.registro)];
    if (!todas.length) return null;
    const existentes = new Set(); for (const m of todas) for (const w of tokens(m.texto)) existentes.add(w);
    const { cob } = cobertura(texto, existentes);
    if (cob < DESCARTE_COB) return null;
    const mais = todas.reduce((a, b) => (b.ts > a.ts ? b : a));
    if (r.ultimoIn > Math.min(...todas.map((m) => m.ts))) return null;      // a pessoa escreveu depois: pode ser pergunta nova
    return { ts: mais.ts, texto: mais.texto, cob };
  } catch { return null; }
}

// Contexto para o agente: o que a Ísis já disse a esta pessoa nos últimos 12 min ("" se nada)
export function contexto(to, opts = {}) {
  try {
    const agora = opts.agora ?? Date.now();
    const r = recentes(to, opts);
    const ult = r.msgs.slice(-3);
    if (!ult.length) return "";
    const hhmm = (ms) => new Date(ms).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit", timeZone: "America/Sao_Paulo" });
    const linhas = ult.map((m) => `- ${hhmm(m.ts)} «${m.texto.replace(PREFIXO, "").replace(/\s+/g, " ").slice(0, 220)}»`).join("\n");
    return `<ja-enviado-a-esta-pessoa>\nA Ísis JÁ mandou isto a esta pessoa nos últimos 12 minutos, por qualquer caminho (outro serviço, tarefa ou você mesma). Não repita nem reescreva o que já foi dito; responda só ao que ainda não foi respondido:\n${linhas}\n</ja-enviado-a-esta-pessoa>`;
  } catch { return ""; }
}


// 16/11/2026 (Valmont, caso Tiago): o VALMONT escreveu nesta conversa privada nos últimos N min (mensagem de saída que NÃO é da Ísis) => a Ísis não responde
// (nem à resposta da outra pessoa ao Valmont). Devolve { ts } da última fala dele ou null. Falha de leitura = null (não mexe em nada).
export function donoPresente(to, { minutos = 60, agora = Date.now(), dbPath = COLETOR } = {}) {
  try {
    if (!to || to.endsWith("@g.us")) return null;
    const db = new DatabaseSync(dbPath, { readOnly: true });
    try {
      const { jids } = conversa(db, to);
      const q = jids.map(() => "?").join(",");
      const r = db.prepare(`select max(ts_ms) m from messages where chat_jid in (${q}) and direction='outbound' and ts_ms>? and ts_ms<=? and substr(coalesce(content,''),1,14) not like '%sis:%' and ${naoIsisSql()} and (coalesce(content,'')<>'' or media_type is not null)`)
        .get(...jids, agora - minutos * 60000, agora);
      return r?.m ? { ts: Number(r.m) } : null;
    } finally { try { db.close(); } catch {} }
  } catch { return null; }
}


// 19/11/2026 (Valmont, caso Daize Tio Fred 12:47: ele respondeu às 12:43 e 12:45 e a Ísis falou depois): quando o VALMONT escreve na conversa, a Ísis fica 5 minutos em silêncio,
// mesmo com a delegação ligada. Só entra se a pessoa chamou "Ísis" pelo nome na mensagem de agora (inbText) ou se o próprio Valmont chamou a Ísis dentro da janela.
// Conta qualquer fala dele (texto, áudio, figurinha); fala com prefixo da Ísis ou id do servidor não conta. Grupo fica de fora. Falha = null (não segura).
export function donoRespondeuRecente(to, { minutos = 5, agora = Date.now(), dbPath = COLETOR, inbText = "" } = {}) {
  try {
    if (!to || to.endsWith("@g.us")) return null;
    if (comandoConducao(inbText) !== "pausar" && /(?<![\p{L}])[íiÍI]sis(?![\p{L}])/iu.test(String(inbText || "").replace(/\[Replying to[\s\S]*?\[\/Replying\]/g, ""))) return null;
    const dp = donoPresente(to, { minutos, agora, dbPath });
    if (!dp) return null;
    if (donoChamouIsis(to, { minutos, agora, dbPath })) return null;
    return { ts: dp.ts, haMin: Math.round((agora - dp.ts) / 60000) };
  } catch { return null; }
}

// 17/11/2026 (Valmont, caso da mãe e o remédio 00:01): "quando eu estou conversando, a Ísis só entra se a pessoa chamar a Ísis, se EU chamar ou se ela for citada".
// Devolve true se alguma fala do VALMONT (sem o prefixo da Ísis) nesta conversa, dentro da janela, chama a Ísis pelo nome.
export function donoChamouIsis(to, { minutos = 360, agora = Date.now(), dbPath = COLETOR } = {}) {
  try {
    if (!to || to.endsWith("@g.us")) return false;
    const db = new DatabaseSync(dbPath, { readOnly: true });
    try {
      const { jids } = conversa(db, to);
      const q = jids.map(() => "?").join(",");
      const rows = db.prepare(`select content from messages where chat_jid in (${q}) and direction='outbound' and ts_ms>? and ts_ms<=? and substr(coalesce(content,''),1,14) not like '%sis:%' and ${naoIsisSql()} order by ts_ms desc limit 1`)
        .all(...jids, agora - minutos * 60000, agora);
      // Uma chamada antiga não libera uma tomada de condução posterior; a própria pausa não é chamada.
      return !!rows.length && comandoConducao(rows[0].content) !== "pausar" && /(?<![\p{L}])[íiÍI]sis(?![\p{L}])/iu.test(String(rows[0].content || ""));
    } finally { try { db.close(); } catch {} }
  } catch { return false; }
}

// 08/12/2026 (Valmont): chamada EXPLICITA (@isis/#isis) na ultima fala do dono vence o silencio DONO5.
export function donoChamouIsisTag(to, { minutos = 360, agora = Date.now(), dbPath = COLETOR } = {}) {
  try {
    if (!to || to.endsWith("@g.us")) return false;
    const db = new DatabaseSync(dbPath, { readOnly: true });
    try {
      const { jids } = conversa(db, to);
      const q = jids.map(() => "?").join(",");
      const rows = db.prepare(`select content from messages where chat_jid in (${q}) and direction='outbound' and ts_ms>? and ts_ms<=? and substr(coalesce(content,''),1,14) not like '%sis:%' and ${naoIsisSql()} order by ts_ms desc limit 1`)
        .all(...jids, agora - minutos * 60000, agora);
      // Uma chamada antiga não libera uma tomada de condução posterior; a própria pausa não é chamada.
      return !!rows.length && comandoConducao(rows[0].content) !== "pausar" && /(?:^|[^\p{L}\p{N}])[@#][íiÍI]sis(?![\p{L}\p{N}])/iu.test(String(rows[0].content || ""));
    } finally { try { db.close(); } catch {} }
  } catch { return false; }
}


// 24/11/2026: pausa EXPLÍCITA pertence só a este chat e dura até chamada/retomada explícita.
// Fala humana comum continua nas janelas existentes. A consulta ocorre de novo antes de enviar.
// Ativação: não transforma pausas antigas já expiradas em bloqueio permanente.
export const PAUSA_EXPLICITA_DESDE = 1795493627000; // 2026-11-24T04:13:47Z
export function pausaExplicitaDono(to, { agora = Date.now(), dbPath = COLETOR, inbText = "", inbAt = 0, controleRecente = null, desdeMs = PAUSA_EXPLICITA_DESDE } = {}) {
  try {
    if (!to) return null;
    const db = new DatabaseSync(dbPath, { readOnly: true });
    try {
      const { jids } = conversa(db, to);
      const q = jids.map(() => "?").join(",");
      const rows = db.prepare(`select content, ts_ms, message_id from messages where chat_jid in (${q}) and direction='outbound' and ts_ms>=? and ts_ms<=? and substr(coalesce(content,''),1,14) not like '%sis:%' order by ts_ms desc`).all(...jids, desdeMs, agora);
      if (controleRecente && Number(controleRecente.ts_ms) >= desdeMs) rows.push(controleRecente);
      rows.sort((a, b) => Number(b.ts_ms) - Number(a.ts_ms));
      // Pausa explícita não expira em 48 h: IDs @conducao são lidos desde a ativação.
      const conduzidos = idsConducao({ desdeMs, limite: 0 });
      for (const r of rows) {
        if (String(r.message_id || "").startsWith("3EB0") && !conduzidos.has(String(r.message_id))) continue;
        const comando = comandoConducao(r.content);
        if (comando === "retomar") return null;
        if (comando === "pausar") {
          // Pedido atual explícito à Ísis permite só esta resposta, sem encerrar a pausa de modo global.
          if (Number(inbAt) > Number(r.ts_ms) && solicitacaoExplicitaIsis(inbText)) return null;
          return { ts: Number(r.ts_ms), motivo: "pausa_explicita_do_dono" };
        }
      }
      return null;
    } finally { try { db.close(); } catch {} }
  } catch {
    // Se o coletor ainda não persistiu ou não respondeu, uma pausa que acabou de chegar continua valendo.
    if (controleRecente && Number(controleRecente.ts_ms) >= desdeMs && comandoConducao(controleRecente.content) === "pausar"
        && !(Number(inbAt) > Number(controleRecente.ts_ms) && solicitacaoExplicitaIsis(inbText)))
      return { ts: Number(controleRecente.ts_ms), motivo: "pausa_explicita_do_dono" };
    return null;
  }
}

// 17/11/2026 (Valmont: "um documento, uma resposta, nada de responder duas vezes a mesma coisa"; caso William 07:31 e 08:24, 53 min de diferença):
// a Ísis já disse ESSENCIALMENTE o mesmo nesta conversa (direta ou grupo) nas últimas `horas` -> devolve {ts, cob} da fala anterior.
// Comparação por assunto (tokens sem saudação/cortesia), limiar alto para não segurar continuação legítima. Falha = null.
export function jaDisse(texto, to, { horas = 6, limiar = 0.7, agora = Date.now(), dbPath = COLETOR } = {}) {
  try {
    if (!to) return null;
    const db = new DatabaseSync(dbPath, { readOnly: true });
    try {
      const { jids } = conversa(db, to);
      const q = jids.map(() => "?").join(",");
      const rows = db.prepare(`select ts_ms ts, content texto from messages where chat_jid in (${q}) and direction='outbound' and ts_ms>? and ts_ms<=? and substr(coalesce(content,''),1,14) like '%sis:%' order by ts_ms desc limit 40`)
        .all(...jids, agora - horas * 3600000, agora - 30000);
      // raiz (5 letras) para pegar paráfrase ("validando"/"validar", "vencimento"/"vencendo"); números/valores têm de bater
      const raiz = (s) => new Set([...tokens(s)].map((w) => (/^\d/.test(w) ? w : w.slice(0, 5))));
      const nums = (s) => new Set((String(s || "").match(/\d[\d.,/]*\d|\d/g) || []).map((x) => x.replace(/[.,]/g, "")));
      // nova versão oferecida de propósito ("se preferir, uma versão mais visual", "reformulando") não é repetição
      if (/\b(vers[ãa]o|se preferir|outra forma|reformul|corrigindo|corre[çc][ãa]o|atualizando|atualiza[çc][ãa]o)\b/i.test(String(texto || ""))) return null;
      const a = raiz(texto), na = nums(texto);
      for (const r of rows) {
        const b = raiz(r.texto);
        if (a.size < 5 || b.size < 5) continue;
        let c = 0; for (const w of a) if (b.has(w)) c++;
        const cob = c / a.size, volta = c / b.size;
        const nb = nums(r.texto); const numsOk = [...na].every((x) => nb.has(x));
        if (cob >= limiar && volta >= limiar * 0.75 && numsOk) return { ts: Number(r.ts), cob };
      }
      return null;
    } finally { try { db.close(); } catch {} }
  } catch { return null; }
}


// 17/11/2026 (refino do item 1, caso Maíra 12/11: o Valmont e a Ísis falando com ela ao mesmo tempo): quem falou POR ÚLTIMO tem a vez.
// Devolve "isis" se a última saída nesta conversa (antes de `agora`) é da Ísis (prefixo ou id 3EB0 do servidor), "dono" se é do Valmont, "" se não há.
export function ultimaVez(to, { agora = Date.now(), dbPath = COLETOR } = {}) {
  try {
    if (!to) return "";
    const db = new DatabaseSync(dbPath, { readOnly: true });
    try {
      const { jids } = conversa(db, to);
      const q = jids.map(() => "?").join(",");
      const r = db.prepare(`select content, message_id from messages where chat_jid in (${q}) and direction='outbound' and ts_ms<=? order by ts_ms desc limit 1`).get(...jids, agora);
      if (!r) return "";
      return (/^[\s\u2800]*(?:🟣\s*)?\*{0,2}\s*[ÍI]sis(?:\s+(?:[Pp]rado|[Rr]odrigues))?\s*:/i.test(String(r.content || "")) || (String(r.message_id || "").startsWith("3EB0") && !idsConducao().has(String(r.message_id)))) ? "isis" : "dono";
    } finally { try { db.close(); } catch {} }
  } catch { return ""; }
}
