# Segurança de publicação: Ísis Inteligência Executiva Engelinhas

Regra: nenhum dado empresarial ou pessoal real entra no repositório. Isso vale para código, testes, documentação e mensagens de commit. Os testes usam dados sintéticos. Fatos, nomes e números reais ficam só na VPS.

## 1. Configuração privada (fora do git)

Arquivo: `state/isis_engelinhas_intelligence/config_privada.json` na VPS, com chmod 600. Outro caminho pode ser indicado pela variável `ISIS_EI_PRIVATE_CONFIG`.

| Chave | Uso |
|---|---|
| `escopos.<escopo>.chats` | grupos de WhatsApp lidos pela ingestão |
| `escopos.<escopo>.conta_coletora_nome` | rótulo da conta coletora nos relatórios |
| `participantes_internos` | membros internos (camada temática) |
| `cidade_sede` | cidade da sede (enriquecimento de rajadas e operações) |
| `locais_operacionais` | locais reconhecidos como claim `local` (regra `place.config`) |
| `termos_tema` | termos extras por tema (título do tema e lista de termos) |
| `termos_antecipacao` | nomes de parceiros de antecipação de recebíveis |

Chave que começa com `_` é comentário. Chave desconhecida é ignorada e listada em `ignoradas`.

Sem o arquivo, a coleta fica fechada: nenhum grupo é lido e nenhuma mensagem é marcada como apagada. Também não há locais nem participantes. O motor continua determinístico.

Mudar `cidade_sede` ou `locais_operacionais` muda a versão efetiva das claims (`claims-X+cfgNNNNNNNN`). Depois de editar, rode `claims` e em seguida `correlate`. Enquanto houver claims de versão anterior, a correlação recusa rodar e não altera nada. O relatório também avisa que as claims estão desatualizadas.

## 2. Camadas de proteção

1. Hook `pre-commit` em `.githooks/`: bloqueia o commit quando uma linha adicionada traz dado real. Ative uma vez por clone com `git config core.hooksPath .githooks`.
2. Teste T13 da suíte do motor:
   - cada detector funciona;
   - o relatório não imprime o valor;
   - o pacote e a documentação do motor não têm dado real.
3. GitHub Actions `sentinela-publicacao`: verifica as linhas adicionadas em cada push e pull request. Detecta depois da publicação, mas não impede.
4. Verificação na VPS com os termos privados (nomes, grupos, locais, CNPJs, contas e identificadores do banco do motor), antes de publicar.
5. Varredura de segredos e proteção de push do GitHub. Cobrem só credenciais de provedores conhecidos e, em repositório privado, podem depender de plano pago.

O verificador é `src/isis_engelinhas_intelligence/privacidade.py`, feito só com a biblioteca padrão e sem rede. Ele nunca imprime o valor encontrado: mostra arquivo, linha, categoria e uma máscara com os dois primeiros caracteres e o tamanho.

## 3. Procedimento para publicar

1. Rodar a suíte: `cd src && PYTHONPATH=. python3 -m unittest isis_engelinhas_intelligence.tests.test_motor`.
2. Rodar a sentinela local: `python3 src/isis_engelinhas_intelligence/privacidade.py --arquivos src/isis_engelinhas_intelligence docs`.
3. Copiar para a VPS os arquivos que serão publicados, numa pasta de homologação, e rodar lá:
   `python3 -m isis_engelinhas_intelligence.privacidade --arquivos <pasta> --termos-privados <config_privada.json> --banco <engelinhas_intel.sqlite3>`
   O resultado exigido é zero bloqueios. Os avisos (palavra isolada que também aparece no corpus) são revisados na própria VPS com `--revelar`, que é proibido em CI.
4. Fazer o commit, já com o hook ativo, e o push.

## 4. Valor sintético novo

1. Conferir na VPS que o valor não existe no corpus: unidades de texto, claims e entidades.
2. Incluir o valor em `SINTETICOS_PERMITIDOS`, com um comentário dizendo onde é usado.
3. Nos testes do verificador, montar os positivos em tempo de execução, para que o fonte continue limpo.

## 5. Visibilidade e credenciais

1. **Repositório privado** (opção B, aprovada em 12/12/2026). Voltar a público só depois de três condições:
   - o expurgo dos commits retirados confirmado;
   - a varredura da história inteira de todas as branches com zero bloqueios;
   - a decisão do titular.
2. **Token** nunca vai embutido em URL de remote, em script versionado ou em log. Fica em arquivo de segredo com permissão 600, fora do repositório.
3. **Token novo:** prefira fine-grained, restrito a um repositório, com permissão mínima e com validade. Valide o acesso sem imprimir o valor (status HTTP e escopo).
4. **Token sem consumidor:** revogue, em vez de guardar.

## 6. Limitações

- Sem a camada privada, o verificador não reconhece nomes próprios. Na nuvem ele só vê padrões.
- O hook depende de ativação em cada clone. A sessão de nuvem começa com um clone novo.
- O CI só detecta depois do push. Retirar um dado já publicado exige reescrita autorizada e pedido de expurgo ao GitHub.
- Arquivo binário não é lido. Os tipos de dado comuns (banco SQLite, planilha, extrato, PDF, chave) são bloqueados pela extensão.
- Os avisos de palavra do corpus pedem revisão humana. Palavras comuns podem coincidir com nomes de contrapartes.
