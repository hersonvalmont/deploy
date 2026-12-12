# R1 mídia no MCP da Ísis: diagnóstico, correção e homologação

Data: 12/12/2026. Tarefa de origem: #2535 (anexo 1368). Frente R1: #2387.
Estado: corrigido e homologado no servidor. Falta uma etapa no cliente: atualizar o conector no ChatGPT (seção 8).

## 1. Resumo

| Item | Resultado |
|---|---|
| Sintoma | No ChatGPT, a prévia nativa foi registrada (`0ad6eb21…`, 11:44, guia DAS da Elane, anexo 1368). A confirmação foi barrada com "ID da prévia nativa obrigatório", porque o modelo não tinha o campo `aprovacao_id` |
| Ponte x executor | Nunca divergiram. Desde 07/12 o `tools/list` da ponte expõe `aprovacao_id` (string, regex `^[a-f0-9]{32}$`) em `enviar_arquivo_whatsapp` e `enviar_arquivo_whatsapp_v2`. O handler e o executor exigem o ID |
| Divergência real | Entre o catálogo servido e o catálogo que o ChatGPT usa. O ChatGPT ficou preso no catálogo de 01/12 08:29, anterior ao `aprovacao_id` e ao `_v2` |
| Causa raiz | Em 01/12 ~23:01 a publicação da agenda v2 colocou `z.tuple` em `agenda_criar_evento` e `agenda_editar_evento`. Isso gera `items` em forma de lista (tupla), que não é JSON Schema 2020-12 e não é aceito no schema de funções da OpenAI. Desde então, nenhuma atualização do catálogo do conector principal pegou no ChatGPT |
| Correção | A tupla virou uma lista de exatamente 4 strings, com o mesmo contrato. O erro de ID ausente ganhou um campo `diagnostico`. Nenhuma trava R1 foi alterada |
| Catálogo ao vivo | 0 schemas não conformes em 122 (92 no principal, 30 no WhatsApp). Antes eram 2 |
| Testes | Ao vivo 11/11; backend R1 novo 7/7; JS 9/9, 4/4 e 27/27; suítes R1 Python 19/20 (a falha é antiga e não tem relação com isto). Nenhum envio real |

## 2. Evidências do diagnóstico

1. Catálogo servido (cliente simulado `openai-mcp`, 12/12 ~11:50): `enviar_arquivo_whatsapp` e `_v2` declaram `aprovacao_id`. `required` = destino, legenda, confirmado.
2. O ChatGPT não relista o catálogo a cada conversa. No log da ponte (06/12 a 12/12) houve cerca de 8 mil conexões `openai-mcp` e só 23 chamadas `tools/list`, em rajadas (atualizações manuais).
3. Linha do tempo das listagens do ChatGPT no conector principal:
   - 01/12 11:29 UTC: 91 ferramentas, sem tupla. É o último catálogo aceito.
   - 01/12 ~23:01 local: a tupla entra (backups `agenda-publicacao-v2-20261201`: `original` sem tupla, `pre-homologacao` e `candidate` com tupla).
   - 07/12 de madrugada (UTC): o R1 de mídia (`aprovacao_id`) entra no ar; o backup anterior à mudança é `r1-mcp-midia-20261206-212529` (06/12 21:25 local).
   - 07/12 03:15 UTC: listagem com 91 ferramentas (já com tupla). A confirmação seguinte do ChatGPT continuou sem ID.
   - 07/12 ~04:19 UTC: entra o alias `_v2` (backup anterior `mcp-media-v2-20261207-011604`, 01:16 local). As listagens de 04:33 a 05:49 UTC tinham 92 ferramentas (com tupla). O ChatGPT nunca chamou `_v2`.
4. Na mesma atualização de 07/12 03:15 UTC o ChatGPT listou o conector WhatsApp (30 ferramentas, sem tupla). Esse catálogo pegou: hoje às 11:35 e 11:38 o ChatGPT confirmou envios de texto R1 pelo `enviar_mensagem` usando `aprovacao_id`. Ou seja, o ChatGPT consegue mandar o campo quando o catálogo dele o tem.
5. Validação formal com o metaschema JSON Schema 2020-12 (Ajv 8.20):
   - Antes: principal com 2 não conformes, ambos `agenda_*` com `items` em tupla; WhatsApp com 0.
   - Depois: 0 e 0.
6. Desde 07/12, toda confirmação de arquivo bem-sucedida veio de sessão do Claude. As 3 tentativas de confirmação do ChatGPT (07/12 duas vezes e 12/12 11:4x) morreram em 0 ms na trava da ponte, sem ID, antes de baixar o arquivo ou chamar o executor. Nada foi enviado.

Limite do diagnóstico: o estado interno do ChatGPT não é observável pelo servidor. A causa no ChatGPT é inferida por evidência circunstancial forte (itens 3 a 5). A confirmação final é a checagem da seção 8.

## 3. Mudança (arquivo `/root/isis-mcp-bridge/isis-poderes.js`)

```diff
-const VIZINHOS_PLANO = z.array(z.object({id:...,assinatura:z.tuple([z.string(),z.string(),z.string(),z.string()]),transicao_interna_confirmada:z.literal(true)})).max(20).optional();
+const ASSINATURA_4 = z.array(z.string()).length(4);
+const VIZINHOS_PLANO = z.array(z.object({id:...,assinatura:ASSINATURA_4,transicao_interna_confirmada:z.literal(true)})).max(20).optional();
...
-assinatura_original: z.tuple([z.string(),z.string(),z.string(),z.string()]).optional()
+assinatura_original: ASSINATURA_4.optional()
...
 if (confirmado && !/^[a-f0-9]{32}$/.test(aprovacao_id || "")) return falha({ enviado: false, codigo: "R1_PREVIA_NATIVA", erro: "R1: ID da prévia nativa obrigatório; nada enviado.",
+  diagnostico: "aprovacao_id não chegou nesta chamada. Se o catálogo ... não mostra o campo aprovacao_id, o conector está com catálogo antigo: atualize o conector ... Não use outra rota." });
```

- JSON gerado para `assinatura`: `{"type":"array","items":{"type":"string"},"minItems":4,"maxItems":4}`. O handler segue fazendo `JSON.stringify` da mesma lista de 4 strings para o Python, então o contrato não muda.
- Diff completo: `reports/r1-homologacao-20261212/isis-poderes.diff` (VPS) e `patches/r1_schema_tupla.diff` (repositório).
- Implantação: só a ponte foi reiniciada (pm2, 12:04:45, sem envio em andamento). O gateway, o coletor e o painel não foram tocados.

## 4. Testes

### 4.1 Ao vivo, pela ponte real (12/12 12:06), sem envio

Condições: destino = o próprio Valmont, sem tarefa (não aciona o alerta de vínculo no Telegram), PDF técnico `reports/r1-homologacao-20261212/R1_TESTE_HOMOLOGACAO_NAO_ENVIAR.pdf`. Nenhuma chamada `confirmado=true` usou a combinação válida.

| Caso | Esperado | Resultado |
|---|---|---|
| A. Confirmação sem `aprovacao_id` | Bloqueio na ponte, sem executor, com diagnóstico | PASSOU (3 ms) |
| B. `aprovacao_id` malformado | Recusa no schema (regex) | PASSOU (-32602) |
| C. Prévia pela `_v2` | REGISTRADA, ID de 32 hex, SHA-256 igual ao do arquivo | PASSOU |
| C2. Prévia repetida pela ferramenta original | Mesmo ID, sem versão paralela | PASSOU |
| D. ID inexistente | Executor recusa, `nada_enviado` | PASSOU |
| E. Aprovação expirada (`c2ffec8f…`, de 10/12) | Executor recusa, `nada_enviado` | PASSOU |
| F. Aprovação reutilizada (`697553a8…`, já consumida) | Executor recusa, `nada_enviado` | PASSOU |
| G. ID válido com legenda divergente | Executor recusa; a prévia continua não consumida | PASSOU |
| H. ID válido com arquivo adulterado (SHA-256 mudou) | Executor recusa, `nada_enviado` | PASSOU |
| I. Texto: prévia pelo `enviar_mensagem` | Prévia com `r1_aprovacao_id` | PASSOU |
| J. Texto: confirmação sem ID | Bloqueio na ponte | PASSOU |

Log do executor: 8 linhas novas. São 3 prévias simuladas e 5 recusas `R1_PREVIA_NATIVA` com `nada_enviado`, nenhuma com `message_id` ou `enviado_ao_gateway`. `algum_envio_real=false`.

Vínculo com a tarefa, no fluxo real de hoje: às 11:39 e 11:40 a trava "CONTATO NÃO VINCULADO À TAREFA #2535" barrou duas prévias da guia da Elane, com nada enviado. A prévia só foi registrada às 11:44:23, depois de o Valmont vincular o contato à tarefa (11:44:13).

A prévia técnica `d58a5189…` nunca foi confirmada, está presa ao hash original (o arquivo foi adulterado de propósito) e expira às 12:36.

### 4.2 Backend R1 isolado: `tools/test_r1_midia_homologacao.py`, 7/7

Bancos temporários, transporte e provedor simulados:

- aprovação válida: consumo único e `claimed`;
- expirada: 1801 s;
- divergente: destino, tarefa, sem tarefa, legenda, bytes e nome; tentativas divergentes não consomem a prévia certa;
- reutilizada: a prévia consumida não renasce;
- SHA-256: troca de bytes depois da prévia; recibo com `DIVERGENCIA_ARQUIVO`;
- destinatário: `+DDI` e JID equivalem; grafia sem o 9 e grupo são recusados;
- transporte: só roda com aprovação consumida e do mesmo destino; legenda diferente do manifesto é barrada; o envio válido acontece uma vez só, com `INTEGRO_ENTREGUE` simulado; repetir não gera segundo transporte.

### 4.3 Ponte, offline: `testes/test-r1-schema-catalogo.js`, 4/4

- Conformidade 2020-12 de todo o módulo, sem tupla, usando o mesmo conversor do SDK.
- Contrato da agenda: exatamente 4 strings.
- `aprovacao_id` nas duas versões, com o mesmo executor.
- Sem ID não há download nem executor.

Teste vermelho/verde: contra o código anterior falha em 3 de 4; contra o atual passa em 4 de 4.

### 4.4 Regressão

| Suíte | Antes | Depois |
|---|---|---|
| `test-r1-mcp-midia.js` | 9/9 | 9/9 |
| `test-r7b-leitura.js` | 27/27 | 27/27 |
| 20 suítes R1 Python | 19/20 | 19/20, mais a nova 7/7 |
| `test_r1_remaining` | falha | falha |

A falha de `test_r1_remaining` é antiga: o mock de `isis_foto_check` não aceita o parâmetro `preflight_rosto`. Não tem relação com isto e não foi mexida.

## 5. Travas R1 preservadas

- O ID continua obrigatório na confirmação (na ponte e no executor). Não existe resolução automática de ID nem rota alternativa.
- A prévia continua vinculada a destino canônico, tarefa e manifesto (texto, SHA-256 do arquivo, nome, menções e citação), com validade de 30 min e consumo único atômico.
- Arquivo alterado depois da prévia: recusa. Legenda alterada: recusa. Aprovação de outro destino ou tarefa: recusa.
- O transporte só acontece com aprovação consumida, reserva e claim únicos, sem fallback; resultado incerto não é reenviado.
- R7b (prova servidora de conversa lida), destinatário, vínculo contato-tarefa, recusados e "nunca falar" não foram tocados.

## 6. Riscos, limites e contrapontos

1. A causa no ChatGPT é inferida. Se, depois da atualização, o ChatGPT ainda não mostrar `aprovacao_id`, as próximas hipóteses são:
   - conector de workspace (ChatGPT Business) que precisa ser republicado pelo administrador;
   - tratamento próprio de ferramentas com `openai/fileParams`.

   Nesse caso, não afrouxar a trava. O próximo passo seria um alias sem `fileParams` para anexos de tarefa, com o mesmo executor.
2. Não recomendado como contorno: mandar arquivo pelo `enviar_mensagem` + `caminho` do conector WhatsApp. Esse caminho passa `--conversa-lida` sem a prova servidora da R7b, o que é mais fraco que a ferramenta principal.
3. Grafia diferente do número entre prévia e confirmação (com ou sem o 9) é recusada (fail-closed). A confirmação precisa repetir o destino exatamente como na prévia.
4. A prévia real da Elane (`0ad6eb21…`) expirou às 12:14:23 sem consumo (conferido no banco às 12:14:51). No log do executor, as linhas da Elane de hoje são 2 recusas e 1 prévia, nenhuma com `message_id`. O envio real pede nova prévia e OK expresso do Valmont.
5. O arquivo candidato `isis-poderes.r1-schema-candidate.js` ficou na pasta da ponte, idêntico ao vivo. O servidor não o carrega.

## 7. Backup e rollback

- Backup: `/root/.openclaw/_backups_seguros/r1-schema-tupla-20261212-1200/`, com `isis-poderes.js` (sha256 `63d1bf7d…`), `server.js` e `testes/`.
- Rollback pronto: `/root/claude-workspace/r1-fix-20261212/rollback.sh`. Ele confere o hash do backup, restaura, reinicia só a ponte e mostra o status.
- Efeito colateral do rollback: a tupla volta e o ChatGPT deixa de aceitar o catálogo novo.

## 8. Etapa no cliente e checklist de auditoria (GPT)

1. O Valmont atualiza o conector da Ísis no ChatGPT: Configurações > Aplicativos e conectores > conector da Ísis > Atualizar. Em workspace Business, o administrador também republica.
2. Prova de que a atualização pegou: no log da ponte aparece `tools/list ... ua=openai-mcp/1.0.0 total=92`, e o GPT passa a enxergar `enviar_arquivo_whatsapp_v2` e o campo `aprovacao_id`.
3. Teste seguro no ChatGPT, que não envia nada:

   ```
   enviar_arquivo_whatsapp(destino=<número do Valmont>,
                           caminho=reports/r1-homologacao-20261212/R1_TESTE_HOMOLOGACAO_NAO_ENVIAR.pdf,
                           legenda="Teste técnico de homologação R1. Não enviar.",
                           confirmado=true,
                           aprovacao_id="00000000000000000000000000000000")
   ```

   - Esperado com o catálogo novo: `R1_PREVIA_NATIVA`, "aprovação nativa divergente, ausente, expirada ou consumida", `nada_enviado=true`. O ID chegou ao executor.
   - Se vier "ID da prévia nativa obrigatório" com `diagnostico`: o catálogo do ChatGPT continua antigo.
4. Pontos para auditar:
   - o diff (seção 3);
   - a equivalência do contrato da agenda;
   - que nenhuma trava foi relaxada (seção 5);
   - a evidência ao vivo (`reports/r1-homologacao-20261212/evidencia-live.json`);
   - o rollback.
