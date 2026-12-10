# Parecer tecnico - rodada corretiva do commit 6d0e6f7 (tarefa 2534)

Escopo: somente staging. Nada implantado, nenhuma mensagem enviada, nenhum servico reiniciado, nenhum gasto, nenhum bloqueio contornado.
Nucleo homologado `src/isis_exec_flow` byte-identico (diff vazio contra 58e5a27 e 41ba9dc). Codigo: commit a4a102f.

## Achados da auditoria e correcao

1. Autenticidade das atestacoes. Antes: bastava `honors_registry=true` e texto livre. Agora (`attestations.py`): lista de atestacoes Ed25519; a chave publica fica em `attestation_public.pem` ao lado do escopo, a privada nunca com o agente. Cada atestacao cita processador, protocolo `exclusivity-gate/1`, `code_sha256` do arquivo do processador (copia com o gancho), validade e referencia de evidencia. A admissao verifica assinatura, protocolo, nome, validade ate o fim da janela e RECALCULA o sha256 do arquivo configurado em `processor_files`. Texto livre, assinatura invalida, payload alterado, assinatura reaproveitada em outro processador, codigo alterado, validade curta, arquivo corrompido ou chave ausente: nao atestado (C02-C09, C38).
2. Fencing obrigatorio. `holds(chats, owner, fences)` exige a fence exata em todos os aliases. `isolar` grava as fences recebidas em `pilot_fences.json` (atomico); admissao e guarda de envio exigem concessao ativa com essas fences. Perder e readquirir a concessao muda a fence e fecha o piloto antigo; sem arquivo ou com valor adulterado fecha; `liberar` e `rollback` removem o arquivo (C10-C16).
3. Vinculo criptografico do consentimento. O corpo assinado cobre destinatario, tarefa, aliases ordenados, id da mensagem de evidencia, hash do texto, momento do aceite, revisao, validade e janela ABSOLUTA (inicio e fim) mais limites. A prova no coletor usa os mesmos aliases assinados. Trocar alias, id da evidencia, momento do aceite ou deslizar a janela invalida a assinatura; aceite posterior ao inicio da janela e recusado (C20-C23, C26).
4. Limite estrito. Janela maxima 1800 s sem tolerancia (a de 10 s foi removida) na politica externa e em `PilotScope.closed_reason` para qualquer piloto (`janela_acima_de_1800s`); ttl maximo da concessao 1800 s. Testes nos limites 1795/1796/1805 e 1791 (C24, C25, C17).
5. Integracao nos processadores (staging). `staging_integration/`: `isis_exclusivity_gate.py` (somente stdlib, leitura do registro; sem registro = legado; registro ilegivel = nega; outro dono em qualquer alias, inclusive por digitos do telefone = nega), `gateway_exclusivity_hook.js` (falha fechada, nao instalado no gateway) e `patcher.py`. O patcher grava COPIAS dos tres processadores com 4 linhas adicionadas cada (ancora unica, AST valido, diff so de adicoes, nenhuma remocao). Executado na VPS sobre copias somente leitura dos originais: hashes de producao conferidos antes e depois, iguais. Os hashes das copias entram nas atestacoes. ack_rapido e dm_complement pulam a conversa e registram `pulou_exclusividade_piloto`; delegation devolve `EXCLUSIVIDADE_PILOTO` sem enviar (C27-C38).

## Testes
Suite completa: 351 OK (VPS staging, sem skips) e 351 OK local (20 skipped opcionais). Adversos (forja, replay de assinatura, codigo alterado, alias, evidencia, janela), concorrencia (16 disputantes, 1 vence; fences monotonicas), regressao (P01-P24, E01-E20 adaptados: janela 1790 s, silencio 600 s, fence obrigatoria), rollback (liberar/rollback). Evidencia: `docs/ef_evidence/rodada_corretiva_2534_testes.txt`; manifesto: `docs/ef_evidence/manifesto_sha256_2534_r2.txt`.

## Limites e contrapontos
- Os ganchos nao estao instalados em producao: o piloto externo continua dependendo de deploy autorizado e de atestacoes assinadas pela operacao com a chave privada (fora do agente). Sem isso a admissao fecha.
- O gateway: so existe o adaptador e o teste do contrato; o ponto real de instalacao no gateway nao foi localizado nem alterado.
- O gate le o registro por SQLite somente leitura a cada chamada; custo de latencia nao medido em carga real.
- A previa R1 do piloto externo (Sofia) segue recusada e o bloqueio de mensagens de teste a terceiros segue valendo; nada foi contornado.
