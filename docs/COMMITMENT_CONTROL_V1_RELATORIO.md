# Ísis Commitment Control V1.0 - Relatório de homologação (tarefa #2449)

Data: 07/12/2026. Status: **homologado em staging e dry-run com dados reais; NÃO ativado em produção.**

## 1. Causa raiz dos "0 alertas" (provada, read-only na VPS)
| # | Achado | Evidência |
|---|---|---|
| 1 | Timer do supervisor `disabled/inactive` e runner de auditoria com `--no-notify` | `evidencias/01_diagnose.json` |
| 2 | Governor: 507 supressões por teto 4/24h + 77 por intervalo 6h contra 32 entregas | idem |
| 3 | Supervisor tratava dict de supressão como envio (desempacotava 3 chaves) e marcava TODOS os itens como alertados, embora o digest mostre 12 | teste `test_supervisor_fix.py` ANTES (EXPECT=original) |
| 4 | Falha de envio gravada como `delivered`, consumindo teto e intervalo | idem |
| 5 | 76 de 131 tarefas `aguardando_valmont` vencidas há mais de 3 dias ficam fora da janela do Pushover (1-3 dias) | diagnose |
| 6 | Compromisso some quando a tarefa está `aguardando_terceiro` | módulo V1 (ledger independente do status) |

## 2. O que foi entregue
1. `src/isis_commitment_control.py` (sha256 `76453973bf37b06aa2868ca2baf19d2d54dd6329d09ab07bcff8a67e2b4bd2f7`, idêntico na VPS em staging): ledger de compromissos que aponta para IDs canônicos de tarefa (não copia), fingerprint independente de canal, captura multi-compromisso, prazo assumido separado de revisão interna, escada progressiva L1/L2/L3, silêncio 22-07, teto, backoff, ack por canal, encerramento só com evidência, `covered_task_ids` para evitar cobrança em dobro. Adaptadores de envio NÃO existem aqui: o módulo só planeja (dry-run).
2. `patches/aplicar_supervisor_fix_v1.py`: patch ancorado no supervisor (4 correções), aplicado em produção de forma inerte (timer segue desligado), com backup e rollback testado.
3. Testes: `tests/test_commitment_control_a_f.py` (40, cenários A a F + revisão adversarial) e `tests/test_supervisor_fix.py` (4, supervisor real em ambiente isolado, antes e depois).

## 3. Evidências
- 40/40 testes em Python 3.11, 3.12 e 3.13.
- Supervisor: ANTES reproduz os defeitos; DEPOIS passa (supressão não conta, só os 12 exibidos são marcados, falha vira `send_failed`).
- Dry-run real (cópia do tasks.sqlite3, ledger de staging): 2277 tarefas lidas, 105 compromissos canônicos do Valmont, 3 tarefas fundidas em canônicas, 1 confidencial mascarada. Plano às 22h local: 0 envios, 79 adiados por horário de silêncio (`evidencias/02_dryrun_real.json`).
- Ledger de produção não existe; governor de produção intacto (624 linhas).

## 4. Limites e pendências (honestidade)
- **Sem homologação em produção**: nenhum timer ativado, nenhum envio real, gateway não reiniciado.
- **Meu erro, para decisão do Valmont**: o teste "ANTES" rodou o supervisor original contra o governor de produção e gravou as linhas 619-624. Nenhuma mensagem real saiu; backup em `_backups_seguros/commitment-control-20261207/governor.sqlite3.pos-teste-ids-619-624`. A remoção exige OK explícito dele.
- Detecção de compromisso em texto livre é heurística (regex): falso negativo possível; a política é preferir duplicata a perda.
- Não validado: adaptadores reais de Telegram/Pushover/WhatsApp, leitura de conversas reais, ack vindo de canal real.

## 5. Propostas que NÃO apliquei (exigem autorização)
1. Hook em `isis_pushover_cobranca` usando `covered_task_ids` e ampliação da janela de 1-3 dias.
2. Migrar o plugin do detector de 29/09 para `detect_all`.
3. Habilitar o timer do supervisor com `--notify` após homologação em janela supervisionada.
4. Rotina de adaptador que consome `plan()` e chama `record_delivery` só com veredito real de entrega.

## 6. Rollback
- Supervisor: `aplicar_supervisor_fix_v1.py --rollback --target <supervisor>` (backup `.orig`).
- Módulo: staging isolado; remover `/root/.openclaw/homologacao/commitment-control-v1-20261207`.

## 7. Para a auditoria independente (GPT)
Verificar: sha256 do módulo, execução dos 44 testes, `evidencias/*.json`, e se alguma regra do contrato (`memory/rules/isis-commitment-control-v1.md`) ficou sem teste.
