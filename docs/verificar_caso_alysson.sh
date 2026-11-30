#!/usr/bin/env bash
# Verificacao independente, SOMENTE LEITURA, do caso Alysson (30/11/2026).
# Rodar na VPS (ex.: via vps_executar_comando). Nao grava arquivos (PYTHONDONTWRITEBYTECODE, sqlite mode=ro).
export PYTHONDONTWRITEBYTECODE=1
W=/root/.openclaw/workspace; B=/root/.openclaw/_backups_seguros/humanizacao57-fornecedor-curto
echo "=== 1. SHA-256 (comparar com a secao 16 do relatorio) ==="
sha256sum $W/AGENTS.md $B/AGENTS.md $B/whatsapp-comportamento.md $W/memory/rules/whatsapp-comportamento.md $W/tools/isis_lookup.py /root/.openclaw/extensions/isis-search-before-ask/index.js $W/memory/context/condominio-amarilis-perfil-e-dinamica.md $W/memory/context/comercial-historico.md $W/state/isis_livro_casa/amarilis_documentos/99_a_conseguir/LEIA.md
echo "=== 2. Mensagens do chat do caso (banco WhatsApp, somente leitura) ==="
python3 -B - <<'PY'
import sqlite3,time
c=sqlite3.connect('file:/root/.openclaw/workspace/state/isis_whatsapp_memory/whatsapp-memory.sqlite3?mode=ro',uri=True)
for i,ts,d,t in c.execute("select id,ts_ms,direction,substr(replace(content,char(10),' '),1,100) from messages where chat_jid like '218381991030834%' order by ts_ms"):
    print(i,time.strftime('%H:%M:%SZ',time.gmtime(ts/1000)),d,t)
PY
echo "=== 3. Sessao do agente: modelo, chamadas de ferramenta e respostas ==="
python3 -B - <<'PY'
import sqlite3,json,subprocess
c=sqlite3.connect('file:/root/.openclaw/agents/whatsapp/agent/openclaw-agent.sqlite?mode=ro',uri=True)
sid='662dcc8a-94f3-4ac0-98bd-324de6c6209d'
e=json.loads(c.execute("select entry_json from session_nodes where session_key='agent:whatsapp:whatsapp:direct:+553184089039'").fetchone()[0])
print({k:e.get(k) for k in ('modelProvider','model','status','contextTokens')})
for seq,ej,ez in c.execute("select seq,event_json,event_zstd from transcript_events where session_id=? order by seq",(sid,)):
    raw=ej or subprocess.run(['zstd','-dc'],input=ez,capture_output=True).stdout.decode()
    d=json.loads(raw); m=d.get('message') or {}; det=m.get('details') or {}
    if m.get('role')=='assistant':
        for p in m.get('content') or []:
            if p.get('type')=='toolCall': print(seq,'CALL',p.get('name'),json.dumps(p.get('arguments'),ensure_ascii=False)[:150])
            if p.get('type')=='text': print(seq,'TEXT',p['text'][:150].replace('\n',' / '))
    elif det.get('toolName'): print(seq,'NESTED',det['toolName'],json.dumps(det.get('input'),ensure_ascii=False)[:230])
    elif m.get('role')=='user': print(seq,'USER',str(m.get('content'))[:80].replace('\n',' / '))
PY
echo "=== 4. Replica do lookup (memoria, em RAM): grafia Amarillis x Amarilis ==="
cd $W/tools && python3 -B - <<'PY'
import ast,re,sqlite3
src=open('isis_lookup.py',encoding='utf-8').read()
keep=[n for n in ast.parse(src).body if isinstance(n,(ast.Import,ast.ImportFrom,ast.FunctionDef,ast.ClassDef,ast.Assign,ast.AnnAssign))]
ns={'__name__':'ro'}; exec(compile(ast.Module(body=keep,type_ignores=[]),'f','exec'),ns)
C=[]
for p in ns['MEM_PATHS']:
    fs=[p] if p.is_file() else [f for f in p.rglob('*.md') if '.bak' not in f.name and 'notion_cache' not in str(f)] if p.is_dir() else []
    for f in fs:
        try: t=f.read_text(encoding='utf-8',errors='ignore')
        except Exception: continue
        C+=[(f.name,ch) for ch in ns['chunks'](t)]
for ent in ('Residencial Amarillis','Residencial Amarilis'):
    m=ns['Matcher']('mudança condomínio orientações procedimento',ent)
    c=sqlite3.connect(f"file:{ns['WA_DB']}?mode=ro",uri=True); fr={}
    for t in m.q_terms: fr[ns['radical'](t)]=c.execute("select count(*) from messages_fts where messages_fts match ?",(ns['radical'](t)+'*',)).fetchone()[0]
    m.definir_nucleo(fr)
    print(ent,'-> trechos:',sum(1 for _,ch in C if m.relevant(ch)),'| nucleo:',m.nucleo)
PY
echo "=== 5. Replica da guarda de dependencia (plugin), em RAM ==="
node -e '
const L=require("fs").readFileSync("/root/.openclaw/extensions/isis-search-before-ask/index.js","utf8").split("\n");
const norm=s=>String(s||"").normalize("NFD").replace(/[̀-ͯ]/g,"").toLowerCase();
for(const n of [88,91,92]) eval(L[n-1].replace("const ","var "));
const g=p=>{const wf=norm(p.waiting_for),na=norm(p.next_action);const tag=norm(p.contact_tag).split(/[\s\/;,]+/).find(x=>x.length>=3)||"";return !!(RETURN_WAIT.test(wf)||RETURN_ASK.test(na)||(tag&&(wf.includes(tag)||na.includes(tag))&&INFO_WORDS.test(wf+" "+na)))};
console.log("tarefa #2292 dispara guarda?",g({contact_tag:"Alysson • Casa 3",waiting_for:"Alysson",next_action:"Perguntar ao Alysson qual dia da primeira semana de janeiro está previsto para a mudança. Depois, confirmar as regras com a administração do Residencial Amarillis."}));
console.log("controle estilo #2266 dispara?",g({contact_tag:"Maira",waiting_for:"Maíra indicar de quem solicitar o acesso",next_action:"Perguntar à Maíra de quem solicitar o acesso"}));'
echo "=== 6. Auditoria do plugin no horario do caso ==="
grep -n '2026-11-30T19:5[4-9]\|2026-11-30T20:4[3-5]' $W/state/isis_lookup/audit.jsonl | cut -c1-260
echo "(fim) - tarefa: read_task(2292); conversa: ler_conversa('218381991030834@lid')"
# Esperado: secao 4 = 0 (Amarillis) e 6 (Amarilis); secao 5 = false e true; secao 6 = 1 linha 'lookup' found:false.
