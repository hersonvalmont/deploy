# @conducao: estilo do Valmont por interlocutor (21/12/2026)

Estado: **em produção**. Infraestrutura reaproveitada: coletor do WhatsApp (leitura), memória governada (`isis_memory_intelligence.py`), ponte MCP existente (`ler_conversa` e `memoria_governada`), catálogo de atalhos e protocolo `subagents/conducao-estilo.md`. Nenhum serviço, banco, atalho ou automação novo.

## O que faz
1. Com `@conducao` ativo, `ler_conversa` (página mais recente, interlocutor inequívoco) devolve `estilo_valmont`.
2. Mede **só** mensagens digitadas pelo Valmont num aparelho dele (fromMe, ID `[0-9A-F]{20}`, sem assinatura da Ísis, não encaminhada); mesma regra de `whatsapp-origem.js`. Rascunhos do @conducao e mensagens do gateway (`3EB0...`) ficam fora.
3. Perfil: tamanho (mediana e p90), pontuação, emoji, risada, abreviações x formas cheias, apelidos/vocativos (só em posição de tratamento), saudação, fechos, vocabulário, tom, 5 exemplos curtos sem números, links ou dados sensíveis.
4. Resumo compacto na memória governada: `kind=preference`, `entity=estilo_valmont:<chat_id>` (telefone real quando houver; o alias `@lid` é unido sozinho), `source=conducao-estilo`. Nova versão supera a anterior (`supersedes_id`) quando há 3 ou mais mensagens novas dele.
5. Incremental: contadores e cursor em `state/isis_conducao/estilo/<chave>.json`; as leituras seguintes só medem `id > cursor` (1ª leitura 0,5 a 1,1 s; seguintes cerca de 50 ms). Se o cache sumir, é reconstruído.
6. Correções de estilo: `memoria_governada acao=registrar entidade="estilo:<nome ou chat_id>" texto=... escopo=permanente|pontual`.
   - permanente: memória governada, `source=conducao-estilo-correcao`, sem duplicar.
   - pontual: `state/isis_conducao/estilo/ajustes_pontuais.jsonl`, vale na sessão atual por até 12 h.
   - sem escopo: infere (sempre, nunca, com ele é assim, daqui pra frente = permanente; o resto = pontual).
   - pontual repetido em 2 ocasiões (sessões ou dias diferentes) é promovido a permanente (reversível pelo id).
7. Prioridade na redação: ajuste da sessão > preferência permanente > perfil da pessoa > perfil geral.
8. Separação de papéis (regra 10 do catálogo e protocolo): a Ísis decide O QUE dizer e avisa em uma linha "Ísis:" antes do rascunho; o rascunho é só o texto, como ele escreveria.

## Preservado
Autoria (PIAD), R1 em 2 passos, envio só com OK, balões, isolamento, @fim, permissões: nenhum desses caminhos foi alterado. A mudança na ponte é aditiva (campo novo em `ler_conversa`, parâmetro opcional `escopo` e rota `estilo:` em `memoria_governada`; `acao=corrigir` por id e chamadas sem `estilo:` seguem iguais).

## Arquivos
| Onde | O quê |
|---|---|
| `src/isis_conducao_estilo.py` -> `/root/.openclaw/workspace/tools/` | módulo (CLI `perfil` / `corrigir`) |
| `patches/aplicar_conducao_estilo.py` | integração idempotente, âncoras verificadas, `node --check`, `--reverter` |
| `tests/test_conducao_estilo.py` -> `tools/` | 13 testes (autoria, incremental, alias, persistência, correções, CLI) |
| `/root/isis-mcp-bridge/whatsapp-read.js` | sha256 depois `0cb24739...` |
| `/root/isis-mcp-bridge/isis-poderes.js` | sha256 depois `45849da8...` |
| `config/isis_atalhos.json` (instrução do @conducao, itens 8 a 10) | sha256 depois `e2c325b5...` |
| `subagents/conducao-estilo.md` (seção "Estilo por pessoa") | sha256 depois `22c6b5a3...` |

Backup antes: `/root/.openclaw/_backups_seguros/conducao-estilo-20261221/` (`SHA256SUMS.txt`, inclui cópia do banco da memória governada) e `.bak-conducao-estilo` ao lado de cada alvo.

## Testes e validação
- Unitários: 13/13 OK localmente e na VPS com o CLI real da memória governada em cópia isolada (produção intocada durante os testes).
- E2E em cópia da ponte (cliente MCP em memória, memória temporária): 4 conversas reais, perfil, 2ª leitura sem reprocessar, página antiga sem estilo, correção permanente inferida, pontual, recuperação, interlocutor inexistente com erro claro.
- Regressão (`ISIS_SEM_ENVIO=1`), antes x depois idênticos: atalhos 0 falhas; isolamento 9/9; balões 4/4; anexos 7/7; R1 30/30; guarda de estilo 11/11; `test_isis_conducao` 4/5 com 1 falha **pré-existente** (`test_trava_de_destinatario_continua_valendo`, já falhava antes desta mudança).
- Produção, depois de reiniciar a ponte: `ler_conversa` (Kate) devolveu o perfil e gravou na memória (`db3d074e...`); `memoria_governada lembrar estilo:<chat>` recuperou o mesmo id, sem reprocessar. Nenhuma mensagem enviada.

## Limitações
- Heurística lexical: vocativo, tom e vocabulário são aproximações; amostra pequena (< 20) vale pouco (o perfil avisa a confiança).
- Só conta o que o coletor tem (cerca de 3 a 4 meses) e só mensagens de aparelho; WhatsApp Web do Valmont usa ID `3EB0` e fica fora, como já ocorre na classificação de autoria.
- Grupos: o perfil é do grupo como um todo. Nome ambíguo em `estilo:<nome>` pede o chat_id.
- Distinguir pontual x permanente depende de o modelo passar `escopo` ou da inferência por palavras; na dúvida, fica pontual.
- Clientes com sessão já aberta podem mostrar a descrição antiga das ferramentas até reconectar.
- O `@conducao` está ligado sem prazo (10 anos); por isso o ajuste pontual também expira em 12 h.

## Rollback
`python3 patches/aplicar_conducao_estilo.py --reverter` (restaura os 4 alvos) e reiniciar a ponte; ou copiar do backup conferindo `SHA256SUMS.txt`. Perfis já gravados podem ser invalidados por id (`isis_memory_intelligence.py invalidate <id> --reason ...`).
