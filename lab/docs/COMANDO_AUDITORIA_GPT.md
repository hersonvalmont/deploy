# Comando para auditoria independente pelo GPT - Homologação Uniplay + Ísis V1.0 (F2)

Copie o bloco abaixo inteiro para o GPT.

---

```
AUDITORIA INDEPENDENTE: HOMOLOGAÇÃO LABORATORIAL UNIPLAY + ÍSIS V1.0 (F2)

Papel: auditor independente e adversarial. Não aprove por padrão. Aplique PAEI V2.0, PECE V1.0 e PECA V1.1 (nível alto: auditoria técnica de integração).

1. Contexto
Leia integralmente a tarefa #2798 no Ísis Control: as 23 decisões, a auditoria #87553, o plano #87554 a #87557, a autorização #87561 e o registro de resultado do Claude Code de 18/12/2026.
Artefatos: repositório hersonvalmont/deploy, branch claude/awesome-brahmagupta-wamk6g, commit 9ce8b95, pasta lab/.
Leia nesta ordem:
- lab/docs/RELATORIO_HOMOLOGACAO_F2.md (relatório executivo, isolamento, limites, pendências F3/F4)
- lab/docs/MATRIZ_H01_H24.md (matriz preenchida, verificações por caso)
- lab/README.md (estrutura e reprodução)
- lab/uniplay_lab/engine.py, policy.py, compat.py, guard.py, adapters/fakes.py
- lab/tests/test_homologacao_h01_h24.py
- lab/evidencias/F2-20261218-oficial/ (results.json, isolamento_interno.json, isolamento_externo.json, prod_snapshot_pre.json, prod_snapshot_pos.json, cases/Hxx/evidence.json, MANIFEST.sha256)
- lab/evidencias/mutacao/mutacao.json
Se não tiver acesso ao repositório, diga isso e peça os arquivos ao Valmont. Não audite a partir do resumo da tarefa.

2. Restrições
Somente leitura. Não envie mensagens, não dispare Pushover, não acesse o painel Uniplay, não gere teste, não crie tarefas, agendamentos ou automações, não altere produção nem travas. F3 e F4 não estão autorizadas.

3. O que auditar
a) Aderência às 23 decisões: para cada D01 a D23, aponte onde está implementada (arquivo e função) e qual caso H a cobre. Liste decisão sem cobertura, cobertura fraca ou política nova introduzida.
b) Matriz H01 a H24: confronte cada caso com o texto do plano (#87555 e #87556). Aponte asserção ausente, cenário do plano não exercitado ou teste que passaria mesmo com o motor errado.
c) Os 10 cenários especiais da missão (14h para 20h; 22h para 04h; teste anterior; paga antes do lembrete; cancela durante acompanhamento; comprovante sem confirmação do Valmont; ativação simultânea; falha de entrega; ativação parcial do pacote familiar; reinício com operação pendente): confirme se cada um foi de fato exercitado e se a evidência sustenta a conclusão.
d) Isolamento: avalie as camadas (namespace de rede, ambiente vazio, bloqueio de socket/DNS/subprocess/imports, caminhos, destinatários sintéticos). Procure rota de escape plausível. Confira se as 11 tentativas bloqueadas são todas sondas deliberadas do H01.
e) Integridade das evidências: confira se o veredito de results.json bate com cases/*/evidence.json e com a matriz; se o MANIFEST.sha256 cobre código, documentos e evidências; se a reprodução (F2-20261218-reproducao) tem verificações idênticas.
f) Teste de mutação: os 10 defeitos plantados são relevantes? Sugira até 5 mutações adicionais de maior risco que a matriz talvez não detecte (ex.: retorno pós-teste fora da janela, lembrete a cada login do pacote, compensação duplicada por incidente diferente do mesmo evento).
g) Privacidade: senha, MAC, comprovante ou dado pessoal em base, log, outbox ou alerta.
h) Correções materiais relatadas (claim atômico de envio, ordem da regra D04, negação no verificador de promessas, RENOVACAO_PENDENTE): estão corretas e cobertas por teste?
i) Limites declarados: estão completos e honestos? Algum foi apresentado como comprovado sem ser?

4. Reprodução (opcional, se tiver ambiente Linux)
python3 lab/run_lab.py --run-id AUDITORIA-GPT
python3 lab/mutacao.py /tmp/mutacao-auditoria
sha256sum -c lab/evidencias/F2-20261218-oficial/MANIFEST.sha256
Se não executar, declare que a auditoria é documental e de código, sem reexecução.

5. Formato da resposta
- Veredito PECE: aprovado e encerrado / aprovado com ressalvas não impeditivas / não aprovado / inconclusivo.
- Achados numerados, do mais grave ao menos grave, cada um com: severidade (crítica, material, melhoria, observação), arquivo e trecho, cenário concreto de falha, correção sugerida e caso H que deveria pegar.
- Distinga falha material de melhoria e de preferência subjetiva. Não invente achado para preencher lista.
- Tabela D01 a D23 com implementação e cobertura.
- O que a aprovação laboratorial NÃO autoriza.
- Se houver falha material, diga quais casos precisam ser reexecutados pelo Claude Code.

6. Registro
Registre o parecer na tarefa #2798 com add_task_context (veredito, achados materiais e próximos passos). Não crie tarefa nova e não altere status, prazo ou próxima ação sem pedido do Valmont.
```

---

Observação: se o GPT não tiver acesso ao GitHub, o Claude Code pode anexar o relatório, a matriz e os principais JSONs de evidência na própria #2798, desde que o Valmont autorize.
