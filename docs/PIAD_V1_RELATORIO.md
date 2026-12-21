# Protocolo de Integridade Autoral e Delegação V1.0 (PIAD-V1.0) - relatório de homologação

Data: 30/11/2026. Estado: **IMPLANTADO EM PRODUÇÃO EM MODO `observar` (só registra, não bloqueia). Bloqueio ainda NÃO ligado.** Seção 8 abaixo. Equivalente pré-existente: nenhum encontrado (guardas existentes cobrem 3ª pessoa da Ísis, destinatário e vocativos por ficha, não autoria).

## 1. Causa-raiz (evidências reais)
| # | Evidência | Fonte |
|---|---|---|
| 1 | Mensagem enviada 30/11 11:15: `*Ísis:* Bom dia, Mano! Queria marcar uma videochamada ... contigo ... pra te mostrar umas ideias` | `read_task(2209).contexto_recente_whatsapp` |
| 2 | Delegação nº 1372 (task #2213, origem `chatgpt-isis-context-bridge`, 14:12:37 UTC) traz no `action` a minuta entre aspas na voz do Valmont: `'Mano, queria marcar uma videochamada de uns 50 minutos contigo ...'` | `tasks.sqlite3`, tabela `task_delegation_queue` |
| 3 | O prompt do agente injeta o `action` cru sob `AÇÃO DELEGADA POR VALMONT:` sem contrato de autoria | `/root/isis-task-panel/app/main.py` linhas 3594-3602 |
| 4 | O envio oficial do agente (`isis_enviar_whatsapp.py --tarefa 2213`) chama `dl.send_whatsapp`; os guardas desse ponto só barram a Ísis em 3ª pessoa (`isis_primeira_pessoa.py`, 29 linhas) | `isis_enviar_whatsapp.py:852,863`; `isis_delegation.py:353-366` |
| 5 | A regra "Nunca se passar por Valmont" existe só como texto de prompt (`AGENTS.md` trava universal 2); não há verificação determinística | `AGENTS.md:24` |
| 6 | O guarda de vocativos proibidos existe (`dl.check_vocative`), mas 0 das 202 fichas de `state/isis_pessoas` têm `proibidos`; a ficha do Heverson tem `relacao = familia` | leitura das fichas |
| 7 | O prefixo `*Ísis:*` é aplicado pelo canal (`responsePrefix`), sem olhar o conteúdo: não valida autoria | `AGENTS.md` / config do gateway |

Conclusão: o erro nasceu na **entrada** (GPT embutiu minuta na voz do Valmont no `action`, e o contrato do conector não separa solicitante de autor) e **passou** porque o prompt e a camada de envio não têm contrato nem verificação de autoria. Não foi falha do prefixo nem do envio em si.
Limite: o texto enviado diferiu da minuta (ordem de opções e "Bom dia"); o agente a reescreveu sem trocar a perspectiva. O log interno do agente não foi localizado, então a composição exata dentro do agente é inferida, não observada.

## 2. Fluxo anterior x corrigido
- Antes: GPT `delegate_task_to_isis(action com minuta)` -> prompt cru -> agente -> `send_whatsapp` (guardas de 3ª pessoa) -> canal põe `*Ísis:*` -> WhatsApp.
- Depois: o mesmo, mais (a) bloco de AUTORIA no prompt (prevenção) e (b) `isis_autoria.verificar_envio` em `send_whatsapp` (barreira dura, fail-closed, cada balão e o conjunto).
- Papéis: solicitante, autor, executor, destinatário, representado. Padrão autor = Ísis (modalidade A). B recado atribuído; C literal com HMAC e atribuição; D só com `@conducao` ativo vindo do canal autenticado. Prosa do `action` só pode escolher A ou B.

## 3. Arquivos
Repositório (branch `claude/authorial-identity-delegation-fix-4eadaa`, commit local; **push bloqueado por 403 do GitHub**): `src/isis_autoria.py`, `patches/aplicar_piad_v1.py`, `tests/test_autoria_t01_t18.py`, este relatório.

VPS `srv1811446`, dir `/root/.openclaw/homologacao/piad-v1-20261130/`:
| Item | SHA-256 |
|---|---|
| backup/isis_delegation.py (= produção às 11:27) | `0e45793cea77ed2b04f6a6b9b13242368e251eb13750cab17aba8cd9e8a10d6c` |
| backup/main.py (= produção) | `af3a089ee54099a54d158abed34f6af6e6478d59fc5a75ae1ebd16f22c245fde` |
| staging/tools/isis_delegation.py (depois) | `7cd93f2dda6e9322ba08e75200e240d8f40483675b9e8644ff3e2b453da0a8f2` |
| staging/main.py (depois) | `57edbb431861c763ec9a6b828cd101711da87cf4ca7bd5bee1968e6ba5dd8e70` |
| pkg/src/isis_autoria.py (igual ao repositório) | `12a2fa0426f5ee6001393ce718eabbc252421cebc0e06b73c1d455a841a1356b` |
| pkg/patches/aplicar_piad_v1.py | `70fbccce4778957b98e28b1546f2799aa8a6eafbc9ba23757a17647b153378aa` |

Diffs: `piad-v1.delegation.diff` (+9 linhas, o hook) e `piad-v1.main.diff` (+função `_autoria_bloco` e `{_autoria_bloco()}` no prompt) na mesma pasta. Backup verificado por `sha256sum -c backup/SHA256SUMS.txt`: OK.
Atenção: `isis_delegation.py` é **volátil** (foi alterado em produção às 11:27, depois da primeira leitura). Recapturar o hash e rodar o patch (as âncoras abortam sem alterar se mudaram).

## 4. Resultados
Matriz T01-T18 + 8 regressões da auditoria: `python3 -m unittest tests.test_autoria_t01_t18` = 27 testes OK (simulação, nenhum envio). Cada cenário T01..T18 tem teste próprio e nomeado.
Regressão dos protocolos existentes (cópia de homologação, `ISIS_SEM_ENVIO=1`, antes x depois do patch): `test_isis_conducao` 5 OK/5 OK; `test_isis_revisao_saida` 2/2; `test_isis_envio_duplo` 13/13; `test_conducao_baloes` 4/4; `test_conducao_isolamento` 9/9; `test_isis_anexos_conducao` 7/7. Falhas **idênticas antes e depois**, pré-existentes: `test_isis_envio_atribuicao` (2 erros) e `test_isis_envio_cadeia` (10 erros, falta de arquivos de harness).
Limite: nessas suítes o hook não é alcançado (`ISIS_SEM_ENVIO` retorna antes). Por isso houve integração separada: `send_whatsapp` real da cópia, destino fictício `5500000000000`, provedor simulado, texto do incidente => `ok=False, guarda=autoria, nada_enviado=True`. Nenhuma mensagem real foi enviada.
Auditoria adversarial independente (subagente sem acesso às minhas conclusões): versão 1 teve 28/52 falsos negativos, 22/36 falsos positivos e 3 falhas críticas (como_valmont virava @conducao; string "false" ativava D; diretiva em prosa elevava a D). Corrigidas. Reexecução dos mesmos ataques na versão corrigida: **2/52 falsos negativos e 3/36 falsos positivos** (os 3 são o vocativo "Vovó" sem lista de permitidos no harness; em produção a ficha "Vovó" devolve `chamar_de=('Vovó','Ivaneide Almeida')`, que entra na lista).
**Pendente: segunda rodada de auditoria independente sobre a versão corrigida** (a reexecução acima usou os scripts do próprio auditor, não é nova auditoria).

## 5. Riscos residuais
1. Heurística pragmática, não compreensão semântica plena: contornos conhecidos ("Eu e a Jade estamos pensando em ir te visitar", "preciso falar contigo, me liga"). O juiz semântico (LLM) está previsto como gancho, **não ligado**.
2. Envio sem delegação e sem parente conhecido (`SEM_ESCOPO`) só é registrado em log, não bloqueado (evita regressão em mensagens automáticas Anzac/agenda). Um agente que envie sem `--tarefa` a um não-parente escapa.
3. Mudança de comportamento deliberada: texto exato na voz do Valmont para parente agora bloqueia fora de C/D.
4. O contrato do conector (`delegate_task_to_isis`: só `task_id` e `action`) não foi alterado: o código do servidor do conector não foi localizado. Prevenção na origem (GPT) continua dependendo do prompt; a barreira dura é a de envio. Pendente: campo estruturado `autoria` no conector e instrução no projeto do GPT.
5. Literal C exige `ISIS_AUTORIA_SEGREDO` e fluxo de aprovação que grave `state/isis_autoria/aprovados/<task>.json`; esse fluxo **não existe ainda** (C fica indisponível até lá, falha fechada).
6. Falha pré-existente em `test_isis_envio_atribuicao` e `test_isis_envio_cadeia` não tratada.

## 6. Implantação (NÃO executada, aguarda autorização) e rollback
1. Recapturar hashes de produção e refazer backup.
2. Copiar `isis_autoria.py` para `workspace/tools/`; `python3 aplicar_piad_v1.py --delegation .../isis_delegation.py --main /root/isis-task-panel/app/main.py`.
3. Primeiro em `ISIS_AUTORIA_MODO=observar` (só log em `state/isis_autoria/vereditos.jsonl`), medir falsos positivos em tráfego real; depois `bloquear`. Reiniciar o painel (`isis-task-panel`) e serviços que importam `isis_delegation` com a ferramenta `servico`.
4. Rollback: `ISIS_AUTORIA_MODO=off` (imediato, sem reiniciar o código novo) ou `aplicar_piad_v1.py --reverter` (restaura `.bak-piad-v1`) ou copiar de `backup/` conferindo `SHA256SUMS.txt`.
5. Registrar em `memoria_governada` como "Protocolo de Integridade Autoral e Delegação V1.0" **só após a implantação**; hoje não foi registrado, para não afirmar o que ainda não está em vigor.

## 7. Verificação independente (somente leitura, para o GPT)
```
cd /root/.openclaw/homologacao/piad-v1-20261130 && (cd backup && sha256sum -c SHA256SUMS.txt) && sha256sum staging/tools/isis_delegation.py staging/main.py pkg/src/isis_autoria.py && cd staging/tools && ISIS_AUTORIA_LOG=/tmp/piad_verif.jsonl python3 -c "import isis_autoria as a;p=lambda t,d:{'action':'x','destinatario':{'id':'5500000000000','relacao_com_solicitante':'familia','tratamentos_permitidos':['Heverson']}};print(a.verificar_envio('Bom dia, Mano! Queria marcar uma videochamada contigo pra te mostrar umas ideias','5500000000000',provider=p)['codigo'],a.verificar_envio('Oi, Heverson! Aqui é a Ísis, assessora executiva do Valmont. Ele quer marcar uma videochamada com você. Terça às 15h10 fica bom?','5500000000000',provider=p)['codigo'])"
```
Esperado: hashes conferem; saída `ASSINATURA_DIVERGENTE OK`.

Não reenviado nem corrigido retroativamente nada ao Heverson.


## 8. Implantação realizada (30/11/2026, autorizada pelo Valmont)
Backup antes: `/root/.openclaw/homologacao/piad-v1-20261130/backup-deploy-*/` (`SHA256SUMS.txt`: isis_delegation.py `0e45793c...`, main.py `af3a089e...`, control-delegate.js `ec77bfb3...`).
| Arquivo em produção | SHA-256 depois |
|---|---|
| `/root/.openclaw/workspace/tools/isis_autoria.py` (novo) | `6651a9c5ecf3e84b75ec23db7679bb82ddf3272c5e3384e70f33bb2e0470d17f` |
| `/root/.openclaw/workspace/tools/isis_delegation.py` (+9 linhas, hook) | `7cd93f2dda6e9322ba08e75200e240d8f40483675b9e8644ff3e2b453da0a8f2` |
| `/root/isis-task-panel/app/main.py` (+bloco de autoria no prompt) | `57edbb431861c763ec9a6b828cd101711da87cf4ca7bd5bee1968e6ba5dd8e70` |
| `/root/isis-mcp-bridge/control-delegate.js` (só texto das descrições) | `a6e8da8e7a55ee0bd0657077e56caaa6fd13d54ca4e19c769514edd11b287819` |
| `state/isis_autoria/modo` | conteúdo `observar` |
Reinícios: painel (`isis-task-panel`, ok, tarefas lidas pelo conector depois) e ponte (`pm2 isis-mcp-bridge`, online). Gateway NÃO reiniciado (não precisa). Scripts Python de `tools/` e o CLI `isis_enviar_whatsapp.py` carregam o módulo a cada execução; serviços de longa duração que já importaram `isis_delegation` só passam a ter o hook no próximo reinício (não reiniciados de propósito).
Validação não invasiva (sem envio): tarefa #2213 + ficha real do destinatário (`relacao=familia`): texto do incidente => `ASSINATURA_DIVERGENTE` (observado, não bloqueado); texto corrigido => `OK`.
Auditoria 2 (independente): achou SEM_ESCOPO fail-open na falha de leitura, detector lexical contornável, 12 falsos positivos reais. Corrigidos (33 testes OK). Reexecução dos ataques: FN 54/95 => 12/95; FP 16/60 => 9/60 (restantes ambíguos ou "querida" para parente).
Limitação: o schema da ferramenta mostrado numa sessão de chat já aberta pode seguir antigo (cache). O GPT recebe a nova descrição ao atualizar o conector ou abrir conversa nova.

### Promoção para bloquear
Critério: >= 24 h em `observar`, revisar `state/isis_autoria/vereditos.jsonl` (campo `observado=true` = teria bloqueado). Se todo `observado=true` for texto realmente indevido, `echo bloquear > state/isis_autoria/modo`. Rollback imediato: `echo off > state/isis_autoria/modo` (sem reinício) ou restaurar o backup acima.
