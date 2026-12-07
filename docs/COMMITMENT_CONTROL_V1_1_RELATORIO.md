# Ísis Commitment Control V1.1 - Resposta à auditoria GPT (tarefa #2449)

Data: 07/12/2026. Status: **corrigido e revalidado em staging e dry-run real. NÃO ativado em produção. Tarefa #2449 segue aberta.**
Módulo: `src/isis_commitment_control.py` sha256 `8883a3c2b98308798ea4d64ec4fddc33665da91d988dbd0a16694c9c3fc57d78`.
Patch V2 do supervisor (somente staging): `patches/aplicar_supervisor_fix_v2.py` sha256 `6625beb4a2d174ecaca5803fc1a592348f7846a28b0a13e7e8b049de7087a4d4`.

## 1. Causas estruturais (não só sintomas)
| Causa | Correção estrutural |
|---|---|
| O fechamento aceitava texto/prova sem ligação com o compromisso e sem autenticação | `resolve` valida: titular autenticado OU verificador externo; referência plausível (não placeholder); texto de conclusão precisa casar verbo/pessoa/objeto do compromisso (ou vir amarrado ao `bound_cid`, e mesmo assim o verbo não pode contradizer) |
| `requires_proof` dependia só de palavra-chave | Também por verbo financeiro/oficial (pagar, quitar, transferir, depositar, emitir, assinar, contratar, protocolar) e léxico ampliado (fatura, parcela, guia...) |
| `fp` único global fundia novo compromisso num já encerrado | `fp` único só entre compromissos VIVOS; recorrência vira novo compromisso (`recurrence_of`) |
| Ledger sem leitura bidirecional do Control | `sync_from_tasks` reconcilia a cada rodada: tarefa concluída fecha (ou vai a `aguardando_prova` se exige prova), cancelada cancela, ator e prazo seguem a tarefa canônica (1ª data preservada), privacidade retroativa; `covered_task_ids` só de tarefas vivas. Ledger -> Control: `push_to_control` com writer injetado e idempotência (`control_sync`) |
| Privacidade só por frase/título | Marca de sigilo vale para a MENSAGEM inteira e para todos os campos da tarefa; ledger, eventos, evidência e digest não guardam nome, objeto nem texto; léxico de sigilo ampliado |
| `ingest` gravava sem titular autenticado | Fail-closed: sem `authenticated_owner` ou remetente na lista `owner_ids`, só devolve proposta e nada é gravado; ack/adiar/cancelar também exigem titular |
| Fontes: `unique(channel, source_id)` perdia a 2ª ação da mesma mensagem | `unique(cid, channel, source_id)` |
| Plan sem reserva, envio sem atomicidade, sem silêncio no despacho, starvation | `reserve` (BEGIN IMMEDIATE + `dispatch.dedup_key` única + TTL), `finish`, `dispatch_once` (só `delivered` real conta; exceção = falha); silêncio rechecado na reserva; ordem anti-starvation (quem foi mostrado há mais tempo, ou nunca, entra primeiro); dupla cobrança entre canais só cede a escalada de nível |
| Persistência | Transações explícitas com rollback, WAL, `synchronous=FULL`, `busy_timeout`, `schema_version` |
| Janelas sugeridas invadiam o almoço | Subtração real das faixas protegidas |
| Prazo perdia a hora (12h15 -> 23h59) | Hora explícita preservada; só hora = hoje ou amanhã |
| Captura: verbos fora do léxico, falsos positivos | +16 verbos (emitir, instalar...), condicional ("se der tempo"), rótulo de falante ("William: vou ligar"), "nunca preciso" |
| Ação ilegível ("nenhum", "Valmont") nos derivados de tarefa | `_action_text` |
| Supervisor: digest sem máscara, sem silêncio, CLI=0 como entrega, corrida no governor | Patch V2 (staging): máscara, silêncio 22h-7h inclusive com `--force`, veredito `CONFIRMED/UNCONFIRMED/FAILED` (`--json`), reserva atômica no governor, pragma de journal sem `database is locked` |

## 2. Cada falha reproduzida pelo GPT tem teste
`tests/test_commitment_control_g_auditoria_gpt.py` (P0 fechamento, privacidade, autenticação; P1 sync, captura, janelas, despacho, persistência, qualidade). `tests/test_commitment_control_h_corpus.py` + `tests/corpus/compromissos_corpus.json`: 39 positivos e 35 negativos (+ casos ambíguos fora da pontuação).

## 3. Evidências (VPS, Python 3.12.3; local 3.11/3.12/3.13)
- 83 testes do módulo OK em 3.11, 3.12 e 3.13. Supervisor: 8/8 no V2 (inclui máscara, silêncio, não confirmado, corrida), 4 skipped no V1; corrida repetida 30/30 após corrigir o pragma; rollback do V2 byte a byte idêntico.
- "Antes" do supervisor com o harness (original + só o override do governor): defeitos reproduzidos.
- Dry-run real (cópia somente leitura; ledger de staging; sender falso): 2277 tarefas, 186 compromissos, idempotente (rodada 2 sem mudança), 130/130 `aguardando_valmont` cobertas, 0 ações ilegíveis, 45 tarefas confidenciais, 175 termos exclusivos testados, **0 vazamentos**; 3 tarefas simuladas como concluídas fecharam e saíram da cobertura; produção intacta antes e depois (supervisor, governor 624/624, tasks, ledger inexistente).
- Corpus: recall 1,00 e precisão 1,00. **Ressalva:** o corpus foi escrito por mim e ajustado junto com o código; não é amostra independente. A meta de 98% fica sem prova independente até o GPT trazer o corpus dele.
- Backlog real: simulação de 14 dias com sender falso mostrou 95 de 183 compromissos vivos avisados ao menos 1 vez (29 mensagens). Limite dos tetos, não bug: 76 vencidos há mais de 3 dias exigem triagem do Valmont.

## 4. Investigação dos registros 619-624 do governor
Dois episódios distintos, ambos erro meu, sem mensagem real enviada (openclaw falso do teste; `telegram_audit.txt` inalterado desde 20/08).
1. 07/12 00:55 UTC: teste "antes" contra o governor de produção gravou ids 619-624. Valmont autorizou a exclusão em chat ("sim, apague as linhas 619-624"); executada 06/12 ~22:05 BRT com `confirmar=true`; backup `governor.sqlite3.pos-teste-ids-619-624` (sha `97c57aa2...`); comparação backup x atual: removidos exatamente 619-624, linhas restantes idênticas (`evidencias/03_investigacao_619_624.txt`).
2. 07/12 01:39 UTC (22:39 BRT): ao regerar o "antes" do V2, rodei o supervisor ORIGINAL (sem override) e ele gravou de novo 6 linhas, que reutilizaram os ids 619-624 (tabela sem AUTOINCREMENT). **Estas linhas continuam no governor; nenhuma exclusão foi feita.** Backup `governor.sqlite3.incidente2-0139utc-ids-619-624-novos` (sha `a8c50cc9...`). Relato em `evidencias/04_incidente2_governor_0139utc.txt`. Correção estrutural: o teste agora recusa executar supervisor sem `ISIS_GOVERNOR_DB`.
Impacto residual: uma linha `delivered` das 01:39 UTC conta no teto 4/24h e no intervalo de 6h do governor de produção (timer desligado, nada depende disso hoje). Remoção depende de OK explícito do Valmont.

## 5. O que NÃO foi feito (e por quê)
- Nenhum timer, hook, notificação ou adaptador real em produção; o patch V2 existe só em staging (`staging_v2/`); produção segue com o V1 inerte (sha `484bcaf2...`). A ativação agendada para 07/12 8h30 foi cancelada.
- O formato real da resposta de `openclaw message send --json` não foi validado (sem envio real): o veredito `CONFIRMED` é uma hipótese conservadora; sem JSON reconhecível o envio fica `UNCONFIRMED` (conta no teto, tarefa segue devida).
- Detecção em texto livre continua heurística; fala do titular em canais reais não foi amostrada.
- `push_to_control` usa writer injetado: o writer real (`edit_task`/`add_task_context`) não foi ligado.

## 6. Rollback
Supervisor V2: `aplicar_supervisor_fix_v2.py --rollback` (backup `.pre-v2`; testado). Módulo: staging isolado; nada em produção a reverter.
