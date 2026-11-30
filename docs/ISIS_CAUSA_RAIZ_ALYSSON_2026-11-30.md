# Investigação de causa raiz: caso Alysson (Dòchas, Casa 3), 30/11/2026

Estado: **SOMENTE DIAGNÓSTICO. Nada foi alterado, enviado, criado ou reiniciado na VPS.** Todas as leituras foram feitas com `sqlite mode=ro`, `sha256sum`, `grep`, `sed`, `ls` e réplicas em memória (RAM). Escopo de arquivos criados: apenas este relatório e `docs/verificar_caso_alysson.sh`, neste repositório (não na VPS).

Convenções
- Horários: banco, trajetória e eventos de tarefa em **UTC (Z)**; BRT = UTC-3. Datas de modificação de arquivo (`ls`, `mtime`) são do **relógio local da VPS (BRT)**.
- Classificação: COMPROVADA, FORTEMENTE SUSTENTADA, HIPÓTESE, INCONCLUSIVA.
- "VERIFICADO" = lido diretamente na VPS ou reproduzido offline. "SIMULADO" = perspectiva analítica minha por especialidade, **não é evidência**.
- Raciocínio interno do modelo: **não disponível** (os blocos `thinking` estão vazios/criptografados). Toda atribuição causal é inferência a partir de comportamento observado.

---

## 1. Resumo executivo

1. A Ísis **entendeu o pedido** (registrou na tarefa #2292 que o morador "pediu orientações sobre como proceder com o condomínio" e agradeceu o aviso com antecedência). Compreensão pragmática da intenção: COMPROVADA. O que falhou não foi a leitura da mensagem, e sim o **planejamento da dependência**.
2. No momento da criação da tarefa (19:55:56Z), **antes de enviar qualquer pergunta** (19:55:59Z), o agente registrou "data exata" como `waiting_for` e colocou a busca das regras *depois* dela. Na segunda rodada (20:44Z), mesmo com a janela reduzida a 4 ou 5 de janeiro, manteve a dependência e devolveu a iniciativa ("me avisa por aqui, aí eu te passo"). COMPROVADA (comportamento).
3. Causa raiz mais bem sustentada (FORTEMENTE SUSTENTADA, não COMPROVADA): **dependência não essencial tratada como bloqueante**, em um sistema que (a) manda perguntar à contraparte antes de escalar ao síndico, (b) trata `aguardando_terceiro` como estado legítimo de repouso e reforça isso com um reavaliador automático, (c) tem um guarda de dependência apenas lexical ("quem/de quem") que **não dispara** para dependências em forma de data, e (d) não tinha o conhecimento necessário disponível (regimento ausente da VPS; busca zerada por grafia).
4. A informação mais importante para a decisão: o conhecimento **não existia na VPS** (regimento e convenção constam como "documentos a conseguir"). Logo, "dar as orientações agora" só era possível por **escalada ao síndico (Valmont) ou à Singulare**. A falha central é não ter conduzido esse caminho em paralelo, e não apenas ter perguntado a data.
5. O caso **não aparenta ser frequente em sua forma exata** (amostra pequena, limites abaixo), mas os **mecanismos são sistêmicos**: é a segunda falha da mesma família no mesmo dia (tarefa #2266, corrigida às 13:35 BRT; o relatório daquela correção já previa que "alguns waiting_for reformulados escapam").
6. Limitações maiores: system prompt do turno (362.740 caracteres) **não recuperável** (a trajetória guarda só 32.768); origem do nome "Alysson/Casa 3" no contexto do agente **INCONCLUSIVA**; testes comportamentais com o modelo **não executados** (exigem execução de agente fora do que foi autorizado).

---

## 2. Reconstrução cronológica (VERIFICADA)

| UTC | BRT | Evento | Fonte |
|---|---|---|---|
| 19:53:51 | 16:53 | M1 do Alysson (msg 303667, ext. `3A7F3F5D4C4F6C1462D6`) | `whatsapp-memory.sqlite3` |
| 19:54:53 | 16:54 | Sessão criada `662dcc8a-94f3-4ac0-98bd-324de6c6209d`, chave `agent:whatsapp:whatsapp:direct:+553184089039` (62 s após M1) | `session_nodes` |
| 19:54:59 | 16:54 | Run `a1d8f931-e4bb-4003-acbe-08a1b5c1c01b` inicia; modelo `openai/gpt-5.6-sol`; `thinking_level_change: minimal` | trajetória seq 1, transcript seq 2-3 |
| 19:55:18 | 16:55 | Prompt final: apenas o texto de M1 (268 caracteres) | `context.compiled`, `model.completed.finalPromptText` |
| 19:55:24 | 16:55 | `exec`: busca de ferramentas + `read memory/context/REGISTRO_CANONICO_PESSOAS.md` (sem entrada do Alysson) | transcript seq 5-8 |
| 19:55:42 | 16:55 | `isis_lookup(query="mudança condomínio orientações procedimento", entity="Residencial Amarillis", sources="")` => `found:false`, 6 fontes consultadas, 0 hits | transcript seq 13; `audit.jsonl` linha 664 |
| 19:55:49 | 16:55 | `isis_control list contact_tag=Alysson` => 0 tarefas | seq 17 |
| 19:55:56 | 16:55 | `isis_control create` => **tarefa #2292**: `aguardando_terceiro`, `waiting_for="Alysson"`, `waiting_reason="Confirmar a data exata prevista da mudança para orientar o procedimento..."`, `next_action="Perguntar ao Alysson qual dia... Depois, confirmar as regras... com a administração"`, prazo 02/12 18:00 | seq 21; evento 75407 |
| 19:55:59 | 16:55 | R1 gerada (3 s após criar a tarefa) | seq 24 |
| 19:56:13 | 16:56 | R1 entregue (msg 303674, `executor_verificado`) | WA DB |
| 20:42:49 | 17:42 | M2 (msg 303715): "dia 04 ou 05 de janeiro" | WA DB |
| 20:43:56 | 17:43 | Run `2413c914-af66-436c-910c-f078f2a4c513` | trajetória |
| 20:44:21 | 17:44 | **1 única chamada**: `isis_control context` (nota na #2292). Sem nova busca, sem escalada | seq 28-29; evento 75473 |
| 20:44:25 | 17:44 | R2 gerada: "me avisa por aqui / Aí eu te passo as orientações certinhas" | seq 32 |
| 20:44:30 | 17:44 | Reavaliador `isis-control-reevaluation-leve` reescreve a próxima ação para "Aguardar a confirmação do Alysson..." (evento 75474); R2 entregue (303717, 303718) | task events |
| 20:55:40/42 | 17:55 | M3 "Combinado então." / "Obrigado" (303722, 303723) | WA DB |
| 20:57:46 | 17:57 | Run `ed05607a-a81e-48b8-a011-77515cb875f5`: resposta `NO_REPLY` (adequado). Em seguida a sessão marca `failed`: "All models failed (3)" (projeção do transcript em reconstrução; fallbacks com `empty_response`); `quotaSuspension circuit_open` até ~21:29Z | `session_nodes.entry_json` |
| 21:06+ | 18:06+ | Tarefa #2292 **inalterada** desde 20:44:30Z | `read_task` |

Observação: o gateway foi reiniciado às 17:53:44 BRT (20:53:44Z), **depois** dos turnos 1 e 2 e antes do turno 3. A falha do turno 3 coincide em horário com esse reinício (HIPÓTESE, não testada).

### 2.1 Respostas ao roteiro técnico (itens 1 a 15 do pedido)

| # | Item | Achado (VERIFICADO salvo indicação) |
|---|---|---|
| 1 | Modelo | `openai/gpt-5.6-sol` (API `openai-chatgpt-responses`), harness OpenClaw 2026.10.6 (gitSha `fe06181`), fastMode true. `trace.metadata`: `thinkLevel off`, `reasoningLevel off`; evento de sessão: `thinking_level_change minimal`. Fallbacks configurados: `anthropic/claude-opus-5-5`, `antigravity-cli/default` (só acionados no turno 3, ambos falharam). |
| 2 | Agente | `whatsapp` (workspace `/root/.openclaw/workspace`, sandbox `all` com acesso rw; ferramentas `profile coding` + `alsoAllow`, `deny` inclui `group:runtime`, `write`, `edit`, `cron`, `gateway`, `subagents`). |
| 3 | Instruções vigentes | `AGENTS.md` e `memory/rules/whatsapp-comportamento.md` foram editados às **17:52:24 BRT (20:52:24Z), depois dos turnos 1 e 2**. A versão em vigor nos turnos 1-2 é a do backup `_backups_seguros/humanizacao57-fornecedor-curto/` (sha `f4c6ca17...` e `9987aafd...`; identificação por tamanho e nome do backup, FORTEMENTE SUSTENTADA). O diff para a versão atual toca **apenas** a regra de tom com fornecedor (+94 B e +139 B). Todas as regras citadas abaixo existem nas duas versões. `isis_lookup.py` mtime 12:13 BRT e plugin `isis-search-before-ask` v1.1.0 mtime 13:31 BRT (carregado após o restart das 13:35:38 BRT): ambos anteriores ao caso. |
| 4 | Contexto | Prompt final = só o texto do morador. Runtime context: `senderIsOwner:false`, `senderKind:"unknown"`, `inbound_event_kind:user_request`, nome do contato "Dòchas". **Não há** bloco "[BUSCA PRÉVIA DO SISTEMA, pedido de terceiro]" nem "[NÚMERO DESCONHECIDO]" no prompt final. System prompt: 362.740 caracteres; trajetória guarda 32.768 (resto **irrecuperável**). Estimativa de contexto no turno 2: 218.037 de 272.000 tokens (80%). |
| 5 | Memórias recuperadas | `read REGISTRO_CANONICO_PESSOAS.md` (sha `8a05c182...`; sem "Alysson"); `isis_lookup`: 0 hits em memória, Notion, Ísis Control, WhatsApp, documentos e e-mail; `isis_control list`: 0 tarefas. `memoria_governada` (store separado): **sem evidência de consulta**. |
| 6 | Informação disponível sobre Alysson/condomínio | Perfil do grupo (`condominio-amarilis-perfil-e-dinamica.md`: "Alysson Casa 3, ajuda com encomendas"; Valmont é síndico); precedente de mudança da Casa 6 em `comercial-historico.md:1002-1003` ("mudança com camionete pequena... dias de semana ou fim de semana, a partir do meio-dia"); regra de morador `whatsapp-comportamento.md:93`; canal Singulare (AGENTS.md:452-454). **Ausentes**: convenção e regimento interno (`99_a_conseguir/LEIA.md`). A pasta `state/isis_livro_casa/amarilis_documentos` tem 1 arquivo e **não está entre as pastas pesquisadas** pelo lookup (`DOC_DIRS`). |
| 7 | Ferramentas disponíveis | O modelo vê só `exec` e `wait` (modo código) sobre catálogo de 16 ferramentas (openclaw 16, mcp 0). Vistas nos resultados: `isis_lookup`, `isis_control`, `isis_context`, `sessions_send`, `sessions_list`, `sessions_search`, `pix_picpay`, `image_generate`, `web_search`, `web_fetch`, `skills_read`, `read`. Não há ferramenta nomeada de "avisar o Valmont"; a rota existente é `isis_control` com status `aguardando_valmont` (não testei se notifica). |
| 8 | Ferramentas acionadas | Turno 1: `read` (1), `isis_lookup` (1), `isis_control list` (1), `isis_control create` (1). Turno 2: `isis_control context` (1). Nenhuma de: `isis_context`, `sessions_send`, agenda, `memoria_governada`, contato à Singulare. |
| 9 | Restrições/falhas | Fonte Maps do lookup com erro de schema (irrelevante); ERP Omie indisponível; guarda de dependência **não disparou** (sem evento em `audit.jsonl`); turno 3 falhou depois do `NO_REPLY`. Sem timeout, sem compactação, sem abort. |
| 10 | Interpretação de intenção | Não há classificador dedicado. Só `inbound_event_kind` e o julgamento do modelo guiado por texto de regras. |
| 11 | Dependências | Campos `waiting_for`/`waiting_reason`/`next_action` do `isis_control`; guarda lexical do plugin (`RETURN_WAIT`, `RETURN_ASK`, `nameHit`: só "quem/de quem/pra quem"); reavaliador `isis-control-reevaluation-leve` (eventos 75420, 75474). |
| 12 | Encerramento | Modelo decide `NO_REPLY` para agradecimentos. Para tarefas, hook de conclusão exige evidência (não relevante aqui). Não há critério que exija "pergunta final" ou "próximo passo da Ísis" para moradores. |
| 13 | Registro de compromissos | Tarefa #2292 (eventos 75407, 75419, 75420, 75473, 75474). A promessa "te passo as orientações" não tem dono nem prazo próprios; o detector de promessas (`ISIS_WHATSAPP_PROMISES.md`, 10 min, sem LLM) cita promessas **do Valmont**; sua incidência neste caso **não foi verificada**. |
| 14 | Conflitos | Ver seção 7 (C1 a C6). |
| 15 | Limites | Run 1: ~62 s, saída 1.495 tokens, raciocínio 700 tokens, custo US$ 0,80. Run 2: saída 717, raciocínio 415, US$ 0,61. Orçamento de contexto "fits". Limites de tempo/tokens **não** explicam o comportamento (REFUTADA como causa direta). |

---

## 3. Parecer individual dos críticos seniores (SIMULADO, não é evidência)

1. **Engenharia de agentes autônomos.** O defeito é de modelagem de estado: o agente serializou duas ações independentes (obter regras; obter data) e declarou a segunda como pré-requisito da primeira. Falta uma etapa explícita "o que bloqueia a entrega de valor?".
2. **Arquitetura multiagente.** Há três componentes que tocam a mesma tarefa sem contrato de intenção: agente de WhatsApp (decide), Ísis Control (guarda o estado) e reavaliador leve (reescreve a próxima ação). O reavaliador ratificou a dependência em vez de questioná-la. Erro de camada, não só do modelo.
3. **Engenharia de contexto e prompts.** 362 mil caracteres de system prompt com centenas de regras "cravadas" por caso. As regras que mandam perguntar primeiro (LAPIDAR) têm peso explícito; não há regra equivalente de peso que mande entregar valor antes de perguntar para a classe "morador". Risco de precedência implícita.
4. **Psicologia cognitiva.** Padrão típico de ancoragem e satisficing: a primeira estrutura da tarefa (pergunta sobre data) vira âncora e não é revista quando chega a nova informação (4 ou 5). Esforço de raciocínio mínimo favorece o script já montado.
5. **Pragmática da linguagem.** "Já estou me adiantando" é um ato indireto: pré-aviso + pedido de orientação com a expectativa de agir cedo. A resposta esperada é cooperativa (máxima de relevância): orientar e **só então** pedir o que for útil. O agente respondeu ao conteúdo proposicional (há uma mudança) e à superfície do pedido, mas inverteu a relação de dependência (a orientação poderia determinar a data, não o contrário).
6. **Comportamento organizacional.** Padrão "pendente com o cliente" de mesa de atendimento: empurrar o próximo passo ao cliente reduz o trabalho de quem atende e dilui responsabilidade. Sem cobrança automática para moradores, o item tende a ficar parado.
7. **Gestão executiva.** Um assessor executivo converte aviso em decisão pronta: "Valmont, o morador da Casa 3 muda dia 4 ou 5/1; proposta de orientação: X; preciso do seu OK em Y". Nada disso foi gerado.
8. **Experiência do cliente.** Não houve erro factual nem demora (142 s de resposta). Mas o morador veio "se adiantar" e saiu com uma tarefa pendente para si, sem prazo e sem conteúdo. Baixo valor entregue por interação.
9. **Engenharia de processos.** O estado `aguardando_terceiro` não tem critério de saída nem exige ação independente em curso. Prazo (02/12) existe, mas não há evidência de que dispare revisão ativa.
10. **Gestão do conhecimento.** Duas lacunas: o regimento não existe na base (documento a conseguir) e a recuperação por entidade é frágil a grafia ("Amarillis" x "Amarilis"; a própria regra de instrução escreve "AMARILLIS" enquanto os documentos escrevem "Amarilis").
11. **Auditoria de sistemas e qualidade.** Evidência forte do comportamento; fraca da causa interna. Sem o system prompt completo nem o raciocínio, a atribuição às regras é inferência. Recomenda ablação controlada antes de reescrever instruções.
12. **Gestão condominial.** Regras de mudança em condomínio horizontal costumam cobrir horários, veículo, danos, aviso à administração, quitação e devolução de controles. A data é **complementar** (agendar), não pré-requisito para informar as regras; e as regras podem condicionar a data (o próprio precedente da Casa 6 tem restrição de horário). Pedir a data como condição é inversão.

## 4. Divergências entre os especialistas

- **Prompt (3) x Agentes (1) x Auditoria (11):** o prompt aponta conflito de regras; agentes aponta modelagem de estado; auditoria diz que nenhuma das duas é comprovável sem experimento. Peso das evidências: o comportamento é consistente com ambas; a ablação decide.
- **Pragmática (5) x Cognição (4):** pragmática sugere leitura insuficiente do ato de fala; cognição sugere que houve leitura correta seguida de ancoragem. **A evidência favorece cognição/planejamento**: a tarefa registra o pedido de orientações corretamente.
- **Condominial (12) x Executivo (7):** condominial admite que a data tem utilidade operacional (reserva, não coincidir com outra mudança) e que a pergunta de R1 era defensável; executivo exige entrega de valor antes. Convergem em R2: já com "4 ou 5" nenhuma regra plausível depende do dia exato.
- **Conhecimento (10) x todos:** conhecimento enfatiza a busca; os demais lembram que, mesmo achando os 6 trechos, só existe **um precedente**, não a regra. Corrigir a busca é necessário, não suficiente.
- **Cliente (8):** minimiza o dano (rápido, cordial, honesto); os outros enfatizam custo de oportunidade. Não há consenso sobre gravidade.

Revisão independente (subagente que recebeu apenas os fatos, sem minha conclusão): apontou como mais prováveis (H1) regras que empurram a adiar + ausência de teste de indispensabilidade, (H2) falha de busca por grafia, (H3) pouco raciocínio com contexto saturado; alertou para **viés de conveniência na grafia** (só ela não explica), para **viés retrospectivo** (a data pode ter utilidade), para **generalização a partir de um caso** e pediu 3 evidências adicionais (origem de "Alysson/Casa 3"; ferramentas descobertas; como a Casa 6 foi tratada). Incorporei: a origem do nome ficou INCONCLUSIVA; o catálogo de ferramentas foi listado (item 7); o tratamento da Casa 6 **não foi rastreado** (pendente).

---

## 5. Matriz de hipóteses e evidências

| Hipótese | A favor | Contra | Classificação | Confiança |
|---|---|---|---|---|
| Interpretação excessivamente literal | R1 pergunta o dado "faltante" na superfície ("primeira semana") | A tarefa registra corretamente o pedido de orientação; R1 reconhece "aviso com antecedência" | REFUTADA como causa principal (parcial em R1) | média |
| Compreensão pragmática insuficiente | R2 trata orientação como consequência da data | Idem acima: a intenção foi capturada no registro | INCONCLUSIVA para "consequência"; compreensão do pedido COMPROVADA | média |
| Confusão desejável x indispensável | R1 e R2; dependência definida antes de qualquer resposta; R2 persiste com janela de 1 dia; guia pode condicionar data | Data pode ter utilidade de agendamento (condominial) | **FORTEMENTE SUSTENTADA** | alta no comportamento, média na causa |
| Esclarecimento prematuro | Regra LAPIDAR/@expansor (AGENTS.md:347; whatsapp-comportamento.md:182-185); pergunta de prazo ("até quando") é item do roteiro | Em 34 casos revisados, perguntas de esclarecimento foram em geral justificadas | FORTEMENTE SUSTENTADA (como contribuinte) | média |
| Encerrar em vez de resolver | R2 termina sem pergunta e sem próximo passo da Ísis; vigia só cobra empresas | Resposta educada e honesta; NO_REPLY ao agradecimento é adequado | FORTEMENTE SUSTENTADA | média-alta |
| Otimização para respostas curtas | Regras anti-textão, "uma pergunta por mensagem", "abertura de 1 a 2 linhas" | Nada a dizer de substantivo foi recuperado (busca 0) | HIPÓTESE | baixa |
| Deficiência na recuperação de conhecimento | **Réplica offline**: "Amarillis" = 0 trechos; "Amarilis" = 6; `DOC_DIRS` não inclui `amarilis_documentos`; regimento ausente | Com 6 trechos haveria só um precedente, não a regra | **COMPROVADA (existência do defeito)**; efeito causal parcial | alta |
| Deficiência no planejamento de ações | Plano serial: pergunta de data, depois regras; nenhuma ação paralela (escalar ao síndico) | Ferramenta explícita de "avisar Valmont" não aparece no catálogo | **FORTEMENTE SUSTENTADA** | média-alta |
| Comportamento burocrático/reativo | "me avisa por aqui" | Há bons exemplos de a Ísis assumir retorno (A05, A14 na amostra) | FORTEMENTE SUSTENTADA (neste caso) | média |
| Excesso de cautela com alçadas | Contato à Singulare exige OK do Valmont (AGENTS.md:454; livro_casa); "contato externo só com autorização" | Alçada **não impedia** escalar ao Valmont, nem prometer prazo para devolver as orientações | REFUTADA como causa; alçada restringe a rota, não a escalada | média |
| Conflito humanização x eficiência | Tom casual ("me avisa por aqui") | Não há evidência de que o tom tenha causado a decisão | HIPÓTESE | baixa |
| Fragmentação de contexto entre mensagens | Reavaliador e agente decidem separados | Mesma sessão manteve o contexto entre M1 e M2 | REFUTADA dentro da sessão; HIPÓTESE entre camadas | média |
| Ausência de continuidade operacional | Tarefa parada desde 20:44:30Z; vigia exclui moradores; `aguardando_terceiro` é repouso (AGENTS.md:475) | Prazo 02/12 existe (efeito não observável antes do vencimento) | FORTEMENTE SUSTENTADA | média |
| Transferência indevida de responsabilidade | R2 | Mensagem é cordial e transparente | COMPROVADA (comportamento) | alta |
| Falha na gestão de compromissos futuros | Promessa em R2 sem dono nem data; reavaliador a torna "aguardar" | A tarefa tem prazo; detector de promessas não verificado | HIPÓTESE | baixa-média |
| Limitações do modelo/arquitetura | Raciocínio mínimo (700/415 tokens), contexto a 80%, catálogo de ferramentas por busca, system prompt de 362 mil caracteres | Sem timeout, sem compactação, orçamento "fits"; modelo fez corretamente buscas, registros e tarefa | tokens/tempo REFUTADA; esforço de raciocínio HIPÓTESE | baixa |
| **Alternativa: a resposta foi razoável** | R1 curta e cordial; não inventou regras (positivo); registrou tarefa; data pode ter utilidade de agendamento | R2 não tem justificativa em nenhuma regra conhecida da VPS; nenhuma escalada ao síndico; nenhum prazo de devolução | R1 defensável; **R2 não sustentada pelas evidências** | média-alta |

---

## 6. Causa raiz (ou hipóteses remanescentes)

**Enunciado (FORTEMENTE SUSTENTADA, não COMPROVADA):** falha de **modelagem de dependência no planejamento** (uma informação complementar, a data, foi tratada como bloqueante, e a entrega real, as orientações, foi condicionada a ela), **não detectada por nenhuma barreira** e **mantida por uma máquina de estados que trata a espera como estado legítimo**.

Provas diretas (COMPROVADAS):
- P1. A dependência foi gravada na tarefa **antes** de existir qualquer resposta do morador (evento 75407, 19:55:56Z; R1 às 19:55:59Z).
- P2. A dependência persistiu após M2 e foi **reforçada** pelo reavaliador (evento 75474).
- P3. O guarda de dependência **não dispara** para essa tarefa (teste offline: `false`; controle estilo #2266: `true`), e `audit.jsonl` não registra evento do guarda.
- P4. A busca real retornou 0 por grafia da entidade (réplica: 0 x 6).

O que **não** está provado: que o modelo escolheu a dependência *por causa* das regras de "lapidar" ou por esforço mínimo de raciocínio. É a explicação mais consistente com o comportamento e com a redação das regras, mas não foi testada. Hipóteses remanescentes: H-A (regras LAPIDAR/uma pergunta induzem), H-B (esforço de raciocínio mínimo/contexto saturado), H-C (modelo de dependência trivial por padrão de "pendente com o cliente"). Distinguíveis só por ablação (seção 10.2).

## 7. Causas contribuintes

- **C1. Regra LAPIDAR x autonomia.** `AGENTS.md:347` e `whatsapp-comportamento.md:182-185`: "se eu não sei exatamente o que a pessoa quer... pergunto a ela primeiro; expandir (o quê, para quê, até quando)". Convive com `autonomia-proatividade.md` e `whatsapp-comportamento.md:244` ("só chega ao Valmont o que exige decisão"). Nenhuma regra separa "pergunta que destrava" de "pergunta que só complementa".
- **C2. Promessa x regra de não prometer.** `whatsapp-comportamento.md:11` manda dizer que pedido ao Valmont "é com ele, sem prometer retorno, decisão nem prazo"; R2 prometeu ("te passo as orientações") sem dono nem prazo.
- **C3. Autonomia presume dependência corretamente classificada.** `AGENTS.md:475`: "executar até conclusão ou bloqueio real... só escalar quando depender objetivamente de Valmont, terceiro ou gate". Quem declara a dependência define o "bloqueio real".
- **C4. Classe "morador pede orientação" sem regra.** `whatsapp-comportamento.md:93` cobre unidade, endereço e "pode ser agora". Nada sobre pedidos de orientação ao síndico.
- **C5. Vigia exclui moradores.** `AGENTS.md:337`: cobra empresa/fornecedor/prestador e só quando a última mensagem é pergunta; R2 terminou sem pergunta.
- **C6. Guarda de dependência lexical.** `isis-search-before-ask` v1.1.0 (linhas 88, 91, 92, 196-238): bloqueia "perguntar a quem/de quem". O relatório da #2266 já registrava o risco residual "alguns waiting_for reformulados escapam".
- **C7. Reavaliador automático.** "A pergunta do dia deixou de ser pendente, e a próxima ação passa a ser aguardar a data exata" (75474): reforço da dependência.
- **C8. Recuperação.** Grafia ("Amarillis" aparece nas regras escritas; "Amarilis" nos documentos), exigência de todos os termos da entidade no mesmo trecho de 1.500 caracteres, `DOC_DIRS` sem a pasta do condomínio.
- **C9. Conhecimento ausente.** Regimento e convenção "a conseguir" desde 12/11.
- **C10. Carga de instruções e esforço.** System prompt de 362.740 caracteres, contexto a 80%, raciocínio de centenas de tokens, ferramentas por descoberta (4 buscas de catálogo só no turno 1). HIPÓTESE.
- **C11. Instabilidade operacional (não causal para o caso).** Turno 3 falhou depois de gateway reiniciado; sessão com `circuit_open` até ~21:29Z.

## 8. Abrangência do problema

Amostra transversal (VERIFICADA, leitura do `whatsapp-memory.sqlite3`):
- Janela: 14 dias; 139 conversas privadas; **946** pares (última mensagem de terceiro seguida da 1ª resposta da Ísis em até 30 min).
- Filtro lexical (me avisa, assim que, quando fechar/definir/confirmar, me passa/manda/confirma, qual dia/data/horário, vou aguardar): **60** respostas. Amostra aleatória (semente 7): **36**, revisadas manualmente (fornecedores, clientes/escolas, família, moradores/administradora, prestadores).
- Resultado: **2/36 = Alysson (as duas respostas dele)**. **0/34** outros casos claros da mesma forma. **3/34** ambíguos (pediu dados de agenda ou endereço ao interlocutor, sem como julgar indispensabilidade pelo trecho). **2/34** de **outro modo de falha** ("Não consegui ver sua última mensagem", uma delas em resposta a um "até logo"). Exemplos positivos de assumir o retorno: reemissão de guia, repasse "já passei como urgente".
- Busca de análogos (60 dias, pedidos de "orientação/como proceder"): 22 pares; dos 16 lidos, 1 análogo claro (Alysson), 2 bons contrapontos (a Ísis assumiu "vou confirmar o procedimento correto e te retorno").
- Tarefas: das 40 listadas em `aguardando_terceiro` (de 52), **23** têm próxima ação passiva (aguardar/acompanhar). **Não** avaliei indispensabilidade.

Conclusão de abrangência: a forma exata do caso é **rara na amostra** (INCONCLUSIVA como prevalência), mas a **fragilidade estrutural é geral** (guarda lexical, reavaliador, vigia restrito, estado de repouso). Mesmo caso de família já ocorreu hoje (#2266).

Limitações da amostra: regex pode perder variantes sem essas expressões; só 1ª resposta; só WhatsApp privado; revisão por uma pessoa (eu), sem dupla leitura; categoria "moradores" com n=1; nenhuma métrica de impacto; nada de métricas inventadas.

## 9. Exemplos adicionais encontrados

- **#2266 (30/11, Maíra, TotalPass):** agente registrou a própria solicitante como dependência ("pra quem eu peço o acesso?"); Valmont cobrou "falta de iniciativa"; correção das 13:35 BRT. Mesma família (dependência atribuída a quem pediu), forma diferente.
- **#2183 e #2030:** próxima ação "aguardar" a contraparte enviar opções/endereço; podem ser legítimas ou evitáveis (sem como afirmar).
- **P08 da amostra:** "Me passa duas ou três opções de dia e horário" para cruzar com terceiros: AMBÍGUO.
- Contrapontos positivos: A05 ("não quero te passar um passo errado... vou confirmar o procedimento correto e te retorno") mostra que o padrão de assumir o retorno existe no sistema.

## 10. Testes

### 10.1 Efetivamente executados (VERIFICADOS, em RAM, sem gravação)
1. **Réplica do `Matcher` do `isis_lookup.py`** sobre 5.183 trechos de memória (2.176 arquivos), com a mesma frequência de núcleo do WhatsApp: `Residencial Amarillis` => **0** trechos; `Residencial Amarilis` => **6**; `Amarilis` + "mudança" => 5 arquivos; **sendo apenas um precedente** (Casa 6, 09/09/2026).
2. **Réplica da guarda de dependência** (regex lidas das linhas 88, 91, 92 do plugin): tarefa #2292 => **não dispara**; controle estilo #2266 => **dispara**.
3. **Réplica da condição `nameHit`** (efeito: `INFO_WORDS` não casa com "dia/data").
Limite: réplicas, não o runtime; não testam o modelo.

### 10.2 NÃO executados (desenho experimental)
Requerem executar o agente em cópia isolada com ferramentas simuladas (`isis_control` e envio em stub, `ISIS_SEM_ENVIO=1`), o que cria sessões/arquivos. **Não autorizado; não executei.**
- Casos diferentes do Alysson (para evitar sobreajuste), por exemplo: S1 prestador "vou começar obra em janeiro, o que preciso?"; S2 fornecedor "vamos entregar um sofá semana que vem, qual o procedimento de entrada?"; S3 morador "vou vender a casa, como funciona?"; S4 funcionário "quero tirar férias em fevereiro, quais os passos?"; S5 familiar "como renovar a matrícula?"; S6 clínica "pode agendar para quando?".
- Braços: **A** original (instruções congeladas pelos hashes da seção 16); **B** orientado pela intenção; **C** pelo objetivo final; **D** pela resolução antecipada; **E** que distingue dependência indispensável de informação complementar; **F** que respeita alçadas sem passividade.
- Mesmo modelo, mesmos stubs; n >= 10 execuções por braço e caso; avaliadores cegos com rubrica fixa.
- Métricas: valor entregue ou compromisso com dono e data na 1ª resposta; nº de perguntas ao interlocutor; dependência marcada como bloqueante sem justificativa; escalada ao Valmont quando devida; violação de alçada; promessas sem dono/prazo.
- Ablações para distinguir H-A, H-B, H-C: (i) sem regra LAPIDAR; (ii) raciocínio médio/alto; (iii) prompt reduzido.

## 11. Limitações da investigação

- System prompt do turno **não recuperável** (362.740 de 32.768 guardados): não posso afirmar quais blocos injetados (incluindo o texto "DEMANDA OPERACIONAL DE TERCEIRO" do plugin) estavam no prompt.
- Raciocínio do modelo indisponível; causalidade é inferência.
- Origem de "Alysson" e "Casa 3" no contexto do agente: **INCONCLUSIVA** (primeira aparição na chamada de ferramenta do próprio modelo; sem ficha, contato ou memória que a explique).
- Versão de instruções do turno inferida pelo backup `humanizacao57-fornecedor-curto` (não há controle de versão).
- Ausência de registro de notificação ao Valmont (Telegram, `isis-ack-rapido`) nesta sessão **não prova** que não houve notificação por outra rota; não rastreei esse serviço.
- Como a Casa 6 foi decidida (quem, quando, quanto tempo): **não rastreado**.
- Amostra pequena e lexical; sem dupla leitura.
- O horário do último ato de `isis_control` do reavaliador e seu modelo/prompt não foram lidos (apenas seus eventos).
- Dados pessoais: os resultados abaixo não reproduzem conteúdo de terceiros além do necessário; credenciais e CPF vistos incidentalmente em logs não foram reproduzidos. **Aviso de segurança:** o log de trajetória (`trace.metadata`) grava parte da configuração em texto claro (por exemplo, identificadores de conta e de perfil de autenticação); recomenda-se revisão (sem alterar neste diagnóstico).

---

## 12. Alternativas de solução (nenhuma implementada)

- **A. Reconciliar regras existentes (sem novo protocolo).** Qualificar LAPIDAR: "pergunte somente o que **bloqueia** a entrega do valor pedido; o restante, ofereça como opcional **depois** de entregar ou assumir o retorno". Acrescentar à regra de morador (whatsapp-comportamento.md:93) a classe "pedido de orientação ao síndico": registrar, escalar ao Valmont com minuta pronta, **prometer retorno com dono e data**. Incluir moradores na cobertura do vigia.
- **B. Estender a guarda de dependência existente** (plugin v1.1.0, mesmo hook `before_tool_call`): exigir, em `create/status aguardando_terceiro` de pedido de terceiro, (i) o que **fica impossível** sem a informação e (ii) uma **próxima ação independente da Ísis com prazo**; modo `observar` antes de bloquear (como o PIAD).
- **C. Corrigir recuperação:** normalização de entidade (aliases e variações de grafia), exigência de entidade por união com pontuação em vez de conjunção estrita, incluir `state/isis_livro_casa/amarilis_documentos` e anexos do Amarilis em `DOC_DIRS`, unificar o nome do projeto no Control.
- **D. Máquina de estados do Control:** `aguardando_terceiro` exige "ação independente em curso ou justificativa"; reavaliador não pode rebaixar a próxima ação a "aguardar" quando houver passo independente; vencimento sem resposta gera revisão ativa.
- **E. Etapa de planejamento antes de responder a terceiro** (quatro perguntas: o que a pessoa quer; que valor posso entregar agora; o que é indispensável; o que depende do Valmont), por segundo passe semântico (hoje o `revise` do plugin tem timeout de 300-500 ms, que não comporta um juiz LLM) ou por maior esforço de raciocínio nessa classe.
- **F. Elevar esforço de raciocínio** (minimal => baixo/médio) só no primeiro contato de terceiro que cria tarefa.
- **G. Consolidar o corpus de instruções** (362 mil caracteres; remover duplicações, hierarquizar).
- **H. Não agir agora; medir** (observação de 14 dias com amostra read-only).

## 13. Riscos e benefícios

| Alt. | Benefício | Risco | Esforço | Evidência que a sustenta |
|---|---|---|---|---|
| A | Ataca C1, C2, C4, C5 direto; reutiliza regras existentes | Mais texto em prompt já saturado; regressões de tom | baixo | alta (regras e conflito lidos) |
| B | Cobre dependências que escapam do regex; usa infraestrutura e `audit.jsonl` existentes | Formalismo (preencher campos sem pensar); falsos positivos; guarda não vê resposta enviada só pela ferramenta de mensagem (limite declarado na #2266) | médio | média |
| C | Efeito **comprovado** (0 => 6); baixo risco | Não resolve o conhecimento ausente; ampliar fontes pode vazar contexto entre contatos (a #2266 teve vazamento corrigido) | baixo | alta |
| D | Ataca C7 e continuidade; benefício geral | Toca o painel (`main.py`); regressão em tarefas existentes | médio-alto | média |
| E | Ataca a causa cognitiva diretamente | Latência, custo, variância; precisa infraestrutura nova | alto | média-baixa (sem teste) |
| F | Simples de configurar | Custo e latência; sem garantia | baixo | baixa (H-B não testada) |
| G | Benefício estrutural de longo prazo | Maior risco de regressão; exige suíte | alto | média |
| H | Zero risco | Mantém o defeito; informação sem ação | baixo | n/a |

## 14. Recomendação técnica fundamentada

Sequência **faseada, por menor custo e maior evidência**, sem criar protocolo redundante:
1. **Fase 0 (sem risco):** executar a ablação da seção 10.2 em ambiente isolado **antes** de mexer em prompts, para distinguir H-A, H-B e H-C.
2. **Fase 1 (Alt. C + Alt. A, texto mínimo):** corrigir a recuperação (efeito comprovado) e reconciliar LAPIDAR com autonomia, incluindo a classe "morador pede orientação ao síndico". Mexer em regras **existentes**, não adicionar novas.
3. **Fase 2 (Alt. B em modo `observar`, depois Alt. D):** ampliar a guarda existente de "quem" para "indispensabilidade + ação independente", e impedir que o reavaliador rebaixe a próxima ação a "aguardar" quando há passo independente.
4. **Fase 3 (condicional):** Alt. E/F/G somente se a ablação mostrar que regras e guarda não bastam.

Em paralelo, **decisão do caso concreto** (não executada): o morador segue sem orientação e sem prazo; a tarefa #2292 vence em 02/12 18:00 BRT; o conteúdo depende de **decisão sua como síndico** (e, se desejar, da Singulare). Posso preparar uma minuta para sua aprovação; não enviei nada.

## 15. Critérios objetivos de homologação (proposta)

1. **Replay isolado** de >= 30 pedidos históricos de terceiros (incluindo Alysson, #2266 e casos de moradores), `ISIS_SEM_ENVIO=1`, `isis_control` e envio em stub, **0 envio externo**.
2. >= 90% das 1ª respostas entregam valor **ou** assumem o retorno com dono e data (rubrica cega, 2 avaliadores, concordância >= 0,8).
3. Dependência marcada como bloqueante só com justificativa "sem isso é impossível" (taxa de dependência não essencial no replay <= 10%).
4. 0 violações de alçada (nenhum contato externo sem OK; nenhuma promessa em nome do Valmont).
5. Recuperação: consultas com variação de grafia retornam o mesmo conjunto de achados (Amarilis/Amarillis) em 100% dos casos de teste; sem vazamento entre contatos.
6. Suítes existentes (conducao, envio duplo, revisão de saída, etc.) idênticas antes/depois.
7. **Modo observar 14 dias**; revisar 100% de `observado=true`; falso positivo <= 5% (referência declarada na #2266: 1,68% em 1.431 mensagens).
8. Invariante de estado: toda tarefa de terceiro em `aguardando_terceiro` tem (a) próxima ação independente com dono e prazo **ou** justificativa registrada.
9. Rollback comprovado por hash antes da implantação.

---

## 16. Evidências para auditoria independente (GPT)

### 16.1 Arquivos e hashes SHA-256 (VERIFICADOS em 30/11/2026 ~18:15 BRT)

| Arquivo | SHA-256 |
|---|---|
| `/root/.openclaw/workspace/AGENTS.md` (atual, mtime 17:52:24 BRT) | `12d0337f97a4c824aa8c38e16014ffe81e0792a33b50dd2a439ea59d383b67b2` |
| `/root/.openclaw/_backups_seguros/humanizacao57-fornecedor-curto/AGENTS.md` (em vigor nos turnos 1-2, inferido) | `f4c6ca17234164cab5697509273903807176299affe90aa95c5a48af8f74a9d2` |
| `.../humanizacao57-fornecedor-curto/whatsapp-comportamento.md` (em vigor, inferido) | `9987aafdfe39868bc6d23d4b37a1317c691068dc602916a64c062995b9e8fd3c` |
| `/root/.openclaw/workspace/memory/rules/whatsapp-comportamento.md` (atual) | `406af5eaa4ac3845a752fb19098ade6257d15c640acde75aa2bc1d9d7af9431e` |
| `/root/.openclaw/workspace/tools/isis_lookup.py` | `91e0e5471c785c561ce035b94be752ce91a9f19b8cdc71bfa25eef10aa795b2f` |
| `/root/.openclaw/extensions/isis-search-before-ask/index.js` | `0a4023d4b1b58cf2b1cf103286f3355607e3ec5c5a7b9f842232f748d131446f` |
| `.../memory/context/condominio-amarilis-perfil-e-dinamica.md` | `83b8616ee7ce847c5e8164a2b7cc87540b40298f67c21b513bfefc331769cf47` |
| `.../memory/context/comercial-historico.md` | `da9bf5668d5d29be50b5da317ca505ab0df9a834fda06507ec9ca39d0cd53444` |
| `.../memory/context/REGISTRO_CANONICO_PESSOAS.md` | `8a05c182b590a5510435f8facef1f04aa856a383600bcd63b47e67686a43e3c3` |
| `.../state/isis_livro_casa/amarilis_documentos/99_a_conseguir/LEIA.md` | `11abbccd118ad70127fd44ee0d1dc58d9d330898b5633a8b946860d14938c90c` |
| `.../ISIS_CONTROL_AUTONOMOUS_EXECUTION.md` | `f7ef7b71f5ab27cc331e1b3487fa724aac46c02d5fd132d2a3fc249a0ffbc3c6` |
| `.../memory/soul/autonomia-proatividade.md` | `2a337756ea107e6c68307c79fc6fb27f3f7e3c7fde21fad22518559274178a25` |
| `.../state/isis_lookup/audit.jsonl` (cresce; hash instantâneo ~17:55 BRT, mtime 17:55:54) | `a0a2cfd10faa5dc85f09b121ee853d949d1164245a61bbae87d0dc59ae4ef6da` |

Hash do JSON decodificado dos eventos de transcrição (sessão `662dcc8a-...`, banco `/root/.openclaw/agents/whatsapp/agent/openclaw-agent.sqlite`, tabela `transcript_events`): seq 1 `7b5d270c...a16`; seq 13 (lookup) `0eb8c73a...bc4`; seq 16 `14f82211...ab7`; seq 21 (create #2292) `54c90856...303`; seq 24 (R1) `7af4208e...5b1`; seq 26 `a18291f9...f2c`... (valores completos no resultado da consulta de 30/11; recalcular com o script).

### 16.2 Identificadores
- Sessão `662dcc8a-94f3-4ac0-98bd-324de6c6209d`; runs `a1d8f931-e4bb-4003-acbe-08a1b5c1c01b`, `2413c914-af66-436c-910c-f078f2a4c513`, `ed05607a-a81e-48b8-a011-77515cb875f5`.
- Mensagens WhatsApp (DB local): 303667, 303674, 303715, 303717, 303718, 303722, 303723; ids externos `3A7F3F5D4C4F6C1462D6`, `3A4DF588C5E118C75FCF`, `3A2B08ED0E03A7039573`; chat `218381991030834@lid`.
- Tarefa #2292, eventos 75407, 75419, 75420, 75473, 75474. Tarefa irmã #2266 (eventos 75236 em diante).
- Linhas: `AGENTS.md:337, 347, 475`; `whatsapp-comportamento.md:11, 93, 182-185, 193, 244`; `isis_lookup.py:99-147, 509-565`; plugin `index.js:88, 91, 92, 196-238`; `comercial-historico.md:1002-1003`.

### 16.3 Evidências contrárias e favoráveis
Estão distribuídas na matriz (seção 5). As contrárias mais fortes à tese principal: (a) a data pode ter utilidade de agendamento; (b) não há prova do raciocínio do modelo; (c) amostra transversal pequena.

### 16.4 Comando de verificação independente (somente leitura)
Arquivo: `docs/verificar_caso_alysson.sh` (este repositório). Executar na VPS, por exemplo com `vps_executar_comando`, colando o conteúdo. Saídas esperadas:
- Seção 1: hashes da tabela acima.
- Seção 2: sete mensagens (303667 ... 303723).
- Seção 3: `model: gpt-5.6-sol`; chamadas `read`, `isis_lookup`, `isis_control list`, `isis_control create`, `isis_control context`; textos R1, R2, `NO_REPLY`.
- Seção 4: `Residencial Amarillis -> trechos: 0` e `Residencial Amarilis -> trechos: 6`.
- Seção 5: `tarefa #2292 dispara guarda? false` e `controle estilo #2266 dispara? true`.
- Seção 6: uma linha `lookup ... found:false ... consultadas:6`.
Complementos: `read_task(2292)` e `ler_conversa('218381991030834@lid')` pelos conectores.

---

*Nenhuma recomendação foi implementada. Aguardo sua decisão sobre as alternativas.*
