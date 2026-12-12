#!/bin/bash
# Executa o motor numa unidade systemd TRANSITÓRIA e isolada:
#  - sem rede (PrivateNetwork=yes: só loopback próprio; egress e Ollama inacessíveis)
#  - sistema de arquivos somente leitura, exceto state/isis_engelinhas_intelligence
#  - limites próprios (CPU 200%, RAM 4 GiB, nice 15, IO idle); não toca firewall global
#  - nenhum serviço existente é alterado ou reiniciado
# Uso: run_isolated.sh [--wait] <sufixo> <args do cli...>
set -euo pipefail
WAIT=()
if [ "${1:-}" = "--wait" ]; then WAIT=(--wait --pipe --quiet); shift; fi
SUF="$1"; shift
NS=/root/.openclaw/workspace/state/isis_engelinhas_intelligence
mkdir -p "$NS/home" "$NS/logs"
exec systemd-run "${WAIT[@]}" --collect --unit="isis-engelinhas-intelligence-${SUF}" \
  -p PrivateNetwork=yes -p ProtectSystem=strict -p ProtectHome=read-only -p PrivateTmp=yes \
  -p NoNewPrivileges=yes -p RestrictAddressFamilies="AF_UNIX AF_INET AF_INET6" \
  -p ReadWritePaths="$NS" \
  -p MemoryMax=4G -p MemoryHigh=3584M -p CPUQuota=200% -p Nice=15 -p IOSchedulingClass=idle -p TasksMax=64 \
  -p WorkingDirectory=/root/.openclaw/workspace/tools \
  -p Environment=PYTHONPATH=/root/.openclaw/workspace/tools \
  -p Environment=HOME="$NS/home" -p Environment=XDG_CACHE_HOME="$NS/home/.cache" \
  -p Environment=TORCH_HOME="$NS/home/.torch" -p Environment=HF_HUB_OFFLINE=1 -p Environment=TRANSFORMERS_OFFLINE=1 \
  -p Environment=OMP_NUM_THREADS=2 -p Environment=PYTHONWARNINGS=ignore \
  -p StandardOutput=append:"$NS/logs/${SUF}.out" -p StandardError=append:"$NS/logs/${SUF}.err" \
  /usr/bin/python3 -m isis_engelinhas_intelligence.cli "$@"
