# Proposta de alçada: entrega em andamento (caso Pizza)

**Situação: PROPOSTA PARA DECISÃO DO TITULAR. NÃO IMPLEMENTADA COMO AUTORIZAÇÃO VIGENTE.**

Nada neste documento altera código, configuração ou alçada vigente. O dicionário `ESCOPOS_HOMOLOGADOS` continua vazio, a modalidade B continua desligada e o modo da AE em produção não existe (só staging).

Versão: AE-V1, rodada 3 (devolução técnica GPT, item Caso Pizza). Data: 12/12/2026.

## 1. O que aconteceu (fatos, resumo da leitura)

- **Data:** sexta-feira, 11/12/2026.
- **O pedido:**
  - Era comida pedida pelo app para a mesma noite, com previsão de cerca de 50 minutos.
  - Não havia tarefa no Ísis Control nem plano no PRA.
  - O único vínculo do pedido era o ledger R1, com `task_id` nulo ou 0.
- **O bloqueio:**
  - Às 20h13 foi preparada uma cobrança que citava o horário do app.
  - Às 20h15 a trava de agenda pré-envio do gateway bloqueou, com motivo `data_ambigua`.
  - Às 20h16 o mesmo texto foi recusado de novo (`R1_PREVIA_DIRETA`), porque a prévia anterior tinha sido queimada pela tentativa que falhou.
- **A correção em produção:**
  - Às 20h18-20h20 uma sessão MCP aplicou um hotfix direto em produção, em `isis_agenda_reservas.py`.
  - Às 20h21 saiu um texto reescrito, sem horário.
  - Às 20h41 saiu o agradecimento.
- **Natureza:** era **entrega em andamento**, não follow-up comercial.
- **O que a AE faz com a configuração vigente** (cenário 48, com as janelas originais):
  - nada é permitido e nenhuma concessão é emitida;
  - mesmo com um escopo homologado hipotético, sexta às 20h13 fica fora da janela (`fora_da_janela_de_contato`). A natureza é marcada como `natureza:entrega_em_andamento` e não é adiada para a próxima janela: expira junto com o prazo real;
  - o tick do PRA às 20h13 responde `quiet_hours` e não despacha nada.

## 2. A lacuna

As janelas vigentes são:

| Janela | Horário |
|---|---|
| Comercial (`JANELA_COMERCIAL`) | seg-sex 08-18, sáb 08-12 |
| PRA | 08-20 |

Elas foram feitas para follow-up comercial. Para uma entrega que o titular pediu na mesma noite, bloqueiam justamente o momento útil: logo depois do horário previsto, no começo da noite. A direção restritiva é a correta por padrão. Ampliá-la exige alçada específica, decidida pelo titular.

## 3. Escopo proposto: `B-ENTREGA-EM-ANDAMENTO-V1`

### Aplicabilidade (condições cumulativas)

1. **Pedido feito pelo titular:**
   - existe ordem autenticada do titular em uma missão vinculada a uma tarefa;
   - a missão nomeia o fornecedor;
   - o próprio pedido tem vínculo verificável (a mensagem do pedido, ou o pedido mostrado pelo titular).
2. **Critério:** recebimento físico (`delivery_receipt`). O prazo real é de no máximo 12 h depois da ordem (`ENTREGA_EM_ANDAMENTO_MAX_H`, que já existe no código como classificador).
3. **Mesmo dia:** a entrega é para o mesmo dia civil da ordem.

### O que é permitido

| Item | Proposta |
|---|---|
| Mensagens | No máximo **2 por pedido**: 1 pergunta de status e 1 agradecimento de recebimento |
| Quando a pergunta pode sair | Só **depois** do horário previsto informado pelo fornecedor, mais 15 minutos de tolerância. Sem previsão informada, 60 minutos depois do pedido |
| Agradecimento | Só depois de o **titular** confirmar o recebimento (como o critério vigente já exige) |
| Janela | 08h00-22h30, qualquer dia, limitada ao dia da própria entrega. Nunca se aplica a follow-up comercial |
| Texto | Modelos fixos (pergunta de status sem horário; agradecimento curto), sem horário citado no texto. Citar horário foi o que disparou `data_ambigua` |
| Destinatário | Só o fornecedor vinculado ao pedido (rota única, nunca grupo) |

### O que continua proibido

Negociar, cancelar, reclamar, pedir compensação, falar de pagamento, mudar o pedido, falar como o Valmont, usar grupo ou rota alternativa, ou mandar uma segunda pergunta.

### Silêncio e condições de parada

- **Resposta suficiente do fornecedor:**
  - a cobrança se encerra (`encerrada_resposta_suficiente`) se ele informa horário ou confirma a saída;
  - não há segunda pergunta.
- **Resposta ambígua:** suspensa (`suspensa_resposta_ambigua`) e aviso ao titular. Nada mais sai.
- **O titular fala na conversa ou com o fornecedor:** a AE para (a decisão do titular vem sempre primeiro).
- **Revogação:** revogação do titular ou tarefa encerrada impede qualquer mensagem nova (revalidação antes do transporte, já testada em T-2 e R-11).
- **Passou a janela ou o dia:** a missão expira e nada sai no dia seguinte.

## 4. Critérios de aceite propostos (antes de qualquer ativação)

1. Testes de cenário com a cronologia real do caso Pizza:
   - a pergunta de status às 20h13 só sai se o horário previsto mais a tolerância já tiver passado;
   - depois de "já saiu para entrega", nada mais sai até o titular confirmar o recebimento;
   - o agradecimento só sai depois da confirmação do titular.
2. Testes negativos:
   - follow-up comercial às 20h13 continua bloqueado;
   - terceira mensagem é recusada;
   - texto com horário é recusado;
   - dia seguinte é recusado.
3. Transporte canônico com os mesmos testes da rodada 3 (fila isolada, envelope assinado, revalidação antes de publicar).
4. Fonte de autoridade **autenticável** para a ordem do titular (ver relatório da rodada 3, seção de autoridade). Sem ela, a origem da ordem depende do coletor, que o root consegue forjar.

## 5. Decisões que são só do titular (indelegáveis)

1. Se essa alçada existe, e seus limites: quantidade de mensagens, janela até 22h30 e tolerância depois do horário previsto.
2. Se a trava de agenda (`data_ambigua`) deve tratar de forma diferente a cobrança de entrega sem horário, ou se basta o modelo nunca citar horário (recomendado: o modelo sem horário; a trava sem mudança).
3. Homologar o escopo em `ESCOPOS_HOMOLOGADOS` e o modo da AE em produção. Os dois ficam fora desta rodada.
4. Ratificar ou reverter o hotfix de 11/12 em `isis_agenda_reservas.py`. Ele foi aplicado em produção fora deste processo e está preservado como encontrado.
