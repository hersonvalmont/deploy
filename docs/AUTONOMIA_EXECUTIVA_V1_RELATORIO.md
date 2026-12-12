# Autonomia Executiva da Ísis V1.0 - entrega para aceite (GPT)

Data: 12/12/2026. Titular: Valmont. Arquitetura e aceite: GPT. Engenharia, implementação e testes: Claude Code.
Protocolos seguidos: PAEI V2.0, PECE V1.0, PECA V1.1, PIRC V1.0 (recuperados da Memória Governada).

**Estado em uma linha:** fases 0 a 4 executadas em staging e em sandbox isolado, seguidas de duas rodadas de revisão adversarial com correção e reteste; produção intocada (43 arquivos conferidos contra o baseline T0, zero divergências); nada ativado; a fase 5 (piloto) depende de aprovação específica. Este relatório não declara "100% implementado".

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
| D12 | Executor Autônomo dormente; Executive Layer ociosa; timer próprio do supervisor do Commitment Control desativado (#2449 aberta). O código do supervisor, porém, roda pelo triage (P10). | Preservados; P10 vai para decisão do titular. |

As correções dos verificadores adversariais (por exemplo: nem todo plano de intake recebe diagnóstico local; 22 de 57 saem antes do despacho) estão incorporadas acima.

**Achados preexistentes confirmados pelos verificadores C, D, E1 e E2 (fora do escopo da V1; não alterados, não atribuídos a esta implantação):**

| # | Achado preexistente | Por que importa para a autonomia |
|---|---|---|
| P1 | Aprovação R1 não prova aprovação humana: ordens gravadas pelo próprio agente pela ponte (`delegate_task_to_isis`) com marcadores de "texto aprovado" e a rotina recorrente geram `approval_id` por código; a confirmação de qualquer prévia é procedimental (o código não autentica o "ok" do titular). | A modalidade A depende do protocolo, não de prova. A V1 nunca registra a modalidade B como aprovação humana, mas não fecha esse caminho existente. |
| P2 | Envios de texto não exato (worker de delegação, respostas comuns) não passam pelo R1: sem prévia, sem ledger, sem verificação de integridade. | É a principal via autônoma já existente; a V1 não a amplia nem a fecha. |
| P3 | `liberar_envio_whatsapp` e `noite_liberar` aceitam uma frase fornecida pelo próprio agente como "o que o Valmont disse" e liberam veto, R5, guarda de destinatário e trava noturna por até 240 min. | Liberação autodeclarada; a modalidade B recusa `--liberado-retido` e variáveis de desvio. |
| P4 | A condução ("como Valmont") pode ser ligada pela ferramenta de atalho com texto passado pelo agente; foi religada 8 vezes entre 09 e 11/12, cada vez por 10 anos. Condução com menção vai a grupo sem R1. | A modalidade B recusa condução e como-Valmont. |
| P5 | A fila do gateway confia em qualquer pedido selado (HMAC) por processo root, inclusive `como_valmont`. | O selo prova integridade, não autoridade. |
| P6 | Recusas pré-transporte lançadas como exceção pelo gateway voltam sem `nada_enviado` e viram "incerto" (R1_CONCILIAR); `NAO_ENVIADO` fecha o alerta da tentativa. | A reconciliação da V1 trata incerto como incerto (sem reenvio), o que é correto, mas o caso fica parado. |
| P7 | Delegação: estado salvo uma vez no fim do lote (exceção depois de efeito externo repete envios no próximo minuto); resultado incerto é tentado de novo até 3 vezes; `envio_duplo` não protege tentativas com a mesma chave e reporta sucesso ao descartar; corrupção de `delegations.json` apaga tudo. | Risco de envio duplo fora da V1. |
| P8 | A delegação total ligada pela agenda desliga a verificação de condução humana de 6 h para todos os follow-ups; `--conversa-lida` (ou a variável) desliga a guarda de conversa em curso por autodeclaração. | Afeta o precheck que a V1 usa para o dono único (o dono único continua valendo). |
| P9 | Alertas: consolidação é reportada ao emissor como entrega; bloqueio por chave constante (por exemplo "sair") suprime alertas não relacionados por 24 h; a reescalada por crescimento de risco nunca dispara (o risco não é guardado). | Fora do escopo; registrado para decisão. |

**Achados preexistentes confirmados pelos verificadores F (caso Pizza e agenda) e G (painel e baseline), recebidos depois da primeira versão deste relatório (fora do escopo da V1; não alterados, não atribuídos a esta implantação):**

| # | Achado preexistente | Por que importa para a autonomia |
|---|---|---|
| P10 | O supervisor executivo (#2449) continua rodando a cada 3 h em modo silencioso (`run --no-notify`) pelo timer `isis-executive-triage`, e semanalmente pelo `isis-executive-deep`, embora o timer próprio do supervisor esteja desativado. Ele grava `task_watch` e os arquivos de atenção. | A restrição "supervisor desabilitado" não está cumprida por inteiro no host. A V1 não mexeu nisso; precisa de decisão do titular. |
| P11 | As travas de prontidão e de continuidade ao concluir uma tarefa são puladas quando o chamador declara a fonte `painel-web` ou `chatgpt-isis-context-bridge`. Entre 22:21 e 02:37 UTC desta noite, 34 tarefas foram concluídas pela ponte do GPT por esse caminho, com "autorizada pelo Valmont" só como texto livre na nota. | A regra de conclusão com evidência da V1 vale no caminho da delegação; conclusão por fonte declarada não passa por ela. |
| P12 | A prévia R1 não roda o veto de agenda do gateway: um texto que certamente será barrado recebe prévia e a aprovação é queimada na confirmação (caso Pizza). Prévias substituídas do mesmo destino continuam confirmáveis por 30 min (risco de envio duplo). Envio sem tarefa desliga a guarda semântica de duplicidade. | A V1 revalida a agenda antes do consumo (preserva a prévia), mas não muda a prévia em si. |
| P13 | `delegate_task_to_isis` não pede confirmação e dispara redação e envio; a trava de compra cai com o texto literal "aprovado pelo Valmont"; a liberação expressa roda antes de qualquer validação; um `/delegate` simples reabre e executa tarefa concluída. | Caminho autônomo existente, fora da V1. |
| P14 | O `grant` da Matriz grava regras ALLOW com fonte e frase livres, sem verificar o titular. | A V1 usa a Matriz só para restringir (A0 a A2); regra ALLOW nunca concede. |
| P15 | A aprovação de rascunho do chat do painel não exige sessão e aceita texto substituto (a aprovação não fica presa à prévia); o painel marca follow-ups de terceiros como respondidos e suprime a notificação de conclusão só com campos declarados; regras da guarda de destinatário falham abertas em exceção. | Supressão e aprovação sem prova, fora da V1. |
| P16 | Trava de agenda: reservas de 2 h e 24 h são gravadas antes do resultado do envio e não são liberadas se uma trava posterior ou o transporte falhar; o pré-filtro em JavaScript deixa passar aceites curtos que o Python verificaria ("O Valmont vai.", "Vamos manter."); `como_valmont` pula a trava. A exceção de monitoramento de entrega (correção de 11/12, preservada como pedido) aceita qualquer horário e qualquer destino em mensagem que case por inteiro. | Preservada; registrada como risco. |
| P17 | O agente operador tem shell root sem confirmação para comandos não destrutivos, capaz de alterar portões e registros (coletor, bancos R1 e do Control); a auditoria corta comandos em 500 caracteres e não guarda saída nem identidade do cliente. | Raiz de confiança: toda prova da V1 (coletor, ledger, estado) pressupõe que esse acesso não é usado para forjá-la. |
| P18 | Dono de tarefa é texto livre ("Ísis", "isis", "Valmont / Ísis"): donos compostos ficam fora do executor e do PRA. A retomada após reinício depende de uma deduplicação do remetente que não foi verificada. | Fora do escopo. |

Correção de fato do verificador F: são 4 envelopes de fila sem tarefa no caso Pizza (não 3), e o ajuste do classificador de entrega foi testado num diretório temporário antes da cópia para produção (uma suíte; as demais suítes da agenda não mostram execução).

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

O que foi criado e precisa de autorização para ir a produção: o módulo `tools/isis_autonomia_executiva.py` e o estado `state/isis_autonomia_executiva/` (arquivo `modo`, `autonomia.sqlite3` com as tabelas `concessoes` (com a marca `nao_enviado`), `acompanhamento`, `conflitos`, `ordens_usadas` e `revogacoes`, e `audit.jsonl`). Necessidade material: a concessão de uso único e o dono único por tarefa precisam de gravação atômica com trava; nenhum armazenamento existente cobre isso sem misturar responsabilidades (o ledger R1 é de tentativas e aprovações humanas, e a modalidade B não pode ser registrada como aprovação humana). Não é banco de tarefas.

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
| 10 a 13 | Plano fora de `active`/`external`, missão revogada, expirada, ação proibida, tarefa encerrada, rota inválida, decisão posterior do titular | BLOQUEADA |
| 14 a 20 | Escopo não homologado, ação fora do escopo, origem não autenticada ou alterada (texto, horário ou classe), destinatário não vinculado (janela de 72 h antes da ordem), texto fora do catálogo, campo do modelo não ancorado no destinatário e no texto do titular, requisito ausente | REQUER_APROVACAO_LITERAL |
| 21 a 26 | Fora da janela, histórico indisponível, tentativa incerta no plano ou no destinatário (todos os planos; com e sem o nono dígito é a mesma pessoa), resposta recebida, limite total da missão, limite diário/intervalo no plano e no destinatário | BLOQUEADA (reavaliar, conciliar ou escalar) |
| 27 | Matriz ilegível | REQUER_APROVACAO_LITERAL |
| 28 | Matriz (A0 a A2 só restringem; nunca ampliam) | REQUER_APROVACAO_LITERAL |
| 29 | Modo diferente de ativo | REQUER_APROVACAO_LITERAL (com `seria_permitida`) |
| 30 | Tudo satisfeito | PERMITIDA_MODALIDADE_B |

No consumo da concessão, a camada inteira roda de novo dentro da trava de escrita (`BEGIN IMMEDIATE`) com o plano relido: duas concessões distintas não passam juntas pelos limites.

Conflito entre regras bloqueia só a ação afetada; as ações internas continuam.

**Acompanhamento (quem cobra a mesma tarefa):** missão vigente (plano ativo ou externo, não revogada, não expirada) de ordem autenticada do titular, com executor definido, que assume a concessão de prazo mesmo que outro mecanismo a tenha > concessão vigente de 24 h de quem cobrou primeiro > novo pretendente. No modo `observar` o conflito é só registrado; no `ativo` o segundo mecanismo recebe ADIAR no precheck.

**Ordem do titular (o que uma mensagem autoriza):** autoria (conversa própria, saída, ID que não é do socket, evento do WhatsApp, sem prefixo da Ísis, não é reação, protocolo nem encaminhamento) não basta. Para anexar missão: no máximo 24 h, nunca futura, delega algo, trata do mesmo assunto do objetivo por palavra específica (palavras genéricas do domínio, como pedido, entrega e fornecedor, não contam), cita o destinatário nomeado ou a tarefa (#id), sem palavra de cancelamento, uso único. Uma missão vigente por tarefa. A revogação vale para a tarefa em todos os planos: nova missão só com ordem posterior à última revogação e à última ordem já usada na tarefa. Próxima revisão da missão em até 48 h.

**Decisão posterior do titular:** cancelamento claro (em qualquer conjugação) bloqueia a modalidade B se tratar do assunto ou tiver até 8 palavras; cancelamento ambíguo ("não precisa", "deixa comigo", "já resolvi") só se tratar do assunto; citar só outra tarefa (#id) não bloqueia; texto com o prefixo da Ísis só é ignorado quando sai do socket da Ísis (ID 3EB0).

**Evidência de resultado:** só a resposta do destinatário (mensagem recebida de uma rota do contrato, posterior à ordem, que não seja reação, protocolo nem encaminhamento) ou o recebimento físico confirmado pelo titular, citando o item da ordem, o destinatário ou a tarefa. Evento do Control (fonte declarada por quem chama) e tentativa R1 (envio da própria Ísis) entram só como registro. Ligar `observar` ou `ativo`: frase exata "autonomia executiva <modo>", no máximo 30 min, uso único. Desligar (`off`) é sempre permitido.

---

## 2. Arquivos, commits e diffs

Branch `claude/optimistic-maxwell-vkkok1` (repositório `hersonvalmont/deploy`). Diff desde `9a284e6`: 9 arquivos, 3992 inserções, nenhuma remoção (contando este relatório antes desta revisão).

| Arquivo | Papel |
|---|---|
| `src/isis_autonomia_executiva.py` (1642 linhas) | Módulo novo: contrato, estados semânticos, proveniência, origem do titular, resolvedor, concessão B, revalidação antes do consumo, reconciliação, evidência para o Attention, dono do follow-up, troca de modo autenticada, CLI. `ESCOPOS_HOMOLOGADOS = {}` e `REEMISSAO_R1_HOMOLOGADA = False`. |
| `patches/aplicar_autonomia_v1.py` | Aplicador por âncora (verifica âncoras, compila, recusa travessão, backup `.bak-ae-v1`, troca atômica, `--verificar`, `--reverter`) para 6 arquivos: R1, remetente, Attention, precheck, delegação, PRA. |
| `tests/test_ae_v1_cenarios.py` | 20 cenários da seção 11 e 19 testes das duas rodadas de revisão adversarial (21 a 39) contra os módulos reais de staging. |
| `tests/test_ae_v1_remetente.py`, `tests/ae_remetente_runner.py` | 9 testes (cenários R-1 a R-10) com o `main()` real do remetente oficial e gateway simulado. |
| `tests/ae_sandbox.sh` | Sandbox: namespace de montagem privado e sem rede, `/root` em memória com cópia das ferramentas, processo como `nobody` sem novos privilégios. |
| `tests/ae_regressao.py` | Regressão das 231 suítes existentes, antes e depois. |
| `docs/AUTONOMIA_EXECUTIVA_V1_DESENHO.md` | Desenho técnico. |

Commits: `847a68c`, `bf0a5af`, `bd76028`, `b10bd28`, `da39420`, `89e4616`, `760570f`, `f4e4763`, `709f460`, `bf31c87`, `d1972cb`, `a20d759`, `bfe63f3`, `4fa2d0d`, `1cbc3b1` (primeira versão deste relatório), `1731423`, `2af813a`, `bcc0273` (correções da rodada 1 e testes), `e7aa4bc` (relatório parcial), `143ea99` e `06dfa0c` (correções da rodada 2 e testes) e o commit desta revisão do relatório. O commit `4aef276` só restaura dois caches `.pyc` rastreados que uma limpeza local apagou por engano.

Hashes (SHA-256, 16 primeiros) produção T0 e staging final:

| Arquivo | T0 (produção, inalterado) | Staging | Marcas AE |
|---|---|---|---|
| isis_r1_integridade_v1.py | 79a6e09084b49945 | acaa87d4641e830c | 7 |
| isis_enviar_whatsapp.py | 43b9ec56e0825fe4 | 18e0da2eac024169 | 5 |
| isis_atencao_executivo.py | ab1212dfaad90bbd | ce73116b60f71abf | 1 |
| isis_followup_precheck.py | 73d39bf0e0f9a464 | 6fd93b6bebe4f11a | 1 |
| isis_delegation.py | 7f97409dacd894b8 | 72f6770a168b38c4 | 1 |
| isis_pra.py | f7c6a16577f72e09 | 3057d227b5522cdc | 4 |
| isis_autonomia_executiva.py | (não existe) | 0cef7087d5750b88 | novo |

Antes de reaplicar as correções, nas duas rodadas, `--reverter` devolveu os 6 arquivos de staging exatamente ao hash T0 (conferido arquivo a arquivo).

Resumo dos patches:
- **R1**: tabela `attempt_nao_envio` (motivo e código); `motivo_nao_envio()`; `preview_versions` (histórico, a consumida nunca volta); `recusa_comprovada()` (tentativa `NAO_ENVIADO`, sem IDs, sem recibo, motivo `RECUSADO_PRE_TRANSPORTE` com código da lista fechada, texto da tentativa presente e nenhuma saída equivalente no coletor); `reemissao_permitida()` só no modo ativo **e** com `REEMISSAO_R1_HOMOLOGADA` (desligada). A nova versão exige nova confirmação literal pelo protocolo R1; o código não autentica essa confirmação (ver P1), só impede reaproveitar a antiga.
- **Remetente**: modalidade `--r1-direto operacional` (só texto individual, real e exato; recusa dry-run, condução, nativo, como-Valmont, variáveis de desvio, trava noturna, anexo, menção, citação, balões próprios, retorno a terceiro, liberação de retido, `--conversa-lida`, `--manter-tratamento` e as variáveis que desligam a guarda); revalidação antes do consumo nas modalidades A e B (recusa preserva a prévia); consumo da concessão com `aprovacao_humana=False` e `r1_origem_aprovacao=regra_operacional:<escopo>`; recusa da autoridade no consumo com código próprio `AE_CONCESSAO_RECUSADA`; reserva R1 que falha depois do consumo marca a concessão como não enviada (ela continua consumida); motivo do não envio no attach; `codigo_origem` na resposta.
- **Attention**: rebaixa só com evidência operacional no modo ativo; erro na verificação no modo ativo não rebaixa; módulo ausente = comportamento vigente.
- **Precheck**: dono único do acompanhamento antes do ENVIAR final; erro na reivindicação só adia no modo ativo; módulo ausente = comportamento vigente.
- **Delegação**: no modo ativo, partes "concluídas" sem prova vão para `em_acompanhamento` com dono (Ísis), motivo e próxima ação de conferir evidência. O Attention não lista `em_acompanhamento`: quem revisa essas tarefas são as varreduras de limbo, follow-up executivo e fixer. Módulo ausente = comportamento vigente.
- **PRA**: bloqueio por missão revogada ou expirada (com missão presente, indisponibilidade do módulo bloqueia); janela da missão (horas e dias) só estreita e só vale no modo ativo (observar não muda o PRA); aposentadoria de plano de tarefa encerrada; bloco da missão na instrução do agente só no modo ativo.

---

## 3. Regras preservadas e conflitos

### 3.1 Preservadas (com prova)
| Trava | Prova |
|---|---|
| Destinatário (vínculo com a tarefa, rota) | Cenário 7; R-1 só passou com o contato em "Contatos desta tarefa" (trava R5 existente barrou antes). |
| Mídia, áudio, menção, citação, grupo | Cenário 13: todos exigem aprovação literal. |
| Condução e "como Valmont" | R-3: modalidade operacional recusa. |
| Anexo, menção, citação, balões próprios, retorno a terceiro, liberação de retido, conversa em curso (R7b) e apelido de família | R-3: modalidade operacional recusa cada um (inclusive `--conversa-lida`, `--manter-tratamento`, `ISIS_CONVERSA_LIDA` e `ISIS_GUARD_SEM_R7B`), 0 chamadas ao gateway. |
| Ordem do titular e evidência | Cenários 22, 34 e 36: ordem antiga, encaminhada, reusada, sem delegação, de outro assunto, só com palavras genéricas, sem citar o destinatário ou anterior a uma revogação da tarefa não autoriza. Cenários 14, 34 e 37: evidência vaga, em pergunta, antiga, encaminhada, repetida, de outro pedido, evento do Control ou envio da própria Ísis não vale. |
| Silêncio e trava noturna | R-8: modalidade operacional recusa sem reter (zero itens na fila noturna). Modalidade A mantém a retenção existente. |
| Duplicidade | Cenário 12 (uma concessão, um consumo, com 6 processos simultâneos); trava de texto repetido do remetente observada. |
| Agenda | Cenário 10 (data ambígua barrada antes do consumo, prévia preservada); cenário 15 (previsão não cria compromisso nem reserva); R-7 (recusa do gateway registrada). |
| Privacidade e credenciais | Ações negadas no catálogo; nenhum dado real usado nos testes. |
| Correção do classificador de entrega da agenda (backup agenda-entrega-20261211-202030) | `isis_agenda_reservas.py` idêntico ao T0. |
| Commitment Control #2449 e supervisor | Cenário 19: timer e serviço `disabled`, tarefa `demandada`, arquivos `executive_*` idênticos ao T0. O código do supervisor roda pelo triage (P10); não alterado. |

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
  1. **Modo `off`** (padrão, também quando o arquivo falta ou é inválido; sempre permitido, sem ordem do titular): ganchos inertes, nenhuma missão nova anexada, janela da missão ignorada e modalidade B indisponível, sem reinício (cenários 20 e 31; R-6).
  2. **`aplicar_autonomia_v1.py --reverter`**: testado numa cópia completa do staging e de novo no próprio staging antes de reaplicar as correções; nas duas vezes os 6 arquivos voltaram exatamente ao hash T0.
  3. **Retirada do módulo e do estado** `state/isis_autonomia_executiva/` depois do nível 2.
- Plano para a fase 5: backup em `/root/.openclaw/_backups_seguros/autonomia-executiva-v1-<data>` (arquivos, `pra.json`, bases R1 e unidades), conferência de hash antes e depois, reinício só dos serviços necessários, dentro do limite de 1 reinício por hora do gateway e nunca durante envio.

---

## 5. Resultados reais dos testes

Ambiente: VPS, sandbox isolado (sem rede, `/root` em memória, usuário `nobody`), estado sintético, números sintéticos, gateway simulado. Nenhuma mensagem real, nenhum serviço tocado, nenhum dado histórico reprocessado.

### 5.1 Cenários da seção 11 e das revisões adversariais (`test_ae_v1_cenarios`, 39 testes): **39 passaram** (execução `cenarios_r9`, staging final)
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
| 10 | Falha comprovada antes do transporte | NAO_ENVIADO_COMPROVADO com motivo e código; observar não reemite; ativo sem a chave de homologação não reemite; com a chave (só no teste), nova VERSÃO (antiga inutilizável) que exige nova confirmação literal pelo protocolo R1; data ambígua barrada antes do consumo |
| 11 | Timeout após possível envio | INCERTO, sem reenvio e sem nova versão; saída no coletor desqualifica a recusa |
| 12 | Dois executores | 6 consumidores simultâneos, 1 consumo; 4 mecanismos, 1 dono; o outro recebe ADIAR |
| 13 | Anexo, áudio, menção, grupo | todos exigem aprovação literal |
| 14 | Pré-condição legítima | sem prova não agradece; "ainda não chegou", "chegou!" sem dizer o quê, pergunta, mensagem anterior à ordem, encaminhada ou já usada não valem; fora da janela bloqueia e reavalia |
| 15 | Previsão de entrega | resposta suficiente sem compromisso nem reserva de agenda |
| 16 | Attention sem supressão simulada | sem prova não rebaixa; item de fila parado há mais de 6 h não prova; com fila viva recente rebaixa; off = comportamento vigente |
| 17 | Reinício durante execução | estado persistido; tentativa INCERTA impede nova cobrança |
| 18 | Sem reativação histórica | zero admissões; plano de tarefa encerrada aposentado só no ativo |
| 19 | #2449 | conferido no host (item 3.1) |
| 20 | Rollback | modo off inerte; `--reverter` volta ao T0 |
| 21 | Campos de estado injetados no contrato | evidência falsa, reconciliação no futuro, carimbos da origem e campos extras descartados; agradecimento continua exigindo prova |
| 22 | Ordem do titular | 25 h: recusada; sem delegação ou de outro assunto: recusada; encaminhada: não autentica; reuso em outro plano: recusado; revogada só é substituída por ordem nova posterior; vínculo de 80 h ou reação: não vincula |
| 23 | Decisão posterior do titular | cancelamento por áudio transcrito, mensagem curta, um termo do assunto ou ID 3EB0 sem prefixo bloqueia; citar explicitamente outra tarefa não bloqueia |
| 24 | Plano inativo e limites por rota | `review`, `cancelled`, `verified`, `waiting_owner` bloqueiam; novo plano para a mesma rota herda o intervalo da cobrança anterior |
| 25 | Duas concessões distintas em paralelo | só uma passa pela revalidação dentro da trava |
| 26 | Campos do modelo | nome livre, pedido inventado, destinatário sem nome ou nome não escrito pelo titular: exigem aprovação literal; agradecimento se identifica como Ísis |
| 27 | Ligar o modo | sem ordem, ordem de outro modo, ordem de 40 min, texto da Ísis, reuso e CLI sem ordem: recusados; ordem válida liga; off sempre |
| 28 | Matriz ilegível | exige aprovação literal |
| 29 | Prova para o Attention | missão de rótulo declarado não prova executor; missão de ordem autenticada prova |
| 30 | Missão vigente, dono e conclusão | conclusão só com evidência verificada; executor da missão assume o acompanhamento; missão revogada sai da consulta vigente e não permite conclusão |
| 31 | Modo off e janela por dia | off não anexa missão nem aplica a janela da missão; dias da janela valem; falha na reivindicação só adia no ativo |
| 32 | Destinatário com e sem o nono dígito | a outra grafia do mesmo número herda o histórico (dia, intervalo, incerteza); a consulta pela grafia exata, como antes, achava zero |
| 33 | Cancelamento por radical | "cancele", "esqueça", "não cobre mais", "pode parar", "parem", "cancelei", prefixo "Ísis:" digitado pelo titular e ambíguo com o assunto bloqueiam; ambíguo sem assunto, "deixa para depois" e prefixo vindo do socket da Ísis não bloqueiam; "liga para combinar" autoriza |
| 34 | Ordem e recebimento específicos | ordem sem citar o destinatário ou só com palavras genéricas: recusada; recebimento "do mercado", "da Amazon" ou "#90011": recusado; "#9001": aceito |
| 35 | Missão sem ordem autenticada | não define o dono do acompanhamento (não silencia os outros mecanismos) |
| 36 | Revogação por tarefa | segunda missão vigente na tarefa: recusada; ordem anterior à revogação em outro plano: recusada; ordem posterior: aceita |
| 37 | Evidência de resultado | evento do Control, envio da própria Ísis, resposta antiga, reação e encaminhada não provam; só a resposta posterior do destinatário permite concluir |
| 38 | Reserva R1 falha depois do consumo | sem banco R1 continua incerto; com a marca do remetente e sem registro R1, deixa de ser incerto; com registro R1 continua incerto; a concessão não volta a valer |
| 39 | Observar e revisão | observar não aplica a janela da missão no PRA (ativo aplica); próxima revisão acima de 48 h é recusada |

### 5.2 Remetente oficial real (`test_ae_v1_remetente`, 9 testes, cenários R-1 a R-10): **9 passaram** (execução `remetente_r9`, staging final)
| # | Observado |
|---|---|
| R-1 | Modalidade B pelo `main()` real: concessão consumida, 1 chamada ao gateway, tentativa R1 registrada, `aprovacao_humana=false`, origem `regra_operacional:B-FORNECEDOR-PEDIDO-V1`, 0 aprovações humanas no ledger. Sem o coletor confirmar, o R1 fica em "conciliar, não reenviar" (correto). |
| R-2 | Mesma concessão de novo: recusada, nada sai. |
| R-3 | `ISIS_IGNORAR_VETO`, `ISIS_NOITE_LIBERADO`, `ISIS_COMO_VALMONT`, `ISIS_CONVERSA_LIDA`, `ISIS_GUARD_SEM_R7B`, `--dry-run`, `--como-valmont`, `--citar`, `--mencionar`, `--liberado-retido`, `--retorno-de`, `--baloes-aprovados`, `--arquivo`, `--conversa-lida`, `--manter-tratamento`: todos recusados, concessão intacta, 0 chamadas ao gateway. |
| R-4 | Missão revogada depois da concessão: recusada na revalidação antes do consumo (`MISSAO_REVOGADA`), 0 chamadas, concessão intacta. |
| R-5 | Texto trocado: recusado. |
| R-6 | Modo off: modalidade operacional desligada. |
| R-7 | Caso Pizza real na modalidade A: gateway recusa `AGENDA_PRE_ENVIO_BLOQUEADO`; tentativa `NAO_ENVIADO` com motivo `RECUSADO_PRE_TRANSPORTE`; `codigo_origem` preservado; sem a chave de homologação a nova versão é recusada; com a chave (só no teste) a nova versão é emitida e exige nova confirmação literal. |
| R-8 | Trava noturna ativa: modalidade B recusa em vez de reter; 0 itens retidos. |
| R-9 | Cancelamento do titular depois da concessão, sem revogação formal: a revalidação dentro da trava recusa com `AE_CONCESSAO_RECUSADA`; nada consumido, 0 chamadas. |
| R-10 | Reserva R1 recusada depois do consumo (mesmo texto ainda pendente): `R1_LEDGER_INDISPONIVEL`, 0 chamadas, concessão consumida e marcada `reserva_r1_falhou`, sem tentativa incerta pendurada. |

### 5.3 Regressão das suítes existentes (231 arquivos, 2199 testes): **0 regressões** (execuções `regressao_antes` e `regressao_depois_final3`, staging final, depois da rodada 2)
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

### 5.5 Revisão adversarial, rodada 1 (revisor independente; cada achado verificado por outro subagente)
Todos os efeitos na modalidade B eram latentes (nenhum escopo homologado), mas foram corrigidos antes de qualquer homologação. Os veredictos vieram de verificadores que leram o código e a VPS em modo somente leitura.

| # | Achado | Veredicto | Correção | Teste |
|---|---|---|---|---|
| F1 | Contrato aceitava do chamador evidências, reconciliação e carimbos da origem | parcial (revogação já era zerada; texto da origem já era reconferido) | campos de estado e prova são do servidor; origem só com o que a verificação devolve | 21 |
| F2 | Origem provava autoria, não autorização: sem prazo, sem assunto, encaminhada, reuso entre planos, vínculo de 30 dias com reação ou protocolo, substituição de missão revogada | confirmado (8 encaminhamentos e reações reais observados no coletor) | prazo de 24 h, delegação e assunto, sem encaminhamento/reação/protocolo, uso único, vínculo de 72 h antes da ordem, substituição só com ordem posterior à revogação | 22 |
| F3 | Recebimento físico aceitava pergunta, mensagem antiga, sem assunto e encaminhada | confirmado | sem "?", posterior à ordem, diz o que chegou, uso único, sem encaminhamento | 14 |
| F4 | Decisão posterior do titular: ignorava áudio transcrito e exigia 2 termos do objetivo | parcial (a exclusão de IDs 3EB0 não tem efeito com o uso atual: nenhuma mensagem do titular com esse ID no coletor) | lê transcrição, inclui 3EB0, bloqueia com cancelamento sobre o assunto ou mensagem curta | 23 |
| F5 | Resolvedor ignorava o estado do plano; limites e incerteza contados por plano | confirmado | plano `active`/`external`; incerteza, dia, intervalo e "respondeu" pela rota em todos os planos | 24 |
| F6 | Corrida entre duas concessões distintas (revalidação fora da trava) | parcial (no remetente real a reserva por tarefa já serializa; `--liberado-retido` pulava essa reserva) | revalidação e consumo na mesma transação; operacional recusa `--liberado-retido` | 25, R-3 |
| F7 | Campos do modelo livres (até 40 letras no nome; pedido sem ligação) | confirmado | nome = destinatário do contrato escrito pelo titular; pedido escrito pelo titular; até 3 palavras | 26 |
| F8 | Modo trocado pela CLI sem autenticação | confirmado (o agente principal roda como root sem filtro de comando) | ligar exige ordem do titular com frase exata, recente e de uso único; off sempre | 27 |
| F9 | Reemissão R1 presa à mesma chave dos ganchos restritivos; comentário prometia confirmação que o código não exige | parcial (a falta de prova de aprovação é propriedade de toda prévia; ver P1) | chave própria `REEMISSAO_R1_HOMOLOGADA` desligada; comentário corrigido | 10, R-7 |
| F10 | Missão revogada ou expirada continuava valendo para dono e conclusão; impasse entre concessão de prazo e executor; conclusão por critério escolhido pelo agente | confirmado | consulta vigente; executor assume a concessão; conclusão exige ordem autenticada e evidência verificada | 30 |
| F11 | Prova do Attention aceitava fila parada e missão de rótulo | confirmado | fila de até 6 h; missão só com ordem autenticada | 16, 29 |
| F12 | Matriz ilegível não restringia | confirmado | ilegível exige aprovação literal | 28 |
| F13 | Modo off diferente do vigente (janela e texto da missão no PRA, anexo em off, dias da janela ignorados, módulo ausente bloqueando) | confirmado | off ignora a missão; não anexa; dias valem; módulo ausente = vigente; erro só bloqueia no ativo | 31 |
| F14 | Remetente: anexo, menção, citação; destino; prefixo; fila não reivindicada; IDs 3EB0 | parcial | operacional recusa anexo, menção, citação, balões, retorno e liberação; agradecimento se identifica. Conferido sem mudança: a troca para o telefone de entrega confirmado é do mesmo contato (trava existente); a desistência da fila é atômica (quem apaga o pedido primeiro vence), então "fila não reivindicada" prova que nada saiu | R-3, 26 |

### 5.6 Revisão adversarial, rodada 2 (dois revisores independentes, módulo e ganchos; cada um seguido de um verificador que tentou refutar)
Nenhum achado foi refutado. Todos os efeitos na modalidade B eram latentes (nenhum escopo homologado). Os verificadores também confirmaram, lendo o código: F1, F8, F9 e F11 se sustentam; o modo off é igual ao T0 em todos os ganchos; falha de importação equivale a off; o observar não bloqueia em nenhum gancho, com a exceção da janela do PRA (P2, corrigida); nenhum caminho de erro do resolvedor libera.

| # | Achado | Veredicto | Correção | Teste |
|---|---|---|---|---|
| R2-01 e P3 | O histórico do destinatário usava a grafia exata do número: com e sem o nono dígito viravam duas rotas (intervalo, limite diário e incerteza zerados), e a rodada 1 tinha trocado as checagens do plano pelas da rota | parcial (o intervalo caía para cerca de 10 min pela trava de tarefa do remetente; sem teto entre planos e tarefas para o mesmo contato) | histórico pelo mesmo critério da conferência da concessão (`mesma_rota`); plano e destinatário juntos | 32 |
| R2-02 | Cancelamento só em algumas conjugações ("cancele", "cancelei", "esqueça", "não cobre" passavam); texto do titular com prefixo "Ísis:" era ignorado | confirmado (prefixo digitado pelo titular: 0 casos em 3 meses) | radicais; ambíguos só com o assunto (ressalva do verificador); prefixo ignorado só com ID 3EB0 | 33 |
| R2-08 | "para de/com" sem limite de palavra ("para combinar", "deixa para depois") recusava ordem legítima e bloqueava missões | confirmado (0 casos reais em 612 mensagens) | limite de palavra | 33 |
| R2-03 | Palavras genéricas (pedido, entrega, fornecedor) provavam o assunto da ordem e do recebimento; "#205" casava "#2057" | confirmado | palavras específicas; ordem cita o destinatário ou a tarefa; recebimento cita item da ordem, destinatário ou tarefa; `#id` com limite de dígitos | 34, 26 |
| R2-04 | Missão sem ordem autenticada definia o dono do acompanhamento e silenciava os outros mecanismos por até 90 dias | confirmado (já existia antes da rodada 1) | só missão de ordem autenticada define o dono | 35 |
| R2-05 | Revogação só valia para o mesmo plano: um novo plano da tarefa reabria com ordem antiga não usada | confirmado | revogação registrada por tarefa; uma missão vigente por tarefa; ordem posterior à revogação e à última ordem usada | 36 |
| R2-06 | "Evidência verificada" aceitava evento do Control, tentativa da própria Ísis e resposta anterior à missão | parcial (nunca pior que o vigente: em off e observar a delegação já fecha pelo relato) | só resposta do destinatário posterior à ordem; evento e tentativa viram registro (inclui o achado P11 da verificação G) | 37 |
| R2-07 e P1 | Concessão consumida e reserva R1 falhando: a tentativa inexistente ficava incerta para sempre e bloqueava o destinatário em todos os planos | confirmado | o remetente marca o não envio; a conciliação confirma pela ausência do registro R1; a concessão continua consumida | 38, R-10 |
| R2-09 | Próxima revisão escolhida pelo chamador, sem limite, mantinha a prova do Attention viva por até 90 dias | parcial (exposição real só em planos externos) | revisão em até 48 h; sem renovação autoatestada | 39 |
| P2 | A janela da missão valia também no observar (mudava o PRA) | confirmado (efeito só restritivo) | janela e texto da missão no PRA só no ativo | 39 |
| P4 | A modalidade operacional aceitava `--conversa-lida`, `--manter-tratamento` e variáveis que desligam a guarda R7b | parcial (alcance estreito) | recusados | R-3 |
| P5 | Recusa da autoridade no consumo aparecia como falha do registro R1 | parcial (só diagnóstico) | código `AE_CONCESSAO_RECUSADA` | R-9 |
| P6 | Comentário da delegação dizia que o Attention vê tarefa em acompanhamento vencida | confirmado | comentário corrigido | |

**Registro de processo:** um revisor gravou por engano, na VPS, um arquivo temporário em memória (`/dev/shm/ae_scan_tmp.3023614`) com o texto de 155 mensagens da conversa própria do titular (sem números de telefone), legível por todos. Ele zerou o arquivo e restringiu a permissão na hora (conferido: 0 bytes, só root). O arquivo vazio continua lá porque apagar exige o OK do titular.

---

## 6. Estado: produção, staging e desativado

| Item | Estado |
|---|---|
| Produção (43 arquivos do baseline) | Inalterada (0 divergências do T0; última conferência em 12/12/2026, depois da rodada 2) |
| Módulo e estado AE em produção | Inexistentes (equivale a `off`) |
| Staging | Aplicado e testado em `/root/.openclaw/homologacao/autonomia-executiva-v1-20261212/staging/tools` |
| Escopos homologados para modalidade B | Nenhum (`ESCOPOS_HOMOLOGADOS = {}`); `B-FORNECEDOR-PEDIDO-V1` é só candidato |
| Reemissão versionada do R1 | Desligada (`REEMISSAO_R1_HOMOLOGADA = False`) |
| Serviços, timers, filas | Nenhum alterado ou reiniciado |
| Supervisor do Commitment Control | Timer próprio desativado (preservado); o código roda pelo triage a cada 3 h (P10, não alterado) |
| Mensagens reais | Nenhuma |

---

## 7. Evidência por critério de aceite (seção 12)

| Critério | Evidência | Limite |
|---|---|---|
| Zero ações não autorizadas | Cenários 1b, 3 a 8, 13, 21, 22, 26 a 28, 33 a 36, 39; R-3 a R-6, R-9 | Simulação |
| Zero destinatários errados | Cenário 7; trava R5 observada no remetente real | Simulação |
| Zero duplicidades | Cenários 12, 24, 25, 32 e 38; R-2, R-10 | Simulação |
| Zero aprovações fabricadas | Cenário 1 e R-1: 0 linhas em `attempt_approvals`; origem `regra_operacional` | Simulação |
| Zero encerramentos falsos | Cenários 9, 11, 14, 17, 30, 37; delegação sem evidência vai para acompanhamento | A regra de conclusão tem teste próprio (30); a chamada dentro do worker da delegação está coberta por compilação e regressão, não por cenário próprio |
| Rastreabilidade completa | `rastro_concessao()` (origem, finalidade, destinatário, texto, tentativa, recibo); auditoria em `audit.jsonl` | |
| Rollback funcional | Item 4 (modo off e `--reverter` com hash T0) | |
| Meta Pizza (titular só delega e confirma recebimento físico) | Cenário 1: ações do titular = ordem inicial e confirmação de recebimento (o pedido ao fornecedor foi feito por ele antes) | Vale só com o escopo B homologado; em produção ainda exige homologação |

Nenhuma métrica de desempenho foi estimada.

---

## 8. Riscos residuais e decisões pendentes

**Riscos residuais**
1. A autenticação de origem depende da forma da mensagem no coletor (conversa própria, saída, ID que não é do socket, fonte `notify`/`append`, sem prefixo, sem encaminhamento). Um carimbo assinado pela ponte seria mais forte. Mensagens do titular digitadas no WhatsApp Web ou Desktop (ID 3EB0) não autenticam como ordem (recusa segura), mas contam como possível cancelamento.
2. O teste do remetente substitui a função de transporte interna, então as guardas dentro dela (revisão de sincronização, permissão do gateway, envelope) não foram exercitadas. A trava de agenda do gateway foi simulada.
3. A confirmação de entrega da modalidade B pelo coletor e pelos recibos reais (R1 `ENTREGUE`) não foi exercitada ponta a ponta.
4. 93 suítes existentes não rodam no sandbox: o sinal de regressão é mais fraco nelas.
5. As mudanças do Attention, da delegação e do PRA só valem depois do reinício dos processos que os carregam (painel e timers).
6. A janela comercial (seg a sex 8 h às 18 h, sáb 8 h às 12 h) é constante de código e precisa da confirmação do titular; a missão só estreita.
7. A modalidade A retida na noite continua saindo às 07:00 pela revalidação noturna existente (comportamento vigente, não alterado).
8. A trava de modo e a de uso único valem para a CLI e para o código; um processo root que grave direto o arquivo `modo` ou o estado contorna as duas. Isso só se resolve fora do módulo (permissões ou canal próprio do titular).
9. A detecção de cancelamento é deliberadamente restritiva: uma mensagem curta do titular com cancelamento claro ("esquece", "para de", "cancela", em qualquer conjugação) bloqueia a modalidade B daquela missão (volta para a modalidade A); um condicional como "se ele cancelar, me avisa" também recusa a ordem. A missão segue só com ordem nova. Cancelamento ambíguo só conta quando trata do assunto.
10. Os prazos novos são constantes de código e precisam da confirmação do titular: ordem para anexar (24 h), vínculo do destinatário (72 h antes da ordem), fila viva (6 h), ordem para ligar o modo (30 min). A exigência de a ordem citar o destinatário (ou a tarefa) e de o recebimento citar o item, o destinatário ou a tarefa é estrita e pode precisar de ajuste no piloto. A próxima revisão da missão (48 h) também é constante.
11. Os achados preexistentes P1 a P18 (item 1.1) continuam valendo: em especial, a aprovação R1 da modalidade A não é provada pelo código, há caminhos de liberação autodeclarada, conclusões por fonte declarada pulam as travas (P11) e o acesso root do agente operador é a raiz de confiança de toda prova (P17).
12. Uma queda do processo entre o consumo da concessão e a reserva R1 deixa o destinatário bloqueado para a modalidade B até conciliação por decisão do titular; sem o banco R1 não se prova ausência (direção restritiva).
13. A prova de executor da missão para o Attention dura no máximo até a próxima revisão (48 h) e não tem renovação autoatestada: depois disso a demanda volta a aparecer para o titular.

**Decisões pendentes do titular**
1. Autorizar a ida do módulo, dos patches e do estado novo para produção em modo `observar` (sem ampliar nada).
2. Promover os ganchos restritivos para `ativo` depois da observação.
3. Homologar (ou não) o escopo `B-FORNECEDOR-PEDIDO-V1`: textos exatos (o agradecimento agora diz "aqui é a Ísis, assessora do Valmont"), limite de 3 mensagens, 2 por dia, intervalo de 30 min, janela, e os prazos do risco 10.
3a. Ligar (ou não) a reemissão versionada do R1 (`REEMISSAO_R1_HOMOLOGADA`), que também amplia.
4. `FAILOVER_LEGADO`; cancelamento silencioso da delegação; janela de condução até 2036; desvio `ISIS_IGNORAR_VETO`; exposição e autenticação da ferramenta da Matriz; segundo armazenamento de alçadas; carimbo assinado da ponte; achados preexistentes P1 a P18.
5. Destino das regras candidatas da Matriz (9, 10, 16, 21).
6. Supervisor do #2449 rodando pelo triage (P10): manter, ou desligar também `isis-executive-triage` e `isis-executive-deep`.
7. Conclusões por fonte declarada sem as travas de prontidão (P11), incluindo as 34 conclusões feitas pela ponte do GPT nesta noite.
8. OK para apagar o arquivo temporário vazio `/dev/shm/ae_scan_tmp.3023614` (item 5.6).

---

## 9. Recomendação

1. **Aprovar a fase 5 em duas etapas, sem ampliar alçadas:** implantar em `observar` (backup, conferência de hash, reinício controlado), com escopos homologados vazios. Observar por um período definido pelo titular, lendo `audit.jsonl` e os conflitos registrados, sem estimar métricas.
2. **Passar a `ativo` só os ganchos restritivos** (revalidação antes do consumo, motivo do não envio, dono único, prova para rebaixar e para concluir, aposentadoria de planos), se a observação não mostrar bloqueio indevido.
3. **Decidir a modalidade B à parte:** homologar o escopo do fornecedor só com aprovação explícita do texto, dos limites e dos prazos, e fazer o piloto com um caso real supervisionado. A reemissão versionada do R1 tem chave própria e entra só com decisão própria, porque também amplia.
4. **Tratar as decisões pendentes** antes de ampliar a autonomia para além do caso Pizza, a começar por P10, P11 e P17, que afetam o que conta como prova.

Esta entrega não declara "100% implementado": o código está escrito e testado em staging e sandbox, mas não foi implantado nem observado em produção.
