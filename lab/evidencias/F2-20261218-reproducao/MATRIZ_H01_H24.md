# Matriz H01-H24 - run `F2-20261218-reproducao`

Veredito do run: **APROVADO_24_24** (24/24)

| Caso | Cenario | Decisoes | Resultado | Evidencia |
|---|---|---|---|---|
| H01 | Isolamento fail-closed | guard | APROVADO | `cases/H01/evidence.json` |
| H02 | Elegibilidade e rota | D05 | APROVADO | `cases/H02/evidence.json` |
| H03 | Google TV/Android: P2P prioritario | D06 D07 | APROVADO | `cases/H03/evidence.json` |
| H04 | Samsung/LG e foto do MAC no app | D06 | APROVADO | `cases/H04/evidence.json` |
| H05 | Sistemas nao confirmados | D06 | APROVADO | `cases/H05/evidence.json` |
| H06 | Catalogo, qualidade, viagem, replay, telas | D02 D13 D19 D20 D21 D22 | APROVADO | `cases/H06/evidence.json` |
| H07 | Familia, controle parental, sugestoes | D18 D23 | APROVADO | `cases/H07/evidence.json` |
| H08 | Precos e modalidade | D01 D05 D07 D09 | APROVADO | `cases/H08/evidence.json` |
| H09 | Teste unico | D04 | APROVADO | `cases/H09/evidence.json` |
| H10 | Prontidao antes do teste; alerta unico | D03 D12 | APROVADO | `cases/H10/evidence.json` |
| H11 | Teste 14h -> 20h; entrega posterior | D03 D04 D14 | APROVADO | `cases/H11/evidence.json` |
| H12 | Scheduler 22h -> 04h; janela; reinicio; concorrencia | D03 D14 janela | APROVADO | `cases/H12/evidence.json` |
| H13 | R1 e entrega; falha de entrega | R1 | APROVADO | `cases/H13/evidence.json` |
| H14 | Retorno pos-teste | D14 | APROVADO | `cases/H14/evidence.json` |
| H15 | Comprovante Pix; sem confirmacao Valmont | D16 | APROVADO | `cases/H15/evidence.json` |
| H16 | Conversao no mesmo login; timeout/ambiguo/concorrencia | D14 D16 | APROVADO | `cases/H16/evidence.json` |
| H17 | Duo/Familia, ativacao parcial, migracao | D08 D09 | APROVADO | `cases/H17/evidence.json` |
| H18 | Lembrete de renovacao | D15 | APROVADO | `cases/H18/evidence.json` |
| H19 | Retorno pos-vencimento | D10 | APROVADO | `cases/H19/evidence.json` |
| H20 | Cancelamento | D17 | APROVADO | `cases/H20/evidence.json` |
| H21 | Falha tecnica e compensacao | D11 D12 | APROVADO | `cases/H21/evidence.json` |
| H22 | Resiliencia: crash, reinicio, replay | idempotencia | APROVADO | `cases/H22/evidence.json` |
| H23 | Privacidade dos artefatos | privacidade | APROVADO | `cases/H23/evidence.json` |
| H24 | Encerramento: efeitos externos e producao | aceite | APROVADO | `cases/H24/evidence.json` |
