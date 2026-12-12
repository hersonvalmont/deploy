#!/usr/bin/env python3
"""Aplica a Autonomia Executiva V1.0 (AE-V1) a uma pasta com cópias dos módulos (staging). Idempotente.
Cada âncora precisa existir exatamente uma vez; senão o arquivo NÃO é alterado. Backup .bak-ae-v1 ao lado de cada alvo.
Uso: aplicar_autonomia_v1.py --dir PASTA [--so r1,remetente,atencao,precheck,delegacao,pra] [--reverter] [--verificar]
Não toca produção por conta própria: a pasta é sempre informada. Não reinicia serviço."""
import argparse
import hashlib
import os
import shutil
import sys

MARCA = "AUTONOMIA-EXECUTIVA-V1"
BAK = ".bak-ae-v1"

# ------------------------------------------------------------------------------------------------ R1 (integridade)
R1 = ("isis_r1_integridade_v1.py", [
    ('''def attach(cid,ids,*,not_sent=False,path=LEDGER):
''', '''def _ae_metadados():
    """AUTONOMIA-EXECUTIVA-V1: estrutura e linhas novas só com a AE ligada (observar/ativo). off ou módulo ausente = R1 original,
    sem tabela nem gravação nova. Falha ao gravar o metadado nunca bloqueia o R1 (a ausência só deixa a conciliação mais restritiva)."""
    try:
        import isis_autonomia_executiva as _ae
        return _ae.modo()!="off"
    except Exception:return False
_AE_DDL_NAO_ENVIO="create table if not exists attempt_nao_envio (attempt_id text primary key, motivo text not null, codigo text, criado real not null)"
_AE_DDL_VERSOES="create table if not exists preview_versions (approval_id text primary key, key text not null, parts text not null, emitida real not null, encerrada real not null, motivo text not null, sucessor text)"
def _ae_gravar(path,ddl,sql,args):
    """AUTONOMIA-EXECUTIVA-V1: metadado da AE em transação PRÓPRIA, depois do commit do R1. Falha aqui (inclusive disco cheio, que
    no SQLite desfaz a transação inteira) nunca desfaz nem altera o estado do R1: sem o metadado a conciliação só fica mais restritiva.
    A tabela nasce no primeiro registro real (off e observar sem registro não mudam a estrutura do banco)."""
    if not _ae_metadados():return False
    try:
        c=sqlite3.connect(path,timeout=3)
        try:
            with c:
                c.execute(ddl);c.execute(sql,args)
        finally:c.close()
        return True
    except sqlite3.Error:return False
MOTIVOS_NAO_ENVIO=("RECUSADO_PRE_TRANSPORTE","RETIDO","DUPLICADO","NAO_CLASSIFICADO")
# Códigos que o gateway/remetente só devolve antes de qualquer sendMessage (nada saiu).
CODIGOS_RECUSA_PRE_TRANSPORTE={"AGENDA_PRE_ENVIO_BLOQUEADO","MENCAO_EM_AUDIO_NAO_SUPORTADA","FILA_NAO_REIVINDICADA","ENVELOPE_INDISPONIVEL","SYNC_REVIEW"}
def motivo_nao_envio(info):
    """AUTONOMIA-EXECUTIVA-V1: classifica o NAO_ENVIADO sem misturar recusa, retenção e duplicata."""
    info=info if isinstance(info,dict) else {}
    if info.get("retencao_id"):return "RETIDO"
    if info.get("duplicado_descartado"):return "DUPLICADO"
    if info.get("nada_enviado") is True and not info.get("uncertain") and not info.get("partial"):return "RECUSADO_PRE_TRANSPORTE"
    return "NAO_CLASSIFICADO"
def attach(cid,ids,*,not_sent=False,path=LEDGER,motivo=None,codigo=None):
'''),
    ('''        if cur.rowcount!=1:raise RuntimeError("R1: tentativa não reservada ou já vinculada")
def verify(''', '''        if cur.rowcount!=1:raise RuntimeError("R1: tentativa não reservada ou já vinculada")
    # AUTONOMIA-EXECUTIVA-V1: o R1 já gravou NAO_ENVIADO (commit acima); o motivo vai em transação própria.
    if not_sent:_ae_gravar(path,_AE_DDL_NAO_ENVIO,"insert or replace into attempt_nao_envio values(?,?,?,?)",(cid,motivo if motivo in MOTIVOS_NAO_ENVIO else "NAO_CLASSIFICADO",str(codigo)[:80] if codigo else None,time.time()))
def verify('''),
    ('''        attach(cid,ids,not_sent=bool(not ids and not info.get("uncertain") and (info.get("nada_enviado") is True or info.get("retencao_id") or info.get("duplicado_descartado"))),path=path)
''', '''        _ns=bool(not ids and not info.get("uncertain") and (info.get("nada_enviado") is True or info.get("retencao_id") or info.get("duplicado_descartado")))
        attach(cid,ids,not_sent=_ns,path=path,motivo=motivo_nao_envio(info) if _ns else None,codigo=info.get("codigo") if _ns else None)
'''),
    ('''        if row and row[1]>=t:
            if row[0]!=meta or row[2] or not row[3]:
                raise ValueError("R1: aprovação anterior ativa ou consumida; não substituir a versão.")
            return row[3]
        approval_id=uuid.uuid4().hex
''', '''        motivo_versao=None
        if row and row[1]>=t:
            if row[0]!=meta or row[2] or not row[3]:
                # AUTONOMIA-EXECUTIVA-V1: NOVA versão (nunca restaura a consumida) só após recusa comprovada antes do transporte;
                # a nova versão continua exigindo a confirmação literal do titular.
                if not (row[0]==meta and row[2] and row[3] and reemissao_permitida(row[3],parts=parts)):
                    raise ValueError("R1: aprovação anterior ativa ou consumida; não substituir a versão.")
                motivo_versao="recusa_pre_transporte_comprovada"
            else:
                return row[3]
        approval_id=uuid.uuid4().hex
        _ae_versao=(row[3],key,row[0],row[1]-1800,t,motivo_versao or ("consumida_expirada" if row[2] else "expirada"),approval_id) if row and row[3] else None
'''),
    ('''        c.execute("insert into previews(key,parts,expires,consumed,approval_id) values(?,?,?,0,?) on conflict(key) do update set parts=excluded.parts,expires=excluded.expires,consumed=0,approval_id=excluded.approval_id",(key,meta,t+1800,approval_id))
        return approval_id
''', '''        c.execute("insert into previews(key,parts,expires,consumed,approval_id) values(?,?,?,0,?) on conflict(key) do update set parts=excluded.parts,expires=excluded.expires,consumed=0,approval_id=excluded.approval_id",(key,meta,t+1800,approval_id))
    # AUTONOMIA-EXECUTIVA-V1: histórico da versão substituída (a consumida nunca é restaurada), depois do commit e em transação própria.
    if _ae_versao:_ae_gravar(path,_AE_DDL_VERSOES,"insert or ignore into preview_versions values(?,?,?,?,?,?,?)",_ae_versao)
    return approval_id
'''),
    ('''SENDER_LOG=Path("/root/.openclaw/workspace/state/isis_enviar_whatsapp/log.jsonl")
''', '''SENDER_LOG=Path("/root/.openclaw/workspace/state/isis_enviar_whatsapp/log.jsonl")

def _sem_saida_no_coletor(parts,created,*,coletor=None):
    """AUTONOMIA-EXECUTIVA-V1: nenhuma mensagem enviada (qualquer conversa) com o mesmo texto desde a tentativa."""
    coletor=coletor or Path("/root/.openclaw/workspace/state/isis_whatsapp_memory/whatsapp-memory.sqlite3")
    alvos={" ".join(x.split()).lower() for x in parts if x.strip()}
    if not alvos:return False
    pre=re.compile(r"^[\\s\\u2800]*(?:\\U0001F7E3\\s*)?\\*{0,2}\\s*[íi]sis(?:\\s+(?:prado|rodrigues))?\\s*:\\s*\\*{0,2}\\s*",re.I)
    try:
        with sqlite3.connect("file:"+str(coletor)+"?mode=ro",uri=True,timeout=3) as c:
            rows=c.execute("select coalesce(content,'') from messages where ts_ms>=? and ts_ms<? and direction='outbound'",(int(created*1000)-5000,int(created*1000)+86400000)).fetchall()
    except Exception:return False
    for (txt,) in rows:
        t=" ".join(pre.sub("",txt).split()).lower()
        # mensagem que contém o texto, ou trecho substancial dele (saudação curta de outra conversa não conta)
        if t and any(a in t or (t in a and len(t)>=max(12,0.6*len(a))) for a in alvos):return False
    return True

def recusa_comprovada(approval_id,*,ledger=None,parts=None,provider=None):
    """AUTONOMIA-EXECUTIVA-V1: prova de que a tentativa ligada à aprovação NÃO transmitiu nada."""
    ledger=ledger or LEDGER
    try:
        with sqlite3.connect("file:"+str(ledger)+"?mode=ro",uri=True,timeout=3) as c:
            r=c.execute("select a.id,a.ids,a.state,a.created from attempt_approvals p join attempts a on a.id=p.attempt_id where p.approval_id=?",(approval_id,)).fetchone()
            if not r:return {"ok":False,"motivo":"sem_tentativa_vinculada"}
            if r[2]!="NAO_ENVIADO" or json.loads(r[1]):return {"ok":False,"motivo":"tentativa_sem_prova_de_nao_envio","estado":r[2]}
            if c.execute("select 1 from receipt_owner where attempt_id=?",(r[0],)).fetchone():return {"ok":False,"motivo":"recibo_vinculado"}
            try:ne=c.execute("select motivo,codigo from attempt_nao_envio where attempt_id=?",(r[0],)).fetchone()
            except sqlite3.Error:ne=None
    except Exception as e:return {"ok":False,"motivo":"ledger_indisponivel","erro":type(e).__name__}
    if not ne or ne[0]!="RECUSADO_PRE_TRANSPORTE" or ne[1] not in CODIGOS_RECUSA_PRE_TRANSPORTE:
        return {"ok":False,"motivo":"motivo_nao_comprovado","nao_envio":list(ne) if ne else None}
    if provider is None and not [x for x in (parts or []) if str(x).strip()]:return {"ok":False,"motivo":"texto_da_tentativa_ausente"}
    sem_saida=(provider or _sem_saida_no_coletor)(parts or [],r[3])
    if not sem_saida:return {"ok":False,"motivo":"possivel_saida_no_coletor"}
    return {"ok":True,"attempt":r[0],"codigo":ne[1]}

def reemissao_permitida(approval_id,*,ledger=None,provider=None,parts=None):
    """AUTONOMIA-EXECUTIVA-V1: nova VERSÃO (nunca restauração) só no modo ativo E com REEMISSAO_R1_HOMOLOGADA (desligada até
    decisão específica do Valmont); em observar ou sem homologação apenas registra a elegibilidade. A nova versão exige nova
    confirmação literal pelo protocolo R1: este código não autentica essa confirmação, só impede reaproveitar a antiga."""
    try:
        import isis_autonomia_executiva as _ae
        m=_ae.modo()
    except Exception:return False
    if m=="off":return False
    ok=bool(recusa_comprovada(approval_id,ledger=ledger,parts=parts,provider=provider).get("ok"))
    homologada=bool(getattr(_ae,"REEMISSAO_R1_HOMOLOGADA",False))
    if m!="ativo" or not homologada:
        _ae._audit("reemissao_observada",{"approval_id":approval_id,"elegivel":ok,"homologada":homologada})
        return False
    return ok
'''),
])

# ------------------------------------------------------------------------------------------------ remetente oficial
REMETENTE = ("isis_enviar_whatsapp.py", [
    ('''    ap.add_argument("--r1-direto", choices=("previa","confirmado"), default=None)
''', '''    ap.add_argument("--r1-direto", choices=("previa","confirmado","operacional"), default=None)   # operacional: AUTONOMIA-EXECUTIVA-V1 (modalidade B)
'''),
    ('''            if a.r1_direto=="previa" and not a.dry_run:raise ValueError("Prévia R1 exige dry-run.")
''', '''            if a.r1_direto=="previa" and not a.dry_run:raise ValueError("Prévia R1 exige dry-run.")
            if a.r1_direto=="operacional":
                # AUTONOMIA-EXECUTIVA-V1: modalidade B (regra operacional homologada em código). NUNCA é aprovação humana.
                if a.dry_run or os.environ.get("ISIS_SEM_ENVIO")=="1" or _r1_native_request or a.como_valmont or _r1_conducao_textual:
                    raise ValueError("Modalidade operacional: só texto individual, real e exato.")
                # Sem anexo, menção, citação, balões próprios, retorno a terceiro ou liberação de retido: só o texto concedido.
                if a.arquivo or a.mencionar or a.citar or a.baloes_aprovados or a.liberado_retido or a.retorno_de:
                    raise ValueError("Modalidade operacional: anexo, menção, citação, balões, retorno ou liberação de retido exigem aprovação literal.")
                # Nem desligar proteções de quem envia: conversa em curso (R7b) e troca de apelido de família.
                if a.conversa_lida or a.manter_tratamento:
                    raise ValueError("Modalidade operacional: --conversa-lida e --manter-tratamento exigem aprovação literal.")
                if not a.r1_aprovacao_id or not re.fullmatch(r"[a-f0-9]{32}",a.r1_aprovacao_id):raise ValueError("Modalidade operacional: informe a concessão.")
                try:
                    import isis_autonomia_executiva as _ae
                except ImportError:
                    raise ValueError("Modalidade operacional indisponível.")
                # A fila noturna reenvia pelo caminho comum (sem a concessão): a modalidade B nunca fica retida.
                try:
                    import isis_noite as _nt_op
                    _noite_op=_nt_op.em_janela()
                except Exception:
                    raise ValueError("Modalidade operacional: trava noturna indisponível.")
                if _noite_op:
                    raise ValueError("Modalidade operacional não fica retida na trava noturna: reavaliar na janela de contato.")
                _r1_direct_parts=_ae.validar_concessao(a.r1_aprovacao_id,a.para,a.tarefa,a.texto)
                a.baloes_aprovados=json.dumps(_r1_direct_parts,ensure_ascii=False);a.texto_exato=True
'''),
    ('''    if _r1_expected is not None:
        try:
            from isis_r1_integridade_v1 import reserve as _r1_reserve
''', '''    # AUTONOMIA-EXECUTIVA-V1: revalidação imediatamente antes de consumir a aprovação ou a concessão. Recusa aqui preserva a prévia.
    if _r1_expected is not None and a.r1_direto in ("confirmado","operacional"):
        try:
            import isis_autonomia_executiva as _ae
            _ae_pre=_ae.pre_consumo(destino=alvo_envio,tarefa=a.tarefa,texto=texto,modalidade=a.r1_direto,conducao=bool(_r1_conducao_textual),aprovacao_id=a.r1_aprovacao_id)
        except Exception as e:
            # Revisão da rodada 3 (AUT-08): no modo ativo a falha da revalidação recusa também a modalidade A (a prévia fica
            # preservada); módulo ausente ou modo off/observar mantêm o caminho vigente da aprovação literal.
            try:
                _ae_md=_ae.modo()
            except Exception:
                _ae_md="off"
            _ae_pre={"ok":a.r1_direto!="operacional" and _ae_md!="ativo","codigo":"AE_REVALIDACAO_INDISPONIVEL","motivos":[type(e).__name__]}
        if not _ae_pre.get("ok"):
            _gravar_intencao(chave,{"estado":"falhou","em":time.time(),"correlacao":correlacao})
            fim(erro="Revalidação antes do consumo recusou: "+"; ".join(_ae_pre.get("motivos") or [])[:300],codigo=_ae_pre.get("codigo") or "AE_REVALIDACAO",
                estado="failed",nada_enviado=True,previa_preservada=a.r1_direto=="confirmado")
    _ae_g=None
    if _r1_expected is not None:
        try:
            from isis_r1_integridade_v1 import reserve as _r1_reserve
'''),
    ('''            if a.r1_direto=="confirmado" and not _r1_conducao_textual:
                _r1_load(a.para,a.tarefa,a.texto,consume=True,expected_id=_r1_approval_id)
''', '''            if a.r1_direto=="confirmado" and not _r1_conducao_textual:
                _r1_load(a.para,a.tarefa,a.texto,consume=True,expected_id=_r1_approval_id)
            elif a.r1_direto=="operacional":
                import isis_autonomia_executiva as _ae
                try:
                    _ae_g=_ae.consumir_concessao(a.r1_aprovacao_id,a.para,a.tarefa,a.texto,attempt_id=correlacao)
                except ValueError as _e_cc:
                    # Recusa deliberada da autoridade (revalidação, uso, ambiente): não é falha do registro R1. Nada consumido, nada enviado.
                    _gravar_intencao(chave,{"estado":"falhou","em":time.time(),"correlacao":correlacao})
                    fim(erro="Concessão operacional recusada: "+str(_e_cc)[:300],codigo="AE_CONCESSAO_RECUSADA",estado="failed",nada_enviado=True)
                res.update(aprovacao_humana=False,r1_origem_aprovacao="regra_operacional:"+_ae_g["escopo"],r1_concessao_id=a.r1_aprovacao_id)
                # AE-07: a delegação revalida antes de publicar o pedido ao gateway quando há concessão operacional em curso.
                os.environ["ISIS_AE_CONCESSAO"]=a.r1_aprovacao_id
'''),
    ('''            fim(erro="R1: registro de aprovação indisponível; nada enviado.",codigo="R1_LEDGER_INDISPONIVEL",estado="failed",nada_enviado=True)
''', '''            # AUTONOMIA-EXECUTIVA-V1: concessão já consumida e reserva R1 falhou (antes de qualquer fila ou transporte): marca o não envio
            # para a conciliação confirmar pela ausência do registro R1. A concessão continua consumida (nunca é restaurada).
            if a.r1_direto=="operacional" and _ae_g:
                try:_ae.registrar_nao_envio(a.r1_aprovacao_id,correlacao,"reserva_r1_falhou")
                except Exception:pass
            fim(erro="R1: registro de aprovação indisponível; nada enviado.",codigo="R1_LEDGER_INDISPONIVEL",estado="failed",nada_enviado=True)
'''),
    ('''            _r1_attach(correlacao,_r1_ids,not_sent=bool(not _r1_ids and (_info.get("nada_enviado") is True or _info.get("duplicado_descartado") or _info.get("retencao_id")) and not _info.get("uncertain")))
''', '''            _r1_ns=bool(not _r1_ids and (_info.get("nada_enviado") is True or _info.get("duplicado_descartado") or _info.get("retencao_id")) and not _info.get("uncertain"))
            try:
                from isis_r1_integridade_v1 import motivo_nao_envio as _r1_mot   # AUTONOMIA-EXECUTIVA-V1
            except ImportError:
                _r1_mot=None
            if _r1_mot:_r1_attach(correlacao,_r1_ids,not_sent=_r1_ns,motivo=_r1_mot(_info) if _r1_ns else None,codigo=_info.get("codigo") if _r1_ns else None)
            else:_r1_attach(correlacao,_r1_ids,not_sent=_r1_ns)
'''),
    ('''    if _r1_native_request:os.environ["ISIS_R1_NATIVE_CORR"]=correlacao
''', '''    # AUTONOMIA-EXECUTIVA-V1 (AE-07): revalidação tardia da modalidade B depois do consumo e da reserva, antes de fila e transporte:
    # revogação, decisão posterior do titular e resposta nova do destinatário. Recusa ou erro: nada sai, a tentativa fica NAO_ENVIADO
    # (recusa comprovada antes do transporte) e a concessão continua consumida (nunca é restaurada nem reutilizada).
    if a.r1_direto=="operacional" and _ae_g:
        try:
            _ae_rv=_ae.revalidar_pre_transporte(a.r1_aprovacao_id,correlacao)
        except Exception as _e_rv:
            _ae_rv={"ok":False,"motivo":"revalidacao_indisponivel:"+type(_e_rv).__name__}
        if not _ae_rv.get("ok"):
            try:
                from isis_r1_integridade_v1 import attach as _r1_attach_rv
                _r1_attach_rv(correlacao,[],not_sent=True,motivo="RECUSADO_PRE_TRANSPORTE",codigo="AE_REVALIDACAO_PRE_TRANSPORTE")
            except Exception:pass
            try:_ae.registrar_nao_envio(a.r1_aprovacao_id,correlacao,"recusa_pre_transporte")
            except Exception:pass
            _gravar_intencao(chave,{"estado":"falhou","em":time.time(),"correlacao":correlacao})
            fim(erro="Revalidação antes do transporte recusou: "+str(_ae_rv.get("motivo"))[:200],codigo="AE_REVALIDACAO_PRE_TRANSPORTE",estado="failed",nada_enviado=True)
    if _r1_native_request:os.environ["ISIS_R1_NATIVE_CORR"]=correlacao
'''),
    ('''        fim(erro=str(_motivo)[:400], codigo=("ENVIO_BARRADO" if _info.get("bloqueado") else''',
     '''        fim(erro=str(_motivo)[:400], codigo_origem=_info.get("codigo"), codigo=("ENVIO_BARRADO" if _info.get("bloqueado") else'''),
])

# ------------------------------------------------------------------------------------------------ Attention Center
ATENCAO = ("isis_atencao_executivo.py", [
    ('''    b = [x for x in bloq if x == "wake_executivo_desligado" or ("p04" in c.get("fontes", []) and x.startswith("p04"))]
    return {"tentaria": True, "via": via, "bloqueado_por": b, "simulado": True}
''', '''    b = [x for x in bloq if x == "wake_executivo_desligado" or ("p04" in c.get("fontes", []) and x.startswith("p04"))]
    # AUTONOMIA-EXECUTIVA-V1: "a Ísis poderia resolver" não rebaixa nem silencia. Exige prova de executor responsável ou
    # admissão (fila viva, plano PRA com autorização, missão com executor e próxima revisão). Sem prova ou erro: não rebaixa.
    # Módulo ausente = comportamento vigente (off). Erro na verificação no modo ativo = não rebaixa.
    ev = None
    try:
        import isis_autonomia_executiva as _ae
    except Exception:
        _ae = None
    if _ae is not None and _ae.modo() != "off":
        try:
            ev = _ae.evidencia_operacional(c.get("demanda", ""))
        except Exception as _e:
            ev = {"ok": False, "motivo": "evidencia_operacional_indisponivel:" + type(_e).__name__}
        if not ev.get("ok") and _ae.modo() == "ativo":
            b.append("sem_evidencia_operacional")
    return {"tentaria": True, "via": via, "bloqueado_por": b, "simulado": True, "evidencia": ev}
'''),
])

# ------------------------------------------------------------------------------------------------ precheck de follow-up
PRECHECK = ("isis_followup_precheck.py", [
    ('''        d = {"decisao": "ENVIAR", "motivo": "sem evidência de resolução: follow-up pertinente"}
        _log(**base, **d); return d
''', '''        # AUTONOMIA-EXECUTIVA-V1: dono único do acompanhamento da tarefa (PRA, Sem Retorno, Fixer, executor, delegação).
        # Módulo ausente = comportamento vigente (off). Erro na reivindicação só ADIA no modo ativo.
        try:
            import isis_autonomia_executiva as _ae
        except Exception:
            _ae = None
        if tarefa_id and _ae is not None:
            try:
                _own = _ae.reivindicar_acompanhamento(tarefa_id, origem, agora=agora)
            except Exception as _e:
                _own = {"ok": _ae.modo() != "ativo", "dono": "verificação indisponível (" + type(_e).__name__ + ")"}
            if not _own.get("ok"):
                d = {"decisao": "ADIAR", "motivo": f"acompanhamento da tarefa #{tarefa_id} pertence a {_own.get('dono')}: sem cobrança paralela"}
                _log(**base, **d); return d
        d = {"decisao": "ENVIAR", "motivo": "sem evidência de resolução: follow-up pertinente"}
        _log(**base, **d); return d
'''),
])

# ------------------------------------------------------------------------------------------------ delegação
DELEGACAO = ("isis_delegation.py", [
    ('''        tmp.rename(ped)
''', '''        # AUTONOMIA-EXECUTIVA-V1 (AE-07): última revalidação da modalidade B antes de publicar o pedido ao gateway (também a cada
        # repetição interna). Só com concessão operacional em curso (ISIS_AE_CONCESSAO, gravada pelo remetente após o consumo); sem
        # ela nada muda. Recusa ou erro: retira o pedido ainda não publicado e devolve nada_enviado (recusa antes do transporte).
        if _os_se.environ.get("ISIS_AE_CONCESSAO"):
            try:
                import isis_autonomia_executiva as _ae_pub
                _ae_pr=_ae_pub.revalidar_pre_transporte(_os_se.environ["ISIS_AE_CONCESSAO"],_os_se.environ.get("ISIS_R1_ATTEMPT",""))
            except Exception as _e_pub:
                _ae_pr={"ok":False,"motivo":"revalidacao_indisponivel:"+type(_e_pub).__name__}
            if not _ae_pr.get("ok"):
                for pk in pks:
                    try:hub.cleanup_guard_permit(pk)
                    except Exception:pass
                try:tmp.unlink()
                except Exception:pass
                return False,{"bloqueado":"Revalidação da Autonomia Executiva recusou antes de publicar: "+str(_ae_pr.get("motivo"))[:160],
                              "codigo":"AE_REVALIDACAO_PRE_TRANSPORTE","nada_enviado":True}
        tmp.rename(ped)
'''),
    ('''def tick():
    db = load()
    changed = False
    for it in db["items"]:
        if it["status"] not in ACTIVE:
            continue
''', '''def tick():
    db = load()
    changed = False
    # AUTONOMIA-EXECUTIVA-V1 (AE-06): continuidade sem scheduler novo. A tarefa que ficou "em acompanhamento" porque o relato de
    # conclusão não tinha evidência é reavaliada a cada ciclo deste mesmo laço: com objetivo realizado (critério do catálogo),
    # encerra e só então anuncia; tarefa encerrada por outro caminho só perde a marca. Fora do modo ativo nada muda.
    try:
        import isis_autonomia_executiva as _ae_c
        _ae_ativo = _ae_c.modo() == "ativo"
    except Exception:
        _ae_c, _ae_ativo = None, False
    # Revisão da rodada 3 (EC-11): fora do modo ativo (off, observar, módulo ausente ou depois do rollback) a conferência não roda;
    # o relato pendente vai ao titular, com a tarefa aguardando a decisão dele, em vez de ficar órfão "em acompanhamento".
    # Segunda verificação (EVIDENCIA_CICLO-4): conclusão anunciada pela evidência conferida e desfeita depois pelo ciclo (resposta
    # posterior contradiz): a tarefa volta ao titular com o motivo e ele é avisado. Só tarefas que a própria AE fechou.
    if _ae_c is not None:
        try:
            _desfeitas_c = _ae_c.conclusoes_desfeitas()
        except Exception:
            _desfeitas_c = []
        for _tid_d, _mot_d in _desfeitas_c:
            try:
                _lida_d, _t_d = _ae_c._tarefa_lida(_tid_d)
            except Exception:
                _lida_d, _t_d = False, None
            if not _lida_d:
                continue
            if _t_d is not None and _ae_c.norm(_t_d.get("status")) in ("concluida", "concluido"):
                _ok_d, _out_d = panel("status", _tid_d, "aguardando_valmont", "A conclusão pela evidência conferida foi desfeita: resposta posterior contradiz a evidência. Decisão do Valmont.",
                                      "Valmont", "Decidir a tarefa reaberta", "Ler a resposta posterior e decidir se a tarefa continua ou encerra.", "-")
                if not _ok_d:
                    continue
                tell_valmont(f"⚠️ Tarefa #{_tid_d}: a conclusão pela evidência conferida foi desfeita. Uma resposta posterior contradiz a evidência. Reabri a tarefa para você decidir.",
                             f"ae-desfeita-{_tid_d}")
            try:
                _ae_c.marcar_conclusao_reaberta(_tid_d)
                audit(event="ae_conclusao_desfeita", task=_tid_d, motivo=str(_mot_d)[:80])
            except Exception:
                pass
    _ae_vistos = set()
    for it in db["items"]:
        if not (it.get("ae_conferir") and it["status"] == "concluido") or it["task_id"] in _ae_vistos:
            continue
        if any(x["task_id"] == it["task_id"] and x["status"] in ACTIVE for x in db["items"]):
            continue
        _ae_vistos.add(it["task_id"])
        _dec_c = None
        # Segunda verificação (EVIDENCIA_CICLO-7): a tarefa é lida em QUALQUER modo antes de qualquer decisão; tarefa já encerrada
        # só perde a marca (não é reaberta como aguardando_valmont). Falha de leitura mantém a marca.
        try:
            if _ae_c is not None:
                _lida_c, _t_c = _ae_c._tarefa_lida(it["task_id"])
            else:
                _t_c = task_get(it["task_id"])
                _lida_c = bool(_t_c)
        except Exception:
            _lida_c, _t_c = False, None
        if not _lida_c:
            continue  # EC-08: falha de leitura do Control não é tarefa encerrada; a marca fica e o próximo tick tenta de novo
        # Terceira verificação (EVIDENCIA_CICLO-7): mesma regra de tarefa encerrada do módulo (status, hidden_at ou completed_at).
        if _t_c is None or norm((_t_c or {}).get("status")) in ("concluida", "concluido", "cancelada", "cancelado", "arquivada") \\
                or (_t_c or {}).get("hidden_at") or (_t_c or {}).get("completed_at"):
            for x in db["items"]:
                if x["task_id"] == it["task_id"]:
                    x.pop("ae_conferir", None)
                    x.pop("ae_conferir_desde", None)
            changed = True
            continue
        if _ae_ativo:
            try:
                _dec_c = _ae_c.conferencia_da_delegacao(it["task_id"])["decisao"]
            except Exception:
                _dec_c = "conferir"
            if _dec_c == "concluir":
                # Terceira verificação (EVIDENCIA_CICLO-N1): a conclusão é registrada ANTES do fechamento e só com objetivo realizado
                # conferido de novo; falha do registro ou estágio que mudou = não fecha, não anuncia, a marca fica para o próximo tick.
                try:
                    _reg_c = _ae_c.registrar_conclusao_anunciada(it["task_id"])
                except Exception:
                    _reg_c = None
                # Quarta verificação (EVIDENCIA_CICLO-M1): registro que falha ou estágio que mudou não fecha nem anuncia, mas também não
                # prende a tarefa: segue como "conferir" e, passado CONFERIR_MAX_H, vai ao titular (o caminho do titular não usa o banco da AE).
                _dec_c = "concluir" if _reg_c == "objetivo_realizado" else "conferir"
            if _dec_c == "concluir":
                _ok_p, _out_p = panel("status", it["task_id"], "concluida", "Evidência do resultado conferida pela Ísis; partes delegadas concluídas.",
                                      "-", "-", "Nenhuma.", "-")
                if not _ok_p:
                    try:
                        _ae_c.cancelar_conclusao_anunciada(it["task_id"])
                    except Exception:
                        pass
                    continue
                # Sexta verificação (EC-R7-5 e R7-7): só a linha fechada pode depois ser lida como reabertura pelo titular.
                try:
                    _ae_c.marcar_conclusao_fechada(it["task_id"])
                except Exception:
                    pass
                # O ciclo pode ter desfeito a verificação durante a chamada ao painel: a linha já existia e foi marcada como desfeita.
                # Nesse caso não anuncia; o laço de conclusões desfeitas devolve a tarefa ao titular no próximo tick.
                try:
                    _vig_c = _ae_c.conclusao_vigente(it["task_id"])
                except Exception:
                    _vig_c = None
                if _vig_c is not False:
                    tell_valmont(f"✅ Evidência conferida: tarefa #{it['task_id']} concluída.", f"{it['id']}-{it['task_id']}-ok-conferido")
                for x in db["items"]:
                    if x["task_id"] == it["task_id"]:
                        x.pop("ae_conferir", None)
                        x.pop("ae_conferir_desde", None)
                audit(event="ae_conferido" if _vig_c is not False else "ae_conferido_desfeito_no_fechamento", id=it["id"])
                changed = True
                continue
            try:
                _desde_c = datetime.fromisoformat(str(it.get("ae_conferir_desde")))
                _velho_c = (datetime.now(_desde_c.tzinfo) - _desde_c).total_seconds() > 3600 * _ae_c.CONFERIR_MAX_H
            except Exception:
                _velho_c = False
            if _dec_c != "titular" and not _velho_c:
                continue
        # Ao titular: sem critério capaz de concluir, conferência vencida ou modo fora do ativo. Ninguém fecha a tarefa sozinho.
        _ok_p, _out_p = panel("status", it["task_id"], "aguardando_valmont", "Responsáveis relataram conclusão; não há evidência conferida pela Ísis. Decisão do Valmont.",
                              "Valmont", "Confirmar se a tarefa foi concluída", "Confirmar se o resultado relatado aconteceu e encerrar ou reabrir.", "-")
        if _ok_p:
            tell_valmont(f"🔔 Tarefa #{it['task_id']}: os responsáveis relataram conclusão, mas não consegui conferir a evidência do resultado. Confirme você se foi concluída.",
                         f"{it['id']}-{it['task_id']}-ok-titular")
            for x in db["items"]:
                if x["task_id"] == it["task_id"]:
                    x.pop("ae_conferir", None)
                    x.pop("ae_conferir_desde", None)
            audit(event="ae_conferir_ao_titular", id=it["id"], motivo=_dec_c or "modo_nao_ativo")
            changed = True
    for it in db["items"]:
        if it["status"] not in ACTIVE:
            continue
'''),
    ('''                    tell_valmont(f"✅ {it['vocativo']} concluiu: {resumo} (tarefa #{it['task_id']}).", f"{key}-ok")
''', '''                    # AUTONOMIA-EXECUTIVA-V1 (AE-06): relato de conclusão classificado por modelo não é evidência do resultado; a decisão vem
                    # ANTES de qualquer anúncio. Modo ativo: o titular só lê "concluiu" depois de conclusao_permitida; sem ela, lê "relatou
                    # conclusão, conferindo a evidência" e a tarefa fica marcada para a reavaliação do início do tick. Módulo ausente, off ou
                    # observar = texto, chave e ordem vigentes. Erro na verificação no modo ativo = não anuncia conclusão e não encerra.
                    try:
                        import isis_autonomia_executiva as _ae
                    except Exception:
                        _ae = None
                    # Revisão da rodada 3 (EC-11): sem missão vigente, sem ordem autenticada ou sem critério no catálogo, nada pode fechar
                    # sozinho; o titular lê na hora que precisa confirmar (não fica "conferindo" para sempre).
                    try:
                        _ae_dec = "concluir" if _ae is None or _ae.modo() != "ativo" else _ae.conferencia_da_delegacao(it["task_id"])["decisao"]
                        # Quarta verificação (EVIDENCIA_CICLO-N1): no modo ativo, mesmo com a evidência já conferida, o relato não anuncia
                        # nem fecha aqui. Vai para a marca de conferência, cujo laço registra a conclusão ANTES de fechar, confere de novo
                        # e só então anuncia (a mesma ordem para os dois caminhos).
                        if _ae is not None and _ae_dec == "concluir" and _ae.modo() == "ativo":
                            _ae_dec = "conferir"
                    except Exception:
                        _ae_dec = "conferir"
                    # Quinta verificação (EVIDENCIA_CICLO-R6-3): antes de marcar a conferência e pôr a tarefa em acompanhamento, a tarefa
                    # é lida (a mesma regra do laço de conferência). Encerrada pelo titular: não reabre, não marca e não registra conclusão.
                    # Falha de leitura: só marca; o painel não muda (o laço de conferência relê a tarefa antes de decidir).
                    # Sexta verificação (EC-R7-6): a mesma leitura vale para a decisão "titular": tarefa encerrada não volta a aguardar.
                    _ae_encerrada = _ae_sem_leitura = False
                    if _ae is not None and _ae_dec in ("conferir", "titular"):
                        try:
                            _lida_r, _t_r = _ae._tarefa_lida(it["task_id"])
                        except Exception:
                            _lida_r, _t_r = False, None
                        _ae_sem_leitura = not _lida_r and _ae_dec == "conferir"
                        _ae_encerrada = bool(_lida_r) and (_t_r is None or _ae.tarefa_encerrada(_t_r))
                    _ae_fecha = _ae_dec == "concluir"
                    if _ae_encerrada:
                        tell_valmont(f"ℹ️ {it['vocativo']} relatou conclusão: {resumo} (tarefa #{it['task_id']}). A tarefa já estava encerrada; não mexi nela.",
                                     f"{key}-ok-encerrada")
                    elif _ae_fecha:
                        tell_valmont(f"✅ {it['vocativo']} concluiu: {resumo} (tarefa #{it['task_id']}).", f"{key}-ok")
                    elif _ae_dec == "titular":
                        tell_valmont(f"🔔 {it['vocativo']} relatou conclusão: {resumo} (tarefa #{it['task_id']}). Não há critério homologado para eu conferir o resultado: confirme você se foi concluída.",
                                     f"{key}-ok-titular")
                    else:
                        it["ae_conferir"] = True
                        it["ae_conferir_desde"] = datetime.now().astimezone().isoformat(timespec="seconds")
                        tell_valmont(f"🔎 {it['vocativo']} relatou conclusão: {resumo} (tarefa #{it['task_id']}). Estou conferindo a evidência do resultado antes de dar como concluída.",
                                     f"{key}-ok-conferir")
'''),
    ('''                    if not rest:
                        panel("status", it["task_id"], "concluida", "Todas as partes delegadas concluídas (confirmado pelos responsáveis).",
                              "-", "-", "Nenhuma.", "-")
''', '''                    if not rest:
                        # AUTONOMIA-EXECUTIVA-V1: a mesma decisão (_ae_fecha, calculada acima) vale para o anúncio e para o fechamento.
                        if _ae_fecha:
                            # Só fora do modo ativo (módulo ausente, off ou observar): fechamento vigente, sem registro da AE.
                            panel("status", it["task_id"], "concluida", "Todas as partes delegadas concluídas (confirmado pelos responsáveis).",
                                  "-", "-", "Nenhuma.", "-")
                        elif _ae_encerrada or _ae_sem_leitura:
                            pass   # quinta e sexta verificações (R6-3, EC-R7-6): tarefa encerrada ou ilegível não é reaberta aqui
                        elif _ae_dec == "titular":
                            panel("status", it["task_id"], "aguardando_valmont", "Responsáveis relataram conclusão; não há critério homologado para a Ísis conferir. Decisão do Valmont.",
                                  "Valmont", "Confirmar se a tarefa foi concluída", "Confirmar se o resultado relatado aconteceu e encerrar ou reabrir.", "-")
                        else:
                            # Dono e motivo explícitos. O item já saiu de ACTIVE: a reavaliação do início do tick encerra quando houver prova.
                            panel("status", it["task_id"], "em_acompanhamento", "Responsáveis relataram conclusão; a Ísis confere a evidência do resultado antes de encerrar.",
                                  "Ísis", "Conferir a evidência do resultado relatado", "Conferir a evidência do resultado relatado e encerrar com prova.", "-")
'''),
])

# ------------------------------------------------------------------------------------------------ PRA
PRA = ("isis_pra.py", [
    ('''def guard_admission(task_id,source,act,expected_event,at=None):
''', '''def _ae_bloqueio(p,at=None):
    """AUTONOMIA-EXECUTIVA-V1: missão revogada, expirada ou entrega além do prazo de andamento bloqueia a etapa externa. Sem missão: comportamento anterior.
    Missão presente e verificação indisponível: bloqueia (fail-closed)."""
    m=p.get("missao")
    if not m:return None
    try:
        import isis_autonomia_executiva as _ae
        modo=_ae.modo()
        if modo=="off":return None
        r="missao_revogada" if m.get("revogacao",{}).get("revogada") else ("missao_expirada" if not dt(m.get("expira_em")) or dt(m["expira_em"])<=(at or now()) else None)
        # Revisão da rodada 3 (EC-09): entrega em andamento cuja ordem passou do prazo de andamento não vira cobrança comercial
        # na janela seguinte: a etapa externa para e o plano vai à revisão do titular.
        r=r or _ae.bloqueio_pra(p,at or now())
        if r and modo=="observar":
            _ae._audit("pra_bloqueio_observado",{"plano":p["id"],"motivo":r})
            return None
        return r
    except Exception:return "missao_verificacao_indisponivel"
def _ae_modo():
    try:
        import isis_autonomia_executiva as _ae
        return _ae.modo()
    except Exception:return "off"
def _fora_janela(p,at):
    """AUTONOMIA-EXECUTIVA-V1: janela PRA 08-20; a janela da missão (horas e dias) só estreita, nunca amplia por inferência.
    Só vale no modo ativo: em off e observar a missão é ignorada aqui (observar não muda o comportamento do PRA)."""
    j=(p.get("missao") or {}).get("janela_operacional") if _ae_modo()=="ativo" else None
    ini,fim=8,20
    if j:
        try:
            ini,fim=max(ini,int(j["inicio"])),min(fim,int(j["fim"]))
            if j.get("dias") is not None and at.weekday() not in [int(x) for x in j["dias"]]:return True
        except Exception:return True
    return not ini<=at.hour<fim
def _ae_aposentar(p):
    """AUTONOMIA-EXECUTIVA-V1: plano de tarefa encerrada sem tentativa incerta sai da carteira ativa (só no modo ativo)."""
    try:
        import isis_autonomia_executiva as _ae
        if _ae.modo()!="ativo":return False
    except Exception:return False
    return not any(a.get("status") in ("prepared","uncertain") for a in p["attempts"])
def _ae_ciclo(d,at):
    """AUTONOMIA-EXECUTIVA-V1 (AE-09): admissão da missão, retorno e evidência no próprio tick, sob a trava já segura (passa este
    módulo e d; não trava de novo). off: nada. Erro da AE nunca derruba o tick: fica no audit da AE e o PRA segue como antes."""
    try:
        import isis_autonomia_executiva as _ae
        if _ae.modo()=="off":return
        _ae.ciclo_pra(sys.modules[__name__],d,at)
    except Exception as e:
        try:
            import isis_autonomia_executiva as _ae
            _ae._audit("ciclo_pra_falhou",{"erro":type(e).__name__})
        except Exception:pass
def guard_admission(task_id,source,act,expected_event,at=None):
'''),
    ('''        intake_scan(d,at,tasks)
''', '''        intake_scan(d,at,tasks)
        _ae_ciclo(d,at)
'''),
    ('''    if not 8<=at.hour<20 and p["scope"]!="read_only" and len(p["attempts"])!=1:return "quiet_hours"
''', '''    if _ae_bloqueio(p,at):return "authorization_review"
    if _fora_janela(p,at) and p["scope"]!="read_only" and len(p["attempts"])!=1:return "quiet_hours"
'''),
    ('''and 0<=mins(at,dt(a["at"]))<=3 and (8<=at.hour<20 or p["scope"]=="read_only" or int(m[2])==1))''',
     '''and 0<=mins(at,dt(a["at"]))<=3 and (not _fora_janela(p,at) or p["scope"]=="read_only" or int(m[2])==1) and not _ae_bloqueio(p,at))'''),
    ('''            if not (8<=now().hour<20 or p["scope"]=="read_only" or a["stage"]==1):return {"ok":False}
''', '''            if not (not _fora_janela(p,now()) or p["scope"]=="read_only" or a["stage"]==1) or _ae_bloqueio(p):return {"ok":False}
'''),
    ('''        if v in ("closed_review","deadline_missed","exhausted","uncertain","reconcile_review","authorization_review") and p["state"]=="active":p["state"]="review"
''', '''        if v=="closed_review" and _ae_aposentar(p):
            p["state"]="retired";save(d);audit(d,p["id"],"retired",{"motivo":"tarefa_encerrada_sem_tentativa_incerta"},at);continue
        if v in ("closed_review","deadline_missed","exhausted","uncertain","reconcile_review","authorization_review") and p["state"]=="active":p["state"]="review"
'''),
    ('''    return f"PRA {p['id']} etapa {stage} ({STAGES[stage]}) tarefa #{p['task_id']}. Objetivo: {p['objective']}. Prazo: {p['deadline']}. Prova ({p['evidence_kind']}): {p['criterion']}. Escopo máximo: {scope}. {instructions[stage]}"+RULES
''', '''    m=p.get("missao") if _ae_modo()=="ativo" else None
    # AUTONOMIA-EXECUTIVA-V1: a missão não autoriza nada por si; comunicação a terceiro só com prévia aprovada ou concessão operacional.
    mb=(" Missão "+m["id"]+": executor "+str(m.get("executor_atual"))+", próxima revisão "+str(m.get("proxima_revisao"))+". Mensagem a terceiro só com prévia aprovada pelo titular ou concessão operacional emitida por isis_autonomia_executiva.py conceder; nunca apresente a missão como aprovação do titular.") if m else ""
    return f"PRA {p['id']} etapa {stage} ({STAGES[stage]}) tarefa #{p['task_id']}. Objetivo: {p['objective']}. Prazo: {p['deadline']}. Prova ({p['evidence_kind']}): {p['criterion']}. Escopo máximo: {scope}. {instructions[stage]}"+RULES+mb
'''),
])

ALVOS = {"r1": R1, "remetente": REMETENTE, "atencao": ATENCAO, "precheck": PRECHECK, "delegacao": DELEGACAO, "pra": PRA}


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def aplicar(pasta, nome, hunks, verificar=False):
    path = os.path.join(pasta, nome)
    t = open(path, encoding="utf-8").read()
    if MARCA in t:
        return {"arquivo": nome, "estado": "ja_aplicado", "sha256": sha(path)}
    for i, (ancora, _novo) in enumerate(hunks):
        n = t.count(ancora)
        if n != 1:
            return {"arquivo": nome, "estado": "ERRO", "erro": f"âncora {i} encontrada {n}x (esperado 1); nada alterado", "trecho": ancora[:90]}
    if verificar:
        return {"arquivo": nome, "estado": "ancoras_ok"}
    novo = t
    for ancora, trecho in hunks:
        novo = novo.replace(ancora, trecho)
    compile(novo, path, "exec")
    if any(ch in h[1] for h in hunks for ch in ("\u2014", "\u2013")):
        return {"arquivo": nome, "estado": "ERRO", "erro": "travessão no trecho novo"}
    antes = sha(path)
    shutil.copy2(path, path + BAK)
    tmp = path + ".tmp-ae-v1"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(novo)
    shutil.copymode(path, tmp)
    os.replace(tmp, path)
    return {"arquivo": nome, "estado": "aplicado", "sha256_antes": antes, "sha256_depois": sha(path)}


def reverter(pasta, nome):
    path = os.path.join(pasta, nome)
    if not os.path.exists(path + BAK):
        return {"arquivo": nome, "estado": "sem_backup"}
    shutil.copy2(path + BAK, path)
    return {"arquivo": nome, "estado": "revertido", "sha256": sha(path)}


def main():
    import json
    a = argparse.ArgumentParser()
    a.add_argument("--dir", required=True)
    a.add_argument("--so", default=",".join(ALVOS))
    a.add_argument("--reverter", action="store_true")
    a.add_argument("--verificar", action="store_true", help="só confere as âncoras, sem alterar")
    n = a.parse_args()
    out = []
    for k in n.so.split(","):
        nome, hunks = ALVOS[k]
        out.append(reverter(n.dir, nome) if n.reverter else aplicar(n.dir, nome, hunks, verificar=n.verificar))
    print(json.dumps(out, ensure_ascii=False, indent=1))
    sys.exit(1 if any(x["estado"] == "ERRO" for x in out) else 0)


if __name__ == "__main__":
    main()
