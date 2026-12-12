#!/usr/bin/python3
"""AE-V1 rodada 3 (infraestrutura de testes): roda um comando com euid 0 DENTRO de um user namespace cujo root corresponde a
nobody (65534) fora dele. Serve só às suítes que exigem "administrador local" (ex.: test_r1_silent) sem dar root real ao teste:
o acesso a arquivos continua conferido como nobody fora do namespace, sem grupos suplementares e com no_new_privs.
Lançado pela parte root de tests/ae_sandbox.sh (AE_USERNS_ROOT=1), depois de /tmp/real ser desmontado. Uso: ae_userns.py cmd..."""
import ctypes
import os
import signal
import sys

PR_SET_NO_NEW_PRIVS = 38


def main():
    if os.geteuid() != 0 or len(sys.argv) < 2:
        sys.exit("ae_userns: precisa ser lançado pela parte root do sandbox, com um comando")
    cmd = sys.argv[1:]
    pai_r, filho_w = os.pipe()
    filho_r, pai_w = os.pipe()
    pid = os.fork()
    if pid == 0:
        os.close(pai_r)
        os.close(pai_w)
        os.setgroups([])                 # nenhum grupo suplementar de fora (gid 0) atravessa o namespace
        os.unshare(os.CLONE_NEWUSER)
        os.write(filho_w, b"1")
        os.close(filho_w)
        if os.read(filho_r, 1) != b"1":
            os._exit(97)
        os.setresgid(0, 0, 0)
        os.setresuid(0, 0, 0)
        if ctypes.CDLL(None, use_errno=True).prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0:
            os._exit(98)
        os.execvp(cmd[0], cmd)
    os.close(filho_w)
    os.close(filho_r)
    if os.read(pai_r, 1) != b"1":
        os.kill(pid, signal.SIGKILL)
        sys.exit("ae_userns: o filho não criou o namespace")
    with open(f"/proc/{pid}/setgroups", "w") as f:
        f.write("deny")
    with open(f"/proc/{pid}/uid_map", "w") as f:
        f.write("0 65534 1")
    with open(f"/proc/{pid}/gid_map", "w") as f:
        f.write("0 65534 1")
    os.write(pai_w, b"1")
    os.close(pai_w)
    _, st = os.waitpid(pid, 0)
    sys.exit(os.waitstatus_to_exitcode(st))


if __name__ == "__main__":
    main()
