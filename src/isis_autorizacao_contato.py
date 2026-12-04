#!/usr/bin/env python3
"""Autorizacao pontual de contato (AUTH-CONTATO-V1).

Problema estrutural: o SYNC_REVIEW trata uma restricao de contato escrita em texto livre da tarefa
("nao contatar a escola nem a terapeuta") como bloqueio geral, e o R1 so prova conteudo/destino; nao
havia como o titular liberar UM envio exato apesar de uma restricao sobre OUTRAS partes.

Esta autorizacao NAO afrouxa regex, NAO apaga restricao e NAO reescreve a tarefa. E um registro
proprio, que so vale para:
  - uma tarefa e um destinatario canonico (identidade familiar verificada),
  - um conteudo exato (hash do texto integral + hash de cada balao),
  - a restricao exatamente como estava na emissao (hash das clausulas),
  - validade curta (<= 30 min e <= fim da sessao @conducao autenticada),
  - uso unico, consumido atomicamente e amarrado a uma tentativa R1 ja reservada para o mesmo conteudo.
Revogavel a qualquer momento (inclusive no meio do transporte). Qualquer duvida = falha fechada.
So supera clausulas "nao contatar <terceiro>" cujo alvo NAO inclui o destinatario. Pausa passiva,
proibicao global e proibicao do proprio destinatario continuam bloqueando.
"""
import argparse,hashlib,json,re,sqlite3,sys,time,uuid
from pathlib import Path
WS=Path('/root/.openclaw/workspace')
STORE=WS/'state/isis_autorizacao_contato/auth.sqlite3'
MAX_TTL=30*60
TRANSPORT_WINDOW=15*60

def _p(path):return Path(path) if path else STORE
def sha(x):return hashlib.sha256(str(x).encode('utf-8')).hexdigest()
def _db(path):
 path=_p(path);path.parent.mkdir(parents=True,exist_ok=True)
 c=sqlite3.connect(str(path),timeout=5,isolation_level=None)
 c.execute("pragma journal_mode=wal")
 c.execute("""create table if not exists contact_auth(
  id text primary key,task_id integer not null,dest text not null,full_hash text not null,hashes text not null,
  restriction_hash text not null,session text not null,issued_at real not null,expires_at real not null,
  status text not null check(status in ('ACTIVE','CONSUMED','REVOKED')),
  consumed_attempt text,consumed_at real,revoked_at real,revoke_reason text,issuer text not null,evidence text not null)""")
 c.execute("create unique index if not exists one_active on contact_auth(task_id,dest,full_hash) where status='ACTIVE'")
 c.execute("create unique index if not exists one_use on contact_auth(consumed_attempt) where consumed_attempt is not null")
 return c

def _parts(text):
 from isis_r1_conducao import parts_for
 return parts_for(text)
def _route(dest):
 import isis_r1_integridade_v1 as R
 return R.route_canonical(dest)
def _session():
 from isis_r1_conducao import session
 return session()

SEND_BAN=re.compile(r'(?:nao (?:enviar|mandar|fazer|realizar|efetuar)|sem|nao contatar)\b')
DERIVED='r1-conducao-derivada'
def _off():return (_p(None).parent/'DERIVACAO_DESLIGADA').exists()
def eligibility(task,names,kind,*,express=False):
 """(ok, reason, restriction_hash). 'nao contatar <terceiro>' cede a autorizacao exata. Pausas genericas de automacao
 (sem contato, nao enviar mensagens, acompanhamento passivo...) so cedem a uma ordem expressa R1 de conducao
 (express=True) e nunca quando nomeiam o proprio destinatario."""
 from isis_limites_contato import clausulas_de_bloqueio,_tokens
 dest=_tokens(names)
 if kind!='family_person' or not dest:return False,'recipient_identity_unverified',None
 cl=clausulas_de_bloqueio(task,names,verified_kind=kind)
 if not cl:return False,'no_restriction',None
 for c in cl:
  if c['kind']=='nao contatar' and c['alvo']:
   if _tokens([c['alvo']])&dest:return False,'restriction_targets_recipient',None
   continue
  if not express:return False,'restriction_not_overridable:'+str(c['kind']),None
  if SEND_BAN.match(c['kind']) and _tokens([c.get('trecho','')])&dest:return False,'restriction_targets_recipient',None
 return True,'ok',sha(json.dumps([[c['field'],c['kind'],c['alvo']] for c in cl],ensure_ascii=False,sort_keys=True))

def issue(task_id,dest,text,*,task,names,kind,issuer,evidence,ttl=MAX_TTL,path=None,now=None,session=None):
 """Emite UMA autorizacao para este conteudo exato. O chamador resolveu tarefa/nomes/identidade."""
 t=time.time() if now is None else now
 if not issuer or len(str(evidence or '').strip())<10:raise ValueError('AUTH: emissor e evidencia da ordem expressa sao obrigatorios')
 sess=session if session is not None else _session()
 parts=_parts(text);route=_route(dest)
 if not task or int(task.get('id') or 0)!=int(task_id):raise ValueError('AUTH: tarefa divergente')
 ok,why,rh=eligibility(task,names,kind)
 if not ok:raise ValueError('AUTH: '+why)
 from datetime import datetime
 exp=min(t+min(int(ttl),MAX_TTL),datetime.fromisoformat(sess['ate']).timestamp())
 if exp<=t:raise ValueError('AUTH: sessao expirada')
 aid=uuid.uuid4().hex
 with _db(path) as c:
  c.execute('begin immediate')
  try:
   c.execute("insert into contact_auth values(?,?,?,?,?,?,?,?,?,'ACTIVE',null,null,null,null,?,?)",(aid,int(task_id),route,sha(text),json.dumps([sha(p) for p in parts]),rh,json.dumps(sess,sort_keys=True),t,exp,str(issuer)[:80],str(evidence)[:500]))
  except sqlite3.IntegrityError:raise ValueError('AUTH: ja existe autorizacao ativa para este conteudo')
 return {'id':aid,'task_id':int(task_id),'dest':route,'expires_at':exp,'parts':len(parts)}

def find(task_id,dest,text,*,task,names,kind,path=None,now=None,session=None):
 """Nao consome. Devolve o id da autorizacao ACTIVE exata, ou None (falha fechada)."""
 try:
  from isis_identidade_destinatario import mesma_rota
  t=time.time() if now is None else now
  ok,_,rh=eligibility(task,names,kind)
  if not ok or not _p(path).is_file():return None
  sess=session if session is not None else _session();parts=_parts(text);route=_route(dest)
  with _db(path) as c:
   c.row_factory=sqlite3.Row
   r=c.execute("select * from contact_auth where task_id=? and dest=? and full_hash=? and status='ACTIVE'",(int(task_id),route,sha(text))).fetchone()
   if not r or not mesma_rota(r['dest'],route) or r['restriction_hash']!=rh or r['expires_at']<=t or r['revoked_at'] is not None or json.loads(r['session'])!=sess or json.loads(r['hashes'])!=[sha(p) for p in parts]:return None
   return r['id']
 except Exception:return None

def _attempt_ok(attempt,task_id,route,text,ledger):
 import isis_r1_integridade_v1 as R
 from isis_identidade_destinatario import mesma_rota
 if not re.fullmatch(r'[a-f0-9]{12}',str(attempt or '')) or not Path(ledger).is_file():return False
 parts=_parts(text)
 with sqlite3.connect(Path(ledger).as_uri()+'?mode=ro',uri=True,timeout=3) as c:
  row=c.execute('select task_id,dest,hashes,state from attempts where id=?',(attempt,)).fetchone()
  claimed=c.execute('select 1 from transport_claims where attempt_id=?',(attempt,)).fetchone()
 return bool(row and int(row[0] or 0)==int(task_id) and mesma_rota(row[1],route) and json.loads(row[2])==[R.sha(p) for p in parts] and row[3]=='PENDENTE_TRANSPORTE' and claimed)

def consume(auth_id,task_id,dest,text,attempt,*,path=None,now=None,ledger=None,session=None):
 """Uso unico: ACTIVE->CONSUMED atomico, amarrado a tentativa R1 reservada. True so se consumiu agora."""
 try:
  import isis_r1_integridade_v1 as R
  t=time.time() if now is None else now;route=_route(dest)
  if not _attempt_ok(attempt,task_id,route,text,ledger or R.LEDGER):return False
  sess=session if session is not None else _session()
  with _db(path) as c:
   c.row_factory=sqlite3.Row;c.execute('begin immediate')
   r=c.execute("select * from contact_auth where id=? and status='ACTIVE'",(auth_id,)).fetchone()
   if not r or int(r['task_id'])!=int(task_id) or r['dest']!=route or r['full_hash']!=sha(text) or r['expires_at']<=t or r['revoked_at'] is not None or json.loads(r['session'])!=sess:return False
   return c.execute("update contact_auth set status='CONSUMED',consumed_attempt=?,consumed_at=? where id=? and status='ACTIVE'",(attempt,t,auth_id)).rowcount==1
 except Exception:return False

def check_consumed(auth_id,attempt,task_id,dest,text,*,task,names,kind,path=None,now=None,session=None):
 """Revalidacao nao consumidora durante o transporte: so vale a autorizacao consumida PELA MESMA tentativa, sem revogacao."""
 try:
  t=time.time() if now is None else now
  if not auth_id or not attempt or not _p(path).is_file():return False
  sess=session if session is not None else _session();route=_route(dest)
  with _db(path) as c:
   c.row_factory=sqlite3.Row
   r=c.execute("select * from contact_auth where id=? and status='CONSUMED' and consumed_attempt=?",(auth_id,attempt)).fetchone()
   if r and r['issuer']==DERIVED and _off():return False
   ok,_,rh=eligibility(task,names,kind,express=bool(r and r['issuer']==DERIVED))
   if not ok:return False
   return bool(r and int(r['task_id'])==int(task_id) and r['dest']==route and r['full_hash']==sha(text) and r['restriction_hash']==rh and r['revoked_at'] is None and json.loads(r['session'])==sess and r['consumed_at']<=r['expires_at'] and 0<=t-r['consumed_at']<=TRANSPORT_WINDOW)
 except Exception:return False

def derivable(task,names,kind):
 """Barato e sem efeito: a restricao e elegivel para derivacao da ordem expressa R1?"""
 try:return (not _off()) and eligibility(task,names,kind,express=True)[0]
 except Exception:return False

def derive(task_id,dest,text,attempt,*,task,names,kind,path=None,now=None,ledger=None,session=None):
 """A ordem expressa R1 de conducao (tentativa ja reservada, manifesto autenticado, sessao ativa, hashes, tarefa e
 rota iguais) vira a autorizacao: registro CONSUMED amarrado a essa tentativa (uso unico garantido por indice unico)."""
 try:
  if _off():return None
  import isis_r1_integridade_v1 as R
  from isis_r1_conducao import check
  t=time.time() if now is None else now
  ok,_,rh=eligibility(task,names,kind,express=True)
  if not ok or not re.fullmatch(r'[a-f0-9]{12}',str(attempt or '')):return None
  route=_route(dest)
  parts=check(attempt,task_id,route,text,path=ledger or R.LEDGER)
  sess=session if session is not None else _session();aid=uuid.uuid4().hex
  with _db(path) as c:
   c.execute('begin immediate')
   c.execute("insert into contact_auth values(?,?,?,?,?,?,?,?,?,'CONSUMED',?,?,null,null,?,?)",(aid,int(task_id),route,sha(text),json.dumps([sha(p) for p in parts]),rh,json.dumps(sess,sort_keys=True),t,t+MAX_TTL,attempt,t,DERIVED,'ordem expressa R1 conducao, tentativa '+attempt))
  return aid
 except Exception:return None

def revoke(auth_id,reason,*,path=None,now=None):
 t=time.time() if now is None else now
 with _db(path) as c:
  c.execute('begin immediate')
  return c.execute("update contact_auth set revoked_at=?,revoke_reason=?,status=case when status='ACTIVE' then 'REVOKED' else status end where id=? and revoked_at is null",(t,str(reason)[:200],auth_id)).rowcount==1

def status(*,path=None,task_id=None):
 if not _p(path).is_file():return []
 with _db(path) as c:
  c.row_factory=sqlite3.Row
  q="select id,task_id,dest,status,issued_at,expires_at,consumed_attempt,consumed_at,revoked_at,revoke_reason,issuer from contact_auth"+(" where task_id=?" if task_id else "")+" order by issued_at desc limit 20"
  return [dict(r) for r in c.execute(q,(int(task_id),) if task_id else ())]

def main():
 p=argparse.ArgumentParser();s=p.add_subparsers(dest='cmd',required=True)
 e=s.add_parser('emitir');e.add_argument('--task',type=int,required=True);e.add_argument('--dest',required=True);e.add_argument('--texto-arquivo',required=True);e.add_argument('--evidencia',required=True);e.add_argument('--emissor',default='valmont-conducao-autenticada');e.add_argument('--ttl',type=int,default=MAX_TTL)
 r=s.add_parser('revogar');r.add_argument('id');r.add_argument('--motivo',required=True)
 st=s.add_parser('status');st.add_argument('--task',type=int)
 a=p.parse_args()
 try:
  if a.cmd=='emitir':
   import isis_sincronizacao_operacional as S
   text=Path(a.texto_arquivo).read_text(encoding='utf-8')
   if text.endswith('\n'):text=text[:-1]
   route=S.normalized_route(a.dest)
   with S.ro(S.TASKS) as c:
    t=S.task(c,a.task)
   if S.closed(t):raise ValueError('AUTH: tarefa encerrada ou inexistente')
   out=issue(a.task,route,text,task=t,names=S.nomes_da_rota(route),kind=S.verified_contact_kind(route),issuer=a.emissor,evidence=a.evidencia,ttl=a.ttl)
  elif a.cmd=='revogar':out={'revogada':revoke(a.id,a.motivo)}
  else:out=status(task_id=a.task)
 except Exception as ex:
  print(json.dumps({'ok':False,'erro':str(ex)[:300]},ensure_ascii=False));sys.exit(2)
 print(json.dumps({'ok':True,'resultado':out},ensure_ascii=False))
if __name__=='__main__':main()
