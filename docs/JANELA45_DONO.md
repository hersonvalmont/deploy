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
