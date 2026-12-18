"""Trava de isolamento fail-closed do laboratorio Uniplay + Isis (F1).

Camadas (todas obrigatorias; qualquer falha aborta antes de criar o motor):
  1. UNIPLAY_LAB_MODE=LAB explicito no ambiente.
  2. Nenhuma variavel de ambiente com cara de credencial/proxy/producao.
  3. Bloqueio de egress no processo: socket.connect/connect_ex/sendto/
     create_connection/getaddrinfo, subprocess e os.system levantam EgressBlocked
     (exceto AF_UNIX nao e usado; loopback tambem e bloqueado: o lab nao precisa de rede).
  4. Bloqueio de import de modulos de producao/HTTP (isis_*, openclaw, requests...).
  5. Caminhos de banco/evidencia so dentro do diretorio do run e nunca em .openclaw.
  6. Destinatario so sintetico (DDI 55 + DDD 00) ou id LAB-.
  7. Camada de kernel: o runner executa dentro de `unshare -n` (namespace so com lo);
     netns_status() comprova isso lendo /proc/net/dev.

Toda tentativa bloqueada e registrada em BLOCKS (evidencia de egress)."""
import builtins
import os
import re
import socket
import subprocess
import sys
import threading
import time

LAB_ENV = "UNIPLAY_LAB_MODE"
BLOCKS = []
_LOCK = threading.Lock()
_ACTIVE = {"on": False, "root": None}

# nomes de variaveis que indicam credencial, proxy ou producao
_ENV_PROIBIDA = re.compile(
    r"(TOKEN|SECRET|PASSWORD|PASSWD|API_?KEY|ACCESS_KEY|PRIVATE|CREDENTIAL|AUTH|"
    r"PROXY|PUSHOVER|OPENCLAW|UNIPLAY_(?!LAB_)|WHATSAPP|TELEGRAM|PICPAY|ISIS_(?!LAB_)|"
    r"AWS_|GH_|GITHUB_|CLOUDSDK|ANTHROPIC|OPENAI|SESSION_INGRESS|MESSAGING)",
    re.I)
_ENV_PERMITIDA = {LAB_ENV, "LAB_RUN_ID", "LAB_RUN_DIR", "LAB_IN_NETNS", "PATH", "HOME",
                  "PYTHONHASHSEED", "PYTHONDONTWRITEBYTECODE", "LANG", "LC_ALL", "TZ",
                  "PWD", "SHLVL", "_", "OLDPWD"}

_IMPORT_PROIBIDO = re.compile(
    r"^(isis_\w*|openclaw\w*|tools|requests|urllib3|httpx|aiohttp|http\.client|"
    r"pushover\w*|twilio|smtplib|ftplib|telnetlib|paramiko|websocket\w*)$")

DESTINO_SINTETICO = re.compile(r"^(5500000\d{6}|LAB-[A-Z0-9-]+)$")


class IsolationError(RuntimeError):
    """Isolamento nao assegurado: o laboratorio nao pode iniciar."""


class EgressBlocked(PermissionError):
    """Tentativa de saida externa bloqueada pelo laboratorio."""


def _block(kind, detail):
    with _LOCK:
        BLOCKS.append({"t": time.time(), "tipo": kind, "detalhe": str(detail)[:200]})
    raise EgressBlocked(f"LAB: {kind} bloqueado ({detail})")


def check_env(env=None):
    env = os.environ if env is None else env
    if env.get(LAB_ENV) != "LAB":
        raise IsolationError(f"{LAB_ENV}=LAB ausente: modo laboratorio nao explicito")
    ruins = sorted(k for k, v in env.items()
                   if k not in _ENV_PERMITIDA and v and _ENV_PROIBIDA.search(k))
    if ruins:
        raise IsolationError(f"variaveis de credencial/proxy/producao presentes: {ruins}")
    return True


def check_path(path, root=None):
    root = os.path.realpath(root or _ACTIVE["root"] or "")
    rp = os.path.realpath(path)
    if not root or not (rp == root or rp.startswith(root + os.sep)):
        raise IsolationError(f"caminho fora do diretorio do laboratorio: {path}")
    if ".openclaw" in rp or rp.startswith("/root/isis") or "/prod" in rp:
        raise IsolationError(f"caminho de producao recusado: {path}")
    return rp


def check_destino(destino):
    if not isinstance(destino, str) or not DESTINO_SINTETICO.match(destino):
        _block("destinatario_real", destino if isinstance(destino, str) else repr(destino))
    return destino


class _ImportGuard:
    def find_spec(self, name, path=None, target=None):
        if _ACTIVE["on"] and _IMPORT_PROIBIDO.match(name):
            _block("import_producao", name)
        return None


_orig = {}


def _install_socket_block():
    def deny(*a, **k):
        _block("socket", a[1:2] if len(a) > 1 else a)

    def deny_getaddrinfo(host, *a, **k):
        _block("dns", host)

    def deny_create(address, *a, **k):
        _block("socket", address)

    _orig.update(connect=socket.socket.connect, connect_ex=socket.socket.connect_ex,
                 sendto=socket.socket.sendto, create_connection=socket.create_connection,
                 getaddrinfo=socket.getaddrinfo, popen=subprocess.Popen, system=os.system)
    socket.socket.connect = lambda self, addr: _block("socket", addr)
    socket.socket.connect_ex = lambda self, addr: _block("socket", addr)
    socket.socket.sendto = lambda self, *a: _block("socket", a[-1])
    socket.create_connection = deny_create
    socket.getaddrinfo = deny_getaddrinfo

    class _NoPopen:
        def __init__(self, args, *a, **k):
            _block("subprocess", args)
    subprocess.Popen = _NoPopen
    os.system = lambda cmd: _block("subprocess", cmd)


def netns_status():
    """Le /proc/net/dev: no namespace isolado so existe 'lo'."""
    try:
        with open("/proc/net/dev") as f:
            ifs = [ln.split(":")[0].strip() for ln in f.readlines()[2:] if ":" in ln]
    except OSError:
        ifs = []
    return {"interfaces": ifs, "isolado": ifs == ["lo"]}


def activate(root, require_netns=True):
    """Liga todas as camadas. Levanta IsolationError se alguma nao puder ser assegurada."""
    check_env()
    if not root or not os.path.isdir(root):
        raise IsolationError("diretorio do run inexistente")
    ns = netns_status()
    if require_netns and not ns["isolado"]:
        raise IsolationError(f"namespace de rede nao isolado: {ns['interfaces']}")
    if not _ACTIVE["on"]:
        _install_socket_block()
        sys.meta_path.insert(0, _ImportGuard())
        for mod in list(sys.modules):
            if _IMPORT_PROIBIDO.match(mod):
                raise IsolationError(f"modulo de producao ja carregado: {mod}")
    _ACTIVE.update(on=True, root=os.path.realpath(root))
    return {"modo": "LAB", "root": _ACTIVE["root"], "netns": ns}


def is_active():
    return _ACTIVE["on"]


def raw_kernel_probe():
    """Tenta conexao pelo modulo C _socket, contornando o bloqueio Python.
    Dentro do netns deve falhar com 'Network is unreachable'. Nao envia dado algum."""
    import _socket
    s = _socket.socket(_socket.AF_INET, _socket.SOCK_STREAM)
    s.settimeout(1)
    try:
        s.connect(("192.0.2.1", 443))  # TEST-NET-1 (RFC 5737), nunca roteavel
        return {"conectou": True}
    except OSError as e:
        return {"conectou": False, "erro": f"{type(e).__name__}: {e}"}
    finally:
        s.close()
