#!/usr/bin/env python3
"""Envio diário do fechamento (Valmont aprovou 31/10/2026, mesmo com custo de tokens do agente leve). Só para o Telegram do Valmont."""
import sys
sys.path.insert(0, "/root/.openclaw/workspace/tools")
from isis_gateway_hook import deliver_text
import isis_fechamento_dia as F


def main():
    texto = F.montar()
    ok, _ = deliver_text(texto, key=f"fechamento-{F.datetime.now(F.TZ):%Y%m%d}", timeout=150)
    print("ok" if ok else "não entregue")


if __name__ == "__main__":
    main()
