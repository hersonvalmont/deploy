#!/usr/bin/env python3
"""AUTH-CONTATO-V2: a ordem expressa R1 de conducao (autenticada, amarrada a tarefa/destino/conteudo, uso unico)
passa a ser, ela mesma, a autorizacao. Uso: aplicar_auth_contato_v2.py <dir>  (aplica nos arquivos que existirem no dir).
Cada troca exige exatamente 1 ocorrencia; idempotente."""
import sys
from pathlib import Path
d=Path(sys.argv[1])
def sub(path,old,new,marker):
    p=d/path
    if not p.exists():print('ausente (ignorado):',path);return
    s=p.read_text(encoding='utf-8')
    if marker in s:print('ja aplicado:',path,marker[:30]);return
    if s.count(old)!=1:raise SystemExit(f'ABORTA {path}: trecho antigo ocorre {s.count(old)}x')
    p.write_text(s.replace(old,new),encoding='utf-8');print('ok:',path)

# limites: o trecho da clausula (ate a pontuacao) permite saber se a pausa nomeia o destinatario
sub('isis_limites_contato.py','''            out.append({"field":field,"kind":m.group(0),"alvo":alvo})
''','''            tr=re.match(r"[^,;.!]{0,80}",text[m.end():]).group(0).strip()
            out.append({"field":field,"kind":m.group(0),"alvo":alvo,"trecho":tr})
''','"trecho":tr')

A='isis_autorizacao_contato.py'
sub(A,'''def eligibility(task,names,kind):
 """(ok, reason, restriction_hash). Only 'nao contatar <terceiro>' clauses whose target excludes the recipient."""
 from isis_limites_contato import clausulas_de_bloqueio,_tokens
 dest=_tokens(names)
 if kind!='family_person' or not dest:return False,'recipient_identity_unverified',None
 cl=clausulas_de_bloqueio(task,names,verified_kind=kind)
 if not cl:return False,'no_restriction',None
 for c in cl:
  if c['kind']!='nao contatar' or not c['alvo']:return False,'restriction_not_overridable:'+str(c['kind']),None
  if _tokens([c['alvo']])&dest:return False,'restriction_targets_recipient',None
''','''SEND_BAN=re.compile(r'(?:nao (?:enviar|mandar|fazer|realizar|efetuar)|sem|nao contatar)\\b')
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
''','def _off()')
sub(A,'''  ok,_,rh=eligibility(task,names,kind)
  if not ok or not auth_id or not attempt or not _p(path).is_file():return False
  sess=session if session is not None else _session();route=_route(dest)
  with _db(path) as c:
   c.row_factory=sqlite3.Row
   r=c.execute("select * from contact_auth where id=? and status='CONSUMED' and consumed_attempt=?",(auth_id,attempt)).fetchone()
''','''  if not auth_id or not attempt or not _p(path).is_file():return False
  sess=session if session is not None else _session();route=_route(dest)
  with _db(path) as c:
   c.row_factory=sqlite3.Row
   r=c.execute("select * from contact_auth where id=? and status='CONSUMED' and consumed_attempt=?",(auth_id,attempt)).fetchone()
   if r and r['issuer']==DERIVED and _off():return False
   ok,_,rh=eligibility(task,names,kind,express=bool(r and r['issuer']==DERIVED))
   if not ok:return False
''','express=bool(r and')
sub(A,'''def revoke(auth_id,reason,*,path=None,now=None):''','''def derivable(task,names,kind):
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

def revoke(auth_id,reason,*,path=None,now=None):''','def derive(task_id')

S='isis_sincronizacao_operacional.py'
sub(S,'''   _names=nomes_da_rota(route,people);_kind=verified_contact_kind(route,people);auth=None
   if motivo_bloqueio(t,_names,verified_kind=_kind):
    try:
     from isis_autorizacao_contato import find as _auth_find
     auth=_auth_find(tid,route,objective,task=t,names=_names,kind=_kind)
    except Exception:auth=None
    if not auth:return verdict(False,'explicit_contact_limit')
''','''   _names=nomes_da_rota(route,people);_kind=verified_contact_kind(route,people);auth=None;derive=False
   if motivo_bloqueio(t,_names,verified_kind=_kind):
    try:
     import isis_autorizacao_contato as _A
     auth=_A.find(tid,route,objective,task=t,names=_names,kind=_kind)
     derive=auth is None and _A.derivable(t,_names,_kind)
    except Exception:auth=None;derive=False
    if not auth and not derive:return verdict(False,'explicit_contact_limit')
''','derive=False')
sub(S,'''  if auth:
   import os as _os
   attempt=_os.environ.get('ISIS_R1_ATTEMPT')
   try:
    from isis_autorizacao_contato import consume as _auth_consume
    used=_auth_consume(auth,tid,route,objective,attempt)
   except Exception:used=False
   if not used:return verdict(False,'explicit_contact_limit')
   snapshot['contact_auth']={'id':auth,'attempt':attempt}
''','''  if auth or derive:
   import os as _os
   attempt=_os.environ.get('ISIS_R1_ATTEMPT')
   try:
    import isis_autorizacao_contato as _A
    if auth:used=_A.consume(auth,tid,route,objective,attempt)
    else:
     auth=_A.derive(tid,route,objective,attempt,task=t,names=_names,kind=_kind);used=bool(auth)
   except Exception:used=False
   if not used:return verdict(False,'explicit_contact_limit')
   snapshot['contact_auth']={'id':auth,'attempt':attempt}
''','_A.derive(')
