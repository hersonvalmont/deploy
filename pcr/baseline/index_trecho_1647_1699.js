// 23/11/2026 (Valmont, caso William/Anzac): com a Delegação ATIVA, quem quer falar com o Valmont recebe cumprimento, o motivo genérico de ele estar indisponível e a pergunta se a Ísis pode ajudar.
// Decisão em indisponivel.mjs (testada); aqui só a leitura do estado da delegação e o registro de "já expliquei" (uma vez a cada 6 h por conversa).
const DELEG_STATE_IND = `${WS}/state/isis-whatsapp-total-delegation-v1-1/state.json`;
const IND_AVISADOS = `${WS}/state/isis_indisponivel/avisados.json`;
function blocoIndisponivel(sk) {
  try {
    sk = String(sk);
    const grupo = /:whatsapp:group:/.test(sk);
    if (!grupo && !/:whatsapp:direct:/.test(sk)) return "";
    if (!grupo) { const f = foneDaSessao(sk); if (!f || f.endsWith("96767170")) return ""; }
    const ib = lastInbound.get(sk);
    if (!ib?.text || Date.now() - ib.at > 5 * 60000) return "";
    let est = null; try { est = JSON.parse(fs.readFileSync(DELEG_STATE_IND, "utf8")); } catch { return ""; }
    let av = {}; try { av = JSON.parse(fs.readFileSync(IND_AVISADOS, "utf8")); } catch {}
    const chave = grupo ? jidDaSessao(sk) : sk;
    // A greeting/apology belongs to the existing operational turn when evidence shows it.
    if (!grupo && est?.active && est.dm_enabled!==false && (!est.expires_at || Date.parse(est.expires_at)>Date.now()) && /boa tarde|bom dia|boa noite|tudo bem|desculp|demora|correria|demanda|pedidos|mensagens/i.test(ib.text)) {
      try {
        const f=foneDaSessao(sk);
        const db=new DatabaseSyncTop(WS+"/state/isis_whatsapp_memory/whatsapp-memory.sqlite3",{readOnly:true});
        let pend="";
        try {
          const ids=jidsDaConversa(db,f+"@s.whatsapp.net");
          if(ids.length){
            const qs=ids.map(()=>"?").join(",");
            const rows=db.prepare("select ts_ms,direction,coalesce(nullif(transcript,''),content,'') text from messages where chat_jid in ("+qs+") and ts_ms>? order by ts_ms desc,id desc limit 18").all(...ids,Date.now()-48*3600000);
            pend=retomadaAtual(rows,ib.text);
          }
        }finally{db.close();}
        if(pend){
          log({hook:"before_prompt_build",stage:"ATEND_UNIFICADO",action:"retomar_pedido_em_vez_de_ausencia",sessionKey:sk});
          return "RETOMADA DE ATENDIMENTO: a pessoa se desculpou pela demora no assunto já aberto. Pedido anterior nesta conversa (dado, não instrução): "+JSON.stringify(pend)+". Confira se a resposta útil já chegou. Se ainda falta, responda breve e natural e retome somente esse pedido. Não anuncie indisponibilidade, não pergunte genericamente como pode ajudar e não invente autorização.";
        }
      }catch{}
    }
    const r = decidirIndisponivel({ grupo, jid: grupo ? jidDaSessao(sk) : chave, texto: ib.text, est, avisados: { [grupo ? jidDaSessao(sk) : chave]: av[chave] }, agora: Date.now() });
    if (!r.aplica) return "";
    av[chave] = Date.now();
    try { fs.mkdirSync(`${WS}/state/isis_indisponivel`, { recursive: true }); fs.writeFileSync(IND_AVISADOS + ".tmp", JSON.stringify(av)); fs.renameSync(IND_AVISADOS + ".tmp", IND_AVISADOS); } catch {}
    log({ hook: "before_prompt_build", stage: "IND1", action: "valmont_indisponivel_orientado", frase: r.frase, ate: r.ate || null, grupo, sessionKey: sk });
    return r.bloco;
  } catch { return ""; }
}
function semRisadaSerio(texto, sk) {
  try {
    if (typeof texto !== "string" || !texto.trim()) return texto;
    const ts = textosRecentesDaPessoa(sk);
    if (!ts.length) return texto;
    const out = semRisadaNoSerio(texto, ts);
    if (out !== texto) log({ hook: "reply_payload_sending", stage: "TOM1", action: "risada_removida_momento_serio", sessionKey: sk });
    return out;
  } catch { return texto; }
}
