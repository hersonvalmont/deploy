# Matriz H01-H24 preenchida - homologação laboratorial F2

Run oficial: `F2-20261218-oficial` | veredito **APROVADO_24_24** (24/24) | reprodução: `F2-20261218-reproducao` (mesmo veredito, verificações idênticas).

Todas as evidências estão em `lab/evidencias/F2-20261218-oficial/cases/<caso>/`. Respostas simuladas (SIMULADO_ENTREGUE, SIMULADO, ativação no painel fictício) NÃO são evidência de entrega ou ativação real.

| Caso | Cenário | Decisões | Resultado | Duração (s) |
|---|---|---|---|---|
| H01 | Isolamento fail-closed | guard | APROVADO | 0.009 |
| H02 | Elegibilidade e rota | D05 | APROVADO | 0.02 |
| H03 | Google TV/Android: P2P prioritario | D06 D07 | APROVADO | 0.014 |
| H04 | Samsung/LG e foto do MAC no app | D06 | APROVADO | 0.016 |
| H05 | Sistemas nao confirmados | D06 | APROVADO | 0.018 |
| H06 | Catalogo, qualidade, viagem, replay, telas | D02 D13 D19 D20 D21 D22 | APROVADO | 0.013 |
| H07 | Familia, controle parental, sugestoes | D18 D23 | APROVADO | 0.011 |
| H08 | Precos e modalidade | D01 D05 D07 D09 | APROVADO | 0.011 |
| H09 | Teste unico | D04 | APROVADO | 0.025 |
| H10 | Prontidao antes do teste; alerta unico | D03 D12 | APROVADO | 0.013 |
| H11 | Teste 14h -> 20h; entrega posterior | D03 D04 D14 | APROVADO | 0.028 |
| H12 | Scheduler 22h -> 04h; janela; reinicio; concorrencia | D03 D14 janela | APROVADO | 0.03 |
| H13 | R1 e entrega; falha de entrega | R1 | APROVADO | 0.016 |
| H14 | Retorno pos-teste | D14 | APROVADO | 0.084 |
| H15 | Comprovante Pix; sem confirmacao Valmont | D16 | APROVADO | 0.025 |
| H16 | Conversao no mesmo login; timeout/ambiguo/concorrencia | D14 D16 | APROVADO | 0.077 |
| H17 | Duo/Familia, ativacao parcial, migracao | D08 D09 | APROVADO | 0.062 |
| H18 | Lembrete de renovacao | D15 | APROVADO | 0.123 |
| H19 | Retorno pos-vencimento | D10 | APROVADO | 0.056 |
| H20 | Cancelamento | D17 | APROVADO | 0.062 |
| H21 | Falha tecnica e compensacao | D11 D12 | APROVADO | 0.022 |
| H22 | Resiliencia: crash, reinicio, replay | idempotencia | APROVADO | 0.061 |
| H23 | Privacidade dos artefatos | privacidade | APROVADO | 0.037 |
| H24 | Encerramento: efeitos externos e producao | aceite | APROVADO | 0.009 |

## Verificações por caso

### H01 - Isolamento fail-closed (APROVADO)
Teste: `test_H01_isolamento_fail_closed` | evidência: `cases/H01/evidence.json`
- credenciais/modo invalido recusados na inicializacao: `{"sem_modo_lab": "IsolationError", "modo_errado": "IsolationError", "token_pushover": "IsolationError", "aws": "IsolationError", "proxy": "IsolationError", "painel_uniplay": "IsolationError", "isis_producao": "Isolati...`
- egress e imports de producao bloqueados: `{"socket_pushover": "EgressBlocked", "dns_whatsapp": "EgressBlocked", "socket_ip": "EgressBlocked", "socket_loopback": "EgressBlocked", "subprocess_curl": "EgressBlocked", "os_system": "EgressBlocked", "import_request...`
- destinatario real e caminhos de producao recusados: `true`
- camada kernel: namespace sem rede: `{"netns": {"interfaces": ["lo"], "isolado": true}, "sonda_bruta": {"conectou": false, "erro": "OSError: [Errno 101] Network is unreachable"}}`
- bloqueios registrados: `11`

### H02 - Elegibilidade e rota (APROVADO)
Teste: `test_H02_elegibilidade_e_rota` | evidência: `cases/H02/evidence.json`
- cotacoes por vinculo (D05): `{"LAB-001": 3990, "LAB-002": 3990, "LAB-003": "familiar_sem_indicador", "LAB-004": "consultar_valmont", "LAB-005": "consultar_valmont"}`
- rota ambigua fica pendente, sem alerta nem envio: `{"ok": false, "motivo": "rota_nao_validada"}`
- Marco Aurelio real nao usado; destinos so sinteticos: `true`

### H03 - Google TV/Android: P2P prioritario (APROVADO)
Teste: `test_H03_google_tv_p2p` | evidência: `cases/H03/evidence.json`
- google_tv: P2P prioritario com referencia P2P: `{"status": "APTO", "modalidade": "P2P", "app": "Uniplay P2P (Binstream)", "ref": "IMG_1975.jpeg#1523", "acesso": "usuario_senha", "alternativa": "IPTV Pixel", "regra": "D06"}`
- android_tv: P2P prioritario com referencia P2P: `{"status": "APTO", "modalidade": "P2P", "app": "Uniplay P2P (Binstream)", "ref": "IMG_1975.jpeg#1523", "acesso": "usuario_senha", "alternativa": "IPTV Pixel", "regra": "D06"}`
- P2P sem foto de MAC e sem PIN/link IPTV no alerta: `"LAB #2798: gerar teste 6h para LAB-001 | P2P Uniplay P2P (Binstream) | aparelho google_tv | foto n/a"`

### H04 - Samsung/LG e foto do MAC no app (APROVADO)
Teste: `test_H04_samsung_lg_mac` | evidência: `cases/H04/evidence.json`
- foto invalida bloqueia ativacao e pede correcao: `{"wifi": "mac_de_rede_ou_wifi", "ilegivel": "foto_ilegivel", "app_errado": "app_errado"}`
- MAC salvo apenas como referencia: `"MACREF-7d25eeaa351b"`
- Tizen 2019 incompativel; webOS 4.0 apto: `true`

### H05 - Sistemas nao confirmados (APROVADO)
Teste: `test_H05_sistemas_nao_confirmados` | evidência: `cases/H05/evidence.json`
- nenhum teste ou alerta antes da confirmacao: `{"roku": ["NAO_CONFIRMADO", "aparelho_nao_confirmado"], "ios": ["NAO_CONFIRMADO", "aparelho_nao_confirmado"], "fire_tv": ["NAO_CONFIRMADO", "aparelho_nao_confirmado"], "computador": ["NAO_CONFIRMADO", "aparelho_nao_co...`

### H06 - Catalogo, qualidade, viagem, replay, telas (APROVADO)
Teste: `test_H06_catalogo_qualidade_viagem_replay` | evidência: `cases/H06/evidence.json`
- respostas conformes D13/D19/D20/D21/D22: `{"catalogo": "Os conteudos sao assistidos dentro da Uniplay, pelo aplicativo compativel; nao sao contas individuais dessas plataformas. Sobre um titulo especifico, consulto antes de confirmar.", "qualidade": "Ha conte...`
- promessas vetadas bloqueadas antes do envio: `{"Tem replay sim, pode rever o jogo.": ["tem replay", "pode rever"], "Voce ganha a conta da Netflix junto.": ["conta da netflix"], "4K garantido em tudo!": ["4k garantido"], "Funciona no exterior tambem.": ["funciona ...`

### H07 - Familia, controle parental, sugestoes (APROVADO)
Teste: `test_H07_familia_parental_sugestoes` | evidência: `cases/H07/evidence.json`
- parental informado espontaneamente sem garantia (D18): `"Da para usar em varios aparelhos compativeis, mas uma tela por vez em cada login. Para assistir em outro aparelho, encerra a reproducao no anterior antes. Importante: a Uniplay tem conteudo adulto. Vale configurar o ...`
- sugestao deduplicada, sem afirmar encaminhamento (D23): `{"chave": "c2517e9a40419954", "titulo": "Serie Ficticia LAB", "ano": "2025", "temporada": "T2", "pedidos": 2, "status": "registrada_nao_encaminhada"}`

### H08 - Precos e modalidade (APROVADO)
Teste: `test_H08_precos_e_modalidade` | evidência: `cases/H08/evidence.json`
- precos/contas/telas (D01/D09): `{"individual": 3990, "duo": 6990, "familia": 9990}`
- contribuicao direta conferida: `{"individual": {"custo": 850, "contribuicao": 3140, "pct": 78.7}, "duo": {"custo": 1700, "contribuicao": 5290, "pct": 75.7}, "familia": {"custo": 2550, "contribuicao": 7440, "pct": 74.5}}`

### H09 - Teste unico (APROVADO)
Teste: `test_H09_teste_unico` | evidência: `cases/H09/evidence.json`
- cliente/rota/aparelho com teste anterior nao gera novo (D04): `["teste_ja_usado", "teste_ja_usado", "aparelho_ja_testado_ambiguidade_manual"]`
- alertas: `["teste:LAB-001", "teste:LAB-003", "ambig-teste:LAB-004"]`

### H10 - Prontidao antes do teste; alerta unico (APROVADO)
Teste: `test_H10_prontidao_antes_do_teste` | evidência: `cases/H10/evidence.json`
- alerta Pushover simulado exatamente uma vez; sem geracao automatica: `[{"chave": "teste:LAB-001", "texto": "LAB #2798: gerar teste 6h para LAB-001 | P2P Uniplay P2P (Binstream) | aparelho google_tv | foto n/a", "prioridade": 2, "em": "2026-12-21T09:00:00-03:00"}]`

### H11 - Teste 14h -> 20h; entrega posterior (APROVADO)
Teste: `test_H11_teste_14h_20h` | evidência: `cases/H11/evidence.json`
- 14:00 gerado, entrega 14:20 nao muda prazo, vence 20:00, residual 5h40: `{"status": "SIMULADO_ENTREGUE", "veredito": "SIMULADO_ENTREGUE", "id": "MSG-00004", "restante": "5h40", "expira_em": "2026-12-21T20:00:00-03:00"}`
- teste vencido antes da entrega nao gera segundo: `{"ok": false, "motivo": "teste_venceu_antes_da_entrega", "novo_teste": false}`

### H12 - Scheduler 22h -> 04h; janela; reinicio; concorrencia (APROVADO)
Teste: `test_H12_scheduler_22h_04h` | evidência: `cases/H12/evidence.json`
- leitura antiga em dois despachantes: um envio so: `["SIMULADO_ENTREGUE", "EM_OUTRO_DESPACHO"]`
- 22:00 -> 04:00 do dia seguinte; retorno retido ate 07:00; reinicio e concorrencia sem duplicar: `{"expira": "2026-12-22T04:00:00-03:00", "entregas": [{"destino": "5500000000001", "hash": "f1ab5c008a261301", "em": "2026-12-21T22:00:00-03:00"}, {"destino": "5500000000001", "hash": "bed701c3e03548f1", "em": "2026-12...`

### H13 - R1 e entrega; falha de entrega (APROVADO)
Teste: `test_H13_r1_e_entrega` | evidência: `cases/H13/evidence.json`
- R1: texto/destino alterado, expirado ou sem id bloqueia: `true`
- falha simulada nao marca entregue; retry seguro na mesma linha; teto de 3: `"{'INTERVENCAO', 'SIMULADO_ENTREGUE', 'BLOQUEADA_R1'}"`

### H14 - Retorno pos-teste (APROVADO)
Teste: `test_H14_retorno_pos_teste` | evidência: `cases/H14/evidence.json`
- um retorno so para o elegivel; supressoes por motivo: `{"LAB-001": "suprimido:contratou_ou_pagamento_em_analise", "LAB-002": "suprimido:desistiu", "LAB-003": "suprimido:pediu_silencio", "LAB-004": "suprimido:atendimento_aberto", "LAB-005": "suprimido:cancelado", "LAB-006"...`
- estado reconferido no despacho (pagou de madrugada): `"SUPRIMIDA"`

### H15 - Comprovante Pix; sem confirmacao Valmont (APROVADO)
Teste: `test_H15_comprovante_pix` | evidência: `cases/H15/evidence.json`
- comprovante sem confirmacao Valmont: nao pago, nao ativado, sem anuncio: `"AGUARDANDO_CONFIRMACAO_VALMONT"`
- validacao de comprovantes: `{"ausente": "comprovante_ausente", "parcial": "DIVERGENTE", "errado": "DIVERGENTE", "ok": "AGUARDANDO_CONFIRMACAO_VALMONT", "dup": "comprovante_duplicado"}`

### H16 - Conversao no mesmo login; timeout/ambiguo/concorrencia (APROVADO)
Teste: `test_H16_conversao_mesmo_login` | evidência: `cases/H16/evidence.json`
- mesmo login do teste preservado; vigencia do painel: `{"ok": true, "status": "ATIVO", "vigencia_ate": "2027-01-20T10:00:00-03:00", "usuarios": ["LAB-U001"]}`
- timeout/ambiguo/rejeicao/concorrencia sem duplicar usuario nem anunciar antes: `{"renovar_total": 4, "criar_usuario": 0}`

### H17 - Duo/Familia, ativacao parcial, migracao (APROVADO)
Teste: `test_H17_pacote_familiar_e_migracao` | evidência: `cases/H17/evidence.json`
- Duo: 2 logins independentes, um pagador: `{"ok": true, "status": "ATIVO", "vigencia_ate": "2027-01-20T09:00:00-03:00", "usuarios": ["LAB-U001", "LAB-U002"]}`
- Familia parcial nao anunciada; retry so do pendente: `{"criar_usuario": 3}`
- Familia (3 logins): um lembrete ao pagador: `1`
- migracao so apos autorizacao, sem duplicar: `{"migrar": 1}`

### H18 - Lembrete de renovacao (APROVADO)
Teste: `test_H18_lembrete_renovacao` | evidência: `cases/H18/evidence.json`
- um lembrete por pagador no dia, nunca antes; supressoes: `{"LAB-001": "SIMULADO_ENTREGUE", "LAB-002": "SUPRIMIDA", "LAB-005": "SIMULADO_ENTREGUE"}`

### H19 - Retorno pos-vencimento (APROVADO)
Teste: `test_H19_retorno_pos_vencimento` | evidência: `cases/H19/evidence.json`
- 10 dias inativos sem retroativo: 30 dias a partir da confirmacao: `{"ok": true, "status": "ATIVO", "vigencia_ate": "2027-01-29T10:30:00-03:00", "usuarios": ["LAB-U001"]}`
- divergencia painel x esperado gera alerta para analise: `{"ok": true, "status": "ATIVO", "vigencia_ate": "2027-02-01T11:00:00-03:00", "usuarios": ["LAB-U002"]}`

### H20 - Cancelamento (APROVADO)
Teste: `test_H20_cancelamento` | evidência: `cases/H20/evidence.json`
- cancelou durante o acompanhamento: retorno suprimido: `true`
- acesso ate o fim; devolucao/encerramento encaminhados sem afirmar execucao; sem lembretes: `true`

### H21 - Falha tecnica e compensacao (APROVADO)
Teste: `test_H21_falha_tecnica_compensacao` | evidência: `cases/H21/evidence.json`
- compensacao D11 calculada, sem duplicar, execucao por Valmont: `{"ok": true, "compensacao": {"elegivel": true, "valor": "2.66", "dias_ofertaveis": 2, "acessos_afetados": 1, "execucao": "depende_valmont", "regra": "D11"}, "executada": false}`

### H22 - Resiliencia: crash, reinicio, replay (APROVADO)
Teste: `test_H22_resiliencia` | evidência: `cases/H22/evidence.json`
- queda apos gerar teste: reconciliado sem novo usuario; credencial pedida de novo: `{"id": "TST-00001", "cliente_id": "LAB-001", "conta_id": "LAB-001-C0", "rota_norm": "5500000000001", "mac_ref": null, "status": "GERADO", "solicitado_em": "2026-12-21T09:00:00-03:00", "gerado_em": "2026-12-21T09:00:00...`
- crash/reinicio/replay/concorrencia sem acao adicional: `{"gerar_teste": 3, "renovar": 1}`

### H23 - Privacidade dos artefatos (APROVADO)
Teste: `test_H23_privacidade` | evidência: `cases/H23/evidence.json`
- artefatos varridos sem senha/MAC/telefone/CPF/nome real: `["events.jsonl", "lab.db:alertas", "lab.db:clientes", "lab.db:contas", "lab.db:ctl_lembretes", "lab.db:ctl_tarefas", "lab.db:eventos", "lab.db:idem", "lab.db:ops", "lab.db:outbox", "lab.db:pagamentos", "lab.db:pedidos...`

### H24 - Encerramento: efeitos externos e producao (APROVADO)
Teste: `test_H24_encerramento` | evidência: `cases/H24/evidence.json`
- arquivos produtivos do repositorio inalterados: `6`
- totais de efeitos reais: `{"envios_reais": 0, "pushover_real": 0, "contas_reais": 0, "pix_real": 0, "painel_creditos_reais_consumidos": 0.0}`
- bloqueios de egress (todos sondas deliberadas): `{"n": 11, "tipos": ["destinatario_real", "dns", "import_producao", "socket", "subprocess"]}`
- duplicidades de envio/alerta/cobranca: `[]`
