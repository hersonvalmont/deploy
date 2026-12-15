// 24/11/2026: comandos locais de condução; citar o nome da Ísis não desfaz uma pausa.
const semAcento = (s) => String(s || "").normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
const semCitacao = (s) => String(s || "").replace(/\[Replying to[\s\S]*?\[\/Replying\]/gi, "").trim();
const PAUSA = /\b(?:isis[\s,:]+deixa|deixa[\s,]+(?:cmg|comigo|que\s+eu)|pode[\s,]+deixar[\s,]+(?:comigo|cmg|que[\s,]+(?:eu[\s,]+)?resolvo)|deixa[\s,]+que[\s,]+(?:eu[\s,]+)?resolvo|isis[\s,:]+(?:fica\s+(?:em\s+silencio|quieta)|pausa|nao\s+respond[ae]))\b/;
const VERBO = "(?:responda|responde|responder|ajuda|ajude|ajudar|continua|continue|continuar|retoma|retome|retomar|assuma|assume|assumir|conduza|conduz|conduzir|cuida|cuide|cuidar)";
const RETOMADA = new RegExp("\\bisis[\\s,:!]+(?:(?:voce|pode|poderia|consegue|por favor|me|nos)\\s+){0,4}" + VERBO + "\\b");
const PEDIDO_FINAL = new RegExp("\\b(?:pode|consegue|poderia)\\s+(?:(?:me|nos)\\s+)?" + VERBO + "[^.!?\\n]{0,80}[,\\s]+isis\\s*[?!.]*$");
// 27/11/2026 (caso Equipe Tio Fred 19:49: "Isis, quantas inscrições..." ficou sem resposta sob pausa): faltavam as formas femininas e "quem"/"cadê".
const PERGUNTA = /\bisis[\s,:!]+(?:qual|quais|quando|quanto|quantos(?!\s+vezes)|quanta(?!\s+vezes)|quantas(?!\s+vezes)|quem(?!\s+(?:sabe|sou|diria))|cade|como|onde|o que|voce sabe|me diz|me diga|me fala)\b/;

export function comandoConducao(texto) {
  const t = semAcento(semCitacao(texto));
  if (PAUSA.test(t)) return "pausar";
  if (RETOMADA.test(t) || PEDIDO_FINAL.test(t) || PERGUNTA.test(t)) return "retomar";
  return "";
}

export function solicitacaoExplicitaIsis(texto) {
  return comandoConducao(texto) === "retomar";
}
