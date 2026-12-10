# Executive Flow V1.1.1 - adendo de correcao pontual

Base: 953034d (V1.1, 15 defeitos A01 a A15 aprovados na reauditoria GPT). Escopo desta rodada: somente E4 e a fixture de IDs sinteticos.

## Causa raiz do E4
`ops.reconcile_followup` reanexava ao R1 os mesmos ids de um envio parcial quando `verify` voltava PENDENTE_IDS. O R1 real recusa recibo ja vinculado (`receipt_owner.mid` UNIQUE), o `EFError R1_RECUSOU` escapava de `sweep` (que so tratava `Conflict`) e podia interromper a varredura. Nao houve reenvio nem envio indevido: falha de conciliacao e operabilidade.

## Correcao
1. `ops.reconcile_followup`: idempotente a partir da evidencia persistida. So reanexa ids que a evidencia ainda nao tem. Se o R1 recusar, registra o evento `reconcile_error` por contato, devolve `errors`, mantem o contato em FOLLOWUP_RECONCILE e nao libera nenhum envio novo.
2. `ops.sweep`: trata `EFError` por contato, registra `reconcile_error`, acumula em `rep["errors"]` e segue para os demais contatos.
3. Fixture: `SimTransport(id_base=...)` e faixas disjuntas no runner `ef_real_r1_conformance.py` (transportes que compartilham um ledger nao reutilizam ids). O R1 nao foi alterado e continua recusando recibo duplicado.

## Verificacao (detalhes em docs/ef_evidence/v111_vps_evidencia.txt)
- E4 contra o R1 real copiado: ok. PropsReal: 19 testes, OK.
- Conformidade R1: 19 de 19 verificacoes ok.
- Suite existente: 224 testes OK na VPS (0 skipped); local 224 OK, 20 skipped (sem R1 real).

## Nao reexecutado (por instrucao)
Mutacao, benchmark, novos revisores, as 18 suites historicas do R1. Limites da reauditoria seguem validos: ScriptRoutePort testado com stub, CLI so por AST, integracao real com Control, Memory e Fixer e F5 nao demonstradas.

## Producao
Nada implantado, nenhuma flag ativada, nenhum envio, nenhum reinicio. Observacao: o hash de attempts.sqlite3 de producao mudou durante a janela de execucao sem linha nova e sem relacao comprovada com os testes (ver evidencia); reexecucoes isoladas nao o alteram.
