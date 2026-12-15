import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { DatabaseSync } from "node:sqlite";
import { reader,retomada,generated } from "./atendimento-unificado.mjs";
import { querFalarComEle } from "./indisponivel.mjs";
let n=0;
function ok(v){assert.ok(v);n++}
const d=fs.mkdtempSync(path.join(os.tmpdir(),"isis-policy-test-")), f=path.join(d,"rule");
fs.writeFileSync(f,"versao-a");
const load=reader(f), before=fs.statSync(f);
ok(load()==="versao-a");
fs.writeFileSync(f,"versao-b");fs.utimesSync(f,before.atime,before.mtime);
ok(load()==="versao-b");
const g=reader(f,"fallback");ok(g()==="versao-b");
const t=Date.now();
const h=[{ts_ms:t-86400000,direction:"outbound",text:"Deu certo aí o meu cupom de 65 reais?"},{ts_ms:t-3600000,direction:"outbound",text:"Responda por favor"},{ts_ms:t-30000,direction:"inbound",text:"Boa tarde Valmont"},{ts_ms:t-20000,direction:"inbound",text:"Desculpe a demora"},{ts_ms:t-10000,direction:"inbound",text:"Estamos com a demanda muito grande de pedidos e mensagens"}];
ok(retomada(h,h.at(-1).text,t).includes("cupom"));
ok(retomada(h,"Desculpe, o cupom foi emitido",t)==="");
ok(retomada(h,"Preciso falar com o Valmont",t)==="");
ok(retomada(h,"Desculpe a demora",t+49*3600000)==="");
ok(!querFalarComEle("Boa tarde Valmont, desculpe a demora",false));
ok(querFalarComEle("Boa tarde Valmont",false));
ok(querFalarComEle("Preciso falar com você",false));
const s="Boa tarde! Tudo bem por aqui, e com vocês? Ainda não tenho uma previsão de pagamento.";
ok(generated(s)==="Boa tarde! Ainda não tenho uma previsão de pagamento.");
ok(generated(s,{exact:true})===s);
ok(generated(s,{media:true})===s);
ok(generated("Protocolo 384577, R$ 900,00, 10/09/2026")==="Protocolo 384577, R$ 900,00, 10/09/2026");
const db=new DatabaseSync("/root/.openclaw/workspace/state/isis_whatsapp_memory/whatsapp-memory.sqlite3",{readOnly:true});
try{
 const last=db.prepare("select ts_ms from messages where id=296983").get();
 const rows=db.prepare("select ts_ms,direction,coalesce(nullif(transcript,''),content,'') text from messages where chat_jid=? and ts_ms<? and ts_ms>? order by ts_ms desc,id desc limit 18").all("29412506517745@lid",last.ts_ms,last.ts_ms-48*3600000);
 const a=retomada(rows,"Boa tarde Valmont",last.ts_ms);
 ok(a.toLowerCase().includes("cupom"));console.log("REPLAY BRUNA: pedido original identificado, sem envio");
}finally{db.close()}
console.log(n+" verificações JS aprovadas");
