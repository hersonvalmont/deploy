# Ísis Attention Center V1.0 - relatório de homologação (11/12/2026)
Estado: **homologado em staging; NADA implantado em produção; nenhuma notificação real enviada; nenhum app Pushover cadastrado.** Produção verificada intacta (`isis_alerta_critico.py` sha256 `a76485b7...f9026`, sem `isis_atencao.py`, log e pendentes inalterados).

## 1. Reaproveitado
`isis_alerta_critico.enviar` (ponto único de saída, ~35 chamadores), `apps` por token já previsto no config, `isis_politica_alertas.tecnico` (silêncio de incidente técnico), recibos/Ciente (`pendentes.json`, `conferir_ciente`), prioridades 0/1/2 e retry/expire, `isis_decisao_rapida` (link assinado do Control, mantido como fallback). Nenhum motor, agendador, banco ou protocolo novo. Arquitetura B (#2256), PAOS, Commitment Control, Executive Flow, P04, Anti-Limbo e Foresight não foram tocados.

## 2. Alterado (e por quê)
| Item | O quê | Por quê |
|---|---|---|
| `src/isis_atencao.py` (novo, ~140 linhas) | classifica por necessidade de atenção (critico/preciso/info), referência opaca `AT-XXXXXXXX`, estados enviado>ciente>decidido>delegado>resolvido, modo off/observar/ativo | camada única, sem estado novo além de `state/isis_atencao/{modo,refs.json,log.jsonl}` |
| patch em `isis_alerta_critico.py` (3 âncoras, +7 linhas) | gancho em `enviar` (try/except, modo off = nada muda); grava `app` no pendente; `conferir_ciente` usa o token do app do envio | sem o 3º ponto, o Ciente de críticos em app próprio não seria detectado e geraria falso "sem ciente" no Telegram |
## 3. Preservado
Prioridade 2 nunca rebaixada (retry/expire/som intactos); prioridade >=1 nunca vira silenciosa; `tecnico()` continua sem envio; configs `ativo/tarefas/atualizacoes/cobranca` respeitadas; falha do módulo nunca derruba o envio; alçadas e autorizações não são tocadas (a referência só LÊ contexto e registra estado).

## 4. Testes
- `tests/test_atencao_v1.py`: **27/27 OK, 5 execuções seguidas** (rede simulada, estado em diretório temporário). Cobrem: regressão modo off (payload idêntico com/sem patch), invariantes de prioridade, 3 modos, token do app novo vs geral, URL GPT sem dado sensível (título, valor, corpo, id), fallback Control, limite de 1000 caracteres, dedup de referência, transições de estado (resolvido exige evidência), expiração, patch idempotente/reversível/aborta se âncora mudou, Ciente por app.
- Regressão dos 6 testes pré-existentes que importam o AC (cópia, rede bloqueada): resultados **idênticos antes e depois** (alerta_porta 16 OK, bloqueio_alerta 4 OK, pushover_sair 1 OK, pushover_sistema 10 OK; falhas pré-existentes em `politica_alertas` 3 e `pessoas_confirmar` 1, não tratadas).
- Reclassificação das 2.102 notificações reais do log: **critico 432, preciso 190, info 1.480; 0 violações dos invariantes.** 1.076 (51%) eram "Nova tarefa" e passam a informativo silencioso.

## 5. Demonstração (simulada)
🔴 `🚗 Hora de sair: Reunião` [Resolver com Ísis] prio 2, repete até Ciente. 🟠 `Pix preparado` [Revisar Pix com Ísis] prio 1. 🔵 `Nova tarefa #2531: ...` [Resolver com Ísis] prio -1, silenciosa. Toque abre `chatgpt.com/?q=Resolver com Ísis: referência AT-20D11B77 (Ísis Attention Center)`; o Control segue na última linha da mensagem.

## 6. Limitações e riscos (não declarados como resolvidos)
1. **Não validado pelo Pushover real** (exige envio real e Valmont no iPhone): clique no link `chatgpt.com/?q=` a partir do Pushover e se o URL do fallback na mensagem fica tocável.
2. **Os 3 apps não existem** (`apps` está vazio hoje). Até serem cadastrados no Pushover e os tokens postos em `apps.critico/preciso/info`, o modo ativo usa o token geral e diferencia por prefixo 🔴🟠🔵 no título.
3. **O GPT ainda não consegue resolver `AT-...`**: `resolver()` existe e é testado, mas falta expô-lo no conector (função `painel_*` ou ferramenta). Sem isso, a ação contextual deve ficar desligada (`acao_gpt` padrão false).
4. **Inteligência executiva (item 3 do escopo) NÃO foi construída aqui**: cruzar tarefas/conversas/agenda para compromissos esquecidos e propor resolução continua com Commitment Control #2449, Executive Flow #2532 e P04. Esta entrega é a camada de apresentação e rastreio deles; religá-los à nova classificação exige ler esses componentes e é o próximo passo, sem criar motor novo.
5. Classificação por prefixo de chave: chaves novas caem em `info` (prio<=0) ou `preciso` (prio 1) por padrão. Casos a calibrar: `pessoas-confirmar` (prio 2, hoje crítico por invariante), `sair` (aparece como crítico e preciso).
6. Envio incerto (timeout após postar) não é detectado no AC: não alterado; chamadores como `isis_pushover_tarefas` recolocam na fila.

## 7. Rollback
Imediato: `echo off > state/isis_atencao/modo` (ou ausência do arquivo). Código: `python3 aplicar_atencao_v1.py .../isis_alerta_critico.py --reverter` (restaura `.bak-atencao-v1`) e remover `isis_atencao.py`. Backup e hashes: `/root/.openclaw/homologacao/atencao-v1-20261211/backup/SHA256SUMS.txt`.

## 8. Próximo passo
1. Valmont cadastra os 3 apps no Pushover e entrega os tokens por `request_credential`/config (ou aprova uso do token geral).
2. Autorizar implantação em `observar` (copia módulo + patch, sem reiniciar o gateway; serviços que importam o AC pegam no próximo ciclo) por 7 dias para conferir a distribuição.
3. Um envio real único de teste (autorização específica) para validar o link no Pushover; depois `ativo`.
4. Expor `resolver()` no conector e só então `acao_gpt: true`.
5. Religar P04/Commitment Control/Executive Flow à classificação (item 4 acima).
VPS: `/root/.openclaw/homologacao/atencao-v1-20261211/{backup,pkg,regressao}`.
