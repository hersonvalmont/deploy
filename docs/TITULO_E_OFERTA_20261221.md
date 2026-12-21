# Título "assessora executiva" e regra R-OFERTA (21/12/2026)

Caso: Guilherme (Administradora Singular) mandou áudio para entregar um brinde. A Ísis respondeu
"Aqui é a Ísis, assessora do Herson. [...] Posso combinar essa entrega com você."

## Causa
- A regra de número desconhecido (`tools/isis_pedido_terceiro.py`) mandava literalmente "assessora do Herson".
- "Assessora do..." sem "executiva" aparecia em prompts, regras e modelos de recado.
- Nenhuma trava barrava frase que decide pela pessoa ("Posso combinar X com você.").

## O que mudou na VPS
1. Título "assessora executiva" em todas as regras, prompts e modelos (19 arquivos).
2. Trava de saída `tituloEOferta()` em `extensions/isis-whatsapp-output-guard/sanitizer.mjs`,
   aplicada em `message_sending` e `reply_payload_sending`:
   - "assessora do/da/dele" vira "assessora executiva do/da/dele";
   - "Posso combinar/agendar/marcar/acertar X com você." vira "Quer combinar X comigo?"
     (ou "Se quiser, eu combino X com você." quando a mensagem já tem outra pergunta).
3. Regra R-OFERTA (em `memory/rules/atendimento-unificado.md`, `AGENTS.md`, `whatsapp-comportamento*.md`,
   `indisponivel.mjs`): logística = um horário concreto tirado da agenda real, e a pessoa ajusta;
   decisão do Valmont = oferecer o recado anotado. Uma pergunta só. Nunca confirmar endereço a número desconhecido.
4. Nome do Valmont = o mesmo que a pessoa usou (Herson/Erson/Erso = Herson; sem pista = Valmont).
   A regra "Valmont sempre" de 23/11/2026 foi marcada como substituída.

## Testes
- `test-titulo-oferta.mjs`: 9/9 PASS. `isis_voz_valmont_guard.py teste`: 0 falhas.
  `test-continuity-v2.mjs`: 30 OK. `test-r11.mjs`: PASS.
- `test.mjs` e `test-envio.mjs` da extensão já falhavam antes da mudança (o mesmo erro no backup).

## Reverter
`tar xzf /root/.openclaw/_backups_seguros/assessora-executiva-20261221/originais.tgz -C /root/.openclaw`
e reiniciar o gateway.

## Atualização dos testes antigos (21/12/2026)
- `test.mjs`: fixa as chaves de assinatura por variável de ambiente (sem depender do estado da VPS)
  e cobre os dois modos: legado ("🟣 **Ísis:**") e novo ("Ísis Prado", com respiros), mais a continuação
  em "bordas" e 3 casos de título e oferta.
- `test-envio.mjs`: cria sozinho a pasta de dados (rota confirmada de teste e trava de destinatário falsa)
  e apaga no fim. Antes exigia um diretório como argumento.
- Resultado: test, test-envio, test-r11, test-titulo-oferta e test-financeiro, todos PASS.
- Só os testes mudaram; nenhum código de produção. Backup: `/root/.openclaw/_backups_seguros/testes-output-guard-20261221/`.
