# Implantação das correções do caso Alysson (#2292), 30/11/2026

Autorização: Valmont, nesta sessão ("Faça"), escolhendo: ablação isolada, Fase 1 (C + A) e Fase 2 (B em observar + D). Não autorizou: minuta/envio ao Alysson (nada enviado, tarefa #2292 não alterada).

## O que foi feito (produção, VPS `srv1811446`)

| Alt. | Mudança | Arquivo | SHA-256 depois |
|---|---|---|---|
| C | `fold()`: compara sem acento, minúsculo e sem letra repetida em sequência ("Amarillis" = "Amarilis") em `relevant()` e `pontos()` | `/root/.openclaw/workspace/tools/isis_lookup.py` | `9cb534dd2d410c924a31e31d6783e1870ee7ea12a6638f46f92bb40788e0a9e1` |
| A | Regra "PERGUNTE SÓ O QUE BLOQUEIA" (anexada à regra LAPIDAR) | `/root/.openclaw/workspace/AGENTS.md` | `932a2fad2d50a9bc995a0528957afa165ed7ad2f3cba4a17b583e10a0dc89826` |
| A | Regra "PEDIDO DE ORIENTAÇÃO DE MORADOR AO SÍNDICO" (logo após a regra de morador) | `/root/.openclaw/workspace/memory/rules/whatsapp-comportamento.md` | `c8311222a7c21508e4c3cde9234efbc5395522e9ad55d423722098480320171a` |
| B | Observador `dependency_nonessential_observed` (aguardando_terceiro de terceiro com data/dia como dependência e sem "Em paralelo:"); modo `observar` (padrão), `bloquear`, `off` | `/root/.openclaw/extensions/isis-search-before-ask/index.js` | `c9f9fefbd0735b2bceaefd39ff462037cd72900971de32fde2903679bdbcae69` |
| B | Arquivo de modo | `/root/.openclaw/workspace/state/isis_lookup/modo_dependencia` (conteúdo `observar`) | `3177a29a80827364323d6b8fc9c6ccbfc82c869585aa8ffeb6e778fe177e4a85` |
| D | Reavaliador leve: "dependência complementar não é bloqueio; não rebaixe passo independente a apenas Aguardar" | `/root/isis-task-panel/app/main.py` | `f60d475e3832a0f269f45c9b9eaa7a95c5b810cc2248246bd8660b449cfeb604` |

Backup (hashes iguais à produção antes da mudança) e rollback: `/root/.openclaw/_backups_seguros/causa-raiz-alysson-20261130/` (`SHA256SUMS.txt`, `ROLLBACK.sh`). Staging, patch com âncoras exatas (`aplicar.py`), testes e saídas: `/root/.openclaw/homologacao/causa-raiz-alysson-20261130/`.

Serviços: painel (`isis-task-panel`) reiniciado e ativo (leitura de tarefa pelo conector confirmada). Gateway: **reiniciado às 18:41:20 BRT por ordem expressa do Valmont** (a trava recusou com 47 min no ar; foi usado o arquivo `state/gateway_restart_forcar`, previsto pela própria trava, que expira em 15 min). `healthz` 200 às 18:44; `plugin_loaded` v1.1.0 (pid 758428, 21:43:37Z) com `index.js` sha `c9f9fefb...`. `isis_lookup.py` e as regras valem sem reinício (lookup é chamado por processo novo; regras em sessões novas).

## Testes executados (resultados reais)

- **T1 lookup (RAM, sem gravar):** caso real `Residencial Amarillis`: antes 0, depois 6 trechos; `Amarilis`: 6 e 6. Regressão com as 49 consultas distintas de hoje (`audit.jsonl`): conjunto mudou em 2; **0 perderam algum achado antigo**; uma ganhou 7 achados (consulta com termos de grafia dobrada).
- **T1c produção (CLI, leitura):** `isis_lookup "mudança condomínio orientações procedimento" --entity "Residencial Amarillis"` => `found: True`, memória 7, Ísis Control 8, WhatsApp 5, documentos 17.
- **T2 plugin (harness isolado, `node`, auditoria em arquivo de teste):** 12/12 aprovados: caso real registra evento e não bloqueia; "Em paralelo:" => `semParalelo=false`; dono e agente isolado sem evento; outros status e `list` sem evento; modo `off`; modo `bloquear` bloqueia 2x e libera na 3ª; sem arquivo de modo = observar; guarda original da #2266 continua bloqueando (plugin antigo e novo).
- Sintaxe: `node --check` do plugin; `ast.parse` de `main.py` e `isis_lookup.py`.
- Guarda de markdown: único alerta é o preexistente "TOOLS.md ausente"; `AGENTS.md` íntegro.

## Não executado ou fora do que foi feito (honestidade)

- **Ablação comportamental com o modelo (Fase 0): NÃO executada.** Rodar `openclaw agent --local` gravaria sessão e chamaria `isis_control` reais; não há como isolar com segurança aqui. Foi feita apenas a ablação determinística dos componentes (T1, T2). Desenho permanece na seção 10.2 do relatório de causa raiz.
- **Alt. D parcial:** só o texto do reavaliador. Não foram feitos: exigência de ação independente no estado `aguardando_terceiro` e revisão ativa no vencimento.
- **Cobertura do vigia para moradores:** não alterada (exige mudança de código em `isis_sem_retorno.py`).
- **`DOC_DIRS` (pasta `amarilis_documentos`) deliberadamente NÃO incluído:** o lookup também atende terceiros e a pasta tem a lista de pendências jurídicas do condomínio; ampliar fontes sem filtro por contato arrisca vazamento.
- O guarda B está em **observar**: não bloqueia nada.

## Observação e promoção

Revisar por ≥ 24 h `state/isis_lookup/audit.jsonl` (evento `dependency_nonessential_observed`; `compl:true` e `semParalelo:true` = teria bloqueado). Promover com `echo bloquear > .../modo_dependencia` só se todo caso sinalizado for realmente indevido. Rollback imediato do guarda: `echo off > .../modo_dependencia`; rollback total: `ROLLBACK.sh` e reiniciar gateway e painel.
