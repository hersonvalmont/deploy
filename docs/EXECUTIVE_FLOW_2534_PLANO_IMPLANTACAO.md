# Plano de implantacao reversivel da exclusividade (tarefa 2534) - candidata final para auditoria GPT

Status: PLANO E KIT PRONTOS, NADA EXECUTADO. Cada fase exige token de fase assinado pela raiz externa do Valmont. Preservados: R1, bloqueio de mensagens de teste a terceiros, vetos, HOLD vigente, alcadas, flags, sem gasto. Nenhuma mensagem e enviada em nenhuma fase.

## 0. Fatos (somente leitura, 10/12/2026)
- Gateway de producao: `openclaw-gateway.service`, unidade de USUARIO, PID 1782381, porta 18789. Plugins em `/root/.openclaw/extensions`; ganchos `message_sending` e `reply_payload_sending` cancelam com `{cancel:true}`. Ativar plugin novo exige reiniciar o gateway (trava de 1 por hora). O PID 3833073 e container de homologacao isolado, fora do plano.
- ack_rapido, dm_complement e delegation executam hoje os ORIGINAIS (sha 49a0869a, 07cb38b1, 7f97409d). Enquanto for assim, as atestacoes das copias nao casam e a admissao fica fechada.

## 1. Raiz de confianca (independente do agente com root)
Quem tem root na VPS pode alterar arquivos e verificadores locais. Por isso a autorizacao nao depende de permissao de arquivo, e sim de assinatura Ed25519 de uma chave RAIZ gerada e guardada pelo Valmont fora da VPS (a privada nunca entra aqui).
1. Cerimonia (no computador do Valmont): `python -m isis_exec_flow_pilot.trustroot keygen --out-dir <cofre>`; a impressao digital impressa e confirmada por ele no chat e registrada na tarefa. So a publica vai para o pacote (`chaves/`).
2. Token de FASE: `trustroot sign-phase --private <priv> --phase X --manifest-sha256 <sha do pacote> --valid-until <epoch> --out tokenX.json`. O kit recusa aplicar sem token valido para a fase, para o manifesto exato de artefatos e dentro da validade.
3. Token de ATIVACAO do piloto: `trustroot sign-activation` amarra o digest do escopo inteiro (rota, tarefa, janela, aliases, exclusividade, fixacao de chaves, hash das atestacoes, consentimento), o hash do codigo do piloto e do nucleo, validade e a impressao digital da raiz. A admissao (`REQUIRE_ROOT`, padrao ligado) fecha sem ele.
4. Auditoria externa: `trustroot audit --scope S --root-fingerprint <valor que o Valmont confirmou>` roda a partir de um checkout limpo do repositorio e falha se a raiz instalada for outra, se o token nao validar ou se escopo/codigo divergirem.
Limite assumido (provado em teste R06): o root da VPS pode trocar a chave publica da raiz e o verificador local; isso nao produz uma autorizacao da raiz legitima e e DETECTADO pela auditoria externa. Atestacoes dos processadores seguem assinadas por chave propria, tambem fora da VPS, com fixacao sha256 obrigatoria.

## 2. Kit de execucao (`python -m isis_exec_flow_pilot.deploykit plan|apply|rollback --phase X --artifacts <pacote> --root-pem <pem> --root-fingerprint <fpr> --token <tokenX.json>`)
Padrao `plan`: nada muda. `apply`: token + backup previo + aceite medido + rollback automatico se o aceite falhar. O pacote vem de `patcher.build` sobre copias somente leitura dos originais, mais `chaves/`.

| Fase | O que faz | Criterio de aceite | Rollback |
|---|---|---|---|
| A | Backup com SHA256SUMS dos 3 processadores, openclaw.json e lista de extensoes | hash do backup igual ao vivo; nada alterado | backup preservado |
| B | Instala raiz publica e chave de atestacao (root, 0444, diretorio 0755) e registra a fixacao sha256 | chaves protegidas (trust.py); impressao digital igual a da raiz que autorizou | remove as chaves instaladas |
| C | Um servico por vez: gate + copia com gancho (troca atomica), reinicia a unidade | hash EXECUTADO igual ao do manifesto, servico ativo, PID novo; pre-voo recusa se producao mudou desde o build | restaura do backup SO o que a fase trocou; nao sobrescreve mudanca posterior |
| D | Copia a pasta do plugin (so arquivos novos) e reinicia o gateway de usuario | arvore do plugin igual ao manifesto e mais antiga que o processo, PID novo, porta 18789 | remove a pasta e reinicia (a reversao passa pela trava, registrada) |
| E | Gera pedido de atestacao com o hash EFETIVO dos 4 pontos; atestacoes assinadas fora da VPS entram | `verify_attestations` devolve os 4 | remove atestacoes e pedido |
| F | Canario sintetico (JID inexistente): gate e plugin negam so ele, conversa livre e outro canal seguem | zero mensagens, zero residuos, nenhuma escrita no banco do WhatsApp | libera e apaga o registro |
Reversao rapida sem reiniciar: `cli rollback`/`liberar`; remover o registro (e os arquivos -wal/-shm) devolve tudo ao legado; remover a chave publica ou as atestacoes fecha a admissao.

## 3. Ordem de execucao e pontos de parada
Pre: Valmont confirma impressao digital da raiz e assina o token da fase. A, B, C (conferir servicos 5 min), D (so fora de horario de pico; trava de 1 reinicio por hora), E (pedido sai da VPS, assinatura volta), F. Cada fase termina em relatorio na tarefa #2534. Falha = rollback da fase e parada; nao se pula fase.

## 4. Riscos e mitigacoes
- Registro corrompido: WhatsApp falha fechado (cancela respostas); OUTROS canais nao dependem do registro (canal e identificado antes). O registro so existe durante a janela do piloto.
- Latencia: leitura sem cache, plugin aquecido no registro; WAL evita bloqueio entre leitor e escritor (medicao no parecer).
- Gateway: prova de carga em memoria limitada a mtime anterior ao inicio do processo.
- `before_tool_call` nao coberto; avaliar apos o canario ao vivo.
