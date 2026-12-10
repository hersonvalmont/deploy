# Executive Flow V1.1 - rodada corretiva (tarefa #2532)

Candidata para REAUDITORIA independente. Branch `claude/isis-executive-flow-v1-ohivz4`. Nada foi implantado, nenhuma mensagem real enviada,
nenhum servico reiniciado, nenhuma flag ativada, R1 e travas preservados (arquivos de producao e HOLD #2387 intocados).

## 1. Reproducao dos 15 defeitos
`tests/audit/gpt_audit_f4_v10.py` (transcricao fiel de gpt_audit.py) contra o commit 3ef69ba: 15 de 15 reproduzidos (commit 026eb5b).
O mesmo script contra a V1.1 mostra A01, A02, A07, A10, A12 corrigidos e A15 recusando o despacho (evidencia: docs/ef_evidence/f4_script_gpt_contra_v11.json);
as demais mudaram a API (acao estruturada), e sua prova esta em `tests/test_ef_v11.py`.

## 2. Causas estruturais e correcoes
| Defeito | Causa estrutural | Correcao V1.1 |
|---|---|---|
| A01, A02, A13 | resultado de `_set` ignorado; flag e revogacao checadas so antes | Portao unico `gate.py` em transacao IMMEDIATE reentrante, duas passagens (reserva e imediatamente antes do transporte). Revogacao commitada antes do portao bloqueia; aborto marca nao enviado no R1 |
| A03, A08 | autoridade lida antes do decide; guard com task_id None | autoridade e travas relidas no portao, com o task_id real da missao |
| A04, A11 | entrada sem dono; requeue por conjunto | `claim_inbound` atomico; ledger `actions` com chave unica por (entrada, contato, tipo); entrada volta a `stored` se nada saiu |
| A05, A14 | rotulo do chamador valia como evidencia | criterio vem do envelope aprovado (`completion_kind`); orcamento exige valor com R$ presente no texto do contato; service_* so humano |
| A06 | parcial virava WAITING | `FOLLOWUP_RECONCILE` bloqueia novo envio ate conciliar por evidencia R1; saida humana `resolve_unknown` |
| A07 | ROUTE_RE aceitava grupo | `is_individual` (ASCII) em matriz, persistencia e portao |
| A09 | regex como prova semantica | saida so de catalogo fechado (`policy.TEMPLATES`) com slots validados; texto livre vai a revisao humana; regex ficam como defesa em profundidade |
| A10 | plano nao amarrado a missao | task_id do plano, manifesto e missao conferidos na aprovacao e nos dois portoes |
| A12 | prazo sem normalizacao | `normalize_deadline` (ISO com fuso, padrao -03:00, data pura = fim do dia, faixa 2020-2100), distinto da validade da aprovacao |
| A15 | aprovacao em varios commits | aprovacao em UMA transacao (nonce, missao, contatos, evento); cancelamento tambem atomico |

Hash de escopo ampliado (prazo normalizado, prioridade, criterio, follow-up, autoridade). Esquema v3 aditivo.

## 3. Integracao operacional (staging, sem rede externa)
- `ports.py` `ScriptRoutePort`: mapeia as primitivas sobre a rota oficial `isis_enviar_whatsapp.py` (CLI `--r1-direto previa|confirmado`, `--r1-aprovacao-id`, `--tarefa`, `--dry-run`, `--texto-stdin`). Nao ha segundo executor nem transporte proprio. Testado contra STUB com a mesma CLI (`tests/stub_enviar_whatsapp.py`); producao e recusada (realpath e samefile). Contrato do script real conferido so por AST na VPS.
- `control_adapter.py`: HTTP com ACK e eco da chave de idempotencia verificados, host exato, testado em servidor local falso.
- `memory_adapter.py`: outbox duravel idempotente.
- `approval_channel.py`: Ed25519, o agente guarda so a chave publica.
- Fiacao: o worker de entrada existente chama `Handoff.ingest_inbound`; o Fixer existente chama `Executor.step`; o varredor chama `ops.sweep`.

## 4. Testes (evidencia: docs/ef_evidence/testes_v11_verbose.txt)
224 testes, OK, 20 pulados (a porta do R1 REAL so roda na VPS). Inclui os 135 anteriores adaptados (templates, criterio), 15 defeitos como propriedades, camadas isoladas, multiprocesso (4 processos disputando o mesmo contato: 1 abertura), queda real com `os._exit` apos o envio e apos a reserva, rollback de flag sem liberar pendentes, conciliacao de acoes abertas, aprovacao Ed25519, rota oficial stub, Control, memoria.
Mutacao: 79 mutantes aplicaveis (docs/ef_evidence/mutacao_v11_rodada1.txt e mutate_v11.py). Sobreviventes iniciais: 17. Fechados com testes: A03b, A03c, A06a, A10a, A10b, A14d, X07, X10, X22, X35 (reexecutados: mortos). Restam 5 equivalentes por camada redundante deliberada (A01a, A01c, A01d, A02a, X21) e X33, que sao protecoes duplicadas cujo efeito observavel e identico; A12b foi removido por ser codigo duplicado.

## 5. Revisao critica senior (4 revisores independentes)
Achados reproduzidos e corrigidos: SSRF no ControlHttp, slot com quebra de linha, digitos Unicode em rota, orcamento aceito por numero qualquer, hardlink da rota de producao, criterio por substring, prazo sem faixa, acao de continuidade presa apos morte do processo, UNKNOWN conciliado com a evidencia da abertura, limite de lembretes com dado velho, saida humana ausente, testes tautologicos e multiprocesso frouxo.

## 6. NAO executado nesta rodada (declarado)
- **Validacao da V1.1 na VPS contra o R1 real** (porta Real, 20 testes pulados, conformidade 19 checks, 18 suites do R1): a transferencia do pacote por chunks consome contexto desproporcional e nao foi feita. Os 3 arquivos de producao do R1 nao foram tocados nesta rodada e a V1.0 ja tinha 19/19 de conformidade; a reauditoria deve rodar `tests/test_ef_v11.py` e `tests/ef_real_r1_conformance.py` com o R1 real copiado (variavel `EF_R1_DIR`). Isto e uma pendencia, nao um sucesso.
- Benchmark: a V1.1 nao foi remedido (a V1.0 segue valendo e e simulada). Tokens e cota do Codex continuam NAO medidos.
- Matriz B/C/R/H/O/M da V1.0 permanece valida onde nao conflita; grupos, @conducao, midia, citacao, lotes e assinatura visual (R07) seguem no fluxo legado, sem cobertura nova.

## 7. Limites residuais honestos
1. Revogacao apos o commit do portao 2 e antes do `send` nao recolhe mensagem ja admitida (registrada em evento).
2. Aborto no portao 2 consome a previa R1; nova previa so apos o TTL ou nova aprovacao.
3. O catalogo e autorizado por tipo de acao, nao por nome de template; `confirmar_horario` propoe horario sem checar agenda.
4. Heuristicas de texto sao defesa em profundidade, nao compreensao semantica.
5. A porta `ScriptRoutePort` perde a reserva se o processo reinicia (falha fechada, nunca reenvia).
6. Memoria Governada real NAO integrada (outbox com sink injetado).

## 8. Rollback
Flags `briefing`, `matrix`, `handoff` desligadas por padrao; desligar nao libera pendentes (teste E2) e o varredor so le evidencia. Banco v3 e aditivo (backup do arquivo antes de abrir; versao antiga recusa abrir v3).

## 9. Manifesto
`docs/ef_evidence/manifesto_sha256.txt` (sha256 de src, tests, bench e evidencias). Sem credenciais.
