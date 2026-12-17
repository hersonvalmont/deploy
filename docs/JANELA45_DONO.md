# Janela de 45 min do dono (17/12/2026)

## Caso
Jéssica GoDrive, 17/12/2026. Valmont mandou áudios às 14:48 e 14:49. A Ísis respondeu à Jéssica às 14:57 sem ser chamada. Às 14:58 o Valmont escreveu "Pode deixar eu conduzir Isis".

## Causa (log `decisions.jsonl` e banco do coletor)
1. A delegação automática pela agenda estava ligada (11:15 às 18:00).
2. Com a delegação ligada, a trava DONO5 segurava a Ísis só 5 min depois da última fala do Valmont. Eram 8 min.
3. "Pode deixar eu conduzir Isis" não era reconhecido como pausa. Por conter "Isis", era lido como chamada à Ísis.

## Regra nova (definida pelo Valmont)
- Uma fala do Valmont numa conversa privada (texto, áudio ou mídia) abre uma janela de 45 min em que a Ísis só ouve.
- A janela não se renova: falas dele dentro dela não estendem o prazo. Uma fala depois do fim abre outra janela.
- Exceções mantidas: a pessoa chama "Ísis" pelo nome, ou o Valmont chama a Ísis dentro da janela.
- Grupos ficam de fora.

## Arquivos na VPS
| Arquivo | Mudança |
|---|---|
| `extensions/isis-whatsapp-policy-pipeline-v1/duplicados.mjs` | `janelaDono` e `donoConduzindoJanela` (novas) |
| `extensions/isis-whatsapp-policy-pipeline-v1/index.js` | E4 (before_dispatch) e DONO5 (reply_payload_sending) usam a janela de 45 min |
| `extensions/isis-whatsapp-policy-pipeline-v1/comandos-conducao.mjs` | "deixa eu conduzir/resolver/tratar/cuidar" e "eu conduzo" viram pausa |
| `workspace/tools/isis_ack_rapido.py` | `JANELA_DONO_MIN` de 30 para 45 |
| `workspace/tools/test_dono_janela45.mjs` | teste novo (15 casos) |
| `workspace/tools/test_dono_5min_fiacao.mjs` | atualizado para os nomes novos |

## Verificação
- `node tools/test_dono_janela45.mjs`: 15 OK.
- Replay do caso real às 14:57:50: regra nova = silêncio, regra antiga = liberado.
- Regressões: `test_dono_5min`, `test_dono_conduzindo`, `test_dono_5min_fiacao`, `test_conversa_2049`, `test-pausa-pergunta-nominal`, `test_conducao_isolamento_20261127`, `test_conducao_baloes_20261127` (py) OK.
- Falhas pré-existentes, iguais antes e depois da mudança: `test_whatsapp_dono_respondeu.mjs` (banco ausente), `test_conducao_baloes_20261127.mjs` e `test_isis_conducao` (trava R1 de destinatário, em `isis_destinatario_guard.py`, não tocado).
- Gateway reiniciado às 15:07; plugin carregado às 15:08:07; WhatsApp conectado às 15:08:13. `isis-ack-rapido` reiniciado às 15:06.

## Rollback
`/root/.openclaw/_backups_seguros/janela45-20261217/ROLLBACK.sh`, depois reiniciar o gateway e `isis-ack-rapido`.

## Limites
- Os registros no Ísis Control a partir das promessas do Valmont durante a janela ainda não existem: o agente não roda enquanto a Ísis está calada.
- Outros caminhos de envio (delegações do Ísis Control por `isis_enviar_whatsapp.py`, serviços de follow-up) não foram alterados.

# Fase 2: promessas do Valmont em áudio (17/12/2026)

## Decisões do Valmont
1. Ela anota e atualiza sozinha quando houver tarefa clara e prazo claro.
2. Promessa vaga ou sem prazo entra no Ísis Control sem prazo.
3. Promessa vencida aparece no fechamento diário (Telegram, 21h).

## Revisão independente (dois revisores)
- Já existiam três leitores de promessas (`isis-whatsapp-promises-v6`, `isis-whatsapp-promise-failsafe`, `isis-promises`), todos só de texto digitado. Nos últimos 14 dias o v6 não criou nenhuma tarefa, porque os áudios têm `content` vazio.
- Um leitor novo para texto criaria tarefa em dobro. Por isso a fase 2 cobre só áudio.
- Risco latente no v6, que não foi alterado: ele cria tarefa com `owner=isis` e próxima ação "Cumprir: ...". Também já confundiu fala da Ísis com promessa do Valmont (#1875, #1975, #1978, #1980).

## Implementação (`tools/isis_promessa_dono.py`, timer `isis-promessa-dono`, a cada 5 min)
- Lê as falas do Valmont em conversas privadas das últimas 6 h, a partir de `transcript`. Junta áudios seguidos de até 3 min e espera a transcrição.
- Ficam de fora: falas da Ísis (prefixo ou id `3EB0`), grupos e a conversa do Valmont com a Ísis.
- Primeiro passa por um filtro de palavras. Depois o modelo `haiku` devolve uma resposta em JSON, validada assim:
  - o trecho tem de estar literalmente na fala;
  - a tarefa tem de estar entre as candidatas;
  - o prazo tem de cair entre 1 h antes e 31 dias depois da fala.
- O que ele faz:
  - tarefa única: anota e só preenche o prazo se a tarefa estiver sem prazo, relendo a tarefa antes de gravar;
  - nenhuma tarefa: cria uma com responsável Valmont, `source=valmont-promessa-audio` e `external_id=valmont-promessa:<mid>`;
  - mais de uma tarefa possível: não grava nada e põe em "conferir";
  - promessa repetida depois do prazo vencido: anota como reincidência.
- Nunca fala com terceiros nem chama o agente.
- Modo em `state/isis_promessa_dono/modo` (observar, ativo ou off). Ligado em `observar` por 3 dias.
- `isis_fechamento_dia.py` ganhou a função `promessas_suas`, com estas seções: vencidas, sem prazo, para conferir e, em modo teste, o que a Ísis teria feito.

## Verificação
- `tools/test_isis_promessa_dono.py`: 17 OK.
- Rodada real em modo observar: o áudio da Jéssica ("eu já escuto aí e te retorno") foi ligado à #2773 com prazo 17/12 18:00. A promessa à Karina foi para "conferir", porque havia mais de uma tarefa possível. Nenhuma escrita no painel.

## Rollback
`systemctl disable --now isis-promessa-dono.timer` e restaurar `isis_fechamento_dia.py` de `/root/.openclaw/_backups_seguros/janela45-20261217/`.

# Fase 3: leitores antigos com a Ísis como responsável (17/12/2026)
- `tools/isis_whatsapp_promises_v6.py`: `owner` passou de `isis` para `Valmont`, e a próxima ação de "Cumprir: <texto>" para "Valmont: <texto>". A explicação em `waiting_reason` diz que só ele cumpre.
- `tools/isis_promises_writer.py` (hook `isis-promises`, mensagens do Valmont): `owner` passou de `isis` para `Valmont`, e a próxima ação ganhou o prefixo "Valmont: ".
- `tools/isis_whatsapp_promise_failsafe.py` não foi alterado: ele só capta promessas da própria Ísis (`is_isis`), então `owner=isis` está correto.
- Verificação: rodada real do v6 sem erro (0 criadas). Simulação do writer com o painel falso mostrou POST com `owner=Valmont` e `next_action="Valmont: ..."`, sem envio real.
- Backup dos dois arquivos em `/root/.openclaw/_backups_seguros/janela45-20261217/`.
- 12 tarefas abertas antigas do `isis-promises` continuam com `owner=isis`, aguardando decisão do Valmont.

# Fase 4: autoria no leitor isis-promises (17/12/2026)
- Causa: no grupo, o hook `isis-promises` recebe a fala do Valmont junto com as falas anteriores de outras pessoas, por exemplo "[Maíra]: Vou conferir agora os CNPJ e CPF\n[Valmont BL]: Certo". O classificador atribuía ao Valmont a promessa da Maíra (#2608, #2637) e a do Ivanildo (#2673).
- Correção em `tools/isis_promises_classifier.py`: a função `so_do_dono()` manda para o modelo só as linhas do próprio Valmont. Rótulos aceitos: "[Valmont BL]: ..." e "[WhatsApp ...] Valmont BL (+55...): ...". Uma linha sem rótulo continua com quem falou antes. Se sobra menos de 6 caracteres, o resultado é `is_commitment=false` com o motivo `autor_nao_e_valmont`, sem chamar o modelo.
- Verificação: replay dos 23 compromissos do log. As promessas do Valmont ficaram intactas; os casos da Maíra e do Ivanildo ficaram reduzidos às falas dele. Com o modelo real, 5 de 5 corretos (os 3 casos errados deram `false`; "Vou retornar" e "amanhã eu te mando isso" deram `true`).
- Sem reinício: o hook chama o Python a cada mensagem. Backup em `/root/.openclaw/_backups_seguros/janela45-20261217/isis_promises_classifier.py`.
- As 12 tarefas abertas antigas do `isis-promises` foram concluídas por decisão do Valmont. O estado anterior está em `status_12_tarefas_antes.txt`.

# Fase 5: promessa atualiza a tarefa vigente (17/12/2026)
Pedido do Valmont: se a Ísis apresenta na revisão "tem que entrar em contato com o contador" e ele responde "amanhã eu ligo para ele", a tarefa existente é atualizada; não nasce outra.
- Novo `tools/isis_promessa_tarefa_vigente.py`, chamado por `isis_promises_writer.py` antes de criar. As candidatas são só tarefas abertas, vindas de:
  - número `#id` citado pelo Valmont;
  - `#id` nas falas da Ísis na conversa com ele nos últimos 60 min (WhatsApp);
  - foco ativo do painel, se mexido há menos de 2 h;
  - até 8 tarefas por palavras em comum.

  O modelo `haiku` escolhe uma, nenhuma ou "ambigua". A resposta é validada contra a lista.
- O que acontece:
  - uma tarefa: contexto e prazo. O prazo entra se a tarefa está sem prazo ou se o prazo dela venceu; prazo futuro não muda e vira anotação;
  - nenhuma: cria como antes;
  - ambígua: não cria e vai para "Promessas para conferir" no fechamento das 21h.
- Se a checagem falhar, segue criando como antes.
- `isis_promessa_dono.py` (áudio) recebeu a mesma regra de prazo vencido.
- Testes: `test_isis_promessa_tarefa_vigente.py` 8 OK, `test_isis_promessa_dono.py` 18 OK.
- Simulação com tarefas reais e modelo real, painel falso:
  - "amanhã eu ligo para o contador" sem contexto: criou, porque a única tarefa do contador é outra ação;
  - a mesma frase depois da Ísis citar a #2282: atualizou a #2282;
  - "amanhã eu compro a ração do Bartô": atualizou a #2182 (Cobasi, ração dos gatos);
  - Jéssica: atualizou a #2773.
