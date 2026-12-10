# Parecer tecnico - candidata final da exclusividade (tarefa 2534)

Staging apenas. Nada implantado, nenhuma mensagem, nenhum reinicio, nenhum gasto. Base auditada pelo GPT: cf0094e (386/386, 25/25). Arquitetura nao reaberta. Nucleo `src/isis_exec_flow` identico (diff vazio vs 58e5a27).

## 1. Canal antes do registro
`decide` do plugin agora identifica o canal primeiro: evento de canal conhecido que nao e WhatsApp (telegram, discord, email) retorna sem abrir o registro, entao registro corrompido, travado ou ausente nao afeta outros canais (G16). Evento sem marcador de canal, so digitos, ou de outro canal com JID de WhatsApp continua consultando o registro e falha fechado (G17). Contraponto: um evento WhatsApp que chegue rotulado com outro canal conhecido e sem nenhum JID passaria; o contrato dos ganchos e o mesmo do plugin existente.

## 2. Raiz de confianca independente do agente com root (`trustroot.py`, R01-R16)
Premissa: quem tem root na VPS altera qualquer arquivo e verificador local. A autorizacao passa a exigir assinatura Ed25519 de uma raiz guardada pelo Valmont fora da VPS. Token de ATIVACAO amarra digest do escopo (rota, tarefa, janela, aliases, exclusividade, fixacao de chaves, hash das atestacoes, consentimento), hash do codigo do piloto e do nucleo, validade e a raiz; `REQUIRE_ROOT` e padrao ligado (R14, em interpretador novo). Qualquer troca de escopo, processador, atestacao, chave ou codigo fecha a admissao (R03-R12); desligar nao exige nova assinatura (R05). Tokens de FASE autorizam cada passo do kit de implantacao para o manifesto exato (R15). `trustroot audit` verifica a partir de checkout limpo com a impressao digital confirmada pelo Valmont (R06, R16). Limite assumido e testado: o root da VPS pode trocar a raiz publica e o verificador local; nao forja autorizacao da raiz legitima e a troca e detectada pela auditoria externa. A seguranca final depende de o Valmont conferir a impressao digital por canal proprio e de a chave privada nunca estar na VPS.

## 3. Latencia sob concorrencia
Ver `docs/ef_evidence/latencia_concorrencia_2534_r4.txt`. O registro passou a modo WAL (leitor nao espera escritor). Tempestade de escritas: de 26-41 decisoes em 1,5 s e p99 de 238-333 ms para 1.350-4.500 decisoes e p99 de 3,5-9 ms. Com escritor em processo separado: p99 de 1,4 ms (VPS) a 3,5 ms (local), maximo 34 a 105 ms, zero negativas. Nao reproduzi os 333 ms fora da tempestade em thread; relato isso como limite.

## 4. Kit de execucao das fases A-F (`deploykit.py`, K01-K16)
Plano sem efeito; `apply` so com token de fase; backup com SHA256SUMS; pre-voo que recusa se a producao mudou desde o build (nada e tocado); aceite medido pelo hash EXECUTADO, servico ativo, PID novo, porta; rollback automatico por fase, que so restaura o que a propria fase trocou; trava de 1 reinicio por hora no gateway (reversao pode passar, registrada); canario sintetico com zero mensagens e zero residuos; rollback completo restaura o estado original byte a byte (K15). Corrigido durante a rodada: o rollback inicial restauraria backup por cima de mudanca legitima posterior (agora K09 e K15b).

## 5. Testes e evidencias
421 testes OK na VPS staging (Python 3.12, node 24, sem skips, commit d51de42; o commit final so endurece o teste G11 e acrescenta documentos, e a reexecucao nele esta registrada na tarefa 2534) e 421 OK local (20 skipped opcionais); GPT havia medido 386. Manifesto: `docs/ef_evidence/manifesto_sha256_2534_r4.txt`. Plano e criterios: `docs/EXECUTIVE_FLOW_2534_PLANO_IMPLANTACAO.md`.

## 6. Limites residuais
Plugin e kit nunca executados na VPS real; `before_tool_call` nao coberto; prova de carga do plugin em memoria limitada a mtime; o canario ao vivo (fase F) e a primeira evidencia real do contrato `cancel`; a raiz de confianca depende de custodia humana da chave privada.
