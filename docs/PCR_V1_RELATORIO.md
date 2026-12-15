# PCR V1.0 | Relatório de laboratório (GO/NO-GO)
**Data:** 15/12/2026 · **Titular:** Valmont · **Executor:** Claude Code · **Base:** especificação "PCR V1.0 | Auditoria e arquitetura para homologação" (15/12/2026)
**Pacote:** `pcr/` (baseline, lab, patches, tests, evidencias, diff e manifesto) · **Destino:** auditoria independente (GPT) e decisão expressa do Valmont.

## 1. Veredito
- **GO de laboratório, delimitado:** os 11 critérios de aceite que dá para testar em laboratório passaram com fixtures sintéticas, adaptadores falsos, stores temporários e zero efeito externo (seção 6).
- **NO-GO para produção nesta autorização.** Nada foi instalado. Faltam: (a) auditoria independente; (b) decisão do Valmont sobre os 3 pontos da seção 8; (c) piloto real, porque não há evidência de como o modelo redige com a orientação nova.
- O menor delta resolve a lacuna medida (pedido explícito não reconhecido ou respondido com nova oferta de intermediação e promessa de retorno), sem criar motor, timer, envio, tarefa, memória ou radar novos.

## 2. Isolamento (evidências)
| Item | Evidência |
|---|---|
| Produção não alterada | Hashes de `indisponivel.mjs`, `atendimento-unificado.mjs`, `index.js`, `isis_fechamento_dia.py` e `atendimento-unificado.md` iguais antes e depois do trabalho; `pcr-registro.mjs`, `isis_pcr_retornos.py` e `state/isis_indisponivel/pcr.json` inexistentes na VPS; `state/isis_autoria/modo` = observar |
| Acesso à VPS | Apenas leitura: `sha256sum`, `cat`/`sed`/`grep`, `sqlite3 -readonly` (contagens agregadas, sem conteúdo de mensagens), `read_task 2384` |
| Resíduo | `/dev/shm/pcr_lab_b64.txt` (153 KB, base64 de código do plugin, criado na transferência; fora de produção). Não removido: remoção exige OK do Valmont |
| Laboratório | Cópias exatas trazidas por base64 e conferidas por hash (`pcr/baseline/`). Testes rodam neste repositório, fora da VPS |
| Rede e processos | A suíte JS bloqueia `net`, `tls`, `http(s)`, `fetch` e `child_process`, e reprova qualquer escrita fora da pasta temporária: **0 violações**. A suíte Python bloqueia `socket` e confere que `isis_gateway_hook` e `isis_fechamento_dia_envio` nunca são importados |
| Não tocados | Tarefa #2384 e qualquer tarefa, memória governada, política `atendimento-unificado.md`, R1/R2/R5, PIAD, scheduler/timers, gateways, conectores, permissões, serviços. Nenhum WhatsApp, Telegram, áudio ou notificação |

## 3. Baseline revalidado
Os 9 SHA-256 do documento conferem com a produção atual (o hash da triagem no documento estava truncado; prefixo e sufixo batem com `d2dc34605c7cf651ee7327940807a827950629ad1bb7ff5dc5593c583558416d`). Trecho de integração `index.js` linhas 1647-1699: `8276636a85607cb12749bea5b70323252fedebc1e80238b1e29f242ce3f0da62`.
Protocolos: PAEI aparece como V1.0 em `isis-prontidao-operacional.md`; **PAEI V2, PECE V1, PECA V1.1 e PIRC V1 não foram encontrados como regra vigente** em `memory/rules` nem em `AGENTS.md` (só citações em laboratórios da #2384). PECR (#2384): status "demandada", R6 com NO-GO registrado; o PCR não ativa nada da #2384.

## 4. Testes de referência (função pura), antes e depois
| Mensagem | Produção hoje | Lab PCR |
|---|---|---|
| "Bom dia!" | orientação genérica + oferta de intermediação + "ele te responde" | **igual** (modelo aprovado preservado; ver seção 8.1) |
| "Preciso falar com o Valmont" | oferta de intermediação + promessa de resposta | `explicito`: sem oferta, sem promessa |
| "Preciso falar pessoalmente com o Valmont" | detector false | `explicito` |
| "Ísis, pede para o Valmont me ligar" | detector false | `explicito` |
| "Não quero falar com IA, só com o Valmont" | detector false | `recusa` |
| "Bom dia, meu amigo! O pedido chegou." | detector false | **igual** (operacional) |
Arquivos: `pcr/evidencias/01_referencia_6_testes_baseline.txt` e `01b_referencia_6_testes_lab.txt`.

## 5. Delta proposto (o menor necessário)
| Arquivo | Mudança | Por quê |
|---|---|---|
| `indisponivel.mjs` (substituído) | `classificarContato()` classifica o TURNO em explicito, recusa, negado, relato ou nenhum (ignora citação e texto entre aspas; texto acima de 600 caracteres = nenhum). `querFalarComEle` passa a reconhecer explícito/recusa. `decidir()` dá prioridade ao bloco `<contato-pessoal-solicitado>` antes do convite genérico, fora da janela de 6 h do cumprimento. O bloco proíbe nova oferta de intermediação, interrogatório, justificativa, insistência e promessa de retorno/ligação/prazo/ciência; só permite "deixei registrado" se `registro.ok === true` | Lacuna medida nos testes de referência |
| `index.js` (3 âncoras, via aplicador) | Import; a retomada de cobrança não dispara quando o turno é pedido explícito; antes de `decidir`, registro idempotente quando a delegação está ativa, a mensagem não é do Valmont e ele não falou na conversa nos últimos 5 min (`donoPresente`, já existente) | Ponto canônico já existente (`blocoIndisponivel`) |
| `pcr-registro.mjs` (novo) | Registro privado em `state/isis_indisponivel/pcr.json` (pasta que já existe). Deduplicação por conversa + aliases (telefone/LID) + ID da mensagem; episódio de 24 h; recusa prevalece; evento mais recente prevalece; trava por arquivo e escrita atômica; arquivo ilegível nunca é sobrescrito; guarda o mínimo (sem texto da mensagem) | Não havia registro sem tarefa; o documento veda criar tarefa por cortesia |
| `isis_pcr_retornos.py` (novo) + `isis_fechamento_dia.py` (+5 linhas) | Seção condicional "Retornos pessoais" no fechamento das 21h que já existe. Só leitura. Reavalia antes de mostrar: resolvido somente com saída do celular do Valmont (id não-3EB0, sem prefixo da Ísis, texto ou áudio) na mesma conversa direta e depois do pedido. Mensagem da Ísis, condução, figurinha, outra conversa, grupo, "lido" e ligação não fecham. Janela de 72 h; máximo 5 itens; falha de fonte = sem seção | Reaproveita envio, timer e custo zero do fechamento |
**Não muda:** `atendimento-unificado.mjs` (achado da seção 7.1), a política `.md`, triagem, radar de relações, proatividade relacional, atenção/Pushover, R1, PIAD, timers.

## 6. Critérios de aceite
| # | Resultado | Onde |
|---|---|---|
| 1 | Aprovado: "Bom dia!", "Oi, tudo bem?" e mais 3 cumprimentos sem PCR, com saída idêntica ao baseline (função e integração) | A1, A8 |
| 2 | Aprovado: os 4 do documento mais 9 variações; sem nova oferta e sem promessa; "registrado" só com registro real | A2 |
| 3 | Aprovado: "O pedido chegou", negação, relato, citação, "Ísis, preciso falar com você", "me retorna o orçamento" | A3 |
| 4 | Aprovado: misto trata só a parte da alçada sem condicionar; recusa suspende a intermediação no assunto; nada cancela tarefa; pedido explícito após desculpa não vira retomada de cobrança (lacuna real reproduzida no baseline) | A4 |
| 5 | Aprovado: 10 sinais de fricção sem PCR; nenhum campo de perfil, escore ou sentimento | A5 |
| 6 | Aprovado: resolução só com prova de autoria, identidade e conversa; Ísis, condução, figurinha, outra conversa e grupo não fecham; ligação fica não verificável | F04-F11 |
| 7 | Aprovado: reprocessamento, aliases, evento antigo, novo episódio após 24 h, 8 threads concorrentes (1 episódio, nenhuma mensagem confirmada perdida, sem .tmp/.lock), falha de fonte | A7, F12, F16 |
| 8 | Aprovado: delegação inativa/expirada, DM desligado, grupo fora, número do Valmont, mensagem do Valmont, Valmont conduzindo; pessoas e remetentes de grupo não se misturam | A8 |
| 9 | Aprovado no que é testável: o diff não toca R1/R2/R5, PIAD, alçadas, horários, timers nem rotas; nada gera áudio nem envio. Comportamento do modelo sob R1 real: pendente de piloto | diff |
| 10 | Aprovado: sem eventos, saída idêntica ao baseline; seção curta; executor de envio não importado | F01-F17 |
| 11 | Aprovado: zero envios, zero jobs R1, zero mudanças de produção; manifesto, diff, aplicador e rollback testados em árvore sintética | seção 9 |
Totais: suíte JS **100/100**, fechamento **17/17**, aplicador **5/5**, suíte original `indisponivel_teste.mjs` contra o lab **0 falhas**. Reproduzir: `pcr/tests/rodar_tudo.sh`.

## 7. Achados durante o laboratório
1. **Dependência oculta:** `isis-whatsapp-output-guard/test-r11.mjs` copia `atendimento-unificado.mjs` sozinho para uma pasta temporária, e outros dois plugins importam esse módulo. Mexer nele quebraria essa regressão. A proteção da retomada foi para o `index.js` e o módulo ficou byte a byte igual ao de produção.
2. Lacuna adicional real: "Desculpe a demora, preciso falar pessoalmente com o Valmont" virava **retomada da cobrança** anterior. Corrigido no lab.
3. Defeitos meus pegos pelos testes e corrigidos: "Só falo com o Valmont" não era reconhecido; caminhos padrão do leitor Python eram fixados na definição da função.

## 8. Decisões do Valmont antes de qualquer produção
1. **Conflito com regra e modelo aprovados:** a regra 9 da política e o modelo de 23/11 ("me conta que eu deixo registrado e ele te responde") prometem retorno. O PCR remove a promessa só no pedido explícito/recusa; o cumprimento continua com o modelo aprovado (o teste antigo exige o texto literal). Confirmar se é isso ou se o cumprimento também deve perder a promessa.
2. **Complemento da política (proposto, não aplicado):** "42. PCR V1.0 - pedido explícito de contato pessoal (15/12/2026): diante de pedido inequívoco de falar com o Valmont ou recusa da intermediação, não ofereça intermediação de novo, não interrogue, não justifique quem é a Ísis e não prometa retorno, ligação ou prazo; diga que registrou só com registro confirmado. Classifique o turno, nunca a pessoa. Complementa a regra 9 e o PECR; R1 continua autoridade única de estilo; não cria permissão de contato, envio ou monitoramento." Sem ele, a conduta vale só pelo bloco do plugin.
3. **Urgência:** pedido explícito importante hoje só aparece no fechamento das 21h. Escalar pela Central de Atenção (Pushover) seria um emissor novo; não foi ligado. Decidir se fica assim no piloto.

## 9. Instalação (NÃO executada) e rollback
1. Revalidar hashes (o aplicador aborta sozinho se algo mudou, sem gravar nada).
2. `python3 pcr/patches/aplicar_pcr_v1.py --pacote pcr/lab` (simulação) e depois `--aplicar`: faz backup em `/root/.openclaw/_backups_seguros/pcr-v1-<data>/` com `MANIFESTO.json`.
3. Recarregar o gateway respeitando a trava de 1 reinício por hora; o fechamento vale na próxima execução das 21h.
4. **Rollback:** `aplicar_pcr_v1.py --reverter <pasta do backup> --aplicar` restaura os 3 originais e move os 2 arquivos novos para o backup (nada é apagado). Testado em árvore sintética: hashes voltam exatamente aos originais.

## 10. Limitações
- O teste de integração executa o **trecho real** do `index.js` (linhas 1647-1699, conferido por hash) com adaptadores falsos; o `index.js` inteiro (3.853 linhas) não foi carregado nem recarregado. Não há teste ponta a ponta com gateway, modelo ou WhatsApp.
- O replay da Bruna em `test-atendimento-unificado.mjs` lê o banco de produção e não foi rodado no lab; as asserções puras dele estão na suíte (REG), e o módulo dele não mudou.
- Fora da delegação ativa o PCR não age: é o único ponto de decisão existente. Pedido explícito sem delegação segue a rotina atual.
- "Você" na conversa direta continua significando o Valmont, como hoje, salvo frase dirigida à Ísis. Autocancelamento na mesma mensagem ("preciso falar com ele? não, deixa") ainda conta como explícito.
- Ligação telefônica e conversa fora do WhatsApp não são verificáveis: o item expira em 72 h sem ser dado como resolvido. Não há comando de "dispensar" ligado (só a função testada).
- Não foram medidos satisfação, eficácia relacional nem tempo real do titular.

## 11. Métricas do piloto (sem placar psicológico)
Pelos logs `PCR1`/`IND1` e pelo `pcr.json`: pedidos explícitos reconhecidos; falsos positivos (revisão manual amostral); duplicações (deve ser 0); itens resolvidos antes de aparecer; retornos pessoais verificados; respostas da Ísis com promessa indevida (amostra); interrupções de tarefa; pedidos que expiraram sem retorno; número de linhas por fechamento.

## 12. Arquivos
`pcr/MANIFESTO_SHA256.txt` · `pcr/PCR_V1_DIFF.patch` · `pcr/patches/aplicar_pcr_v1.py` · `pcr/tests/` · `pcr/evidencias/`
