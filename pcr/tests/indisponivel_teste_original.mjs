// Teste do aviso de indisponibilidade do Valmont (23/11/2026). Função pura: nada é lido nem enviado. Rodar: node indisponivel_teste.mjs
import { decidir, querFalarComEle, motivoGenerico } from "../lab/indisponivel.mjs";
let falhas = 0;
const ok = (n, c) => { console.log(c ? "OK   " : "FALHA", n); if (!c) falhas++; };
const agora = Date.parse("2026-11-23T13:35:00Z");               // 10:35 em Brasília
const GRUPO = "120363400166624965@g.us";
const est = (extra = {}) => ({ active: true, expires_at: null, dm_enabled: true, groups: [GRUPO], event_title: "Em compromisso pessoal", context_text: "", ...extra });

const a = decidir({ grupo: true, jid: GRUPO, texto: "Bom dia meu amigo, tudo bem?", est: est(), avisados: {}, agora });
ok("William no grupo: aplica, motivo genérico, sem horário", a.aplica && a.frase === "em compromisso" && a.ate === "");
ok("grupo: o bloco proíbe horário e as palavras fora/ausente/viajando e não vaza o título", /não diga até que horas/.test(a.bloco) && !/pessoal/i.test(a.bloco.split("Regras:")[0].replace("em compromisso", "")) );
ok("o bloco manda não se apresentar a quem já conhece", /PRIMEIRO contato/.test(a.bloco) && /quem já conhece a Ísis não recebe apresentação/.test(a.bloco));
ok("o modelo é o aprovado pelo Valmont", a.bloco.includes("Ele está em compromisso agora, e eu estou cuidando de tudo por aqui. Posso te ajudar com alguma coisa? Se for algo que só ele resolve, me conta que eu deixo registrado e ele te responde."));

const reuniao = est({ event_title: "Reunião com a Maíra", expires_at: "2026-11-23T14:30:00Z" });   // termina 11:30 em Brasília
const b = decidir({ grupo: false, jid: "553491852741@s.whatsapp.net", texto: "Bom dia!", est: reuniao, avisados: {}, agora });
ok("DM com cumprimento simples e reunião: aplica com horário de término", b.aplica && b.frase === "em reunião" && b.ate === " até as 11:30");
const g2 = decidir({ grupo: true, jid: GRUPO, texto: "Valmont, bom dia", est: reuniao, avisados: {}, agora });
ok("em grupo nunca vai o horário de término", g2.aplica && g2.ate === "" && !/até as/.test(g2.bloco.split("Modelo")[0]));

ok("DM: 'Bom dia meu amigo, tudo bem?' aplica", decidir({ grupo: false, jid: "x", texto: "Bom dia meu amigo, tudo bem?", est: est(), avisados: {}, agora }).aplica);
ok("grupo: 'Bom dia' sozinho (para todos) não aplica", !decidir({ grupo: true, jid: GRUPO, texto: "Bom dia!", est: est(), avisados: {}, agora }).aplica);
ok("mensagem para a Ísis não aplica", !querFalarComEle("Ísis, bom dia, me manda o resumo?", false));
ok("pessoa que já traz o assunto não aplica", !querFalarComEle("Bom dia, preciso do boleto de novembro da Olist, vence dia 25 e não achei no e-mail da empresa, pode ver?", false));
ok("'preciso falar com você' aplica", querFalarComEle("Preciso falar com você", true));

ok("delegação inativa não aplica", !decidir({ grupo: false, jid: "x", texto: "Bom dia!", est: est({ active: false }), avisados: {}, agora }).aplica);
ok("delegação expirada não aplica", !decidir({ grupo: false, jid: "x", texto: "Bom dia!", est: est({ expires_at: "2026-11-23T10:00:00Z" }), avisados: {}, agora }).aplica);
ok("grupo fora da delegação não aplica", !decidir({ grupo: true, jid: "outro@g.us", texto: "Bom dia meu amigo", est: est(), avisados: {}, agora }).aplica);
ok("DM desligado na delegação não aplica", !decidir({ grupo: false, jid: "x", texto: "Bom dia!", est: est({ dm_enabled: false }), avisados: {}, agora }).aplica);

ok("já explicou há menos de 6 h não repete", !decidir({ grupo: false, jid: "x", texto: "Bom dia!", est: est(), avisados: { x: agora - 3 * 3600000 }, agora }).aplica);
ok("depois de 6 h explica de novo", decidir({ grupo: false, jid: "x", texto: "Bom dia!", est: est(), avisados: { x: agora - 7 * 3600000 }, agora }).aplica);

ok("motivo: consulta médica vira 'em compromisso', sem detalhe de saúde", motivoGenerico("Consulta com Dr. Fulano na clínica", "exame").frase === "em compromisso");
ok("motivo: dirigindo vira 'em deslocamento'", motivoGenerico("", "Estou dirigindo por 7 horas").frase === "em deslocamento");
const sa = decidir({ grupo: false, jid: "x", texto: "Bom dia!", est: est({ event_title: "Consulta com Dr. Fulano na clínica Sempre" }), avisados: {}, agora });
ok("o bloco nunca repete o título do evento nem o local", !/Fulano|Sempre|cl[ií]nica/i.test(sa.bloco));
for (const [t, esperado] of [["Olá", true], ["Bom dia, meu irmão!", true], ["Você está aí?", true], ["Oi, patrão, tudo bem?", true], ["Bom dia, Isis!", false], ["Fala Valmont", true]])
  ok(`acentos: ${JSON.stringify(t)} (DM) = ${esperado}`, querFalarComEle(t, false) === esperado);
const real = est({ event_title: "Em compromisso pessoal", context: "Situação do Valmont: Em compromisso pessoal. Ao explicar a ausência, informe apenas essa situação. Não diga onde ele está, nem o motivo, e não invente reunião, local, saúde ou detalhe algum." });
const rr = decidir({ grupo: true, jid: GRUPO, texto: "Bom dia meu amigo, tudo bem?", est: real, avisados: {}, agora });
ok("estado REAL (contexto do sistema cita 'reunião'): continua 'em compromisso'", rr.aplica && rr.frase === "em compromisso" && !/em reunião/.test(rr.bloco));
const livre = decidir({ grupo: false, jid: "x", texto: "Bom dia!", est: est({ event_title: "", context_text: "Estou dirigindo por 7 horas" }), avisados: {}, agora });
ok("sem título, o texto livre do Valmont classifica", livre.aplica && livre.frase === "em deslocamento");
console.log("falhas:", falhas); process.exit(falhas ? 1 : 0);
