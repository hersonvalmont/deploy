# AUTH-CONTATO-V1: autorizacao pontual de contato (SYNC_REVIEW x R1)

Data: 04/12/2026. Tarefa #2201, erro `explicit_contact_limit`, ref `527592a3dc61`.

## Causa raiz
`next_action` da tarefa trazia "nao contatar a escola nem a terapeuta". `isis_limites_contato.motivo_bloqueio`
tratava essa restricao sobre OUTRAS partes como bloqueio geral (o escopo institucional so isentava "escola" seguida
de ponto ou virgula). O R1 prova conteudo, rota e hashes, mas nao existia autorizacao do titular com escopo exato
para liberar um envio apesar de restricao sobre terceiros. Incompatibilidade de contrato; nao falha de dados.

## Solucao estrutural
- `src/isis_autorizacao_contato.py`: registro proprio (sqlite) vinculado a tarefa, destinatario canonico com
  identidade familiar verificada, conteudo exato (hash do texto + de cada balao), hash das clausulas de restricao,
  validade <= 30 min e <= sessao @conducao, uso unico (consumo atomico amarrado a tentativa R1 ja reservada).
  Revogavel, inclusive durante o transporte. Falha fechada.
- `patches/aplicar_auth_contato_v1.py`: `isis_limites_contato.clausulas_de_bloqueio` (campo, tipo, alvo; `motivo_bloqueio`
  mantem a mesma semantica) e, no SYNC_REVIEW, `prepare_send` (valida e consome apos as demais checagens) e `check_send`
  (revalida por balao so a autorizacao consumida pela mesma tentativa).
- Nao altera regex, nao apaga restricao, nao reescreve dados. Pausa passiva, proibicao global e proibicao do proprio
  destinatario continuam bloqueando.

## Verificacao
- `tests/test_autorizacao_contato.py`: 34 testes (funcionais e adversariais), 34/34 OK; 4 de 6 mutantes mortos, 2 equivalentes.
- Regressao: 24 suites existentes (SYNC, limites, R1, conducao) identicas ao baseline, todas OK.
- Homologacao em producao sem envio (store, ledger e sessao temporarios; #2201 real em leitura).
- Envio: cinco baloes aprovados (hashes conferidos contra o manifesto), tentativa R1 `8a09ebc557a5`, todos ENTREGUE por id exato.

## Rollback
Restaurar `isis_limites_contato.py` e `isis_sincronizacao_operacional.py` do backup
`/root/.openclaw/_backups_seguros/r1-contact-auth-20261204` e remover `isis_autorizacao_contato.py`. Sem reinicio.
