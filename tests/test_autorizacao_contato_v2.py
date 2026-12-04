"""AUTH-CONTATO-V2: a ordem expressa R1 de conducao vira a autorizacao (derivada, por tentativa, uso unico).
Sem envio. Tarefa sintetica; ledger, armazem e sessao @conducao temporarios."""
import os,json,sqlite3,tempfile,unittest
from pathlib import Path
from test_autorizacao_contato import mk_task,mk_tasks_db,TID,ROUTE,TEXT,NAMES,BALOES  # importa o ambiente de teste (ISIS_CONDUCAO_DIR temporario)
import isis_conducao as C
import isis_r1_integridade_v1 as R
import isis_r1_conducao as K
import isis_sincronizacao_operacional as S
import isis_autorizacao_contato as A
NA_REAL=("Em paralelo: registrar o bloqueio da resposta complementar de 21h50 para avaliacao administrativa, sem repetir o envio, sem alterar restricoes e sem contornar a guarda; "
 "conferir o WhatsApp privado na proxima janela, sem contato adicional. Aguardar a resposta espontanea do Gabriel. "
 "Preservar: não contatar a escola nem a terapeuta, não preencher o formulário, não matricular nem assumir despesas, não reativar a automação GPT; nova mensagem ao Gabriel só com nova ordem do Valmont e liberação da guarda.")
def cond_attempt(path,attempt,text=TEXT,task=TID,dest=ROUTE,state='PENDENTE_TRANSPORTE',claimed=True,conducao=True):
 m,parts=K.manifest(task,dest,text)
 with sqlite3.connect(path) as c:
  c.execute("create table if not exists attempts(id text primary key,task_id,dest,hashes,ids,state,evidence,created,updated)")
  c.execute("create table if not exists transport_claims(attempt_id text primary key,at real)")
  c.execute("create table if not exists attempt_conducao(attempt_id text primary key,manifest text)")
  c.execute("create table if not exists attempt_approvals(approval_id text,attempt_id text primary key)")
  c.execute("insert or replace into attempts values(?,?,?,?,?,?,?,0,0)",(attempt,task,dest,json.dumps([R.sha(p) for p in parts]),'[]',state,'{}'))
  if claimed:c.execute("insert or replace into transport_claims values(?,0)",(attempt,))
  if conducao:
   c.execute("insert or replace into attempt_conducao values(?,?)",(attempt,json.dumps(m)));c.execute("insert or replace into attempt_approvals values(?,?)",(m['approval_id'],attempt))
class T2(unittest.TestCase):
 def setUp(self):
  self.d=tempfile.TemporaryDirectory();p=Path(self.d.name);self.store=p/'auth.sqlite3';self.led=p/'attempts.sqlite3'
  C.ativar(6);A.STORE=self.store;R.LEDGER=self.led
  self.old=(S.conversation_review,S.task,S.nomes_da_rota,S.verified_contact_kind);self.tdb=p/'tasks.sqlite3';mk_tasks_db(self.tdb)
  S.conversation_review=lambda *a,**k:S.verdict(True)
  self.set_task(NA_REAL);self.kind='family_person';self.names=set(NAMES)
  S.nomes_da_rota=lambda r,p=None:set(self.names);S.verified_contact_kind=lambda r,p=None:self.kind
 def tearDown(self):
  S.conversation_review,S.task,S.nomes_da_rota,S.verified_contact_kind=self.old
  self.d.cleanup();C.desativar();os.environ.pop('ISIS_R1_ATTEMPT',None)
 def set_task(self,na):
  tk=mk_task(na);S.task=lambda c,tid:dict(tk)
 def chk(self,snap):return S.check_send(snap,TID,ROUTE,TEXT,tasks=self.tdb)
 def prep(self,attempt='aaaaaaaaaaaa',text=TEXT):
  os.environ['ISIS_R1_ATTEMPT']=attempt;return S.prepare_send(TID,ROUTE,text,tasks=self.tdb)
 def rows(self):return A.status(path=self.store)
 # --- caminho feliz: nenhuma emissao previa
 def test_01_derivada_da_ordem_expressa(self):
  cond_attempt(self.led,'aaaaaaaaaaaa');v=self.prep();self.assertTrue(v['ok'],v)
  ca=v['snapshot']['contact_auth'];self.assertEqual(ca['attempt'],'aaaaaaaaaaaa')
  r=self.rows()[0];self.assertEqual((r['status'],r['issuer'],r['consumed_attempt']),('CONSUMED',A.DERIVED,'aaaaaaaaaaaa'))
  self.assertTrue(self.chk(v['snapshot'])['ok']);self.assertTrue(self.chk(v['snapshot'])['ok'])
 def test_02_uso_unico_por_tentativa(self):
  cond_attempt(self.led,'aaaaaaaaaaaa');self.assertTrue(self.prep()['ok'])
  self.assertEqual(self.prep()['reason'],'explicit_contact_limit')
 def test_03_nova_ordem_nova_derivacao(self):
  cond_attempt(self.led,'aaaaaaaaaaaa');self.assertTrue(self.prep()['ok'])
  cond_attempt(self.led,'bbbbbbbbbbbb');self.assertTrue(self.prep('bbbbbbbbbbbb')['ok']);self.assertEqual(len(self.rows()),2)
 # --- so ordem expressa autenticada: nunca envio autonomo
 def test_10_sem_manifesto_de_conducao(self):
  cond_attempt(self.led,'aaaaaaaaaaaa',conducao=False);self.assertEqual(self.prep()['reason'],'explicit_contact_limit');self.assertEqual(self.rows(),[])
 def test_11_tentativa_inexistente_ou_formato(self):
  for att in ('cccccccccccc','zzz','AAAAAAAAAAAA',''):self.assertEqual(self.prep(att)['reason'],'explicit_contact_limit',att)
  os.environ.pop('ISIS_R1_ATTEMPT',None);self.assertEqual(S.prepare_send(TID,ROUTE,TEXT,tasks=self.tdb)['reason'],'explicit_contact_limit')
 def test_12_vinculos_divergentes(self):
  for i,kw in enumerate((dict(text='\n\n'.join(BALOES[:3])),dict(task=TID+1),dict(dest='5534888888888@s.whatsapp.net'),dict(state='NAO_ENVIADO'),dict(claimed=False))):
   att='d%011x'%i;cond_attempt(self.led,att,**kw);self.assertEqual(self.prep(att)['reason'],'explicit_contact_limit',kw)
  self.assertEqual(self.rows(),[])
 def test_13_texto_diferente_do_da_ordem(self):
  cond_attempt(self.led,'aaaaaaaaaaaa');self.assertEqual(self.prep(text=TEXT+'!')['reason'],'explicit_contact_limit')
 def test_14_sessao_encerrada_ou_trocada(self):
  import time
  cond_attempt(self.led,'aaaaaaaaaaaa');C.desativar();self.assertEqual(self.prep()['reason'],'explicit_contact_limit')
  time.sleep(1.2);C.ativar(6);self.assertEqual(self.prep()['reason'],'explicit_contact_limit','manifesto de outra sessao')
 # --- o que nunca cede
 def test_20_pausa_que_nomeia_o_destinatario(self):
  for na in ('Não contatar Gabriel.','Não enviar mensagem ao Gabriel.','Sem contato com o Gabriel.','Não contatar a escola e o Gabriel.','Não mandar mensagens para Gabriel Filho.'):
   self.set_task(na);cond_attempt(self.led,'aaaaaaaaaaaa');self.assertEqual(self.prep()['reason'],'explicit_contact_limit',na);self.assertEqual(self.rows(),[],na)
 def test_21_identidade_nao_verificada(self):
  cond_attempt(self.led,'aaaaaaaaaaaa')
  self.kind=None;self.assertEqual(self.prep()['reason'],'explicit_contact_limit')
  self.kind='family_person';self.names=set();self.assertEqual(self.prep()['reason'],'explicit_contact_limit')
 def test_22_pausa_generica_cede_so_a_ordem_expressa(self):
  for na in ('Acompanhamento passivo.','Não enviar mais mensagens.','Sem contato adicional.','Aguardar resposta espontânea.'):
   self.set_task(na);self.assertEqual(A.eligibility(mk_task(na),NAMES,'family_person')[0],False,na)
   self.assertTrue(A.eligibility(mk_task(na),NAMES,'family_person',express=True)[0],na)
 # --- chave de desligamento e revogacao
 def test_30_chave_de_desligamento(self):
  cond_attempt(self.led,'aaaaaaaaaaaa');(self.store.parent/'DERIVACAO_DESLIGADA').touch();self.assertEqual(self.prep()['reason'],'explicit_contact_limit')
 def test_31_chave_no_meio_do_transporte(self):
  cond_attempt(self.led,'aaaaaaaaaaaa');v=self.prep();self.assertTrue(v['ok']);(self.store.parent/'DERIVACAO_DESLIGADA').touch()
  self.assertEqual(self.chk(v['snapshot'])['reason'],'explicit_contact_limit')
 def test_32_revogada_no_meio_do_transporte(self):
  cond_attempt(self.led,'aaaaaaaaaaaa');v=self.prep();self.assertTrue(A.revoke(v['snapshot']['contact_auth']['id'],'parar',path=self.store))
  self.assertEqual(self.chk(v['snapshot'])['reason'],'explicit_contact_limit')
 def test_33_restricao_alterada_no_meio_do_transporte(self):
  cond_attempt(self.led,'aaaaaaaaaaaa');v=self.prep();self.set_task('Não contatar o professor. Sem contato adicional.')
  self.assertFalse(self.chk(v['snapshot'])['ok'])
 def test_34_snapshot_adulterado(self):
  import copy
  cond_attempt(self.led,'aaaaaaaaaaaa');v=self.prep()
  for bad in (None,{},{'id':'0'*32,'attempt':'aaaaaaaaaaaa'},{'id':v['snapshot']['contact_auth']['id'],'attempt':'bbbbbbbbbbbb'}):
   s=copy.deepcopy(v['snapshot']);s.pop('contact_auth',None)
   if bad is not None:s['contact_auth']=bad
   self.assertEqual(self.chk(s)['reason'],'explicit_contact_limit',bad)
 # --- demais travas continuam
 def test_40_outras_travas_nao_consomem(self):
  cond_attempt(self.led,'aaaaaaaaaaaa');S.conversation_review=lambda *a,**k:S.verdict(False,'possible_intervention_review')
  self.assertEqual(self.prep()['reason'],'possible_intervention_review');self.assertEqual(self.rows(),[])
 def test_41_sem_restricao_nada_muda(self):
  self.set_task('Acompanhar resultado.');cond_attempt(self.led,'aaaaaaaaaaaa');v=self.prep();self.assertTrue(v['ok']);self.assertNotIn('contact_auth',v['snapshot']);self.assertEqual(self.rows(),[])
if __name__=='__main__':unittest.main()
