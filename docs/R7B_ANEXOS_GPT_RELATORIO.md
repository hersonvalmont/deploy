# R7b anexos GPT - tarefa #2387 (07/12/2026)

Estado: corrigido e homologado em STAGE. NAO implantado (relatorio de manutencao: fase BLOQUEADA, restart_authorized=false, janela=null).

## Causa
`enviar_arquivo_whatsapp` (isis-poderes.js) nunca encaminhava `--conversa-lida`; o guard R7b barrava midia em conversa ativa (<20 min) mesmo apos ler o historico. O texto (whatsapp-read.js) passa a flag sem prova.

## Correcao (sem bypass)
- `leitura-prova.js` (novo): prova servidora em memoria. `ler_conversa` so registra quando a pagina chega ate a mensagem mais nova (nao vale `antes_de_id` nem leitura parcial).
- `enviar_arquivo_whatsapp` passa `--conversa-lida` apenas com prova valida: mesmos chats, TTL 10 min, nenhuma mensagem nova ou enviada depois da leitura. Revalidada na previa e na confirmacao. Sem prova, comportamento anterior (guard barra). Grupos fora do escopo.
- Sem parametro afirmavel pelo modelo, sem variavel de ambiente de bypass. `aprovacao_id` (R1), R7a, R9, `isis_enviar_whatsapp.py` e `isis_destinatario_guard.py` inalterados (cmp com backup).
- Catalogo: `tools/list` vivo na VPS ja expoe `aprovacao_id` (regex 32 hex). O cache do GPT precisa ser atualizado no conector do ChatGPT pelo administrador.

## Evidencias
- Backup: /root/.openclaw/_backups_seguros/r7b-anexos-20261207-010955 (41 arquivos, SHA256SUMS.txt)
- Stage: /root/isis-mcp-bridge-stage-r7b-20261207-010955 (diff r7b.diff, STAGE_SHA256.txt, DEPLOY_R7B.sh e ROLLBACK_R7B.sh nao executados)
- Novos: 27/27 (13 unitarios, 8 adaptador com transporte simulado, 4 integracao ler_conversa com banco fixture)
- Regressao: JS test-r1-mcp-midia 9/9; Python direct_receipt 3, aprovacao_literal 5, integridade_v1 6, conducao 30 (ISIS_SEM_ENVIO=1)
- Producao intacta; nenhum envio, reenvio ou contato com a Ivaneide; sem reinicio.

## Pendente
1. Janela autorizada (LIBERADA, restart, HOLD, 4/4) para rodar DEPLOY_R7B.sh e recarregar a ponte uma vez.
2. Atualizar o conector no ChatGPT.
3. Homologacao ponta a ponta em envio legitimo aprovado pelo titular.

## Contraponto e limites
A prova cobre chat privado e vale na memoria do processo: recarregar a ponte exige reler. Ler pelo telefone/nome registra todos os chats do contato; ler por um jid isolado nao basta quando ha @lid e @s.whatsapp.net (fail-closed). Continuidade do assunto da legenda segue sob o OK humano da etapa R1.
