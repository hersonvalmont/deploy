"""Hash do que o servico REALMENTE executa (nao do caminho que alguem declarou): PID do servico (systemd), script na linha de comando do processo
(resolvido contra o cwd do processo), script do ExecStart da unidade; os tres precisam apontar para o MESMO arquivo, que precisa ser o configurado.
Arquivo modificado depois do inicio do processo = o disco nao e o que esta rodando = nao confiavel. Gateway: arvore do plugin (hash de todos os
arquivos) e todos mais antigos que o inicio do processo do gateway. Somente leitura; runner e proc_root injetaveis (testes)."""
import hashlib, os, re, shlex, subprocess
from pathlib import Path

SCRIPT_EXT = (".py", ".js", ".mjs", ".cjs", ".sh")

def default_runner(argv):
    r = subprocess.run(argv, capture_output=True, text=True, timeout=10)
    if r.returncode != 0:
        raise OSError("%s rc=%s" % (argv[0], r.returncode))
    return r.stdout

def file_sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def tree_sha(directory, names=None):
    """hash estavel de uma arvore de plugin: nome relativo + sha de cada arquivo regular (sem links), ordenado."""
    root = Path(directory); items = []
    for p in sorted(root.rglob("*")):
        if p.is_symlink():
            raise OSError("link simbolico em plugin: " + str(p))
        if p.is_file() and (names is None or p.relative_to(root).as_posix() in names):
            items.append("%s\0%s\n" % (p.relative_to(root).as_posix(), file_sha(p)))
    return hashlib.sha256("".join(items).encode()).hexdigest(), [p for p in sorted(root.rglob("*")) if p.is_file()]

def _script_of(argv, cwd):
    for a in argv[1:]:
        if a.startswith("-"):
            continue
        if a.endswith(SCRIPT_EXT):
            p = Path(a); return os.path.realpath(p if p.is_absolute() else Path(cwd) / p)
    return None

def exec_script_of_unit(unit_text):
    """ExecStart (ignora prefixos @ - + !) -> caminho absoluto do script; varias linhas = todas precisam coincidir."""
    out = set()
    for ln in unit_text.splitlines():
        m = re.match(r"\s*ExecStart\s*=\s*(.+)$", ln)
        if m:
            parts = shlex.split(m.group(1).lstrip("@-+!:"))
            s = _script_of(parts, "/")
            if s:
                out.add(s)
    return out

def pid_cmdline(pid, proc_root="/proc"):
    raw = Path(proc_root, str(pid), "cmdline").read_bytes().split(b"\0")
    return [x.decode() for x in raw if x]

def proc_start(pid, proc_root="/proc"):
    return os.stat(Path(proc_root, str(pid))).st_mtime

def effective(spec, runner=default_runner, proc_root="/proc"):
    """spec: {"unit": "x.service", "file": caminho esperado} ou {"unit":..., "plugin_dir": dir}. -> (sha256 ou None, [problemas])"""
    why = []
    try:
        sc = ["systemctl"] + (["--user"] if spec.get("user") else [])        # o gateway de producao e unidade de usuario (user@0)
        pid = int(runner(sc + ["show", "-p", "MainPID", "--value", spec["unit"]]).strip() or 0)
        if pid <= 0:
            return None, ["servico_nao_esta_em_execucao"]
        start = proc_start(pid, proc_root)
        if "plugin_dir" in spec:
            h, files = tree_sha(spec["plugin_dir"])
            if any(os.stat(f).st_mtime > start for f in files):
                why.append("plugin_modificado_apos_o_inicio_do_gateway")
            return (None if why else h), why
        cwd = os.readlink(Path(proc_root, str(pid), "cwd")) if Path(proc_root, str(pid), "cwd").exists() or os.path.islink(Path(proc_root, str(pid), "cwd")) else "/"
        running = _script_of(pid_cmdline(pid, proc_root), cwd)
        unit_scripts = exec_script_of_unit(runner(sc + ["cat", spec["unit"]]))
        want = os.path.realpath(spec["file"])
        if running is None:
            return None, ["script_do_processo_nao_identificado"]
        if running != want:
            why.append("processo_executa_outro_arquivo")
        if unit_scripts and unit_scripts != {running}:
            why.append("unidade_aponta_para_outro_arquivo")
        if os.stat(running).st_mtime > start:
            why.append("arquivo_modificado_apos_o_inicio_do_processo")
        return (None if why else file_sha(running)), why
    except (OSError, ValueError, KeyError) as e:
        return None, ["erro_ao_resolver:" + type(e).__name__]

def effective_hashes(ex, runner=default_runner, proc_root="/proc"):
    """-> ({processador: sha256 efetivo}, {processador: [problemas]})"""
    hs, probs = {}, {}
    for name, spec in (ex.get("processor_exec") or {}).items():
        h, w = effective(spec, runner, proc_root)
        if h:
            hs[name] = h
        probs[name] = w or ([] if h else ["nao_resolvido"])
    return hs, probs
