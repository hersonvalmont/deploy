# Piloto operacional minimo da Fixer (Executive Flow) - pronto para autorizacao

Tarefa #2532. Base homologada: V1.1.1, commit 58e5a27 (pacote `src/isis_exec_flow` intacto, byte a byte).
Estado: PREPARADO. NADA ativado, nada enviado, nada implantado, nada gravado em producao.

## 1. O que foi feito (camada fina, sem reconstruir nada)

Pacote novo `src/isis_exec_flow_pilot` (separado, para nao quebrar o isolamento do pacote homologado):

| Peca | Reusa o que ja existe | Papel |
|---|---|---|
| `PilotScope` | arquivo JSON de escopo | fecha por padrao: 1 rota, 1 tarefa, janela de tempo, referencia de autorizacao |
| `PilotGuards` | `Gate` e guardas do V1.1.1 | recusa qualquer rota ou tarefa fora do escopo |
| `WhatsAppInbox` | banco de memoria do WhatsApp (somente leitura) | traz respostas recebidas do unico destinatario |
| `ControlNotes` | API do Isis Control (`/tasks/{id}`, `/context`) | nota idempotente na tarefa, so em loopback |
| `GovernedMemory` | `isis_memory_intelligence.py` | grava fato idempotente, so ao concluir |
| `PilotDecider` | `Executor` | sem LLM: silencio gera `lembrete_N`; qualquer resposta vai para decisao humana |
| `cli.py` | `ScriptRoutePort` e envio oficial (R1) | `preflight, prepare, open, tick, status, rollback, resolve, close` |

Envio continua somente pelo script oficial com R1 (previa e confirmado), recibos e aprovacao assinada Ed25519 mantidos.

## 2. Validacao realizada (sem envio real)

- Suite local: 245 testes OK, 20 pulados (PropsReal exige R1 real na VPS). 21 testes novos (P01 a P21) com sistemas sinteticos: Control falso com o contrato real, WhatsApp sqlite temporario, memoria falsa, stub do script de envio.
- Cobertos: escopo fechado envia nada; fora de janela, outra rota ou outra tarefa nunca tocadas; sem envio dentro da janela de silencio; lembrete so apos silencio; resposta vai para decisao humana sem novo envio; notas sem duplicidade; resolucao e fechamento so com assinatura valida de uso unico; Control fora do ar falha fechado; tarefa concluida no Control para a automacao; caixa de entrada ilegivel suspende envios; rollback; preflight somente leitura.
- `git diff 58e5a27 -- src/isis_exec_flow` vazio.

## 3. Limites honestos

1. A copia do pacote piloto para a VPS NAO foi feita (limite de 20000 caracteres por comando). Validacao na VPS (preflight real, leitura real do inbox, GET real da tarefa, memoria em clone sandbox) PENDENTE. Nada foi escrito la.
2. Script oficial `isis_enviar_whatsapp.py` nunca executado: contrato validado por AST (6 flags) e stub.
3. Nenhuma escrita real no Control nem registro real na Memoria Governada foi exercitada. A whitelist de `source` do Control nao foi verificada: a primeira escrita autorizada deve confirmar.
4. Decisor deterministico, sem LLM.

## 4. Decisoes e autorizacoes que dependem do Valmont

1. Nome do destinatario controlado e janela (inicio, fim).
2. Criar a tarefa de teste no Control (ou indicar uma existente).
3. Custodia da chave Ed25519 de aprovacao (a privada fica com voce).
4. Editar o arquivo de flags (hoje tudo false) e ativar o escopo (`enabled:true`).
5. Conflito de dupla resposta: `isis_wa_intake_worker.py` pode responder o mesmo chat. Adicionar o JID em `SKIP_CHATS` e mudanca de codigo de producao, precisa de OK.
6. `prepare` na rota real cria uma previa R1 (escrita em `direct_previews.sqlite3`) no momento da ativacao.
7. Pendencia herdada: mudanca de hash de `attempts.sqlite3` na janela V1.1.1, nao reproduzida, ainda sem explicacao.

## 5. Checklist de ativacao (somente apos autorizacao escrita)

1. Copiar o pacote para a VPS e conferir sha256.
2. `preflight` com escopo `enabled:false` (leitura apenas); conferir hashes de producao antes e depois.
3. Gravar escopo real; `prepare`; `open` com plano aprovado e assinado.
4. Rodar `tick` manualmente; so depois agendar.
5. Acompanhar pelas notas da tarefa.

## 6. Rollback

`cli rollback`: grava flags todas false e escopo `enabled:false`. Nenhum servico a reiniciar. O escopo fechado impede envio mesmo sem rollback.
