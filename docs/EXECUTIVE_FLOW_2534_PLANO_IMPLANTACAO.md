# Plano de implantacao reversivel da exclusividade (tarefa 2534) - para auditoria GPT

Status: PLANO. Nada deste plano foi executado. Cada fase exige autorizacao expressa do Valmont no chat. Preservados: R1, bloqueio de mensagens de teste a terceiros, vetos, HOLD vigente, alcadas, sem gasto.

## 0. Fatos levantados (somente leitura, 10/12/2026)
- Gateway de producao: `openclaw-gateway.service`, unidade de USUARIO (user@0), PID 1782381, `node .../openclaw/dist/index.js gateway --port 18789`, iniciado 04:00 de hoje (nao por esta rodada). Descobre plugins em `/root/.openclaw/extensions` (e `plugins.load.paths`). Ativacao de plugin novo exige reinicio do gateway.
- O processo `openclaw-gateway` PID 3833073 e outro: container `paos-homologacao-nativa` (net=none, mount de homologacao). Nao e producao e nao entra no plano.
- Ponto de interceptacao: ganchos `message_sending` e `reply_payload_sending` (retorno `{cancel:true}`), o mesmo contrato ja usado por `isis-whatsapp-addressee-silence-hard-guard`.
- ack_rapido, dm_complement e delegation rodam hoje os ORIGINAIS (sha 49a0869a, 07cb38b1, 7f97409d): as atestacoes das copias com gancho nao casam ate o deploy, e a admissao continua fechada. Comportamento correto.

## 1. Fases (cada uma com backup, teste e rollback)
| Fase | Acao | Reinicio | Rollback |
|---|---|---|---|
| A | Backup em `/root/.openclaw/_backups_seguros/exclusividade-2534-<data>`: os 3 processadores, `openclaw.json`, lista e hash da pasta `extensions`. Conferir sha256 | nao | nada a desfazer |
| B | Cerimonia da chave: par Ed25519 gerado FORA da VPS e do agente; so a chave publica entra (`root:root 0444`, diretorio `root 0755`); sha256 da publica registrado na tarefa e em `key_pins` do escopo | nao | remover a chave publica: toda atestacao deixa de valer |
| C | Instalar `isis_exclusivity_gate.py` e as 3 copias com gancho (mv atomico, backup A) | 1 servico por vez: isis-ack-rapido, isis-dm-complement, isis-delegation | restaurar o original do backup A e reiniciar o servico; sha256 conferido |
| D | Copiar `isis-exclusivity-pilot-guard/` para `extensions` (so arquivos novos; nenhum plugin existente alterado) | gateway (respeitando a trava de 1 por hora e o watchdog) | remover a pasta do plugin e reiniciar o gateway |
| E | Assinar (fora do agente) as atestacoes com o sha256 EFETIVO lido por `executed.effective_hashes` (servicos e arvore do plugin) | nao | apagar o arquivo de atestacoes |
| F | Canario sintetico: concessao num JID sintetico; conferir os 4 pontos pulando; liberar | nao | `liberar` / remover o registro |
| G | Piloto autorizado (R1 e escopo de 30 min como ja aprovados em outras rodadas) | nao | `rollback` do piloto, automatico ao fim |

## 2. Reversao rapida (segundos, sem reiniciar)
1. `cli rollback` ou `liberar`: devolve a concessao, apaga `pilot_fences.json`, fecha o escopo.
2. Remover o arquivo do registro: gate, plugin e copias voltam ao comportamento legado.
3. Remover a chave publica ou o arquivo de atestacoes: a admissao fecha.
Reversao completa (minutos): fases D, C em ordem inversa a partir do backup A.

## 3. Criterios de aceite por fase
- C: `sha256` do arquivo executado (lido por /proc e pela unidade) igual ao da copia; servicos ativos; log sem erro; conversa sem registro processa igual.
- D: gateway voltou com health ok; hooks registrados; mensagem de conversa sem concessao segue normal; com concessao sintetica o envio e cancelado e auditado.
- E: `verified_attestations` devolve os 6 processadores; `reasons()` vazio num escopo sintetico.

## 4. Riscos e mitigacoes
- Registro corrompido ou travado: o plugin cancela TODA resposta WhatsApp (falha fechada). Mitigacao: o registro so existe durante a janela do piloto; remover o arquivo restaura o legado; monitorar `auditFile`.
- Escritas em rajada atrasam leituras ate 250 ms e negam (medido); concessoes so mudam em claim e release.
- Rotas que ja contornaram `message_sending` no passado (nota do plugin existente): este plugin NAO cobre `before_tool_call`; incluir so apos revisao ao vivo.
- Contencao do gateway no chat do titular depende do gancho ativo; sem ele a admissao exige `selfChatMode=false`.
- Atestacao do gateway comprova o conteudo da pasta e que nada mudou depois do inicio do processo; nao prova qual arquivo o Node carregou em memoria (limite aceito, mitigado por mtime menor que o inicio).

## 5. Fora do plano
Nao altera R1, bloqueio de teste a terceiros, vetos, HOLD #2387, flags, alcadas ou qualquer tarefa de negocio.
