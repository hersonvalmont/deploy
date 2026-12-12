#!/usr/bin/python3
"""AE-V1 rodada 3 (higiene dos revisores): compara /tmp, /var/tmp e /dev/shm com a linha de base e aponta o que surgiu depois.
Só lista caminho (com sequências longas de dígitos mascaradas), modo, dono e tamanho. NUNCA lê conteúdo e NUNCA apaga nada:
remoção de qualquer arquivo exige autorização específica do titular.
Novo = ausente da base E criado ou alterado (mtime/ctime) depois da data da base. Sinaliza arquivo regular novo, não vazio,
legível pelo grupo ou por outros (modo & 044), e arquivo novo de qualquer modo dentro de /dev/shm (memória compartilhada não é
lugar de saída de revisor).
Uso: ae_higiene_tmp.py BASE.txt [--gerar-base]   (formato da base: "caminho modo dono tamanho" por linha)
Saída: JSON; código 1 quando há algo sinalizado."""
import json
import os
import re
import stat
import sys
from pathlib import Path

RAIZES = ("/tmp", "/var/tmp", "/dev/shm")
PROF = 3


def mascarar(s):
    return re.sub(r"\d{10,}", lambda m: m.group(0)[:4] + "X" * (len(m.group(0)) - 4), s)


def listar():
    out = {}
    for raiz in RAIZES:
        r0 = Path(raiz)
        if not r0.exists():
            continue
        dev = r0.stat().st_dev
        pilha = [(r0, 0)]
        while pilha:
            p, n = pilha.pop()
            try:
                st = p.lstat()
            except OSError:
                continue
            if st.st_dev != dev:
                continue
            try:
                import pwd
                dono = pwd.getpwuid(st.st_uid).pw_name
            except KeyError:
                dono = str(st.st_uid)
            out[str(p)] = {"modo": format(stat.S_IMODE(st.st_mode), "o"), "dono": dono, "tamanho": st.st_size, "regular": stat.S_ISREG(st.st_mode),
                           "tempo": max(st.st_mtime, st.st_ctime)}
            if stat.S_ISDIR(st.st_mode) and not stat.S_ISLNK(st.st_mode) and n < PROF:
                try:
                    pilha.extend((c, n + 1) for c in p.iterdir())
                except OSError:
                    pass
    return out


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    base = Path(sys.argv[1])
    atual = listar()
    if "--gerar-base" in sys.argv:
        if base.exists():
            sys.exit("a base já existe; escolha outro caminho")
        fd = os.open(base, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            for p, v in sorted(atual.items()):
                f.write(f"{p} {v['modo']} {v['dono']} {v['tamanho']}\n")
        print(json.dumps({"ok": True, "base": str(base), "entradas": len(atual)}))
        return 0
    conhecidos = {ln.split(" ", 1)[0] for ln in base.read_text(errors="ignore").splitlines() if ln.strip()}
    limite = base.stat().st_mtime   # só conta o que foi criado ou alterado depois da linha de base (a base pode ter outra profundidade)
    novos = {p: v for p, v in atual.items() if p not in conhecidos and v["tempo"] >= limite}
    sinal = []
    for p, v in sorted(novos.items()):
        legivel = int(v["modo"], 8) & 0o044
        if (v["regular"] and v["tamanho"] > 0 and legivel) or (p.startswith("/dev/shm/") and v["regular"]):
            sinal.append({"caminho": mascarar(p), **{k: v[k] for k in ("modo", "dono", "tamanho")}})
    r = {"ok": not sinal, "novos": len(novos), "sinalizados": sinal,
         "novos_amostra": [{"caminho": mascarar(p), **{k: v[k] for k in ("modo", "dono", "tamanho")}} for p, v in sorted(novos.items())[:40]],
         "observacao": "nada foi lido nem apagado; remoção só com autorização específica do titular"}
    print(json.dumps(r, ensure_ascii=False, indent=1))
    return 0 if not sinal else 1


if __name__ == "__main__":
    sys.exit(main())
