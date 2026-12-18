# F3 - Perguntas sobre a API e a documentação do painel Uniplay

Referência: tarefa #2798, Plano de Homologação V1.0 (#87557), relatório F2 (`lab/docs/RELATORIO_HOMOLOGACAO_F2.md`, seções 5 e 6).
Situação: **F3 NÃO autorizada.** Este documento só prepara o que perguntar quando o Valmont liberar a documentação.

Regras para responder:
- Resposta de documentação oficial, do suporte do fornecedor ou de print do painel. Não vale suposição.
- **Nunca colar senha, token, chave de API ou login administrativo neste documento, no chat ou na tarefa.** Credencial, quando houver, entra pelo cofre ou pelas configurações do ambiente.
- Cada resposta substitui uma hipótese do laboratório. A coluna "Hipótese no lab" mostra o que hoje está só simulado.
- Pergunta sem resposta fica marcada "sem resposta". Não preencher por dedução.

Prioridade: **A** bloqueia a integração; **B** muda a forma de implementar; **C** é refinamento.

## 1. Acesso e ambiente

| # | Pri. | Pergunta | Por que importa | Hipótese no lab |
|---|---|---|---|---|
| 1.1 | A | Existe API oficial do painel (REST, outro formato) ou só a interface web? Há documentação escrita? | Sem API, a integração continua manual e a F3 muda de objetivo | Painel simulado com funções diretas |
| 1.2 | A | Como é a autenticação (token, usuário e senha, IP liberado)? O token expira? Dá para ter credencial só de leitura? | Define se a F3 consegue ser somente leitura de verdade | Nenhuma credencial |
| 1.3 | A | Existe ambiente de teste (sandbox) que não consome créditos nem cria usuário real? | Sem sandbox, todo teste da API custa crédito ou cria conta | Laboratório inteiro é sandbox |
| 1.4 | B | Qual o domínio e endereço base da API? É o mesmo do painel? | Libera só o host necessário na rede | Sem rede |
| 1.5 | B | Há limite de requisições por minuto ou bloqueio por excesso? | Evita bloqueio da conta de revenda | Sem limite |

## 2. Teste gratuito de 6 horas

| # | Pri. | Pergunta | Por que importa | Hipótese no lab |
|---|---|---|---|---|
| 2.1 | A | Qual operação gera teste IPTV e qual gera teste P2P? Quais parâmetros são obrigatórios? | Base do fluxo de teste (decisão 03) | `gerar_teste(modalidade)` |
| 2.2 | A | O teste consome crédito? Quanto? | Custo por interessado | Teste não consome crédito |
| 2.3 | A | A duração de 6h é fixa ou configurável? A resposta traz data e hora de criação e de vencimento? Em qual fuso? | O vencimento registrado precisa ser o do painel (decisões 03 e 14) | Painel devolve geração e vencimento em -03:00 |
| 2.4 | A | A resposta devolve usuário e senha do teste? Dá para consultar a senha depois ou só na criação? | Define se a credencial se perde após reinício (limite 7 do relatório) | Senha só na criação |
| 2.5 | B | Para IPTV por MAC, o teste já vincula o MAC ou isso é outra etapa (Ativar Pixel/Zuxo)? | Ordem das etapas no fluxo MAC | MAC informado na geração |
| 2.6 | B | Existe bloqueio nativo de segundo teste para o mesmo MAC ou dispositivo? | Complementa a regra de teste único (decisão 04) | Bloqueio feito só pela Ísis |

## 3. Conversão, renovação e o mesmo login

| # | Pri. | Pergunta | Por que importa | Hipótese no lab |
|---|---|---|---|---|
| 3.1 | A | Dá para converter o usuário de teste em assinatura **mantendo o mesmo login e senha**? Qual operação? | Decisão 14: sem reconfigurar o app | `renovar(usuario)` no mesmo login |
| 3.2 | A | Na renovação de assinatura vigente, os 30 dias contam a partir do vencimento atual ou da data da operação? E se já venceu? | Decisão 10: sem retroativo; vencimento efetivo | Vigente: a partir do vencimento; vencido: a partir de agora |
| 3.3 | A | Quantos créditos consome cada renovação de 30 dias, em IPTV e em P2P? | Custo direto de R$ 8,50 por conta e margem | 1 crédito por renovação |
| 3.4 | A | A resposta da renovação traz o novo vencimento exato? | Informar a vigência só depois de conferir | Sim |
| 3.5 | B | Existe consulta de usuário que devolve tipo (teste ou assinatura), modalidade, vencimento e situação? | Conferência antes de informar e reconciliação | `consultar(usuario)` |
| 3.6 | B | Há operação de suspender ou desativar antes do vencimento? Ela devolve crédito? | Cancelamento imediato (decisão 17), executado pelo Valmont | Não simulado |

## 4. Idempotência, erro e reconciliação

| # | Pri. | Pergunta | Por que importa | Hipótese no lab |
|---|---|---|---|---|
| 4.1 | A | A API aceita chave de idempotência (repetir a mesma chamada sem criar de novo)? | Impede usuário ou cobrança duplicados após timeout | Painel sem idempotência; a Ísis controla |
| 4.2 | A | Dá para gravar uma referência própria no usuário (campo nota, observação, ID externo) e **buscar** por ela? | Reconciliação após queda sem criar outro usuário | `buscar_por_nota` (**hipótese principal a confirmar**) |
| 4.3 | A | Quais respostas de erro existem (saldo insuficiente, usuário existe, MAC inválido, manutenção)? Há códigos? | Separar falha definitiva de falha que pode ser repetida | Erros genéricos simulados |
| 4.4 | A | Depois de um timeout, a operação pode ter sido executada? Como saber com certeza? | Caso "resposta ambígua" (H16 e H22) | Consulta ao vencimento antes de repetir |
| 4.5 | B | Existe histórico ou log de operações com data, usuário e créditos? | Auditoria e conciliação de créditos | Tabela `chamadas` simulada |
| 4.6 | C | Existe webhook ou notificação de vencimento ou de mudança? | Hoje o controle é por relógio da Ísis | Sem webhook |

## 5. Pacotes, migração e compensação

| # | Pri. | Pergunta | Por que importa | Hipótese no lab |
|---|---|---|---|---|
| 5.1 | A | Confirmado que não existe tela extra no mesmo login (decisão 09)? Cada login extra é um usuário independente com custo próprio? | Base do Duo e do Família | Sim, um usuário por acesso |
| 5.2 | B | Um mesmo responsável pode ter usuários de modalidades diferentes (um IPTV, outro P2P)? Algum vínculo entre eles no painel? | Mistura de modalidades no pacote ainda é hipótese | Exige confirmação do Valmont |
| 5.3 | B | Dá para alinhar o vencimento dos usuários do pacote numa mesma data? | Lembrete único ao pagador (decisão 15) | Usa o menor vencimento |
| 5.4 | B | A operação "Migrar Usuário" (IMG_1974) mantém login, senha e vencimento? Consome crédito? | Decisão 08: informar condições só após avaliação | `migrar` mantém vencimento |
| 5.5 | B | Dá para estender a validade em dias ou horas sem cobrança completa? Consome crédito proporcional? | Compensação por falha (decisão 11) | Não executado pelo motor |

## 6. Créditos e saldo

| # | Pri. | Pergunta | Por que importa | Hipótese no lab |
|---|---|---|---|---|
| 6.1 | A | Existe consulta de saldo de créditos pela API? | Trava de saldo mínimo antes de operar | Saldo simulado de 30 |
| 6.2 | B | O que acontece com operação pedida sem saldo: erro claro ou execução parcial? | Ativação parcial do pacote familiar (H17) | Erro claro |
| 6.3 | C | Qual o custo atual por crédito e como compra? | Margem real (decisão 05, revisão em 30 dias) | R$ 8,50 por conta/mês informado |

## 7. Critério de saída da F3

A F3 só termina com:
1. Todas as perguntas A respondidas com fonte, ou marcadas como bloqueio.
2. Contrato real comparado com os simuladores de `lab/uniplay_lab/adapters/fakes.py`, com lista das diferenças.
3. Simuladores e motor ajustados ao contrato real e H01 a H24 reexecutados em laboratório (ainda sem chamada real).
4. Decisão do Valmont sobre a F4: destinatário de teste, limite de créditos e de despesa, e plano de implantação e rollback.

Nenhuma chamada que crie, renove, migre, ative ou gaste crédito faz parte da F3.
