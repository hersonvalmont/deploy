# Relatório executivo - Homologação Operacional Uniplay + Ísis V1.0 (F1/F2)

Data: 18/12/2026. Tarefa canônica: #2798 (Ísis Control). Autorização: Valmont, 17/12 23:08 (eventos #87554 a #87557 e #87561), escopo exclusivo F1 e F2 em laboratório isolado.
Protocolos aplicados: PAEI V2.0 (a040b393), PECE V1.0 (6297f2d6) e PECA V1.1 (376f59ed), lidos na Memória Governada.

## 1. Veredito

**F2 laboratorial: APROVADO COM RESSALVAS NÃO IMPEDITIVAS** (PECE). Isso significa **somente** que o motor
operacional, com adaptadores falsos, se comporta conforme as 23 decisões e o plano V1.0 dentro do laboratório.
**Não** homologa WhatsApp real, API Uniplay, Pushover em fluxo automático nem qualquer operação real.

| Critério de aceite (missão, item 6) | Resultado | Evidência |
|---|---|---|
| 24/24 testes aprovados | 24/24 no run oficial e no de reprodução, verificações idênticas | `evidencias/F2-20261218-oficial/results.json`, `.../F2-20261218-reproducao/results.json` |
| Zero mensagens reais | 0 (só simulador; destinatário fora de `5500000xxxxxx` é bloqueado) | H01, H23, H24; `isolamento_interno.json` |
| Zero créditos consumidos | `creditos_reais_consumidos = 0.0` em todos os painéis simulados | `results.json` > contadores |
| Zero contas reais | 0; usuários são `LAB-Uxxx` em `panel.db` fictício | H23, H24 |
| Zero chamadas externas indevidas | 11 tentativas, todas sondas deliberadas do H01, todas bloqueadas; sonda de kernel: `Network is unreachable` | `isolamento_interno.json` |
| Zero alterações em produção | 6/6 arquivos versionados fora de `lab/` com hash idêntico antes/depois; VPS só lida | `prod_snapshot_pre/pos.json`; seção 4 |
| Zero duplicidade de cobrança, ativação ou lembrete | 0 chaves duplicadas em outbox, alertas e comprovantes de todos os casos | H24 |
| Sem vazamento de credenciais/dados pessoais | varredura de todas as tabelas, eventos e alertas: sem senha, MAC, telefone real, CPF ou nome real | H23 |
| Evidências reproduzíveis | 2 runs com veredito e verificações iguais; `MANIFEST.sha256`; mutação 10/10 | seção 3 |

## 2. O que foi construído (F1)

Ambiente segregado em `lab/` (este repositório, executado num contêiner de nuvem sem credenciais de
produção), com tudo o que a missão pediu:

| Item pedido | Implementação |
|---|---|
| Base independente | SQLite por laboratório (`lab.db`), criada só dentro do diretório do run |
| Clientes e credenciais sintéticos | `LAB-001...`, rotas `5500000xxxxxx`, usuários `LAB-Uxxx`, senhas `LABPW-...`, MAC localmente administrado `02:00:5E:...` |
| Relógio virtual | `VirtualClock` em America/Sao_Paulo, avançado pelos testes |
| Simulador WhatsApp e R1 | prévia `confirmado=false` -> `r1_aprovacao_id` (32 hex); confirmação exige texto e destino idênticos, id válido, não expirado; veredito `SIMULADO_ENTREGUE`/`SIMULADO_FALHA` (nunca `ENTREGUE`) |
| Simulador Pushover | alerta crítico prioridade 2 com chave de deduplicação; recibo `SIMRCPT-` |
| Simulador Ísis Control | tarefas com `external_id` único, `due_at` e lembrete interno; pai simbólico `LAB-PARENT-2798` (a #2798 real nunca é tocada) |
| Simulador do painel Uniplay | base própria `panel.db`, **sem idempotência nativa** (contrato real desconhecido), para que duplicidades do motor apareçam |
| Comprovantes Pix fictícios | só aceita comprovante marcado `simulacao`; guarda apenas `PIXREF-<hash>` |
| Fila local não enviada | `outbox` com estados PENDENTE, RETIDA, ENVIANDO, SIMULADO_ENTREGUE, FALHA, SUPRIMIDA, BLOQUEADA_R1, INTERVENCAO |
| Idempotência | chaves persistidas por teste, alerta, mensagem, operação no painel, pedido e comprovante; claim atômico |
| Eventos estruturados | `events.jsonl` + tabela `eventos`: run_id, correlation_id, idem, estado anterior/novo, regra (D01-D23), detalhe redigido |

Contratos reaproveitados **por leitura, sem importar nem alterar produção**: R1 em 2 passos (descrição do conector),
trava noturna 22h-07h com exceção de conversa ativa na última hora (`tools/isis_noite.py`, lido em 18/12),
estados e chaves do plano V1.0 (#87554).

Motor (`engine.py`): qualificação e cotação por vínculo (D05), compatibilidade e IPTV/P2P (D06/D07), foto do MAC no app,
teste único de 6h com prontidão e alerta único (D03/D04/D12), registro de geração e vencimento +6h com tarefa de
acompanhamento (D14), entrega de credencial com validade residual, retorno pós-teste único e supressões (D14),
comprovante -> alerta -> confirmação expressa -> ativação (D16), conversão no mesmo login (D14), Duo/Família com pagador
único e logins independentes (D09), lembrete só no dia do vencimento (D15), reativação sem retroativo e conferência do
vencimento efetivo (D10), migração só com autorização (D08), cancelamento (D17), suporte e compensação (D11), respostas de
catálogo/qualidade/replay/viagem/parental/sugestões (D02, D13, D18-D23), com bloqueio de promessas vetadas antes do envio.
Nenhuma política comercial nova foi criada.

## 3. Homologação (F2) e auditoria

Execução: `python3 lab/run_lab.py`, dentro de `unshare -n` + `env -i` + guard. Matriz completa com cada verificação em
`docs/MATRIZ_H01_H24.md`. Cenários especiais pedidos e onde estão:

| Cenário pedido | Caso | Resultado observado |
|---|---|---|
| Teste às 14h, expira às 20h | H11 | gerado 14:00, entregue 14:20 com "restam 5h40", vence 20:00; tarefa com due_at 20:00 |
| Teste às 22h, expira às 04h do dia seguinte | H12 | vence 22/12 04:00 -03:00; retorno retido até 07:00; reinício às 05:00 sem perda nem duplicação |
| Cliente que já recebeu teste | H09 | negado por cliente, rota normalizada e aparelho; aparelho de outro cliente vai para análise manual |
| Paga antes do lembrete | H18 | lembrete do dia suprimido (pagamento em confirmação) |
| Cancela durante acompanhamento | H20, H14 | retorno retido de madrugada fica SUPRIMIDO; nada sai às 07:00 |
| Comprovante sem confirmação do Valmont | H15 | 3 dias depois: não pago, não ativado, sem anúncio; ativação direta recusada |
| Duas solicitações simultâneas da mesma ativação | H16, H22 | 1 chamada ao painel, 1 mensagem ao cliente |
| Falha de entrega | H13 | FALHA não vira entregue; retry na mesma linha; teto de 3 -> INTERVENCAO |
| Ativação parcial de pacote familiar | H17 | 2/3 ativos: não anuncia, alerta único; retry só do acesso pendente |
| Reinicialização durante operação pendente | H22, H12 | queda após o painel executar: reconcilia sem novo usuário; queda após o WhatsApp aceitar: não reenvia |

Correções materiais feitas durante a F2 (PAEI: auditar, corrigir, reexecutar):
1. **Envio duplicado em concorrência** (1ª execução): 4 ticks simultâneos enviavam o mesmo retorno 4 vezes (outbox com 1 linha, 4 entregas). Corrigido com claim atômico (`UPDATE ... WHERE status IN (...)` + `rowcount`). Coberto por H12 de forma determinística.
2. **Teste único furável**: quem já tinha usado o teste caía no bloqueio de aparelho antes da regra D04 e recebia motivo errado. A checagem D04 passou a ser a primeira após a rota.
3. **Falso positivo de promessa**: "não tem replay" era bloqueado como "tem replay". O verificador agora ignora a forma negada.
4. **Estado na renovação**: comprovante de renovação levava o assinante para AGUARDANDO_CONFIRMACAO e tirava-o do controle de vencimento; agora vai para RENOVACAO_PENDENTE.
5. Falsos negativos do simulador (queda após aceite do WhatsApp não era simulada) e expectativas erradas de dois testes, corrigidos e reexecutados com regressão completa.

Auditoria de eficácia dos testes (`lab/mutacao.py`, `evidencias/mutacao/mutacao.json`): 10 defeitos plantados, um por
vez, no mesmo isolamento. Resultado final **10/10 detectados** (envio duplicado, D04, ativação sem Pix confirmado,
janela noturna, troca de login, socket liberado, senha no outbox, lembrete antecipado, compensação sem mínimo,
retorno a quem pagou). Na primeira rodada o envio duplicado escapou porque o teste com threads dependia do
escalonamento; foi incluída a verificação determinística e a mutação passou a ser detectada.

## 4. Evidências de isolamento e ausência de efeitos externos

Camadas (todas comprovadas no run oficial):
1. **Kernel**: processo em namespace de rede próprio; `/proc/net/dev` só com `lo`; conexão bruta pelo módulo C `_socket`, contornando a trava Python, falha com `OSError: [Errno 101] Network is unreachable` no início e no fim do run.
2. **Ambiente**: `env -i`; as 197 variáveis do shell (inclusive tokens de GitHub, AWS, proxy) descartadas; dentro, só `HOME, LAB_*, LC_CTYPE, PATH, PYTHON*, TZ, UNIPLAY_LAB_MODE`. A trava recusa a inicialização se aparecer variável com cara de credencial, proxy, Pushover, Uniplay, Ísis ou WhatsApp (H01: 7 casos recusados).
3. **Processo**: socket, DNS, `subprocess` e `os.system` bloqueados; import de `requests`, `http.client`, `isis_*`, `openclaw` bloqueado.
4. **Dados**: base e eventos só dentro do diretório do run; caminhos com `.openclaw` ou fora do run recusados; destinatário só sintético.
5. **Produção**: nenhum arquivo produtivo do repositório mudou (hash pré/pós). Na VPS, esta sessão fez **somente leituras**: `read_task(2798)`, `search_memory`, `memoria_governada lembrar` e comandos `grep/sed/ls` de leitura em `/root/.openclaw/workspace` (protocolos e `tools/isis_noite.py`). Nenhum envio, Pushover, tarefa experimental, agenda, cron, painel Uniplay ou credencial foi usado.

Registro de bloqueios do run oficial: 11 (socket 3, import de produção 3, subprocess 2, destinatário real 2, DNS 1), todos produzidos de propósito pelo H01.

## 5. Limitações (o que esta aprovação NÃO prova)

1. Os simuladores seguem contratos inferidos. O painel Uniplay real, sua API, idempotência, busca por referência
   (`buscar_por_nota` é **hipótese**), consumo de créditos por operação e renovação do mesmo login não foram verificados.
2. O R1 e a trava noturna foram **reimplementados** no simulador a partir do contrato; não foi testado o código de produção.
3. A aprovação R1 do laboratório é automática (`AprovadorR1Simulado`); não equivale ao OK do Valmont.
4. Nada foi testado em aparelho físico: apps, MAC, login, controle parental, Web Player e modelos continuam pendentes (#87553, item C).
5. Mistura IPTV/P2P no mesmo pacote segue como hipótese: o motor exige confirmação do Valmont antes de ativar.
6. Concorrência testada com threads num processo e uma base SQLite; não cobre vários processos ou hosts.
7. Após reinício, a senha de um teste gerado e não entregue se perde de propósito (não persiste segredo); o motor pede que o Valmont informe de novo. Em produção isso precisa de rota segura definida.
8. Os textos de resposta são modelos derivados das decisões, sem a voz final da Ísis nem a camada de autoria (PIAD).
9. Sem auditoria independente ainda: a revisão adversarial deste relatório fica com o GPT, conforme o plano.

## 6. Pendências para F3 e F4 (não autorizadas; exigem nova autorização expressa)

F3 - inspeção somente leitura da API/documentação, quando o Valmont disponibilizar:
1. Contrato de gerar teste, criar usuário, renovar o mesmo usuário, migrar e consultar; formato de vencimento e fuso.
2. Idempotência nativa ou forma confiável de localizar usuário por referência (substitui a hipótese `buscar_por_nota`).
3. Custo em créditos por operação e se teste consome crédito.
4. Respostas de erro, timeout e resposta ambígua, para calibrar a reconciliação.
5. Viabilidade de extensão de validade (compensação D11) e de modalidades diferentes no Duo/Família.

F4 - piloto real, só após aceite da F2 pelo GPT e autorização específica:
1. Destinatário de teste expresso, limite de créditos e de despesa definidos.
2. Ligar o motor ao R1, à trava noturna e ao Pushover **de produção** (não aos simuladores), sem relaxar travas.
3. Homologação física de apps/modelos (P2P login, IPTV MAC, Web Player, parental).
4. Plano de implantação e rollback independente; atendimento assistido continua até lá.
5. Rota do Marco Aurélio (identificador normalizado) continua pendente antes de qualquer envio privado.

## 7. Entregáveis e localização

| # | Entregável | Caminho |
|---|---|---|
| 1 | Código-fonte do laboratório | `lab/uniplay_lab/`, `lab/run_lab.py`, `lab/mutacao.py`, `lab/tests/` |
| 2 | Instruções de reprodução | `lab/README.md` |
| 3 | Matriz H01-H24 preenchida | `lab/docs/MATRIZ_H01_H24.md` e `lab/evidencias/F2-20261218-oficial/MATRIZ_H01_H24.md` |
| 4 | Relatório executivo | este arquivo |
| 5 | Evidências de isolamento | `lab/evidencias/F2-20261218-oficial/isolamento_*.json`, `prod_snapshot_*.json` |
| 6 | Limitações e pendências F3/F4 | seções 5 e 6 |
| 7 | Manifesto com hashes | `lab/evidencias/F2-20261218-oficial/MANIFEST.sha256` |

Repositório: `hersonvalmont/deploy`, branch `claude/awesome-brahmagupta-wamk6g`.
Não houve implantação em produção, e não haverá sem nova autorização expressa do Valmont.
