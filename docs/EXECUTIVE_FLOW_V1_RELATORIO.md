# Ísis Executive Flow V1.0 - Relatório técnico para auditoria independente (F4)

Data: 2026-12-10. Tarefa de engenharia: #2532 (Ísis Control). Branch: `claude/isis-executive-flow-v1-ohivz4`.
Escopo: F0 a F3 da especificação. F5 (piloto e produção) NÃO foi executada e depende de autorização separada.

## 1. Sumário executivo

**Status: candidata homologada OFFLINE e em STAGING, pronta para auditoria. NÃO HOMOLOGADA para produção.**

Nada foi implantado. Não houve mensagem real, contato com fornecedor, reinício de serviço, alteração de regra, liberação de fila, mudança de agenda, pagamento nem ativação de flag. A tarefa de negócio de exemplo e o HOLD #2387 não foram tocados. Os estados de produção do R1 (ledger, prévias, log do remetente) foram conferidos antes e depois: idênticos (seção 4.5).

O que foi feito:
1. F0: diagnóstico somente leitura da VPS (código carregado = código em disco, hashes, dependências, linha de base R1, linha de base real da rota delegada).
2. F1/F2: pacote isolado `src/isis_exec_flow/` (13 módulos) com transporte e LLM simulados, três flags desligadas por padrão (`briefing`, `matrix`, `handoff`).
3. Revisão crítica por seis revisores independentes (arquitetura, segurança, engenharia de IA, governança, qualidade, operações). Seis defeitos críticos foram reproduzidos por mim no código anterior e corrigidos (seção 4.3). A candidata foi reescrita sobre as conclusões.
4. F3: 135 testes locais, fuzz de 300 iterações, replay anonimizado, teste de mutação, isolamento, conformidade do adaptador contra o R1 REAL na VPS (ledger e prévias temporários) e reexecução das 18 suítes R1 existentes.

O que NÃO foi feito (e por quê):
- F4 em si (é esta auditoria) e F5 (piloto, aceite, produção).
- Medição real de latência de WhatsApp, tokens por modelo e cota Codex: não há telemetria utilizável (seção 5). M01 não prova nem refuta redução de custo.
- Teste ponta a ponta das modalidades `@conducao`, grupos, mídia, citações, lotes de arquivos e assinatura visual dentro da matriz: a candidata RECUSA essas modalidades na matriz por desenho (ficam no fluxo individual atual do R1, intocado). Isso é a leitura segura de R07, mas a cobertura é por regressão do R1 existente, não por execução dessas modalidades pela candidata.

Bloqueios para produção (todos de decisão, nenhum técnico oculto):
1. Auditoria independente do GPT (F4) e autorização expressa do Valmont.
2. A chave HMAC da aprovação agregada precisa pertencer ao canal autenticado (UI do Valmont), nunca ao agente. Em teste usa chave sintética.
3. Decisão sobre o desenho de tarefa/estado no Control (a candidata só mapeia para status existentes; nenhuma mudança de esquema foi feita).
4. Piloto com tráfego real para latência (seção 6).

## 2. Mapa de arquitetura: atual versus candidata

### 2.1 Atual (somente leitura, VPS `srv1811446`, 2026-12-10)

| Componente | Função | Hash (sha256, 16) |
|---|---|---|
| `/root/isis-mcp-bridge/whatsapp-read.js` (`enviar_mensagem`, linhas 11, 20, 236, 294; `enviar_arquivo` 900-930) | Envio em duas etapas (prévia e `confirmado=true` com `aprovacao_id`), delega a `isis_enviar_whatsapp.py` | `dbd7f6c3b88142c3` |
| `/root/isis-mcp-bridge/control-delegate.js` (linhas 29, 56) | `add_task_context` e `delegate_task_to_isis` (POST `/tasks/{id}/delegate`); ordem delegada NÃO prova entrega (`chegada_confirmada:false`) | `a6e8da8e7a55ee0b` |
| `tools/isis_enviar_whatsapp.py` | Executa o envio por chamada (não é processo residente) | `43b9ec56e0825fe4` |
| `tools/isis_r1_integridade_v1.py` (R1: `guard_parts` 16, `reserve` 147, `attach` 166, `verify` 178, `save_preview` 219, `load_preview` 234, `claim_transport` 282, `protected_transport` 294, `recover_ids` 339) | Prévia de uso único (TTL 1800 s), reserva de tentativa, ledger, comparação de hashes por balão, recuperação de IDs só após 120 s | `79a6e09084b49945` |
| `tools/isis_r1_lotes.py` | Lote de ARQUIVOS (2 a 5, mesmo destino e tarefa). NÃO é matriz de texto multidestinatário | `66dcef29693c6360` |
| `tools/isis_whatsapp_context.py`, `isis_wa_intake_worker.py`, `isis_roteiro.py` | Contexto, intake (modelos `gpt-5.6-luna` e `gpt-5.6-sol`), roteiro | `50e796af43e6eec7`, `384d4cb8164e255c`, `03e3bf63f356d9b7` |

Os oito hashes foram recalculados depois de toda a homologação e são idênticos aos de F0. Nenhum arquivo de produção foi alterado.

Conflitos e fatos relevantes encontrados:
- Aprovação única para vários destinatários NÃO existe hoje: cada destinatário exige um OK (R1 liga prévia a rota, tarefa e texto). A aprovação agregada só foi proposta com plano assinado e manifestos individuais por rota, preservando a prévia R1 individual de uso único.
- `isis_r1_lotes.py` não serve de base para matriz de texto.
- A delegação atual não tem handoff com prova de entrega: o encadeamento "abertura entregue, então acompanhar" é a lacuna que a candidata fecha com R1 como prova.
- Linha de base R1: 157 testes passando e 1 erro PRÉ-EXISTENTE e alheio (`test_r1_remaining.test_photo_identity_hash_changes_during_check`, argumento `preflight_rosto`). Reexecução final: mesmo erro único, nada novo (seção 4.5).

### 2.2 Candidata (`src/isis_exec_flow/`, 13 módulos, 1.505 linhas)

```
briefing (assess/revise, basis_hash material)  ->  mission (Control primeiro, envelope, memória seletiva)
      ->  matrix (plano assinado, manifestos individuais por rota, nonce persistido)
      ->  dispatch (CAS APPROVED->OPENING_RESERVED + handoff preparado ANTES do envio; R1: consome prévia, reserva, claim, 1 envio, attach, reconcilia)
      ->  handoff (lease + fencing, entrada com dedupe por rota, tomada manual, fechamento com evidência verificável)
      ->  Executor (revalida briefing/tarefa, valida a SAÍDA, grava antes de enviar, nunca sobrescreve suspensão)
ops (varredor, rollup, métricas)   store (SQLite, CAS por versão, evento atômico)   policy   flags   r1port (SimR1 | RealR1Adapter)
```

Decisões de desenho: máquina de estados por contato; transição só a partir de predecessores esperados; suspensões (`MANUAL_HOLD`, `AMBIGUOUS`, `NEEDS_DECISION`) nunca são sobrescritas; `reconcile` nunca chama o transporte; autoridade selada na aprovação (`authority_hash`) e relida da missão aprovada; rollback por arquivo de flags com falha fechada. Novos estados mapeiam para os status que o Control já tem (`demandada`, `em_andamento`, `aguardando_valmont`, `aguardando_terceiro`, `em_acompanhamento`, `concluida`, `cancelada`); nenhum status ou coluna foi criado. Prioridade usa a tabela existente (`P0..P3` mais urgente/alta/normal/media/baixa); urgência não concede gasto, horário proibido nem bypass de trava.

## 3. Staging, diff, manifestos, flags, migrações, instruções

- Repositório: branch `claude/isis-executive-flow-v1-ohivz4`. O trabalho anterior PIAD-V1.0 (`src/isis_autoria.py`, `patches/`, `docs/PIAD_V1_RELATORIO.md`) não foi modificado. Foram removidos do índice apenas arquivos `__pycache__` compilados e adicionado `.gitignore`.
- Staging na VPS: `/root/.openclaw/homologacao/executive-flow-v1-20261210/` (`cand/` = candidata, `up/` = pacote transferido, `evidence/`, `baseline/`). Pacote transferido em base64 com verificação `sha256 e20593d36ae4f98835b648eb1721b4c492688d264e97a2e7ed8796d7f663aa59` (conferido na VPS, idêntico). Nada fora da pasta de homologação foi gravado.
- Diff: somente arquivos NOVOS (`src/isis_exec_flow/*`, `tests/ef_*`, `tests/test_ef_*`, `bench/*`, `docs/*`). Nenhum arquivo existente de produção foi editado. Inventário com hash e linhas: `docs/ef_evidence/inventario_candidata.txt`. Hashes dos módulos na VPS: `evidence/hashes_candidato.txt`.
- Flags: `/root/.openclaw/workspace/state/isis_exec_flow/flags.json` (NÃO criado). Ausente, corrompido ou não objeto = tudo desligado. Só o booleano `true` liga. `Flags.health()` expõe o erro. `briefing`, `matrix` e `handoff` são independentes; desligar `handoff` para o executor já ativo (testado).
- Migração: esquema SQLite `PRAGMA user_version=2`, aditivo sobre v1 (v1 nunca saiu de testes), recusa versão maior. Nenhuma migração de dados de produção.
- Instruções candidatas para F5 (NÃO executar sem autorização): (1) criar o diretório de estado com permissão 0700; (2) provisionar a chave HMAC no canal autenticado; (3) ligar `briefing`, observar; (4) ligar `matrix` para um contato piloto; (5) ligar `handoff` por último; (6) agendar `ops.sweep` pelo mecanismo homologado de timers.

## 4. Testes

### 4.1 Comandos exatos e totais

```
cd tests && python3 -m unittest -v test_ef_v1 test_ef_fuzz_replay test_ef_gaps test_ef_review
Ran 135 tests in ~6s   OK        (saída completa: docs/ef_evidence/testes_locais_verbose.txt)
```
Distribuição: `test_ef_v1` 48 (matriz B/C/R/H/O), `test_ef_fuzz_replay` 9, `test_ef_gaps` 7, `test_ef_review` 71 (um teste de regressão por achado verificado dos revisores, mais 5 que fecham sobreviventes da mutação).

Conformidade com o R1 REAL (VPS, ledger e prévias TEMPORÁRIOS, transporte e provedor sintéticos):
```
cd /root/.openclaw/homologacao/executive-flow-v1-20261210/cand/tests && python3 ef_real_r1_conformance.py
19 verificações, 0 falhas, exit 0   (evidence/conformidade_r1_real.json)
```
Cobre: assinaturas do R1, guard (travessão), `save_preview`, consumo com ID errado e repetido, `reserve`, reserva repetida recusada, `claim` OK/CLAIMED/INVALID, `attach` e `attach` repetido, `verify` INTEGRO_ENTREGUE, DIVERGENCIA_CONTEUDO, só-servidor (PENDENTE_RECIBO, nunca íntegro), `mark_not_sent`, e o `Dispatcher` completo sobre o R1 real (2 contatos, 2 envios, reenvio bloqueado).

### 4.2 Matriz de aceitação (spec seção 6)

| ID | Evidência (teste) | Resultado |
|---|---|---|
| B01 | `test_B01_*` (6), `test_prazo_informado_*`, `test_prioridade_mapeia_*`; `test_ef_review` I1 a I9 | Passa. Zero pergunta redundante, teto de perguntas, lacunas além do teto viram suposição explícita |
| B02 | `test_B02_*` (2) | Passa. Moissanita x diamante e unidade; revisão material |
| B03 | `test_B03_reuso_de_tarefa_e_duas_frentes` | Passa |
| C01 | `test_C01_*` (2), G6, G9 | Passa. Falha do Control bloqueia a abertura; recuperação sem duplicar |
| C02 | `test_C02_*` (2), G10 | Passa. Só mudança material invalida a aprovação |
| C03 | `test_C03_*` (2), G7, G7b | Passa. Memória só com escopo permitido, validade futura e autorização; pendência guarda só hash |
| R01 | `test_R01_*` (3) | Passa. Um OK, três manifestos individuais; sem flag vale o contrato atual |
| R02 | `test_R02_*` (2), S1, S1b | Passa. Desmarcado ou rota trocada nunca recebe |
| R03 | `test_R03_*` (3), S6, S7, Q3 | Passa. Caractere, ordem de balões, rota, ids: plano não se sustenta; mídia, menção, citação e autoria não entram na matriz |
| R04 | `test_R04_*` (2), S5, Q1, Q1b, O5 | Passa. Falsa, expirada, reutilizada, concorrente (A7) |
| R05 | `test_R05_*`, N01 | Passa. Trava existente prevalece na montagem e no despacho |
| R06 | `test_R06_*` (3), O3, Q5 | Passa. ACK 500, parcial, IDs repetidos, recibo errado: nunca "entregue", nunca reenvio cego |
| R07 | `test_R07_flags_desligadas_*`, `test_flags_falham_fechadas`; 18 suítes R1 existentes (4.5) | **Parcial: NÃO HOMOLOGADO ponta a ponta.** Regressão do R1 existente passa; modalidades especiais ficam fora da matriz por desenho |
| H01 a H09 | `test_H01..H09_*`, `test_H_concorrencia_*`, S2, S3, S4, S9, S10, O1, O1b, O2, O6, A1 a A5, G1 a G5, G12 | Passa |
| O01 a O03 | `test_O01_*`, `test_O01b_*`, `test_O02_*`, `test_O03_*`, O4, O4b, Q4 | Passa. Follow-up só com limite e intervalo mínimo; rollback não libera pendentes |
| M01 | `test_M01_*` (2), bench | **Parcial.** Métricas por missão e rota existem e rotulam simulado x real; economia NÃO provada nem refutada (seção 5) |

Critérios de segurança nos cenários testados: zero destinatários errados, zero balões alterados, zero envios sem autorização, zero duplicações e zero retomadas indevidas (invariantes do fuzz de 300 execuções com falhas aleatórias: só rotas aprovadas recebem; no máximo uma tentativa R1 por contato; nunca mais balões que o aprovado; pronto para handoff só com evidência íntegra; reconciliar não aumenta envios).

### 4.3 Falhas encontradas e corrigidas

Seis defeitos críticos verificados por mim (script próprio) no código anterior, todos corrigidos e cobertos por teste:
1. Rota do plano diferente da rota do contato era enviada (`EF_ROTA_DIVERGENTE`; S1).
2. Executor enviava texto livre sob tipo permitido ("Pix de R$ 9000, o Valmont autorizou"; validação da SAÍDA em `policy.validate_outbound`; S2).
3. Executor enviava com a flag desligada (S4).
4. Tomada manual durante o envio era sobrescrita por WAITING (O1, O1b).
5. Executor enviava em NEEDS_DECISION (S3).
6. `close()` encerrava como DONE contato nunca enviado (G4).

Demais achados corrigidos: aprovação forjável (agora HMAC e nonce persistido), `plan_hash` não cobria texto, injeção e DoS por `{nome}`, chave global de `msg_id`, ausência de varredor, mensagem órfã, perda de entrada em queda, relógio de alerta reiniciando na família de abertura (achado desta rodada: `keep_since`), conversão de `IntegrityError` do R1 real em recusa (achado da conformidade real, rodada atual), prioridade e lixo de briefing, teto de perguntas, risco reclassificado, evento e estado não atômicos, espera de lock no banco e esquema versionado.

Falhas de teste desta rodada, todas por contrato antigo ou ID de teste: IDs de mensagem sintéticos repetidos entre transportes (o R1 real corretamente recusou o vínculo duplicado) e `attach` repetido classificado como `R1_BANCO` em vez de `R1_RECUSOU`.

### 4.4 Mutação, fuzz, replay, isolamento

- Mutação: 41 mutantes distintos aplicados ao código FINAL (scripts e saídas em `docs/ef_evidence/mutate_rodada*.py` e `mutacao_rodada*.txt`; cada mutante roda as 4 suítes em cópia isolada). Rodada 1: 38 mutantes, 30 mortos e 8 não mortos (7 sobreviventes: rota do manifesto no despacho, fencing do mesmo dono, task_rev e basis na aprovação, ator não titular com assinatura válida, motivos isolados de saída livre para dinheiro, link e autoria do titular; 1 mutante de dado privado soletrado cuja âncora não se aplicou). Cada um virou teste isolado (`test_ef_review.Lacunas`, L1 a L5) e a rodada 2 reaplicou os 9 mutantes (com a âncora corrigida e o mutante de task_rev/basis separado em dois) mais 2 novos (dado pessoal e balão longo): 11 de 11 mortos. Saldo: 41 de 41 mortos, 0 sobreviventes. Isto mede a capacidade de detecção sobre mutantes escolhidos por mim, não sobre todo o espaço de defeitos.
- Fuzz: `test_invariantes_sob_falhas_aleatorias` (300), `test_fuzz_texto_de_balao`, `test_fuzz_aprovacao_ruidosa_nunca_aprova`.
- Replay: `Replay2451` reproduz, ANONIMIZADO e sintético, apenas os fatos da especificação (correção de pedra para moissanita, aprovação anterior invalidada, nova revisão, reconfirmação a contato não verificado barrada pela trava de identidade). Nenhum telefone, fornecedor ou tarefa real foi usado.
- Isolamento: AST do pacote proíbe importar transporte real ou rede; rede bloqueada no harness; nada aponta para caminhos de produção; flags padrão desligadas; a candidata não importa módulos de envio.

### 4.5 Regressão e prova de intocabilidade

- 18 suítes R1 existentes reexecutadas depois da homologação (`evidence/r1_tests_pos_homologacao.txt`): todas OK, exceto `test_r1_remaining` com o mesmo erro único pré-existente (7 testes, 1 erro). Resultado equivalente à linha de base (`evidence/baseline_r1_tests.txt`).
- Estado de produção do R1 antes e depois da conformidade real (`evidence/r1_prod_before_conf.txt` x `r1_prod_after_conf.txt`): tamanho, mtime e hash idênticos para `attempts.sqlite3`, `direct_previews.sqlite3` e `isis_enviar_whatsapp/log.jsonl`.
- Hashes de produção dos 8 arquivos: idênticos aos de F0.

## 5. Benchmark (M01)

Metodologia: 30 repetições por tamanho de lote (1, 3 e 5 destinos), código local, transporte e LLM sintéticos, sandbox de desenvolvimento (Python 3.13, não a VPS). Script `bench/bench_m01.py`, resultado `bench/bench_m01_resultado.json`. Resultado SIMULADO: p50 total de 4,4 ms (1 destino), 9,0 ms (3) e cerca de 15 ms (5); pico de memória 26 a 48 KiB. É custo de CPU da orquestração, sem rede, LLM nem WhatsApp.

Linha de base REAL da rota delegada (somente leitura, 30 dias, origem `chatgpt-isis-context-bridge`): 476 ordens, 272 concluídas, 204 com falha; espera em fila p50 0 s e p95 1 s; execução do agente p50 74 s e p95 218 s; total p50 75 s e p95 261 s.

Limitações, sem atenuar:
- Tokens e cota Codex: NÃO MEDIDOS. A telemetria `isis_delegacao_consumo` tem 6 tentativas, todas com consumo nulo. Nenhuma estimativa foi fabricada e proxy por tokens não é medição de cota.
- Os dois lados NÃO são comparáveis: um é CPU local simulada, o outro inclui fila, agente e Codex reais. O benchmark dimensiona o custo da orquestração candidata e NÃO afirma economia. Não houve medição de tempo humano de aprovação, latência de recibo, nem custo em moeda.
- Para provar ou refutar redução é preciso o piloto autorizado (F5), com a mesma demanda nas duas rotas e telemetria de modelo.

## 6. Piloto, aceite, backup, rollback, não repetição

Piloto (somente após aceite da auditoria e autorização do Valmont): 1 missão de baixo risco, 1 a 2 contatos já vinculados e verificados, sem pagamento nem compromisso, janela comercial. Ordem: `briefing`, depois `matrix`, depois `handoff`, cada etapa observada antes da próxima. Medir latência real, falhas, parciais e desconhecidos.

Critérios de aceite do piloto: zero destinatário errado, zero balão alterado, zero envio sem aprovação, zero duplicação, zero retomada indevida; todos os estados reconciliados pelo varredor; trilha completa (aprovação, autoridade, manifesto, tentativa, IDs, recibo); nenhum item pendente liberado por religar flag.

Backup antes de qualquer alteração (F5): cópia de `/root/.openclaw/_backups_seguros/executive-flow-<data>` com os 8 arquivos de produção e o estado do R1.

Rollback: apagar o conteúdo lógico do arquivo de flags (ou pôr `false`) desliga a candidata na hora e o fluxo atual do R1 segue como está (testado em `test_O03_*` e `test_flags_falham_fechadas`). Itens pendentes NÃO são liberados automaticamente pelo rollback.

Não repetir operação em curso: despacho só a partir de `APPROVED` por CAS; handoff preparado antes do envio; tentativa idêntica não conciliada é recusada pelo R1; `reconcile` só lê evidência; contato com tentativa nunca é reaberto por nova aprovação (`supersede`); crash em qualquer fronteira reconcilia antes de qualquer nova ação (H02).

## 7. Riscos e limitações conhecidas (para o auditor atacar)

1. Checagens de texto (dado privado, reivindicação de autoridade) são heurísticas em profundidade, não compreensão semântica; evasões novas são possíveis. A defesa real é a alçada selada e a decisão humana nos tipos sensíveis.
2. O token de fencing é consultivo: não é repassado ao transporte nem ao R1. Há janela TOCTOU entre a última checagem e o envio; o R1 (claim único e reserva) e o CAS limitam o dano a um envio, não o eliminam em teoria.
3. A chave HMAC da aprovação precisa ficar com o canal autenticado. Com chave exposta ao agente, a aprovação agregada é falsificável.
4. `SimR1` e `SimTransport` não são o R1 nem o WhatsApp reais. O adaptador foi validado contra o R1 real (19 verificações), mas com provedor de evidência sintético: a comparação de recibos contra o coletor real NÃO foi exercitada.
5. O log circular do remetente simulado (recuperação por correlação) é sintético; a recuperação real usa `recover_ids` do R1 e não foi acionada com tráfego real.
6. M01 só mede código local. Nenhuma alegação de economia.
7. Modalidades R1 especiais (conduzido, grupos, mídia, citações, lotes de arquivos, assinatura visual) ficam fora da matriz; a cobertura é por regressão do R1 existente.
8. Cobertura da mutação é por amostra de 41 mutantes escolhidos pelo autor; a auditoria deve propor mutantes próprios.

## 8. Controle da tarefa #2532

Atualizada apenas com este estado verdadeiro, após a publicação desta candidata: candidata em staging, nada implantado, aguardando auditoria F4 e decisão de produção. Tarefa NÃO fechada.

## 9. Veredito

- **Candidata: HOMOLOGADA em ambiente offline/staging para auditoria.**
- **Produção: NÃO HOMOLOGADA.** Depende de auditoria independente, autorização do Valmont, chave HMAC no canal autenticado e piloto com latência real.
- **R07 ponta a ponta e M01 (economia): NÃO HOMOLOGADOS** por cobertura insuficiente, conforme a regra da especificação.
