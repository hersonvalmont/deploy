# Inventário de emissores Pushover (11/12/2026, somente leitura)

Fontes: código em `workspace/tools`, timers do systemd e log do AC (30 dias). 45 emissores; 40 passam por `AC.enviar` (cobertos pelo Attention Center), 5 não.

## 1. Fora do AC.enviar (não passam pela classificação contextual)
| Emissor | Assunto | Prioridade | Observação |
|---|---|---|---|
| isis_lembrete_remedios | TOMAR MEDICAMENTOS | 2 fixa | segurança de saúde; contrato próprio de recibo |
| isis_amarilis_emergencia_v3 / v2 | emergência do condomínio | 0/2 | segurança; receipts próprios |
| isis_hub_saude | saúde (Hub) | 1 | contingência Telegram |
| **isis_delegacao_checkpoints** | checkpoints de delegação | 2 fixa (retry 300) | **não estava no inventário**: chama `AC._post` direto, sem passar pelo wrapper; usa `AC.token(app)` |

## 2. Via AC.enviar no app GERAL (sem app=) ou com prioridade fixa
| Domínio | Emissor | Prioridade | App | Volume 30d | Nível atual |
|---|---|---|---|---|---|
| Financeiro | isis_daize_sispar, isis_daize_parcelamento, isis_sispar_multi | 2 fixa | geral | ~1 | crítico |
| Financeiro | isis_das_mei | 0 | geral | 5 | info |
| Financeiro | pix_picpay (pix-preparado) | 1 | tarefas | 23 | preciso |
| Financeiro | isis_pushover_cobranca | 2 fixa | tarefas | 23 | crítico (calibrado por contexto) |
| Segurança residencial | isis_alerta_porta (porta:) | 1/2 por categoria | geral | 25 | crítico |
| Agenda | isis_agenda_atividade (agenda-pendencia) | 1 | geral | 2 | preciso |
| Agenda | isis_pushover_sair | 2 (17x prio 1) | agenda | 67 | crítico |
| Agenda | executive_wake_orchestrator (despertar) | 2 fixa | agenda | - | crítico (salvaguarda) |
| Contatos/pessoas | isis_contatos_pedido (contato-) | 1 (5x prio 2 histórico) | geral | 14 | crítico/preciso |
| Contatos/pessoas | isis_pessoas_confirmar_alerta | 0/2 | tarefas | 13 | calibrado |
| Grupos | isis_comunicados_grupos, engelinhas_mention_alert | 2 fixa | grupos | 71+7 | crítico (comunicado já calibrado por texto) |
| Esporte | isis_lynnx_gestao, isis_lynnx_lista_semanal | 2 fixa | geral | ~10 | crítico |
| Hub | isis_hub_comprovantes_watch | 0 (-1 à noite) | geral | 7 | info |
| Bloqueios | isis_bloqueio_alerta | 2 (retry 600-900) | tarefas | 5 | crítico |
| Delegação | isis_delegation | 1 | tarefas | 1 | preciso |
| Noite | isis_noite | 0 | tarefas | 32 | preciso |
| TV | isis_iptv_monitor via isis_iptv_auto.critico | 2 fixa (retry 300) | tarefas | 1 | crítico |
| TV | isis_iptv_renovacao ("pagou a TV") | 2 fixa (decisão do Valmont, 11/11) | tarefas | 2 | crítico |
| TV | isis_avisos_tv (tv:AAAA-MM-DD) | 0 | - | 6 | info |
| Sistemas | isis_pushover_sistema, vigia_do_vigia, wa_socket_vigia, wa_collector_health, wa_saude_alarme, contatos_watchdog, pra_activate | 1 diurno / 0 noturno / -1 teste | sistema | ~140 | crítico só em queda |
| Tarefas | isis_pushover_tarefas, amanha, atrasadas | 0 | tarefas | 346+64+35 | info/preciso por contexto |
| Lembretes | isis_lembretes_pushover, isis_prontidao_operacional | 0/1 | tarefas | poucos | info/preciso |

Observação operacional: `sistema-queda` (prioridade 1) disparou 42 vezes em 30 dias.

## 3. Plano de integração (sem desativar emissores; produção só após homologação)
1. **Mesma função de calibração** (`calibrar` + `decidir`), por assunto, nunca por arquivo. Os emissores continuam chamando `AC.enviar` com a prioridade que têm; a classificação contextual decide nível/mensagem e, só no modo ativo e depois de homologadas as consequências sonoras, a prioridade final.
2. **Salvaguardas intocáveis:** remédios, emergência do condomínio, hub saúde, despertar, queda do sistema/WhatsApp, porta (visitante) e bloqueio. Contingências (Telegram do hub saúde, `conferir_ciente`, contingência de envio incerto) preservadas.
3. **Lacuna a fechar antes de ativar:** incluir `isis_delegacao_checkpoints` em `EMISSORES_DIRETOS` (e, se o Valmont decidir, roteá-lo por `AC.enviar` para receber referência e deduplicação).
4. **Ordem de integração (maior ganho primeiro):** TV (caso real) > financeiro SISPAR/Daize (prio 2 fixa no app geral) > Lynnx (prio 2 fixa) > "Hora de sair" > pagou a TV > pix-preparado/cobrança > porta (apenas categorias não seguras).
5. **Cada integração** é uma regra de contexto em `calibrar`/`decidir` com teste retrospectivo; nada é reenviado e nenhum emissor é desligado.

## 4. Caso real: alerta de TV de 11/12 00:27 (chave `iptv-risco-202612110026`)
- Causa real: leitura dos painéis IPTV/P2P falha há 319 ciclos (última leitura ok em 04/12 08:51); 3 contas ativas vencem em 12/12 entre 00:02 e 00:45.
- Hoje: prioridade 2 fixa, texto genérico ("Confira o painel"), disparado só quando o vencimento está a ≤1 dia, 7 dias depois da falha começar.
- Com `iptv_risco` (staging, `isis_atencao_executivo.py`): info com 6,5 dias de prazo; "Preciso de você" a partir de 08/12 (falha há 4 dias, prazo 3,5 dias); **crítico** em 11/12 00:27 (23 h, 2 contas na janela de 24 h); crítico ainda logo após vencer; "avaliar recuperação" após 24 h vencida; encerra quando a leitura volta. Mensagem com prazo, causa, consequência, recomendação e ação esperada, sem logins de clientes. Autonomia (renovação automática) bloqueada porque depende da mesma leitura que falha.
