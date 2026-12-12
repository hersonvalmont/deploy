// Valida cada inputSchema do catalogo ao vivo contra o metaschema JSON Schema 2020-12 (dialeto que OpenAI/ChatGPT seguem)
// e aponta 'items' em forma de tupla (array), nao aceito no schema de funcoes da OpenAI. Somente leitura.
const M='/root/isis-mcp-bridge/node_modules/';
require(M+'dotenv').config({path:'/root/isis-mcp-bridge/.env',quiet:true});
const Ajv2020=require(M+'ajv/dist/2020').default;
const ajv=new Ajv2020({strict:false,validateSchema:false});
const meta=ajv.getSchema('https://json-schema.org/draft/2020-12/schema');
async function list(tok){
  const h={'Content-Type':'application/json','Accept':'application/json, text/event-stream','User-Agent':'r1-diag'};
  const U='http://127.0.0.1:3721/mcp/'+tok;
  let r=await fetch(U,{method:'POST',headers:h,body:JSON.stringify({jsonrpc:'2.0',id:1,method:'initialize',params:{protocolVersion:'2025-06-18',capabilities:{},clientInfo:{name:'openai-mcp',version:'diag'}}})});
  const sid=r.headers.get('mcp-session-id'); await r.text();
  await fetch(U,{method:'POST',headers:{...h,'mcp-session-id':sid},body:JSON.stringify({jsonrpc:'2.0',method:'notifications/initialized'})});
  r=await fetch(U,{method:'POST',headers:{...h,'mcp-session-id':sid},body:JSON.stringify({jsonrpc:'2.0',id:2,method:'tools/list'})});
  const t=await r.text(); const m=t.match(/data: (.*)/); const j=JSON.parse(m?m[1]:t);
  await fetch(U,{method:'DELETE',headers:{...h,'mcp-session-id':sid}});
  return j.result.tools;
}
function tuplas(s,p,out){ if(!s||typeof s!=='object')return; if(Array.isArray(s.items))out.push(p+'.items[tupla '+s.items.length+']'); if(s.properties)for(const[k,v]of Object.entries(s.properties))tuplas(v,p+'.'+k,out); if(s.items&&!Array.isArray(s.items))tuplas(s.items,p+'[]',out); for(const k of['anyOf','oneOf','allOf'])if(Array.isArray(s[k]))s[k].forEach((x,i)=>tuplas(x,p+'.'+k+i,out)); }
(async()=>{
  let falhas=0;
  for(const [nome,tok] of [['main',process.env.ISIS_MCP_TOKEN],['wa',process.env.ISIS_WA_MCP_TOKEN]]){
    const tools=await list(tok); let bad=[];
    for(const t of tools){ const s={...t.inputSchema}; delete s.$schema; const ok=meta(s); const tp=[]; tuplas(s,t.name,tp);
      if(!ok||tp.length) bad.push(t.name+' :: meta2020='+(ok?'ok':'FALHA '+JSON.stringify(meta.errors.slice(0,2).map(e=>e.instancePath+' '+e.message)))+' tuplas='+JSON.stringify(tp)); }
    falhas+=bad.length;
    console.log('==',nome,'ferramentas',tools.length,'nao conformes',bad.length); bad.forEach(b=>console.log('  '+b));
  }
  process.exitCode = falhas?1:0;
})();
