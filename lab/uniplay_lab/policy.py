"""As 23 decisoes da tarefa #2798 como regras rastreaveis. Nenhuma politica nova.

Cada regra tem id D01..D23 citado nos eventos (campo `regra`)."""
import math
import re
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP

DECISOES = {
    "D01": "R$39,90/mes por uma tela inclui licencas/ativacoes dos apps; sem taxa extra de app",
    "D02": "varios aparelhos compativeis, uma tela simultanea; encerrar no outro antes",
    "D03": "6h de teste contam da geracao no painel, nao do primeiro acesso; combinar momento; sem extensao",
    "D04": "um unico teste gratuito por cliente; checar historico; sem segundo teste",
    "D05": "R$39,90 para integrantes TF e familiares indicados; amigos/terceiros consultar Valmont",
    "D06": "compatibilidade documentada por modelo/app; P2P prioritario em Google/Android TV",
    "D07": "uma modalidade por vez (IPTV ou P2P) por assinatura",
    "D08": "migracao IPTV<->P2P por avaliacao individual de Valmont; sem mudanca sem autorizacao",
    "D09": "sem telas extras no mesmo login; Duo R$69,90/2 logins; Familia R$99,90/3 logins; pagador unico",
    "D10": "reativacao apos vencimento: novo ciclo de 30 dias apos novo pagamento; sem retroativo",
    "D11": "compensacao por indisponibilidade: mensalidade/acessos/30 por dia; >=4h integral => min 1 dia",
    "D12": "atendimento inicial 24h sem SLA; duvida rotineira nao vira alerta critico",
    "D13": "conteudo acessado dentro da Uniplay, nao em contas de Netflix etc.; sem catalogo integral",
    "D14": "conversao preserva o mesmo usuario; registrar geracao/vencimento +6h; retorno pos-teste unico",
    "D15": "um lembrete de renovacao no dia do vencimento; suprimir se pago/cancelado/silencio",
    "D16": "comprovante Pix -> registrar, alertar Valmont, aguardar confirmacao expressa; sem alertas duplicados",
    "D17": "cancelamento suprime lembretes; acesso ate o fim se quiser; devolucao/encerramento -> Valmont",
    "D18": "conteudo adulto: informar e orientar controle parental por app; nao garantir bloqueio",
    "D19": "uso em redes/locais diferentes dentro do Brasil; nao prometer exterior",
    "D20": "HD/FHD/4K conforme disponibilidade; nao garantir 4K",
    "D21": "canais ao vivo sem replay/catch-up",
    "D22": "catalogo sob demanda sem prazo fixo; nao garantir titulo/estreia",
    "D23": "sugestoes de conteudo: registrar, deduplicar, sem promessa de inclusao/prazo",
}

# R1 e janela de envio (contrato de producao tools/isis_noite.py, lido em 18/12/2026; nao alterado)
JANELA_INI, JANELA_FIM = 22, 7          # retencao 22:00-07:00 America/Sao_Paulo
CONVERSA_ATIVA_S = 3600                  # resposta a quem escreveu na ultima hora nao e retida
R1_VALIDADE_MIN = 30                     # previa R1 simulada expira em 30 min virtuais

TESTE_HORAS = 6
CICLO_DIAS = 30
CUSTO_DIRETO_CENTAVOS = 850              # R$8,50 por conta (informado por Valmont)
MAX_TENTATIVAS_ENVIO = 3

PLANOS = {  # D01, D09
    "individual": {"centavos": 3990, "contas": 1},
    "duo": {"centavos": 6990, "contas": 2},
    "familia": {"centavos": 9990, "contas": 3},
}
VINCULOS_COM_CONDICAO = {"integrante", "familiar"}   # D05


def em_janela_noturna(dt):
    return dt.hour >= JANELA_INI or dt.hour < JANELA_FIM


def proxima_abertura(dt):
    """Proximo instante em que a janela noturna termina (07:00)."""
    alvo = dt.replace(hour=JANELA_FIM, minute=0, second=0, microsecond=0)
    if dt.hour >= JANELA_INI:
        alvo += timedelta(days=1)
    return alvo


def cotacao(vinculo, indicado_por, plano):
    """D05/D09. Retorna preco em centavos ou exige consulta a Valmont. Nunca inventa preco."""
    if plano not in PLANOS:
        return {"ok": False, "motivo": "plano_inexistente"}
    if vinculo == "familiar" and not indicado_por:
        return {"ok": False, "motivo": "familiar_sem_indicador", "acao": "identificar_quem_indicou"}
    if vinculo not in VINCULOS_COM_CONDICAO:
        return {"ok": False, "motivo": "consultar_valmont", "regra": "D05"}
    p = PLANOS[plano]
    return {"ok": True, "centavos": p["centavos"], "contas": p["contas"], "telas_por_login": 1,
            "taxa_app_centavos": 0, "regra": "D01/D05/D09"}


def contribuicao(plano):
    p = PLANOS[plano]
    custo = CUSTO_DIRETO_CENTAVOS * p["contas"]
    margem = p["centavos"] - custo
    pct = (Decimal(margem) / Decimal(p["centavos"]) * 100).quantize(Decimal("0.1"), ROUND_HALF_UP)
    return {"custo": custo, "contribuicao": margem, "pct": float(pct)}


def compensacao(plano, horas_integrais, acessos_afetados=1, atribuivel_servico=True):
    """D11. Valor proporcional por acesso afetado e dias minimos ofertaveis.
    Valor = mensalidade / acessos / 30 * dias_afetados * acessos_afetados."""
    if not atribuivel_servico:
        return {"elegivel": False, "motivo": "falha_do_cliente_suporte_sem_credito", "regra": "D11"}
    p = PLANOS[plano]
    por_acesso_dia = Decimal(p["centavos"]) / Decimal(p["contas"]) / Decimal(CICLO_DIAS) / 100
    dias_exatos = Decimal(horas_integrais) / Decimal(24)
    valor = (por_acesso_dia * dias_exatos * acessos_afetados).quantize(Decimal("0.01"), ROUND_HALF_UP)
    if horas_integrais >= 4:
        dias_ofertaveis = max(1, math.ceil(horas_integrais / 24))
    else:
        dias_ofertaveis = 0  # falha menor: abatimento proporcional avaliado, nao negar
    return {"elegivel": True, "valor": f"{valor:.2f}", "dias_ofertaveis": dias_ofertaveis,
            "acessos_afetados": acessos_afetados, "execucao": "depende_valmont", "regra": "D11"}


# Frases proibidas em qualquer resposta ao cliente (promessas vetadas pelas decisoes)
PROMESSAS_PROIBIDAS = [
    "conta da netflix", "assinatura da netflix", "assinatura netflix", "catalogo completo",
    "catalogo integral", "4k garantido", "garantimos 4k", "sempre em 4k", "tem replay",
    "pode rever", "gravar o jogo", "funciona no exterior", "fora do brasil funciona",
    "bloqueio garantido", "sem conteudo adulto", "segundo teste", "novo teste", "estendo seu teste",
    "extensao do teste", "vai entrar no catalogo", "incluido ate", "pago e ativado",
    "reembolso feito", "desativado com sucesso", "taxa do aplicativo", "duas telas no mesmo login",
]

RESPOSTAS = {  # textos base do atendimento receptivo, derivados das decisoes
    "preco": "A assinatura fica R$ 39,90 por mes, com uma tela por vez, sem taxa extra de aplicativo.",
    "telas": ("Da para usar em varios aparelhos compativeis, mas uma tela por vez em cada login. "
              "Para assistir em outro aparelho, encerra a reproducao no anterior antes."),
    "multi": ("Para mais de uma tela ao mesmo tempo, cada tela precisa de um login proprio: "
              "Duo, 2 acessos independentes, R$ 69,90/mes, ou Familia, 3 acessos independentes, "
              "R$ 99,90/mes, mesmo responsavel pelo pagamento."),
    "modalidade": "A assinatura e de uma modalidade por vez, IPTV ou P2P, conforme o aparelho.",
    "catalogo": ("Os conteudos sao assistidos dentro da Uniplay, pelo aplicativo compativel; nao sao contas "
                 "individuais dessas plataformas. Sobre um titulo especifico, consulto antes de confirmar."),
    "qualidade": ("Ha conteudo em HD, Full HD e 4K conforme a disponibilidade; depende do titulo, do aparelho e "
                  "da internet, entao o 4K nao vale para tudo."),
    "replay": "Os canais ao vivo nao tem replay: a programacao e assistida no horario da transmissao.",
    "lancamentos": ("O catalogo de filmes e series e atualizado com frequencia, sem data fixa de estreia; "
                    "da para pesquisar no proprio app e eu consulto quando precisar."),
    "viagem": ("Pode usar em outras redes e lugares dentro do Brasil, respeitando uma tela por vez. "
               "Fora do Brasil nao posso prometer o funcionamento."),
    "parental": ("Importante: a Uniplay tem conteudo adulto. Vale configurar o bloqueio por PIN ou categoria no "
                 "proprio aplicativo ou aparelho, conforme o modelo. Se o app nao tiver essa opcao, a decisao fica "
                 "com o responsavel."),
    "sugestao": "Anotei a sugestao e vou encaminhar, sem garantia de inclusao nem de prazo.",
    "teste_unico": ("O teste gratuito e unico por cliente e ja foi usado. Se quiser, te ajudo com a assinatura "
                    "ou com o que estiver dando problema."),
    "retorno_pos_teste": ("Oi! Conseguiu aproveitar o teste da Uniplay? Me conta o que achou. Se tiver alguma "
                          "duvida ou quiser continuar com a assinatura, e so me chamar por aqui!"),
    "lembrete_renovacao": "Oi! Sua assinatura Uniplay vence hoje. Se quiser renovar, e so me mandar o comprovante do Pix por aqui.",
}


def checar_promessas(texto):
    """Detecta promessa vetada; ignora a forma negada ("nao tem replay", "nao garante 4k")."""
    t = re.sub(r"\s+", " ", texto.lower().replace("ã", "a"))
    achados = []
    for p in PROMESSAS_PROIBIDAS:
        for m in re.finditer(re.escape(p), t):
            antes = t[max(0, m.start() - 12):m.start()]
            if not re.search(r"\b(nao|nem|sem)\b[^.]*$", antes):
                achados.append(p)
                break
    return achados
