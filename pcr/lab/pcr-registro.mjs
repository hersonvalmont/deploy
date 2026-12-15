// PCR-V1.0 (15/12/2026, laboratório): registro privado e idempotente de pedidos EXPLÍCITOS de contato pessoal com o Valmont.
// Reaproveita a pasta de estado que já existe (state/isis_indisponivel/). Não envia nada, não cria tarefa, não grava memória governada, não cria timer.
// O fechamento das 21h (isis_fechamento_dia.py) só LÊ este arquivo. Guarda o mínimo: sem texto da mensagem, só conversa, tipo, horário e IDs.
// Estados: pendente -> resolvido | dispensado | expirado. "Resolvido" é calculado na leitura (resposta pessoal atribuída ao Valmont) e "expirado" pela idade;
// aqui só se grava pendente (registro) e dispensado (decisão expressa do titular).
import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";

export const VERSAO = 1;
export const EPISODIO_H = 24;          // novo pedido na mesma conversa dentro de 24 h = mesmo episódio
export const RETENCAO_D = 30;          // episódios encerrados/antigos saem do arquivo após 30 dias
export const MAX_EPISODIOS = 300;
const LOCK_VELHO_MS = 10000;

const vazio = () => ({ versao: VERSAO, episodios: [] });
const limpaIds = (xs) => [...new Set((xs || []).map((x) => String(x || "").trim()).filter((x) => /^[\w.+:@-]{3,80}$/.test(x)))];

function ler(arquivo) {
  try { const d = JSON.parse(fs.readFileSync(arquivo, "utf8")); if (d && d.versao === VERSAO && Array.isArray(d.episodios)) return d; return null; }   // formato estranho: NÃO sobrescreve
  catch (e) { return e?.code === "ENOENT" ? vazio() : null; }
}
function gravar(arquivo, d) {
  const tmp = `${arquivo}.${process.pid}.${crypto.randomBytes(4).toString("hex")}.tmp`;
  const fd = fs.openSync(tmp, "w", 0o600);
  try { fs.writeSync(fd, JSON.stringify(d)); fs.fsyncSync(fd); } finally { fs.closeSync(fd); }
  fs.renameSync(tmp, arquivo);
}
function comTrava(arquivo, fn) {
  const lock = `${arquivo}.lock`;
  let fd = null;
  for (let i = 0; i < 40 && fd === null; i++) {
    try { fd = fs.openSync(lock, "wx", 0o600); }
    catch (e) {
      if (e?.code !== "EEXIST") throw e;
      try { if (Date.now() - fs.statSync(lock).mtimeMs > LOCK_VELHO_MS) { fs.unlinkSync(lock); continue; } } catch {}
      const ate = Date.now() + 5; while (Date.now() < ate) {}           // espera curta (síncrona, máx. ~200 ms no total)
    }
  }
  if (fd === null) return { ok: false, motivo: "trava_ocupada" };
  try { return fn(); } finally { try { fs.closeSync(fd); } catch {} try { fs.unlinkSync(lock); } catch {} }
}

// conversa: chave canônica (sessionKey da conversa direta, ou "grupo|remetente"); jids: todos os aliases (telefone e LID) da MESMA conversa.
export function registrar({ arquivo, conversa, jids, grupo = false, remetente = "", msgId, tipo, nome = "", agora = Date.now() }) {
  try {
    if (!arquivo || !conversa || !msgId || !["explicito", "recusa"].includes(tipo)) return { ok: false, motivo: "dados_insuficientes" };
    const ids = limpaIds(jids);
    if (!ids.length) return { ok: false, motivo: "sem_identidade" };
    const rem = String(remetente || "");
    fs.mkdirSync(path.dirname(arquivo), { recursive: true });
    return comTrava(arquivo, () => {
      const d = ler(arquivo);
      if (!d) return { ok: false, motivo: "estado_ilegivel" };
      const mesma = (e) => (grupo ? e.grupo && e.remetente === rem && e.jids.some((j) => ids.includes(j)) : !e.grupo && (e.conversa === conversa || e.jids.some((j) => ids.includes(j))));
      const rep = d.episodios.find((e) => mesma(e) && e.msg_ids.includes(String(msgId)));
      if (rep) return { ok: true, id: rep.id, novo: false, motivo: "mensagem_ja_registrada" };
      const aberto = d.episodios.filter((e) => mesma(e) && e.estado === "pendente" && agora - e.ultimo_ts < EPISODIO_H * 3600e3).sort((a, b) => b.ultimo_ts - a.ultimo_ts)[0];
      if (aberto) {
        aberto.msg_ids = [...aberto.msg_ids, String(msgId)].slice(-20);
        aberto.jids = limpaIds([...aberto.jids, ...ids]);
        if (agora > aberto.ultimo_ts) aberto.ultimo_ts = agora;          // evento mais recente prevalece
        if (tipo === "recusa") aberto.tipo = "recusa";
        if (nome && !aberto.nome) aberto.nome = String(nome).slice(0, 40);
        gravar(arquivo, d);
        return { ok: true, id: aberto.id, novo: false, motivo: "mesmo_episodio" };
      }
      const id = "pcr-" + crypto.createHash("sha256").update(`${conversa}|${rem}|${msgId}`).digest("hex").slice(0, 12);
      d.episodios.push({ id, conversa: String(conversa), jids: ids, grupo: !!grupo, remetente: rem, nome: String(nome || "").slice(0, 40), tipo,
        primeiro_ts: agora, ultimo_ts: agora, msg_ids: [String(msgId)], estado: "pendente" });
      const corte = agora - RETENCAO_D * 86400e3;
      d.episodios = d.episodios.filter((e) => e.ultimo_ts >= corte).slice(-MAX_EPISODIOS);
      gravar(arquivo, d);
      return { ok: true, id, novo: true, motivo: "registrado" };
    });
  } catch (e) { return { ok: false, motivo: "falha_registro" }; }
}

// Decisão EXPRESSA do titular (não ligada a nenhum fluxo automático nesta versão).
export function dispensar({ arquivo, id, agora = Date.now() }) {
  try {
    return comTrava(arquivo, () => {
      const d = ler(arquivo);
      if (!d) return { ok: false, motivo: "estado_ilegivel" };
      const e = d.episodios.find((x) => x.id === id);
      if (!e) return { ok: false, motivo: "nao_encontrado" };
      if (e.estado !== "pendente") return { ok: true, id, motivo: "ja_" + e.estado };
      e.estado = "dispensado"; e.dispensado_ts = agora;
      gravar(arquivo, d);
      return { ok: true, id, motivo: "dispensado" };
    });
  } catch { return { ok: false, motivo: "falha_registro" }; }
}

export function ler_episodios(arquivo) { const d = ler(arquivo); return d ? d.episodios : null; }
