# Autonomia Executiva da Ísis V1.0 - desenho técnico (rascunho de trabalho)

Data: 12/12/2026. Estado: Fase 0 em fechamento, Fase 1 em desenho. Nada implantado.
Protocolos: PAEI V2.0 (a040b393), PECE V1.0 (6297f2d6, 98ef90a6), PECA V1.1 (376f59ed, d5be31a1), recuperados da Memória Governada.

## 1. Diagnóstico consolidado (Fase 0, só leitura, VPS srv1811446)

| # | Achado | Evidência principal |
|---|---|---|
| D1 | Não existe resolvedor único de autoridade. A Matriz é só consultiva (texto no prompt do DM do Telegram); nenhum código lê `authority.sqlite3`. | grep sem leitor; `isis_executive_authority_matrix_v1.py:187-223` |
| D2 | `check()` ignora condições, exceções, `owner_phrase`, fonte e datas; casa domínio e ação por string exata. Regra 13 nunca casa (dois U+200B no domínio). `grant` não autentica o titular e a ferramenta está liberada também para o agente `maira-tiofred`. | `:190,:200,:202`; `index.js:94-104` |
| D3 | Toda "origem" (`task_events.source`, canal de liberação, emissor de autorização de contato, sessão `@conducao`) é texto declarado que o próprio agente consegue produzir. O painel escuta em 127.0.0.1:8787 sem autenticação. | `isis-behavior/index.js:721,855`; `main.py:1341,1399,1427` |
| D4 | Capability Governor: `external_autonomy_default=CONFIRM` e `unknown_or_conflicting_authority=DENY_OR_CLARIFY` existem, mas `evaluate()` não usa o primeiro; cobre só 11 módulos internos. Nenhum caminho de envio o consulta. | `isis_capability_governor.py:35-63` |
| D5 | R1 amarra conteúdo, não autoridade. A prévia é consumida antes das travas do gateway; recusa posterior (ex.: agenda) queima a aprovação sem envio. `NAO_ENVIADO` mistura recusa, retenção noturna e duplicata. Nova prévia do mesmo texto fica bloqueada até expirar (30 min). | `isis_enviar_whatsapp.py:994,1036,1089`; `isis_r1_integridade_v1.py:219-252` |
| D6 | A confirmação individual R1 é procedimental: o `aprovacao_id` volta ao mesmo agente que confirma; não há ator, horário de consumo nem referência à mensagem humana. | `whatsapp-read.js:237,1009-1010` |
| D7 | PRA: intake sempre `read_only`; planos nunca se aposentam (bloqueiam novo intake da mesma tarefa); verbos de ordem estreitos; janela 08-20 h fixa em três lugares; qualquer evento novo de fonte confiável cancela o plano em voo. Nenhum plano `active`. | `isis_pra.py:20,35,133,177,312,324,372-375` |
| D8 | Fila oficial única: `POST /tasks/{id}/delegate`. Fontes genéricas sem deduplicação. `FAILOVER_LEGADO` ligado: troca de modelo depois de falha com efeito possível (6 vezes desde 09/12). O prompt atribui toda ação a "VALMONT". | `main.py:3202-3212,3695,4012-4240` |
| D9 | Follow-up: `sem_retorno` e `isis_delegation` sem dono comum (tarefa 1817 cobrada pelos dois). A delegação marca `concluida` a partir de classificação de LLM sem evidência e cancela em silêncio quando há qualquer resposta. | `isis_delegation.py:808-823,885,977-985` |
| D10 | Attention Center: `autonomia()` devolve sempre `simulado=True`; `decidir()` rebaixa "preciso" para histórico sem prova de admissão. Hoje contido só pelo arquivo `WAKE_DESLIGADO`. `/atencao/plano` esconde itens rebaixados. | `isis_atencao_executivo.py:254-262,300-302,202` |
| D11 | Caso Ferreira Pizza: 4 tentativas para o fornecedor (final 2333), nenhuma vinculada a tarefa (NULL e 0); a cobrança das 20:15:44 foi recusada pela trava de agenda (`data_ambigua`) e a prévia foi consumida. | ledger R1, log do remetente linha 2566 |
| D12 | Executor Autônomo dormente desde 24/11; Executive Layer ociosa; supervisor do Commitment Control desligado (#2449 aberta). | `executor.sqlite3`, `systemctl is-enabled` |

Candidata anterior relacionada: Executive Flow V1.1.1 (#2532, commit 58e5a27): motor paralelo próprio (store SQLite, máquina de estados, handoff), não implantado, flags desligadas. Esta missão não o reativa; reaproveita só lições já auditadas (portão em duas passagens, catálogo fechado de mensagens, reconciliação idempotente por evidência). HOLD #2387 (R1) preservado: nenhuma mudança de R1 em produção nesta missão.

## 2. Princípios do desenho
1. Consolidar, não criar: contrato da missão como subdocumento do plano PRA (`plan["missao"]`) e vínculo no Control (`task_context_refs`), sem banco novo de tarefas, sem serviço residente novo, sem timer novo.
2. Separar decisão cognitiva, autoridade efetiva e execução. O contrato não autoriza nada; quem autoriza é o resolvedor, na hora da ação concreta, com fonte verificável.
3. Origem autenticada só onde o agente não consegue fabricar: mensagem do titular digitada no próprio aparelho (conversa própria no WhatsApp, `outbound` sem prefixo da Ísis e com ID que não é do socket `3EB0`). Rótulo de fonte declarado nunca basta sozinho para efeito externo.
4. Modalidade B (autonomia sem aprovação individual) só por escopo homologado em código (padrão já existente de `isis_r1_recurring.py`): prova de autoridade, catálogo fechado de mensagens, destinatário vinculado, concessão única e revalidação antes do consumo. Nesta versão a lista de escopos homologados está VAZIA; os escopos candidatos aguardam aprovação do Valmont (Fase 5).
5. Restritivo primeiro: os ganchos que só bloqueiam (revalidação antes do transporte, prova para rebaixar alerta, dono único do follow-up, prova para concluir) podem ser ligados em `observar` e depois `ativo`; os que ampliam (modalidade B, reemissão de prévia) ficam desligados até aprovação específica.
6. Interruptor por arquivo `state/isis_autonomia_executiva/modo` (`off` padrão, `observar`, `ativo`), rollback sem reinício, como no PIAD.

## 3. Componentes (em implementação)
- `tools/isis_autonomia_executiva.py`: contrato, mapa de estados, proveniência, verificação de origem do titular, resolvedor de autoridade, concessão operacional (modalidade B), revalidação antes do transporte, reconciliação de resultado, evidência para o Attention Center e dono do follow-up.
- Patches pequenos em: `isis_r1_integridade_v1.py` (reemissão versionada após recusa comprovada antes do transporte; motivo do não envio), `isis_enviar_whatsapp.py` (revalidação antes do consumo, código de recusa propagado, modalidade operacional), `isis_atencao_executivo.py` (rebaixar só com evidência), `isis_followup_precheck.py` (dono único), `isis_delegation.py` (sem conclusão sem evidência), `isis_pra.py` (contrato no plano, aposentadoria de planos de tarefas fechadas, janela por missão).
