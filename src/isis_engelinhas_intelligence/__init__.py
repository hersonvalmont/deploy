"""Ísis | Inteligência Executiva Engelinhas V1.1.2.

Motor local, determinístico e offline que converte as comunicações do Board da
Engelinhas em memória operacional estruturada (operações, evidências,
componentes financeiros, divergências e lacunas).

Travas de projeto (não removíveis por configuração):
- nenhuma chamada de inferência externa (Claude, Groq, OpenAI, gateway de modelos);
- fonte WhatsApp aberta só em modo leitura (mode=ro + query_only);
- escrita apenas em state/isis_engelinhas_intelligence/;
- nenhum envio, pagamento, baixa ou alteração em ERP/extrato.
- nenhum dado específico da empresa no código versionado (grupo, contas, nomes, cidades): vem da
  configuração privada fora do repositório (config.privada()).
"""

__version__ = "1.1.2"
ENGINE = "isis-engelinhas-intelligence"
