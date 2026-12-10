"""Protecao dos arquivos de confianca (chaves publicas, escopo, atestacoes): quem pode escrever neles decide quem e confiavel.
Regras (qualquer falha = nao confiavel): arquivo regular, nao link simbolico, dono root ou o usuario que roda o piloto, sem escrita por grupo/outros,
todos os diretorios ate a raiz com a mesma regra (exceto sticky, como /tmp, onde ninguem remove entrada alheia), e, se houver fixacao, sha256 igual ao registrado fora do agente."""
import hashlib, os, stat
from pathlib import Path

def _bad_mode(st, dir_=False):
    """Diretorio com sticky bit (ex.: /tmp) nao permite a outros remover nem renomear entradas alheias: aceito; arquivo gravavel nunca."""
    if dir_ and (st.st_mode & stat.S_ISVTX):
        return False
    return bool(st.st_mode & 0o022)

def check_trusted_file(path, pin_sha256=None, uids=None):
    uids = set(uids if uids is not None else (0, os.geteuid()))
    why = []
    p = Path(path)
    try:
        st = os.lstat(p)
    except OSError:
        return ["ausente"]
    if stat.S_ISLNK(st.st_mode):
        why.append("link_simbolico")
    if not stat.S_ISREG(os.stat(p).st_mode):
        why.append("nao_e_arquivo")
    if st.st_uid not in uids:
        why.append("dono_nao_confiavel")
    if _bad_mode(st):
        why.append("gravavel_por_grupo_ou_outros")
    cur = p.resolve().parent
    while True:
        try:
            ds = os.stat(cur)
        except OSError:
            why.append("diretorio_ilegivel"); break
        if ds.st_uid not in uids:
            why.append("diretorio_de_dono_nao_confiavel:" + str(cur)); break
        if _bad_mode(ds, True):
            why.append("diretorio_gravavel_por_outros:" + str(cur)); break
        if cur == cur.parent:
            break
        cur = cur.parent
    if pin_sha256 is not None:
        try:
            if hashlib.sha256(p.read_bytes()).hexdigest() != pin_sha256:
                why.append("fixacao_sha256_divergente")
        except OSError:
            why.append("ilegivel")
    return why
