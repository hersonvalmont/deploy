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


---

## 10. Rodada 3 (devolução técnica do GPT: NÃO APROVADO)

Data: 12/12/2026. Escopo: só staging isolado e sandbox. Nada foi ativado, nenhuma alçada foi ampliada, nenhuma mensagem real saiu, nenhum serviço foi reiniciado e nenhuma tarefa histórica foi reaberta. A modalidade B e a reemissão R1 continuam desligadas (`ESCOPOS_HOMOLOGADOS = {}`, `REEMISSAO_R1_HOMOLOGADA = False`). Esta seção não declara "100% implementado" e não pede ativação produtiva.

**Estado em uma linha:** AE-01 a AE-09 corrigidos em staging, cada um com teste que reproduz o defeito e passa depois da correção; caso Pizza reproduzido com as janelas originais; P10 e P11 com patches separados, testados e NÃO aplicados; revisão independente seguida de verificações adversariais sucessivas, com os achados confirmados corrigidos e cobertos por teste (resultado da última no item 10.12); regressão sem nenhuma diferença entre antes e depois (dados sintéticos e dados reais somente leitura); nenhum arquivo de produção foi alterado por este trabalho.

### 10.1 Commits da rodada 3 (branch `claude/optimistic-maxwell-vkkok1`)
| Commit | Conteúdo |
|---|---|
| 2d75cee | Correções AE-01 a AE-08 e testes de reprodução (40 a 45) |
| db42e75 | R-15 mede a propriedade real (no máximo uma transmissão); ajuste de prazo no teste 14 |
| 9104f26 | AE-09 (ciclo no tick do PRA); AE-04 com próxima ação material; natureza da demanda fora da janela; testes 43, 46, 47 e 48 |
| 59383b5 | Metadados da AE no R1 em transação própria (AE-08); teste 49 |
| bf336f5, 0a172ec, 5f1af2a | Teste do transporte canônico real da delegação (AE-07), substituições documentadas, T-2 confere as permissões de saída limpas, T-4 sem o ambiente do envio encerrado |
| 456d01e | Patches separados P10 e P11, testes próprios; sandbox com loopback e cópia do painel |
| 8588ba2 | Infraestrutura de regressão (extensões, dados reais opcionais somente leitura, user namespace, runner com interpretador e modo) |
| 0c8a4eb | Rollback de dados endurecido; teste 45 na ordem segura; verificador de higiene de temporários |
| b540189 | Proposta de alçada para entrega em andamento (só para decisão do titular) |
| 11d3eb9, 2165657 | Higiene filtrada por tempo; pasta vazia de pessoas no sandbox; limite de tempo configurável no runner |
| aa4e086 | Cenário 50: tick real da delegação (AE-06) |
| 5240ef6 | Correções da revisão independente (autoridade, ciclo, delegação, P11, rollback); cenários 45b e 51 a 58 |
| 59f9023 | Plano verificado continua lendo respostas e a contradição desfaz a verificação; teste 14 isola a janela |
| 348c0ea, 60d37e7 | Correções da segunda verificação: autoridade da ordem, estado da cobrança, ciclo, P11 com citação do envio R1, trava do rollback conferida por processo filho; cenários 45c, 45d e 59 a 62; remetente R-16 e R-17 |
| ac8c7a9 | Restaura dois `.pyc` rastreados que a limpeza local apagou por engano (sem mudança de código) |
| e4090bc | Correções da terceira verificação: ordem e previsão lidas por lista de permissões, decisões posteriores do titular, madrugada, conclusão registrada antes do anúncio, modo off sem estrutura nova, rollback com falha fechada; cenários 45e, 63 e 64; P11-3c e 3d |
| 4ad75d8 | Cenário 52: ordem longa com frases aceitas e recorte na última frase inteira |
| 833b984 | Correções da quarta verificação: condição entre orações, objeto, vários horários, previsão por oração, decisões do titular por lista de permissões, conclusão depois de aposentar o plano, relato pela conferência, teto com registro quebrado; cenário 65 |
| 5870ed8 | Fase do pedido na conversa do destinatário e relato de status do titular; ajuste declarado no teste 59 |
| 4f2146b | Correções da quinta verificação; cenário 66; ajuste declarado no teste 65 |
| 4df538b | Correções da sexta verificação; cenário 67; ajustes declarados nos testes 33 e 61 |
| 027a791 | Efeitos restritivos vistos no staging: mensagem curta de outro assunto (cenário 46), marca de fechamento refeita; ajustes declarados nos testes 64 e 65 |
| e6f052c | Correções da sétima verificação; cenário 68 |
| 9005818 | Referência singular a outra tarefa só com a conjunção ("e o outro", "e esse") |
| 7720b36 | Objetivo no imperativo ou com papel de pessoa no primeiro sintagma não dá assunto à ordem; casos no cenário 68 |
| d3d158b | Correções da oitava verificação; cenário 69 |
| 33a82e6 | Correções da nona verificação; cenário 70; dois ajustes declarados no cenário 69, os dois para o lado restritivo (subteste EC-R9-4 invertido; controle "pergunta se a Paula vem amanhã" passa a bloquear) |

### 10.2 Hashes (sha256, prefixo de 16 caracteres)
| Arquivo em staging | sha256 |
|---|---|
| `isis_autonomia_executiva.py` (módulo novo) | `a3d081e4bacad218` |
| `isis_r1_integridade_v1.py` | `4d956a8eb273f59e` |
| `isis_enviar_whatsapp.py` | `62207fd3d5c2232f` |
| `isis_atencao_executivo.py` | `ce73116b60f71abf` |
| `isis_followup_precheck.py` | `6fd93b6bebe4f11a` |
| `isis_delegation.py` | `6e9fceb6c76c5b6e` |
| `isis_pra.py` | `d3dabc9a47eaedad` |

Produção: nenhum arquivo de produção foi alterado por este trabalho. Conferência contra o T0 às 17h46 de 12/12: 42 de 43 arquivos iguais. O que difere é `/root/isis-mcp-bridge/isis-poderes.js`, de outra frente de trabalho, fora do escopo desta homologação e não tocado aqui. O módulo da AE não existe em produção, o timer do supervisor executivo (#2449) continua desabilitado, o timer da triagem executiva continua habilitado e o serviço da delegação continua ativo.

### 10.3 AE-01 a AE-09: o que mudou e qual teste prova
Todos os testes rodam contra os módulos reais de staging no sandbox (sem rede, `/root` em memória, usuário `nobody`, números sintéticos). Reprodução: os testes 40 a 45 (AE-01 a AE-05 e AE-08) rodaram contra o staging da rodada 2 (execução `repro_staging_antigo`: 4 falhas e 2 erros) e passam agora. Os testes de AE-06 (50), AE-07 (R-11 a R-15, T-1 a T-5) e AE-09 (46, 47) não foram rodados contra o staging da rodada 2: exercitam funções que não existiam (revalidação tardia, ciclo no tick) ou, no caso do 50, mostram o comportamento antigo nos casos observar, off e módulo ausente.

| Item | Correção | Prova |
|---|---|---|
| AE-01 autoria x autorização | `verificar_origem_titular` prova só quem escreveu. O que a ordem autoriza sai do próprio texto, por ação concreta, e só restringe: sem verbo de contato com o terceiro a ordem autoriza só leitura; qualquer marca de leitura ou de "sem falar" vence; cada modelo de mensagem exige a própria finalidade na ordem (cobrar não autoriza agradecer). | Cenários 40 e 47 |
| AE-02 restrições cumulativas | Escopo, prazo e alcance do plano PRA, tentativa incerta, prazo real e ações condicionais do contrato e dependências entram todos; cada um só restringe, nenhum amplia por inferência. | Cenário 41 |
| AE-03 suficiência da resposta | Três saídas: suficiente encerra a cobrança, insuficiente ("não saiu", "anotado") permite reabrir, ambígua não encerra nem reabre e vai ao titular. Negação na mesma oração anula horário e status ("Não temos previsão de 30 min." não é previsão); pergunta, hesitação e horário sem contexto de entrega são ambíguos. | Cenário 42 |
| AE-04 evidência operacional | Plano não é execução: prova de executor exige missão vigente, ordem autenticada, executor responsável, avaliação recente do PRA e próxima ação material (etapa a despachar, tentativa em curso ou retorno agendado). Texto de próxima ação, tentativa incerta, etapas esgotadas, prazo vencido e missão revogada não provam; sem prova o Attention não rebaixa. | Cenários 43 e 29 |
| AE-05 resposta x objetivo | Estágios distintos: sem resposta, resposta recebida, resposta suficiente, objetivo realizado. Só um critério do catálogo fechado (`previsao_informada`, `recebimento_confirmado_pelo_titular`) chega a objetivo realizado; cada evidência é relida na fonte e conferida pelo hash gravado. | Cenários 44 e 30 |
| AE-06 anúncio só depois da evidência | No modo ativo a delegação decide antes de anunciar: sem `conclusao_permitida` o titular lê "relatou conclusão, estou conferindo" e a tarefa fica em acompanhamento com dono e motivo; a continuidade fica no próprio laço da delegação (sem scheduler novo), que encerra e só então anuncia quando a prova chega. Erro na verificação não anuncia nem encerra. Observar, off e módulo ausente mantêm texto, chave e fechamento vigentes. | Cenário 50 (tick real da delegação; só modelo, painel, Telegram, contexto e envio substituídos por gravadores) |
| AE-07 janela entre consumo e transporte | Revalidação tardia no remetente depois do consumo e da reserva R1, e de novo na delegação imediatamente antes de publicar o pedido ao gateway (cada repetição interna passa por ela): revogação, resposta nova do destinatário, decisão posterior do titular, tarefa encerrada, escopo não homologado, ambiente com rota alternativa. Concorrência: no máximo uma transmissão. | Remetente R-11 a R-15; transporte canônico real T-1 a T-5 |
| AE-08 compatibilidade, migração, desligamento, rollback | Off não cria estrutura nova; observar não muda o R1; os metadados da AE no R1 ficam em transação própria (falha deles, inclusive uma que desfaz a transação inteira, não leva junto o registro R1; sem o motivo a conciliação fica INCERTO); desligar para de gravar; o R1 original de produção funciona com os dados; rollback de dados com pré-condição e trava (item 10.11). | Cenários 45 e 49; R-6 |
| AE-09 ciclo real | Admissão da missão, retorno e evidência dentro do tick do PRA já existente (timer `isis-pra`), sob a trava que o tick segura: ordem autenticada, admissão, despacho com a missão no prompt, resposta registrada e avaliada, recebimento do titular fecha o critério. Sem scheduler, fila ou comando manual novos; não envia, não emite concessão, não fecha tarefa. | Cenários 46 e 47 |

Transporte canônico real (AE-07, `test_ae_v1_transporte`): roda o `_send_whatsapp_impl` inteiro de staging (permissões em arquivo, envelope assinado, gancho da AE antes de publicar, espera da fila). Substituídos, e listados no resultado de cada caso: o consumidor da fila (uma thread que confere o HMAC e grava a resposta, no lugar do plugin), a chave sintética, `isis_destinatario_guard.verificar`, `gateway_supports`, `prepare_send`, `env_hub` e `_rota_certa`. T-1 publica uma vez com MAC correto e fila vazia; T-2 revogação depois da permissão: `AE_REVALIDACAO_PRE_TRANSPORTE`, nada enviado, nada coletado, nenhuma permissão sobrando; T-3 resposta do destinatário: recusa com motivo `resposta_nova_do_destinatario`; T-4 revogação depois da coleta: um envio, e a concessão seguinte é recusada; T-5 sem concessão o gancho não age.

Janela residual, fora do código da AE: da publicação do pedido na fila até o `sendMessage` do gateway (outro processo). Uma revogação nesse intervalo não é vista.

**Ajustes de teste nesta rodada (nenhum para esconder falha):**
- R-15: a primeira versão exigia que o número de processos com `ok` igualasse o de transmissões, mas o que transmite volta como `R1_CONCILIAR` (o coletor do sandbox não confirma, como em R-1). A versão atual mantém "no máximo uma transmissão" e acrescenta duas exigências: a outra concessão é recusada com um código explícito de recusa, e cada transmissão corresponde a exatamente um processo que ficou para conciliar.
- Teste 14: a regra nova de AE-02 (prazo do plano vencido bloqueia) passava a bloquear o caso das 23h antes da janela; o prazo do plano e o prazo real da missão passam a cobrir as 23h para isolar a janela. O prazo vencido tem caso próprio no teste 41.
- Teste 47: a ordem "só verifica ... não fala com ninguém" agora não é admitida (o radical de cancelamento vale, direção mais restritiva) e ganhou caso próprio; o caso de ordem só de leitura passou a usar "só acompanha ... sem falar com ninguém".
- Testes P10 e P11: dois erros dos próprios testes (nome do arquivo sem o prefixo `tools/`; tarefa sintética sem prazo, exigido por gatilho do banco), corrigidos.

### 10.4 Caso Pizza
- **Cronologia real com as janelas originais** (cenário 48; sexta 11/12/2026: ordem 19h55, pedido 19h56, confirmação 20h01, cobrança 20h13): a cobrança das 20h13 é bloqueada pela configuração original e pela vigente; o PRA não despacha às 20h13; nenhuma concessão nem tentativa é criada. O silêncio é preservado.
- **Entrega em andamento x follow-up comercial:** a entrega em andamento não é adiada para a manhã seguinte e expira com o prazo real; o follow-up comercial espera a janela comercial.
- **Proposta de alçada** (`docs/AE_V1_PROPOSTA_ALCADA_ENTREGA.md`, escopo `B-ENTREGA-EM-ANDAMENTO-V1`): só para decisão do titular, NÃO implementada como autorização vigente. Inclui no máximo 2 mensagens por pedido, pergunta só depois do prazo informado mais 15 min (ou pedido mais 60 min), agradecimento só depois da confirmação de recebimento pelo titular, janela 08h00 às 22h30 no próprio dia da entrega, modelos sem horário, condições de parada, critérios de aceite e a ratificação da correção de 11/12 em `isis_agenda_reservas.py`.

### 10.5 Resultados dos testes (execuções reais na VPS, sandbox)
| Suíte | Resultado | Execução |
|---|---|---|
| Cenários (`test_ae_v1_cenarios`, 74 testes) | **74 passaram** | `cenarios_r12a` |
| Remetente oficial real (`test_ae_v1_remetente`, 16 testes: R-1 e R-3 a R-17) | **16 passaram** | `remetente_r12b` |
| Transporte canônico real (`test_ae_v1_transporte`, 5 testes) | **5 passaram** | `transporte_r12b` |
| Patch P10 (`test_p10_guarda_triage`, 8 testes) | **8 passaram** | `p10_r12b` |
| Patch P11 (`test_p11_conclusao_declarada`, 12 testes, venv do painel) | **12 passaram** | `p11_r12b` |
| `test_r1_silent` em user namespace (uid 0 dentro, 65534 fora) | **11 passaram** | `r1silent_r12` |

Todas as execuções acima são da cadeia `cadeia_r12`, sobre o commit 33a82e6, com o staging refeito do zero: reversão do patch, conferência dos 6 módulos contra a produção (todos iguais), reaplicação (6 aplicados) e cópia do módulo novo. Os cenários 66 a 70 reproduzem os achados da quinta à nona verificação e passam.

**Regressão das suítes existentes (232 arquivos), execuções `regr_antes_r12_*` e `regr_r12_*`:**
| | Antes (produção) | Depois (produção + staging) |
|---|---|---|
| Dados sintéticos: ok / falha / timeout | 152 / 79 / 1 | 152 / 79 / 1 |
| Dados reais somente leitura: ok / falha / timeout / sem teste | 171 / 59 / 1 / 1 | 171 / 59 / 1 / 1 |
| Testes rodados (soma, sintéticos / reais) | 2278 / 2278 | 2278 / 2278 |
| Diferenças de categoria, contagem de testes ou linhas de falha | | **0 nos dois casos** |

- A fração de suítes que passam (59,7% na rodada 2; agora 152/232 = 65,5% com dados sintéticos e 171/232 = 73,7% com dados reais) não é cobertura de código. Cobertura de código não foi medida.
- A infraestrutura nova recuperou 12 suítes com dados sintéticos em relação à rodada 2, sem mudar nenhum teste: conducao_baloes_20261127, isis_agenda_atividade, isis_agenda_livre, isis_cartoes_decisao, isis_cartoes_upsert_estavel, isis_decisao_executa, isis_destinatario_guard_v2, isis_eco_ordem, isis_negociacao_natural, isis_precedencia_autorizacao, pessoas_nome_telefone, r1_v14. Nenhuma piorou.
- Com dados reais passam mais 20 suítes que dependem de cadastro real (entre elas fixer_limites_contato, fixer_r11_proprios, isis_destinatario_guard e isis_ref_externa). Uma suíte passa com dados sintéticos e falha com os reais, igual antes e depois: `test_isis_pessoas_confirmar_alerta` (a fila real de confirmações muda o caso "de dia sai um aviso"). `test_amarilis_migracao_20261125` é um script com verificações próprias (24 aprovadas) que não usa o executor do unittest.
- **Suítes de R1, PRA, follow-up, envio e condução (25 arquivos, 356 testes):** passam 18 com dados reais e 16 com sintéticos, os mesmos números antes e depois e sem nenhuma diferença. As que falham falham igual antes e depois, com as mesmas linhas de falha: isis_pra (test_20, relógio real), isis_followup_precheck (preexistente, ver abaixo), isis_envio_cadeia (tempo), r1_silent (exige root; passa em user namespace), auditoria_empresas_2049, isis_conversa_2049 e isis_pix_correlacao. A causa dessas três últimas não foi investigada nesta etapa; com dados sintéticos falham também isis_ref_externa e numero_vira_nome, que passam com os dados reais.
- **Prioritárias (R1, PRA, follow-up, Fixer, delegação, envio):** com dados reais, 30 de 40 passam. As 10 que falham falham igual antes e depois e não são atribuídas à AE: comprovante_retry, agente_via_enviador, followup_precheck, r7b_contexto_grupo, wa_retry_via_enviador, pergunta_sem_resposta e r1_remaining (falhas preexistentes da própria suíte contra o código vigente: o mesmo erro aparece no "antes", que é o código de produção); isis_pra test_20 (relógio real); envio_cadeia (tempo); r1_silent (exige root; passa em user namespace). `faketime` não está instalado e não foi instalado (seria mudança no sistema).

### 10.6 Infraestrutura de teste (sem alterar testes para mascarar falha)
- Sandbox: loopback ligado; cópia dos patches e do painel (código e venv); esquemas do preexec; extensões do pipeline de política e da guarda de saída do WhatsApp (sem arquivos `*.bak-*` e sem a configuração do autopiloto de condução); pasta vazia `state/isis_pessoas_modulo`.
- Dados reais opcionais (`AE_DADOS_REAIS=1|2`): cópias `.backup` de tarefas, chat da tarefa e pessoas (e do coletor, com 2) num tmpfs de 2 GB, diário DELETE, dono root e modo 0444; a montagem da origem é desfeita antes de rodar.
- Suítes que exigem root rodam em user namespace (`tests/ae_userns.py`): uid 0 dentro, 65534 fora, sem novos privilégios.
- Runner: interpretador por suíte (venv do painel quando a suíte pede), modo script quando há bloco principal, saída mascarada (telefones e e-mails), categorias ok, falha, nenhum_teste e timeout, limite configurável.

### 10.7 Achados preexistentes P10 e P11: patches separados, testados e NÃO aplicados
- **P10** (`patches/p10_guarda_supervisor_triage.py`, alvo `isis_executive_audit_runner.py`): a triagem executiva continua inteira; só a chamada do supervisor do #2449 passa a depender do timer próprio dele estar habilitado (`systemctl is-enabled` igual a `enabled`; qualquer erro conta como desabilitado). Com o timer desabilitado, como hoje, o supervisor não roda e a pulada fica registrada; a verificação de integridade continua rodando. `--plan` mostra o que faria sem executar. Recusa arquivo com hash diferente do original; idempotente; reversão confere o hash. Teste: 8 de 8.
- **P11** (`patches/p11_conclusao_fonte_declarada.py`, alvo `main.py` do painel): conclusão com fonte declarada da ponte só passa pelos portões de prontidão quando traz `whatsapp:N` canônico, de uso único, recebido do contato da tarefa depois da criação, da última mudança de status e do vínculo do contato, que CITA um envio registrado no livro R1 para a própria tarefa e cujo texto afirma a conclusão (lista de permissões); `attachment:N` deixou de valer para fonte declarada; grupo recusa. Sem isso grava `completion_review_required` e devolve 409, sem mudar o status. Limite: quem escreve no coletor local consegue forjar a resposta (P17). Painel web com sessão válida continua isento. As 34 conclusões históricas não são reabertas. Teste: 12 de 12 (casos 3b, 3c e 3d acrescentados nas verificações).

### 10.8 P1 a P18 depois da rodada 3
| # | Estado |
|---|---|
| P1 | Inalterado. A modalidade B nunca registra aprovação humana (R-1: 0 linhas em `attempt_approvals`), mas o caminho existente da ponte continua. |
| P2 | Inalterado. O transporte canônico da delegação agora tem teste real do gancho da AE (T-1 a T-5); os textos não exatos continuam fora do R1. |
| P3, P4 | Inalterados. A modalidade B recusa liberação retida, condução e como-Valmont (R-3). |
| P5 | Inalterado. T-1 confere o HMAC: integridade, não autoridade. |
| P6 | Inalterado no gateway. Com a AE ligada o motivo do não envio fica registrado em transação própria (AE-08). |
| P7, P8, P9 | Inalterados. |
| P10 | Patch pronto e testado (10.7), não aplicado; depende do titular. |
| P11 | Patch pronto e testado (10.7), não aplicado; depende do titular. |
| P12 | Parcial em staging: a AE revalida a agenda antes do consumo (a prévia não é queimada); a prévia em si não mudou. |
| P13, P15, P18 | Inalterados. |
| P14 | Inalterado. A Matriz só restringe na AE; regra ALLOW nunca concede. |
| P16 | Inalterado. A proposta de alçada pede a ratificação da correção de 11/12. |
| P17 | Inalterado; investigação no item 10.9. Continua sendo a raiz de confiança de toda prova. |

**Achado novo (P19), preexistente e fora da AE:** em `/tmp` há arquivos legíveis por usuários locais. Correção do que a versão anterior desta seção dizia: as pastas `/tmp/isis-anexo-*` têm modo 700 e dono root, então os PDFs 644 dentro delas não ficam acessíveis a outros usuários. O que fica legível é `/tmp/composio` (pastas 755, arquivos 644; ferramenta de conector) e scripts soltos 644 em `/tmp` (`dbg_t07.py`, `t07.py`, `patch_rep.py`, `patch_rep2.py`, `ei_v1111.tgz` e `.b64`). Na conferência `r12` apareceu também um PDF 644 em `/tmp/isis_envio_mcp` (pasta 755 de root, componente de envio de produção), legível por usuários locais. O usuário local `isis-browser` existe. Nada foi lido por dentro e nada foi apagado. Decisão do titular.

### 10.9 Fonte autenticável de autoridade (investigação, nada implementado)
Hoje a origem do titular é provada pela forma da mensagem no coletor, e o coletor pode ser forjado por quem tem root na VPS (P17); o arquivo de modo também é um desvio para quem tem root. Opções, em ordem de força, todas dependentes de decisão do titular:
1. **Pushover prioridade 2 com confirmação:** a confirmação (`acknowledged_by`) fica registrada no servidor do Pushover e pode ser consultada pela API; forte contra forja local desde que nenhuma credencial de cliente do Pushover do titular (que permitiria confirmar em nome dele) fique na VPS.
2. **Bot dedicado do Telegram para o titular,** conferindo o remetente no update recebido do servidor do Telegram; o token fica na VPS, então só vale com separação de usuários.
3. **Passkey (WebAuthn) no painel:** assinatura pelo aparelho do titular; a chave pública precisa ficar fora do alcance do agente.
4. **Separação de usuários:** o agente operador sem root e sem escrita no coletor, nos bancos R1 e do Control e no arquivo de modo. É o que torna 1 a 3 vinculantes.
5. **HMAC ou TOTP** só com verificador externo; com o segredo na mesma VPS não prova nada contra root.

### 10.10 Higiene dos revisores
- Os prompts dos revisores e verificadores desta rodada são de leitura: proibido gravar arquivo, criar temporário ou copiar dado pessoal.
- Verificador `tests/ae_higiene_tmp.py`: lista `/tmp`, `/var/tmp` e `/dev/shm` até profundidade 3 (caminho mascarado, modo, dono, tamanho), conta como novo só o que não está na linha de base e surgiu depois dela, sinaliza arquivo regular legível e qualquer coisa em `/dev/shm`. Nunca lê conteúdo, nunca apaga.
- Conferência desta etapa (`higiene_tmp_r12.json`, modo 600, mesma linha de base): 3.765 entradas novas e 1.006 sinalizadas, contra 2.556 e 688 na conferência `r4`. Das 320 sinalizadas que surgiram entre as duas, nenhuma é deste trabalho. A classificação foi feita só por caminho, modo, dono e data, sem ler nada por dentro:
  - 251 em `/tmp/composio` (ferramenta de conector);
  - 5 em `/tmp/isis-anexo-*` (pastas 700 de root);
  - 3 em `/tmp/claude-0` (cache de outra sessão);
  - 60 em 19 pastas `/tmp/tmp*`, todas 700 de root, com nomes de bancos e scripts de teste (`tasks.sqlite3`, `gov.sqlite3`, `fake_openclaw.sh`, `sent.log`); os arquivos 644 dentro delas não ficam acessíveis a outros usuários. 16 dessas pastas foram criadas às 15h02, quando nenhuma execução deste trabalho estava rodando. As outras 3 foram criadas às 14h54, durante uma regressão deste trabalho (`regr_antes_r6_sint`). As mesmas suítes rodaram mais 12 vezes depois (r7 a r12) sem deixar nada em `/tmp`, então a origem provável é outro processo, mas isso não está provado;
  - 1 PDF de 160 KB, modo 644, em `/tmp/isis_envio_mcp` (pasta 755 de root, criada às 14h38, com o nome do componente de envio). Ele fica legível para usuários locais e entra no P19.
  Nada foi apagado (decisão do titular, item 10.14). As saídas de reversão e aplicação do patch desta etapa (`ae_rev_r12.json`, `ae_apl_r12.json`) foram gravadas direto na pasta de evidências, com modo 600. Os dois arquivos deste trabalho que ficaram em `/tmp` desde a conferência `r4` (`/tmp/ae_apl_r4.json` e `/tmp/ae_rev_r4.json`, nomes de arquivo e hashes, sem dado pessoal) continuam lá, com modo 600, à espera da decisão do titular.
- As revisoras e verificadoras rodaram localmente, fora da VPS, com `umask 077`, `python3 -B` e dados sintéticos; o sandbox usa `/tmp` privado em memória. Nenhuma delas criou arquivo na VPS.
- Correções de higiene feitas em etapas anteriores e registradas aqui: um arquivo de conferência de higiene foi gravado com modo 644 e restrito a 600 (hoje todos os `higiene_tmp_*.json` estão com 600); uma revisora rodou Python sem `-B` na cópia local do repositório e regravou caches `__pycache__` locais. Os dois `.pyc` rastreados pelo git estão iguais ao commit, e desde então todas as execuções locais usam `python3 -B`.
- O arquivo residual `/dev/shm/ae_scan_tmp.3023614` (0 bytes, modo 600) foi preservado, como pedido.

### 10.11 Rollback de dados endurecido (`patches/rollback_dados_ae_v1.py`)
- Pré-condição: modo da AE desligado (arquivo ausente ou `off`); senão devolve código 2 e não muda nada. Lista os arquivos que ainda carregam o patch.
- Sob trava exclusiva (`begin exclusive`; banco em WAL é recusado): conta as tabelas, copia o arquivo, confere a cópia (`integrity_check` e contagens iguais), só então remove as tabelas da AE, reconta e confirma.
- O backup do PRA é relido e comparado antes de mudar os planos.
- Cenário 45 confere primeiro a recusa com o modo em observar (código 2, núcleo intacto, nenhum backup criado) e depois o rollback real.

### 10.12 Revisão independente da rodada 3
Revisão independente (workflow com uma revisora por dimensão e verificação adversarial). Na primeira execução, as verificações de três dimensões e a revisão da infraestrutura de testes pararam por limite de uso; os achados foram então conferidos por reprodução (testes novos que falhariam no código anterior) e por leitura. Uma segunda verificação adversarial rodou depois das correções (resultado no fim desta subseção).

**Achados da revisão e correções (commits 5240ef6 e 59f9023):**

| Achado | Gravidade | Correção | Prova |
|---|---|---|---|
| AUT-01 previsão | importante | "em", "daqui" e "até" sozinhos não são contexto de entrega; promessa de retorno ("te retorno em 20 min"), hesitação e "sem previsão" em qualquer oração tornam a resposta ambígua | Cenário 52 |
| AUT-02 verbo e destinatário da ação | importante | Cobrar só como verbo; "me avisa", "pra mim" e "confirma pra mim" são pedidos ao titular; "avisa o status" não é contato; verbo genérico de contato ("fala com", "manda mensagem") não autoriza mais o modelo de agradecimento | Cenário 52 |
| AUT-03 condição e prazo na ordem | importante | Qualquer condição ou data escrita na ordem ("se", "caso", "só depois que", "amanhã", "até as", dia e hora) deixa a ordem só de leitura; ficam de fora só as condições que o próprio escopo garante ("se atrasar", "quando chegar") | Cenário 52 |
| AUT-04 resposta ingerida tarde | importante | A revalidação antes da publicação usa a mesma referência do consumo (última concessão anterior, ordem, reconciliação); histórico ilegível recusa | Cenário 54 |
| AUT-05 suspensão | importante | Pausa, espera, "deixa que eu", "eu mesmo" bloqueiam; também conta mensagem digitada pelo titular na conversa do destinatário; mensagem da própria Ísis não conta | Cenário 53 |
| AUT-06 texto truncado | menor | A autorização é decidida sobre o texto integral da ordem (não gravado) | Cenários 40 e 52 |
| AUT-07 restrições depois do consumo | menor | A revalidação antes da publicação confere de novo restrições reais do plano e do contrato e a janela de contato | Cenário 54 |
| AUT-08 falha aberta na modalidade A | menor | Estado do PRA ilegível recusa (prévia preservada); revogação com emissão da prévia desconhecida recusa; exceção no gancho do remetente, no modo ativo, recusa também a modalidade A | Cenário 54 |
| EC-01 chave do critério | importante | A chave fica amarrada ao plano: entrega só conclui pelo recebimento confirmado pelo titular; `previsao_informada` só em plano cujo objetivo é obter a previsão; vale a última resposta suficiente que nenhuma posterior desdiz | Cenários 55 e 56 |
| EC-02 cursor congelado | importante | Cursor por ordem de ingestão (rowid), por conversa, avançando sobre tudo o que foi lido (aceito ou não); pega mensagem que entrou tarde com horário antigo | Cenário 56 |
| EC-03 reconciliação só do tick | importante | A reconciliação avalia todas as respostas desde a última reconciliação: ambígua sem suficiente depois suspende; suficiente seguida de resposta que a desdiz suspende; só insuficientes reconciliam | Cenário 56 |
| EC-04 revogação depois da ordem | importante | Mensagem posterior do titular que cancela ou suspende o assunto bloqueia a admissão | Cenário 57 |
| EC-05 ordem de duas tarefas | importante | A ordem candidata de todos os planos sem missão é calculada antes; a que serve a mais de uma tarefa é ambígua para todas | Cenário 57 |
| EC-06 limite sem rodízio | importante | Rodízio por grupo (retorno e admissão) com cursor em arquivo próprio da AE (0600); o corte é registrado | Cenário 57 |
| EC-07 etapa pendente fora da janela | importante | Etapa pendente só prova execução se o PRA pode despachá-la antes do prazo; revisão de autorização não prova | Cenário 58 |
| EC-08 falha de leitura apaga a marca | importante | Leitura do Control com falha distinta de tarefa inexistente; a marca só sai depois de leitura bem-sucedida | Cenário 51 |
| EC-09 natureza pelo prazo do agente | importante | Critério de recebimento físico = entrega em andamento, independentemente do prazo do plano; passadas 12 h da ordem, nem concessão nem etapa externa do PRA (o plano vai à revisão do titular; em observar só registra) | Cenários 58 e 48 |
| EC-10 falha transitória | menor | Comparação sem acento; falha do coletor no registro levanta erro, não grava evidência não verificada e não avança o cursor daquela conversa | Cenário 56 |
| EC-11 marcas órfãs e prazo infinito | menor | Sem missão vigente, sem ordem autenticada ou sem critério no catálogo, o titular confirma na hora; fora do modo ativo, ou com conferência há mais de 48 h, o relato vai ao titular (tarefa aguardando o Valmont) | Cenário 51 |
| EC-12 ordens mais antigas | menor | As 500 mensagens mais recentes da janela de 24 h | Cenário 56 |
| DR-1 referência fabricável no P11 | importante | Só `whatsapp:N` recebido do contato da tarefa, posterior à criação da tarefa, à última mudança de status e ao vínculo do contato, de uso único; `attachment:N` deixou de valer para fonte declarada (a mesma API sem autenticação grava o anexo e o evento dele) | P11-3, 3b, 3c e 5 |
| DR-2 total de planos | menor | Conferência pelos ids dos planos lidos sob a mesma trava da alteração | Cenário 45b |
| DR-3 rollback não atômico entre bancos | menor | Duas fases: copia e confere todos os bancos antes de remover; se um falha na remoção, as tabelas da AE dos anteriores são recriadas a partir da cópia (estado DESFEITO); qualquer exceção termina com relatório PARCIAL e o caminho das cópias | Cenário 45b |
| DR-4 marca da delegação no rollback | menor | A marca entra no inventário e na simulação; com `--aplicar`, cópia conferida de `delegations.json`, remoção da marca e lista das tarefas para decisão do titular (o status no painel não é mudado) | Cenário 45b |

**Defeito encontrado ao rodar os cenários novos (commit 59f9023):** depois que a previsão realizava o objetivo, o plano ficava "verificado" e o ciclo parava de ler respostas, então uma resposta posterior que desdiz ("na verdade ainda não saiu") nunca era registrada. Agora o plano verificado pelo ciclo continua lendo respostas enquanto a missão vale; se o objetivo deixa de estar realizado, a verificação é desfeita, o plano vai à revisão do titular e um incidente é aberto. Limite: se a tarefa já tiver sido fechada nesse intervalo, ela não é reaberta (só o incidente avisa).

**Ajustes de teste por causa das correções (nenhum para esconder falha):**
- Testes 30, 37 e 44: a combinação "objetivo de receber a pizza" com a chave `previsao_informada` passou a ser recusada no anexo (EC-01); os casos de previsão usam agora objetivo e critério de previsão. A combinação recusada tem caso próprio no cenário 55.
- Teste 50, caso B: a delegação passou a usar `conferencia_da_delegacao`; a falha simulada vai para `avaliar_conclusao`, que as duas funções usam. A expectativa não mudou.
- Teste 14: a restrição de entrega em andamento (12 h) bloqueia o caso das 23h antes da janela, conforme a hora em que o teste roda. O teste registra e confere o resultado sem isolar (andamento ou janela, conforme o caso) e, para isolar a janela, amplia o prazo de andamento só naquele trecho. A restrição tem caso próprio no cenário 58.
- P11-3: a expectativa mudou de "anexo íntegro conclui" para "409" (DR-1). P11-5 usava como prova uma mensagem de dez/2025, anterior à tarefa; agora usa mensagem atual, e o caso antigo virou recusa no P11-3c.

**Segunda verificação adversarial (depois de 5240ef6 e 59f9023).** Quatro revisoras (autoridade, evidência e ciclo, dados e rollback, testes e infraestrutura), cada uma seguida de uma verificadora que tentou refutar. Dos 24 achados de autoridade, evidência e dados da primeira revisão, 16 foram dados como fechados e 8 como ainda abertos ou parciais (a revisora de testes apontou ainda 7 sem prova suficiente); os 27 achados que essa rodada levantou foram todos CONFIRMADOS pelas verificadoras. Correções nos commits 348c0ea e 60d37e7 (ac8c7a9 só restaura dois `.pyc` rastreados que a limpeza local apagou por engano).

| Achado | Gravidade | Correção | Prova |
|---|---|---|---|
| AUTORIDADE-1 condição escondida pelo complemento | importante | O "se/quando" só é complemento logo depois do verbo de verificação ou do objeto dele, nunca depois de conjunção ou vírgula; marcadores de tempo ("daqui a", "em N min", "depois do", "lá pelas", "fim do") contam como condição | Cenário 59 (tabela de frases) |
| AUTORIDADE-2 "se atrasar" sem garantia | importante | "Se atrasar" deixou de ser isento e virou condição verificada: com horário previsto escrito pelo titular, a cobrança só vale depois dele mais 10 min (antes disso BLOQUEADA, para reavaliar); sem horário previsto, exige aprovação literal; "quando chegar" só é isento quando condiciona o agradecimento, que exige recebimento físico confirmado; a revalidação antes da publicação confere a mesma condição | Cenário 59 |
| AUTORIDADE-3 substantivo, terceiro e objeto | importante | Só verbo no imperativo no começo da oração; objeto explícito precisa ser o destinatário, o papel ou palavra do objetivo; "sem" nega; o #id não dispensa o objeto | Cenário 59 |
| AUTORIDADE-4 negação longe da previsão | importante | Negação sem limite de palavras e oração negada que não é só status tornam a resposta ambígua | Cenário 60 (tabela de previsões) |
| AUTORIDADE-5 estado da cobrança ignorado | importante | O resolver e a revalidação leem o estado da cobrança (encerrada ou suspensa bloqueia) e a resposta registrada ainda não reconciliada; reconciliação por referências | Cenário 60 (resposta tardia e estado pendente) |
| AUTORIDADE-6 3EB0 e nomes curtos | importante | Mensagem 3EB0 na conversa do destinatário só sai da leitura se o livro R1 registra envio da Ísis com aquele id; nomes de 3 letras contam | Cenário 60 |
| AUTORIDADE-7 horário informativo anulava a ordem | menor | Horário previsto ("chega às 21h") não é condição da ação; fica gravado como dado da condição de atraso | Cenário 59 |
| AUTORIDADE-8 recebimento decidido em 500 caracteres | menor | Confirmação decidida sobre o texto integral relido na fonte; negação tardia rejeita; outra #tarefa recusa | Cenário 60 |
| EVIDENCIA_CICLO-1 ordem depois das 20h | importante | Fim do andamento conta na reabertura da janela da manhã para ordem noturna: a etapa externa não sai na manhã seguinte | Cenário 61 (horários fixos) |
| EVIDENCIA_CICLO-2 etapa pendente além do andamento | importante | A prova por etapa pendente fica limitada também pelo fim do andamento | Cenário 61 |
| EVIDENCIA_CICLO-3 ordem de duas tarefas | importante | A ordem candidata é conferida contra todas as tarefas abertas, não só as já candidatas únicas | Cenário 61 |
| EVIDENCIA_CICLO-4 conclusão anunciada e depois desdita | importante | Conclusões anunciadas ficam registradas; se a verificação é desfeita, a delegação reabre a tarefa como aguardando o Valmont e avisa o titular uma vez (chave própria) | Cenário 61 (delegação real com gravadores) |
| EVIDENCIA_CICLO-5 respostas reconciliadas sem avaliação | menor | Resposta descartada pelo retorno e não avaliada suspende a cobrança em vez de reconciliar | Cenário 60 |
| EVIDENCIA_CICLO-6 plano verificado roubava confirmação | menor | Plano verificado continua lendo só as respostas do destinatário; não consome confirmação do titular | Cenário 61 |
| EVIDENCIA_CICLO-7 encaminhamento sem ler a tarefa | menor | A delegação lê a tarefa em qualquer modo antes de encaminhar ao titular; tarefa encerrada remove a marca; leitura vazia mantém | Cenário 62 |
| EVIDENCIA_CICLO-8 falha transitória vira estado permanente | menor | Releitura da ordem com coletor indisponível não rejeita a confirmação; falha dentro da avaliação estrita marca conclusão pendente e não desfaz a verificação | Cenário 61 (falha real de leitura do coletor) |
| DADOS_ROLLBACK-1 vínculo gravável pela mesma API | importante | P11 só aceita resposta do contato que CITA (stanzaId) um envio registrado no livro R1 para a própria tarefa, com texto que afirma a conclusão; grupo recusa | P11-3b, 3d e 5 |
| DADOS_ROLLBACK-2 reuso com zero à esquerda | importante | Referência canônica (`whatsapp:N` sem zeros nem espaços) e uso único pelo número | P11-3c |
| DADOS_ROLLBACK-3 trava perdida na cópia | importante | Cópia por processo filho; depois da cópia, outro processo confere que a trava continua (senão nada é removido); integridade conferida depois do commit | Cenários 45c e 45b |
| DADOS_ROLLBACK-4 corrida com o tick da delegação | menor | Exige o serviço da delegação parado (senão código 2 e nada muda) e confere inode, mtime e tamanho de `delegations.json` desde a leitura antes de trocar o arquivo | Cenários 45b e 45d |
| TESTES_INFRA-1 caminho aberto do P11 sem teste | importante | Casos novos: vínculo posterior seguido de mensagem sem citação, grupo, negação, pergunta, citação de envio de outra tarefa | P11-3d |
| TESTES_INFRA-2 falha simulada na própria função | menor | Falha provocada na leitura do banco (`_ro` do coletor e do Control), com contagem de disparos | Cenários 51-H e 56 |
| TESTES_INFRA-3 ordem das respostas no EC-03 | menor | Sequência do achado original: ambígua seguida de insuficiente posterior; suficiente seguida de "Beleza" | Cenário 56 |
| TESTES_INFRA-4 ponta a ponta não exercitava o erro antigo | menor | Tenta `confirmar_recebimento`, que a classificação antiga liberava, e confere o motivo | Cenário 52 |
| TESTES_INFRA-5 P11-4 vazio | menor | Texto do teste diz que a recusa vem do formato (anexo não vale para fonte declarada) | P11-4 |
| TESTES_INFRA-6 cenários que não exercitavam o achado | menor | 45b cria um plano PRA durante o rollback e confere que ele continua ativo; 57 roda o ciclo com 30 planos (25 no primeiro tick, os 30 no segundo) | Cenários 45b e 57 |
| TESTES_INFRA-7 correções sem cenário | menor | Ordem longa (texto integral), exceção no gancho do remetente com `confirmado` no modo ativo, prévia de missão revogada, mensagem que cita outra #tarefa | Cenários 52 e 60; remetente R-16 e R-17 |

**Defeito real encontrado ao escrever o cenário 45c (corrigido em 60d37e7):** a conferência de que a trava exclusiva continuava depois da cópia rodava no mesmo processo. Dentro do mesmo processo o SQLite não enxerga a perda da trava do sistema (o `close()` do descritor da cópia libera a trava POSIX, mas a conexão do mesmo processo continua respondendo "travado"). A conferência passou para um processo filho; o 45c prova as duas direções: com a cópia feita no próprio processo o rollback recusa ("trava exclusiva perdida durante a cópia") e preserva as tabelas.

**Ajustes de teste nesta etapa (nenhum para esconder falha):**
- Cenário 45b: o rollback agora exige o serviço da delegação parado; o teste confere a recusa com o serviço ativo (código 2, nada muda) e, para os demais casos, substitui só a consulta ao estado do serviço por "inactive".
- Cenário 48: a ordem real do caso Pizza ("cobra se atrasar", sem horário previsto) agora pede aprovação literal mesmo com o escopo hipoteticamente homologado (caso B, mais restritivo que antes). Para continuar isolando a janela original (B2 e D), o teste usa uma variante da ordem com o horário escrito ("chega às 20h"); B2 também confere a recusa antes do horário. A ordem padrão da fixture dos outros cenários passou a escrever o horário previsto ("chega em 30 min").
- Cenário 58: o caso das 11 h usa relógio fixo (origem às 13h) em vez da hora em que o teste roda.
- Cenário 52 (TI-4): o motivo aceito é qualquer um do conjunto de recusa de ação fora do contrato ou da ordem, porque a restrição do contrato é conferida antes da do escopo.
- P11-3b, 3c e 5 passaram a usar resposta que cita um envio R1 da tarefa (DR-1); P11-4 teve o texto corrigido.
- Cenários 51-H e 56: a falha deixou de ser simulada na função corrigida e passou a ser injetada na leitura real do banco.

**Terceira verificação adversarial (depois de 348c0ea, 60d37e7 e ac8c7a9).** Mesmo formato: quatro revisoras e quatro verificadoras. Dos 27 achados da segunda verificação, 14 foram dados como fechados (AUTORIDADE-7 e 8; EVIDENCIA_CICLO-2, 3, 5 e 6; DADOS_ROLLBACK-2 e 3; TESTES_INFRA-2 a 7) e 13 como parciais: fechavam o caso citado, mas uma variante próxima ainda reproduzia. As revisoras acharam ainda 8 defeitos novos, quatro deles introduzidos pelas próprias correções (AUTORIDADE-N1 e N2, EVIDENCIA_CICLO-N1 e N2). As verificadoras CONFIRMARAM os 21 itens, parciais e novos. Correções no commit e4090bc; 4ad75d8 ajusta o cenário 52.

**Mudança de abordagem na leitura da ordem.** As três rodadas anteriores corrigiram a leitura da ordem com listas de proibição: palavras de condição, de tempo, de cancelamento, verbos de leitura. Cada rodada achou uma variante fora da lista. Agora a ordem é lida por uma **lista de permissões**. Cada oração precisa se encaixar em uma forma conhecida: verbo de acompanhamento ou leitura; verbo de cobrança ou pergunta dirigido ao destinatário da rota ou a um papel genérico; agradecimento; horário informado; "se atrasar"; "até chegar"; "quando chegar" só no agradecimento. Também há uma regra para o objeto: só vale o nome do destinatário, um papel genérico, um substantivo do objetivo que não seja nome de pessoa, ou #id e número de pedido. Qualquer oração fora dessas formas deixa a ordem inteira só de leitura, e o mesmo vale para pergunta, retratação ("não precisa", "espera"), pedido de aprovação ("só com meu ok", "me mostra antes") e cancelamento. O custo é conhecido e foi aceito: uma frase legítima que a gramática não conhece também fica só de leitura, e o titular aprova pelo caminho atual. A avaliação da previsão do fornecedor passou para o mesmo princípio: ao lado de uma previsão só cabem previsão, status negado ou palavras neutras; com qualquer outra oração, a resposta é ambígua.

| Achado | Gravidade | Correção | Prova |
|---|---|---|---|
| AUTORIDADE-1 condição depois da vírgula, marcadores de tempo, "depois" no começo | importante (parcial) | Lista de permissões: condição, tempo ou data em qualquer posição é oração não reconhecida | Cenário 63 (tabela de frases só de leitura) |
| AUTORIDADE-2 "quando chegar" atravessando "e" e "confirma com" | importante (parcial) | "Quando chegar" só é aceito colado ao agradecimento | Cenário 63 |
| AUTORIDADE-3 objeto em outra oração, sem artigo, pergunta no começo | importante (parcial) | Toda oração com verbo de contato exige objeto aceito; pergunta torna a ordem só de leitura | Cenário 63 |
| AUTORIDADE-4 dúvida sem negação ("ninguém sabe", "impossível dizer", "incerto", "mentira, nem saiu") | importante (parcial) | Previsão por lista de permissões; status negado ao lado de status afirmado é ambíguo | Cenário 63 (tabela de previsões) |
| AUTORIDADE-5 cobrança encerrada voltava a reconciliada | importante (parcial) | Encerrada só muda para suspensa; `marcar_reconciliado` recusa com cobrança encerrada ou suspensa e com resposta registrada ainda não avaliada como insuficiente | Cenário 63 (suficiente ingerida tarde, "Blz" depois) |
| AUTORIDADE-6 nomes de 2 letras | importante (parcial) | Nome do destinatário com 2 letras conta; preposições do nome não | Cenário 63 |
| AUTORIDADE-N1 "em 10 horas" lido como 10h do relógio | importante (novo, das correções) | "Em", "daqui a" e "dentro de" com horas contam da ordem; hora do relógio só com "às", "para as", "até as" ou no formato hh:mm | Cenário 63 (condições) |
| AUTORIDADE-N2 pessoa do objetivo aceita como objeto | importante (novo, das correções) | Do objetivo só valem substantivos que não são nome de pessoa (nada depois de "da", "do", "para", "com", nem palavra com maiúscula) | Cenário 63 |
| AUTORIDADE-N3 retratação ou aprovação dentro da ordem | importante (novo, preexistente) | A ordem que traz "?", suspensão, cancelamento ambíguo ou pedido de aprovação fica só de leitura | Cenário 63 |
| AUTORIDADE-N4 cancelamento com palavras fora da lista; "já chegou" | importante (novo, preexistente) | Desconsidera, deixa quieto, não quero mais, não vou mais querer, risca, dispensa, anula; recebimento relatado pelo titular (na conversa própria ou na do destinatário) barra a cobrança no resolver e na revalidação antes da publicação | Cenário 63 |
| EVIDENCIA_CICLO-1 ordem da madrugada | importante (parcial) | Ordem das 00h às 07h59 sai do andamento na abertura do mesmo dia (escolha restritiva: ordem às 07h50 sai às 08h) | Cenário 64 (relógio fixo) |
| EVIDENCIA_CICLO-4 conclusão desfeita só com plano verificado | importante (parcial) | A conclusão anunciada é marcada como desfeita em qualquer estado do plano | Cenário 64 (evidência pela linha de comando, plano ativo) |
| EVIDENCIA_CICLO-7 tarefa oculta ou com completed_at | menor (parcial) | A delegação usa a mesma regra de tarefa encerrada do módulo | Cenário 64 (observar e ativo) |
| EVIDENCIA_CICLO-8 outras falhas de leitura no modo estrito | menor (parcial) | Rota sem conversas e conversa própria ilegível levantam erro: a verificação não é desfeita e a avaliação fica pendente | Cenário 64 |
| EVIDENCIA_CICLO-N1 conclusão registrada depois do painel | menor (novo, das correções) | Registro ANTES do fechamento, com o estágio conferido duas vezes; o ciclo que desfaz durante a chamada ao painel encontra a linha e a marca; nesse caso nada é anunciado e o tick seguinte devolve a tarefa ao titular; falha do registro não fecha, não anuncia e mantém a marca | Cenário 64 (corrida e falha injetadas) |
| EVIDENCIA_CICLO-N2 modo off criava a pasta da AE | menor (novo, das correções) | `conclusoes_desfeitas` só lê e só se o banco existir | Cenário 64 |
| DADOS_ROLLBACK-1 P11 com "N recebi", "ñ chegou", "Nunca chegou", promessa | importante (parcial) | Conclusão por lista de permissões (afirmação, palavras neutras e do título, que não podem ser de tempo nem de promessa); negação inclui "n" e "nunca" | P11-3d |
| DADOS_ROLLBACK-4 estado do serviço e gravação concorrente | menor (parcial) | Estado do serviço com falha fechada (só `inactive` ou `failed` com a unidade carregada); reconferido logo antes da troca; depois da troca, espera e reinventário: marca de volta é falha | Cenário 45e |
| DADOS_ROLLBACK-N1 falha depois do commit | menor (novo, preexistente) | Remoção já gravada entra em `removidos` e é restaurada | Cenário 45e |
| TESTES_INFRA-1 reconhecimento e promessa concluíam no P11 | importante (parcial) | Mesma correção do DADOS_ROLLBACK-1 | P11-3d |
| TESTES_INFRA-N1 P11-3c não isolava o uso único | menor (novo) | A mensagem passa a citar o envio da tarefa ALVO, já usada por fonte isenta em outra tarefa com referência não canônica; há um controle sem uso anterior e um caso de referência não canônica | P11-3c |

**Ajustes de teste nesta etapa (nenhum para esconder falha):**
- Cenário 52: a tabela de ordens passa o nome do destinatário e o objetivo da missão, como a criação da missão já faz. Sem eles, as três ordens legítimas da tabela também ficariam só de leitura, que é o lado restritivo. Na ordem longa, a premissa do teste ("o recorte de 500 caracteres autorizaria") deixou de valer, porque o recheio antigo tinha frases fora da lista e o corte caía no meio de uma palavra. O recheio passou a usar frases aceitas, e o recorte termina na última frase inteira antes do caractere 500. A asserção principal não mudou: a leitura inteira dá só leitura.
- Cenários 45b e 45d: a espera depois da troca de `delegations.json` foi zerada só por velocidade. A espera é testada no 45e, com relógio próprio.

**Quarta verificação adversarial (depois de e4090bc e 4ad75d8), incompleta.** Rodaram as revisoras de autoridade e de evidência e ciclo. A revisora de dados e testes e as duas verificadoras que tentariam refutar pararam no limite de uso da plataforma antes de começar. Por isso os achados abaixo **não passaram por verificadora independente**: cada um foi conferido por reprodução, com o código anterior carregado ao lado do novo e com o cenário 65, que falharia no código anterior. A dimensão de dados e testes (P11, rollback, infraestrutura) não teve quarta revisão. Correções nos commits 833b984 e 5870ed8.

Fechamento dos 21 itens da terceira verificação, segundo as duas revisoras que rodaram: 11 fechados (AUTORIDADE-5, 6, N1 e N3; EVIDENCIA_CICLO-1, 7, 8 e N2; e, pela leitura das revisoras, nenhum regresso nesses) e 8 parciais (AUTORIDADE-1, 2, 3, 4, N2 e N4; EVIDENCIA_CICLO-4 e N1). Os itens de dados e testes (DADOS_ROLLBACK-1, 4 e N1; TESTES_INFRA-1 e N1) ficaram sem reavaliação. As revisoras acharam 6 defeitos novos: dois introduzidos pela lista de permissões da terceira rodada (AUTORIDADE-M1 e M2), três preexistentes que a gramática nova não fechou (AUTORIDADE-M3, M4 e M5) e um introduzido pela correção da terceira rodada (EVIDENCIA_CICLO-M1).

| Achado | Gravidade | Correção | Prova |
|---|---|---|---|
| AUTORIDADE-M1 condição do agradecimento ou do relato não alcançava a cobrança seguinte (inclui as variantes de AUTORIDADE-1 e 2) | importante (regressão da terceira rodada) | Oração com condição ("me avisa quando ele retornar", "agradece quando a nota chegar") seguida de cobrança ou agradecimento deixa a ordem só de leitura; a condição "quando chegar" do agradecimento só aceita como sujeito o assunto da missão | Cenário 65 (5 frases e controles, entre eles a ordem padrão) |
| AUTORIDADE-M2 "o novo" e "o número novo" aceitos como objeto (variante de AUTORIDADE-3) | importante (regressão da terceira rodada) | "numero" e "novo" valem só na cauda ("pedido número 205", "de novo"), nunca como objeto | Cenário 65 |
| AUTORIDADE-N2 pessoa do objetivo com artigo ou depois de outro verbo | importante (parcial) | Objeto aceito do objetivo: só o primeiro sintagma nominal (objeto direto do verbo inicial). As demais palavras do objetivo só descrevem o assunto na cauda, nunca como objeto | Cenário 65 (5 objetivos) |
| AUTORIDADE-M3 primeiro horário da ordem como base do atraso | importante (preexistente) | Mais de um horário informado, ou horário só de saída, deixa a base desconhecida: "se atrasar" pede aprovação literal | Cenário 65 |
| AUTORIDADE-4 e M4 dúvida, promessa ou assunto alheio dentro da oração da previsão | importante (preexistente, não latente) | Lista de permissões também dentro da oração com horário ou status; palavra fora da lista torna a resposta ambígua (nem encerra nem reabre a cobrança); "passo", "mando", "informo" e afins contam como promessa | Cenário 65 (13 ambíguas e 6 controles) |
| AUTORIDADE-M5 "avisa que não chegou" virava agradecimento | menor (preexistente) | O complemento "que" do agradecimento só aceita afirmação de recebimento | Cenário 65 |
| AUTORIDADE-N4 cancelamento e recebimento fora da lista ("ignora", "larga mão", "já veio", "peguei") | importante (parcial) | Mensagem do titular sobre o assunto passa por lista de permissões: só cumprimento ou agradecimento, pergunta de status ou a mesma ordem repetida não contam; qualquer outra é decisão posterior. Na conversa do destinatário, mensagem do titular depois da ordem (fora a do próprio pedido, que é o vínculo) que não seja cumprimento, recebimento ou cancelamento também é. Recebimento relatado aceita "veio", "peguei", "retirei", "busquei" (só para barrar a cobrança; a confirmação que conclui continua estrita) | Cenário 65 (13 casos) |
| EVIDENCIA_CICLO-4 conclusão desfeita depois que o PRA aposenta o plano | importante (parcial) | Plano com conclusão anunciada ainda vigente continua no ciclo em qualquer estado ('retired', 'review') enquanto a missão vale; a avaliação encontra a missão por essa conclusão; plano fora de ativo ou externo não consome confirmação do titular | Cenário 65 (tick real do PRA entre o fechamento e a contradição) |
| EVIDENCIA_CICLO-N1 caminho do relato anunciava antes de registrar | importante (parcial) | No modo ativo o relato nunca anuncia nem fecha na hora: vai para a marca de conferência, que registra antes de fechar, confere de novo e só então anuncia | Cenário 65 |
| EVIDENCIA_CICLO-M1 registro quebrado prendia a conferência | menor (introduzido na terceira rodada) | Registro que falha ou estágio que muda segue como "conferir"; passado CONFERIR_MAX_H vai ao titular, cujo caminho não depende do banco da AE | Cenário 65 |

**Primeira execução depois de 833b984 (`cenarios_r5a`): 69 testes, 3 falhas**, todas efeito das correções novas e não de regressão de outro código:
- Teste 07: a mensagem do próprio pedido do titular ao fornecedor, num caso sem vínculo, passou a contar como intervenção do titular (a lista de permissões da conversa do destinatário pegava a fase do pedido). Correção em 5870ed8: na conversa com o destinatário, a mensagem do titular só conta como intervenção depois da primeira resposta do destinatário; antes é a fase do pedido (revogação, suspensão e recebimento continuam valendo a qualquer momento).
- Teste 14: "Ainda não chegou a pizza", escrito pelo titular na conversa própria, passou a contar como decisão posterior. Correção em 5870ed8: relato de status do titular com verbo de andamento ("chegou", "saiu", "a caminho" e afins) e só palavras de status é neutro; sem verbo de andamento ("a pizza não", "ainda nada") continua sendo decisão posterior (direção restritiva).
- Teste 59: "sai em 40 min" deixou de ser base de atraso por AUTORIDADE-M3. Ajuste de expectativa declarado abaixo.

**Ajustes de teste nesta etapa:** um teste existente foi alterado, de forma declarada. No teste 59, a expectativa de "Ísis, sai em 40 min, cobra se atrasar" passou de base de 40 minutos para base desconhecida (`None`), porque o horário só de saída não serve de base para atraso de chegada (AUTORIDADE-M3); a direção é mais restritiva: "se atrasar" passa a pedir aprovação literal. O cenário 65 é novo; nele, cada caso de decisão do titular recebe antes uma resposta sintética do fornecedor ("Pedido recebido"), porque a regra da fase do pedido só conta a mensagem do titular como intervenção depois da primeira resposta do destinatário, e foi acrescentado o caso "Ainda não chegou a pizza", que deve ser neutro. Depois disso: `cenarios_r6a`, 69 de 69.

**O que esta sequência de verificações mostra.** Cada rodada achou variantes que a anterior não cobria. A troca para lista de permissões na terceira rodada reduziu a classe de falha, porque oração desconhecida fica só de leitura. Mesmo assim, introduziu duas regressões, M1 e M2, ao aceitar como neutras orações que carregavam condição e palavras que designam outra rota. Não há base para afirmar que não restam variantes. A dimensão de dados e testes ficou sem a quarta revisão.

**Quinta verificação adversarial (depois de 833b984 e 5870ed8).** Rodaram as revisoras de autoridade e de evidência e ciclo, só localmente e com dados sintéticos. A dimensão de dados e testes não teve quinta revisão. Como na quarta, os achados **não passaram por verificadora independente**: cada um foi conferido por reprodução (o código anterior carregado ao lado do novo) e pelo cenário 66, que reproduz os achados. Correções no commit 4f2146b; os ajustes de teste e o refinamento que a rodada seguinte exigiu estão no fim desta parte e no item 10.12.

Fechamento dos itens da quarta verificação, segundo as revisoras: 8 fechados (AUTORIDADE-1, 2, 3, 4 e M5; EVIDENCIA_CICLO-4, N1 e M1). As revisoras confirmaram 17 defeitos novos e deixaram 1 como hipótese. Dos confirmados, 16 eram na direção permissiva (a Ísis agiria sozinha onde deveria ficar neutra ou levar ao titular) e 1 na restritiva. Quatro eram regressões das rodadas anteriores (AUT5-DESCRICAO-VERBO, AUT5-N4-DESTINATARIO-SEM-RESPOSTA, AUT5-M5-REGRESSAO e EVIDENCIA_CICLO-R6-2); os demais eram preexistentes ou correções incompletas. A maioria é latente enquanto ESCOPOS_HOMOLOGADOS estiver vazio e a modalidade B desligada. AUT5-M4-LISTA e AUT5-PREV-ENTREGUE-COM-HORA não eram latentes: previsão tida como suficiente leva a tarefa a objetivo realizado.

| Achado | Direção | Correção | Prova |
|---|---|---|---|
| AUT5-DESCRICAO-VERBO: o verbo do objetivo ("receber") entrava no vocabulário da cauda, e "pergunta quando receber a nota" virava cobrança | permissiva (regressão) | A descrição do objetivo ignora a primeira palavra e qualquer verbo no infinitivo | Cenário 66 |
| AUT5-M1-LEITURA: oração de leitura com complemento "quando/se" era neutra simples, e a cobrança coordenada saía sem a condição | permissiva | Oração de leitura com complemento vira condicional e deixa a ordem só de leitura | Cenário 66 |
| AUT5-N4-ORDEM-REPETIDA: qualquer ordem posterior que a gramática reconhecesse contava como "a mesma ordem" | permissiva | Só conta como a mesma ordem se autorizar exatamente as mesmas finalidades, com a mesma condição e sem "só", "apenas" ou "agora"; qualquer diferença é decisão posterior | Cenário 66 e teste 65 (ajuste declarado abaixo) |
| AUT5-N4-STATUS-HORARIO: relato de status do titular aceitava número solto e palavras de período ("chega às 18", "à tarde"), e um horário novo ficava neutro | permissiva | O relato de status não aceita horário, número fora de #tarefa, data, período nem "não sai/não chega" no presente | Cenário 66 |
| AUT5-N4-DESTINATARIO-SEM-RESPOSTA: sem resposta do destinatário, a intervenção direta do titular na conversa dele (assumir a retirada, mudar o dia ou o endereço) não contava | permissiva (regressão de 5870ed8) | A fase do pedido termina na primeira resposta do destinatário, na primeira mensagem da Ísis a ele ou 10 minutos depois da mensagem de vínculo; vínculo anterior à ordem ou por tentativa encerra a fase na própria ordem | Cenário 66 |
| AUT5-N4-RECEBIDO-COM-QUEIXA: queixa ou ordem com "chegou/veio" ("chegou fria", "chegou errado", "quero outro") contava só como recebimento | permissiva | Recebimento relatado pelo titular só com palavras de recebimento, cumprimento, assunto ou nome; qualquer outra palavra é decisão posterior | Cenário 66 |
| AUT5-N2-OBJETO-PESSOA: a pessoa do objetivo ("Lembrar a vizinha", "Avisar o porteiro") entrava como objeto aceito, e a ordem dirigida a ela autorizava cobrança na rota de outro | permissiva | Com dativo ("pra", "com", "ao"), o objeto tem de ser pessoa da rota, papel conhecido ou número; "entregador" e "motoboy" saíram dos papéis | Cenário 66 |
| AUT5-M2-CAUDA: "pelo número novo" e "no número novo" ainda passavam na cauda (ordem para outra rota autorizava a rota cadastrada) | permissiva | "número" só antes de dígitos ou depois de "pedido/nota"; "novo" só em "de novo" | Cenário 66 |
| AUT5-M3-SAIDA-PREVISTA: "saída prevista pra 9h" virava base de atraso de chegada | permissiva | Oração de saída, despacho, coleta ou retirada não dá base de atraso | Cenário 66 |
| AUT5-M4-LISTA e AUT5-PREV-ENTREGUE-COM-HORA: "o motoboy volta em 20 min", "chega aqui em 20 min", "uma hora chega" e entrega anunciada com horário ("entreguei às 15h") faziam a previsão suficiente | permissiva (não latente) | "volta" e "nota" saíram da lista da oração e "aqui" não vale nela; entrega anunciada, dúvida ("?" ou emoji), outro dia e prazo aberto ("ou mais", "no mínimo") deixam a previsão ambígua; horas por extenso exigem prefixo ("em duas horas") | Cenário 66 (19 previsões) |
| AUT5-N4-SEM-ASSUNTO-E-OUTRA-TAREFA: "cancela tudo, inclusive o #206" e mensagens curtas ambíguas ("segura", "deixa comigo") eram ignoradas | permissiva | Cancelamento de "tudo/todos" vale mesmo citando outra tarefa; ambígua ou suspensão com até 8 palavras bloqueia como a clara | Cenário 66 e teste 33 (ajuste declarado abaixo) |
| AUT5-M5-REGRESSAO: "avisa o João que recebi a previsão" virava confirmação de recebimento | permissiva | Depois do "que", exige verbo de recebimento; a anáfora "ela/isso" saiu do sujeito aceito | Cenário 66 |
| AUT5-HORARIO-SUJEITO-PESSOA (hipótese): "o João chega às 15h, pergunta pra ele" virava horário neutro mais cobrança sem condição | permissiva | Oração de horário cujo sujeito é pessoa deixa a ordem só de leitura | Cenário 66 |
| EVIDENCIA_CICLO-R6-1: falha de banco no único caminho que desfaz a conclusão era engolida, e a conclusão contradita ficava de pé | permissiva | O ciclo marca "desfazer pendente" e desfaz no ciclo seguinte; a delegação reabre a tarefa para o titular | Cenário 66 (banco travado de verdade com `begin immediate`) |
| EVIDENCIA_CICLO-R6-2: a busca da missão de conclusão passou a aceitar plano em qualquer estado, e uma conclusão reaberta pelo titular podia voltar a ser conferida pela Ísis com ✅ | permissiva (regressão) | Só plano verificado pela AE serve de missão de conclusão; a conferência da tarefa reaberta fica com o titular, sem ✅ | Cenário 66 |
| EVIDENCIA_CICLO-R6-3: relato que chegava depois de o titular encerrar a tarefa a reabria para acompanhamento, sem ler a tarefa | permissiva | Tarefa encerrada não é tocada: só um aviso informativo ao titular, sem marca de conferência | Cenário 66 |
| EVIDENCIA_CICLO-R6-4: cortesia do destinatário depois do fechamento (com "sem", "não" ou "problema") desfazia a conclusão e reabria a tarefa | restritiva | Só desfaz o que contradiz o critério (negação do assunto, novo horário ou "sem previsão"); ambígua continua desfazendo | Cenário 66 |

**Efeitos restritivos destas correções:** "Entreguei a pizza" passou de insuficiente a ambígua (vai ao titular em vez de reabrir a cobrança). "Pedido entregue ao motoboy, chega em 20 min" já era ambígua antes e continua; o cenário 66 registra isso.

**Ajustes declarados de testes (quinta verificação):**
- Teste 65, caso "ordem_repetida": passou de "nada" para "posterior". "Ísis, cobra o fornecedor da pizza" depois da ordem padrão tira "se atrasar" e o agradecimento, ou seja, muda a condição e o alcance da ordem; pela regra AUT5-N4-ORDEM-REPETIDA isso é decisão posterior. A ordem idêntica continua neutra (cenários 66 e 67).
- Teste 33 (aplicado em 4df538b, depois de o staging mostrar a falha com 4f2146b): "não precisa, obrigado" sem assunto e "deixa para depois" passaram de "libera" para "bloqueia", pela regra AUT5-N4-SEM-ASSUNTO-E-OUTRA-TAREFA. Os controles que liberam são o cumprimento ("ok, valeu"), a ambígua que cita outra tarefa ("não precisa, obrigado, é do #9999") e o prefixo da Ísis.
- Teste 61 (também em 4df538b): o plano e*20 agora é recusado como "revogada_ou_suspensa_pelo_titular" em vez de "ordem_serve_a_mais_de_uma_tarefa". A segunda ordem (O2) é mensagem posterior do titular sobre o mesmo assunto, e o plano fica sem missão nos dois casos. A guarda da ordem que serve a mais de uma tarefa continua coberta no teste 57.

No staging, 4f2146b deu 68 de 70 cenários (falhas nos testes 33 e 61, acima); as demais suítes passaram e a regressão não teve diferença.

**Refinamento posterior da correção EVIDENCIA_CICLO-R6-4:** a lista do que contradiz o critério deixou de exigir palavra do assunto ("Não vai dar hoje, desculpa" não desfazia), o que a sexta verificação apontou como regressão permissiva (EC-R7-1). Desde 4df538b a cortesia é lista fechada e qualquer outra palavra desfaz (item 10.12).

**Sexta verificação adversarial (depois de 4f2146b).** Mesmas duas revisoras (autoridade; evidência e ciclo), só localmente e com dados sintéticos, com o código anterior carregado ao lado do novo para comparar. Os achados foram conferidos por reprodução e pelo cenário 67, que os reproduz. Correções nos commits 4df538b e 027a791.

Fechamento dos itens da quinta verificação, segundo as revisoras: 6 fechados (AUT5-DESCRICAO-VERBO, AUT5-M1-LEITURA, N4-DESTINATARIO-SEM-RESPOSTA, N4-RECEBIDO-COM-QUEIXA, M3-SAIDA-PREVISTA e EVIDENCIA_CICLO-R6-3), 12 parciais (os outros 9 de autoridade, e R6-1, R6-2 e R6-4) e nenhum aberto. Os parciais viraram os achados novos abaixo.

As revisoras confirmaram 18 achados novos: 16 na direção permissiva e 2 na restritiva. Um era regressão de 4f2146b (EC-R7-1); os demais eram preexistentes ou restos de correções anteriores. AUT6-RECEB-INFO e as três previsões (AUT6-PREV-*) não eram latentes: previsão tida como suficiente leva a tarefa a objetivo realizado, e o recebimento relatado conclui.

| Achado | Direção | Correção | Prova |
|---|---|---|---|
| EC-R7-1: a correção do R6-4 passou a exigir palavra do assunto para a negação contradizer; "Não vai dar hoje, desculpa" e "Não, só amanhã" não desfaziam a conclusão, e a delegação fechava com ✅ | permissiva (regressão de 4f2146b) | A cortesia virou lista fechada; qualquer palavra fora dela contradiz o critério | Cenário 67 |
| EC-R7-2: tick da contradição interrompido (falha ao gravar o incidente, queda do processo entre a gravação da evidência e a avaliação) deixava a conclusão de pé para sempre | permissiva | A marca de conclusão pendente é gravada junto com a evidência; plano verificado pela AE ou com conclusão anunciada vigente é reavaliado a cada tick | Cenário 67 (falha e queda simuladas) |
| EC-R7-3: contradição registrada pela linha de comando antes do tick nunca desfazia a conclusão | permissiva | Mesma marca: o tick seguinte avalia | Cenário 67 |
| EC-R7-4: desfazer pendente ficava preso se a missão vencia ou era revogada antes do tick seguinte | permissiva | O ciclo aplica o desfazer pendente mesmo com a missão vencida ou revogada | Cenário 67 (banco travado de verdade e missão vencida) |
| EC-R7-5: com o plano verificado, o titular reabria a tarefa e um novo relato voltava a ser conferido e fechado pela Ísis, com ✅ repetido | permissiva | Coluna "fechada" gravada pela delegação depois do fechamento no painel; linha fechada cuja tarefa volta a aberta é reabertura do titular, e a conferência vai a ele | Cenário 67 |
| EC-R7-6: decisão "titular" com a tarefa já encerrada pelo titular reabria a tarefa para ele | restritiva | Tarefa encerrada só recebe aviso informativo, sem mexer no painel | Cenário 67 |
| EC-R7-7: o titular reabre a conclusão da AE e depois fecha ele mesmo; uma contradição posterior voltava a tarefa para ele | restritiva | A reabertura detectada encerra a linha da AE; a mesma missão não fecha nem reabre de novo. Resta o caso sem tick entre reabrir e fechar (limitação) | Reprodução da revisora |
| AUT6-RECEB-INFO: "chegou a nota fiscal", "chegou a previsão", "a resposta chegou" contavam como recebimento físico | permissiva (não latente) | Palavras de informação e "nota fiscal" saíram do vocabulário do recebimento | Cenário 67 |
| AUT6-PREV-DUVIDA: emoji ou sinal de interrogação fora da lista ("❓", "？", "¿", "😅") e verbo hesitante ("pode chegar", "chegaria") deixavam a previsão suficiente | permissiva (não latente) | Qualquer símbolo de dúvida ou emoji fora de "👍 ✅ 🙏" com tempo ou status deixa a previsão ambígua; verbo hesitante também | Cenário 67 |
| AUT6-PREV-DIA-NUMERICO: "Sai em 20 min, dia 20" era suficiente | permissiva (não latente) | Dígito fora do prazo (tirado o número do pedido) ou dois prazos deixam a previsão ambígua; "dia NN" e "NN/NN" são outro dia | Cenário 67 |
| AUT6-PREV-ENTREGUE-NEGACAO: entrega anunciada junto de uma oração negada ("Entregamos às 9:30, não chegou ainda") era suficiente | permissiva (não latente) | Entrega anunciada é avaliada por oração | Cenário 67 |
| AUT6-OBJETO-ACUSATIVO: "cobra a vizinha", "cobra do contador" (pessoa do objetivo sem preposição) autorizavam cobrança na rota cadastrada | permissiva | Objetivo que começa com verbo de pessoa ("Lembrar a vizinha") não dá assunto à ordem | Cenário 67 |
| AUT6-NUMERO-TELEFONE: "cobra o João no 34900001111" (outra rota) autorizava a rota cadastrada | permissiva | Sequência de 8 ou mais dígitos não é objeto aceito; objeto numérico só até 7 dígitos | Cenário 67 |
| AUT6-CURTA-SEM-ASSUNTO: mensagem curta sem assunto ("só cobra se atrasar", "perai", "eu que vou cobrar") ficava neutra | permissiva | Mensagem curta até 30 min depois da ordem, ou com palavra de parada ou verbo de contato, passa pela lista de permissões; ver o refinamento abaixo | Cenário 67 |
| AUT6-ACK-DATA: "Ísis, Fornecedor, dia 20" e "Fornecedor, 18" contavam como cumprimento | permissiva | Cumprimento sem número nem data; "dia/tarde/noite/bem/bom/tudo" só nas expressões de cumprimento | Cenário 67 |
| AUT6-STATUS-NAO-CHEGA: "ainda não saiu, a pizza não chega" ficava neutra | permissiva | O "não" só é aceito colado a "chegou/saiu" | Cenário 67 |
| AUT6-REPETIDA-OUTRO-ALVO: com dois destinatários, "cobra a Maria" repetia a ordem "cobra o João" | permissiva | A origem grava as finalidades por destinatário e a repetição é comparada por nome | Cenário 67 |
| AUT6-VINCULO-POSTERIOR: na admissão, o cancelamento escrito ao fornecedor depois da ordem virava o vínculo e deixava de contar como revogação | permissiva | O vínculo é buscado só até 10 min depois da ordem; a mensagem que é vínculo também passa pela revogação | Cenário 67 |

**Efeitos restritivos destas correções, vistos no staging (cenários com 4df538b: 71 testes, 3 falhas; o cenário 67 passou):**
- Cenário 46: a ordem curta de outro assunto dada 10 min depois da ordem da pizza ("marca o dentista ... para quinta") virou decisão posterior e barrou a admissão. Refinamento em 027a791: mensagem curta sem o assunto da missão com duas ou mais palavras de conteúdo próprias é de outro assunto. Uma palavra estranha só não basta ("já resolvi", "cobra a Maria" e "resolvi pessoalmente com o rapaz" continuam bloqueando). O teste 46 não mudou.
- Cenários 64 e 65 (ajustes declarados): desde a correção EC-R7-3 o tick do PRA avalia a evidência registrada pela linha de comando e verifica o plano. Os dois testes só alcançavam "plano ativo com conclusão anunciada" por causa desse defeito. No 64, o estado vem agora da corrida legítima (a delegação conclui antes do tick do PRA). No 65, o tick real do PRA verifica o plano em vez de aposentá-lo. O que os cenários protegem segue igual: a contradição posterior desfaz e a tarefa volta ao titular. A contradição com o plano aposentado continua coberta nos cenários 66 e 67.
- A marca "fechada" que a delegação não consegue gravar é refeita no primeiro tick em que a tarefa aparece encerrada (027a791, cenário 67).
- Outros efeitos restritivos conhecidos: "Gostou da pizza?" e "Imagina, nada" desfazem a conclusão (fora da lista de cortesia); missão criada antes de 4df538b não tem finalidades por destinatário, então a ordem idêntica repetida conta como decisão (não há missão em produção); qualquer emoji fora de "👍 ✅ 🙏" numa previsão com prazo a deixa ambígua.

**Sétima verificação adversarial (depois de 027a791).** Mesmas duas revisoras, só localmente e com dados sintéticos, com 4f2146b e 027a791 carregados ao lado do código novo. Os achados foram conferidos por reprodução e pelo cenário 68, que os reproduz. Correções nos commits e6f052c, 9005818 e 7720b36.

Fechamento dos itens da sexta verificação, segundo as revisoras: na evidência e no ciclo, 7 fechados (EC-R7-1, R7-4, R7-5, R7-6, R7-7, R6-1 e R6-2) e 3 parciais (EC-R7-2 e R7-3, que só fechavam com a missão vigente, e R6-4, com resíduo restritivo); na autoridade, 13 fechados e 7 parciais (AUT6-CURTA-SEM-ASSUNTO, AUT6-OBJETO-ACUSATIVO, AUT6-PREV-DUVIDA, N4-ORDEM-REPETIDA, N2-OBJETO-PESSOA, M4-LISTA e N4-SEM-ASSUNTO-E-OUTRA-TAREFA). Os parciais viraram os achados novos abaixo ou foram corrigidos junto deles.

As revisoras confirmaram 10 achados novos, todos na direção permissiva. Um era regressão de 4df538b (AUT7-PREV-RECEBIDO-INSUFICIENTE); os demais eram preexistentes. AUT7-PREV-A-CONFIRMAR e o emoticon ASCII não eram latentes (previsão tida como suficiente conclui a tarefa); os dois achados de previsão com entrega mudavam o estado da cobrança já no tick.

| Achado | Direção | Correção | Prova |
|---|---|---|---|
| AUT7-PREV-RECEBIDO-INSUFICIENTE: a saída antecipada nova de avaliar_previsao (número solto, hesitação verbal, dois prazos) devolvia "insuficiente", que reabre a cobrança, para recebimento ou entrega anunciada com número ("Recebido pelo porteiro, apto 101", "Foi entregue ao motoboy, rota 3") | permissiva (regressão de 4df538b) | A saída antecipada devolve "ambígua" para recebimento ou entrega anunciada e para contexto de entrega sem negação | Cenário 68 |
| AUT7-PREV-A-CONFIRMAR: "Chega em 30 min, a confirmar" era suficiente | permissiva (não latente) | "a confirmar", "a definir", "sujeito a", "a princípio" e previsão condicionada são hesitação | Cenário 68 |
| Resíduo de AUT6-PREV-DUVIDA e M4: emoticon ASCII (":/", ":(", "-_-") numa previsão com prazo a deixava suficiente | permissiva (não latente) | Emoticon de dúvida ou tristeza deixa a previsão ambígua | Cenário 68 |
| AUT7-ENTREGA-NEGADA-MESMA-ORACAO: "Entregamos sem problema" era "insuficiente" | permissiva | A negação dentro de expressão de cortesia não nega a entrega; vai ao titular | Cenário 68 |
| EC-R8-1: contradição feita só de palavras soltas da lista de cortesia ("Ok, à tarde", "Sim, é à noite") ou só de emoji negativo ("😞", "❌", "👎") não desfazia a conclusão | permissiva | "dia/tarde/noite/bom/boa/tudo" só valem dentro do cumprimento; "a", "o" e "nos" saíram da lista; emoji fora de uma lista curta de positivos contradiz | Cenário 68 |
| EC-R8-2: avaliação pendente (registro pela linha de comando, coletor oscilando) ou queda entre a gravação do estágio e a marcação se perdia quando a missão vencia ou era revogada antes do tick | permissiva | Com a missão encerrada, a avaliação pendente é feita ignorando a vigência, só para desfazer (nunca verifica nem fecha); a marca de desfazer é gravada antes da marcação | Cenário 68 (linha de comando e queda simulada, plano aposentado e verificado) |
| EC-R8-3: plano verificado pela AE e delegação ainda sem fechar; o titular fechava e reabria a tarefa, e a AE fechava de novo | permissiva | O ciclo grava quando vê a tarefa encerrada; se ela volta a aberta, o plano vai à revisão do titular e a reabertura vira linha reaberta, que barra novo fechamento | Cenário 68 |
| EC-R8-5: na corrida legítima (a delegação fecha com o plano ativo), a reabertura do titular marcada no tick não impedia o mesmo tick de promover o plano a verificado | permissiva | O plano não é promovido quando a conclusão da missão foi reaberta pelo titular | Cenário 68 |
| AUT7-OUTRO-ASSUNTO-DECISAO: o refinamento de 027a791 deixava passar restrições reais do titular com duas palavras fora do vocabulário ("só cobra se demorar demais", "só cobra depois que o pix cair", "vou buscar na loja") | permissiva | Restrição com condição e verbo de contato (até 14 palavras) e execução pelo próprio titular ("vou buscar", "pessoalmente", "eu mesmo") contam como decisão; verbo de contato seguido de outra pessoa continua outro assunto | Cenário 68 |
| AUT7-CLARA-LONGA-SEM-ASSUNTO: cancelamento, suspensão ou adiamento com mais de 8 palavras sem o assunto era ignorado | permissiva (latente) | Bloqueia quando não tem objeto próprio de outro assunto | Cenário 68 |

Também corrigidos, por serem restos dos parciais: paradas fora da lista depois de 30 minutos ("Ísis, para", "resolvido", "já era", "relaxa", "basta", "stop"); referência singular a outra tarefa junto da citada ("cancela o #206 e o outro", "e esse também", "e o anterior"); objetivo no imperativo ou com papel de pessoa no primeiro sintagma ("Lembra a vizinha...", "Cobra o contador...", "Agendar o eletricista", "Visitar a vizinha"), que não dá mais assunto à ordem (cenário 68). A nota de desempenho das revisoras (transação de escrita aberta a cada tick para refazer a marca "fechada") foi tratada: a marca só é escrita se houver linha sem ela.

**Efeitos restritivos destas correções:**
- Cenário 23 na rodada 10 (e6f052c): "cancela a #9999 por favor, aquela outra coisa que te pedi" passou a barrar a missão por causa da regra de referência singular. Refinamento em 9005818: só com a conjunção ("e o outro", "e esse"). O teste 23 não mudou.
- Outros, por desenho: "Sai dia 20", "Pronto, mesa 4" e "Previsão dia 20" vão ao titular em vez de reabrir a cobrança; "Boa!" ou "Bom" soltos depois de uma conclusão a desfazem; qualquer emoji fora da lista curta de positivos numa resposta posterior também; "pego", "busco" e "retiro" curtos na conversa própria contam como decisão; o objetivo "Receber o técnico da internet" deixa "cobra o técnico" só de leitura quando o técnico não é o nome cadastrado na rota.

**Oitava verificação adversarial (depois de 7720b36).** Mesmas duas revisoras, só localmente e com dados sintéticos, com 027a791 e 9005818 congelados ao lado do código novo. Os achados foram conferidos por reprodução, pelos corpus das revisoras e pelo cenário 69, que os reproduz. Correções no commit d3d158b.

Fechamento dos itens da sétima verificação, segundo as revisoras: na evidência e no ciclo, 3 fechados (EC-R8-1, R8-2 e R8-5), 1 parcial (EC-R8-3) e 1 aberto (EC-R8-4, limitação 18, sem mudança); na autoridade e na previsão, 1 fechado (AUT7-PREV-A-CONFIRMAR) e 7 parciais (recebimento com número, emoticon ASCII, entrega negada na mesma oração, outro assunto na decisão, cancelamento longo, paradas depois de 30 minutos e referência singular a outra tarefa). Os parciais tinham variantes vizinhas que continuavam passando; foram corrigidos junto dos achados novos abaixo.

As revisoras confirmaram 11 achados novos: 6 na direção permissiva (3 regressões do diff de e6f052c e 9005818, 3 preexistentes) e 5 na direção restritiva (todos regressões do diff). Elas também mediram a monotonia do diff na previsão (4.735 frases, nenhum caso permissivo) e nas decisões (2.631 frases em dois instantes, só os permissivos do achado AUT8-OUTRA-TAREFA-TUDO-VIRA-RECEBIMENTO).

| Achado | Direção | Correção | Prova |
|---|---|---|---|
| AUT8-ALVO-GENERICO-EM-RESTRICAO: o papel do próprio destinatário depois do verbo de contato ("só cobra o fornecedor se demorar", "o gerente", "o dono") era lido como outra pessoa e a restrição não bloqueava | permissiva (preexistente, alta) | Papéis do destinatário, advérbios e "de novo" não são outra pessoa; outra pessoa é nome próprio no meio da frase, "me" antes do verbo ou palavra de conteúdo fora do vocabulário logo depois do verbo. A nona verificação achou que o nome próprio e o "me" abriam casos permissivos; a regra voltou à de 7720b36 com os papéis como corte (ver adiante) | Cenário 69 |
| AUT8-VOCABULARIO-DA-RESTRICAO: restrição com "escreve", "envia", "manda", "cutuca" ou "dá um toque" não era vista como restrição | permissiva (preexistente, alta) | Esses verbos entram no vocabulário de contato; "demorar", "almoço", "horário", "prazo" e afins entram no vocabulário de referência | Cenário 69 |
| AUT8-OUTRA-TAREFA-TUDO-VIRA-RECEBIMENTO: com palavra genérica no objetivo ("Receber o pedido"), mensagem sobre outra tarefa saía do ramo de outras tarefas antes da regra de "tudo/resto" | permissiva (regressão, baixa) | O ramo de outra tarefa compara só palavras específicas do objetivo e da mensagem. Revertido na nona verificação (AUT12-N4-ESPECIFICAS), com regra própria para "tudo/resto" antes do ramo | Corpus das revisoras (0 permissivos depois) |
| EC-R9-1: a linha "reaberta pelo titular" do ramo EC-R8-3 sobrescrevia a linha reaberta de OUTRO plano da mesma tarefa, que perdia a proteção e voltava a fechar | permissiva (regressão, média) | A linha só é gravada quando não existe linha da tarefa; nunca sobrescreve | Cenário 69 (dois planos na mesma tarefa) |
| EC-R9-0: "o titular fechou e reabriu" só era visto pelo ciclo do PRA; se o relato e o laço de conferência da delegação rodavam entre a reabertura e o próximo tick, a AE fechava de novo | permissiva (preexistente, alta) | Caso 2 corrigido: conferência e registro da conclusão consultam a marca de tarefa encerrada vista e, com a tarefa aberta de novo, vão ao titular sem gravar. Caso 1 (fechar e reabrir entre dois ticks) fica como limitação 20 | Cenário 69 |
| EC-R9-5: "Tudo tranquilo" tinha deixado de desfazer a conclusão | permissiva (regressão, baixa) | "tranquilo" saiu do cumprimento | Cenário 69 |
| AUT8-EXECUCAO-E-CONDICAO: qualquer "busc", "retir" ou "pessoalmente" e qualquer verbo de contato com condição barravam a ordem de outro assunto ("vou buscar a Bruna na escola", "avisa a Paula que só chego amanhã") | restritiva (regressão) | Execução só na primeira pessoa e com lugar, destinatário ou nada depois; contato com outra pessoa continua outro assunto. A nona verificação achou o critério estreito demais (AUT12-EXECUCAO-ESTREITADA); o gatilho de 7720b36 voltou, com terceiro nomeado como saída | Cenários 68 e 69 (controles) |
| AUT8-OUTRA-TAREFA-COM-PALAVRA-GENERICA: cancelar outra tarefa pelo nome comum ("o pedido #206") barrava a missão quando o objetivo tinha a mesma palavra genérica | restritiva (regressão) | Mesma correção do ramo de outra tarefa. Com a reversão da nona verificação, o efeito restritivo volta quando o objetivo tem a mesma palavra genérica (o cenário 69 usa "pizza" no objetivo e não é afetado) | Cenário 69 (controle "cancela o pedido #206") |
| EC-R9-2: agradecimento com emoji comum ("🙌", "✔️", "🎉", "😎") desfazia a conclusão | restritiva (regressão) | Lista de positivos ampliada; símbolos ASCII ("=)", "^^") só pesam pelos emoticons de dúvida. Reduzido na nona verificação: riso nervoso e emoji de entrega saíram da lista, e só emoticons alegres listados deixam de contradizer | Cenário 69 |
| EC-R9-3: na corrida de reabertura (EC-R8-5) o plano ficava ativo sem poder verificar e barrava missão nova na mesma tarefa até vencer | restritiva (regressão, baixa) | O plano vai à revisão do titular, com registro na auditoria do PRA | Cenário 69 |
| EC-R9-4: desfazer pendente gravado antes de uma queda era aplicado mesmo depois de resposta nova suficiente | restritiva (regressão, baixa) | Com a missão encerrada, a avaliação pendente é refeita e o desfazer só fica se a resposta atual não sustenta a conclusão. **Revertido na nona verificação** (EC-V12-1 a 3: a correção era permissiva); o desfazer pendente volta a ser aplicado | Cenário 69 (asserção invertida na nona) |

Também corrigidos, por serem restos dos parciais: emoticons de dúvida sem espaço, repetidos ou invertidos (":((", "min:/", "._.", "-.-", ";_;", "):"); entrega com cortesia ("sem nenhum problema", "sem atraso", "não se preocupe") e negação DEPOIS da entrega ("Entregue sem avaria", "Entregamos ontem, não lembra?"), que vão ao titular; local de entrega ("portaria", "porteiro", "ficou com", "apto", "já tá com você") sem negação antes dele; "por enquanto" como hesitação; paradas curtas ou ancoradas ("Ísis, chega", "para kkk", "ok, para", "para por enquanto", "resolvi", "já consegui", "arquiva", "deu certo"); referência a outra tarefa junto da citada ("e o de ontem", "e o último", "junto com o outro", "e a cobrança também"); execução pelo titular ("vou na loja agora", "dou uma passada lá", "e pego", "troquei pra retirada no balcão"); cancelamento longo cujo objeto é anáfora ("desconsidera o que te mandei mais cedo"); restrição com verbo de contato até 20 palavras. Nos corpus das revisoras, comparados com 027a791: decisões 2.708 frases em dois instantes, 0 permissivos e 351 restritivos; previsão, 0 permissivos e 128 restritivos; contradição, 0 permissivos.

**Efeitos restritivos destas correções:**
- "Ísis, liga pro dentista só depois do almoço" passa a barrar a missão (com "almoço" no vocabulário de referência, sobra uma palavra estranha só). Mantido por desenho: o contrário reabriria AUT8-ALVO-GENERICO-EM-RESTRICAO para destinatários fora da lista de papéis.
- "Ísis, vou ao mercado comprar pão" e "Ísis, vou a praia sábado" logo depois da ordem contam como decisão do titular.
- "Chegou não" e "Chegou nada" vão ao titular em vez de reabrir a cobrança; previsão com "apto" ou "já foi" e número também.
- "Ok ):" e "Tudo tranquilo" desfazem a conclusão.

**Nona verificação adversarial (depois de d3d158b).** Mesmas duas revisoras, só localmente e com dados sintéticos, com 7720b36 e 027a791 congeladas ao lado do código novo. O escopo foi só o diff de d3d158b, procurando regressões permissivas. Correções no commit 33a82e6, conferidas por reprodução, pelos corpus e scripts das revisoras, por comparação entre as três versões e pelos cenários 69 (ajustado) e 70 (novo).

As revisoras confirmaram 13 achados:
- 4 permissivos introduzidos pelo diff de d3d158b;
- 6 permissivos em relação a 7720b36 e iguais a 027a791: o diff desfez parte das proteções que e6f052c, 9005818 e 7720b36 tinham acrescentado. As revisoras não os marcaram como regressão porque 027a791 já se comportava assim;
- 2 permissivos preexistentes, iguais nas três versões;
- 1 restritivo.

EC12-CONTRADIZ-ASCII-E-EMOJIS e EC-V12-4 descrevem o mesmo defeito, visto pelas duas revisoras.

Na previsão, a revisora de autoridade não achou nenhum caso permissivo em 11.315 frases, nem contra 7720b36 nem contra 027a791. A revisora de evidência confirmou que a suíte local de ciclo sai idêntica em d3d158b e 7720b36, e que EC-R9-0, EC-R9-1 e EC-R9-3 não escondiam comportamento errado.

| Achado | Direção | Correção | Prova |
|---|---|---|---|
| AUT12-ME-RETORNO-ANTECIPADO: "me" antes de qualquer verbo de contato tornava a mensagem "outro assunto". Com isso, "me avisa antes de cobrar", "só cobra se ele não me ligar", "ele já me avisou, só cobra amanhã" e "hoje não, me lembra amanhã" deixavam de bloquear a cobrança e a admissão de missão | permissiva (regressão do diff, alta) | Sem retorno antecipado. "Me + verbo" só é outro assunto quando há um terceiro nomeado e a mensagem não tem "só/apenas", "cobra", "agradece", "insiste", revogação nem suspensão. Na leitura do alvo, "me + verbo" é pulado | Cenário 70 |
| EC-V12-1, EC-V12-2 e EC-V12-3: o descarte do desfazer pendente (EC-R9-4) por reavaliação depois do fim da missão ignorava contradições que tinham chegado no coletor dentro da vigência sem ser lidas. Com o coletor em falha ele adiava o desfazer, e aceitava resposta suficiente de outra rota ou seguida só de emoji. Nos três casos a tarefa ficava "concluída" sem aviso ao titular | permissiva (regressão do diff, média e baixa) | EC-R9-4 revertido: o desfazer pendente é aplicado como em 7720b36 e o titular decide (limitação 24) | Cenário 69 (subteste corrigido) e scripts das revisoras (resultado igual a 7720b36) |
| AUT12-RESTRICAO-NOME-PROPRIO-E-OBJETO: qualquer palavra com maiúscula no meio da frase ("Pix", nome de banco) contava como outra pessoa, e a busca do objeto pulava "um/pelo/em" ("só manda um áudio curto se demorar") | permissiva (em relação a 7720b36) | Volta a regra de 7720b36: só a primeira palavra depois do verbo, com os papéis do destinatário como corte. O terceiro nomeado só é usado na regra de "me + verbo" | Cenário 70 ("só cobra quando o Pix cair", "áudio curto") |
| AUT12-PARA-NO-FIM-REMOVIDO: "por favor para", "agora para" e "valeu, para" deixavam de ser parada depois de 30 minutos | permissiva (em relação a 7720b36) | "Para" no fim volta a ser parada, junto da forma ancorada, que passa a aceitar "já", "tá" e "agora" antes | Cenário 70 |
| AUT12-EXECUCAO-ESTREITADA: "resolvo pessoalmente", "passo aí", "vou aí", "a gente busca" e "eu vou buscar a pizza" deixavam de ser execução pelo titular | permissiva (em relação a 7720b36) | Volta o gatilho de 7720b36 (buscar, retirar, pessoalmente, passo lá ou aí, vou lá ou aí, eu mesmo, deixa que eu). "Vou aí" entra no lugar do titular. A primeira pessoa com buscar, pegar ou retirar só é outro assunto quando há um terceiro nomeado ("vou buscar a Bruna na escola") | Cenário 70 e controles dos cenários 68 a 70 |
| AUT12-N4-ESPECIFICAS: o ramo de outra tarefa passou a comparar só palavras específicas, e "cancela o pedido, o #206 já resolveu" (com "pedido" no objetivo) deixava de bloquear | permissiva (em relação a 7720b36) | A entrada do ramo volta a usar todas as palavras do alvo. Antes dela, "tudo/resto/outros/demais" com outra tarefa citada bloqueia | Cenário 70 ("cancela a pizza, o #206 já resolveu", "e o resto") |
| EC12-CONTRADIZ-ASCII-E-EMOJIS / EC-V12-4: todo símbolo ASCII deixou de contradizer a conclusão (">_<", ">.<", "=_=", "^^'"), e "😅", "😂", "🤣", "😆", "🛵" e "📦" viraram cortesia | permissiva (em relação a 7720b36, baixa) | Emoticons alegres viram uma lista fechada (":)", "=)", "(:", ":D", "^^", "<3", "xD"); os demais símbolos ASCII voltam a contradizer. Riso nervoso e emoji de entrega saem da cortesia. ">_<", "=_=", "<_<", ">_>" e "^^'" entram nos emoticons de dúvida da previsão | Cenário 70 |
| PRE-CHEGA-COM-JA-OU-TA: "já chega" e "tá, chega" eram lidos como relato de status | permissiva (preexistente, média) | A guarda de mensagem neutra aceita "chega" com "já", "tá" ou "agora" | Cenário 70 |
| PRE-CANCELAMENTO-SEGUIDO-DE-VIRGULA: em "esquece, o vizinho trouxe pra mim agora mesmo de carro", a busca do objeto atravessava a vírgula e tomava "vizinho" como objeto de outro assunto | permissiva (preexistente, média) | O objeto do cancelamento é procurado só até a pontuação. "Disso", "desse", "dessa", "deste", "desta", "daquilo", "daquele", "daquela" e "nisso" entram nas anáforas | Cenário 70 |
| EC-V12-5: uma falha momentânea de leitura do banco da AE levava o plano à revisão com o resumo falso "o titular reabriu a tarefa" | restritiva (baixa) | A falha de leitura fica registrada como tal e o plano continua ativo, como em 7720b36. Só a linha reaberta lida de fato leva à revisão | Cenário 70 |

**Testes que mascaravam, segundo as revisoras, e o que mudou:**
- Subteste EC-R9-4 do cenário 69: exigia que o desfazer pendente NÃO fosse aplicado, o que codificava o comportamento permissivo. A asserção foi invertida: agora exige o desfazer, a tarefa em `aguardando_valmont` e a conclusão não vigente. É a única asserção existente cuja direção mudou nesta etapa, e a mudança foi para o lado restritivo.
- Controles "me avisa" e "me lembra" sem contraparte positiva: o cenário 70 traz 7 casos positivos com "me".
- Contradição sem controle negativo para ASCII: o cenário 70 traz ">_<", ">.<", "=_=" e "^^'".
- "Entregamos ontem, não lembra?" só saía ambígua pela interrogação: o cenário 70 testa a frase sem "?".

**Efeito restritivo declarado no cenário 69:** o controle "Ísis, pergunta se a Paula vem amanhã", que esperava "não bloqueia", passou a esperar "bloqueia". Com a regra da primeira palavra, "se" depois do verbo não identifica outro destinatário, e na dúvida a cobrança fica parada. É o mesmo resultado de 7720b36.

**Comparação entre as três versões depois das correções (corpus das revisoras e dos testes, dois instantes por frase):**
- Decisões do titular: 3.218 frases, nenhuma permissiva contra as duas versões antigas ao mesmo tempo; 30 resultados (15 frases) são permissivos só contra 7720b36 e iguais a 027a791, todos ordens de outro assunto que 7720b36 barrava ("me avisa se a Paula ligar", "me lembra amanhã de pagar a luz", "vou buscar a Bruna na escola", "busca no email o contrato da casa", "marca a retirada do sofá na quinta").
- Contradição: 6.096 frases, nenhuma permissiva contra as duas versões antigas ao mesmo tempo; 74 são permissivas só contra 7720b36 e iguais a 027a791, todas agradecimento ou emoji positivo ("Ok 🙌", "Valeu =)", "Obrigado ^^", "✔️", corações), que é a correção restritiva EC-R9-2 da oitava verificação.
- Corpus da previsão e scripts de fuzz das revisoras: 0 casos permissivos em relação a 7720b36.
- Comparado com 027a791: decisões com 0 permissivos e 611 restritivos; previsão com 0 permissivos e 135 restritivos; contradição com 0 permissivos.
- Scripts de ciclo da revisora de evidência: resultado igual ao de 7720b36 em todos.

**Efeitos restritivos destas correções:**
- "Ísis, pergunta se a Paula vem amanhã" bloqueia.
- "Valeu :D" e "Valeu <3" desfazem a conclusão: a lista de palavras de cortesia lê o "D" e o "3" como palavras.
- "Chega em 30 min =)" fica ambígua na previsão.
- Depois do fim da missão, um desfazer pendente é aplicado mesmo que uma resposta suficiente tenha chegado depois (limitação 24).

### 10.13 Limitações
1. Tudo foi provado em simulação: sandbox, estado sintético ou cópia somente leitura de dados reais, gateway e consumidor da fila substituídos. Nada foi observado em produção.
2. O transporte canônico não chega ao plugin real do gateway nem ao WhatsApp; a janela entre a fila e o `sendMessage` fica fora da AE.
3. A prova de origem do titular continua dependendo de root não ser usado para forjar o coletor ou o arquivo de modo (P17; item 10.9). O mesmo vale para o P11: quem escreve no coletor local consegue forjar a resposta citada.
4. A leitura da ordem e da previsão é léxica e restritiva por desenho: uma ordem legítima que a gramática não conhece fica só de leitura e vai ao caminho de aprovação atual. Isso impede ampliar por inferência, mas reduz o que a AE faz sozinha. A gramática não foi medida contra o histórico real de ordens.
5. O prazo informado pelo fornecedor não é usado como base do atraso: a condição "se atrasar" usa só o horário escrito pelo titular na ordem.
6. Os caminhos da modalidade B ficam latentes enquanto `ESCOPOS_HOMOLOGADOS` estiver vazio; foram exercitados com escopo hipotético só dentro dos testes.
7. O corte da madrugada é restritivo: uma ordem dada às 07h50 sai do andamento às 08h do mesmo dia.
8. `isis_delegation.py` não tem trava de arquivo própria; contra corrida, o rollback exige o serviço parado e confere inode, mtime e tamanho de `delegations.json`.
9. 59 suítes (dados reais) ou 79 (sintéticos) falham igual antes e depois; nelas o sinal de regressão é mais fraco. Nenhuma métrica de desempenho foi estimada.
10. As mudanças nos módulos de produção só valeriam depois do reinício dos processos que os carregam; nada foi reiniciado.
11. Os limites e prazos novos (janelas, revisões, quantidade de mensagens, 12 h, 48 h) são constantes de código e precisam de confirmação do titular.
12. Cada verificação achou variantes que a anterior não cobria; a última (10.12) não prova que não restem outras.
13. Na conversa com o destinatário, a fase do pedido vai até a primeira resposta dele, a primeira mensagem da Ísis a ele ou 10 minutos depois da mensagem de vínculo. Nessa fase, mensagem do titular só conta se for revogação, suspensão ou recebimento; uma contraordem escrita ao fornecedor nesse intervalo, sem palavra de cancelamento, não é vista como decisão posterior.
14. Na conversa própria, mensagem do titular sem o assunto da missão só passa pela lista de permissões quando é curta (até 8 palavras, ou até 20 se for restrição com verbo de contato e condição ou parada) e vem até 30 minutos depois da ordem ou traz palavra de parada, verbo de contato ou execução pelo próprio titular. Mensagem curta com duas ou mais palavras de conteúdo fora do vocabulário de referência é lida como de outro assunto (para não barrar a ordem de outro assunto, cenário 46), salvo restrição sobre o destinatário ou execução pelo titular; uma decisão sobre a missão escrita assim, sem nome, sem assunto e sem palavra de parada, não é vista (ex.: "quem resolve agora é a Paula" depois de 30 minutos). Restrição cuja primeira palavra depois do verbo de contato é outra pessoa (nem o destinatário cadastrado, nem papel dele, nem vocabulário de referência) é lida como outro assunto. "Me + verbo de contato" também, quando a mensagem nomeia um terceiro com maiúscula e não tem "só", "apenas", cobrança, revogação ou suspensão ("me avisa se a Bruna ligar"). Terceiro escrito em minúscula não é reconhecido como nome, e a mensagem bloqueia (restritivo). Mensagem longa sem o assunto só alcança cancelamento, suspensão, adiamento e recebimento, e só quando não tem objeto próprio de outro assunto.
15. A missão expira com o prazo real; depois disso uma contradição nova deixa de ser vigiada pela AE e a tarefa segue o caminho vigente. O desfazer e a avaliação que já estavam pendentes são aplicados mesmo com a missão vencida ou revogada, só para desfazer.
16. Da quarta à nona, as verificações não passaram por verificadora independente: os achados foram conferidos por reprodução e pelos cenários 66 a 70. A dimensão de dados e testes não teve revisão depois da terceira verificação. A nona verificação (10.12) cobriu só o diff de d3d158b, procurando regressões permissivas. As correções dela (commit 33a82e6) foram conferidas por reprodução, pelos corpus das revisoras, por comparação com 7720b36 e 027a791 e pelos cenários 69 e 70, sem nova rodada de revisoras.
17. Se o titular reabre a tarefa que a AE concluiu e a fecha de novo antes do tick seguinte, a AE não vê a reabertura; uma contradição posterior volta a tarefa para ele (restritivo).
18. Se a delegação não consegue gravar a marca de fechamento e o titular reabre a tarefa antes do tick seguinte do PRA, a reabertura não é detectada e um relato posterior pode ser conferido e fechado pela Ísis de novo (permissivo; exige falha do banco da AE naquele instante; a marca é refeita no primeiro tick com a tarefa encerrada).
19. A lista de cortesia que não desfaz a conclusão é fechada: qualquer outra palavra ou emoji do destinatário depois do fechamento desfaz e devolve a tarefa ao titular ('Gostou da pizza?', 'Imagina, nada', 'Boa!', 'Entregue ✔️', 'Tudo tranquilo'). É restritivo e pode gerar reaberturas desnecessárias.
20. O fechamento seguido de reabertura pelo titular, sem linha de conclusão da AE (plano verificado e delegação ainda sem fechar), só é visto se um tick do PRA cair entre o fechamento e a reabertura; se os dois acontecem entre dois ticks, um relato posterior pode ser conferido e fechado pela Ísis (permissivo). Quando um tick já viu a tarefa fechada, a conferência e o relato que rodam antes do tick seguinte vão ao titular (EC-R9-0, caso 2, corrigido).
21. Objetivo cujo primeiro sintagma é papel de pessoa ('Receber o técnico da internet') não dá assunto à ordem: 'cobra o técnico' fica só de leitura quando o técnico não é o nome cadastrado na rota (restritivo).
22. A negação da entrega é lida por posição: só nega quando vem antes do verbo de entrega na mesma oração. Formas com a negação depois ('Chegou não', 'Chegou nada') vão ao titular em vez de reabrir a cobrança (restritivo).
23. Restrição de outro assunto com uma só palavra fora do vocabulário de referência ('Ísis, liga pro dentista só depois do almoço') barra a missão; o contrário reabriria a leitura de papéis do destinatário como outra pessoa (restritivo).
24. Depois do fim da missão, um desfazer pendente (gravado antes de uma queda ou de uma falha do coletor) é aplicado mesmo que uma resposta suficiente tenha chegado depois: a tarefa volta ao titular. É restritivo e resulta da reversão da correção EC-R9-4, que a nona verificação mostrou ser permissiva.
25. Os emoticons alegres que não contradizem a conclusão são uma lista fechada. "Valeu :D" e "Valeu <3" contradizem, porque a lista de palavras de cortesia lê "D" e "3" como palavras (restritivo).

### 10.14 Decisões realmente indelegáveis do titular
1. Fonte de autoridade autenticável e separação de usuários (10.9, P17).
2. Aplicar ou não os patches P10 e P11.
3. Homologar ou não um escopo da modalidade B (`B-FORNECEDOR-PEDIDO-V1` ou a proposta `B-ENTREGA-EM-ANDAMENTO-V1`), com textos, limites e janelas; ligar ou não a reemissão R1.
4. Ratificar a correção de 11/12 na trava de agenda.
5. O que fazer com os temporários legíveis (P19), OK para apagar `/dev/shm/ae_scan_tmp.3023614` e os dois arquivos de saída deste trabalho em `/tmp` (item 10.10).
6. Aceitar ou não o custo da leitura por lista de permissões (ordem legítima fora da gramática vai ao caminho de aprovação atual) e o corte da madrugada.
7. As decisões pendentes do item 8 que continuam valendo (FAILOVER_LEGADO, cancelamento silencioso da delegação, condução até 2036, `ISIS_IGNORAR_VETO`, Matriz e P1 a P18).

### 10.15 Entrega
Entregue ao GPT para nova auditoria. A seção 9 fica superada por esta seção: nenhuma ativação produtiva é pedida antes de os critérios impeditivos serem resolvidos.
