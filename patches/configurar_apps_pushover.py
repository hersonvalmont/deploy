#!/usr/bin/env python3
"""Registra os 3 apps Pushover do Attention Center em config.json["apps"] (critico, preciso, info). NÃO envia notificação, NÃO muda o modo.
Nunca toca app_token, user_key, cobranca_fixas nem qualquer outra chave. Tokens só por arquivo 0600 ou variáveis de ambiente (nunca por argumento, nunca impressos).
Uso:  configurar_apps_pushover.py                (simulação: valida formato e mostra o que mudaria)
      configurar_apps_pushover.py --validar      (também confirma cada token no Pushover com users/validate.json: não envia mensagem)
      configurar_apps_pushover.py --aplicar      (backup + grava, atômico, mantém permissões)
      configurar_apps_pushover.py --reverter     (restaura o backup)
Entrada: ISIS_PUSHOVER_APPS_ARQUIVO=<json 0600 {"critico":...,"preciso":...,"info":...}> ou ISIS_PUSHOVER_APP_CRITICO / _PRECISO / _INFO."""
import json, os, re, shutil, stat, sys, urllib.parse, urllib.request
from pathlib import Path

WS = Path(os.environ.get("ISIS_WS", "/root/.openclaw/workspace")); CFG = Path(os.environ.get("ISIS_ALERTA_CONFIG", WS / "state/isis_alerta/config.json")); BAK = Path(str(CFG) + ".bak-atencao-apps")
NIVEIS = ("critico", "preciso", "info")


def ler_entrada(env=None):
    env = os.environ if env is None else env; arq = env.get("ISIS_PUSHOVER_APPS_ARQUIVO"); t = {}
    if arq:
        p = Path(arq); modo = stat.S_IMODE(p.stat().st_mode)
        if modo & 0o077: raise SystemExit(f"recusado: {p} precisa ter permissão 600 (tem {oct(modo)})")
        t = json.loads(p.read_text())
    for n in NIVEIS:
        v = env.get(f"ISIS_PUSHOVER_APP_{n.upper()}")
        if v: t[n] = v.strip()
    return {n: str(t.get(n, "")).strip() for n in NIVEIS}


def checar(tokens, cfg):
    erros = []
    for n in NIVEIS:
        if not re.fullmatch(r"[A-Za-z0-9]{30}", tokens.get(n, "")): erros.append(f"{n}: token ausente ou fora do formato (30 caracteres alfanuméricos)")
    vals = [tokens[n] for n in NIVEIS if tokens.get(n)]
    if len(set(vals)) != len(vals): erros.append("tokens repetidos entre os apps")
    if cfg.get("app_token") in vals: erros.append("um dos tokens é igual ao app_token geral: o app geral deve continuar separado")
    if not cfg.get("user_key"): erros.append("config sem user_key")
    return erros


def validar_no_pushover(tokens, user, post=None):
    """users/validate.json confirma token+usuário SEM enviar mensagem."""
    def _post(d):
        with urllib.request.urlopen(urllib.request.Request("https://api.pushover.net/1/users/validate.json", urllib.parse.urlencode(d).encode()), timeout=15) as r: return json.loads(r.read())
    post = post or _post; res = {}
    for n in NIVEIS:
        try: r = post({"token": tokens[n], "user": user}); res[n] = bool(r.get("status") == 1 and r.get("devices"))
        except Exception as e: res[n] = False
    return res


def aplicar(tokens, cfg_path=CFG, bak=BAK):
    cfg = json.loads(cfg_path.read_text()); antes = {k: v for k, v in cfg.items() if k != "apps"}
    if not bak.exists(): shutil.copy2(cfg_path, bak)
    cfg["apps"] = {**(cfg.get("apps") or {}), **{n: tokens[n] for n in NIVEIS}}
    assert {k: v for k, v in cfg.items() if k != "apps"} == antes
    tmp = cfg_path.with_suffix(".tmp"); fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, stat.S_IMODE(cfg_path.stat().st_mode))
    with os.fdopen(fd, "w") as f: json.dump(cfg, f, ensure_ascii=False, indent=2); f.flush(); os.fsync(f.fileno())
    os.replace(tmp, cfg_path)


def main(a):
    if "--reverter" in a:
        shutil.copy2(BAK, CFG); print("revertido"); return 0
    cfg = json.loads(CFG.read_text()); tokens = ler_entrada(); erros = checar(tokens, cfg)
    if erros: print("\n".join(erros)); return 2
    if "--validar" in a or "--aplicar" in a:
        v = validar_no_pushover(tokens, cfg["user_key"]); print("validação no Pushover:", {k: ("ok" if x else "FALHOU") for k, x in v.items()})
        if not all(v.values()): print("nada foi gravado"); return 3
    if "--aplicar" in a: aplicar(tokens); print("apps registrados:", ", ".join(NIVEIS), "| modo e app_token inalterados")
    else: print("simulação ok: formato válido; chaves que mudariam: apps." + ", apps.".join(NIVEIS))
    return 0


if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
