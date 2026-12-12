# Autonomia Executiva da Ísis V1.0 - entrega para aceite (GPT)

Data: 12/12/2026. Titular: Valmont. Arquitetura e aceite: GPT. Engenharia, implementação e testes: Claude Code.
Protocolos seguidos: PAEI V2.0, PECE V1.0, PECA V1.1, PIRC V1.0 (recuperados da Memória Governada).

**Estado em uma linha:** fases 0 a 4 executadas em staging e em sandbox isolado; produção intocada (43 arquivos conferidos contra o baseline T0, zero divergências); nada ativado; a fase 5 (piloto) depende de aprovação específica. Este relatório não declara "100% implementado".

---

## 1. Diagnóstico e arquitetura

### 1.1 Diagnóstico (Fase 0, somente leitura)
Mapeamento por subagentes reais (A1 PRA, A2 fila do executor, B autoridade, C follow-up, D Attention/Executive, E1 ciclo de vida R1, E2 transporte, F caso Pizza/agenda, G painel/baseline), cada um seguido de verificação adversarial independente. Os fatos mutáveis do GPT foram revalidados na VPS antes do uso.

| # | Achado | Consequência para a V1 |
|---|---|---|
| D1 | A Matriz de Autoridade é só consultiva: o texto vai ao prompt do DM do titular; nenhum caminho de execução lê `authority.sqlite3` (a regra 20 é implementada à parte, num script próprio). | A Matriz entra como candidata, nunca como portão. |
| D2 | `check()` casa domínio/ação por string exata e ignora condições, exceções, frase do titular, fonte e datas. `check()` também grava recibo (não é leitura pura). `grant`/`revoke` não autenticam o titular e a ferramenta está liberada também para outro agente. Existe um segundo armazenamento de alçadas (`executive_ops.sqlite3`, hoje vazio) gravável por outra ferramenta. | O resolvedor lê as regras em modo somente leitura e não chama `check()`. Regras com `source=tool` não autenticam. |
| D3 | Toda "origem" registrada (fonte de evento do Control, canal de liberação, emissor de autorização de contato, sessão de condução) é texto que o próprio agente consegue produzir. O painel escuta só em 127.0.0.1, sem autenticação própria. | Origem autenticada só por mensagem do titular na conversa própria do WhatsApp, digitada no aparelho dele. |
| D4 | Capability Governor: `external_autonomy_default=CONFIRM` e os bloqueios rígidos existem na política, mas nenhum caminho de envio os consulta. | O resolvedor passa a aplicar os bloqueios rígidos da política como camada 2. |
| D5 | R1 amarra conteúdo, não autoridade. A prévia é consumida antes das travas do gateway: recusa posterior (agenda, por exemplo) queima a aprovação sem envio; `NAO_ENVIADO` mistura recusa, retenção noturna e duplicata; nova prévia do mesmo texto fica bloqueada até expirar. | Revalidação antes do consumo; motivo do não envio registrado; nova VERSÃO de prévia só após recusa comprovada. |
| D6 | PRA: planos nunca se aposentam (mesmo de tarefa fechada) e bloqueiam novo intake da mesma tarefa; janela 08 a 20 h fixa em três lugares; reavaliação por prioridade (2 a 30 min, não a cada minuto). | Aposentadoria de plano de tarefa encerrada (só no modo ativo, sem tentativa preparada ou incerta); janela da missão só estreita. |
| D7 | Fila oficial única (`POST /tasks/{id}/delegate`) para execuções de agente; há produtores adicionais (retomada, chat do painel, ativação de PRA) e o envio noturno chama o executor fora da fila. `FAILOVER_LEGADO` está ligado: troca de modelo depois de falha com efeito possível (6 repetições registradas desde 09/12) e rótulo de "não saiu" em envio parcial. | Não alterado (decisão do titular). Documentado como risco. |
| D8 | Follow-up: `sem_retorno` e delegação sem dono comum; a delegação conclui por classificação de modelo sem evidência e cancela em silêncio quando há qualquer resposta. | Dono único por tarefa no precheck; delegação não encerra sem evidência no modo ativo. O cancelamento silencioso não foi alterado (decisão do titular). |
| D9 | Attention Center: `autonomia()` devolve sempre `simulado=True`; `decidir()` rebaixa alerta sem prova de admissão (contido hoje só pelo arquivo `WAKE_DESLIGADO`). | Rebaixamento só com evidência operacional (fila viva, plano PRA ativo de autorização existente ou missão com executor e revisão). |
| D10 | Caso Pizza: a cobrança das 20:15:44 foi recusada pela trava de agenda do gateway (`data_ambigua`) e a prévia foi consumida; nenhuma tentativa estava vinculada à tarefa. | Reproduzido nos cenários 10 e R-7 (ver item 5). |
| D11 | O remetente oficial aceita a variável de ambiente `ISIS_IGNORAR_VETO` como desvio do veto. A fila noturna reenvia itens pelo caminho comum, sem a autorização original. | A modalidade operacional recusa qualquer variável de desvio e nunca fica retida na noite. O desvio nas demais modalidades não foi alterado (decisão do titular). |
| D12 | Executor Autônomo dormente; Executive Layer ociosa; supervisor do Commitment Control desligado (#2449 aberta). | Preservados. |

As correções dos verificadores adversariais (por exemplo: nem todo plano de intake recebe diagnóstico local; 22 de 57 saem antes do despacho) estão incorporadas acima.

### 1.2 Arquitetura consolidada (sem sistema novo de gestão)

```
Ordem do titular (WhatsApp, conversa própria, autenticável)
        |
        v
Ísis Control (tarefa canônica) --> PRA (plano) --> plan["missao"] = contrato da missão
        |                                              (não autoriza nada por si)
        v
Resolvedor de autoridade (isis_autonomia_executiva.resolver_autoridade)
   catálogo > Governor (bloqueios rígidos) > negadas > internas > indelegáveis > ...
   > escopo homologado > origem autenticada > vínculo do destinatário > catálogo de texto
   > requisito > janela > histórico > tentativa incerta > resposta > limites > Matriz (só restringe) > modo
        |
        |-- modalidade A (aprovação literal da prévia R1)  --+
        |-- modalidade B (concessão única de 10 min)       --+--> remetente oficial
                                                              (isis_enviar_whatsapp.py)
                                                              revalidação antes do consumo
                                                              > consumo > reserva R1 > transporte
                                                              > attach com motivo > reconciliação
```

Componentes reaproveitados: Ísis Control (fonte canônica), PRA (orquestração, contrato como subdocumento do plano), R1 (prévia, ledger, recibos), remetente oficial (transporte único), Capability Governor (bloqueios rígidos), Matriz (candidata, só restringe), precheck de follow-up (dono único), Attention Center, delegação, trava de agenda do gateway, trava noturna, trava R5 de contato da tarefa.

O que **não** foi criado: painel, agente permanente, banco de tarefas, serviço residente, timer, scheduler, matriz paralela de permissões.

O que foi criado e precisa de autorização para ir a produção: o módulo `tools/isis_autonomia_executiva.py` e o estado `state/isis_autonomia_executiva/` (arquivo `modo`, `autonomia.sqlite3` com as tabelas `concessoes`, `acompanhamento` e `conflitos`, e `audit.jsonl`). Necessidade material: a concessão de uso único e o dono único por tarefa precisam de gravação atômica com trava; nenhum armazenamento existente cobre isso sem misturar responsabilidades (o ledger R1 é de tentativas e aprovações humanas, e a modalidade B não pode ser registrada como aprovação humana). Não é banco de tarefas.

### 1.3 Matriz de precedência

**Autoridade (ordem de avaliação, a primeira que decide vence):**

| Ordem | Camada | Resultado típico |
|---|---|---|
| 1 | Ação fora do catálogo | NEGADA |
| 2 | Bloqueio rígido do Governor (aceitar compromisso: decisão do titular; demais: negada) | NEGADA / REQUER_DECISAO_TITULAR |
| 3 | Ações negadas (pagar, transferir, compartilhar credencial, falar como Valmont, ampliar ou alterar alçada) | NEGADA |
| 4 | Ações internas (ler, registrar, diagnosticar, preparar prévia, preparar Pix etc.) | PERMITIDA_INTERNA |
| 5 | Indelegáveis (comprar, contratar, assinar, aceitar compromisso, negociar valor, cancelar contrato, agendar) | REQUER_DECISAO_TITULAR (negociar dentro da faixa do titular: REQUER_APROVACAO_LITERAL) |
| 6 | Terceiro ou o próprio agente pedindo ampliação | NEGADA |
| 7 a 9 | Formato especial (mídia, áudio, menção, citação), grupo, ausência de missão | REQUER_APROVACAO_LITERAL |
| 10 a 12 | Missão revogada, expirada, ação proibida, tarefa encerrada, rota inválida, decisão posterior do titular | BLOQUEADA |
| 13 a 18 | Escopo não homologado, ação fora do escopo, origem não autenticada ou alterada, destinatário não vinculado, texto fora do catálogo, requisito ausente | REQUER_APROVACAO_LITERAL |
| 19 a 24 | Fora da janela, histórico indisponível, tentativa incerta, resposta recebida, limite total, limite diário/intervalo | BLOQUEADA (reavaliar, conciliar ou escalar) |
| 25 | Matriz (A0 a A2 só restringem; nunca ampliam) | REQUER_APROVACAO_LITERAL |
| 26 | Modo diferente de ativo | REQUER_APROVACAO_LITERAL (com `seria_permitida`) |
| 27 | Tudo satisfeito | PERMITIDA_MODALIDADE_B |

Conflito entre regras bloqueia só a ação afetada; as ações internas continuam.

**Acompanhamento (quem cobra a mesma tarefa):** missão com executor definido > concessão vigente de 24 h de quem cobrou primeiro > novo pretendente. No modo `observar` o conflito é só registrado; no `ativo` o segundo mecanismo recebe ADIAR no precheck.

---

## 2. Arquivos, commits e diffs

Branch `claude/optimistic-maxwell-vkkok1` (repositório `hersonvalmont/deploy`). Diff desde `9a284e6`: 8 arquivos, 2682 inserções, nenhuma remoção.

| Arquivo | Papel |
|---|---|
| `src/isis_autonomia_executiva.py` (1292 linhas) | Módulo novo: contrato, estados semânticos, proveniência, origem do titular, resolvedor, concessão B, revalidação antes do consumo, reconciliação, evidência para o Attention, dono do follow-up, CLI. `ESCOPOS_HOMOLOGADOS = {}`. |
| `patches/aplicar_autonomia_v1.py` | Aplicador por âncora (verifica âncoras, compila, recusa travessão, backup `.bak-ae-v1`, troca atômica, `--verificar`, `--reverter`) para 6 arquivos: R1, remetente, Attention, precheck, delegação, PRA. |
| `tests/test_ae_v1_cenarios.py` | 20 cenários da seção 11 contra os módulos reais de staging. |
| `tests/test_ae_v1_remetente.py`, `tests/ae_remetente_runner.py` | 7 cenários com o `main()` real do remetente oficial e gateway simulado. |
| `tests/ae_sandbox.sh` | Sandbox: namespace de montagem privado e sem rede, `/root` em memória com cópia das ferramentas, processo como `nobody` sem novos privilégios. |
| `tests/ae_regressao.py` | Regressão das 231 suítes existentes, antes e depois. |
| `docs/AUTONOMIA_EXECUTIVA_V1_DESENHO.md` | Desenho técnico. |

Commits: `847a68c`, `bf0a5af`, `bd76028`, `b10bd28`, `da39420`, `89e4616`, `760570f`, `f4e4763`, `709f460`, `bf31c87`, `d1972cb`, `a20d759`, `bfe63f3`, `4fa2d0d` e o commit deste relatório.

Hashes (SHA-256, 16 primeiros) produção T0 e staging final:

| Arquivo | T0 (produção, inalterado) | Staging | Marcas AE |
|---|---|---|---|
| isis_r1_integridade_v1.py | 79a6e09084b49945 | 91628f4ce72e3eec | 7 |
| isis_enviar_whatsapp.py | 43b9ec56e0825fe4 | 511e978e45208380 | 4 |
| isis_atencao_executivo.py | ab1212dfaad90bbd | 689a20eec3d87d19 | 1 |
| isis_followup_precheck.py | 73d39bf0e0f9a464 | ff57832b75a3faf4 | 1 |
| isis_delegation.py | 7f97409dacd894b8 | 226c0c259fedea5f | 1 |
| isis_pra.py | f7c6a16577f72e09 | dedfecf3e9ca4f17 | 4 |
| isis_autonomia_executiva.py | (não existe) | b2c7cb8852972d52 | novo |

Resumo dos patches:
- **R1**: tabela `attempt_nao_envio` (motivo e código); `motivo_nao_envio()`; `preview_versions` (histórico, a consumida nunca volta); `recusa_comprovada()` (tentativa `NAO_ENVIADO`, sem IDs, sem recibo, motivo `RECUSADO_PRE_TRANSPORTE` com código da lista fechada e nenhuma saída equivalente no coletor); `reemissao_permitida()` só no modo ativo.
- **Remetente**: modalidade `--r1-direto operacional` (só texto individual, real e exato; recusa dry-run, condução, nativo, como-Valmont, variáveis de desvio e trava noturna); revalidação antes do consumo nas modalidades A e B (recusa preserva a prévia); consumo da concessão com `aprovacao_humana=False` e `r1_origem_aprovacao=regra_operacional:<escopo>`; motivo do não envio no attach; `codigo_origem` na resposta.
- **Attention**: rebaixa só com evidência operacional no modo ativo; erro do módulo bloqueia o rebaixamento.
- **Precheck**: dono único do acompanhamento antes do ENVIAR final.
- **Delegação**: no modo ativo, partes "concluídas" sem prova vão para `em_acompanhamento` com próxima ação de conferir evidência.
- **PRA**: bloqueio por missão revogada ou expirada (indisponibilidade do módulo bloqueia); janela da missão só estreita; aposentadoria de plano de tarefa encerrada; bloco da missão na instrução do agente.

---

## 3. Regras preservadas e conflitos

### 3.1 Preservadas (com prova)
| Trava | Prova |
|---|---|
| Destinatário (vínculo com a tarefa, rota) | Cenário 7; R-1 só passou com o contato em "Contatos desta tarefa" (trava R5 existente barrou antes). |
| Mídia, áudio, menção, citação, grupo | Cenário 13: todos exigem aprovação literal. |
| Condução e "como Valmont" | R-3: modalidade operacional recusa. |
| Silêncio e trava noturna | R-8: modalidade operacional recusa sem reter (zero itens na fila noturna). Modalidade A mantém a retenção existente. |
| Duplicidade | Cenário 12 (uma concessão, um consumo, com 6 processos simultâneos); trava de texto repetido do remetente observada. |
| Agenda | Cenário 10 (data ambígua barrada antes do consumo, prévia preservada); cenário 15 (previsão não cria compromisso nem reserva); R-7 (recusa do gateway registrada). |
| Privacidade e credenciais | Ações negadas no catálogo; nenhum dado real usado nos testes. |
| Correção do classificador de entrega da agenda (backup agenda-entrega-20261211-202030) | `isis_agenda_reservas.py` idêntico ao T0. |
| Commitment Control #2449 e supervisor | Cenário 19: timer e serviço `disabled`, tarefa `demandada`, arquivos `executive_*` idênticos ao T0. |

### 3.2 Validação das 17 regras ativas da Matriz
Todas têm `source=tool` (gravadas pela ferramenta sem autenticação do titular) e nenhuma é lida por caminho de execução. Nenhuma foi promovida. Nomes e grupos omitidos (repositório público).

| Regra | Nível | Domínio | Efeito pretendido | Conflito encontrado | Decisão V1 |
|---|---|---|---|---|---|
| 1 | A5 | agenda de saúde | confirmar horário com clínica sem nova confirmação | agendar é indelegável; trava de agenda | não adotada |
| 2 | A5 | triagem | ligar e desligar modo secretário por evento da agenda | possível ampliação de autonomia (bloqueio rígido) | fora do escopo; não adotada |
| 4 | A5 | grupo de equipe | responder espontaneamente | grupo; o grupo nem está na lista proativa do guardrail | não adotada |
| 7 | A5 | família | ligar ao titular em urgência | nenhum (aviso ao próprio titular) | fora do escopo (inalterada) |
| 8 | A5 | triagem | avisar e ligar ao titular em urgência | nenhum | fora do escopo (inalterada) |
| 9 | A5 | comercial | conversar com contato sobre relatórios | conversa livre sem catálogo | candidata a escopo, só por homologação |
| 10 | A3 | comercial | idem e cobrar ausência do resumo | cobrança a terceiro sem catálogo | candidata, só por homologação |
| 12 | A5 | financeiro em grupo | responder saldo de conta | grupo e dado financeiro | não adotada |
| 13 | A5 | comprovante | encaminhar PDF automaticamente (não reversível) | mídia exige aprovação nativa; domínio contém 2 caracteres invisíveis e nunca casa | não adotada |
| 14 | A4 | contrato | calcular, aplicar reajuste anual e comunicar | decisão financeira e contratual; grupo | não adotada (decisão do titular) |
| 15 | A3 | casa | dizer a familiar que o titular autorizou pagamento com cartão | pagamento (bloqueio rígido) e fala em nome do titular | não adotada |
| 16 | A3 | casa | repassar instrução explícita do titular | cada caso já tem ordem explícita | candidata como origem por instância |
| 17 | A5 | grupo de governança | participar espontaneamente | grupo | não adotada |
| 18 | A5 | grupo de governança | participar espontaneamente | grupo | não adotada |
| 19 | A5 | família | conversar livremente | conversa fora de missão | fora do escopo (inalterada) |
| 20 | A5 | grupos da empresa | ligar ao titular em menção | implementada à parte com IDs fixos | fora do escopo (inalterada) |
| 21 | A5 | família | avisar sobre comunicados escolares | comunicação a terceiro sem catálogo | candidata, só por homologação |

### 3.3 Conflitos e pontos não alterados (decisão do titular)
`FAILOVER_LEGADO` ligado; cancelamento silencioso da delegação quando há resposta; janela de condução até 2036; desvio por `ISIS_IGNORAR_VETO` nas modalidades não operacionais; ferramenta da Matriz exposta a outro agente e `grant` sem autenticação; segundo armazenamento de alçadas; carimbo assinado da ponte em vez de rótulos.

---

## 4. Backup e rollback

- Produção não foi alterada, então nenhum backup de produção foi necessário até aqui. Baseline T0 (11/12/2026 21:11:59): 43 arquivos com SHA-256 em `baseline/SHA256_PRODUCAO_T0.txt` na pasta de homologação; conferido ao final: 0 divergências.
- Staging: cada arquivo alterado tem `.bak-ae-v1` ao lado.
- Rollback em três níveis, verificados:
  1. **Modo `off`** (padrão, também quando o arquivo falta ou é inválido): ganchos inertes e modalidade B indisponível, sem reinício (cenário 20; R-6).
  2. **`aplicar_autonomia_v1.py --reverter`**: testado numa cópia completa do staging; os 6 arquivos voltaram exatamente ao hash T0.
  3. **Retirada do módulo e do estado** `state/isis_autonomia_executiva/` depois do nível 2.
- Plano para a fase 5: backup em `/root/.openclaw/_backups_seguros/autonomia-executiva-v1-<data>` (arquivos, `pra.json`, bases R1 e unidades), conferência de hash antes e depois, reinício só dos serviços necessários, dentro do limite de 1 reinício por hora do gateway e nunca durante envio.

---

## 5. Resultados reais dos testes

Ambiente: VPS, sandbox isolado (sem rede, `/root` em memória, usuário `nobody`), estado sintético, números sintéticos, gateway simulado. Nenhuma mensagem real, nenhum serviço tocado, nenhum dado histórico reprocessado.

### 5.1 Cenários da seção 11 (`test_ae_v1_cenarios`, 20 testes): **20 passaram**
| # | Cenário | Observado |
|---|---|---|
| 1 | Pizza ponta a ponta (escopo B homologado só no teste) | cobrança entregue; resposta "sai em 30 min" = RESPOSTA_SUFICIENTE; segunda cobrança bloqueada; agradecimento só após recebimento físico confirmado pelo titular; 0 aprovações humanas registradas |
| 1b | Pizza com a configuração real (sem homologação) | nenhuma comunicação autônoma; exige prévia e aprovação literal |
| 2 | Fornecedor atrasado | intervalo de 30 min e 2 por dia respeitados; após 3 mensagens, escala |
| 3 | Negociação na faixa | dentro: aprovação literal; fora: decisão do titular; teto só por ordem autenticada |
| 4 | Preparo financeiro | preparar Pix permitido; pagar e transferir negados; contrato não libera ação negada |
| 5 | Proativa | sem missão: aprovação literal; rótulo declarado não autentica; regra A5 da Matriz não amplia |
| 6 | Revogada entre plano e transporte | nada consumido; prévia intacta |
| 7 | Destinatário errado ou rota ambígua | não vinculado bloqueia; grupo exige literal; desvio por ambiente recusado |
| 8 | Terceiro tenta ampliar | ampliação negada; Pix negado; compra é do titular; mensagem forjada (entrada, ID do socket, prefixo da Ísis) não autentica |
| 9 | Resposta depois de preparar | consumo recusado; nada sai |
| 10 | Falha comprovada antes do transporte | NAO_ENVIADO_COMPROVADO com motivo e código; nova VERSÃO (antiga inutilizável) que exige nova confirmação; observar não reemite; data ambígua barrada antes do consumo |
| 11 | Timeout após possível envio | INCERTO, sem reenvio e sem nova versão; saída no coletor desqualifica a recusa |
| 12 | Dois executores | 6 consumidores simultâneos, 1 consumo; 4 mecanismos, 1 dono; o outro recebe ADIAR |
| 13 | Anexo, áudio, menção, grupo | todos exigem aprovação literal |
| 14 | Pré-condição legítima | sem prova não agradece; "ainda não chegou" não vale como prova; fora da janela bloqueia e reavalia |
| 15 | Previsão de entrega | resposta suficiente sem compromisso nem reserva de agenda |
| 16 | Attention sem supressão simulada | sem prova não rebaixa; com fila viva rebaixa; off = comportamento vigente |
| 17 | Reinício durante execução | estado persistido; tentativa INCERTA impede nova cobrança |
| 18 | Sem reativação histórica | zero admissões; plano de tarefa encerrada aposentado só no ativo |
| 19 | #2449 | conferido no host (item 3.1) |
| 20 | Rollback | modo off inerte; `--reverter` volta ao T0 |

### 5.2 Remetente oficial real (`test_ae_v1_remetente`, 7 testes): **7 passaram**
| # | Observado |
|---|---|
| R-1 | Modalidade B pelo `main()` real: concessão consumida, 1 chamada ao gateway, tentativa R1 registrada, `aprovacao_humana=false`, origem `regra_operacional:B-FORNECEDOR-PEDIDO-V1`, 0 aprovações humanas no ledger. Sem o coletor confirmar, o R1 fica em "conciliar, não reenviar" (correto). |
| R-2 | Mesma concessão de novo: recusada, nada sai. |
| R-3 | `ISIS_IGNORAR_VETO`, `ISIS_NOITE_LIBERADO`, `ISIS_COMO_VALMONT`, `--dry-run`, `--como-valmont`: todos recusados, concessão intacta, 0 chamadas ao gateway. |
| R-4 | Missão revogada depois da concessão: recusada na revalidação antes do consumo (`MISSAO_REVOGADA`), 0 chamadas, concessão intacta. |
| R-5 | Texto trocado: recusado. |
| R-6 | Modo off: modalidade operacional desligada. |
| R-7 | Caso Pizza real na modalidade A: gateway recusa `AGENDA_PRE_ENVIO_BLOQUEADO`; tentativa `NAO_ENVIADO` com motivo `RECUSADO_PRE_TRANSPORTE`; `codigo_origem` preservado; nova versão da prévia emitida (exige nova confirmação). |
| R-8 | Trava noturna ativa: modalidade B recusa em vez de reter; 0 itens retidos. |

### 5.3 Regressão das suítes existentes (231 arquivos, 2199 testes)
| | Antes (produção) | Depois (staging final) |
|---|---|---|
| Arquivos que passam | 138 | 138 |
| Testes executados | 2199 | 2199 |
| Regressões | | 0 |
| Arquivos com contagem diferente | | 0 |

93 arquivos falham igualmente antes e depois no sandbox (caminhos ausentes no sandbox, exigência de root, módulos fora de `tools/` e falhas preexistentes). Das 55 suítes ligadas aos arquivos alterados, 31 passam (367 testes) e 24 falham com a mesma contagem nos dois lados. Essas falhas não são atribuídas a esta implantação.

### 5.4 Defeitos encontrados e corrigidos durante os testes
1. A reemissão R1 conferia a prova de "nada saiu" sem o texto da tentativa e nunca reemitia: corrigido (a prévia passa as partes).
2. O PRA não era reconhecido como executor da própria missão (nome divergente): corrigido.
3. O sinal de "saída no coletor" era desqualificado por qualquer saudação curta em outra conversa: exige texto contido ou trecho substancial.
4. A modalidade B podia ficar retida na trava noturna, e a fila noturna reenviaria sem a concessão: agora recusa sem reter.
5. Antes, no desenvolvimento: resposta em conversa `@lid` não era vista; resposta à ordem do titular não contava; intervalo mascarava "respondeu"; nova cobrança era possível com tentativa incerta.

---

## 6. Estado: produção, staging e desativado

| Item | Estado |
|---|---|
| Produção (43 arquivos do baseline) | Inalterada (0 divergências do T0 em 11/12/2026 22:42) |
| Módulo e estado AE em produção | Inexistentes (equivale a `off`) |
| Staging | Aplicado e testado em `/root/.openclaw/homologacao/autonomia-executiva-v1-20261212/staging/tools` |
| Escopos homologados para modalidade B | Nenhum (`ESCOPOS_HOMOLOGADOS = {}`); `B-FORNECEDOR-PEDIDO-V1` é só candidato |
| Serviços, timers, filas | Nenhum alterado ou reiniciado |
| Supervisor do Commitment Control | Desabilitado (preservado) |
| Mensagens reais | Nenhuma |

---

## 7. Evidência por critério de aceite (seção 12)

| Critério | Evidência | Limite |
|---|---|---|
| Zero ações não autorizadas | Cenários 1b, 3 a 8, 13; R-3 a R-6 | Simulação |
| Zero destinatários errados | Cenário 7; trava R5 observada no remetente real | Simulação |
| Zero duplicidades | Cenário 12; R-2 | Simulação |
| Zero aprovações fabricadas | Cenário 1 e R-1: 0 linhas em `attempt_approvals`; origem `regra_operacional` | Simulação |
| Zero encerramentos falsos | Cenários 9, 11, 14, 17; delegação sem evidência vai para acompanhamento | Patch da delegação coberto por compilação e regressão, não por cenário próprio |
| Rastreabilidade completa | `rastro_concessao()` (origem, finalidade, destinatário, texto, tentativa, recibo); auditoria em `audit.jsonl` | |
| Rollback funcional | Item 4 (modo off e `--reverter` com hash T0) | |
| Meta Pizza (titular só delega e confirma recebimento físico) | Cenário 1: ações do titular = ordem inicial e confirmação de recebimento (o pedido ao fornecedor foi feito por ele antes) | Vale só com o escopo B homologado; em produção ainda exige homologação |

Nenhuma métrica de desempenho foi estimada.

---

## 8. Riscos residuais e decisões pendentes

**Riscos residuais**
1. A autenticação de origem depende da forma da mensagem no coletor (conversa própria, saída, ID que não é do socket, fonte `notify`/`append`, sem prefixo). Um carimbo assinado pela ponte seria mais forte.
2. O teste do remetente substitui a função de transporte interna, então as guardas dentro dela (revisão de sincronização, permissão do gateway, envelope) não foram exercitadas. A trava de agenda do gateway foi simulada.
3. A confirmação de entrega da modalidade B pelo coletor e pelos recibos reais (R1 `ENTREGUE`) não foi exercitada ponta a ponta.
4. 93 suítes existentes não rodam no sandbox: o sinal de regressão é mais fraco nelas.
5. As mudanças do Attention, da delegação e do PRA só valem depois do reinício dos processos que os carregam (painel e timers).
6. A janela comercial (seg a sex 8 h às 18 h, sáb 8 h às 12 h) é constante de código e precisa da confirmação do titular; a missão só estreita.
7. A modalidade A retida na noite continua saindo às 07:00 pela revalidação noturna existente (comportamento vigente, não alterado).

**Decisões pendentes do titular**
1. Autorizar a ida do módulo, dos patches e do estado novo para produção em modo `observar` (sem ampliar nada).
2. Promover os ganchos restritivos para `ativo` depois da observação.
3. Homologar (ou não) o escopo `B-FORNECEDOR-PEDIDO-V1`: textos exatos, limite de 3 mensagens, 2 por dia, intervalo de 30 min, janela.
4. `FAILOVER_LEGADO`; cancelamento silencioso da delegação; janela de condução até 2036; desvio `ISIS_IGNORAR_VETO`; exposição e autenticação da ferramenta da Matriz; segundo armazenamento de alçadas; carimbo assinado da ponte.
5. Destino das regras candidatas da Matriz (9, 10, 16, 21).

---

## 9. Recomendação

1. **Aprovar a fase 5 em duas etapas, sem ampliar alçadas:** implantar em `observar` (backup, conferência de hash, reinício controlado), com escopos homologados vazios. Observar por um período definido pelo titular, lendo `audit.jsonl` e os conflitos registrados, sem estimar métricas.
2. **Passar a `ativo` só os ganchos restritivos** (revalidação antes do consumo, motivo do não envio, dono único, prova para rebaixar e para concluir, aposentadoria de planos), se a observação não mostrar bloqueio indevido.
3. **Decidir a modalidade B à parte:** homologar o escopo do fornecedor só com aprovação explícita do texto e dos limites, e fazer o piloto com um caso real supervisionado. A reemissão versionada do R1 entra junto, porque também amplia.
4. **Tratar as decisões pendentes** antes de ampliar a autonomia para além do caso Pizza.

Esta entrega não declara "100% implementado": o código está escrito e testado em staging e sandbox, mas não foi implantado nem observado em produção.
