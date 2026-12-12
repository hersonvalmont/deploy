# Ísis Inteligência Executiva Engelinhas V1.1.2 - Handoff definitivo para auditoria independente

O documento tem três partes:
- **Parte 0, V1.1.2 (vigente e encerrada):** generalização da regra de lugares, configuração privada fora do repositório, trava de claims desatualizadas e sentinela de publicação. Também traz o encerramento dos refinamentos (0.12), o estado final da contenção do incidente de publicação (0.13), o guia de auditoria independente (0.14) e as pendências de segurança do titular (0.15).
- **Parte A, V1.1.1:** revisão corretiva após a auditoria independente.
- **Parte B, V1.1:** handoff original, com seu histórico de incidentes.

> Nota de publicação: este repositório era público em 12/12/2026. A privatização foi aprovada (opção B) e depende de uma ação do titular em Settings (0.15). Público ou privado, o handoff usa códigos neutros para os casos reais e não traz nomes de terceiros, valores reais nem identificadores bancários. Os códigos são: Caso I = importação de referência, `OP-ENG-DC67671871`; Caso T = `OP-ENG-9610200AFA`; Caso R = `OP-ENG-78F70C8115`. Desde a V1.1.2, nomes, grupos, contas e locais da empresa ficam só na configuração privada da VPS, e todo commit passa pela sentinela descrita em `docs/SEGURANCA_PUBLICACAO.md`. O detalhe completo fica só na VPS, em `state/isis_engelinhas_intelligence/homologacao/`.

# Parte 0 - V1.1.2 (vigente e encerrada)

Data: 12/12/2026. Ambiente: VPS Valmont. Modo: SOMBRA. Nada foi enviado, nenhum sistema financeiro foi alterado, nenhuma tarefa foi criada, nenhum agendamento foi instalado e nenhum serviço existente foi reiniciado.

## 0.1 Veredito V1.1.2

**MODO SOMBRA MANTIDO. A DEPENDÊNCIA DO CASO I EM RELAÇÃO À LISTA DE LUGARES SAIU POR REGRA GERAL. OS DADOS DA EMPRESA SAÍRAM DO CÓDIGO VERSIONADO.**

1. O item 7 da seção A1 está resolvido. O Caso I fica idêntico mesmo com zero claims de lugar:
   - 38 evidências: 12 fortes, 18 de contexto, 3 de contexto candidato, 2 candidatas por valor e 3 médias;
   - 8 achados: 1 crítico, 2 de ação necessária e 5 informativos;
   - natureza importação, status consolidada.
2. Não há lista de exceções nem lista de países. As regras novas valem para qualquer fornecedor, cidade ou identificador, e o teste sintético com nomes inventados prova isso (0.3).
3. As correções P0 de conciliação, os controles de associação (casos T e R) e o consumo zero de LLM externo continuam como estavam. Os 52 testes originais passam, junto com os 15 novos: 67 de 67.
4. No banco real, as 315 operações têm as mesmas evidências, forças, naturezas, status e títulos. Só mudam os identificadores de 12 achados do tipo `campo_critico_inconclusivo`: esse identificador inclui o id da claim, que muda quando as claims são reextraídas.
5. As limitações da parte A (conciliação, revocação, taxonomia, cobertura) continuam valendo (0.8).

## 0.2 Causa raiz e correção

Na V1.1.1, o extrator tinha uma lista fixa de lugares, com cidades nacionais e estrangeiras. Três decisões dependiam dela:
- a natureza `importacao` exigia um lugar estrangeiro ou um conjunto de cidades nacionais;
- o título do ERP só se ligava à proforma por "mesma parte" mais um contexto, e esse contexto era o lugar em comum;
- a solicitação de numerário só se ligava à proforma por "valor em moeda estrangeira" mais o lugar em comum.

Tirando da lista a cidade do fornecedor do Caso I, o caso perdia evidências e o achado crítico. Correção geral, em `claims-1.1.15` e `corr-1.1.6`:

1. A natureza `importacao` passa a vir só do tipo documental: contrato de câmbio, proforma, commercial invoice ou solicitação de numerário. Lugar não entra mais.
2. Composição em moeda estrangeira: um valor em moeda estrangeira que aparece em no máximo 3 objetos e liga dois documentos de composição da importação é vínculo forte.
3. Parte distintiva compartilhada: o vínculo entre documentos do mesmo ciclo de vida é forte quando valem as quatro condições:
   - o nome tem 2 ou mais palavras de 5 ou mais letras, e nenhuma delas é genérica;
   - cada palavra aparece em no máximo 3 objetos;
   - a própria parte aparece em no máximo 3 objetos;
   - não há conflito de valor na mesma moeda.

   Fornecedor recorrente não liga por nome e vira candidato.
4. Lugares deixaram de ser lista no código. Só os locais da configuração privada geram claim `local`, pela regra `place.config`. A versão efetiva das claims inclui a assinatura desses locais (`claims-1.1.15+cfgNNNNNNNN`).

## 0.3 Evidência (reproduzível na VPS)

| Verificação | Resultado |
|---|---|
| Testes automatizados | 67 de 67, local e na VPS: 52 originais + T11 (6) + T12 (4) + T13 (5) |
| Cadeia sintética com fornecedores, cidades e identificadores inventados | a V1.1.1 divide a cadeia em 3 operações; a V1.1.2 junta numa só, sem nenhuma claim de lugar |
| Mesma cadeia com nomes substituídos por equivalentes | estrutura idêntica |
| Fornecedor recorrente em 4 objetos; NF e título com valores diferentes; duas proformas com o mesmo valor e invoices diferentes | não fundem (testes T11d a T11f) |
| Banco real, comparando V1.1.1 e V1.1.2 | 315 de 315 operações com a mesma estrutura de evidências; 94 ambiguidades idênticas; títulos e motivos idênticos |
| Caso I sem nenhum lugar configurado | idêntico |
| Equivalência do extrator (4362 unidades) | com locais equivalentes aos da lista antiga, 1 unidade difere (um apelido de grafia da lista estrangeira); com a configuração real, só somem os lugares estrangeiros da lista antiga |
| Claims reextraídas pelo executor isolado | 20323, contra 20351 antes; as 28 a menos são só os lugares estrangeiros |
| Amostras 1 e 2 | 0 mudanças de predição em 166 e 81 itens; métricas da amostra 1 idênticas |
| Determinismo | 3 sementes de hash, mesmo hash da saída completa |
| Camada temática | 39 itens idênticos com a configuração privada |
| Relatórios diário e semanal | idênticos com o mesmo corte de conhecimento; só a linha de versão muda |
| Idempotência | segundo ciclo de correlação com 0 alteradas e 348 inalteradas |

Sem nenhum lugar configurado, só 2 operações mudam: `OP-ENG-37033895D6` e `OP-ENG-9107E3B096` perdem uma evidência cada, e a primeira passa de consolidada a provisória. As duas usavam locais de obra nacionais como contexto.

## 0.4 Configuração privada

O arquivo `state/isis_engelinhas_intelligence/config_privada.json` fica na VPS, com chmod 600 e fora do git. Ele guarda:
- grupos lidos e o rótulo da conta coletora;
- participantes internos (usados pela camada temática);
- cidade sede e locais de obra;
- termos extras por tema e parceiros de antecipação;
- `publicos_permitidos`, usado só pela sentinela.

Comportamentos:
- **Sem o arquivo:** a coleta fica fechada (nenhum grupo é lido e nada é marcado como apagado) e não há locais nem participantes.
- **Chave desconhecida:** é ignorada e listada.
- **Mudança de locais:** muda a versão efetiva das claims.

Referência completa em `docs/SEGURANCA_PUBLICACAO.md`.

## 0.5 Trava de claims desatualizadas (falha material encontrada na implantação)

Com a versão das claims dependendo da configuração, um `correlate` avulso depois de editar os locais, sem antes rodar `claims`, teria marcado todas as operações como superadas.

A correção tem três partes:
- `claims.claims_desatualizadas()`;
- a correlação recusa rodar e não altera nada;
- o relatório avisa e não avalia as listas.

O teste T12d cobre o cenário. O comando `cycle` não é afetado, porque roda `claims` antes de `correlate`.

## 0.6 Sentinela de publicação

O módulo é `privacidade.py`, feito só com a biblioteca padrão e sem rede. Ele roda no hook `.githooks/pre-commit`, no teste T13, no GitHub Actions `sentinela-publicacao` e na VPS com os termos privados. Nunca imprime o valor encontrado.

Resultado nesta entrega:
- pacote e documentação: 0 bloqueios nos padrões genéricos;
- checagem com termos privados na VPS: 0 bloqueios e 313 avisos, todos revisados (palavras genéricas, nomes de bancos públicos e o nome do módulo).

A checagem achou e corrigiu nos testes da V1.1.1:
- duas linhas de boleto sintéticas que reaproveitavam vencimento e valor de boletos reais;
- dois nomes de prefeituras presentes no corpus.

Os dois casos foram trocados por equivalentes sintéticos, conferidos fora do corpus.

## 0.7 Ganho marginal e encerramento

| Intervenção | Ganho | Situação |
|---|---|---|
| Regra geral de lugares (natureza, composição estrangeira, parte distintiva) | alto: tira a dependência do Caso I e vale para fornecedores e cidades inéditos | feita |
| Configuração privada | alto: tira os dados da empresa do repositório | feita |
| Trava de claims desatualizadas | alto: evita superação em massa a custo baixo | feita |
| Sentinela de publicação | alto: evita a repetição do incidente | feita |
| Lista de países para a natureza | nulo: nenhuma natureza depende de lugar | não feita |
| Refinar avisos genéricos da sentinela | baixo | não feita |
| Recalibrar a revocação | médio, mas muda o equilíbrio aprovado entre precisão e revocação | fora do escopo |

## 0.8 Limitações declaradas (dentro da arquitetura determinística)

1. A revocação de identidade continua conservadora. Na amostra 1: 24,3% de ligações fortes e 82,9% contando candidatos.
2. A regra de parte distintiva depende da frequência no corpus. Fornecedor com mais de 3 objetos, ou nome curto e genérico, não liga por nome e fica como candidato.
3. A composição em moeda estrangeira só vale para valores que aparecem em até 3 objetos. Valores repetidos não ligam.
4. Locais de obra configurados ainda contam como contexto. Sem eles, 2 operações perdem uma evidência cada (0.3).
5. A sentinela fora da VPS não reconhece nomes próprios. O hook depende de ativação em cada clone e o CI só detecta depois do push.
6. A história desta branch ainda guarda o código da V1.1 à V1.1.1, com nomes de participantes, o identificador do grupo e cidades. Pela opção B, aprovada pelo Valmont, esse resíduo fica aceito com o repositório privado e não há nova reescrita (0.13).
7. Continuam valendo os itens 1 a 6 da seção A1.

## 0.9 Implantação, backup e rollback

- **Código na VPS:** idêntico ao repositório. Hash agregado dos `.py` do pacote: `c1a872cc62cb5f54ac3eb182a38b4e01d88af82258fdd2a0a1940e81c7c593d1`.
- **Backup:** `/root/.openclaw/_backups_seguros/isis_engelinhas_intelligence-v1111-antes-v112-20261212`. Contém:
  - o código da V1.1.1;
  - o banco antes da V1.1.2, com integridade conferida;
  - o código intermediário;
  - a configuração privada anterior.
- **Rollback:** restaurar o código e o banco desse backup. Como sobrescreve o estado atual, precisa do OK do Valmont.
- O motor continua passivo, sem serviço e sem timer.

## 0.10 Decisões para o Valmont (atualizadas)

1. Os itens 1 a 7 da seção A9 continuam pendentes.
2. **Expurgo e visibilidade:** a opção B foi aprovada (repositório privado, sem nova reescrita). O estado está em 0.13 e as ações do titular em 0.15.
3. O item 9 da seção A9 está resolvido: a detecção de lugares foi generalizada e os resíduos saíram para a configuração privada.
4. **Token do GitHub de outro repositório:** a avaliação foi corrigida em 0.13. O backup do script não guardava o valor. O token fica num arquivo de segredos (600) e não tem consumidor ativo. A revogação é do titular (0.15).
5. **Dados pessoais em testes de outras branches:** decisão do titular. Esses módulos estão fora deste escopo.

## 0.11 Como reproduzir

Na VPS:

1. Testes: `cd /root/.openclaw/workspace/tools && python3 -m unittest isis_engelinhas_intelligence.tests.test_motor`.
2. Ciclo em sombra, pelo executor isolado:
   - `bash isis_engelinhas_intelligence/run_isolated.sh --wait <sufixo> claims`;
   - depois `... correlate`;
   - uma segunda correlação deve dar 0 alteradas.
3. Comparações em memória, sem escrita: `homologacao/dev_gaz/ops_full.py` e `homologacao/dev_gaz/tema_mem.py`. As saídas ficam em `homologacao/dev_gaz/out/real/`.
4. Sentinela com termos privados: `python3 -m isis_engelinhas_intelligence.privacidade --arquivos <pasta> --termos-privados <config_privada.json> --banco <engelinhas_intel.sqlite3>`.

## 0.12 Encerramento da V1.1.2

Os refinamentos do motor estão encerrados. Nenhuma linha de código do motor mudou depois da implantação da V1.1.2. Esta rodada mexeu só em documentação e em artefatos de segurança fora do motor.

Invariantes conferidos em 12/12/2026:

| Invariante | Evidência |
|---|---|
| 67 testes | 67 de 67, no repositório e na VPS, com `TMPDIR` isolado em `homologacao/tmp_testes_v112` |
| Código implantado | hash agregado dos `.py` igual no repositório e na VPS: `c1a872cc62cb5f54ac3eb182a38b4e01d88af82258fdd2a0a1940e81c7c593d1` |
| Configuração privada | `config_privada.json` com 600, dono root, fora do git; sha256 (16) `9a2ad725b5186328`, o mesmo da implantação |
| Isolamento | ciclos só pelo `run_isolated.sh`, em unidade transitória sem rede (`PrivateNetwork` e `IPAddressDeny`). Não há unidade systemd, timer ou cron do motor. As unidades com "engelinhas" no nome pertencem a outros sistemas e não foram tocadas |
| Consumo zero de cotas externas | o pacote não importa biblioteca de rede. Os nomes de módulos de LLM, de transcrição e de rede aparecem só na lista de importações proibidas e no inventário do baseline. Os subprocessos são locais: git (sentinela), tesseract, pdftotext, e systemctl e pm2 em leitura (baseline) |
| Modo sombra | sem alertas, agendamentos, envios ou integração financeira. Banco do motor íntegro (`quick_check` ok, 20323 claims) |

## 0.13 Contenção do incidente de publicação (estado final)

| Medida | Estado |
|---|---|
| Reescrita da branch para retirar dados bancários e de pagamento | feita antes, com force-with-lease e backup protegido |
| Nova reescrita | não feita: a opção B atende sem ela |
| Dependências da visibilidade pública | nenhuma. Verificado: <ul><li>VPS Valmont e a segunda VPS do titular: código, configuração, cron, systemd e credenciais git</li><li>pontas das 12 branches: 0 URLs de download do próprio repositório</li><li>GitHub: 0 forks, 0 pull requests, 0 tags, 0 releases, Pages desligado, 0 estrelas e 0 observadores</li></ul> |
| Histórico antigo | bundle completo na área privada permanente da VPS. `git bundle verify` ok; mesma lista de 10 commits e mesma árvore final do backup da reescrita |
| Privatização | o proxy da sessão de nuvem recusa escrita de configurações do repositório (HTTP 403). Fica com o titular (0.15) |
| Linha de base anônima, antes da privatização | HTTP 200 na API, na página, no tarball da branch e nos 4 commits retirados. O verificador espera 404 em todas as linhas depois da privatização |
| Pedido de expurgo | texto final pronto, sem dado sensível. Envio do titular |
| Token do GitHub de outro repositório | ver abaixo |
| Relatório do incidente | versão final na área privada permanente, fora do GitHub |

**Token do GitHub de outro repositório (avaliação corrigida):**

1. O backup do script de publicação não guardava o valor. A URL remota usava uma variável lida de um arquivo de segredos (600).
2. O backup saiu da pasta de ferramentas e foi para a área protegida (600).
3. O token é clássico, com escopo `repo` e sem validade. Por isso alcança também este repositório.
4. Varredura de 77 GB na VPS:
   - o valor está só no arquivo de segredos e numa cópia de outro sistema, num diretório de teste de restauração (600);
   - não aparece em sessões, logs, memória ou backups;
   - o clone local do outro repositório não tem credencial no remote.
5. Não há consumidor ativo:
   - o script atual publica por outro serviço, sem GitHub;
   - nenhum dos timers ou ferramentas lê o token;
   - o último push no outro repositório coincide com a troca de serviço, em agosto.
6. A revogação não afeta a integração de agenda.
7. Na área protegida há um kit de rotação (`trocar_token_agenda.sh`):
   - lê o token novo sem eco;
   - valida escrita só no repositório de destino;
   - avisa se o token alcança este repositório;
   - grava com 600 e com backup;
   - só esvazia a linha depois de confirmar que o token antigo morreu (HTTP 401).

**Área privada permanente:** `/root/.openclaw/_backups_seguros/incidente-publicacao-github-20261212/` (700). Contém:
- `documentos/`: relatório final e pedido de expurgo;
- o bundle do histórico antigo;
- `evidencias_historico/`: mapa de commits e verificações da reescrita, com valores reais (não publicar);
- `token_agenda/`: backup movido, auditoria mascarada e kit de rotação;
- o verificador anônimo e a linha de base;
- `MANIFESTO.sha256` (18 arquivos; sha256 do manifesto, 16 primeiros: `bfb18c0077ddb31e`).

## 0.14 Guia de auditoria independente

Os comandos são só de leitura, exceto onde indicado.

1. **Repositório:**
   - suíte: `cd src && PYTHONPATH=. python3 -m unittest isis_engelinhas_intelligence.tests.test_motor` (esperado: 67 OK);
   - sentinela: `python3 src/isis_engelinhas_intelligence/privacidade.py --arquivos src/isis_engelinhas_intelligence docs .githooks .github` (esperado: 0 bloqueios);
   - linhas adicionadas num intervalo: `--intervalo <base> HEAD`.
2. **VPS, código:**
   - `cd /root/.openclaw/workspace/tools/isis_engelinhas_intelligence && find . -name '*.py' -not -path '*/__pycache__/*' | LC_ALL=C sort | xargs sha256sum | sha256sum` (esperado: o hash de 0.12);
   - testes: `cd /root/.openclaw/workspace/tools && TMPDIR=<pasta de homologação> python3 -m unittest isis_engelinhas_intelligence.tests.test_motor`.
3. **VPS, termos privados:** o comando de 0.11, item 4, sobre os arquivos que serão publicados (esperado: 0 bloqueios). Os avisos são palavras genéricas e se revisam na VPS com `--revelar`.
4. **VPS, isolamento:**
   - `systemctl list-units --all` e `crontab -l` sem nada que chame `isis_engelinhas_intelligence`;
   - `grep -n 'PrivateNetwork\|IPAddressDeny' run_isolated.sh`.
5. **Área privada:**
   - `sha256sum -c MANIFESTO.sha256` dentro da área;
   - `git bundle verify` e `git bundle list-heads` no bundle.
6. **Visibilidade:** `bash verificar_privatizacao.sh` dentro da área. Antes da privatização dá 200; depois, o esperado é 404 em todas as linhas. O resultado fica salvo na própria área.
7. **Token:** `bash token_agenda/trocar_token_agenda.sh --verificar`. Mostra HTTP, escopo e hash truncado, nunca o valor. Antes da revogação dá 200; depois, 401.
8. **O que não deve aparecer no repositório:** identificadores dos commits retirados, valores reais, nomes de terceiros, grupos, contas e locais da empresa. Uma ocorrência é achado de auditoria.

| Evidência | Onde |
|---|---|
| Comparações V1.1.1 e V1.1.2, Caso I, temática e relatórios | VPS, `state/isis_engelinhas_intelligence/homologacao/dev_gaz/out/real/` |
| Backup da implantação da V1.1.2 (código, banco e configuração anteriores) | VPS, `/root/.openclaw/_backups_seguros/isis_engelinhas_intelligence-v1111-antes-v112-20261212` |
| Varreduras mascaradas das 12 branches e auditoria de dependências | VPS, `homologacao/seguranca_publicacao/` |
| Relatório do incidente, pedido de expurgo, histórico antigo e kit do token | VPS, área privada permanente (0.13) |
| Sentinela no CI | GitHub Actions, workflow `sentinela-publicacao` |

## 0.15 Pendências de segurança que dependem do Valmont

1. **Tornar o repositório privado:** Settings, General, Danger Zone, Change repository visibility, Make private.
   - Antes, confira em Settings o que a sessão não pôde ler: webhooks, deploy keys, colaboradores, environments, secrets e variables.
   - Depois, rode o verificador anônimo (0.14, item 6).
2. **Enviar o pedido de expurgo** ao suporte do GitHub, depois da privatização. O texto está em `documentos/pedido_expurgo_github.md` na área privada. Privatizar não apaga os objetos órfãos.
3. **Revogar o token clássico de outro repositório** em Settings, Developer settings, Personal access tokens, Tokens (classic). Depois, rode `trocar_token_agenda.sh --remover`. Não precisa de substituto, porque a agenda não usa mais o GitHub.
4. **Cópia do token no diretório de teste de restauração:** fica inerte depois da revogação. Apagá-la é decisão do titular, porque o diretório pertence a outro sistema.
5. **Dados pessoais em testes de outras branches** (telefones, JIDs e primeiros nomes): decidir o saneamento por módulo. Com o repositório privado, deixam de ser públicos.
6. **Avaliação jurídica sobre a LGPD:** decidir se comunica o caso à ANPD e aos titulares, porque houve nomes e dados bancários expostos por cerca de 12 horas.
7. **Dados bancários:** tratar como expostos. Vale atenção a boleto ou dado de pagamento alterado que chegue em nome da empresa.
8. **Proteções do GitHub em repositório privado:** a varredura de segredos e a proteção de push podem depender de plano pago. A sentinela própria continua valendo de qualquer jeito.
9. **Observação fora do escopo:** o outro repositório (agenda) é público e tem Pages ativo, e pode ainda servir a última agenda publicada em agosto. Avaliar se deve ficar privado ou com o Pages desligado.

# Parte A - V1.1.1 (revisão corretiva após auditoria independente, vigente)

Data: 12/12/2026. Ambiente: VPS Valmont. Modo: SOMBRA (nada enviado, nada alterado em sistemas financeiros, nenhuma tarefa criada, nenhum agendamento instalado).

## A1. Veredito V1.1.1

**HOMOLOGADO EM MODO SOMBRA PARA IDENTIDADE DOCUMENTAL E ALERTAS CRÍTICOS, COM LIMITAÇÕES DECLARADAS. CONCILIAÇÃO NÃO HOMOLOGADA COM DADO REAL (depende de fonte autorizada).**

Atendido com evidência reproduzível:

- P0 conciliação: a falha da auditoria foi reproduzida na versão antiga e corrigida na nova, com o mesmo cenário (seção A2.1). 10 testes negativos e 1 controle positivo. Correspondência ambígua fica sempre como candidata.
- P0 casos T e R: as associações indevidas saíram por regras gerais, sem regra por caso (seção A2.2).
- P1 entidades, aliases e ambiguidades: o mecanismo foi implementado. Hoje há 400 entidades, 309 aliases e 111 ambiguidades abertas. Nenhuma contraparte foi inventada: só 1 título usa nome vindo de CNPJ, e é o caso em que a própria linha do extrato traz o nome (seção A2.3).
- P1 relatórios: diário e semanal agora trazem reconstruções executivas com composição, cronologia, mudanças de estado, evidências, divergências, impacto, limitações e ações (seção A2.4).
- P1 generalização: 3 amostras cegas. A de holdout (amostra 2) foi rotulada com o motor congelado e deu precisão de identidade de 92,0% [75,0-97,8] no motor congelado. Os 2 falsos positivos foram corrigidos por regra geral, e a camada de contexto foi auditada numa terceira amostra (seção A4).
- Caso I: continua íntegro como teste de regressão, com as mesmas 23 mensagens do oráculo e os mesmos 8 achados (seção A3). Ressalva: a integridade depende de um verbete de vocabulário derivado do caso (item 7 abaixo).
- Modo sombra: 0 envios, zero inferência externa, isolamento de rede e segregação por empresa mantidos.
- Idempotência e determinismo: comprovados (3 sementes de hash).
- Testes: 52 automatizados passando. A suíte não toca o estado real (seção A6).

Não homologado ou com limite material:

1. Conciliação: nenhuma fonte de extrato ou exportação do Omie foi autorizada.
   - A lista `contas_autorizadas` está vazia.
   - Por isso "conciliado" e "liquidação verificada" nunca são afirmados.
   - A lógica estrita foi testada só com dados sintéticos.
2. Revocação de identidade conservadora: o motor prefere não fundir quando falta prova. Na amostra 2, a revocação foi de 64,3% com o motor final (medida não independente; seção A4), mas 96,4% dos casos ficam sinalizados como candidatos para revisão humana.
3. Contraparte no título: só 37 de 315 operações financeiras ativas têm contraparte nomeada. Na amostra 2, o rotulador identificou a contraparte em 21 de 24 operações em que o motor não a nomeou.
4. Taxonomia de natureza: houve concordância de só 37,5% com o rotulador na amostra 2, e 231 de 315 operações estão em `financeira_outros`. A natureza é indicativa e não deve sustentar decisão.
5. Camada de contexto por proximidade: as ligações mantidas tiveram 84,8% de precisão [69,1-93,3]. Por isso, desde a corr-1.1.5, proximidade sozinha não sustenta achado crítico.
6. Cobertura documental incompleta: 688 mensagens (15,3%) têm mídia ausente na origem (seção A7). Nada é inferido sobre mídia ausente.
7. Dependência de vocabulário no Caso I (encontrada na revisão de 12/12/2026, seção A3): a lista geral de lugares do extrator, criada na V1.1, contém a cidade do fornecedor do Caso I. Sem esse verbete, o Caso I perde 7 de 38 evidências e 5 de 8 achados, inclusive o crítico. O verbete vale para qualquer documento que cite a cidade, mas foi derivado do caso; por isso o crítico do Caso I não prova, sozinho, generalização. Resolvido na V1.1.2 por regra geral (parte 0).

Recomendação (mantida): ativar de forma controlada apenas alertas CRÍTICOS de operações documentadas, com o relatório diário em revisão humana por 2 semanas, depois das decisões da seção A9.

## A2. O que mudou, por item da auditoria

### A2.1 P0 conciliação (`imports.py`, `imports-1.1.1`)

Falha reproduzida: `homologacao/repro_conciliacao_auditoria.py` roda a versão antiga (backup `imports_v110_antes_1111.py.bak`) e a nova sobre o mesmo cenário sintético. Na antiga:

- uma TED foi conciliada contra o extrato de outra empresa, só pelo valor e pela janela de data, e marcada como integralmente conciliada;
- um título foi marcado como baixado por uma linha do Omie de outra contraparte com o mesmo valor.

Na nova, as duas correspondências são vetadas. Saída: `REPRODUZIDO NA ANTIGA E CORRIGIDO NA NOVA: True`.

Regras novas:

- Importador:
  - a conta declarada (`--conta`) precisa bater com a do arquivo;
  - o status registra `importado`, `importado_sem_conta` ou `importado_conta_nao_autorizada`, conferido com `config.conciliacao.contas_autorizadas[empresa]`.
- Par com extrato (`_bank_pair`): vetos em ordem.
  1. Tipo ou moeda.
  2. Valor.
  3. Sinal: antecipação espera crédito; pagamento espera débito.
  4. Conta não autorizada para a empresa (segregação).
  5. Conta de origem do comprovante diferente da conta do extrato.
  6. Data de execução fora de [-1, +3] dias, ou vencimento fora de ±5 dias.
  7. Contraparte divergente sem referência documental em comum.
  - Fora dos vetos, só confirma se houver contraparte ou referência documental.
- Par com título do Omie (`_omie_pair`): vetos por contraparte divergente, NF diferente, ou previsão/vencimento fora de ±5 dias.
- Unicidade: um par só é confirmado se não falta nenhum critério e se é único dos dois lados. Caso contrário vai para `conciliacao_candidatas`, com o motivo. Os vetos ficam registrados no componente.
- `integralmente_conciliada` exige:
  - todos os componentes de pagamento em reais conciliados;
  - títulos do ERP baixados;
  - nenhuma ambiguidade;
  - nenhum achado crítico ou de ação.
- Lacunas explícitas: `conciliacao_ambigua`, `conciliacao_parcial`, `conciliacao_nao_verificada`.

Testes negativos (`T05ConciliacaoEstrita`):

| Teste | Cenário |
|---|---|
| a | Outra empresa ou conta, mesmo valor: não concilia |
| a2 | Conta de origem diferente |
| b | Outra contraparte |
| c | Duas linhas idênticas: ambas candidatas |
| d | Título do Omie de outra contraparte não é baixado |
| e | Mesma contraparte com data a 30 dias: vetado |
| f | Uma entrada contra dois componentes iguais: ambígua |
| g | Crédito contra pagamento: veto de sinal |
| g2 | Data fora da janela |
| h | Controle positivo: concilia com conta autorizada |

### A2.2 P0 Caso T (`OP-ENG-9610200AFA`) e Caso R (`OP-ENG-78F70C8115`)

Causa raiz, por função investigada:

- `strength` e `cluster`:
  - Antes, valor igual mais proximidade temporal virava ligação forte.
  - Agora a ligação só é forte com uma destas provas:
    - parte em comum;
    - identificador;
    - percentual declarado;
    - contexto;
    - ciclo documental (compromisso contra transferência, com valor com centavos);
    - mesma família de documento com valor distintivo;
    - rajada ou resposta com valor distintivo.
  - Fora disso, a ligação vira `candidata_valor`: fica visível, não é identidade e não muda estado.
  - Grupos com tokens de contraparte disjuntos são vetados (`contraparte_divergente`).
  - Séries recorrentes da mesma contraparte não se fundem entre meses.
- `attach_collections`:
  - Antes, linha de lista ou planilha era anexada só pelo valor.
  - Agora exige uma destas bases, citada no motivo da evidência:
    - contraparte na mesma linha completa;
    - parte rotulada na linha;
    - código de barras com dígito verificador conferido.
  - Sem isso, a linha vira `candidata_valor`, nível `colecao_so_valor`, e não muda estado: nada de "lançado", "previsto em planilha" ou "transferência comprovada".
  - Vetos: outra contraparte na linha, e datas da linha a mais de 15 dias das do grupo.
- `attach_semantics`:
  - Antes, mensagens de rajada ou vizinhas a uma instrução eram anexadas sem assunto em comum.
  - Agora passam por `ctx_ok`, que verifica:
    - valores próprios;
    - menção a outra entidade;
    - plural com uma única obrigação;
    - âncora em documento com vários itens;
    - palavras de conteúdo sem sobreposição.
  - Desde a corr-1.1.4:
    - documentos-coleção (hubs) não servem de âncora;
    - ligação só por proximidade e sem assunto em comum vira `contexto_candidato`: visível, sem mudar estado e sem contar para consolidação.
- `components`:
  - Telas de autorização bancária e planilhas de posição de caixa viraram coleções.
  - Mensagens com várias obrigações são divididas por linha.
  - A natureza "tributo" só vale se houver guia no maior componente.
  - Lotes, tabelas de TEDs e listas "a vencer/vencidos" viram coleções.
- Linhagem: a sucessão entre versões só vale com evidência forte em comum. 29 ligações `fundida_em` falsas foram relabeladas como `sucessao_rejeitada_sem_evidencia_forte`, sem apagar nada.

Resultado (evidência `homologacao/evidencias_v1111/` (arquivo de evidência dos casos T e R, SHA-256 abaixo), idêntica à da rodada anterior):

- Caso T: a `OP-ENG-9610200AFA` foi superada pela `OP-ENG-390E7C0B28`, que mantém só a evidência forte da rescisão.
  - As telas de autorização com o valor do Caso T ficaram como `candidata_valor`.
  - A natureza "tributo" errada saiu.
  - O segundo favorecido da mesma imagem virou operação própria.
- Caso R: a `OP-ENG-78F70C8115` foi superada sem sucessora. Seus objetos eram capturas da grade do Omie, hoje coleções.
  - A obrigação aparece no relatório na seção "Obrigações vistas só em listas".
  - As linhas de planilha que continuam ligadas a outra operação nomeiam essa contraparte na própria linha, e o motivo diz isso.

### A2.3 P1 entidades, aliases e ambiguidades (`entities.py`, `entidades-1.1.1`)

Por que as tabelas estavam vazias: a V1.1 criou as tabelas, mas não tinha resolvedor. Agora existe um, conservador:

- Entidades:
  - `pj_cnpj`: CNPJ válido de terceiro. O nome só é ligado ao CNPJ em documento unitário, com no máximo 2 CNPJs e 3 partes por unidade, vizinhos a até 160 caracteres e sem nada no meio.
  - `contraparte_nome`: parte rotulada sem CNPJ ligado.
  - Os ids são estáveis (hash).
  - Resultado: 400 entidades, sendo 274 por nome e 126 por CNPJ, 108 delas sem nome confiável e rotuladas "CNPJ ...".
- Aliases (309):
  - `confirmado_cnpj`;
  - `nome_proprio`;
  - `candidato_grafia`: grafia parecida sem CNPJ em comum. Nunca é usado para identidade.
- Ambiguidades: `cnpj_com_nomes_divergentes`, `nome_com_varios_cnpj`, `grafia_semelhante_cnpj_diferente`, `possivel_mesma_contraparte`. Por operação: `objeto_com_mais_de_um_grupo`, `vinculo_candidato`, `conciliacao_candidata`.
  - Fila hoje: 111 abertas (1 CNPJ com nomes divergentes, 16 possíveis mesma contraparte, 94 vínculos candidatos) e 30 obsoletas.
  - Ids estáveis; a data de criação é preservada.
- Salvaguardas:
  - bancos não viram contraparte;
  - CNPJ de assinatura digital não vira contraparte;
  - nome ligado a vários CNPJs é marcado como ambíguo;
  - tributo não ganha título por CNPJ.
- Consulta nova: `cli entidades <termo>` (contrato `entidades/1`).

### A2.4 P1 relatórios (`report.py`)

Cada operação relevante vira uma reconstrução com estas partes:

- composição: estado, conciliação e vetos;
- cronologia: data do fato separada da data em que se soube;
- mudanças de estado (no período e no histórico);
- evidências por força;
- divergências;
- impacto (valores e prazo);
- limitações;
- ações necessárias;
- vínculos candidatos não fundidos;
- entidades.

O Markdown tem 9 seções: Resumo executivo, Exceções, Reconstruções executivas, Operações novas e atualizadas, Obrigações vistas só em listas, Fila de ambiguidades, Decisões para o Valmont, Cobertura documental, Limitações.

Outras regras:

- Autores nunca são citados.
- Dados bancários são mascarados.
- A saída é determinista com `--ate`: mesmo SHA em duas execuções, com teste automatizado.
- Itens de lista sem operação são listados linha a linha. Linhas de total ou saldo são excluídas, e repetições de listas anteriores são marcadas.
- A cobertura documental do período vem explícita.

### A2.5 Rodadas de correção após a amostra 1 (F1 a F8) e depois

- F1: conflito de identificador (invoice, referência de importação, contrato, linha digitável, código de barras) impede fusão.
- F2: lotes de comprovantes, tabelas de TEDs e listas "a vencer/vencidos" viram coleções.
- F3: série recorrente da mesma contraparte não funde meses diferentes.
- F4: linha de coleção com data a mais de 15 dias do grupo não é anexada.
- F5: palavras genéricas de razão social (construtora, transportadora, consórcio etc.) não contam como contraparte.
- F6: `ctx_ok` para contexto.
- F7: "finalidade comum" só vale para textos curtos.
- F8: a frequência de valores com centavos é contada por documento distinto.
- `claims-1.1.14`: código de barras derivado da linha digitável, de arrecadação de 48 dígitos ou de código de 44 dígitos, sempre com dígitos verificadores conferidos.
- corr-1.1.3: correção de determinismo (ordem fixa nos conflitos); cada evidência de coleção registra a base auditável.
- corr-1.1.4: hubs não ancoram contexto; criada a força `contexto_candidato`; verbos de rotina conjugados (coloque, lancei, paguei...) não contam como assunto novo.
- corr-1.1.5 (trava de materialidade): mensagens ligadas só por proximidade e que não trazem o valor da própria operação não sustentam achado crítico sozinhas. O achado fica limitado a "preciso de ação", com `base_so_por_proximidade: true` e a ação começando por "Confirmar". Nos dados reais nenhum crítico caiu; só o achado de classificação do Caso I, que já era "preciso de ação", ganhou a marca.

## A3. Caso I (regressão obrigatória, `OP-ENG-DC67671871`)

Depois de cada rodada (corr-1.1.1 a 1.1.5, claims-1.1.13 e 1.1.14):

- Operação consolidada, com as 23 mensagens do oráculo presentes (faltam: nenhuma).
- Os mesmos 8 achados:
  - 1 crítico: título em aberto com desembolsos prévios, sustentado por 2 TEDs documentadas e pela declaração em resposta explícita no áudio;
  - 2 "preciso de ação": diferença nominal e classificação divergente;
  - 5 informativos.
- Lacuna única: `conciliacao_nao_verificada`.

Nenhuma regra cita os valores ou as mensagens do Caso I. Correção feita em 12/12/2026: a lista geral de lugares do extrator (`claims.py`, criada na V1.1) contém a cidade do fornecedor do Caso I. Esse verbete alimenta o indício de "mesmo local" e a natureza "importação" para qualquer documento que cite a cidade. Num teste em memória, sem gravar nada (`homologacao/varredura_repo/teste_sem_verbete_cidade.py`, saída `teste_sem_verbete_cidade.out.txt`), retirar o verbete faz o Caso I perder 7 de 38 evidências e 5 de 8 achados, inclusive o crítico. A afirmação anterior de que nenhuma regra citava o caso era imprecisa. A decisão sobre generalizar a detecção de lugares ou retirar o verbete está na seção A9.

As regressões do Caso I surgidas no caminho foram corrigidas por regra geral:

- o veto de série inerte;
- a regra de vários valores, que excluía documentos de composição;
- o ciclo documental;
- o contexto não transitivo.

## A4. Generalização: desenho e métricas

Como as amostras foram feitas:

- Sorteio determinista por semente.
- Rotuladores cegos: agentes separados, sem acesso às tabelas do motor nem ao gabarito.
- Intervalos de Wilson a 95%.
- "Candidato" significa ligação visível para revisão humana, que não é identidade.

### Amostra 1 (desenvolvimento; semente 20261212; 166 itens em 13 estratos)

Estratos:

| Estrato | Itens |
|---|---|
| E1 fundidos pelo motor | 10 |
| E1b associada por contexto | 25 |
| E2 mesmo valor, contrapartes diferentes | 12 |
| E3 recorrente, mesma contraparte | 4 |
| E4 mesmo valor sem contraparte | 25 |
| E5 guias | 15 |
| E6 antecipações | 3 |
| E7 registros ERP | 5 |
| E8 cancelamentos e estornos | 2 |
| E9a item de lista com contraparte na linha | 9 |
| E9b item de lista só por valor | 12 |
| E10 operações | 29 |
| E11 conteúdo financeiro sem operação | 15 |

Resultados:

| Motor | VP | FP | FN | VN | Precisão | Revocação | Especificidade | Revocação com candidatos |
|---|---|---|---|---|---|---|---|---|
| corr-1.1.1 (antes das correções) | 28 | 15 | 42 | 23 | 65,1% [50,2-77,6] | 40,0% [29,3-51,7] | 60,5% | n/d |
| corr-1.1.3 (pós-correção, desenvolvimento) | 21 | 0 | 49 | 38 | 100% [84,5-100] | 30,0% [20,5-41,5] | 100% [90,8-100] | 82,9% |
| corr-1.1.5 (final, desenvolvimento) | 17 | 0 | 53 | 38 | 100% [81,6-100] | 24,3% [15,8-35,5] | 100% [90,8-100] | 82,9% |

Esta amostra serviu para diagnosticar as regras. Os números pós-correção são otimistas e não medem generalização. As causas dos 15 FP originais foram:

- faturas de outras empresas fundidas por rajada;
- aluguel recorrente fundido entre meses;
- ponte por lote de guias;
- códigos de barras diferentes;
- finalidade ampla;
- erros de contexto;
- token genérico.

### Amostra 2 (holdout; semente 20261213; 81 itens)

Desenho:

- Exclui todas as mensagens da amostra 1, seus vizinhos de contexto e as 23 operações diagnosticadas.
- Ids opacos e embaralhados; os lotes não indicam o estrato.
- O motor foi congelado antes do primeiro rótulo: `congelamento_motor.txt`, gravado às 04:45:41Z com 0 rótulos existentes.

Composição:

| Estrato | Itens |
|---|---|
| E1 | 1 |
| E1b | 25 |
| E4 | 4 |
| E4b mesmo valor, mensagem não consolidada | 10 |
| E5 | 5 |
| E9b | 10 |
| E10 | 24 |
| E11 | 2 |

Níveis de independência:

- A: 51 itens sem nada visto no desenvolvimento.
- B: 30 itens em que o par nunca foi rotulado, mas uma mensagem ou operação já tinha aparecido.

| Motor | VP | FP | FN | VN | Indet. | Precisão | Revocação | Especificidade | Revocação com candidatos |
|---|---|---|---|---|---|---|---|---|---|
| corr-1.1.3 congelado (**medida independente**) | 23 | 2 | 5 | 9 | 6 | 92,0% [75,0-97,8] | 82,1% [64,4-92,1] | 81,8% [52,3-94,9] | 96,4% |
| corr-1.1.5 final (não independente: regras ajustadas depois dos rótulos) | 18 | 0 | 10 | 11 | 6 | 100% [82,4-100] | 64,3% [45,8-79,3] | 100% [74,1-100] | 96,4% |

Por estrato, no motor congelado:

| Estrato | Resultado |
|---|---|
| E1 | 1 VP |
| E1b | 17 VP, 2 FP, 6 indeterminados |
| E4 | 4 FN, todos sinalizados como candidatos |
| E4b | 5 VP, 4 VN, 1 FN |
| E5 | 5 VN |
| E9b | 10 itens que o rotulador considerou a mesma obrigação; o motor os mantém como candidatos, por desenho |

E10 (24 operações):

- unicidade correta em 87,5%;
- natureza concordante em 9 de 24 (37,5%);
- contraparte: o motor não nomeou em 21 casos em que o rotulador nomeou; quando nomeou, 2 de 3 concordam.

E11: 1 de 2 mensagens deveria ter virado operação e não virou.

Os 2 FP do holdout:

- uma imagem de lista com 12 valores, anexada por vizinhança de instrução através de um valor coincidente;
- uma mensagem de rajada sobre outro assunto.

Os dois foram corrigidos de forma geral na corr-1.1.4: hubs não ancoram contexto, e proximidade sem assunto comum vira candidata. Isso custou revocação, que é a diferença entre as duas linhas da tabela.

Lacuna de cobertura do holdout: a população se esgotou.

- Só existem 374 mensagens com valor fora de coleções, e 129 já tinham sido rotuladas na amostra 1.
- Todo o histórico do grupo (desde 08/2025) já estava ingerido, então não existe holdout temporal.
- Os estratos E2, E3, E6, E7, E8 e E9a não têm item no holdout. Para eles, a única medida é a da amostra 1, que é de desenvolvimento.

### Amostra 3 (camada de contexto; semente 20261214; 74 itens)

Desenho:

- Criada depois do congelamento da corr-1.1.4 (`congelamento_corr114.txt`, gravado às 05:09:17Z com 0 arquivos da amostra 3).
- A corr-1.1.5 não muda ligações (são idênticas às da 1.1.4), então a amostra também é independente para a versão final.
- População: 108 ligações mantidas, 45 rebaixadas a candidatas, 1 nova candidata, 5 removidas.
- Ficaram de fora 38 pares já rotulados e 47 itens do desenvolvimento.

| Grupo | Sim | Não | Indet. | Acerto |
|---|---|---|---|---|
| Contexto mantido | 28 | 5 | 13 | 84,8% [69,1-93,3] |
| Rebaixado a candidato | 15 | 5 | 5 | 75,0% [53,1-88,8] |
| Removido (hub) | 2 | 0 | 0 | as 2 remoções corretas |
| Novo candidato | 0 | 1 | 0 | |

Por motivo da ligação:

| Motivo | Sim | Não | Indet. |
|---|---|---|---|
| Resposta | 7 | 0 | 7 |
| Vizinha a instrução | 12 | 2 | 3 |
| Rajada | 26 | 8 | 8 |

Leitura:

- A heurística lexical separa pouco: candidatos acertam 75% e mantidos 85%.
- A precisão de identidade dessas ligações foi de 81,8% [69,7-89,8] na corr-1.1.3 e de 84,8% [69,1-93,3] na 1.1.4/1.1.5.
- 17 ligações verdadeiras deixaram de ser afirmadas, mas 15 delas continuam visíveis como candidatas.
- 6 ligações falsas foram evitadas.
- Daí a decisão da corr-1.1.5: em vez de rebaixar toda proximidade, o que tiraria do Caso I um achado de ação correto, impedir que proximidade sozinha sustente crítico.

## A5. Ciclo final no banco real (sombra, pelo executor isolado)

Retrato antes: `engelinhas_intel_antes_corr115_...sqlite3`. Seu estado lógico é igual ao do fim da rodada corr-1.1.3, ou seja, nada mudou fora do executor.

| Job | Etapa | Resultado |
|---|---|---|
| 61 | correlate | 0 novas, 16 alteradas, 332 inalteradas, 0 superadas; 315 operações financeiras, 33 temáticas |
| 62 | alerts | 0 novos, 100 silenciados, 1 suprimido como retroativo (troca de regra no achado do Caso I), 3 superados, **0 enviados** |
| 63 | correlate (idempotência) | 0 alteradas, 348 inalteradas |
| 64 | alerts (idempotência) | 0 novos, 101 silenciados |

Estado final:

- Operações: 53 consolidadas e 295 provisórias (315 financeiras mais 33 temáticas); 82 superadas.
- Achados abertos: 1 crítico (Caso I), 2 "preciso de ação", 98 informativos.
- Alertas em sombra:
  - 1 atualizado (o crítico do Caso I);
  - 214 superados;
  - 53 suprimidos de backfill;
  - 42 suprimidos como retroativos.
- Evidências por força: 337 forte, 27 média, 275 contexto, 46 contexto candidato, 110 candidata por valor.
- Fila simulada de alertas: só arquivo, `enviado: false`.

Histórico dos ciclos reais V1.1.1:

| Jobs | Versão | Resultado |
|---|---|---|
| 42-43 | claims-1.1.13 / corr-1.1.1 | 34 novas, 279 alteradas, 46 superadas |
| Reparo de linhagem | | 29 |
| 48-51 | corr-1.1.2 | 11 novas, 108 alteradas, 8 superadas; idempotente |
| 52-56 | claims-1.1.14 | 20.351 afirmações, 113 códigos de barras; 57 alteradas, 3 superadas; idempotente |
| 57-60 | corr-1.1.3 | 0 alteradas |
| 61-64 | corr-1.1.5 | acima |

Determinismo da versão final: hash `7c8febd5b00929e9` para as sementes 0, 1 e 987654.

## A6. Integridade de infraestrutura e isolamento dos testes

Comparação de linha de base (`baseline_antes_20261211T220354.json` contra `baseline_v1111_final_20261212T140031Z.json`):

- `arquivos_alterados: []`, `servicos_sumiram: []`, `pm2_mudou: {}`.
- `servicos_mudaram`: 4 serviços existentes, todos disparados pelos próprios timers, com resultado `success` no journal:
  - `isis-eventos` (06:40);
  - `isis-vps-radar-suite` (07:49);
  - `isis-menus-whatsapp` e seu timer (rodando no instante da coleta).
  - Nenhum foi tocado por este trabalho.
- `servicos_novos`: só o timer transitório `isis-foto-conta-202612121608`, criado pela rotina existente de foto.

O motor não tem unidade systemd, timer nem cron:

- nenhum arquivo em `/etc/systemd/system`, cron ou spool cita o motor;
- as unidades com "engelinhas" no nome (watchdog, radar, mention-watch, backup) são anteriores, de setembro e novembro, e não pertencem ao motor.

Testes: todos os caminhos de escrita apontam para pasta temporária.

- Na rodada da V1.1.1, o hash do estado real fora de `homologacao/` foi o mesmo antes e depois da suíte.
- A pasta `imports/` continuou com 0 arquivos.
- As pastas temporárias criadas pela suíte rodada direto foram movidas para `homologacao/tmp_testes_fora_do_worker/`.

Zero inferência:

- Teste automatizado que varre a árvore sintática do código.
- A prova de rede bloqueada da V1.1 continua válida: o executor não mudou.
- Nenhuma chamada a modelo externo, transcritor do sistema ou CLI.

## A7. Cobertura documental (incompleta, declarada)

| Categoria | Mensagens |
|---|---|
| Conversa sem conteúdo operacional | 2.610 |
| Mídia ausente na origem | 688 (15,3%) |
| Objeto de operação financeira | 334 |
| Conteúdo operacional sem operação | 319 |
| Contexto temático | 158 |
| Contexto financeiro | 132 |
| Mídia lida sem conteúdo operacional | 88 |
| Documento-coleção sem item correspondente | 57 |
| Só candidata por valor | 54 |
| Só contexto candidato | 46 |
| Formato não suportado | 5 |
| Pendente de leitura | 1 |

O total fecha em 4.492 (100%). A mídia ausente é tratada como lacuna explícita no relatório e nas operações, nunca como fato inferido.

## A8. Incidentes e transparência da V1.1.1

O histórico da V1.1 continua na seção 13 da parte B.

1. **Vazamento de dados reais em testes no repositório.**
   - O arquivo de testes publicado num commit anterior desta branch continha:
     - conta e agência bancária reais da empresa;
     - o CNPJ próprio, como chave Pix e numa guia;
     - uma linha digitável real;
     - nomes reais de contrapartes como dados de teste.
   - Este commit corrige daqui para frente: tudo foi trocado por dados sintéticos, conferidos como inexistentes no corpus e com dígitos verificadores válidos.
   - Em 12/12/2026, com autorização do Valmont, o histórico desta branch foi reescrito: o teste antigo foi saneado e o handoff passou a usar códigos neutros (seção A13). Cópias externas e caches anteriores à reescrita não são alcançados por ela.
   - Antes deste commit, os testes novos ainda pendentes também tinham fragmentos da conta e primeiros nomes reais de participantes como autores. Foram trocados antes do commit por fragmentos sintéticos e autores neutros ("Autor Financeiro", "Autor Compras", "Autora Comercial").
2. **Vazamento de cegueira na amostra 1.**
   - Os lotes mostravam o nome do estrato, e os ids eram sequenciais por estrato. O rotulador do lote 3 relatou.
   - Na amostra 2, a correção foi usar ids opacos embaralhados e lotes sem estrato.
   - Por isso, e por ter guiado as correções, a amostra 1 é de desenvolvimento.
3. **Falsos positivos no holdout.** A amostra 2 achou 2 FP no motor congelado.
   - A primeira correção (descartar a ligação) perdia 6 verdadeiros: a revocação caía de 82,1% para 60,7%.
   - Foi refeita como `contexto_candidato`.
   - As métricas da amostra 2 depois disso não são independentes, e estão rotuladas assim.
4. **Limite de uso da API dos rotuladores da amostra 3.** Os agentes atingiram o limite depois de gravar os rótulos.
   - Os arquivos foram validados: completos, válidos e sem conteúdo suspeito.
   - Os relatórios finais de vazamento desses rotuladores não existem.
   - Os lotes tinham sido conferidos contra vazamento antes da distribuição.
5. **Alterações nos testes depois dos congelamentos.** Depois de `congelamento_motor.txt` e de `congelamento_corr114.txt`, `tests/test_motor.py` mudou para trocar dados reais por sintéticos e acrescentar os testes T10. Nenhuma regra do motor congelado foi alterada por isso.
6. **Caso I partido em 3 operações durante a F3.**
   - A bissecção apontou o veto de série. O veto foi restrito a séries com valor e parte em comum.
   - Depois descobri que esse veto estava inerte, por faltar uma chave no dicionário, e corrigi.
   - O Caso I ficou íntegro.
7. **Quebra de determinismo** depois do código de barras: o motivo de conflito dependia da ordem de um conjunto. Corrigido com ordenação e conferido com 3 sementes.
8. **Linhagem falsa.** 29 operações superadas tinham sucessora que só compartilhava corroboração. As ligações foram relabeladas, nada foi apagado, e a sucessão agora exige evidência forte.
9. **Saída perdida.** Um ciclo com saída redirecionada para descarte perdeu o resumo na tela. As estatísticas foram recuperadas da tabela `job_run`, e os ciclos seguintes gravam log.
10. **Mudanças de estado na linha de base final**: explicadas na seção A6. São serviços existentes rodando pelos próprios timers.

## A9. Decisões para o Valmont (atualizadas)

1. Autorizar a ativação e quais níveis vão para a Central de Atenção. Recomendação: só CRÍTICO no início.
2. Horário e canal dos relatórios diário e semanal.
3. Teto de materialidade monetária. Hoje é `None`: nenhum valor foi inventado.
4. Fonte autorizada de extrato (OFX/CSV) e exportação do Omie, e a lista de contas autorizadas da Engelinhas (`conciliacao.contas_autorizadas`). Sem isso a conciliação não sai do teste sintético.
5. Autorizar um agendamento próprio do motor: timer novo, sem mexer nos existentes.
6. Revisar a taxonomia de natureza (hoje 231 de 315 operações estão em `financeira_outros`).
7. Documentos de outras empresas citados no grupo Board ficam no escopo Engelinhas por origem. Decidir se o tomador por CNPJ deve separar escopo.
8. Pedir ao suporte do GitHub o expurgo dos commits antigos em cache e decidir a visibilidade do repositório, hoje público (seção A13).
9. Decidir se o motor deve generalizar a detecção de lugares ou retirar o verbete derivado do Caso I (seção A3), e se os resíduos de código listados na seção A13 devem sair do código versionado para configuração local na VPS. Resolvido na V1.1.2 (parte 0).

## A10. Manifesto final

Código (VPS = repositório, `src/isis_engelinhas_intelligence/`):

| Arquivo | Linhas | SHA-256 (16 primeiros) |
|---|---|---|
| `__init__.py` | 15 | `efd3e4270c097938` |
| `alerts.py` | 171 | `7a424e3ae274e047` |
| `baseline.py` | 123 | `a863c9e3c8ed757f` |
| `claims.py` | 676 | `81ddfbf3b058d772` |
| `cli.py` | 181 | `4cc3e76811a10083` |
| `config.py` | 112 | `e40043c3a13960de` |
| `correlate.py` | 1948 | `cd25f7ea4569b266` |
| `db.py` | 251 | `5647b44b7cef95dc` |
| `entities.py` | 221 | `eb5e100e5e81a161` |
| `extract.py` | 357 | `9289049147d98313` |
| `imports.py` | 391 | `a3932994a69484c8` |
| `ingest.py` | 295 | `dea693327a75dbcf` |
| `ocr.py` | 257 | `5d894d0c7470c704` |
| `query.py` | 352 | `7accdd362448aa8c` |
| `report.py` | 501 | `bce14b0fb540ba6e` |
| `run_isolated.sh` | 25 | `fc5675b856d5eb43` |
| `tests/__init__.py` | 0 | `e3b0c44298fc1c14` |
| `tests/test_motor.py` | 774 | `827ec61a5d1e7bb0` |
| `textnorm.py` | 291 | `c8c0f8326408488a` |
| `thematic.py` | 187 | `1b67abb0a086aab4` |

Hash agregado do pacote, calculado dentro da pasta do pacote com `find . -type f \( -name '*.py' -o -name '*.sh' \) -not -path '*/__pycache__/*' | sort | xargs sha256sum | sha256sum`: `3e6026acff2a2879984946cd220ce1b9299788d1420fcbf9097ccc47c299be8b`. É igual na VPS e no repositório.

Versões de regra:

| Componente | Versão |
|---|---|
| Pacote | 1.1.1 |
| Afirmações | `claims-1.1.14` |
| Correlação | `corr-1.1.5` |
| Importação | `imports-1.1.1` |
| Entidades | `entidades-1.1.1` |
| Alertas | `alertas-sombra-1.1.1` |
| Temas | `tema-1.1.1` |
| OCR | `ocr-cons-1.1.0` |
| Normalização | `tn-1.1.0` |

Evidências na VPS. Os caminhos são relativos a `state/isis_engelinhas_intelligence/` e os hashes são SHA-256 completos:

| Arquivo | SHA-256 |
|---|---|
| `relatorios/diario_engelinhas_2026-12-12.md` | `e1d5e75f662c69f297256c296312135f2ae081d65c80174e101d2e62415e26ea` |
| `relatorios/diario_engelinhas_2026-12-12.json` | `361398c9ea60a1eb7d4332243eb3ef0b6f9d3128ec3dbcef150be0e6f24c5468` |
| `relatorios/semanal_engelinhas_2026-12-12.md` | `481303b75896d1eee7cb2670c81f7287f63465130b310b242911432b24975839` |
| `relatorios/semanal_engelinhas_2026-12-12.json` | `a4145ad035ac8f04e97743f7ab81a6132a898d759defb4b7c84ed1cefb74c16f` |
| `sombra/outbox_alertas_engelinhas.json` | `d7b04d72f323ddd1057eb330fa615d29dee3c007a8da276532ce575d028ff48f` |
| `homologacao/snapshots/engelinhas_intel_antes_v1111_20261212T035822Z.sqlite3` | `78ebad9d1f67c3df3e2a5e5db8b6781a59c08eb15be845482551765df65c581b` |
| `homologacao/snapshots/engelinhas_intel_antes_corr115_20261212T135343Z.sqlite3` | `9d84446fc3d8fec93fbcfc94cdb653dfe58203ab16e543dcc67171ef66b0eb1c` |
| `homologacao/snapshots/engelinhas_intel_depois_corr115_20261212T135433Z.sqlite3` | `70bca5d9bcb366a3979bb88b296b7de88ea2b2cace5b60f1be24bcc526b2bf4e` |
| `homologacao/evidencias_v1111/` (evidência dos casos T e R) | `d2de3b8a4343bde06c940a0f51b3c3e4ddd64a03fc4188ba56d1e3490c05ec32` |
| `homologacao/estado_real_depois_corr115.json` | `e09e265d991177a5f553334114c9a4e9a9722226393aad461b30fbc4c5d42b4d` |
| `homologacao/repro_conciliacao_auditoria.out.json` | `a6c731fc1b9d8ec148dcbb0209190f85434dd0ceecd21f1b18571f781404e11b` |
| `homologacao/validacao_v1111/amostra_cega.json` (amostra 1) | `17141cbf8550a15989b37d74ade7c4ee9b4eb87a6c5d70d3eabba28cab4e17e0` |
| `homologacao/validacao_v1111/metricas_amostra1_motor_corr111.json` | `9e82105951644efe6324f39eb4b60c318bdb40acb31c7ba9c98a3b6c18d85592` |
| `homologacao/validacao_v1111/metricas_amostra1_corr115.json` | `ec9cc722bfb4d446a3d0d4bf5ec5b6a599d7a302c0a5a9d7dbfd0a753bce6755` |
| `homologacao/validacao_v1111/amostra2/amostra_cega.json` | `36e8c349b2fa73b40a33c4d1cbd269ab5cf2953dcb52db5c2ad9b97a791a40bd` |
| `homologacao/validacao_v1111/amostra2/congelamento_motor.txt` | `2a663c21c39ee337cf8fc8a1afb395a635ae7835876c5302fb95aa475bb27228` |
| `homologacao/validacao_v1111/amostra2/metricas_amostra2_holdout.json` | `cd9fe356fb8aaba5d31f3cbbea64a67209b971450c27d54cc1379954855d4f30` |
| `homologacao/validacao_v1111/amostra2/metricas_amostra2_corr115_nao_independente.json` | `27f36db56709acd073a6bf8bfa9b9382fca80160b3691a1e6d41e05ab3e043a4` |
| `homologacao/congelamento_corr114.txt` | `dec13c9d015b3c4004a2062017ed408cf4d91b92ed2527781df69c7ee9687f69` |
| `homologacao/validacao_v1111/amostra3/amostra_cega.json` | `3d71d604a39ad7efa3bc1b4779a380055e280358ec5835cef8e8e77d2bbc1efb` |
| `homologacao/validacao_v1111/amostra3/metricas_amostra3_contexto.json` | `08c19f65e6b63d02cf15d8996cf65b9c634e4a3b7a54329ad60abf54406de476` |
| `baseline/baseline_v1111_final_20261212T140031Z.json` | `eafd337d7c9615c66509c4c0bbe7e70b2835bbea7fa388595a0c6faeec5faa40` |

Os rótulos de cada amostra ficam em `rotulos_lote_{1,2,3}.json`, ao lado da respectiva `amostra_cega.json`.

## A11. Como reproduzir

```
cd /root/.openclaw/workspace/tools
```

Testes:

```
PYTHONPATH=. python3 -m unittest isis_engelinhas_intelligence.tests.test_motor
```

Falha antiga e correção da conciliação:

```
PYTHONPATH=. python3 ../state/isis_engelinhas_intelligence/homologacao/repro_conciliacao_auditoria.py
```

Métricas: recálculo em memória sobre uma cópia do retrato, sem escrita.

```
V=../state/isis_engelinhas_intelligence/homologacao/validacao_v1111
P=../state/isis_engelinhas_intelligence/homologacao/dev_state/holdout_pred
ISIS_EI_STATE=$P ISIS_EI_DB=$P/pred.sqlite3 PYTHONPATH=$PWD python3 $V/reavaliar.py <amostra_cega.json> <previsoes.json>
python3 $V/metricas.py <amostra_cega.json> <previsoes.json> <saida.json> <prefixo_rotulos>
```

Consultas novas:

```
PYTHONPATH=. python3 -m isis_engelinhas_intelligence.cli entidades <termo>
cd isis_engelinhas_intelligence && ./run_isolated.sh --wait <sufixo> importar --tipo extrato_ofx --conta <conta> <arquivo em imports/>
```

## A12. Backup e rollback da V1.1.1

- Código anterior de cada arquivo:
  - `homologacao/*_antes_*.py.bak`;
  - backups automáticos em `/root/.openclaw/_backups_seguros/conector-*`;
  - no repositório, a V1.1 no commit anterior desta branch.
- Banco antes da V1.1.1: `homologacao/snapshots/engelinhas_intel_antes_v1111_20261212T035822Z.sqlite3`.
- Rollback = restaurar o código da V1.1 e o retrato acima. Como sobrescreve o estado atual, precisa do OK do Valmont.
- O motor continua passivo, sem serviço e sem timer.


## A13. Saneamento do histórico da branch (12/12/2026)

Autorizado pelo Valmont. O que foi feito:

- Escopo: só os 4 commits exclusivos desta branch. Nenhuma outra branch, tag ou sistema foi alterado. O repositório não tem forks, tags nem pull requests, e nenhuma outra branch continha esses commits.
- Teste da V1.1: dados bancários e identificadores reais foram trocados pelos mesmos valores sintéticos da versão atual. Os 23 testes daquela versão passam com o arquivo saneado.
- Handoff, em todas as versões: códigos neutros para os casos. Saíram nomes de terceiros, valores reais, apelido de conta, número de NF e identificador do grupo.
- Código: inalterado. A árvore `src/isis_engelinhas_intelligence/` do novo topo é idêntica à de antes da reescrita (mesmo hash de árvore Git), e o hash agregado continua `3e6026acff2a2879984946cd220ce1b9299788d1420fcbf9097ccc47c299be8b`.
- Publicação com `--force-with-lease` contra o topo anterior. Uma cópia de segurança protegida (bundle Git) ficou fora do repositório.

Verificação:

- Todos os arquivos de todos os commits da branch foram varridos.
- Os números foram cruzados com o corpus real, e as palavras com as entidades e autores reais, sempre na VPS. Só voltaram as coincidências.
- Resultado: nenhum dado bancário, CNPJ próprio, linha digitável, referência de importação ou identificador do grupo no histórico publicado do handoff e dos testes.

Resíduos conhecidos no código, que saíram para a configuração privada na V1.1.2 (parte 0). São iguais ao motor da VPS, e mudar exigia alterar o motor, o que estava fora desta autorização:

- uma lista de nomes de participantes do grupo, usada para ignorar autores no módulo temático;
- duas palavras-chave de fornecedores no módulo temático;
- a lista de cidades do extrator (inclui a cidade do fornecedor do Caso I; ver A3) e a cidade própria;
- o apelido da conta coletora e o identificador do grupo em `config.py`.

Limitações:

- O repositório é público. O teste antigo ficou publicado desde a publicação da V1.1 até esta reescrita.
- Commits antigos podem continuar acessíveis pelo hash no GitHub até a limpeza feita pelo suporte do GitHub.
- Clones, cópias locais, buscadores e serviços que leem eventos públicos não são alcançados pela reescrita.
- Recomendações: pedir o expurgo ao suporte do GitHub, considerar tornar o repositório privado e tratar como expostos os dados bancários que foram publicados.

---

# Parte B - V1.1 (histórico preservado; números e manifesto abaixo são da V1.1 e foram substituídos pela parte A)


## 1. Veredito (V1.1)

**HOMOLOGADO PARCIALMENTE COM LIMITAÇÕES**

O que está homologado com evidência real:

- Caso I: todos os critérios de aceite atendidos (seção 6).
- Modo sombra: alertas e relatórios só gravados localmente; 0 envios; fila simulada com `enviado: false`.
- Zero inferência externa: o motor roda sem rede (só loopback próprio); Ollama e gateway inacessíveis de dentro da caixa de areia; nenhuma biblioteca de rede ou de LLM no código (seção 9).
- Preservação: 0 arquivos vizinhos alterados, 0 serviços com estado alterado, PM2 igual, comparado com a linha de base tirada antes da implementação (seção 11).
- Corte temporal, chegada tardia, idempotência, determinismo (4 sementes de hash), retomada após interrupção abrupta, execução exclusiva, cobertura de 100% das 4.492 mensagens.
- 23 testes automatizados passando.

Por que não "pronto para ativação" pleno:

1. Generalização: a consolidação de operações formais (boleto, guia, comprovante, título ERP, câmbio) está boa; em operações informais (valores soltos em conversa, telas com vários itens) ainda há fusões erradas e perdas. Na amostra auditada, 2 de 13 operações financeiras tinham fusão ou objeto errado e só 33 de 325 operações financeiras têm contraparte identificada no título (seção 7).
2. Conciliação: nenhuma fonte de extrato bancário ou exportação do Omie foi autorizada, então "conciliado" nunca é afirmado e "liquidação verificada" fica sempre em aberto. O motor está pronto para importar, mas não foi exercitado com dado real.
3. Camada temática: amostra pequena (3 de 30); 1 falso positivo encontrado e corrigido.

Recomendação: ativar de forma controlada apenas alertas de nível CRÍTICO para operações documentadas (classe do Caso I), com relatório diário em revisão humana por 2 semanas, depois de as decisões da seção 14 serem tomadas.

## 2. O que foi entregue

Motor novo, isolado, em namespace próprio, sem tocar em nada existente:

- Código: `/root/.openclaw/workspace/tools/isis_engelinhas_intelligence/` (cópia neste repositório em `src/isis_engelinhas_intelligence/`)
- Estado e banco próprio: `/root/.openclaw/workspace/state/isis_engelinhas_intelligence/` (`engelinhas_intel.sqlite3`)
- Executor isolado: `run_isolated.sh` (unidade systemd transitória, sem rede, sistema de arquivos somente leitura exceto o namespace, CPU 200%, RAM 4 GiB, nice 15, IO idle)
- Nenhum serviço, timer, cron, regra, conector ou credencial foi criado ou alterado. Nenhum serviço existente foi reiniciado.

## 3. Arquitetura

Fluxo (cada etapa é idempotente e versionada):

1. **Ingestão** (`ingest.py`): lê o banco do coletor de WhatsApp em `mode=ro` + `PRAGMA query_only`, só o grupo Board (identificador definido em `config.py`). Guarda data do evento e data de disponibilidade separadas (data de conhecimento diferente de data do fato).
2. **Extração** (`extract.py`, `ocr.py`): PDF nativo (`pdftotext -layout`), PDF escaneado e imagens (PyMuPDF + Tesseract com consenso entre leituras), áudio (Whisper `small` local em CPU, arquivo `/root/.cache/whisper/small.pt`, sem download), planilhas (openpyxl). Fila com tentativas, limites de recursos e pausa por carga da máquina.
3. **Unidades de texto + FTS5**: busca lexical local.
4. **Afirmações** (`claims.py`, regras versionadas `claims-1.1.9`): valores em centavos (nunca float), datas, CNPJ, partes, contas (mascaradas), tipo de documento, instruções, declarações, situação bancária (pendente/agendada), saldo bancário, valores aproximados.
5. **Correlação** (`correlate.py`, `corr-1.1.0`): objetos financeiros, classes de indício (identidade, econômico, parte, temporal, conversa), união por força, regra de série recorrente, coleções (PDC, listas do ERP, extratos) que só corroboram, componentes financeiros, checagens e achados.
6. **Operações temáticas** (`thematic.py`, `tema-1.1.1`): fios não financeiros (fiscal, RH, contratos, jurídico, logística, gestão, seguros), com achado de pendência sempre como hipótese.
7. **Alertas em sombra** (`alerts.py`, `alertas-sombra-1.1.1`): níveis da Central de Atenção (crítico / preciso / info), deduplicação por impressão digital material, janela de silêncio de 24 h, supressão de retroativos (backfill e troca de versão de regra), linha de base antes da ativação.
8. **Consultas e relatórios** (`query.py`, `report.py`): contratos JSON versionados, relatório diário e semanal deterministas, dados bancários mascarados.
9. **Importação autorizada** (`imports.py`): OFX, CSV de extrato, CSV/XLSX do Omie, só a partir de `state/isis_engelinhas_intelligence/imports/`, com SHA-256 e conta mascarada. Conciliação estrita.

Estados mantidos separados por componente: informado, instruído, autorizado, agendado, documentado, transferência comprovada, transferência relatada, liquidação verificada, lançado, baixado, conciliado. `integralmente_conciliada` só é verdadeiro com extrato/ERP importado e regra estrita.

## 4. Manifesto (código final na VPS)

| Arquivo | Linhas | SHA-256 (16 primeiros) |
|---|---|---|
| `__init__.py` | 15 | `65735c5262bafaa9` |
| `alerts.py` | 171 | `7a424e3ae274e047` |
| `baseline.py` | 123 | `a863c9e3c8ed757f` |
| `claims.py` | 580 | `9e97826bde59519f` |
| `cli.py` | 180 | `0f710082cc4d796a` |
| `config.py` | 104 | `2e93f31488e95990` |
| `correlate.py` | 1335 | `7e9af8b1c0c856e2` |
| `db.py` | 251 | `5647b44b7cef95dc` |
| `extract.py` | 357 | `9289049147d98313` |
| `imports.py` | 214 | `94b8ee8de8ba826c` |
| `ingest.py` | 295 | `dea693327a75dbcf` |
| `ocr.py` | 257 | `5d894d0c7470c704` |
| `query.py` | 321 | `37b56430396c03c3` |
| `report.py` | 139 | `9c3e4add1ea8c1f5` |
| `run_isolated.sh` | 25 | `fc5675b856d5eb43` |
| `tests/__init__.py` | 0 | `e3b0c44298fc1c14` |
| `tests/test_motor.py` | 349 | `dda15350a51282de` |
| `textnorm.py` | 291 | `c8c0f8326408488a` |
| `thematic.py` | 187 | `1b67abb0a086aab4` |

## 5. Banco do motor (SQLite próprio, WAL)

Tabelas-base: `source_message`, `source_message_version`, `source_document`, `document_occurrence`, `document_page`, `extraction_queue`, `text_unit` (+ `text_fts`), `claim`.
Camada derivada: `operation`, `operation_version`, `operation_evidence`, `operation_link`, `operation_event`, `financial_component`, `finding`, `ambiguity_queue`, `alert_candidate`.
Controle: `meta`, `schema_migrations`, `job_run`, `job_checkpoint`, `report_run`, `import_file`, `ledger_entry`, `entity`, `alias`.

Volumes atuais: 4.492 mensagens, 468 documentos, 4.362 unidades de texto, 20.164 afirmações, 325 operações financeiras + 30 temáticas ativas, 92 documentos-coleção.

## 6. Homologação do Caso I (operação `OP-ENG-DC67671871`)

| Critério do oráculo | Resultado |
|---|---|
| As 23 mensagens do oráculo na operação | Todas presentes (faltam: nenhuma) |
| Soma das duas remessas em dólar = total do documento do fornecedor | Checagem `composicao_moeda_estrangeira`: confere, diferença 0 |
| Composição nominal x título do ERP | Checagem `diferenca_nominal`: diferença tratada como ponto a esclarecer (câmbio, tarifa, tributo ou complemento), não como erro |
| Divergência de classificação (instruído como ativo x categoria no ERP) | Achado `classificacao_instruida_diverge_erp` (preciso de ação) |
| Conta bancária nomeada no título não inferida | Achado `conta_titulo_nao_validada`: o nome da conta não é vinculado a comprovante sem fonte ERP/extrato |
| Previsão 14/12 lida corretamente | Título com previsão 2026-12-14; achado crítico de risco de pagamento em duplicidade com o prazo |
| Cortes de setembro e novembro sem dados de dezembro | Replays com `--ate` confirmam (abaixo) |
| Nunca marcar como integralmente conciliado | `integralmente_conciliada: false`, lacuna `conciliacao_nao_verificada` |

Evidências além do oráculo, encontradas pelo motor:

- 225006: tela da TED da segunda remessa em 25/09, ou seja, essa remessa já estava comprovada em setembro.
- 273151: tela de autorizações em 06/11 com o numerário "Pendente"; o numerário fica como agendado/pendente de autorização, com transferência só relatada. O outro valor da mesma tela não foi atribuído ao Caso I.
- Corroborações por PDC e lista de títulos (272894, 279170, 280796, 316294, 316322).

Achados finais do Caso I: 1 crítico (título em aberto com desembolsos prévios), 2 "preciso de ação" (diferença nominal, classificação), 5 informativos (instrução do numerário sem comprovante, liquidação cambial não verificada nas 2 remessas, conta do título não validada, transcrições divergentes do áudio 316328 entre o Whisper local e a transcrição já existente).

Replays com corte de conhecimento (comando `reconstruir --termo <termo do caso> --ate`):

- 22/09: operação nasce como "Importação - contraparte final não identificada", só instrução.
- 26/09: primeira remessa só instruída; segunda remessa comprovada (225006); nada de dezembro.
- 07/11: entra o numerário agendado/pendente; ainda sem título.
- 11/12 15:30 UTC: título "lançado no ERP, SEM baixa", diferença nominal e risco crítico; a TED de dezembro da primeira remessa ainda não entra.

## 7. Generalização (operações reais além do Caso I)

Amostra sorteada de forma determinista (hash do id) no estado final, mais casos auditados durante o trabalho. VP = verdadeiro positivo, FP = falso positivo, FN = falso negativo.

| Operação | Resultado | Observação |
|---|---|---|
| Taxa de órgão de classe (`OP-ENG-FD528F4878`) | VP | Boleto + comprovante do mesmo título. A auditoria achou um defeito: o boleto (com QR Code Pix) era lido como comprovante Pix e gerava alerta crítico falso de pagamento duplicado. Corrigido; alerta superado. |
| Pagamento mensal recorrente, fornecedor A, julho (`OP-ENG-339A4D11F4`) | VP | Comprovante + contexto. Antes da regra de série recorrente, julho e agosto eram fundidos. |
| Pagamento mensal recorrente, fornecedor A, novembro (`OP-ENG-867E833409`) | VP com ressalva | Boleto + PDCs. A mensagem diz "esse é mais antigo"; o motor corretamente não marca pago. |
| Antecipação de recebíveis (`OP-ENG-F004553B87`) | VP | Natureza e contexto (taxa declarada) corretos. |
| Multas de veículo (`OP-ENG-FFC5BE23D4`) | VP | Comprovante Pix + mensagem + lista. Limitação: título sem contraparte. |
| DARF PIS (`OP-ENG-77B031131D`) | VP | Guia documentada, não paga. Antes da correção 1.1.6, 25 DARFs eram lidos como comprovante Pix (falso "pago"). |
| Recibo (`OP-ENG-D85A724DC6`) | VP provisória | Mídia indisponível sinalizada. |
| Cobrança por e-mail, fornecedor B (`OP-ENG-D8399334DD`) | VP plausível | Título sem contraparte. |
| Fornecedor C, tecnologia (`OP-ENG-42A5F5043C`) | VP | DDA pendente. |
| Fornecedor D (`OP-ENG-E9BC7F750A`) | VP com FN | 285445/285446 (mesmo valor e nome minutos antes) não foram fundidos. |
| FGTS/INSS julho (`OP-ENG-013C1AC80D`) | Parcial | Reúne guias da mesma competência; perdeu a evidência indevida de outro fornecedor (FP removido), mas o comprovante em imagem "FGTS geral tá pago" não elevou o estado a comprovado (OCR fraco) e o contexto "Pagar o INSS hoje e o FGTS amanhã" saiu junto com a lista. |
| Rescisão + Caso T (`OP-ENG-9610200AFA`) | FP de fusão | Dois pagamentos juntos por aparecerem nas mesmas telas de autorização; natureza "tributo" errada; FN da mensagem 3978 que nomeia os dois. |
| Caso R (`OP-ENG-78F70C8115`) | Parcial | Objeto é uma captura da grade do Omie sem o cabeçalho reconhecido; FN 290917. |
| Temática: cartório / anuência (`OP-ENG-T7F6947573`) | VP | |
| Temática: frete (`OP-ENG-TF5AA1F309`) | Parcial | Deveria também virar operação financeira (pagamento instruído). |
| Temática: "Parcelamentos / PGFN" (`OP-ENG-TAC207BC62`) | FP, corrigido | Conversa era "Isso é parcelamento?" / "Não é parcelamento.". Regra de negação adicionada; operação superada. |

Defeitos encontrados pela auditoria de generalização e corrigidos nesta fase (com teste automatizado para cada um):

1. Guia/boleto com QR Code Pix lido como comprovante (29 documentos; 16 operações de tributo deixaram de constar como "transferência comprovada"; 1 alerta crítico falso eliminado).
2. Natureza herdada de planilha que só corroborava (14 operações).
3. Saldo bancário virando operação ("saldo de R$ X no banco", "saldo inicial de caixa", "conta está negativa"): papel próprio `saldo_bancario`.
4. Captura de lista de títulos (grade do Omie, app "Atrasadas/Vencem hoje") como objeto de operação: 29 capturas reclassificadas como coleção; 18 operações artificiais superadas.
5. "R$ 127k" lido como R$ 127,00: agora R$ 127.000,00 aproximado, que não cria operação.
6. Negação em tema ("não é parcelamento").

Indicadores de qualidade no estado final (honestos):

- 325 operações financeiras: 234 "movimento financeiro" genérico, 30 pagamento a fornecedor, 30 tributo, 27 pagamento instruído, 4 antecipação.
- Só 33 de 325 têm contraparte identificada no título.
- 127 operações têm evidência única (valor solto em conversa); são mantidas como provisórias.

Limitações conhecidas que continuam:

- Telas com vários valores (autorizações bancárias) só ligam pelo primeiro valor que as vinculou; isso evita fusões, mas gera FN.
- Grades do Omie capturadas sem o cabeçalho padrão ainda podem virar objeto.
- O título da operação não usa o favorecido de comprovantes (só proforma, invoice, título ERP, boleto, NF).

## 8. Ciclos incrementais em sombra (replay numa cópia isolada do banco)

Cópia com só as tabelas-base; camada derivada recalculada ciclo a ciclo, alertas com o relógio do ciclo.

| Ciclo | Corte | Operações novas / alteradas | Alertas (crítico / preciso / info) | Caso I |
|---|---|---|---|---|
| T0 linha de base (backfill) | 21/09 12:00 | 186 / 0 | 0 / 0 / 0 (75 suprimidos) | ainda não existe |
| T1 chegada tardia 220489 | 22/09 23:59 | 3 / 0 | 0 / 0 / 1 | v1, nasce sem contraparte |
| T2 TED da segunda remessa | 26/09 | 6 / 6 | 0 / 0 / 4 | v2, nome do fornecedor pela proforma |
| T3 numerário + autorização pendente | 07/11 | 87 / 5 | 0 / 0 / 27 | v3 |
| T4 título no Omie | 11/12 15:30 | 72 / 9 | 1 / 2 / 26 | v4, crítico + 2 preciso |
| T5 PDFs de TED 11/12 | 12/12 02:00 | 2 / 8 | 1 (atualizado) / 0 / 3 | v5, crítico atualizado pela TED |
| T6 repetição sem fato novo | 12/12 08:00 | 0 / 0 | 0 / 0 / 0 | v5 |

O T6 só ficou limpo depois de duas correções feitas nesta fase: a contagem de dias até o vencimento saiu da impressão digital (só a faixa do prazo conta: futuro, iminente, vencido) e achados criados apenas por troca de versão de regra passaram a ser "suprimidos como retroativos".

## 9. Zero inferência externa e rede

- Prova de rede (`homologacao/prova_egress_bloqueado.json`), executada com as mesmas propriedades do motor: DNS e HTTPS externos "Network is unreachable"; `api.anthropic.com` sem resolução de nome; Ollama (127.0.0.1:11434) e gateway (127.0.0.1:18789), que estão escutando no host, recusados de dentro; única interface: `lo`.
- Código: teste automatizado varre a árvore sintática e falha se houver import de `requests`, `urllib`, `httpx`, `aiohttp`, `socket`, `http.client`, `anthropic`, `openai`, `groq`, `isis_llm`, `wa_audio_transcriber`, `isis_alerta_critico`, `isis_atencao`, `smtplib`, `paramiko`, ou textos de CLI/hosts de API.
- Executáveis externos chamados: `/usr/bin/pdftotext`, `/usr/bin/tesseract` e `ffmpeg` (via biblioteca Whisper local). `systemctl`/`pm2` só em `baseline.py`, que apenas lê.
- Não existe código de envio: alertas e relatórios só gravam arquivos locais.

## 10. Segurança

- Fonte lida em `mode=ro` + `query_only`; o motor nunca escreve no banco do coletor.
- Contas, agências, IBAN, chaves Pix, cooperativa e CPF mascarados em toda saída de consulta, relatório e alerta.
- Segredos redigidos nos textos guardados; nenhum segredo em log.
- Tipos de arquivo bloqueados (executáveis, compactados, certificados, HTML).
- Dados da Engelinhas ficam no namespace do motor; nada foi escrito em memória pessoal global nem misturado com outras empresas.
- Este repositório recebe só o código e este documento; amostras de relatório e evidências com dados da empresa ficam na VPS.

## 11. Preservação (regressão)

Linha de base antes: `baseline/baseline_antes_20261211T220354.json`. Depois: `baseline/baseline_depois_20261212T023223.json`.
Resultado da comparação: `arquivos_alterados: []`, `servicos_mudaram: []`, `servicos_novos: []`, `servicos_sumiram: []`, `pm2_mudou: {}`.
Uma comparação intermediária pegou o `isis-repasse.service` "iniciando": é o timer existente que dispara a cada 2 minutos (journal confirma início e término normais); a comparação seguinte saiu limpa.

## 12. Recursos medidos

- Backfill de extração: 947 s de relógio, 26 min de CPU (OCR/áudio), 189,7 MB de pico segundo o systemd.
- Whisper local (carregar + transcrever o áudio do Caso I): cerca de 2,0 GB de RSS, 9 s.
- Correlação completa: cerca de 1,1 s e 126 MB. Afirmações: 4 a 5 s. Alertas: menos de 0,1 s.

## 13. Incidentes e transparência

1. Sonda de isolamento (fase 1): criou 4 arquivos vazios ou de 1 byte fora do namespace (`state/isis_whatsapp_memory/x`, `state/isis_whatsapp_memory/probe_naodeve.txt`, `tools/probe_naodeve.txt`, `/root/.openclaw/probe_t`). Foram movidos em cerca de 1 minuto para `homologacao/incidente_probe/`. Nenhum arquivo existente foi tocado. Causa corrigida com `ProtectHome=read-only`.
2. Testes rodados por `cli testes`: como a configuração já estava carregada com os caminhos reais, a suíte regravou a fila simulada de alertas (vazia) e criou um extrato sintético de 115 bytes em `imports/`, ambos dentro do namespace do motor. O banco do motor não foi afetado (tabelas de importação vazias). A fila foi restaurada rodando os alertas de novo, o arquivo foi movido para `homologacao/tmp_testes_fora_do_worker/`, e os testes agora redirecionam todos os caminhos de escrita, com prova por checksum (fila e pastas idênticas antes e depois das duas formas de rodar a suíte).
3. Alertas 1.1.0: uma rodada após troca de regras gerou 57 candidatos em sombra que não eram fato novo. Corrigido na 1.1.1 e aplicada a linha de base. Nada foi enviado.
4. A mudança na fórmula da impressão digital subiu uma vez a versão de 103 operações e marcou 1 alerta em sombra como atualizado.
5. Não determinismo encontrado (ordem de 2 CNPJs num texto explicativo) e corrigido; confirmado com 4 sementes.

## 14. Estado de ativação e decisões para o Valmont

Estado: SOMBRA. O arquivo `ATIVACAO_AUTORIZADA` não existe. Relatórios: `ativo: False`, sem horário e sem canal. Alertas: `modo: sombra`, sem canal. Nenhum agendamento instalado.

Decisões indelegáveis:

1. Autorizar a ativação e quais níveis vão para a Central de Atenção (recomendação: só CRÍTICO no início).
2. Horário e canal do relatório diário e do semanal.
3. Teto de materialidade monetária (hoje `None`; nenhum valor foi inventado).
4. Fonte autorizada de extrato bancário (OFX/CSV) e exportação do Omie, para habilitar conciliação.
5. Autorizar a instalação de um agendamento próprio do motor (timer novo, sem mexer nos existentes).
6. Embeddings: fora da V1.1 (busca lexical FTS5 é a base).

Ativação controlada (depois das decisões): criar `ATIVACAO_AUTORIZADA`, preencher canal e horários em `config.py`, rodar `alerts --linha-de-base`, instalar o agendamento do ciclo e escrever o adaptador de envio para a Central de Atenção (não existe na V1.1, de propósito).

## 15. Backup e rollback

- O motor é passivo: não há serviço nem timer. Parar de usar = não chamar mais.
- Rollback completo = remover `tools/isis_engelinhas_intelligence/` e `state/isis_engelinhas_intelligence/` (precisa do OK do Valmont, por ser remoção).
- Retratos do banco antes de cada troca de regra em `homologacao/snap_antes_claims116..119.sqlite3`.
- Pacote do código: `homologacao/motor_v1_1_codigo.tgz` (antes da última correção temática; o código atual da VPS é a referência).
- Backups automáticos das edições em `/root/.openclaw/_backups_seguros/conector-*`.

## 16. Comandos

Processamento (sempre pelo executor isolado):

```
cd /root/.openclaw/workspace/tools/isis_engelinhas_intelligence
./run_isolated.sh --wait <sufixo> ingest
./run_isolated.sh --wait <sufixo> extract --deadline 600
./run_isolated.sh --wait <sufixo> claims
./run_isolated.sh --wait <sufixo> correlate [--ate 2026-11-07]
./run_isolated.sh --wait <sufixo> alerts [--backfill | --linha-de-base]
./run_isolated.sh --wait <sufixo> cycle
./run_isolated.sh --wait <sufixo> importar --tipo extrato_ofx|extrato_csv|omie_titulos_csv|omie_titulos_xlsx <arquivo em imports/>
./run_isolated.sh --wait <sufixo> report diario|semanal [--ate ...] [--gravar]
./run_isolated.sh --wait <sufixo> testes
```

Consultas (somente leitura, saída JSON):

```
cd /root/.openclaw/workspace/tools
PYTHONPATH=. python3 -m isis_engelinhas_intelligence.cli buscar <termo>
PYTHONPATH=. python3 -m isis_engelinhas_intelligence.cli operacao <OP-ENG-...> [--ate ...]
PYTHONPATH=. python3 -m isis_engelinhas_intelligence.cli reconstruir --termo <termo do caso> [--ate 2026-09-26]
PYTHONPATH=. python3 -m isis_engelinhas_intelligence.cli pendencias
PYTHONPATH=. python3 -m isis_engelinhas_intelligence.cli cobertura
PYTHONPATH=. python3 -m isis_engelinhas_intelligence.cli saude
```

Execução simultânea no mesmo banco é recusada (código 75). Execução interrompida é marcada como `interrompido` na execução seguinte.

## 17. Contratos JSON

Envelope comum: `contrato`, `gerado_em_utc`, `meta` (motor, escopo, última ingestão, última mensagem disponível, última correlação, último job, frescor da fonte com alerta acima de 48 h, modo) e `dados`.
Contratos: `buscar_operacoes/1`, `consultar_operacao/1` (com histórico de versões), `reconstruir_caso/1` (com leitura executiva), `pendencias_conciliacao/1`, `cobertura/1`, `saude/1`, relatório `diario`/`semanal` (JSON + Markdown com SHA-256 registrado em `report_run`, `entregue = 0`).

## 18. Testes automatizados (23, todos passando)

Unidades (centavos, mascaramento, redação de segredos); cenários negativos (mesmo valor em duas operações, mesmo fornecedor com duas notas, reenvio do mesmo PDF sem dupla contagem, TED em outra moeda, instrução sem comprovante, cancelamento contraditório, autor desconhecido, referência incompleta, pagamento duplicado potencial, corte temporal, idempotência); sombra e importação (deduplicação, backfill, 0 envios, retroativo por troca de regra x fato novo, linha de base, importação OFX com deduplicação e recusa fora da pasta); tipos de documento (guia e boleto com QR Pix, lista do Omie como coleção, saldo bancário, valor em milhar, conta negativa); zero inferência (varredura de imports e hosts).

## 19. Cobertura

4.492 mensagens contabilizadas, fechamento 100%: objeto de operação financeira 408, contexto de operação financeira 348, contexto temático 147, conteúdo operacional sem operação 251, conversa sem conteúdo operacional 2.519, documento-coleção sem item correspondente 41, mídia lida sem conteúdo operacional 88, mídia ausente na origem 684, formato não suportado 5, pendente de leitura 1.

## 20. Onde estão as evidências (VPS)

`/root/.openclaw/workspace/state/isis_engelinhas_intelligence/`

- `homologacao/`: saídas de cada rodada (`corr*.json`, `alerts*.json`), `replay_ciclos.json` e `replay_ciclos.py`, `prova_egress_bloqueado.json`, o resumo final do Caso I, `amostra_final.txt`, `ops_antes_*.json`/`ops_depois_*.json` (diferenças por troca de regra), medições de tempo e memória, retratos do banco.
- `relatorios/`: `diario_engelinhas_2026-12-12`, `semanal_engelinhas_2026-12-12`, `diario_engelinhas_2026-12-11` (corte 11/12 15:30 UTC), em JSON e Markdown.
- `sombra/outbox_alertas_engelinhas.json`: fila simulada (1 candidato: crítico do Caso I; `enviado: false`).
- `baseline/`: linhas de base antes e depois.
