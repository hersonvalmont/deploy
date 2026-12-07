# Piloto V1.2 - correção dos 3 impeditivos (tarefa #2449)

Data: 07/12/2026. Status: corrigido em staging; **NÃO ativado**. Sem envio real, timer, reinício, gasto ou contato. #2449 segue aberta.
Este documento substitui `COMMITMENT_CONTROL_PILOTO.md` no que diz respeito ao runner (o roteiro de entrada e o backlog de lá continuam valendo, com os comandos abaixo).

Commit auditável: ver `git log` da branch `claude/isis-commitment-control-v1-56cfse`.
sha256: `src/isis_commitment_pilot.py` d191df88...; `patches/aplicar_supervisor_fix_v2.py` (V2.1) 2daf34c0...; `src/isis_commitment_control.py` 48129aa1... (inalterado; fora do caminho de envio).

## Decisão de escopo (proporcionalidade)
O runner deixou de usar o ledger no caminho de envio. Ele lê o Control (somente leitura), monta o resumo na hora e envia. Ledger, motor de fechamento, writer e demais canais ficam no backlog, **desativados** e sem uso no piloto.

## Impeditivo 1 - estado atual das tarefas antes da cobrança
- Snapshot fresco a cada execução; elegível = `aguardando_valmont`, sem `completed_at`/`hidden_at`, não estacionada, não sigilosa. Encerrada, oculta, estacionada, em `aguardando_terceiro` ou fora de escopo saem do resumo na mesma execução. Ação e prazo vêm do estado atual.
- Prévia (padrão) imprime IDs, texto e hash. Envio exige `--confirm <hash>`; o runner recalcula e, se o resumo mudou, **recusa** (não substitui em silêncio). O texto enviado é exatamente o da prévia.
- Testes: `Imp1_EstadoAtual` (6): mudança após a prévia recusa sem reservar; 6 tipos de mudança de estado removem o item; ação/prazo atualizados; envio idêntico à prévia; sem confirmação não envia.

## Impeditivo 2 - confidencialidade integral
- Qualquer marca de sigilo em **qualquer campo de texto** (title, description, waiting_*, next_action, **context_summary**, contact_tag...) exclui a tarefa por inteiro: não entra em resumo, estado, log nem saída (só a contagem `excluidas_por_sigilo`). Avaliado de novo no momento do envio (tarefa que vira sigilosa depois da prévia invalida o hash).
- Estado do piloto guarda só hash, IDs (não sigilosos), status e veredito, nunca texto.
- Testes: `Imp2_Sigilo` (3): marcador em context_summary, description, contact_tag e waiting_reason; nada no texto enviado, na saída nem no dump do estado; terceiros intactos; tarefa preexistente que vira sigilosa.
- Dados reais (leitura): 116 elegíveis, 12 `aguardando_valmont` sigilosas excluídas, 105 termos exclusivos delas, 0 no resumo.

## Impeditivo 3 - entrega incerta
- Veredito do supervisor (V2.1) é conservador: `CONFIRMED` só com rc=0, JSON objeto com `ok`/`success` verdadeiros (nenhum falso), `messageId` real, sem `error` e sem status pendente/falho. Casos reproduzidos pelo GPT (`ok=false,id=job-123`; `success=false`+messageId; `ok=true,status=queued|failed`) agora são `UNCONFIRMED`. O governor grava `unconfirmed` (conta no teto) e nunca `delivered` sem `CONFIRMED`.
- Runner: tentativa **única** (reserva `BEGIN IMMEDIATE` antes do envio). Qualquer retorno que não seja `CONFIRMED` com o destino do titular (UNCONFIRMED, falha, exceção, timeout, destino diferente) grava `uncertain` e **trava novos envios** até conciliação manual: `--reconcile ID --resultado entregue|nao-entregue`. Não há reenvio automático. Supressão do governor (nada saiu) não trava.
- Destino do titular: `ISIS_PILOT_TARGET` precisa ser igual ao destino que o supervisor resolve, antes de enviar, e ao destino devolvido, depois.
- Silêncio 22h-7h, teto 2/24h e intervalo de 24h valem no envio.
- Testes: `Imp3_EntregaIncerta` (8) e, no supervisor, `test_veredito_conservador_casos_da_auditoria` (12 casos) e `test_governor_nao_grava_unconfirmed_como_delivered`.
- Limite assumido: o formato real do JSON do `openclaw message send --json` não foi observado. Se não casar com o critério estrito, o primeiro envio supervisionado ficará `uncertain` e será conciliado manualmente; só então se ajusta o critério. Fail-closed por desenho.

## Evidências
- Local (3.11, 3.12, 3.13): 144 testes OK (10 skipped = supervisor V2 sem o ambiente). VPS 3.12.3: testes do módulo e do piloto OK; supervisor V2.1 em staging real, 10/10 (inclui corrida, silêncio, máscara, veredito, governor).
- Rollback do V2.1 em cópia: byte a byte idêntico ao V1 (sha 484bcaf2...).
- Produção intacta: supervisor V1 inerte (484bcaf2...), governor 618/618, sem ledger nem estado do piloto, timer `disabled`.
- Prévia real (somente leitura, estado em diretório temporário, nada criado): 116 elegíveis, resumo de 5 itens (IDs 1746, 1080, 1854, 1873, 1859), 12 sigilosas excluídas, 0 vazamentos, 0 IDs inválidos.
- Staging do supervisor V2.1: `staging_v21/sup_v21.py` na VPS (sha 91a6ec6d...).

## Roteiro de entrada (após aprovação e OK do Valmont)
1. Aplicar V2.1 no supervisor com backup (`aplicar_supervisor_fix_v2.py --apply`; rollback testado).
2. Prévia: `python3 isis_commitment_pilot.py` (revisar o texto).
3. Envio supervisionado em horário comercial: `ISIS_PILOT_SEND=1 ISIS_PILOT_TARGET=<destino> python3 isis_commitment_pilot.py --send --confirm <hash>`. Uma tentativa.
4. Se `uncertain`: conferir o Telegram e rodar `--reconcile`. Nunca reenviar à mão sem conciliar.

## Adendo V1.2.1 - duas salvaguardas finais da auditoria focalizada
1. **Revalidação imediata (TOCTOU).** Depois da reserva e antes de chamar o sender, o runner tira novo snapshot e exige: mesmo hash, cada ID ainda elegível (aberta, visível, não estacionada, não sigilosa) e horário fora de 22h-7h (relógio lido de novo). Qualquer mudança aborta SEM enviar, a reserva vira `aborted` (não trava e não conta no teto) e não há substituição: gera-se nova prévia.
2. **Recibo e destino estritos.** Veredito V2.2: `CONFIRMED` exige `ok`/`success` true, `status` **explícito** `sent`/`delivered`, `messageId` válido (texto não vazio ou inteiro positivo; booleano não vale), sem `error` e sem destino divergente na resposta (`target`/`chatId`/`to`...). O destino do titular é verificado uma vez e **fixado** no supervisor durante o envio (sem segunda descoberta). Dúvida = `uncertain`: conferir o Telegram e conciliar manualmente, sem retry.
Testes: `Salvaguardas_AuditoriaFinal` (5, com mutação: 3 falham sem a correção) e, no supervisor, 24 casos de veredito + governor com recibo booleano/sem status/destino divergente. Sem outra rodada geral.
Hashes: runner 217ce503...; patch 799cb373...; staging V2.2 `staging_v22/sup_v22.py` 47265849.... Produção intacta (V1 484bcaf2, governor 618/618, sem estado, timer disabled).

## Adendo V1.2.2 - envios reais, recibo e ajustes (07/12/2026, autorizados pelo Valmont)
- Silêncio 22h-7h NÃO se aplica ao envio ao titular (decisão dele); o runner só envia ao destino verificado. Intervalo do piloto alinhado ao governor (6h, 2/24h).
- Resumo: corte em palavra inteira, sem nome completo do titular/filhos, sem refs internas (testes `ResumoLegivel`).
- Envio 1 (23:27 BRT) e envio 2 (23:37 BRT, one-shot autorizado sem o intervalo de 6h, por cópia descartável do supervisor em `oneshot/`): ambos chegaram ao Telegram (confirmado pelo titular, uma vez cada) e ficaram `uncertain` (critério estrito sem o formato real), conciliados manualmente (`--reconcile`). Governor: ids 619 e 620 = `unconfirmed` (nunca `delivered`).
- Recibo REAL capturado (V2.3 grava `openclaw_receipts.log`, 0600): `{action:send, dryRun:false, handledBy, messageId, payload:{ok:true, messageId, chatId, receipt:{}}}` (sem `status` no topo).
- V2.4: criterio calibrado nesse formato real: `CONFIRMED` exige rc=0, `dryRun=false`, `action=send`, `payload.ok=true`, `messageId` válido igual nos dois níveis, sem erro e `chatId` == destino verificado. O formato genérico continua estrito. O recibo real capturado agora dá `CONFIRMED`, e com destino errado `UNCONFIRMED`. Testes: supervisor 13/13 na VPS (30+ casos de veredito, governor com recibo real/destino errado).
- Produção: supervisor V2.4 (sha c883a459...), timer desligado, piloto manual, tentativa única. Governor 620 linhas (619 e 620 = envios legítimos).

## Adendo V1.2.3 - condição pontual da conferência final (critério do recibo, V2.5)
`CONFIRMED` agora exige, no formato real do openclaw: `dryRun=false`, `action=send`, `payload.ok=true`, **messageId válido nos DOIS níveis (topo e payload) e iguais**, **chatId explícito** igual ao destino verificado e **nenhum indicador de falha/pendência em nenhum nível** (topo, payload ou receipt): `ok`/`success` diferente de true, `status` fora de sent/delivered, `error`/`errors`, `failed`/`pending`/`queued`/`retry`, `delivered`/`sent` falsos. Status continua não obrigatório (o recibo real não tem).
Evidência (sem novo envio): replay do recibo real gravado (`openclaw_receipts.log`) = CONFIRMED; 9 variantes sintéticas sobre ele (sem id no topo, ok=false, status=failed, errors, payload queued, payload errors, ids divergentes, dryRun=true, sem chatId) = UNCONFIRMED; supervisor 13/13 com 50+ casos de veredito. Produção: supervisor V2.5 sha 543902f7...; timer desligado; governor 620; piloto manual e alçadas preservadas.
