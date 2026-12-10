# Homologacao complementar (tarefa 2534): exclusividade por conversa e politica de pilotos externos consentidos

Base: 41ba9dc (revalidada pelo GPT, 24/24). Pacote homologado `src/isis_exec_flow` intacto (diff vazio contra 58e5a27 e 41ba9dc).
Escopo desta rodada: staging. Nada implantado, nenhuma mensagem enviada, nenhum servico reiniciado, nenhum gasto, nenhuma flag de producao tocada.

## 1. Exclusividade de processamento por conversa

Achado de origem (piloto de 10/12, tarefa #2533): a conversa do Valmont consigo mesmo recebeu uma segunda resposta da Isis que nao era do piloto. Causa: o gateway tem `selfChatMode=true` e responde sempre ali. A exclusividade so existia para o intake worker.

Implementado em `src/isis_exec_flow_pilot/exclusivity.py`:

| Peca | Funcao |
|---|---|
| `ConversationExclusivity` | registro SQLite de concessoes por conversa (todos os aliases de JID, tudo ou nada), fencing monotonico, expiracao automatica (ttl maximo 1 h), auditoria de concessao, renovacao, recusa, expiracao e liberacao; consulta somente leitura para qualquer processador |
| `IntakeSuppressor` | contem o intake worker pelo mecanismo que ele ja tem (`processed_until` no futuro): so aumenta, copia de seguranca antes da escrita, escrita atomica, expira sozinho |
| `assess` | veredito por processador: so ha exclusividade GARANTIDA se todos estiverem contidos (estado, allowlist do gateway, atestacao com evidencia, ou natureza do processador) |
| `PilotAdmission` | porta adicional do piloto: concessao ativa em todos os aliases e nenhum processador sem contencao; vale em `tick` e no ponto de travas do envio |
| CLI `isolar` / `liberar` | concede e contem (ttl = resto da janela, max 1 h) e devolve; `rollback` tambem libera |

Falha fechada: sem configuracao, sem concessao, concessao de outro dono, concessao vencida, intake nao contido, configuracao do gateway ilegivel (pior caso) ou atestado sem evidencia = o piloto nao abre e nao envia.

Veredito real, hoje (inventario read-only da VPS): a exclusividade NAO e garantivel na conversa do titular (gateway `selfChatMode`) nem para terceiros (gateway com `dmPolicy` aberto, `ack_rapido`, `dm_complement` e `delegation` sem consulta ao registro). O piloto, com este codigo, recusaria abrir. Para tornar garantivel sao necessarias mudancas em producao que NAO foram feitas e exigem autorizacao: (a) gancho de envio do gateway consultando `may_process` (ja existe um gancho `reply_payload_sending_hook` que cancela respostas), (b) `ack_rapido`, `dm_complement` e `delegation` consultando o registro. Ate la, o atestado de cada um fica ausente e o piloto fica fechado.

## 2. Politica formal de pilotos externos consentidos (proposta)

Implementada como verificacao, nunca como bypass (`consent.py`). O bloqueio vigente de mensagens de teste a terceiros continua na rota oficial e e testado (E18): a previa recusada nao gera abertura. A politica so define quando o piloto seria elegivel para a governanca decidir levantar o bloqueio por registro proprio.

Provas, todas verificaveis e nenhuma declarada pelo agente:
1. atestado de governanca assinado (Ed25519; chave publica no escopo, privada fora do agente) sobre destinatario, tarefa, hash do consentimento, referencia de revisao, validade e escopo; qualquer alteracao posterior invalida;
2. prova do consentimento no coletor (somente leitura): mensagem RECEBIDA do destinatario, no chat do escopo, fonte ao vivo, id e horario conferidos, hash do texto igual ao registrado, ate 24 h antes;
3. escopo fixo: janela de ate 30 min, 1 abertura, no maximo 1 lembrete, sem gasto, so textos do catalogo, validade do consentimento cobrindo a janela;
4. destinatario especifico e individual, diferente do titular, fora da lista de vetos, sem missao ativa em outra tarefa;
5. aprovacao R1 da previa pelo Valmont, no fluxo oficial.

Parecer: a politica e viavel e fechada por construcao, mas NAO deve ser ativada antes de (i) a governanca decidir e registrar o levantamento do bloqueio de teste a terceiros e assumir a custodia da chave de atestado, e (ii) a exclusividade ser garantivel para terceiros (secao 1). Sem esses dois, o piloto externo (tarefa #2534, Sofia) permanece fechado, o que e o comportamento correto.

## 3. Testes (staging, sinteticos, sem rede, sem WhatsApp, sem LLM)

Suite completa: 274 testes OK, 20 pulados (PropsReal, exigem R1 real). Testes novos desta rodada: E01 a E20 (mais as 24 anteriores do piloto, ajustados para exigir exclusividade).
- Concessao, renovacao, ocupacao por alias, expiracao, fence monotonica, argumentos e ttl invalidos, 8 concorrentes com 1 vencedor, persistencia entre processos, liberacao so pelo dono com a fence certa.
- Intake: so aumenta, copia de seguranca, estado ilegivel = nao contido.
- Matriz dos processadores, incluindo o caso real selfChatMode e atestado sem evidencia.
- Piloto fecha em cada falha de exclusividade e fecha sozinho quando a concessao expira.
- Externo: consentimento valido admite; 17 adulteracoes ou ausencias fecham (outro destinatario, outra tarefa, vencido, sem revisao, assinatura de terceiro, sem prova no coletor, texto diferente, mensagem enviada pela Isis, outro chat, historico sincronizado, prova antiga, janela maior, dois lembretes, gasto, veto, nao individual); sem chave publica = fechado; escopo alterado apos a assinatura = fechado; missao em outra tarefa = fechado.
- Ponta a ponta pela CLI sobre o stub: externo valido abre uma vez e o replay nao reenvia; sem consentimento nao ha previa R1; bloqueio de teste a terceiros da rota oficial nao e contornado; exclusividade perdida no meio para o envio; isolar, liberar e rollback.
- Preservados e reexecutados: R1, vetos (inner guards), deduplicacao, expiracao, rollback e auditoria.

## 4. Limites

1. Gateway, `ack_rapido`, `dm_complement` e `delegation` nao foram alterados: a exclusividade real depende de mudancas de producao aqui apenas especificadas.
2. A chave de governanca e o texto de consentimento sao sinteticos nos testes; formato e custodia reais sao decisao da governanca.
3. `assess` le so `dmPolicy`, `selfChatMode` e `allowFrom` da conta; politicas do gateway fora dessas chaves nao sao vistas (por isso a leitura falha no pior caso).
4. Nenhuma execucao contra o R1 real nem contra a rota oficial nesta rodada.

## 5. Rollback

Nada foi implantado. No staging, `rollback` desliga flags e escopo e libera a concessao; a concessao e a contencao do intake expiram sozinhas.
