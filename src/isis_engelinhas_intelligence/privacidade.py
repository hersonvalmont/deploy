#!/usr/bin/env python3
"""Sentinela de publicação: impede que dados empresariais ou pessoais reais entrem no repositório.

Só biblioteca padrão, sem rede. Nunca imprime o valor encontrado: mostra arquivo, linha, categoria e uma
máscara curta (dois primeiros caracteres e o tamanho), porque a saída pode aparecer em log público de CI.

Camadas:
  1. Padrões genéricos (qualquer máquina, inclusive CI): CPF e CNPJ com dígito verificador válido, linha
     digitável de boleto, JID de WhatsApp com número, telefone brasileiro, e-mail fora de domínios de
     exemplo, agência e conta bancária, chave Pix aleatória, tokens e chaves de acesso, URL com senha e
     arquivos de dados (banco SQLite, planilhas, extratos, PDF, chaves).
  2. Termos privados (só na VPS): nomes, grupos, contas e locais da configuração privada e nomes, CNPJs,
     contas e identificadores do banco do motor. Nada disso é versionado.

Uso:
  python3 privacidade.py --staged                       linhas adicionadas no índice do git (hook pre-commit)
  python3 privacidade.py --intervalo A B                linhas adicionadas entre dois commits (CI)
  python3 privacidade.py --arquivos P [P ...]           arquivos ou pastas inteiros
  ... --termos-privados config_privada.json --banco engelinhas_intel.sqlite3   (VPS)
  ... --revelar                                         mostra o termo (só na VPS; nunca em CI)
Saída 0 sem bloqueio, 1 com bloqueio, 2 erro de uso. Avisos não bloqueiam e pedem revisão humana.

Valores sintéticos usados nos testes do motor ficam em SINTETICOS_PERMITIDOS (valor exato). Um valor só entra
nessa lista depois de conferido na VPS que ele não existe no corpus real.
"""
import argparse
import json
import os
import re
import sqlite3
import subprocess
import sys
import unicodedata

SINTETICOS_PERMITIDOS = frozenset({
    # testes do motor (tests/test_motor.py); conferidos na VPS em 12/12/2026: zero ocorrências no corpus real
    "12345678909",                                               # CPF de teste
    "11222333000181", "11444777000161", "48151377000178", "90517263000165",   # CNPJs de teste
    "481516", "0001",                                            # conta e agência de teste do mascaramento
    "00191111112222233333244444555559316350000010496",           # linhas digitáveis de teste
    "03397070771212134343356565787878415130000065432",
    "03397070771212134343398989101013115130000065432",
    "23790123456000012345612345678901112340000123456",
    "34191090086123456789012345678901299990000222222",
    "34191090086123456789012345678901299990000234567",
})
DOMINIOS_EXEMPLO = ("example.com", "example.org", "example.net")
SUFIXOS_EXEMPLO = (".example", ".test", ".invalid", ".localhost", ".local")
EMAILS_PERMITIDOS = frozenset({"noreply@anthropic.com"})
DOMINIOS_JID = ("g.us", "s.whatsapp.net", "c.us", "lid", "broadcast")
EXT_DADOS = (".sqlite", ".sqlite3", ".db", ".db3", ".xlsx", ".xls", ".csv", ".ods", ".ofx", ".ret", ".rem", ".pdf",
             ".pem", ".key", ".p12", ".pfx", ".jks", ".env")
NOMES_DADOS = re.compile(r"(^|/)(config_privada[^/]*\.json|\.env(\.[^/]*)?|id_rsa[^/]*|id_ed25519[^/]*|credentials[^/]*\.json)$", re.I)

# palavras de nome empresarial que não identificam ninguém sozinhas (frase só com elas não bloqueia)
GENERICOS = frozenset("""transportes comercio comercial servicos engenharia solucoes logistica construcoes construcao materiais
material industria locacoes locacao associados contabeis contadores administracao gestao financeira tecnologia seguros
participacoes empreendimentos distribuidora distribuicao apoio administrativo administrativa central ltda eireli epp
cia sociedade empresa grupo holding nacional geral gerais brasil brasileira representacoes consultoria assessoria
conta contas corrente pagar receber chave pix unidade valor total""".split())
# instituições públicas ou financeiras: nome delas no código é genérico; com nome próprio junto vira aviso para revisão
INSTITUICOES = frozenset("""banco bco caixa sicredi sicoob bradesco itau santander nubank picpay inter cooperativa prefeitura
municipal municipio governo receita federal estadual secretaria ministerio tribunal cartorio detran inss fgts""".split())

_SEP = r"(?<![\w./-])"
_FIM = r"(?![\w./-])"
PADROES = [
    ("cpf", re.compile(_SEP + r"(\d{3}\.\d{3}\.\d{3}-\d{2}|\d{11})" + _FIM)),
    ("cnpj", re.compile(_SEP + r"(\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}|\d{14})" + _FIM)),
    ("boleto", re.compile(r"(\d{5}\.\d{5}\s+\d{5}\.\d{6}\s+\d{5}\.\d{6}\s+\d\s+\d{14}|(?<!\d)\d{47,48}(?!\d)"
                          r"|(?<!\d)\d{11}-?\d(?:\s+\d{11}-?\d){3}(?!\d))")),
    ("jid_whatsapp", re.compile(r"(?<![\w.])(\d{6,}(?:-\d{6,})?@(?:s\.whatsapp\.net|g\.us|c\.us|lid))\b")),
    ("telefone", re.compile(r"(?<![\w.,/-])((?:\+?55[\s.-]?)?\(?[1-9]{2}\)?[\s.-]?9\d{4}[\s.-]?\d{4})(?![\w.,/-])")),
    ("email", re.compile(r"(?<![\w.+-])([A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,})\b")),
    ("agencia_bancaria", re.compile(r"\bag(?:[eê]ncia|\.)\s*(?:n[ºo°.]*\s*)?:?\s*(\d{3,5}(?:-[\dxX])?)\b", re.I)),
    ("conta_bancaria", re.compile(r"\b(?:conta|c/c|cc)\s*(?:corrente|origem|destino|poupan[cç]a)?\s*(?:n[ºo°.]*\s*)?:?\s*"
                                  r"(\d{3,12}-[\dxX])\b", re.I)),
    ("chave_pix_aleatoria", re.compile(r"pix[^\n]{0,30}?\b([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\b", re.I)),
    ("segredo", re.compile(r"(gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{40,}|AKIA[0-9A-Z]{16}|sk-ant-[A-Za-z0-9_-]{20,}"
                           r"|\bsk-[A-Za-z0-9]{32,}|xox[baprs]-[A-Za-z0-9-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY-----"
                           r"|AIza[0-9A-Za-z_-]{35}|eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,})")),
    ("url_com_senha", re.compile(r"(https?://[^\s/:@]+:[^\s/@]{3,}@[^\s/]+)")),
]


def _dv_ok(nums, pesos):
    s = sum(int(n) * p for n, p in zip(nums, pesos))
    r = s % 11
    return 0 if r < 2 else 11 - r


def cpf_valido(d):
    if len(d) != 11 or len(set(d)) == 1:
        return False
    return _dv_ok(d[:9], range(10, 1, -1)) == int(d[9]) and _dv_ok(d[:10], range(11, 1, -1)) == int(d[10])


def cnpj_valido(d):
    if len(d) != 14 or len(set(d)) == 1:
        return False
    p1 = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    return _dv_ok(d[:12], p1) == int(d[12]) and _dv_ok(d[:13], [6] + p1) == int(d[13])


def mascara(v):
    v = str(v)
    return f"{v[:2]}***({len(v)})"


def norm(s):
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).lower()
    return " ".join(re.sub(r"[^a-z0-9@.]+", " ", s).split())


def _so_digitos(v):
    return re.sub(r"\D", "", v)


def _email_permitido(e):
    e = e.lower()
    dom = e.split("@", 1)[1]
    return (e in EMAILS_PERMITIDOS or e in SINTETICOS_PERMITIDOS or dom in DOMINIOS_EXEMPLO
            or dom.endswith(SUFIXOS_EXEMPLO) or dom in DOMINIOS_JID or dom.endswith("users.noreply.github.com"))


def achados_genericos(linha):
    """[(categoria, valor)] na linha, já descontados os sintéticos permitidos e os falsos positivos de DV."""
    out = []
    for cat, rx in PADROES:
        for m in rx.finditer(linha):
            v = m.group(1)
            d = _so_digitos(v)
            if cat == "cpf" and not cpf_valido(d):
                continue
            if cat == "cnpj" and not cnpj_valido(d):
                continue
            if cat == "email" and _email_permitido(v):
                continue
            if cat == "telefone" and (cpf_valido(d) or len(set(d[-8:])) == 1):
                continue  # 11 dígitos com DV de CPF já saem como cpf; sequência repetida não é telefone
            chave = v.lower() if cat == "email" else (d if cat not in ("segredo", "url_com_senha", "chave_pix_aleatoria") else v)
            if chave in SINTETICOS_PERMITIDOS:
                continue
            out.append((cat, v))
    return out


class TermosPrivados:
    """Termos que só existem na VPS. Frases (2+ palavras de 3+ letras) e números (6+ dígitos) bloqueiam; palavra
    isolada vinda do banco e frase com nome de instituição pública ou financeira só avisam (revisão humana).
    `publicos_permitidos` da configuração privada lista termos já públicos (por exemplo, o nome do titular que está
    no próprio nome do repositório); eles não bloqueiam nem avisam."""

    def __init__(self, config_json=None, banco=None):
        self.frases, self.palavras, self.numeros, self.avisos_palavra, self.avisos_frase = {}, {}, {}, {}, {}
        self.publicos = set()
        if config_json:
            with open(config_json, encoding="utf-8") as fh:
                cfg = json.load(fh)
            self.publicos = {norm(x) for x in cfg.get("publicos_permitidos", []) if isinstance(x, str)}
            for origem, s in self._strings({k: v for k, v in cfg.items() if k != "publicos_permitidos"}):
                self._add(s, "config:" + origem, forte=True)
        if banco:
            c = sqlite3.connect(f"file:{banco}?mode=ro", uri=True)
            c.execute("pragma query_only=1")
            for (n,) in c.execute("SELECT canonical_name FROM entity"):
                self._add(n, "banco:entidade", forte=False)
            for (n,) in c.execute("SELECT alias_norm FROM alias"):
                self._add(n, "banco:alias", forte=False)
            for (cnpj,) in c.execute("SELECT cnpj FROM entity WHERE cnpj IS NOT NULL"):
                self._add(cnpj, "banco:cnpj", forte=True, so_numero=True)
            for f, v in c.execute("SELECT DISTINCT field, value_norm FROM claim WHERE field IN ('parte','cnpj','conta','identificador')"):
                if f == "parte":
                    self._add(v, "banco:parte", forte=False)
                else:  # conta, CNPJ e identificador: só o número identifica (o texto em volta é genérico)
                    self._add(v, "banco:" + f, forte=True, so_numero=True)
            c.close()

    @staticmethod
    def _strings(x, origem=""):
        if isinstance(x, dict):
            for k, v in x.items():
                if str(k).startswith("_"):
                    continue
                yield from TermosPrivados._strings(v, k if not origem else origem)
        elif isinstance(x, list):
            for v in x:
                yield from TermosPrivados._strings(v, origem)
        elif isinstance(x, str):
            yield origem or "valor", x

    def _add(self, s, origem, forte, so_numero=False):
        if not s:
            return
        for d in re.findall(r"\d[\d./ -]*\d", s):
            d = _so_digitos(d)
            if len(d) >= 6 and d not in SINTETICOS_PERMITIDOS:
                self.numeros.setdefault(d, origem)
        if so_numero:
            return
        n = norm(s)
        if "@" in n:  # JID ou e-mail da configuração: o texto inteiro também conta
            self.palavras.setdefault(n, origem)
        toks = [t for t in re.sub(r"[@.]", " ", n).split() if len(t) >= 3 and not t.isdigit()]
        if not toks or n in self.publicos:
            return
        frase = " ".join(toks)
        if len(toks) >= 2 and len(frase) >= 8:
            if all(t in GENERICOS or t in INSTITUICOES for t in toks):
                return
            if not forte and any(t in INSTITUICOES for t in toks):
                self.avisos_frase.setdefault(frase, origem)
            else:
                self.frases.setdefault(frase, origem)
        elif len(toks) == 1 and len(toks[0]) >= 4 and toks[0] not in GENERICOS and toks[0] not in self.publicos:
            (self.palavras if forte else self.avisos_palavra).setdefault(toks[0], origem)
        if forte and len(toks) >= 2:
            for t in toks:  # nome de participante ou local com várias palavras: cada palavra rara também avisa
                if len(t) >= 5 and t not in GENERICOS and t not in INSTITUICOES and t not in self.publicos:
                    self.avisos_palavra.setdefault(t, origem)

    def achados(self, linha):
        n = norm(linha)
        toks_linha = [t for t in re.sub(r"[@.]", " ", n).split() if len(t) >= 3 and not t.isdigit()]
        alvo = " " + " ".join(toks_linha) + " "
        toks = set(toks_linha) | set(n.split())
        out = []
        for f, o in self.frases.items():
            if " " + f + " " in alvo:
                out.append(("bloqueio", "termo_privado_" + o.split(":")[0], f))
        for f, o in self.avisos_frase.items():
            if " " + f + " " in alvo:
                out.append(("aviso", "instituicao_com_nome_do_corpus", f))
        for p, o in self.palavras.items():
            if p in toks:
                out.append(("bloqueio", "termo_privado_" + o.split(":")[0], p))
        for p, o in self.avisos_palavra.items():
            if p in toks and p not in self.palavras:
                out.append(("aviso", "palavra_do_corpus", p))
        for run in re.findall(r"\d[\d./ -]{4,}\d", linha):
            d = _so_digitos(run)
            for num in self.numeros:
                if num in d:
                    out.append(("bloqueio", "numero_do_corpus", num))
        return out


def _git(*args):
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True, encoding="utf-8", errors="replace").stdout


def linhas_adicionadas(diff_texto):
    """Lê um diff unificado (-U0) e devolve [(arquivo, número da linha, texto)] só das linhas adicionadas."""
    out, arq, ln = [], None, 0
    for raw in diff_texto.splitlines():
        if raw.startswith("+++ "):
            arq = raw[6:] if raw.startswith("+++ b/") else None
            continue
        m = re.match(r"@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@", raw)
        if m:
            ln = int(m.group(1))
            continue
        if arq and raw.startswith("+"):
            out.append((arq, ln, raw[1:]))
            ln += 1
    return out


def arquivos_de_dados(nomes):
    return [n for n in nomes if n.lower().endswith(EXT_DADOS) or NOMES_DADOS.search(n)]


def _fonte_git(staged, intervalo):
    if staged:
        diff = _git("diff", "--cached", "-U0", "--no-color", "--no-ext-diff", "--diff-filter=ACMR")
        nomes = _git("diff", "--cached", "--name-only", "--diff-filter=ACR").split()
    else:
        a, b = intervalo
        if not a or set(a) == {"0"}:
            try:
                a = _git("rev-parse", "--verify", "-q", b + "~1").strip()
            except subprocess.CalledProcessError:
                a = _git("hash-object", "-t", "tree", "/dev/null").strip()
        diff = _git("diff", "-U0", "--no-color", "--no-ext-diff", "--diff-filter=ACMR", a, b)
        nomes = _git("diff", "--name-only", "--diff-filter=ACR", a, b).split()
    return linhas_adicionadas(diff), nomes


def _fonte_arquivos(caminhos):
    linhas, nomes = [], []
    for raiz in caminhos:
        paths = [raiz] if os.path.isfile(raiz) else [os.path.join(d, f) for d, ds, fs in os.walk(raiz)
                                                      for f in fs if not ({".git", "__pycache__"} & set(d.split(os.sep)))]
        for p in sorted(paths):
            nomes.append(p)
            try:
                with open(p, "rb") as fh:
                    blob = fh.read()
            except OSError:
                continue
            if b"\0" in blob[:8192]:
                continue
            for i, t in enumerate(blob.decode("utf-8", "replace").splitlines(), 1):
                linhas.append((p, i, t))
    return linhas, nomes


def verificar(linhas, nomes, termos=None, revelar=False):
    """Devolve (bloqueios, avisos, texto do relatório). O relatório nunca traz o valor, salvo revelar=True."""
    bloq, avis, rel = 0, 0, []
    for n in arquivos_de_dados(nomes):
        bloq += 1
        rel.append(f"BLOQUEIO {n}: arquivo_de_dados (tipo que costuma conter dado real; não versionar)")
    for arq, ln, t in linhas:
        for cat, v in achados_genericos(t):
            bloq += 1
            rel.append(f"BLOQUEIO {arq}:{ln}: {cat} {v if revelar else mascara(v)}")
        if termos:
            for nivel, cat, v in termos.achados(t):
                shown = v if revelar else mascara(v)
                if nivel == "bloqueio":
                    bloq += 1
                    rel.append(f"BLOQUEIO {arq}:{ln}: {cat} {shown}")
                else:
                    avis += 1
                    rel.append(f"aviso {arq}:{ln}: {cat} {shown}")
    return bloq, avis, "\n".join(rel)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Sentinela de publicação (não imprime valores encontrados)")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--staged", action="store_true")
    g.add_argument("--intervalo", nargs=2, metavar=("A", "B"))
    g.add_argument("--arquivos", nargs="+")
    ap.add_argument("--termos-privados", dest="termos_privados")
    ap.add_argument("--banco")
    ap.add_argument("--revelar", action="store_true", help="mostra o termo (somente na VPS)")
    a = ap.parse_args(argv)
    if a.revelar and os.environ.get("CI"):
        print("--revelar é proibido em CI (log público)", file=sys.stderr)
        return 2
    linhas, nomes = _fonte_git(a.staged, a.intervalo) if (a.staged or a.intervalo) else _fonte_arquivos(a.arquivos)
    termos = TermosPrivados(a.termos_privados, a.banco) if (a.termos_privados or a.banco) else None
    bloq, avis, rel = verificar(linhas, nomes, termos, a.revelar)
    if rel:
        print(rel)
    print(f"sentinela: {len(linhas)} linha(s) verificada(s), {bloq} bloqueio(s), {avis} aviso(s)"
          + (f", termos privados: {len(termos.frases)} frases, {len(termos.palavras)} palavras, {len(termos.numeros)} números"
             if termos else ""))
    if bloq:
        print("Remova o dado real ou troque por equivalente sintético. Valor sintético novo: conferir na VPS e"
              " incluir em SINTETICOS_PERMITIDOS.", file=sys.stderr)
    return 1 if bloq else 0


if __name__ == "__main__":
    sys.exit(main())
