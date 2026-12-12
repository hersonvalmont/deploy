# Ísis Inteligência Executiva Engelinhas V1.1 - Handoff de implementação e homologação

Data: 12/12/2026 (horário de Brasília: noite de 11/12/2026)
Ambiente: VPS Valmont
Modo: SOMBRA (nada é enviado, nada é alterado em sistemas financeiros, nenhuma tarefa é criada)

> Nota de publicação: este repositório é público. Por isso o handoff usa códigos neutros para os casos reais (Caso I = importação de referência, `OP-ENG-DC67671871`; Caso T = `OP-ENG-9610200AFA`; Caso R = `OP-ENG-78F70C8115`) e não traz nomes de terceiros, valores reais nem identificadores bancários. O detalhe completo fica só na VPS, em `state/isis_engelinhas_intelligence/homologacao/`.

## 1. Veredito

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
