#!/bin/bash
# AE-V1.0: executa um comando dentro de um sandbox isolado na VPS.
# - namespace de montagem privado e SEM rede externa (só lo, ativa a partir da rodada 3);
# - /root substituído por memória (tmpfs) com CÓPIA das ferramentas; estado sintético criado pelos testes;
# - processo final como nobody, sem novos privilégios; nada persiste ao sair, exceto a pasta de saída (evidence).
# Uso: ae_sandbox.sh antes|depois SAIDA_EM_EVIDENCE -- comando...
#   antes  = ferramentas de produção (cópia, sem patch)
#   depois = ferramentas de produção + arquivos de staging (patches AE-V1 e módulo novo)
set -euo pipefail
H=/root/.openclaw/homologacao/autonomia-executiva-v1-20261212
FASE="$1"; SAIDA="$2"; shift 2; [ "${1:-}" = "--" ] && shift
case "$FASE" in antes|depois) ;; *) echo "fase inválida"; exit 2;; esac
case "$SAIDA" in "$H"/evidence/*) ;; *) echo "a saída deve ficar em $H/evidence"; exit 2;; esac
mkdir -p "$SAIDA"; chown nobody:nogroup "$SAIDA"; chmod 700 "$SAIDA"
# Só os ESQUEMAS (sem dados) das bases reais, lidos em modo somente leitura.
sqlite3 -readonly /root/isis-task-panel/data/tasks.sqlite3 ".schema --nosys" > "$H/pkg/tasks_schema.sql"
sqlite3 -readonly /root/.openclaw/workspace/state/isis_whatsapp_memory/whatsapp-memory.sqlite3 ".schema --nosys" > "$H/pkg/collector_schema.sql"
exec unshare --mount --net --propagation private -- /bin/bash -euo pipefail -c '
H="$1"; FASE="$2"; SAIDA="$3"; shift 3
[ "$(findmnt -no PROPAGATION /)" = "private" ] || { echo "propagação de montagem não é privada; abortado"; exit 3; }
mount -t tmpfs -o size=128m,mode=1777 tmpfs /tmp
mkdir -p /tmp/real /tmp/out
mount --rbind /root /tmp/real  # /root/.openclaw é montagem própria (bind de /data/.openclaw)
mount --bind "/tmp/real${SAIDA#/root}" /tmp/out
TAM=1g; [ "${AE_DADOS_REAIS:-0}" = 2 ] && TAM=2g
mount -t tmpfs -o size=$TAM,mode=755 tmpfs /root
W=/root/.openclaw/workspace
mkdir -p "$W/tools" "$W/state/capability_governor" "$W/config" /root/isis-task-panel/data /root/aev1 "$W/state/isis_pessoas_modulo"
cp -a /tmp/real/.openclaw/workspace/tools/. "$W/tools/"
cp -a /tmp/real/.openclaw/workspace/config/. "$W/config/" 2>/dev/null || true
cp /tmp/real/.openclaw/workspace/state/capability_governor/policy.json "$W/state/capability_governor/"
# só a declaração de capacidades do gateway (sem chave de identidade, sem fila real)
mkdir -p "$W/state/isis_wa_envio"; cp /tmp/real/.openclaw/workspace/state/isis_wa_envio/capabilities.json "$W/state/isis_wa_envio/"
if [ "$FASE" = depois ]; then cp -a /tmp/real${H#/root}/staging/tools/*.py "$W/tools/"; fi
cp -a /tmp/real${H#/root}/pkg/repo/tests/. /root/aev1/
cp /tmp/real${H#/root}/pkg/tasks_schema.sql /tmp/real${H#/root}/pkg/collector_schema.sql /root/aev1/
# R1 ORIGINAL de produção (para provar compatibilidade dos dados) e o script de rollback de dados.
mkdir -p /root/aev1/original; cp /tmp/real/.openclaw/workspace/tools/isis_r1_integridade_v1.py /root/aev1/original/
cp /tmp/real${H#/root}/pkg/repo/patches/rollback_dados_ae_v1.py /root/aev1/
# Rodada 3 (infraestrutura de testes, sem dados reais): patches separados, código e venv do painel (sem backups nem dados),
# esquemas de testes do pré-exec, e a interface de loopback ativa (continua SEM rede externa: o namespace não tem outra interface).
mkdir -p /root/aev1/patches; cp /tmp/real${H#/root}/pkg/repo/patches/*.py /root/aev1/patches/
mkdir -p /root/isis-task-panel/app; cp /tmp/real/isis-task-panel/app/*.py /root/isis-task-panel/app/
cp -a /tmp/real/isis-task-panel/venv /root/isis-task-panel/venv
if [ -d /tmp/real/isis-preexec-dev/tests/schemas ]; then mkdir -p /root/isis-preexec-dev/tests; cp -a /tmp/real/isis-preexec-dev/tests/schemas /root/isis-preexec-dev/tests/; fi
ip link set lo up
# extensões JS usadas por suítes (sem backups e sem a configuração privada do piloto de condução)
mkdir -p /root/.openclaw/extensions
for x in isis-whatsapp-policy-pipeline-v1 isis-whatsapp-output-guard; do
  [ -d "/tmp/real/.openclaw/extensions/$x" ] && tar -C /tmp/real/.openclaw/extensions --exclude="*.bak-*" --exclude="conducao-self-pilot-config.json" -cf - "$x" | tar -C /root/.openclaw/extensions -xf -
done
# Modo OPCIONAL de dados reais (AE_DADOS_REAIS=1: tarefas, pessoas, chat da tarefa; =2: também o coletor do WhatsApp).
# Cópia consistente (.backup) para a memória do sandbox, journal DELETE, dono root e modo 0444: leitura só; qualquer gravação
# vira erro visível. Some ao sair. A saída gravada pelo runner mascara telefones e e-mails.
REAIS=""
if [ "${AE_DADOS_REAIS:-0}" != 0 ]; then
  REAIS="isis-task-panel/data/tasks.sqlite3 isis-task-panel/data/chat_tarefa.sqlite3 .openclaw/workspace/state/isis_pessoas_modulo/pessoas.sqlite3"
  [ "${AE_DADOS_REAIS}" = 2 ] && REAIS="$REAIS .openclaw/workspace/state/isis_whatsapp_memory/whatsapp-memory.sqlite3"
  for db in $REAIS; do
    mkdir -p "/root/$(dirname "$db")"
    sqlite3 -readonly "/tmp/real/$db" ".backup '"'"'/root/$db'"'"'"
    sqlite3 "/root/$db" "PRAGMA journal_mode=DELETE" > /dev/null
  done
fi
sha256sum "$W"/tools/isis_r1_integridade_v1.py "$W"/tools/isis_enviar_whatsapp.py "$W"/tools/isis_pra.py > /tmp/out/hashes_$FASE.txt
touch /root/aev1/SANDBOX
chown -R nobody:nogroup /root
for db in $REAIS; do chown root:root "/root/$db"; chmod 0444 "/root/$db"; done
# A partir daqui o teste não precisa da árvore real: desmonta (a saída /tmp/out é uma montagem própria e continua).
umount -l /tmp/real
cd /root/aev1
if [ "${AE_USERNS_ROOT:-0}" = 1 ]; then
  # euid 0 só dentro de um user namespace (root interno = nobody externo), para suítes que exigem administrador local.
  exec python3 /root/aev1/ae_userns.py env -i HOME=/tmp PATH=/usr/local/bin:/usr/bin:/bin LANG=C.UTF-8 \
    TZ=America/Sao_Paulo PYTHONDONTWRITEBYTECODE=1 AE_OUT=/tmp/out AE_FASE="$FASE" AE_DADOS_REAIS="${AE_DADOS_REAIS:-0}" AE_TIMEOUT="${AE_TIMEOUT:-90}" AE_USERNS_ROOT=1 "$@"
fi
exec setpriv --reuid=nobody --regid=nogroup --clear-groups --no-new-privs env -i HOME=/tmp PATH=/usr/local/bin:/usr/bin:/bin LANG=C.UTF-8 \
  TZ=America/Sao_Paulo PYTHONDONTWRITEBYTECODE=1 AE_OUT=/tmp/out AE_FASE="$FASE" AE_DADOS_REAIS="${AE_DADOS_REAIS:-0}" AE_TIMEOUT="${AE_TIMEOUT:-90}" "$@"
' _ "$H" "$FASE" "$SAIDA" "$@"
