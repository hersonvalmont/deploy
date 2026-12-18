# Laboratório Uniplay + Ísis V1.0 (F1/F2) - tarefa #2798

Laboratório isolado de homologação operacional. **Somente simulação.** Nenhum componente aqui fala com
WhatsApp, Pushover, Ísis Control, painel Uniplay, Pix ou qualquer serviço real. Não há credenciais reais,
destinatários reais nem código de produção importado.

## Estrutura

| Caminho | Conteúdo |
|---|---|
| `uniplay_lab/guard.py` | Trava de isolamento fail-closed (modo LAB, ambiente, egress, imports, caminhos, destinatários, netns) |
| `uniplay_lab/core.py` | Relógio virtual (America/Sao_Paulo), base SQLite independente, eventos estruturados, redação, idempotência |
| `uniplay_lab/policy.py` | As 23 decisões (D01-D23) como regras rastreáveis; janela 22h-07h; preços; compensação |
| `uniplay_lab/compat.py` | Compatibilidade de aparelho, escolha IPTV/P2P, validação da foto do MAC no app |
| `uniplay_lab/adapters/fakes.py` | Simuladores: WhatsApp/R1, Pushover, Ísis Control, painel Uniplay (base própria) |
| `uniplay_lab/engine.py` | Motor operacional (qualificação, teste 6h, retorno, Pix, conversão, pacotes, renovação, reativação, migração, cancelamento, suporte, compensação) |
| `uniplay_lab/lab.py` | Contexto do laboratório e simulação de reinício |
| `tests/test_homologacao_h01_h24.py` | Matriz H01-H24 (um teste por caso) |
| `run_lab.py` | Executor reproduzível (namespace de rede isolado + ambiente vazio + manifesto) |
| `mutacao.py` | Teste de mutação: 10 defeitos plantados que a matriz precisa detectar |
| `docs/RELATORIO_HOMOLOGACAO_F2.md` | Relatório executivo, isolamento, limitações e pendências F3/F4 |
| `docs/MATRIZ_H01_H24.md` | Matriz preenchida com resultados e evidências |
| `evidencias/<run>/` | Evidências de cada execução (ver abaixo) |

## Requisitos

Linux com Python 3.11+ (testado em 3.13) e `unshare` (util-linux) com permissão para criar namespace de rede
(root ou user namespaces). Sem dependências externas: só biblioteca padrão. Se `unshare -n` não funcionar,
o executor para com `ISOLAMENTO_NAO_ASSEGURADO` e não roda teste algum.

## Reproduzir

```bash
cd <raiz do repositório>
python3 lab/run_lab.py --run-id MEU-RUN          # H01-H24; rc=0 só com 24/24
python3 lab/mutacao.py /tmp/mutacao-uniplay      # 10/10 mutações precisam ser detectadas
sha256sum -c lab/evidencias/MEU-RUN/MANIFEST.sha256   # confere os arquivos do run
```

O que o executor faz:
1. Fotografa o SHA-256 de todos os arquivos versionados fora de `lab/` (`prod_snapshot_pre.json`).
2. Reexecuta a si mesmo com `unshare -n env -i ...`: namespace de rede só com `lo` e ambiente com apenas
   `UNIPLAY_LAB_MODE=LAB`, `PATH`, `HOME` e caminhos do run (as ~200 variáveis do shell, inclusive tokens, são descartadas).
3. Dentro dele, `guard.activate()` confere modo, ambiente, netns e liga os bloqueios; qualquer falha aborta.
4. Roda H01-H24, grava `results.json`, `MATRIZ_H01_H24.md`, `isolamento_interno.json` e `cases/Hxx/`.
5. Fora do namespace, recalcula os hashes produtivos (`prod_snapshot_pos.json`) e gera `MANIFEST.sha256`.

## Evidências de um run

| Arquivo | Conteúdo |
|---|---|
| `results.json` | veredito, resultado e duração por caso, contadores por laboratório |
| `MATRIZ_H01_H24.md` | matriz gerada automaticamente |
| `cases/Hxx/evidence.json` | verificações nomeadas e contadores do caso |
| `cases/Hxx/<lab>/events.jsonl` | eventos estruturados (run_id, correlation_id, idem, estado anterior/novo, regra) |
| `cases/Hxx/<lab>/lab.db` | base do laboratório (clientes, contas, testes, pagamentos, outbox, alertas, idempotência, operações, eventos, tarefas simuladas) |
| `cases/Hxx/<lab>/panel.db` | base do painel Uniplay simulado (sistema externo fictício; senhas sintéticas `LABPW-`) |
| `isolamento_externo.json` / `isolamento_interno.json` | comando de isolamento, interfaces do netns, ambiente do processo, sondas de kernel, bloqueios |
| `prod_snapshot_pre.json` / `prod_snapshot_pos.json` | hashes produtivos antes/depois |
| `MANIFEST.sha256` | SHA-256 do código, documentos e evidências |

Variação esperada entre runs: contagem de eventos de "duplicata suprimida" nos trechos com threads (depende do
escalonamento) e o `r1_aprovacao_id` (aleatório por desenho). Resultados, estados e contadores de efeito são iguais.

## Fora do escopo

F3 (inspeção da API real) e F4 (piloto real) **não estão autorizadas**. Este laboratório não deve ser
implantado em produção; integração real exige nova autorização expressa do Valmont.
