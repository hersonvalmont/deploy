// Reproduz os 6 testes de referência do documento PCR V1.0 contra a cópia EXATA de produção (função pura, sem I/O).
const ALVO = process.argv[2] === "lab" ? "../lab/indisponivel.mjs" : "../baseline/indisponivel.mjs";
const { decidir, querFalarComEle, classificarContato } = await import(ALVO);
const agora = Date.parse("2026-12-15T13:00:00Z");
const est = { active: true, expires_at: null, dm_enabled: true, groups: [], event_title: "Em compromisso", context_text: "" };
for (const t of ["Bom dia!", "Preciso falar com o Valmont", "Preciso falar pessoalmente com o Valmont", "Ísis, pede para o Valmont me ligar", "Não quero falar com IA, só com o Valmont", "Bom dia, meu amigo! O pedido chegou."]) {
  const r = decidir({ grupo: false, jid: "5500000000000@s.whatsapp.net", texto: t, est, avisados: {}, agora });
  console.log(JSON.stringify({ texto: t, detector: querFalarComEle(t, false), pcr: r.pcr || null, aplica: r.aplica, motivo: r.motivo, oferece_intermediacao: /Posso te ajudar/.test((r.bloco || "").split("Não use o modelo")[0]), promete_resposta: /ele te responde|ele responde\b/.test((r.bloco || "").split("Não use o modelo")[0]) }));
}
