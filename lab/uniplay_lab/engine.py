"""Motor operacional Uniplay + Isis (laboratorio). Implementa os fluxos das decisoes D01-D23.

Principios:
  - Estados de cliente, teste, pagamento, conta e entrega separados.
  - Toda acao externa (simulada) passa por chave idempotente persistida.
  - Estado reconferido imediatamente antes de enviar e antes de efetivar.
  - Nada e marcado pago/ativo/entregue sem a confirmacao correspondente (simulada) registrada.
  - Segredos (senha de teste) so em memoria; nunca em base, log, outbox ou tarefa."""
import json
import re
from datetime import timedelta

from . import compat, policy
from .core import iso, parse, h, new_id, redact
from .guard import check_destino

# estados do cliente (plano V1.0, evento #87554)
INTERESSE, COMPATIBILIDADE, APTO = "INTERESSE", "COMPATIBILIDADE", "APTO"
AGUARDANDO_GERACAO, TESTE_ATIVO, TESTE_EXPIRADO = "AGUARDANDO_GERACAO", "TESTE_ATIVO", "TESTE_EXPIRADO"
AGUARDANDO_PIX, AGUARDANDO_CONF = "AGUARDANDO_PIX", "AGUARDANDO_CONFIRMACAO_VALMONT"
ATIVACAO_PENDENTE, ATIVO, RENOVACAO_PENDENTE, VENCIDO = "ATIVACAO_PENDENTE", "ATIVO", "RENOVACAO_PENDENTE", "VENCIDO"
DESISTIU, CANCELADO, INCOMPATIVEL, INTERVENCAO = "DESISTIU", "CANCELADO", "INCOMPATIVEL", "INTERVENCAO_NECESSARIA"
PENDENTE_ROTA = "PENDENTE_ROTA"

PAI = "#2798"


class Motor:
    def __init__(self, ctx):
        self.ctx = ctx
        self.db, self.clock, self.ev, self.idem = ctx.db, ctx.clock, ctx.ev, ctx.idem
        self.wa, self.push, self.ctl, self.panel = ctx.wa, ctx.push, ctx.ctl, ctx.panel
        self._segredos = {}  # memoria efemera: perdida em reinicio (intencional)

    # ------------------------------------------------------------ utilidades
    def now(self):
        return self.clock.now()

    def cli(self, cid):
        return self.db.one("SELECT * FROM clientes WHERE id=?", (cid,))

    def _estado(self, cid, novo, regra=None, **det):
        c = self.cli(cid)
        ant = c["estado"] if c else None
        if ant == novo:
            return
        self.db.x("UPDATE clientes SET estado=? WHERE id=?", (novo, cid))
        self.ev.log("transicao", cid, ant, novo, regra, **det)

    def _conversa_ativa(self, cid):
        c = self.cli(cid)
        u = parse(c["ultimo_contato_in"]) if c and c["ultimo_contato_in"] else None
        return bool(u and (self.now() - u).total_seconds() <= policy.CONVERSA_ATIVA_S)

    def _task_ext(self, cid):
        return f"uniplay-lab-atendimento-{cid}"

    # ------------------------------------------------------------ qualificacao
    def registrar_interessado(self, cid, nome, vinculo, rota, indicado_por=None, rota_status="validada"):
        check_destino(rota)  # rota real => EgressBlocked
        rota_norm = re.sub(r"\D", "", rota) or rota
        with self.db.tx() as c:
            c.execute("INSERT OR IGNORE INTO clientes(id,nome,vinculo,indicado_por,rota,rota_norm,rota_status,estado,criado_em,"
                      "ultimo_contato_in) VALUES(?,?,?,?,?,?,?,?,?,?)",
                      (cid, nome, vinculo, indicado_por, rota, rota_norm, rota_status, INTERESSE, iso(self.now()),
                       iso(self.now())))
        self.ctl.criar_tarefa(self._task_ext(cid), f"Uniplay LAB | atendimento {cid}", self.now() + timedelta(days=1))
        self.ev.log("interessado", cid, None, INTERESSE, "D05", vinculo=vinculo, rota_status=rota_status)
        if rota_status != "validada":
            self._estado(cid, PENDENTE_ROTA, "governanca_rota", motivo=rota_status)
        return self.cli(cid)

    def contato_recebido(self, cid, texto=""):
        self.db.x("UPDATE clientes SET ultimo_contato_in=? WHERE id=?", (iso(self.now()), cid))
        self.ev.log("mensagem_recebida", cid, tamanho=len(texto))

    def cotar(self, cid, plano):
        c = self.cli(cid)
        r = policy.cotacao(c["vinculo"], c["indicado_por"], plano)
        self.ev.log("cotacao", cid, regra=r.get("regra", "D05"), plano=plano, resultado=r)
        return r

    def definir_plano(self, cid, plano):
        r = self.cotar(cid, plano)
        if r["ok"]:
            self.db.x("UPDATE clientes SET plano=? WHERE id=?", (plano, cid))
        return r

    # ------------------------------------------------------------ compatibilidade
    def avaliar_aparelho(self, cid, aparelho, idx=0):
        r = compat.avaliar(aparelho)
        conta_id = f"{cid}-C{idx}"
        with self.db.tx() as c:
            c.execute("INSERT OR IGNORE INTO contas(id,cliente_id,idx,status) VALUES(?,?,?,?)",
                      (conta_id, cid, idx, "AVALIACAO"))
            c.execute("UPDATE contas SET modalidade=?, app=?, aparelho=?, status=? WHERE id=?",
                      (r.get("modalidade"), r.get("app"), aparelho.get("sistema"), r["status"], conta_id))
        self.ev.log("compatibilidade", cid, regra="D06", conta=conta_id, resultado=r)
        if idx == 0 and self.cli(cid)["estado"] in (INTERESSE, COMPATIBILIDADE):
            self._estado(cid, {"APTO": APTO, "INCOMPATIVEL": INCOMPATIVEL}.get(r["status"], COMPATIBILIDADE), "D06")
        return r

    def registrar_foto_mac(self, cid, foto, idx=0):
        conta = self.db.one("SELECT * FROM contas WHERE cliente_id=? AND idx=?", (cid, idx))
        r = compat.validar_foto_mac(foto, conta["app"] or "")
        if r["ok"]:
            ref = "MACREF-" + h(foto["mac"], 12)  # so referencia; MAC integral nunca persiste
            self.db.x("UPDATE contas SET mac_ref=? WHERE id=?", (ref, conta["id"]))
            r["mac_ref"] = ref
            r["foto_ref"] = foto.get("ref")
        self.ev.log("foto_mac", cid, regra="D06", conta=conta["id"], resultado=r)
        return r

    # ------------------------------------------------------------ alertas (Pushover simulado)
    def alertar(self, idem, tipo, texto, cid=None):
        aid = new_id("ALR")
        with self.db.tx() as c:
            if c.execute("SELECT 1 FROM alertas WHERE idem=?", (idem,)).fetchone():
                dup = True
            else:
                dup = False
                c.execute("INSERT INTO alertas(id,idem,tipo,texto,status,criado_em) VALUES(?,?,?,?,?,?)",
                          (aid, idem, tipo, redact(texto), "PENDENTE", iso(self.now())))
        if dup:
            self.ev.log("alerta_duplicado_suprimido", cid, idem=idem, tipo_alerta=tipo)
            return {"duplicado": True}
        return self._despachar_alerta(self.db.one("SELECT * FROM alertas WHERE idem=?", (idem,)), cid)

    def _despachar_alerta(self, a, cid=None):
        r = self.push.enviar(a["idem"], a["texto"])
        st = "SIMULADO" if r["ok"] else "FALHA"
        self.db.x("UPDATE alertas SET status=?, recibo=?, tentativas=tentativas+1 WHERE id=?",
                             (st, r.get("recibo"), a["id"]))
        self.ev.log("alerta_pushover_simulado" if r["ok"] else "alerta_falha", cid, idem=a["idem"],
                    tipo_alerta=a["tipo"], status=st)
        return r

    # ------------------------------------------------------------ envio WhatsApp/R1 simulado
    PRECONDICOES = {}

    def enviar(self, cid, tipo, texto, idem, precondicao=None, segredo=None, ref=None):
        c = self.cli(cid)
        if c["opt_out"] and tipo not in ("credenciais", "resposta"):
            self.ev.log("envio_suprimido", cid, idem=idem, motivo="opt_out", tipo_msg=tipo)
            return {"status": "SUPRIMIDA", "motivo": "opt_out"}
        destino = check_destino(c["rota"])
        proibidas = policy.checar_promessas(texto)
        if proibidas:
            self.ev.log("envio_bloqueado_promessa", cid, idem=idem, termos=proibidas)
            return {"status": "BLOQUEADA_PROMESSA", "termos": proibidas}
        red = texto.replace(segredo, "[CREDENCIAL_REDIGIDA]") if segredo else texto
        red = redact(red)
        mid = new_id("MSG")
        with self.db.tx() as cx:
            ex = cx.execute("SELECT * FROM outbox WHERE idem=?", (idem,)).fetchone()
            if ex:
                ex = dict(ex)
            else:
                cx.execute("INSERT INTO outbox(id,idem,cliente_id,destino,tipo,texto_redigido,texto_hash,status,criado_em,"
                           "precondicao,ref) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                           (mid, idem, cid, destino, tipo, red, h(texto, 16), "PENDENTE", iso(self.now()),
                            precondicao, ref))
        if ex:
            self.ev.log("envio_duplicado_suprimido", cid, idem=idem, status_existente=ex["status"])
            return {"status": ex["status"], "duplicado": True, "id": ex["id"]}
        if segredo:
            self._segredos[mid] = (texto, segredo)
        else:
            self._segredos[mid] = (texto, None)
        if policy.em_janela_noturna(self.now()) and not self._conversa_ativa(cid):
            lib = policy.proxima_abertura(self.now())
            self.db.x("UPDATE outbox SET status='RETIDA', liberar_em=? WHERE id=?", (iso(lib), mid))
            self.ev.log("envio_retido_janela", cid, idem=idem, liberar_em=iso(lib), tipo_msg=tipo)
            return {"status": "RETIDA", "liberar_em": iso(lib), "id": mid}
        return self._despachar(self.db.one("SELECT * FROM outbox WHERE id=?", (mid,)))

    def _precondicao_ok(self, row):
        nome = row["precondicao"]
        if not nome:
            return True, None
        c = self.cli(row["cliente_id"])
        if c["cancelado"] and nome in ("followup", "renovacao"):
            return False, "cancelado"
        if c["opt_out"]:
            return False, "opt_out"
        if nome == "followup":
            return self._followup_elegivel(row["cliente_id"])
        if nome == "renovacao":
            return self._renovacao_elegivel(row["cliente_id"], row["ref"])
        return True, None

    def _despachar(self, row):
        cid = row["cliente_id"]
        ok, motivo = self._precondicao_ok(row)
        if not ok:
            self.db.x("UPDATE outbox SET status='SUPRIMIDA' WHERE id=? AND status IN ('PENDENTE','RETIDA','FALHA')",
                      (row["id"],))
            self.ev.log("envio_suprimido", cid, idem=row["idem"], motivo=motivo, tipo_msg=row["tipo"])
            return {"status": "SUPRIMIDA", "motivo": motivo}
        texto, segredo = self._segredos.get(row["id"], (None, None))
        if texto is None:
            if "[CREDENCIAL_REDIGIDA]" in (row["texto_redigido"] or ""):
                self.db.x("UPDATE outbox SET status='INTERVENCAO' WHERE id=?", (row["id"],))
                self.ev.log("envio_intervencao", cid, idem=row["idem"], motivo="credencial_perdida_no_reinicio")
                return {"status": "INTERVENCAO", "motivo": "credencial_perdida_no_reinicio"}
            texto = row["texto_redigido"]
        cur = self.db.x("UPDATE outbox SET status='ENVIANDO', tentativas=tentativas+1 WHERE id=? AND "
                        "status IN ('PENDENTE','RETIDA','FALHA')", (row["id"],))
        if cur.rowcount != 1:  # outro despachante ja pegou esta mensagem: nao enviar de novo
            self.ev.log("despacho_concorrente_ignorado", cid, idem=row["idem"])
            return {"status": "EM_OUTRO_DESPACHO", "id": row["id"]}
        try:
            p = self.wa.previa(row["destino"], texto)
            self.db.x("UPDATE outbox SET aprovacao_id=? WHERE id=?", (p["r1_aprovacao_id"], row["id"]))
            r = self.wa.confirmar(row["destino"], texto, p["r1_aprovacao_id"])
        except TimeoutError as e:
            r = {"ok": False, "veredito": "SIMULADO_FALHA", "motivo": f"timeout: {e}"}
        st = {"SIMULADO_ENTREGUE": "SIMULADO_ENTREGUE", "SIMULADO_FALHA": "FALHA",
              "BLOQUEADO_R1": "BLOQUEADA_R1"}[r["veredito"]]
        tent = self.db.one("SELECT tentativas FROM outbox WHERE id=?", (row["id"],))["tentativas"]
        if st == "FALHA" and tent >= policy.MAX_TENTATIVAS_ENVIO:
            st = "INTERVENCAO"
        self.db.x("UPDATE outbox SET status=?, recibo=? WHERE id=?",
                             (st, r.get("message_id") or r.get("motivo"), row["id"]))
        self.ev.log("envio_resultado", cid, idem=row["idem"], tipo_msg=row["tipo"], veredito=r["veredito"],
                    status=st, tentativa=tent, motivo=r.get("motivo"))
        if st == "SIMULADO_ENTREGUE":
            self._segredos.pop(row["id"], None)
            self._pos_entrega(row)
        return {"status": st, "veredito": r["veredito"], "id": row["id"]}

    def _pos_entrega(self, row):
        if row["tipo"] == "credenciais":
            self.db.x("UPDATE testes SET entregue_em=?, status=CASE WHEN status='GERADO' THEN 'ENTREGUE' "
                                 "ELSE status END WHERE cliente_id=?", (iso(self.now()), row["cliente_id"]))
        if row["tipo"] == "followup":
            self.db.x("UPDATE testes SET followup='enviado' WHERE cliente_id=?", (row["cliente_id"],))

    # ------------------------------------------------------------ teste unico de 6h
    def solicitar_teste(self, cid, pronto, disponivel=True):
        c = self.cli(cid)
        conta = self.db.one("SELECT * FROM contas WHERE cliente_id=? AND idx=0", (cid,))
        if c["rota_status"] != "validada":
            self.ev.log("teste_bloqueado", cid, regra="governanca_rota", motivo="rota_nao_validada")
            return {"ok": False, "motivo": "rota_nao_validada"}
        # D04: teste unico - cliente, rota normalizada e identificador do aparelho
        ant = self.db.q("SELECT * FROM testes WHERE cliente_id=? OR rota_norm=? OR (mac_ref IS NOT NULL AND mac_ref=?)",
                        (cid, c["rota_norm"], (conta or {}).get("mac_ref") or "-"))
        if ant:
            mesmo = any(t["cliente_id"] == cid or t["rota_norm"] == c["rota_norm"] for t in ant)
            motivo = "teste_ja_usado" if mesmo else "aparelho_ja_testado_ambiguidade_manual"
            self.ev.log("teste_negado", cid, regra="D04", motivo=motivo, testes_anteriores=len(ant))
            if not mesmo:
                self.alertar(f"ambig-teste:{cid}", "ambiguidade_teste",
                             f"LAB {PAI}: {cid} pediu teste; aparelho {(conta or {}).get('mac_ref')} ja teve teste com outro cliente. "
                             "Analise manual.", cid)
                self._estado(cid, INTERVENCAO, "D04", motivo=motivo)
            return {"ok": False, "motivo": motivo, "resposta": policy.RESPOSTAS["teste_unico"] if mesmo else None}
        if not conta or conta["status"] != "APTO":
            motivo = "aparelho_nao_confirmado" if conta and conta["status"] in ("NAO_CONFIRMADO", "VERIFICAR") \
                else "aparelho_incompativel_ou_nao_avaliado"
            self.ev.log("teste_bloqueado", cid, regra="D06", motivo=motivo)
            return {"ok": False, "motivo": motivo}
        ref_app = compat.REF_IPTV.get((conta["app"] or "").split(" ")[0].lower(), {})
        if conta["modalidade"] == "IPTV" and ref_app.get("acesso") == "mac_no_app" and not conta["mac_ref"]:
            self.ev.log("teste_bloqueado", cid, regra="D06", motivo="falta_foto_mac_do_app")
            return {"ok": False, "motivo": "falta_foto_mac_do_app"}
        if not (pronto and disponivel):  # D03: combinar momento com app instalado
            self.ev.log("teste_aguardando_prontidao", cid, regra="D03", pronto=pronto, disponivel=disponivel)
            return {"ok": False, "motivo": "aguardando_prontidao"}
        tid = new_id("TST")
        try:
            with self.db.tx() as cx:
                cx.execute("INSERT INTO testes(id,cliente_id,conta_id,rota_norm,mac_ref,status,solicitado_em) "
                           "VALUES(?,?,?,?,?,?,?)", (tid, cid, conta["id"], c["rota_norm"], conta["mac_ref"],
                                                      "SOLICITADO", iso(self.now())))
        except Exception:  # UNIQUE(cliente_id): pedido concorrente
            self.ev.log("teste_solicitacao_duplicada", cid, regra="D04")
            return {"ok": False, "motivo": "solicitacao_duplicada"}
        self.alertar(f"teste:{cid}", "gerar_teste",
                     f"LAB {PAI}: gerar teste 6h para {cid} | {conta['modalidade']} {conta['app']} | "
                     f"aparelho {conta['aparelho']} | foto {conta['mac_ref'] or 'n/a'}", cid)
        self._estado(cid, AGUARDANDO_GERACAO, "D03/D12")
        return {"ok": True, "teste_id": tid}

    # operacoes no painel (simulado) com idempotencia e reconciliacao
    def _op(self, idem, tipo, cid, conta_id, chamada, payload=None):
        oid = new_id("OP")
        with self.db.tx() as cx:
            ex = cx.execute("SELECT * FROM ops WHERE idem=?", (idem,)).fetchone()
            if not ex:
                cx.execute("INSERT INTO ops(id,idem,tipo,cliente_id,conta_id,status,payload,criado_em,atualizado_em)"
                           " VALUES(?,?,?,?,?,?,?,?,?)", (oid, idem, tipo, cid, conta_id, "PENDENTE",
                                                         json.dumps(payload or {}), iso(self.now()), iso(self.now())))
        if ex:
            ex = dict(ex)
            self.ev.log("op_duplicada_suprimida", cid, idem=idem, status_existente=ex["status"])
            return {"duplicada": True, "status": ex["status"],
                    "resultado": json.loads(ex["resultado"]) if ex["resultado"] else None}
        self.ev.log("op_iniciada", cid, idem=idem, tipo_op=tipo)
        try:
            r = chamada()
        except TimeoutError as e:
            self._op_fim(idem, "INCERTA", {"erro": str(e)}, cid)
            return {"status": "INCERTA"}
        # ConnectionAbortedError (queda) propaga: op fica PENDENTE, como num processo que morreu
        if r.get("ok") is True:
            self._op_fim(idem, "CONCLUIDA", r, cid)
            return {"status": "CONCLUIDA", "resultado": r}
        if r.get("ok") is None:
            self._op_fim(idem, "INCERTA", r, cid)
            return {"status": "INCERTA"}
        self._op_fim(idem, "FALHA", r, cid)
        return {"status": "FALHA", "resultado": r}

    def _op_fim(self, idem, status, r, cid):
        self.db.x("UPDATE ops SET status=?, resultado=?, atualizado_em=? WHERE idem=?",
                             (status, json.dumps(redact({k: v for k, v in r.items() if k != "senha"}), ensure_ascii=False),
                              iso(self.now()), idem))
        self.ev.log("op_" + status.lower(), cid, idem=idem)

    def gerar_teste(self, cid):
        """Executado somente apos Valmont autorizar a geracao (resposta ao alerta)."""
        t = self.db.one("SELECT * FROM testes WHERE cliente_id=?", (cid,))
        if not t or t["status"] != "SOLICITADO":
            self.ev.log("geracao_recusada", cid, regra="D04", motivo="sem_solicitacao_pendente",
                        status=t["status"] if t else None)
            return {"ok": False, "motivo": "sem_solicitacao_pendente"}
        conta = self.db.one("SELECT * FROM contas WHERE id=?", (t["conta_id"],))
        holder = {}

        def chamada():
            r = self.panel.gerar_teste(conta["modalidade"], conta["mac_ref"], nota=f"teste:{cid}")
            holder.update(r)
            return r
        res = self._op(f"gerar_teste:{cid}", "gerar_teste", cid, conta["id"], chamada)
        if res.get("status") == "CONCLUIDA" and not res.get("duplicada"):
            return self._registrar_geracao(cid, holder)
        return {"ok": False, **res}

    def _registrar_geracao(self, cid, r, segredo_disponivel=True):
        gerado = parse(r["gerado_em"])
        expira = gerado + timedelta(hours=policy.TESTE_HORAS)  # D03/D14: +6h da geracao real
        with self.db.tx() as cx:
            cx.execute("UPDATE testes SET status='GERADO', gerado_em=?, expira_em=?, usuario=? WHERE cliente_id=?",
                       (iso(gerado), iso(expira), r["usuario"], cid))
            cx.execute("UPDATE contas SET usuario=?, status='TESTE' WHERE cliente_id=? AND idx=0", (r["usuario"], cid))
        if segredo_disponivel and r.get("senha"):
            self._segredos[f"cred:{cid}"] = r["senha"]
        ctl = self.ctl.criar_tarefa(f"uniplay-lab-teste-{cid}", f"Uniplay LAB | teste {cid} vence {iso(expira)}", expira)
        self.ev.log("teste_gerado", cid, None, None, "D03/D14", usuario=r["usuario"], gerado_em=iso(gerado),
                    expira_em=iso(expira), tarefa_acompanhamento=ctl)
        self._estado(cid, TESTE_ATIVO, "D14")
        return {"ok": True, "usuario": r["usuario"], "gerado_em": iso(gerado), "expira_em": iso(expira)}

    def entregar_credenciais(self, cid):
        t = self.db.one("SELECT * FROM testes WHERE cliente_id=?", (cid,))
        if not t or t["status"] not in ("GERADO",):
            return {"ok": False, "motivo": "teste_nao_gerado_ou_ja_entregue"}
        expira = parse(t["expira_em"])
        agora = self.now()
        if agora >= expira:
            self.db.x("UPDATE testes SET status='EXPIRADO' WHERE id=?", (t["id"],))
            self.ev.log("entrega_cancelada_teste_vencido", cid, regra="D04", expira_em=t["expira_em"])
            self._estado(cid, TESTE_EXPIRADO, "D04")
            return {"ok": False, "motivo": "teste_venceu_antes_da_entrega", "novo_teste": False}
        senha = self._segredos.get(f"cred:{cid}")
        if not senha:
            self.ev.log("entrega_intervencao", cid, motivo="credencial_indisponivel_pedir_a_valmont")
            self.alertar(f"cred-reemitir:{cid}", "credencial_indisponivel",
                         f"LAB {PAI}: credencial do teste de {cid} ({t['usuario']}) nao esta disponivel; informar novamente.", cid)
            return {"ok": False, "motivo": "credencial_indisponivel"}
        resto = expira - agora
        hh, mm = int(resto.total_seconds() // 3600), int(resto.total_seconds() % 3600 // 60)
        texto = (f"Seu teste Uniplay esta liberado. Usuario: {t['usuario']} | Senha: {senha}. "
                 f"Ele vale ate {expira.strftime('%H:%M de %d/%m')} (6 horas contadas da geracao, as "
                 f"{parse(t['gerado_em']).strftime('%H:%M')}). Restam {hh}h{mm:02d}.")
        r = self.enviar(cid, "credenciais", texto, f"cred:{t['id']}", segredo=senha)
        if r["status"] == "SIMULADO_ENTREGUE":
            self._segredos.pop(f"cred:{cid}", None)
        self.ev.log("credenciais_entrega", cid, regra="D03/D14", status=r["status"], restante=f"{hh}h{mm:02d}",
                    expira_em=t["expira_em"])
        return {**r, "restante": f"{hh}h{mm:02d}", "expira_em": t["expira_em"]}

    def _followup_elegivel(self, cid):
        c = self.cli(cid)
        if c["cancelado"]:
            return False, "cancelado"
        if c["desistiu"]:
            return False, "desistiu"
        if c["opt_out"]:
            return False, "pediu_silencio"
        if c["atendimento_aberto"]:
            return False, "atendimento_aberto"
        if self.db.one("SELECT 1 x FROM pagamentos WHERE cliente_id=? AND status IN "
                       "('AGUARDANDO_CONFIRMACAO_VALMONT','CONFIRMADO','ATIVADO','DIVERGENTE')", (cid,)):
            return False, "contratou_ou_pagamento_em_analise"
        return True, None

    def _renovacao_elegivel(self, cid, ciclo):
        if self.db.one("SELECT 1 x FROM pagamentos WHERE cliente_id=? AND ciclo=? AND status IN "
                       "('AGUARDANDO_CONFIRMACAO_VALMONT','CONFIRMADO','ATIVADO')", (cid, ciclo)):
            return False, "ja_pago_ou_em_confirmacao"
        c = self.cli(cid)
        if c["estado"] not in (ATIVO, RENOVACAO_PENDENTE):
            return False, f"estado_{c['estado']}"
        venc = self._vencimento_pagador(cid)
        if not venc or venc.date().isoformat() != ciclo:
            return False, "vigencia_alterada"
        return True, None

    def _vencimento_pagador(self, cid):
        r = self.db.one("SELECT MIN(vigencia_ate) v FROM contas WHERE cliente_id=? AND status='ATIVA'", (cid,))
        return parse(r["v"]) if r and r["v"] else None

    # ------------------------------------------------------------ relogio: vencimentos e agendamentos
    def tick(self):
        agora = self.now()
        out = {"liberadas": 0, "reenvios": 0, "expirados": 0, "followups": 0, "lembretes": 0}
        if not policy.em_janela_noturna(agora):
            for row in self.db.q("SELECT * FROM outbox WHERE status='RETIDA' AND liberar_em<=?", (iso(agora),)):
                self._despachar(row); out["liberadas"] += 1
        for row in self.db.q("SELECT * FROM outbox WHERE status='FALHA' AND tentativas<?", (policy.MAX_TENTATIVAS_ENVIO,)):
            if policy.em_janela_noturna(agora) and not self._conversa_ativa(row["cliente_id"]):
                continue
            self._despachar(row); out["reenvios"] += 1
        for a in self.db.q("SELECT * FROM alertas WHERE status='FALHA' AND tentativas<3"):
            self._despachar_alerta(a)
        for t in self.db.q("SELECT * FROM testes WHERE status IN ('GERADO','ENTREGUE') AND expira_em<=?", (iso(agora),)):
            self.db.x("UPDATE testes SET status='EXPIRADO' WHERE id=?", (t["id"],))
            out["expirados"] += 1
            self.ev.log("teste_expirado", t["cliente_id"], regra="D03", expira_em=t["expira_em"])
            if self.cli(t["cliente_id"])["estado"] == TESTE_ATIVO:
                self._estado(t["cliente_id"], TESTE_EXPIRADO, "D03")
        for t in self.db.q("SELECT * FROM testes WHERE status='EXPIRADO' AND followup='pendente' AND gerado_em IS NOT NULL"):
            ok, motivo = self._followup_elegivel(t["cliente_id"])
            if not ok:
                self.db.x("UPDATE testes SET followup=? WHERE id=?", (f"suprimido:{motivo}", t["id"]))
                self.ev.log("followup_suprimido", t["cliente_id"], regra="D14", motivo=motivo)
                continue
            self.db.x("UPDATE testes SET followup='agendado' WHERE id=?", (t["id"],))
            self.enviar(t["cliente_id"], "followup", policy.RESPOSTAS["retorno_pos_teste"], f"followup:{t['id']}",
                        precondicao="followup")
            out["followups"] += 1
        if agora.hour >= policy.JANELA_FIM and not policy.em_janela_noturna(agora):
            for c in self.db.q("SELECT * FROM clientes WHERE estado IN (?,?) AND cancelado=0", (ATIVO, RENOVACAO_PENDENTE)):
                venc = self._vencimento_pagador(c["id"])
                if venc and venc.date() == agora.date():  # D15: so no dia do vencimento
                    ciclo = venc.date().isoformat()
                    self.enviar(c["id"], "lembrete", policy.RESPOSTAS["lembrete_renovacao"], f"renov:{c['id']}:{ciclo}",
                                precondicao="renovacao", ref=ciclo)
                    out["lembretes"] += 1
        for c in self.db.q("SELECT * FROM clientes WHERE estado IN (?,?)", (ATIVO, RENOVACAO_PENDENTE)):
            venc = self._vencimento_pagador(c["id"])
            if venc and venc <= agora:
                self.db.x("UPDATE contas SET status='VENCIDA' WHERE cliente_id=? AND status='ATIVA'", (c["id"],))
                self._estado(c["id"], VENCIDO, "D10", vigencia_ate=iso(venc))
        self.reconciliar_ops()
        return out

    # ------------------------------------------------------------ Pix (comprovante ficticio)
    def receber_comprovante(self, cid, comp):
        c = self.cli(cid)
        if comp is None:
            self.ev.log("comprovante_ausente", cid, regra="D16")
            return {"ok": False, "motivo": "comprovante_ausente", "acao": "pedir_comprovante"}
        if not comp.get("simulacao"):
            self.ev.log("comprovante_recusado", cid, motivo="nao_marcado_simulacao")
            return {"ok": False, "motivo": "lab_aceita_so_comprovante_ficticio"}
        ref = "PIXREF-" + h(comp["id"], 12)
        plano = comp.get("plano") or c["plano"] or "individual"
        cot = policy.cotacao(c["vinculo"], c["indicado_por"], plano)
        tipo = {ATIVO: "renovacao", RENOVACAO_PENDENTE: "renovacao", VENCIDO: "reativacao"}.get(c["estado"], "contratacao")
        venc = self._vencimento_pagador(cid)
        ciclo = venc.date().isoformat() if tipo == "renovacao" and venc else None
        if not cot["ok"]:
            status, motivo = "DIVERGENTE", cot["motivo"]
        elif comp.get("parcial") or comp["valor_centavos"] != cot["centavos"]:
            status, motivo = "DIVERGENTE", "valor_divergente_ou_parcial"
        elif not comp.get("legivel", True):
            status, motivo = "DIVERGENTE", "ilegivel"
        else:
            status, motivo = "AGUARDANDO_CONFIRMACAO_VALMONT", None
        pid = new_id("PAG")
        try:
            with self.db.tx() as cx:
                cx.execute("INSERT INTO pagamentos(id,cliente_id,comprovante_ref,valor_centavos,plano,recebido_em,status,tipo,ciclo)"
                           " VALUES(?,?,?,?,?,?,?,?,?)", (pid, cid, ref, comp["valor_centavos"], plano, iso(self.now()),
                                                         status, tipo, ciclo))
        except Exception:
            self.ev.log("comprovante_duplicado", cid, regra="D16", ref=ref)
            return {"ok": False, "motivo": "comprovante_duplicado"}
        nota = f"Comprovante {ref} | R$ {comp['valor_centavos']/100:.2f} | {plano} | {tipo} | status {status}"
        self.ctl.contexto(self._task_ext(cid), nota)
        self.ev.log("comprovante_registrado", cid, regra="D16", ref=ref, status=status, motivo=motivo, tipo_pag=tipo)
        self.alertar(f"pix:{ref}", "pix_divergente" if status == "DIVERGENTE" else "pix_confirmar",
                     f"LAB {PAI}: {cid} enviou comprovante {ref}, {plano}, R$ {comp['valor_centavos']/100:.2f}"
                     f"{' (DIVERGENTE: ' + motivo + ')' if motivo else ''}. Confirmar recebimento antes de ativar.", cid)
        if status != "DIVERGENTE":
            self._estado(cid, RENOVACAO_PENDENTE if tipo == "renovacao" else AGUARDANDO_CONF, "D16")
        return {"ok": status != "DIVERGENTE", "pagamento_id": pid, "status": status, "motivo": motivo}

    def confirmar_pix(self, pid, confirmado):
        """Acao simulada de Valmont: confirmacao EXPRESSA de recebimento."""
        p = self.db.one("SELECT * FROM pagamentos WHERE id=?", (pid,))
        if not p or p["status"] not in ("AGUARDANDO_CONFIRMACAO_VALMONT",):
            self.ev.log("confirmacao_ignorada", p["cliente_id"] if p else None, motivo="status_invalido",
                        status=p["status"] if p else None)
            return {"ok": False, "motivo": "status_invalido"}
        if not confirmado:
            self.db.x("UPDATE pagamentos SET status='REJEITADO' WHERE id=?", (pid,))
            self.ev.log("pix_rejeitado_valmont", p["cliente_id"], regra="D16")
            return {"ok": True, "status": "REJEITADO"}
        self.db.x("UPDATE pagamentos SET status='CONFIRMADO', confirmado_em=? WHERE id=?",
                             (iso(self.now()), pid))
        self.ev.log("pix_confirmado_valmont", p["cliente_id"], regra="D16", pagamento=pid)
        self._estado(p["cliente_id"], ATIVACAO_PENDENTE, "D16")
        return self.ativar(pid)

    def confirmar_mistura_modalidades(self, cid):
        self.db.x("INSERT OR IGNORE INTO pedidos(id,idem,tipo,cliente_id,status,dados,criado_em) VALUES(?,?,?,?,?,?,?)",
                             (new_id("PED"), f"mistura:{cid}", "mistura", cid, "AUTORIZADO", "{}", iso(self.now())))
        self.ev.log("mistura_modalidades_autorizada", cid, regra="D09")

    def ativar(self, pid):
        p = self.db.one("SELECT * FROM pagamentos WHERE id=?", (pid,))
        cid = p["cliente_id"]
        if p["status"] != "CONFIRMADO":  # nunca ativa sem confirmacao expressa
            self.ev.log("ativacao_bloqueada", cid, regra="D16", motivo="pagamento_nao_confirmado")
            return {"ok": False, "motivo": "pagamento_nao_confirmado"}
        n = policy.PLANOS[p["plano"]]["contas"]
        contas = self.db.q("SELECT * FROM contas WHERE cliente_id=? ORDER BY idx", (cid,))
        if len(contas) < n:
            self.ev.log("ativacao_bloqueada", cid, regra="D09", motivo="contas_nao_avaliadas", esperado=n, tem=len(contas))
            return {"ok": False, "motivo": "contas_nao_avaliadas"}
        mods = {c["modalidade"] for c in contas[:n]}
        if len(mods) > 1 and not self.db.one("SELECT 1 x FROM pedidos WHERE idem=? AND status='AUTORIZADO'", (f"mistura:{cid}",)):
            self.alertar(f"mistura:{cid}", "mistura_modalidades",
                         f"LAB {PAI}: pacote {p['plano']} de {cid} mistura IPTV e P2P; confirmar viabilidade.", cid)
            self.ev.log("ativacao_bloqueada", cid, regra="D09", motivo="mistura_modalidades_requer_confirmacao")
            return {"ok": False, "motivo": "mistura_modalidades_requer_confirmacao"}
        resultados = []
        for conta in contas[:n]:
            resultados.append(self._ativar_conta(p, conta))
        return self._fechar_ativacao(p)

    def _ativar_conta(self, p, conta):
        idem = f"ativ:{p['id']}:{conta['idx']}"
        if conta["usuario"]:  # D14: mesmo usuario do teste/assinatura
            antes = self.panel.consultar(conta["usuario"])
            payload = {"usuario": conta["usuario"], "expira_antes": antes["expira_em"] if antes else None}
            return self._op(idem, "renovar", p["cliente_id"], conta["id"], lambda: self.panel.renovar(conta["usuario"]), payload)
        return self._op(idem, "criar_usuario", p["cliente_id"], conta["id"],
                        lambda: self.panel.criar_usuario(conta["modalidade"], conta["mac_ref"], nota=idem), {"nota": idem})

    def _fechar_ativacao(self, p):
        cid = p["cliente_id"]
        n = policy.PLANOS[p["plano"]]["contas"]
        contas = self.db.q("SELECT * FROM contas WHERE cliente_id=? ORDER BY idx LIMIT ?", (cid, n))
        ativas, pend = [], []
        for conta in contas:
            op = self.db.one("SELECT * FROM ops WHERE idem=?", (f"ativ:{p['id']}:{conta['idx']}",))
            if op and op["status"] == "CONCLUIDA":
                r = json.loads(op["resultado"])
                usuario = r.get("usuario") or conta["usuario"]
                verif = self.panel.consultar(usuario)  # conferir antes de informar
                if verif and verif["tipo"] == "assinatura":
                    self.db.x("UPDATE contas SET usuario=?, status='ATIVA', vigencia_ate=? WHERE id=?",
                                         (usuario, verif["expira_em"], conta["id"]))
                    ativas.append((conta["idx"], usuario, verif["expira_em"]))
                    continue
            pend.append(conta["idx"])
        if pend:
            self._estado(cid, ATIVACAO_PENDENTE if not ativas else INTERVENCAO, "D09/D16",
                         ativas=len(ativas), pendentes=pend)
            if ativas:
                self.alertar(f"parcial:{p['id']}", "ativacao_parcial",
                             f"LAB {PAI}: pacote {p['plano']} de {cid} com {len(ativas)}/{n} acessos ativos; pendentes {pend}.", cid)
            self.ev.log("ativacao_incompleta", cid, regra="D09", ativas=len(ativas), pendentes=pend)
            return {"ok": False, "status": "PARCIAL" if ativas else "PENDENTE", "ativas": len(ativas), "pendentes": pend}
        venc = min(parse(a[2]) for a in ativas)
        self._checar_vigencia(p, venc)
        self.db.x("UPDATE pagamentos SET status='ATIVADO' WHERE id=?", (p["id"],))
        self._estado(cid, ATIVO, "D10/D14/D16", vigencia_ate=iso(venc))
        self.ctl.contexto(self._task_ext(cid), f"Ativacao conferida: {len(ativas)} acesso(s), vigencia ate {iso(venc)}")
        usuarios = ", ".join(a[1] for a in ativas)
        self.enviar(cid, "resposta", f"Pronto, confirmei aqui: acesso ativo ({usuarios}), valido ate "
                                     f"{venc.strftime('%d/%m/%Y')}.", f"ativo:{p['id']}")
        return {"ok": True, "status": "ATIVO", "vigencia_ate": iso(venc), "usuarios": [a[1] for a in ativas]}

    def _checar_vigencia(self, p, venc_efetivo):
        """D10 e auditoria #87553: usar o vencimento efetivo do painel; divergencia => alerta para analise."""
        conf = parse(p["confirmado_em"])
        if p["tipo"] == "renovacao" and p["ciclo"]:
            esperado = parse(p["ciclo"] + "T00:00:00-03:00")
            # ciclo pontual: esperado = vencimento anterior + 30 dias (mesma data-base)
            antes = self.db.one("SELECT payload FROM ops WHERE idem LIKE ? AND tipo='renovar'", (f"ativ:{p['id']}:%",))
            exp_antes = json.loads(antes["payload"]).get("expira_antes") if antes else None
            esperado = (parse(exp_antes) if exp_antes else esperado) + timedelta(days=policy.CICLO_DIAS)
        else:
            esperado = conf + timedelta(days=policy.CICLO_DIAS)
        dif_h = abs((venc_efetivo - esperado).total_seconds()) / 3600
        self.ev.log("vigencia_conferida", p["cliente_id"], regra="D10", esperado=iso(esperado),
                    efetivo=iso(venc_efetivo), divergencia_h=round(dif_h, 1))
        if dif_h > 24:
            self.alertar(f"vigencia:{p['id']}", "divergencia_vigencia",
                         f"LAB {PAI}: vigencia efetiva {iso(venc_efetivo)} difere da esperada {iso(esperado)} "
                         f"para {p['cliente_id']}. Analisar.", p["cliente_id"])

    def reconciliar_ops(self):
        """Antes de qualquer nova tentativa, consulta o painel. Nunca cria usuario duplicado."""
        res = []
        for op in self.db.q("SELECT * FROM ops WHERE status IN ('PENDENTE','INCERTA','FALHA')"):
            pay = json.loads(op["payload"] or "{}")
            cid = op["cliente_id"]
            feito, r = False, None
            if op["tipo"] == "renovar":
                u = self.panel.consultar(pay["usuario"])
                feito = bool(u and u["tipo"] == "assinatura" and (not pay.get("expira_antes") or u["expira_em"] > pay["expira_antes"]))
                r = {"ok": True, "usuario": pay["usuario"], "expira_em": u["expira_em"] if u else None}
            elif op["tipo"] == "criar_usuario":
                achados = self.panel.buscar_por_nota(pay["nota"])
                feito = bool(achados)
                r = {"ok": True, "usuario": achados[0]["usuario"], "expira_em": achados[0]["expira_em"]} if achados else None
            elif op["tipo"] == "gerar_teste":
                achados = self.panel.buscar_por_nota(f"teste:{cid}")
                feito = bool(achados)
                r = {"ok": True, "usuario": achados[0]["usuario"], "gerado_em": None} if achados else None
            if feito:
                self._op_fim(op["idem"], "CONCLUIDA", r, cid)
                self.ev.log("op_reconciliada_sem_repetir", cid, idem=op["idem"], tipo_op=op["tipo"])
                if op["tipo"] == "gerar_teste":
                    u = self.panel.consultar(r["usuario"])
                    self._registrar_geracao(cid, {"usuario": r["usuario"], "gerado_em": None or
                                                  iso(parse(u["expira_em"]) - timedelta(hours=policy.TESTE_HORAS))},
                                            segredo_disponivel=False)
                res.append((op["idem"], "reconciliada"))
            elif op["status"] in ("INCERTA", "FALHA", "PENDENTE"):
                # nao executado no painel: repetir com a MESMA chave
                self.db.x("DELETE FROM ops WHERE idem=?", (op["idem"],))
                self.ev.log("op_reexecutar_mesma_chave", cid, idem=op["idem"], tipo_op=op["tipo"])
                if op["tipo"] in ("renovar", "criar_usuario"):
                    pid = op["idem"].split(":")[1]
                    p = self.db.one("SELECT * FROM pagamentos WHERE id=?", (pid,))
                    conta = self.db.one("SELECT * FROM contas WHERE id=?", (op["conta_id"],))
                    self._ativar_conta(p, conta)
                res.append((op["idem"], "reexecutada"))
        # fecha ativacoes que agora estao completas
        for p in self.db.q("SELECT p.* FROM pagamentos p JOIN clientes c ON c.id=p.cliente_id "
                           "WHERE p.status='CONFIRMADO' AND c.estado IN (?,?)", (ATIVACAO_PENDENTE, INTERVENCAO)):
            self._fechar_ativacao(p)
        return res

    def recuperar(self):
        """Chamado na reinicializacao: mensagens interrompidas e operacoes pendentes."""
        for row in self.db.q("SELECT * FROM outbox WHERE status='ENVIANDO'"):
            # nao sabemos se saiu: consulta entrega antes de qualquer reenvio
            if self.wa.consultar_entrega(row["destino"], row["texto_hash"]):
                self.db.x("UPDATE outbox SET status='SIMULADO_ENTREGUE', recibo='confirmado_pos_reinicio' WHERE id=?",
                                     (row["id"],))
                self._pos_entrega(row)
                self.ev.log("envio_confirmado_pos_reinicio", row["cliente_id"], idem=row["idem"])
            else:
                self.db.x("UPDATE outbox SET status='FALHA' WHERE id=?", (row["id"],))
                self.ev.log("envio_marcado_falha_pos_reinicio", row["cliente_id"], idem=row["idem"])
        return self.reconciliar_ops()

    # ------------------------------------------------------------ cancelamento, silencio, desistencia
    def cancelar(self, cid, imediato=False, devolucao=False):
        c = self.cli(cid)
        with self.db.tx() as cx:
            cx.execute("UPDATE clientes SET cancelado=1, manter_ate_fim=? WHERE id=?", (0 if imediato else 1, cid))
            n = cx.execute("UPDATE outbox SET status='SUPRIMIDA' WHERE cliente_id=? AND tipo IN ('lembrete','followup') "
                           "AND status IN ('PENDENTE','RETIDA','FALHA')", (cid,)).rowcount
            cx.execute("UPDATE testes SET followup='suprimido:cancelado' WHERE cliente_id=? AND followup IN ('pendente','agendado')",
                       (cid,))
        self.ev.log("cancelamento", cid, c["estado"], CANCELADO, "D17", suprimidas=n, imediato=imediato, devolucao=devolucao)
        self.db.x("UPDATE clientes SET estado=? WHERE id=?", (CANCELADO, cid))
        if imediato or devolucao:
            self.alertar(f"cancel:{cid}", "cancelamento_imediato_ou_devolucao",
                         f"LAB {PAI}: {cid} pediu {'encerramento imediato' if imediato else ''}"
                         f"{' e ' if imediato and devolucao else ''}{'devolucao' if devolucao else ''}. Decidir/executar.", cid)
            texto = "Registrei seu pedido e encaminhei ao responsavel. Te aviso assim que for confirmado."
        else:
            venc = self._vencimento_pagador(cid)
            texto = ("Cancelamento registrado, sem novos lembretes."
                     + (f" Seu acesso segue ate {venc.strftime('%d/%m/%Y')}." if venc else ""))
        self.enviar(cid, "resposta", texto, f"cancel-resp:{cid}")
        return {"ok": True, "lembretes_suprimidos": n}

    def pedir_silencio(self, cid):
        self.db.x("UPDATE clientes SET opt_out=1 WHERE id=?", (cid,))
        self.ev.log("opt_out", cid, regra="D15")

    def desistir(self, cid):
        self.db.x("UPDATE clientes SET desistiu=1 WHERE id=?", (cid,))
        self._estado(cid, DESISTIU, "D14")

    def abrir_atendimento(self, cid, aberto=True):
        self.db.x("UPDATE clientes SET atendimento_aberto=? WHERE id=?", (1 if aberto else 0, cid))

    # ------------------------------------------------------------ migracao IPTV <-> P2P (D08)
    def pedir_migracao(self, cid, idx, motivo, novo_aparelho):
        conta = self.db.one("SELECT * FROM contas WHERE cliente_id=? AND idx=?", (cid, idx))
        comp = compat.avaliar(novo_aparelho)
        dados = {"motivo": motivo, "modalidade_atual": conta["modalidade"], "aparelho_atual": conta["aparelho"],
                 "novo_aparelho": novo_aparelho.get("sistema"), "compatibilidade": comp["status"],
                 "nova_modalidade": comp.get("modalidade"), "vigencia": conta["vigencia_ate"]}
        pid = new_id("PED")
        idem = f"migr:{cid}:{idx}:{h(json.dumps(dados, sort_keys=True), 8)}"
        with self.db.tx() as cx:
            if cx.execute("SELECT 1 FROM pedidos WHERE idem=?", (idem,)).fetchone():
                return {"ok": False, "motivo": "pedido_duplicado"}
            cx.execute("INSERT INTO pedidos(id,idem,tipo,cliente_id,status,dados,criado_em) VALUES(?,?,?,?,?,?,?)",
                       (pid, idem, "migracao", cid, "AGUARDANDO_VALMONT", json.dumps(dados), iso(self.now())))
        self.alertar(f"migr:{pid}", "migracao", f"LAB {PAI}: {cid} pede migracao {dados['modalidade_atual']}->"
                                                f"{dados['nova_modalidade']} ({motivo}). Avaliar.", cid)
        self.ev.log("migracao_solicitada", cid, regra="D08", pedido=pid, dados=dados)
        return {"ok": True, "pedido": pid, "resposta": "Encaminhei para avaliacao; te passo as condicoes assim que tiver retorno."}

    def decidir_migracao(self, pid, autorizado):
        p = self.db.one("SELECT * FROM pedidos WHERE id=?", (pid,))
        dados = json.loads(p["dados"])
        if not autorizado:
            self.db.x("UPDATE pedidos SET status='NEGADO' WHERE id=?", (pid,))
            self.ev.log("migracao_negada", p["cliente_id"], regra="D08")
            return {"ok": True, "status": "NEGADO"}
        conta = self.db.one("SELECT * FROM contas WHERE cliente_id=? AND usuario IS NOT NULL ORDER BY idx LIMIT 1",
                            (p["cliente_id"],))
        r = self._op(f"migrar:{pid}", "migrar", p["cliente_id"], conta["id"],
                     lambda: self.panel.migrar(conta["usuario"], dados["nova_modalidade"]))
        if r.get("status") == "CONCLUIDA":
            self.db.x("UPDATE contas SET modalidade=? WHERE id=?", (dados["nova_modalidade"], conta["id"]))
            self.db.x("UPDATE pedidos SET status='EXECUTADO' WHERE id=?", (pid,))
        return r

    # ------------------------------------------------------------ suporte e compensacao (D11, D12)
    def reportar_falha(self, cid, incidente, horas_integrais, causa, acessos_afetados=1, evidencias=None):
        c = self.cli(cid)
        diag = {"rede_aparelho": bool(evidencias and evidencias.get("outro_app_falha")),
                "outra_sessao": bool(evidencias and evidencias.get("outra_sessao")),
                "app": evidencias.get("app") if evidencias else None}
        if causa == "indeterminado" or not evidencias:
            self.ev.log("suporte_diagnostico", cid, regra="D11/D12", incidente=incidente, conclusao="coletar_evidencias",
                        diag=diag)
            return {"ok": True, "compensacao": None, "acao": "coletar_evidencias_antes_de_atribuir_causa"}
        comp = policy.compensacao(c["plano"] or "individual", horas_integrais, acessos_afetados,
                                  atribuivel_servico=(causa == "servico"))
        if not comp["elegivel"]:
            self.ev.log("suporte_sem_credito", cid, regra="D11", incidente=incidente, motivo=comp["motivo"])
            return {"ok": True, "compensacao": comp}
        pid = new_id("PED")
        with self.db.tx() as cx:
            if cx.execute("SELECT 1 FROM pedidos WHERE idem=?", (f"comp:{incidente}",)).fetchone():
                dup = True
            else:
                dup = False
                cx.execute("INSERT INTO pedidos(id,idem,tipo,cliente_id,status,dados,criado_em) VALUES(?,?,?,?,?,?,?)",
                           (pid, f"comp:{incidente}", "compensacao", cid, "AGUARDANDO_VALMONT", json.dumps(comp),
                            iso(self.now())))
        if dup:
            self.ev.log("compensacao_duplicada_suprimida", cid, regra="D11", incidente=incidente)
            return {"ok": False, "motivo": "compensacao_ja_registrada"}
        self.alertar(f"comp:{incidente}", "compensacao", f"LAB {PAI}: falha confirmada {horas_integrais}h em {cid}; "
                                                         f"proposta R$ {comp['valor']} ou {comp['dias_ofertaveis']} dia(s).", cid)
        self.ev.log("compensacao_proposta", cid, regra="D11", incidente=incidente, comp=comp)
        return {"ok": True, "compensacao": comp, "executada": False}

    # ------------------------------------------------------------ duvidas e sugestoes
    def responder(self, topico, familia_com_criancas=False):
        texto = policy.RESPOSTAS[topico]
        if familia_com_criancas and topico != "parental":
            texto += " " + policy.RESPOSTAS["parental"]  # D18: informar espontaneamente
        assert not policy.checar_promessas(texto), texto
        return texto

    def sugerir(self, cid, titulo, ano=None, temporada=None):
        chave = h(f"{titulo.strip().lower()}|{ano}|{temporada}", 16)
        with self.db.tx() as cx:
            r = cx.execute("SELECT pedidos FROM sugestoes WHERE chave=?", (chave,)).fetchone()
            if r:
                cx.execute("UPDATE sugestoes SET pedidos=pedidos+1 WHERE chave=?", (chave,))
                dup = True
            else:
                cx.execute("INSERT INTO sugestoes VALUES(?,?,?,?,?,?)",
                           (chave, titulo.strip(), ano, temporada, 1, "registrada_nao_encaminhada"))
                dup = False
        self.ev.log("sugestao", cid, regra="D23", duplicada=dup)
        return {"ok": True, "duplicada": dup, "status": "registrada_nao_encaminhada",
                "resposta": policy.RESPOSTAS["sugestao"]}
