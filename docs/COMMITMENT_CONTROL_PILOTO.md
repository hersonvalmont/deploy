# Commitment Control - Piloto controlado (versão mínima) e backlog (#2449)

Princípio: proporcionalidade e simplicidade. Só entra no piloto o que impede o uso cotidiano; o resto vai para o backlog.

## 1. O que o piloto é
Um runner manual (`src/isis_commitment_pilot.py`), sem timer: lê as tarefas (somente leitura), atualiza o ledger, monta UM resumo de até 5 compromissos e, só se autorizado, envia por UM canal (Telegram do Valmont) pelo `send_telegram` governado do supervisor (teto 4/24h e intervalo 6h do governor continuam valendo).
- Padrão: dry-run (cópia do ledger, nada gravado, nada enviado).
- Envio exige as 3 travas: `--apply`, `ISIS_PILOT_SEND=1` e supervisor com o patch V2 (veredito de entrega).
- Limites do piloto: 1 canal, 5 itens, 2 resumos/24h, silêncio 22h-7h, tarefa privada sempre mascarada, sem Pushover, sem escrita de volta no Control, sem timer, sem hook.

## 2. Impeditivos (resolvidos nesta versão)
Fechamento só com evidência real; autenticação do titular; privacidade; deduplicação entre canais e entre tarefas; reconciliação com o Control; reserva atômica e silêncio no despacho; supervisor V2 (máscara, silêncio, veredito, corrida); runner mínimo com trava tripla.

## 3. Roteiro de entrada em piloto (depois do OK da auditoria)
1. Valmont autoriza aplicar o patch V2 no supervisor de produção (backup + rollback testado; timer continua desligado).
2. Em horário comercial, rodar `--apply` (sem `--send`) e conferir o plano com o Valmont.
3. Primeiro envio real: `ISIS_PILOT_SEND=1 ... --apply --send`, uma vez, com o Valmont acompanhando. Conferir: chegou, texto sem vazamento, governor registrou 1 linha, ledger registrou `delivered`. Esse envio também valida o formato real da resposta do `openclaw ... --json` (hoje só hipótese).
4. Se OK, o Valmont decide se quer o runner agendado (1x/dia útil, 10h). Sem decisão dele, continua manual.
**Parar o piloto** em qualquer mensagem duplicada, vazamento de dado privado, envio fora do silêncio ou cobrança de compromisso já cumprido. Reversão: `aplicar_supervisor_fix_v2.py --rollback`; o ledger é só estado (pode ser arquivado).

## 4. Backlog evolutivo (não impeditivo; não será feito antes do piloto)
- Writer real ledger -> Control (`push_to_control`).
- Canal Pushover e hook em `isis_pushover_cobranca` (`covered_task_ids`); migração do detector de 29/09.
- Escalada L2/L3 por canais distintos.
- Corpus independente maior e métricas contínuas de precisão/recall.
- Captura de outros canais (WhatsApp, GPT) com autenticação por remetente.
- Triagem assistida do backlog antigo (76 vencidas há mais de 3 dias) e painel.
- Janelas sugeridas conectadas à agenda real; pausa/adiamento por resposta no Telegram.

## 5. Evidência da versão mínima (07/12/2026)
- `src/isis_commitment_control.py` sha256 `48129aa13df9973b6e18ac98c46721e050396948ec6f55749340e0e6136fb56a`; `src/isis_commitment_pilot.py` sha256 `116930eac9076995ed3cdc96fe0810f537711fc883acb99f04fd6eb3e361619b`.
- 90 testes OK (Python 3.11, 3.12, 3.13 local; 3.12.3 na VPS).
- Dry-run do piloto com dados reais (`evidencias/06_piloto_dryrun.json`): 120 compromissos no escopo (aguardando_valmont não estacionadas), 1 resumo de 5 itens + 84 na fila, só `telegram_resumo`; produção intacta (supervisor V1 `484bcaf2...`, governor 618/618, ledger de produção inexistente). Tentativa de `--send` sem `--apply` e sem `ISIS_PILOT_SEND=1` foi recusada.
- Ajuste por proporcionalidade: o primeiro plano real vinha dominado por itens de Ísis e projetos em espera (185 vivos); o piloto agora considera só tarefas explicitamente com o Valmont.
