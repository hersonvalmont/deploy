# Parecer tecnico - gateway, chaves de confianca e atestacao ao arquivo executado (tarefa 2534)

Staging apenas. Nada implantado, nenhuma mensagem, nenhum reinicio, nenhum gasto. Base auditada pelo GPT: 351/351 testes, 15/15 hashes. Nucleo `src/isis_exec_flow` identico (diff vazio vs 58e5a27).

## 1. Ponto real de integracao do gateway
Producao e `openclaw-gateway.service` (usuario, PID 1782381, porta 18789). Plugins em `/root/.openclaw/extensions`; os ganchos `message_sending` e `reply_payload_sending` cancelam com `{cancel:true}` (contrato usado por plugin existente). O PID 3833073 e um container de homologacao isolado, fora de producao. Criado `staging_integration/gateway_plugin/` (plugin novo, nenhum existente alterado): leitura SQLite somente leitura do registro a cada envio, sem cache.

## 2. Validacao em staging (tests/test_ef_gateway.py, G01-G15, node real + registro real)
- Interceptacao nos dois ganchos; so eles registrados, prioridade 2000.
- Aliases: JID, @lid, digitos, chave de sessao, caixa alta, `+`, mensagem aninhada; numero parecido, outro canal e grupos seguem.
- WhatsApp sem conversa identificavel com piloto ativo: suprime. Sem concessao ativa: nada muda. Concessao expirada: libera.
- Registro: ausente = legado; arquivo corrompido ou diretorio no lugar = suprime; travado por escritor = suprime em menos de 3 s sem pendurar.
- Auditoria grava so ts, gancho e motivo (sem conteudo); falha de gravacao nao derruba nem libera.
- Concorrencia: escritor alternando claim e release com leitor em loop: 0 excecoes, so veredictos conhecidos; sob rajada o leitor espera ate 250 ms e nega.
- Latencia (3.000 decisoes, abre o banco a cada envio): p50 0,04 ms, p99 0,20 ms local; VPS node 24: p50 0,07 ms, p99 0,24 ms.
- Rollback: remover o registro restaura o legado; remover a pasta do plugin remove os ganchos (verificar na fase D).

## 3. Protecao das chaves publicas de confianca (trust.py, T01-T10)
Chaves e escopo so valem se: arquivo regular sem link simbolico, dono root ou o usuario do piloto, sem escrita por grupo ou outros, todos os diretorios ate a raiz idem (sticky como /tmp aceito), e sha256 igual ao fixado em `key_pins` quando configurado. Chave gravavel por outros, trocada, de dono estranho ou com fixacao divergente fecha a admissao. Chave de governanca e escopo seguem a mesma regra. Contraponto: a fixacao so protege se o valor fixado ficar fora do alcance do agente (cerimonia da fase B do plano); a chave privada nunca esta na VPS.

## 4. Atestacao ligada ao arquivo efetivamente executado (executed.py, T12-T21)
O hash usado vem do que o servico executa: PID da unidade (systemd, inclusive `--user` para o gateway), script da linha de comando do processo (relativo resolvido pelo cwd do processo) e ExecStart da unidade precisam apontar ao mesmo arquivo configurado; arquivo modificado depois do inicio do processo, servico parado, systemctl indisponivel ou processo executando outro arquivo = nao atestado. Gateway: hash da arvore do plugin, sem links, todos os arquivos mais antigos que o inicio do processo. Verificado na VPS real, somente leitura: os 3 servicos resolvem sem problemas para os arquivos originais (hashes de producao), a unidade de usuario do gateway resolve, e nenhum arquivo de producao foi escrito.

## 5. Testes
386 OK na VPS (node 24, sem skips) e 386 OK local (20 skipped opcionais). Evidencia: `docs/ef_evidence/gateway_confianca_2534_testes.txt`; manifesto: `docs/ef_evidence/manifesto_sha256_2534_r3.txt`; plano: `docs/EXECUTIVE_FLOW_2534_PLANO_IMPLANTACAO.md`.

## 6. Limites
Plugin nao instalado; contrato `{cancel:true}` demonstrado so por plugin existente e pelo harness, nao ao vivo; `before_tool_call` nao coberto; prova de carregamento em memoria do gateway limitada a mtime; bloqueio de teste a terceiros e R1 intactos (nenhuma previa externa emitida).
