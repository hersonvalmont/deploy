"""Compatibilidade de aparelho e escolha IPTV/P2P (D06, D07). Base: prints #1520-#1523 da #2798."""
import re

# Referencias do painel por modalidade: NUNCA misturar (PIN/link IPTV nao serve no P2P)
REF_P2P = {"app": "Uniplay P2P (Binstream)", "ref": "IMG_1975.jpeg#1523", "acesso": "usuario_senha"}
REF_IPTV = {
    "pixel": {"app": "Pixel Player", "ref": "IMG_1977.png#1521", "acesso": "mac_no_app"},
    "zuxo": {"app": "Zuxo Player", "ref": "IMG_1977.png#1521", "acesso": "mac_no_app"},
    "utm": {"app": "UTM Player", "ref": "IMG_1978.png#1520", "acesso": "painel"},
    "xciptv": {"app": "XCIPTV", "ref": "IMG_1976.png#1522", "acesso": "usuario_senha"},
}
NAO_CONFIRMADOS = {"roku", "ios", "ipados", "tvos", "fire_tv", "computador", "vidaa", "titan", "macos"}


def _ver(s):
    m = re.match(r"(\d+)(?:\.(\d+))?", str(s or ""))
    return (int(m.group(1)), int(m.group(2) or 0)) if m else (0, 0)


def avaliar(aparelho):
    """aparelho: {sistema, versao, ano, modelo}. Nunca afirma teste feito; nunca gera teste."""
    so = (aparelho.get("sistema") or "").lower().replace(" ", "_")
    if not aparelho.get("modelo"):
        return {"status": "PEDIR_MODELO", "regra": "D06"}
    if so in ("google_tv", "android_tv"):
        return {"status": "APTO", "modalidade": "P2P", **REF_P2P, "alternativa": "IPTV Pixel",
                "regra": "D06"}
    if so == "tizen":
        ok = _ver(aparelho.get("versao")) >= (6, 0) or int(aparelho.get("ano") or 0) >= 2021
        return ({"status": "APTO", "modalidade": "IPTV", **REF_IPTV["pixel"], "regra": "D06"} if ok
                else {"status": "INCOMPATIVEL", "motivo": "Tizen abaixo de 6.0/2021", "regra": "D06"})
    if so == "webos":
        ok = _ver(aparelho.get("versao")) >= (3, 5) or int(aparelho.get("ano") or 0) >= 2017
        return ({"status": "APTO", "modalidade": "IPTV", **REF_IPTV["pixel"], "regra": "D06"} if ok
                else {"status": "INCOMPATIVEL", "motivo": "webOS abaixo de 3.5/2017", "regra": "D06"})
    if so in ("android", "android_celular", "android_tablet"):
        ok = _ver(aparelho.get("versao")) > (7, 1)
        if not ok:
            return {"status": "INCOMPATIVEL", "motivo": "Android ate 7.1", "regra": "D06"}
        if so == "android_tablet":
            return {"status": "VERIFICAR", "motivo": "tablet: confirmar versao e disponibilidade do app",
                    "modalidade": "IPTV", **REF_IPTV["pixel"], "regra": "D06"}
        return {"status": "APTO", "modalidade": "IPTV", **REF_IPTV["pixel"], "regra": "D06"}
    if so in NAO_CONFIRMADOS:
        out = {"status": "NAO_CONFIRMADO", "motivo": "disponibilidade do player nao equivale a compatibilidade da conta",
               "acao": "consultar_antes_de_teste", "regra": "D06"}
        if so in ("ios", "ipados", "tvos", "macos"):
            out["observacao"] = "Zuxo listado na App Store Brasil; compatibilidade da conta nao testada"
        if so == "computador":
            out["observacao"] = "Web Player (IMG_1978.png#1520) a validar no navegador"
        return out
    return {"status": "NAO_CONFIRMADO", "motivo": "sistema desconhecido", "acao": "consultar_antes_de_teste",
            "regra": "D06"}


def validar_foto_mac(foto, app_esperado):
    """foto (ficticia): {app, legivel, origem_mac ('app'|'wifi'|'rede'), mac}."""
    if not foto:
        return {"ok": False, "motivo": "sem_foto", "acao": "pedir_foto_do_app"}
    if foto.get("origem_mac") != "app":
        return {"ok": False, "motivo": "mac_de_rede_ou_wifi", "acao": "pedir_foto_do_mac_dentro_do_app"}
    if not foto.get("legivel"):
        return {"ok": False, "motivo": "foto_ilegivel", "acao": "pedir_nova_foto"}
    if (foto.get("app") or "").lower() != app_esperado.lower():
        return {"ok": False, "motivo": "app_errado", "acao": "pedir_foto_do_app_correto"}
    return {"ok": True}
