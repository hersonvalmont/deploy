// 24/11/2026: identidade da conversa vem só do envelope WhatsApp.
// Uma mensagem citada/encaminhada ou um sufixo de telefone não prova que dois chats são o mesmo.
export function variantesTelefone(valor) {
  const d = String(valor || "").split("@")[0].replace(/\D/g, "");
  if (!/^\d{10,15}$/.test(d)) return [];
  const out = new Set([d]);
  if (/^55\d{2}9\d{8}$/.test(d)) out.add(d.slice(0, 4) + d.slice(5));
  else if (/^55\d{2}[6-9]\d{7}$/.test(d)) out.add(d.slice(0, 4) + "9" + d.slice(4));
  return [...out];
}

export function jidsDaConversa(db, destino) {
  const original = String(destino || "").trim();
  if (!original) return [];
  if (/@(?:g\.us|broadcast|newsletter)$/.test(original)) return [original];
  const lid = /^\d+@lid$/.test(original) ? original : "";
  const fones = new Set(lid ? [] : variantesTelefone(original));
  const out = new Set(lid ? [lid] : [...fones].map((f) => f + "@s.whatsapp.net"));
  if (!out.size) return [original];
  const raw = "case when json_valid(raw_json) then raw_json else '{}' end";
  if (lid) {
    const rows = db.prepare("select distinct json_extract(" + raw + ",'$.key.remoteJidAlt') as alt from messages where chat_jid=? and json_extract(" + raw + ",'$.key.remoteJid')=chat_jid").all(lid);
    for (const r of rows) if (/^\d{10,15}@s\.whatsapp\.net$/.test(String(r.alt || "")))
      for (const f of variantesTelefone(r.alt)) fones.add(f);
  }
  if (fones.size) {
    const telefones = [...fones].map((f) => f + "@s.whatsapp.net");
    for (const j of telefones) out.add(j);
    const q = telefones.map(() => "?").join(",");
    // LIKE só reduz candidatos; a identidade continua exigindo os dois campos do envelope.
    const candidatos = telefones.map(() => "raw_json like ?").join(" or ");
    const rows = db.prepare("select distinct chat_jid from messages where chat_jid like '%@lid' and (" + candidatos + ") and json_extract(" + raw + ",'$.key.remoteJid')=chat_jid and json_extract(" + raw + ",'$.key.remoteJidAlt') in (" + q + ")").all(...telefones.map((f) => "%" + f + "%"), ...telefones);
    for (const r of rows) out.add(r.chat_jid);
  }
  return [...out];
}
