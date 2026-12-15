// 23/11/2026 (Valmont, caso William/Anzac: "Bom dia meu amigo, tudo bem?" e a Ísis respondeu só "Tudo bem por aqui, e com você?"): com a Delegação ATIVA, quando a pessoa quer falar
// com ELE (vocativo de proximidade, o nome dele, pedido de conversa; em conversa direta também o cumprimento simples), a Ísis cumprimenta pelo nome, diz que ele está em compromisso
// (motivo GENÉRICO), que ela está cuidando de tudo, e pergunta se pode ajudar. Não se apresenta a quem já conhece (só no 1º contato). Uma vez a cada 6 h por conversa.
// Em GRUPO nunca diz até que horas nem usa "fora/ausente/viajando" (regra AUSG1 de segurança da casa continua valendo para essas palavras).
export const JANELA_H = 6;
// O \b do JavaScript não reconhece letra acentuada ("você", "olá", "irmão", "aí" no fim da palavra falhavam): tudo é comparado SEM acento.
const sem = (t) => String(t || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
const VOCATIVO = /\b(meu amigo|meu irmao|meu mano|mano|irmao|brother|querido|chefe|patrao|valmont|herson)\b/;
const SAUDACAO = /\b(bom dia|boa tarde|boa noite|ola|oi|e ai|opa|fala|salve|tudo bem|tudo bom|como vai|esta ai|ta ai|tem um minuto|pode falar|consegue falar|posso falar)\b/;
const QUER_FALAR = /\b(preciso|queria|quero|posso|gostaria de|da pra|consegue) falar (com (voce|o valmont|o herson|ele)|contigo)\b|\bvoce (esta|ta) (ai|livre|disponivel)\b/;
const SO_CUMPRIMENTO = /^\W*(bom dia|boa tarde|boa noite|ola|oi|opa|e ai|fala|salve)\W*(tudo (bem|bom|certo)\W*)?\W*$/;
const DIRIGIDA_A_ISIS = /\bisis\b|@\d{6,}/;

export function querFalarComEle(texto, grupo) {
  const t = sem(texto).replace(/\s+/g, " ").trim();
  if (!t || t.length > 220 || DIRIGIDA_A_ISIS.test(t)) return false;
  if (QUER_FALAR.test(t)) return true;
  if (VOCATIVO.test(t) && SAUDACAO.test(t)) {
    // A greeting + substantive content is not a generic request to speak to the owner.
    const resto=t.replace(/\b(?:meu amigo|meu irmao|meu mano|mano|irmao|brother|querido|chefe|patrao|valmont|herson|bom dia|boa tarde|boa noite|ola|oi|e ai|opa|fala|salve|tudo bem|tudo bom|como vai|tudo certo)\b/g," ").replace(/[\s.,!?]+/g,"");
    return !resto;
  }
  if (!grupo && t.length <= 45 && SO_CUMPRIMENTO.test(t)) return true;      // DM: "Bom dia!" sozinho é conversa com ele
  return false;
}

// motivo GENÉRICO a partir do evento/contexto da delegação: nunca local, nunca detalhe de saúde ou família
export function motivoGenerico(titulo, contexto) {
  const t = `${titulo || ""} ${contexto || ""}`.toLowerCase();
  if (/dirigindo|deslocamento|viagem|na estrada|de moto|voo|aeroporto/.test(t)) return { frase: "em deslocamento", reuniao: false };
  if (/reuni[ãa]o|encontro|check-in|workshop|apresenta[çc][ãa]o|aula/.test(t)) return { frase: "em reunião", reuniao: true };
  return { frase: "em compromisso", reuniao: false };
}

function horaBR(iso) {
  try { return new Date(iso).toLocaleTimeString("pt-BR", { timeZone: "America/Sao_Paulo", hour: "2-digit", minute: "2-digit", hour12: false }); } catch { return ""; }
}

// est = estado da delegação; avisados = {jid: ts_ms}; retorna {aplica, motivo, bloco}
export function decidir({ grupo, jid, texto, est, avisados, agora }) {
  const no = (motivo) => ({ aplica: false, motivo });
  agora = agora || Date.now();
  if (!est || est.active !== true) return no("delegacao_inativa");
  if (est.expires_at && Date.parse(est.expires_at) < agora) return no("delegacao_expirada");
  if (grupo) { if (!Array.isArray(est.groups) || !est.groups.map(String).includes(String(jid))) return no("grupo_fora_da_delegacao"); }
  else if (est.dm_enabled === false) return no("dm_desligado");
  if (!querFalarComEle(texto, grupo)) return no("nao_quer_falar_com_ele");
  const ult = Number((avisados || {})[jid] || 0);
  if (ult && agora - ult < JANELA_H * 3600000) return no("ja_explicou_ha_menos_de_6h");
  const m = motivoGenerico(est.event_title, est.event_title ? "" : est.context_text);   // o campo `context` é o modelo de instruções do sistema (cita "reunião" como exemplo do que NÃO inventar): nunca entra na classificação
  let ate = "";
  if (!grupo && m.reuniao && est.expires_at) {
    const falta = Date.parse(est.expires_at) - agora;
    if (falta > 0 && falta < 14 * 3600000) { const h = horaBR(est.expires_at); if (h) ate = ` até as ${h}`; }
  }
  const modelo = ate
    ? `Bom dia, Carlos! Ele está ${m.frase}${ate}. Me diz o que você precisa que eu já adianto, ou te aviso quando ele sair.`
    : `Bom dia, William! Ele está ${m.frase} agora, e eu estou cuidando de tudo por aqui. Posso te ajudar com alguma coisa? Se for algo que só ele resolve, me conta que eu deixo registrado e ele te responde.`;
  const bloco = `<valmont-indisponivel>
A Delegação está ativa: o Valmont está ${m.frase}${ate}, e esta pessoa quer falar com ELE ("${String(texto).replace(/\s+/g, " ").slice(0, 120)}").
Responda em UMA mensagem curta: cumprimente pelo nome, diga que ele está ${m.frase}${ate ? ate : " agora"}, que você está cuidando de tudo por aqui, e pergunte se pode ajudar com alguma coisa; se for algo que só ele resolve, diga que deixa registrado e ele responde${ate ? "" : "."}
Modelo de tom (adapte ao horário e ao nome): "${modelo}"
Regras: só se apresente ("Aqui é a Ísis, assessora do Valmont") se for o PRIMEIRO contato da Ísis com essa pessoa; quem já conhece a Ísis não recebe apresentação. Use SÓ o motivo acima: nunca local, detalhe, saúde ou família. Não prometa horário de retorno${ate ? " além do informado" : ""}. UMA pergunta só. ${grupo ? "Em grupo, não diga até que horas nem use as palavras fora, ausente ou viajando. " : ""}Se a pessoa já trouxe o assunto, não use este modelo: trate o assunto normalmente.
</valmont-indisponivel>`;
  return { aplica: true, motivo: "ok", frase: m.frase, ate, bloco };
}
