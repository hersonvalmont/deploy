import fs from "node:fs";
const file="/root/.openclaw/workspace/memory/rules/atendimento-unificado.md";
const fallback="WhatsApp: responda ao assunto atual, curto e natural, sem eco, sem inventar fatos, sem expor dados internos. Preserve autorização, privacidade, formato técnico e texto literal aprovado.";
export function reader(path=file,defaultText=fallback) {
  let sig="",text="";
  return ()=>{
    try{
      const s=fs.statSync(path);
      const k=[s.ino,s.ctimeMs,s.mtimeMs,s.size].join(":");
      if(k!==sig){text=fs.readFileSync(path,"utf8");sig=k;}
      return text||defaultText;
    }catch{return defaultText;}
  };
}
export const policy=reader();
export const stylePolicy=reader("/root/.openclaw/workspace/memory/rules/redacao-whatsapp.md");
const norm=t=>String(t||"").normalize("NFD").replace(/[\u0300-\u036f]/g,"").toLowerCase().replace(/\s+/g," ").trim();
const PREFIX=/^[\s\u2800]*(?:🟣\s*)?\*{0,2}\s*[íi]sis(?:\s+(?:[Pp]rado|[Rr]odrigues))?\s*:\s*\*{0,2}\s*/i;
const ASK=/\b(?:qual|quais|quanto|quando|conseguiu|consegue|deu certo|pode|poderia|ja (?:fez|emitiu|enviou|confirmou)|me (?:manda|envia|confirma)|gostaria|preciso)\b/;
const SUBJECT=/\b(?:cupom|pedido|orcamento|comprovante|boleto|pagamento|entrega|arquivo|servico|material|consulta|vaga|agendamento|protocolo|contrato|fatura|documento|produto)\b/;
const APOLOGY=/\b(?:desculp\w*|perdao|demora|correria|demanda muito grande|volume de pedidos|muitas mensagens|muitos pedidos)\b/;
const SUBSTANTIVE=/\b(?:emitid[oa]|gerad[oa]|enviad[oa]|confirmad[oa]|paguei|pagamos|entregu[ei]|ficou pronto|nao conseguimos|nao foi possivel|vou (?:gerar|emitir|enviar)|ja (?:enviei|gerei|emiti|confirmei)|codigo)\b/;
const WANTS_OWNER=/\b(?:preciso|queria|quero|posso|gostaria de|da pra|consegue)\s+falar\s+(?:com (?:voce|o valmont|o herson|ele)|contigo)\b|\b(?:voce|ele|o valmont) (?:esta|ta) (?:ai|livre|disponivel)\b/;
export function retomada(rows,current,now=Date.now()){
  const r=[...rows].sort((a,b)=>a.ts_ms-b.ts_ms);
  const burst=r.filter(x=>x.direction==="inbound"&&now-x.ts_ms>=0&&now-x.ts_ms<=5*60000);
  const text=norm([...burst.map(x=>x.text),current].join(" "));
  if(!APOLOGY.test(text)||WANTS_OWNER.test(text)||SUBSTANTIVE.test(text))return "";
  const first=burst[0]?.ts_ms||now;
  const ask=r.filter(x=>x.direction==="outbound"&&x.ts_ms<first&&now-x.ts_ms<=48*3600000).reverse().find(x=>{
    const t=norm(String(x.text||"").replace(PREFIX,""));
    return ASK.test(t)&&SUBJECT.test(t)&&t.length<350;
  });
  if(!ask)return "";
  if(r.some(x=>x.direction==="inbound"&&x.ts_ms>ask.ts_ms&&x.ts_ms<first&&SUBSTANTIVE.test(norm(x.text))))return "";
  return String(ask.text||"").replace(PREFIX,"").slice(0,350);
}
export function generated(text,{exact=false,media=false,balao=false}={}){
  let t=String(text||"");
  if(exact||media||balao||!t||t.length>1200||/https?:\/\/|www\.|@[\dA-Za-zÀ-ú]|\[\[|\]\]|[\x60]|\b(?:pix copia e cola|linha digitavel|linha digitável)\b|\b\d{10,}\b|^(\s*)(?:[-•*]\s|\d+[.)]\s|#{1,6}\s|\|)/im.test(t))return t;
  const m=t.match(/^((?:oi|olá|ola|bom dia|boa tarde|boa noite)(?:,\s*[^.!?\n]{1,45})?[!.]\s+)(?:tudo bem(?: por aqui| sim)?[,]?\s+e\s+(?:com\s+)?(?:voc[eê]s?|vc|por a[ií])\??[.!]?\s+)(\S.*)$/is);
  if(m&&m[2].split(/\s+/).length>=5&&!/^(?:imagina|tudo bem|obrigad[ao]$)/i.test(m[2]))t=m[1]+m[2];
  t=t.replace(/^No momento, ainda (?=não tenho\b)/i,"Ainda ");
  t=t.replace(/\bAinda não houve confirmação do pagamento, então não tenho o comprovante para enviar\./i,"Ainda não tenho confirmação do pagamento nem o comprovante.");
  return t;
}

export function naturalStyle(text,{exact=false,media=false,balao=false}={}){
  const t=generated(text,{exact,media,balao});
  if(exact||media||balao||/https?:\/\/|www\.|@[\dA-Za-zÀ-ú]|\[\[|\]\]|[\x60]|\b(?:pix copia e cola|linha digitavel|linha digitável)\b|\b\d{10,}\b|^(\s*)(?:[-•*]\s|\d+[.)]\s|#{1,6}\s|\|)/im.test(t))return t;
  return t;
}
