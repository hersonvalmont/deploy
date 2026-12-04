#!/usr/bin/env python3
"""Aplica AUTH-CONTATO-V1 em um diretorio tools (lab ou producao). Uso: aplicar_auth_contato_v1.py <tools_dir>
Cada troca exige exatamente 1 ocorrencia do trecho antigo; idempotente (nao reaplica)."""
import sys
from pathlib import Path
d=Path(sys.argv[1])

def sub(path,old,new,marker):
    p=d/path;s=p.read_text(encoding='utf-8')
    if marker in s:print('ja aplicado:',path,marker[:30]);return
    if s.count(old)!=1:raise SystemExit(f'ABORTA {path}: trecho antigo ocorre {s.count(old)}x')
    p.write_text(s.replace(old,new),encoding='utf-8');print('ok:',path)

# 1) limites: expor as clausulas estruturadas (campo, tipo, alvo). motivo_bloqueio mantem semantica identica.
OLD_L='''def motivo_bloqueio(task,destino_nomes=None,*,verified_kind=None):
    t=dict(task or {})
    destino=_tokens(destino_nomes)
    for field in ("next_action","waiting_for","title"):
        text=norm(t.get(field))
        isentos=_terceiros_isentos(t.get(field),destino)
        for m in HOLD.finditer(text):
            if m.group(0)=="nao contatar" and destino and _school_scoped(text,m.end(),verified_kind):
                continue
            if QUALIFIER.match(text[m.end():]):
                continue
            if isentos and m.group(0)=="nao contatar" and any(text.startswith(k,m.start()) for k in isentos):
                continue
            return f"limite explícito de contato na tarefa #{t.get('id') or '?'} ({field})"
    return None
'''
NEW_L='''_ALVO=re.compile(r"\\s+(.*?)(?=\\s*(?:[,;.!]|\\s+nao\\s)|$)")
def clausulas_de_bloqueio(task,destino_nomes=None,*,verified_kind=None):
    """Clausulas que bloqueiam (campo, tipo, alvo). 'alvo' = quem a clausula 'nao contatar' proibe (vazio nos demais tipos)."""
    t=dict(task or {})
    destino=_tokens(destino_nomes)
    out=[]
    for field in ("next_action","waiting_for","title"):
        text=norm(t.get(field))
        isentos=_terceiros_isentos(t.get(field),destino)
        for m in HOLD.finditer(text):
            if m.group(0)=="nao contatar" and destino and _school_scoped(text,m.end(),verified_kind):
                continue
            if QUALIFIER.match(text[m.end():]):
                continue
            if isentos and m.group(0)=="nao contatar" and any(text.startswith(k,m.start()) for k in isentos):
                continue
            alvo=""
            if m.group(0)=="nao contatar":
                a=_ALVO.match(text[m.end():]);alvo=(a.group(1) if a else "").strip()
            out.append({"field":field,"kind":m.group(0),"alvo":alvo})
    return out

def motivo_bloqueio(task,destino_nomes=None,*,verified_kind=None):
    c=clausulas_de_bloqueio(task,destino_nomes,verified_kind=verified_kind)
    if c:return f"limite explícito de contato na tarefa #{dict(task or {}).get('id') or '?'} ({c[0]['field']})"
    return None
'''
sub('isis_limites_contato.py',OLD_L,NEW_L,'def clausulas_de_bloqueio')

S='isis_sincronizacao_operacional.py'
# 2) prepare_send: restricao sobre terceiros so cede a autorizacao exata; consumo apos todas as demais checagens.
sub(S,'''   if motivo_bloqueio(t,nomes_da_rota(route,people),verified_kind=verified_contact_kind(route,people)):return verdict(False,'explicit_contact_limit')
''','''   _names=nomes_da_rota(route,people);_kind=verified_contact_kind(route,people);auth=None
   if motivo_bloqueio(t,_names,verified_kind=_kind):
    try:
     from isis_autorizacao_contato import find as _auth_find
     auth=_auth_find(tid,route,objective,task=t,names=_names,kind=_kind)
    except Exception:auth=None
    if not auth:return verdict(False,'explicit_contact_limit')
''','_auth_find')
sub(S,'''  return verdict(True,snapshot=snapshot) if review['ok'] else review
''','''  if not review['ok']:return review
  if auth:
   import os as _os
   attempt=_os.environ.get('ISIS_R1_ATTEMPT')
   try:
    from isis_autorizacao_contato import consume as _auth_consume
    used=_auth_consume(auth,tid,route,objective,attempt)
   except Exception:used=False
   if not used:return verdict(False,'explicit_contact_limit')
   snapshot['contact_auth']={'id':auth,'attempt':attempt}
  return verdict(True,snapshot=snapshot)
''','snapshot[\'contact_auth\']')
# 3) check_send (transporte, por balao): so a autorizacao consumida pela mesma tentativa, sem revogacao.
sub(S,'''   if motivo_bloqueio(t,nomes_da_rota(s['route'],people),verified_kind=verified_contact_kind(s['route'],people)):return verdict(False,'explicit_contact_limit')
''','''   _names=nomes_da_rota(s['route'],people);_kind=verified_contact_kind(s['route'],people)
   if motivo_bloqueio(t,_names,verified_kind=_kind):
    ca=s.get('contact_auth')
    try:
     from isis_autorizacao_contato import check_consumed as _auth_check
     okc=isinstance(ca,dict) and _auth_check(ca.get('id'),ca.get('attempt'),tid,s['route'],objective,task=t,names=_names,kind=_kind)
    except Exception:okc=False
    if not okc:return verdict(False,'explicit_contact_limit')
''','_auth_check')
