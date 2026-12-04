"""AUTH-CONTATO-V1: regressao + adversarial. Sem envio (ISIS_SEM_ENVIO=1). Le a tarefa real #2201 so em leitura;
armazem de autorizacoes, ledger R1 e sessao @conducao sao temporarios."""
import os,sys,json,sqlite3,tempfile,time,unittest,copy
from pathlib import Path
_TMP=tempfile.TemporaryDirectory()
os.environ['ISIS_SEM_ENVIO']='1';os.environ['ISIS_GUARD_SEM_LOG']='1';os.environ['ISIS_CONDUCAO_DIR']=str(Path(_TMP.name)/'conducao')
import isis_conducao as C
import isis_r1_integridade_v1 as R
import isis_limites_contato as L
import isis_sincronizacao_operacional as S
import isis_autorizacao_contato as A
TID=2201
DEST='553498389987'
ROUTE=DEST+'@s.whatsapp.net'
BALOES=["Filho, acho válido vc ir nessa aula experimental sim","Vê com sua terapeuta se consegue mudar excepcionalmente a sessão dessa terça pra outro dia ou horário","Explica pra ela o motivo","Acho importante vc conhecer os professores e a metodologia do Nacional antes de decidirmos pela matrícula","Só não deixa de fazer a terapia naquela semana, blz?"]
TEXT="\n\n".join(BALOES)
HASHES=["aa7b30a81fab037187abaad9ea7cf73032af066f330e356f275ff048f3cdc2d1","6414628e481aa2292bc820bd24a931aab1cfeecc460f6ff824147c82ae2df292","7cc34e6ddc63d3a61b29935f3c79bd19c42ca6933c6c479b90b77a91ccb4ff0d","71081913b2ca6427267965c55323827b5e724cf8f12740381aec528b1f051c76","f8ed6a89affe42e0a0e469c12ef352a15de6b6e3c0f2592cb4984822a8d50832"]
BLOCK="Preservar: não contatar a escola nem a terapeuta, não preencher o formulário, não matricular nem assumir despesas, não reativar a automação GPT, e nenhuma mensagem ao Gabriel fora da resposta já aprovada e só após liberação do envio."
NAMES={'Gabriel','Gabriel Filho'}
def mk_task(next_action=BLOCK,**kw):
 t={'id':TID,'title':'Gabriel Filho • acompanhar','next_action':next_action,'waiting_for':'Gabriel: enviar ajustes','status':'aguardando_terceiro'};t.update(kw);return t
def mk_tasks_db(path):
 with sqlite3.connect(path) as c:
  c.execute("create table task_events(id integer primary key,task_id,event_type,source,source_ref,note,created_at)")
  c.execute("create table task_delegation_queue(id integer primary key,task_id,status,action,source)")
def ledger(path,attempt='aaaaaaaaaaaa',task=TID,dest=ROUTE,hashes=HASHES,state='PENDENTE_TRANSPORTE',claimed=True):
 with sqlite3.connect(path) as c:
  c.execute("create table if not exists attempts(id text primary key,task_id,dest,hashes,ids,state,evidence,created,updated)")
  c.execute("create table if not exists transport_claims(attempt_id text primary key,at real)")
  c.execute("insert or replace into attempts values(?,?,?,?,?,?,?,?,?)",(attempt,task,dest,json.dumps(hashes),'[]',state,'{}',time.time(),time.time()))
  if claimed:c.execute("insert or replace into transport_claims values(?,?)",(attempt,time.time()))
class T(unittest.TestCase):
 def setUp(self):
  self.d=tempfile.TemporaryDirectory();p=Path(self.d.name);self.store=p/'auth.sqlite3';self.led=p/'attempts.sqlite3'
  C.ativar(6);ledger(self.led);self.tdb=p/'tasks.sqlite3';mk_tasks_db(self.tdb)
 def tearDown(self):self.d.cleanup();C.desativar()
 def issue(self,**kw):
  a=dict(task=mk_task(),names=NAMES,kind='family_person',issuer='teste',evidence='ordem expressa do titular nesta sessao de teste',path=self.store)
  a.update(kw);return A.issue(TID,ROUTE,TEXT,**a)
 def find(self,text=TEXT,task_id=TID,dest=ROUTE,task=None,names=NAMES,kind='family_person',**kw):
  return A.find(task_id,dest,text,task=task or mk_task(),names=names,kind=kind,path=self.store,**kw)
 def consume(self,aid,text=TEXT,attempt='aaaaaaaaaaaa',task_id=TID,dest=ROUTE,**kw):
  return A.consume(aid,task_id,dest,text,attempt,path=self.store,ledger=self.led,**kw)
 def check(self,aid,attempt='aaaaaaaaaaaa',text=TEXT,task=None,**kw):
  return A.check_consumed(aid,attempt,TID,ROUTE,text,task=task or mk_task(),names=NAMES,kind='family_person',path=self.store,**kw)
 # ---- conteudo aprovado
 def test_00_hashes_aprovados(self):
  self.assertEqual([R.sha(p) for p in A._parts(TEXT)],HASHES)
 def test_01_causa_raiz_bloqueio_atual(self):
  self.assertTrue(L.motivo_bloqueio(mk_task(),NAMES,verified_kind='family_person'))
  cl=L.clausulas_de_bloqueio(mk_task(),NAMES,verified_kind='family_person')
  self.assertEqual([(c['kind'],c['alvo']) for c in cl],[('nao contatar','a escola nem a terapeuta')])
 def test_02_elegivel_so_terceiros(self):
  self.assertTrue(A.eligibility(mk_task(),NAMES,'family_person')[0])
 # ---- fluxo feliz e uso unico
 def test_10_ciclo_completo(self):
  a=self.issue();aid=a['id'];self.assertEqual(a['parts'],5)
  self.assertEqual(self.find(),aid)
  self.assertTrue(self.consume(aid))
  self.assertFalse(self.consume(aid),'uso unico')
  self.assertIsNone(self.find(),'consumida nao reaparece')
  self.assertTrue(self.check(aid))
 def test_11_emissao_duplicada(self):
  self.issue()
  with self.assertRaises(ValueError):self.issue()
 def test_12_replay_outra_tentativa(self):
  aid=self.issue()['id'];self.assertTrue(self.consume(aid))
  ledger(self.led,attempt='bbbbbbbbbbbb');self.assertFalse(self.consume(aid,attempt='bbbbbbbbbbbb'))
  self.assertFalse(self.check(aid,attempt='bbbbbbbbbbbb'))
 def test_13_nova_emissao_apos_consumo_e_nova_decisao(self):
  aid=self.issue()['id'];self.consume(aid);aid2=self.issue()['id'];self.assertNotEqual(aid,aid2)
  ledger(self.led,attempt='cccccccccccc');self.assertTrue(self.consume(aid2,attempt='cccccccccccc'))
 # ---- vinculos
 def test_20_texto_alterado(self):
  aid=self.issue()['id']
  for alt in (TEXT+' ',TEXT.replace('sim','sim!'),"\n\n".join(BALOES[:4]),"\n\n".join(reversed(BALOES))):
   self.assertIsNone(self.find(text=alt),alt);self.assertFalse(self.consume(aid,text=alt),alt)
  self.assertEqual(self.find(),aid)
 def test_21_destinatario_diferente(self):
  self.issue();self.assertIsNone(self.find(dest='5534999999999@s.whatsapp.net'))
 def test_22_tarefa_diferente(self):
  self.issue();self.assertIsNone(self.find(task_id=TID+1))
 def test_23_restricao_alterada(self):
  aid=self.issue()['id'];self.assertIsNone(self.find(task=mk_task('Não contatar a escola. Preservar o resto.')))
  self.assertTrue(self.consume(aid));self.assertFalse(self.check(aid,task=mk_task('Não contatar a escola nem o professor.')))
 def test_24_sessao_trocada_ou_encerrada(self):
  aid=self.issue()['id'];C.desativar();self.assertIsNone(self.find());self.assertFalse(self.consume(aid))
  time.sleep(1.2);C.ativar(6);self.assertIsNone(self.find(),'nova sessao nao herda autorizacao')
 # ---- validade e revogacao
 def test_30_expirada(self):
  self.issue();self.assertIsNone(self.find(now=time.time()+31*60))
 def test_31_ttl_limitado(self):
  a=self.issue(ttl=99999);self.assertLessEqual(a['expires_at']-time.time(),30*60+2)
 def test_32_revogada_antes(self):
  aid=self.issue()['id'];self.assertTrue(A.revoke(aid,'teste',path=self.store))
  self.assertIsNone(self.find());self.assertFalse(self.consume(aid))
 def test_33_revogada_no_meio_do_transporte(self):
  aid=self.issue()['id'];self.assertTrue(self.consume(aid));self.assertTrue(self.check(aid))
  A.revoke(aid,'parar',path=self.store);self.assertFalse(self.check(aid))
 def test_34_janela_de_transporte(self):
  aid=self.issue()['id'];self.consume(aid);self.assertFalse(self.check(aid,now=time.time()+16*60))
 # ---- amarracao ao R1
 def test_40_tentativa_inexistente_ou_formato(self):
  aid=self.issue()['id']
  for att in (None,'','zzz','AAAAAAAAAAAA','dddddddddddd'):self.assertFalse(self.consume(aid,attempt=att))
 def test_41_tentativa_sem_reserva(self):
  ledger(self.led,attempt='eeeeeeeeeeee',claimed=False);aid=self.issue()['id'];self.assertFalse(self.consume(aid,attempt='eeeeeeeeeeee'))
 def test_42_tentativa_outro_conteudo_tarefa_ou_rota(self):
  aid=self.issue()['id']
  for kw in (dict(hashes=HASHES[:4]),dict(task=TID+1),dict(dest='5534888888888@s.whatsapp.net'),dict(state='NAO_ENVIADO')):
   ledger(self.led,attempt='ffffffffffff',**kw);self.assertFalse(self.consume(aid,attempt='ffffffffffff'),kw)
 def test_43_outra_autorizacao_nao_serve(self):
  aid=self.issue()['id'];self.assertFalse(self.check('0'*32));self.assertFalse(self.check(aid),'ainda nao consumida')
 # ---- o que NUNCA e liberavel
 def test_50_restricao_sobre_o_proprio_destinatario(self):
  for na in ('Não contatar Gabriel.','Não contatar a escola e Gabriel.','Não contatar Gabriel Filho, nem a escola.'):
   with self.assertRaises(ValueError):self.issue(task=mk_task(na))
 def test_51_pausa_global_e_passiva(self):
  for na in ('Aguardar resposta espontânea.','Não enviar mensagens.','Acompanhamento passivo.','Não contatar a escola. Não enviar mais mensagens.','Não contatar a escola. Não cobrar.'):
   with self.assertRaises(ValueError):self.issue(task=mk_task(na))
 def test_52_identidade_nao_verificada(self):
  for kw in (dict(kind=None),dict(names=set()),dict(kind='comercial')):
   with self.assertRaises(ValueError):self.issue(**kw)
 def test_53_sem_restricao_nao_ha_o_que_liberar(self):
  with self.assertRaises(ValueError):self.issue(task=mk_task('Acompanhar resultado.'))
 def test_54_sem_sessao_conducao(self):
  C.desativar()
  with self.assertRaises(ValueError):self.issue()
 def test_55_texto_invalido_ou_interno(self):
  for bad in ('x',TEXT+' — fim','a\\nb'):
   with self.assertRaises(Exception):A.issue(TID,ROUTE,bad,task=mk_task(),names=NAMES,kind='family_person',issuer='t',evidence='evidencia suficiente',path=self.store)
 def test_56_sem_evidencia(self):
  with self.assertRaises(ValueError):self.issue(evidence='')
 def test_57_tarefa_divergente(self):
  with self.assertRaises(ValueError):self.issue(task=mk_task(id=999))
 # ---- integracao com o SYNC_REVIEW
 def real(self):
  return dict(task=mk_task(),names=NAMES,kind='family_person')
 def chk(self,snap):return S.check_send(snap,TID,ROUTE,TEXT,tasks=self.tdb)
 def _patch(self):
  A.STORE=self.store;R.LEDGER=self.led
  old=(S.conversation_review,S.task,S.nomes_da_rota,S.verified_contact_kind)
  S.conversation_review=lambda *a,**k:S.verdict(True)
  S.task=lambda c,tid:dict(mk_task());S.nomes_da_rota=lambda r,p=None:set(NAMES);S.verified_contact_kind=lambda r,p=None:'family_person'
  def undo():S.conversation_review,S.task,S.nomes_da_rota,S.verified_contact_kind=old
  self.addCleanup(undo)
 def _prep(self,attempt='aaaaaaaaaaaa'):
  if attempt is None:os.environ.pop('ISIS_R1_ATTEMPT',None)
  else:os.environ['ISIS_R1_ATTEMPT']=attempt
  return S.prepare_send(TID,ROUTE,TEXT,tasks=self.tdb)
 def test_60_sync_sem_autorizacao_continua_bloqueando(self):
  self._patch();v=self._prep();self.assertEqual((v['ok'],v['reason']),(False,'explicit_contact_limit'))
 def test_61_sync_com_autorizacao(self):
  self._patch();aid=self.issue(**self.real())['id'];v=self._prep();self.assertTrue(v['ok'],v);snap=v['snapshot']
  self.assertEqual(snap['contact_auth'],{'id':aid,'attempt':'aaaaaaaaaaaa'})
  self.assertTrue(self.chk(snap)['ok'],'revalidacao por balao')
  self.assertTrue(self.chk(snap)['ok'])
  v2=self._prep();self.assertEqual(v2['reason'],'explicit_contact_limit','uso unico no SYNC')
  A.revoke(aid,'parar',path=self.store);self.assertEqual(self.chk(snap)['reason'],'explicit_contact_limit')
 def test_62_sync_sem_tentativa_r1(self):
  self._patch();aid=self.issue(**self.real())['id'];v=self._prep(None);self.assertEqual(v['reason'],'explicit_contact_limit')
  self.assertEqual(A.status(path=self.store)[0]['status'],'ACTIVE','nao consome quando o SYNC nao libera')
 def test_63_sync_snapshot_sem_ou_com_auth_adulterada(self):
  self._patch();aid=self.issue(**self.real())['id'];snap=self._prep()['snapshot']
  for bad in (None,{},{'id':'0'*32,'attempt':'aaaaaaaaaaaa'},{'id':aid,'attempt':'bbbbbbbbbbbb'}):
   s=copy.deepcopy(snap);s.pop('contact_auth',None)
   if bad is not None:s['contact_auth']=bad
   self.assertEqual(self.chk(s)['reason'],'explicit_contact_limit',bad)
 def test_64_sync_outras_travas_seguem(self):
  self._patch();self.issue(**self.real());S.conversation_review=lambda *a,**k:S.verdict(False,'possible_intervention_review')
  self.assertEqual(self._prep()['reason'],'possible_intervention_review')
  self.assertEqual(A.status(path=self.store)[0]['status'],'ACTIVE','nao consome se outra trava barra')
if __name__=='__main__':unittest.main()
