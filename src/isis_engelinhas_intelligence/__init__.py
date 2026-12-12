"""Ísis | Inteligência Executiva Engelinhas V1.1.1.

Motor local, determinístico e offline que converte as comunicações do Board da
Engelinhas em memória operacional estruturada (operações, evidências,
componentes financeiros, divergências e lacunas).

Travas de projeto (não removíveis por configuração):
- nenhuma chamada de inferência externa (Claude, Groq, OpenAI, gateway de modelos);
- fonte WhatsApp aberta só em modo leitura (mode=ro + query_only);
- escrita apenas em state/isis_engelinhas_intelligence/;
- nenhum envio, pagamento, baixa ou alteração em ERP/extrato.
"""

__version__ = "1.1.1"
ENGINE = "isis-engelinhas-intelligence"
