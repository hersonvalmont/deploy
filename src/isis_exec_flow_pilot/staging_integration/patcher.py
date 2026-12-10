"""Gera, em STAGING, copias dos processadores de producao com o gancho de exclusividade inserido (so ADICOES, ancora unica por arquivo).
Nunca escreve em producao: le o original (somente leitura) e grava a copia num diretorio de staging. Verifica por AST e por diff que o unico
efeito e o gancho. O hash da copia corrigida e o que a atestacao assinada de cada processador deve citar."""
import ast, difflib, hashlib, json, sys
from pathlib import Path

IMPORT = "from isis_exclusivity_gate import allowed as _EXG_ALLOWED"
PATCHES = {
    "isis_ack_rapido.py": ("    for chat in conv:\n", ["        %s" % IMPORT,
        '        if not _EXG_ALLOWED(chat, "ack_rapido")[0]:', '            log(evento="pulou_exclusividade_piloto", chat=chat[:30])', "            continue"], "ack_rapido"),
    "isis_dm_complement.py": ("    for chat in chats:\n        rows = list(c.execute(", ["        %s" % IMPORT,
        '        if not _EXG_ALLOWED(chat, "dm_complement")[0]:', '            log(action="pulou_exclusividade_piloto", chat=chat[:30])', "            continue"], "dm_complement"),
    "isis_delegation.py": ("    # Approved ordinary text must be registered even when called outside the official CLI.\n", ["    %s" % IMPORT,
        '    _exg_ok, _exg_why = _EXG_ALLOWED(phone, "delegation")', "    if not _exg_ok:",
        '        return False, {"bloqueado": "Conversa em piloto com exclusividade: " + _exg_why, "codigo": "EXCLUSIVIDADE_PILOTO", "nada_enviado": True}'], "delegation"),
}

def sha(b):
    return hashlib.sha256(b if isinstance(b, bytes) else b.encode()).hexdigest()

def patch(name, src):
    anchor, lines, _ = PATCHES[name]
    if src.count(anchor) != 1:
        raise ValueError("%s: ancora ausente ou ambigua (%d)" % (name, src.count(anchor)))
    head, tail = anchor.split("\n", 1)[0] + "\n", anchor.split("\n", 1)[1]
    if name == "isis_delegation.py":                         # o gancho entra ANTES da ancora (primeira instrucao do corpo de send_whatsapp)
        return src.replace(anchor, "\n".join(lines) + "\n" + anchor, 1)
    return src.replace(anchor, head + "\n".join(lines) + "\n" + tail, 1)

def verify(name, original, patched):
    ast.parse(patched)
    diff = [l for l in difflib.unified_diff(original.splitlines(), patched.splitlines(), lineterm="", n=0) if not l.startswith(("---", "+++", "@@"))]
    removed = [l for l in diff if l.startswith("-")]
    if removed:
        raise ValueError("%s: o gancho nao pode remover linhas: %r" % (name, removed[:2]))
    added = [l[1:] for l in diff if l.startswith("+")]
    if added != PATCHES[name][1]:
        raise ValueError("%s: adicoes diferentes do gancho esperado" % name)
    if "_EXG_ALLOWED(" not in patched or patched.count("_EXG_ALLOWED(") != 1:
        raise ValueError("%s: gancho ausente ou duplicado" % name)
    return True

def build(src_dir, out_dir):
    """src_dir: copia SOMENTE LEITURA dos originais; out_dir: staging. Devolve manifesto."""
    out = Path(out_dir); out.mkdir(parents=True, exist_ok=True); man = {}
    for name, (_, _, proc) in PATCHES.items():
        o = Path(src_dir, name).read_text(encoding="utf-8"); p = patch(name, o); verify(name, o, p)
        (out / name).write_text(p, encoding="utf-8"); man[proc] = {"file": name, "original_sha256": sha(o), "patched_sha256": sha(p)}
    here = Path(__file__).parent
    for extra in ("isis_exclusivity_gate.py", "gateway_exclusivity_hook.js"):
        (out / extra).write_bytes((here / extra).read_bytes())
    import shutil, sys as _s
    plug = out / "isis-exclusivity-pilot-guard"
    if plug.exists():
        shutil.rmtree(plug)
    shutil.copytree(here / "gateway_plugin", plug, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    _s.path.insert(0, str(here.parent.parent))
    from isis_exec_flow_pilot.executed import tree_sha
    man["gateway_auto_reply"] = {"file": "isis-exclusivity-pilot-guard/", "original_sha256": None, "patched_sha256": tree_sha(plug)[0], "kind": "plugin_tree_sha256"}
    (out / "MANIFEST.json").write_text(json.dumps(man, indent=1, sort_keys=True))
    return man

if __name__ == "__main__":
    print(json.dumps(build(sys.argv[1], sys.argv[2]), indent=1, sort_keys=True))
