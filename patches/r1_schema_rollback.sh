#!/usr/bin/env bash
# Rollback da correção R1 schema (12/12/2026, #2535). Restaura o isis-poderes.js anterior e reinicia SÓ a ponte MCP.
# Efeito colateral do rollback: volta a tupla em agenda_* e o ChatGPT deixa de aceitar o catálogo novo do conector principal.
# Antes de rodar: confirme que não há envio em andamento (ps -eo cmd | grep -E 'isis_enviar_whatsapp|pix_picpay').
set -euo pipefail
B=/root/.openclaw/_backups_seguros/r1-schema-tupla-20261212-1200
ESPERADO=63d1bf7d801d76fe2d60e38526a7cd8fcd6bd86fee28676b8a4412d52240f96d
echo "$ESPERADO  $B/isis-poderes.js" | sha256sum -c -
cp -p /root/isis-mcp-bridge/isis-poderes.js /root/isis-mcp-bridge/isis-poderes.js.pos-r1-schema-$(date +%Y%m%d%H%M)
cp -p "$B/isis-poderes.js" /root/isis-mcp-bridge/isis-poderes.js
node --check /root/isis-mcp-bridge/isis-poderes.js
pm2 restart isis-mcp-bridge --update-env
sleep 4
pm2 jlist | python3 -c "import sys,json;[print(p['name'],p['pm2_env']['status']) for p in json.load(sys.stdin) if p['name']=='isis-mcp-bridge']"
