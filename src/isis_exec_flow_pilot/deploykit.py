"""Kit de execucao das fases A-F da implantacao da exclusividade (tarefa 2534). NAO e executado por esta rodada: so testado contra arvore sintetica.
Regras: (1) padrao = plano (nada muda); (2) `apply` exige token de FASE assinado pela raiz externa, valido para a fase E para o manifesto exato de
artefatos; (3) cada fase tem backup previo, criterio de aceite medido (hash do que o servico EXECUTA, servico ativo, PID novo) e rollback automatico
se o aceite falhar; (4) um servico por vez; reinicio do gateway respeita a trava de 1 por hora; (5) nenhuma mensagem e enviada, nenhuma flag muda,
R1 e bloqueio de teste a terceiros nao sao tocados."""
import argparse, hashlib, json, os, shutil, sys, time
from dataclasses import dataclass, field
from pathlib import Path
from . import executed as XE, trust as TR, trustroot as RT
from .consent import canonical

PHASES = "ABCDEF"
PROCS = {"ack_rapido": ("isis_ack_rapido.py", "isis-ack-rapido.service"), "dm_complement": ("isis_dm_complement.py", "isis-dm-complement.service"),
         "delegation": ("isis_delegation.py", "isis-delegation.service")}
PLUGIN = "isis-exclusivity-pilot-guard"
GATEWAY_UNIT = "openclaw-gateway.service"
RESTART_LOCK_S = 3600

@dataclass
class Paths:
    tools: str = "/root/.openclaw/workspace/tools"
    extensions: str = "/root/.openclaw/extensions"
    config: str = "/root/.openclaw/openclaw.json"
    backups: str = "/root/.openclaw/_backups_seguros"
    scope_dir: str = "/root/.openclaw/homologacao/exclusividade-2534"      # onde ficam raiz publica, chaves, atestacoes, registro
    state_dir: str = "/root/.openclaw/workspace/state/isis_exclusivity"
    proc_root: str = "/proc"
    gateway_port: int = 18789

def artifact_manifest(art_dir):
    m = {}
    for p in sorted(Path(art_dir).rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts and p.name != "MANIFEST.json":
            if p.is_symlink():
                raise OSError("link simbolico no artefato: %s" % p)
            m[p.relative_to(art_dir).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    return m

def manifest_sha(m):
    return hashlib.sha256(canonical(m)).hexdigest()

def _sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def _atomic_copy(src, dst, mode=None):
    dst = Path(dst); dst.parent.mkdir(parents=True, exist_ok=True); tmp = dst.with_name(dst.name + ".novo.%d" % os.getpid())
    shutil.copyfile(src, tmp)
    if mode is None and dst.exists():
        mode = dst.stat().st_mode & 0o7777
    os.chmod(tmp, mode if mode is not None else 0o644)
    with open(tmp, "rb") as f:
        os.fsync(f.fileno())
    os.replace(tmp, dst)

class Kit:
    def __init__(self, art_dir, paths=None, runner=XE.default_runner, clock=time.time, root_pem=None, tag=None, sleep=time.sleep):
        self.art, self.P, self.run, self.clock, self.sleep = Path(art_dir), paths or Paths(), runner, clock, sleep
        self.root_pem = root_pem; self.man = artifact_manifest(art_dir); self.msha = manifest_sha(self.man)
        self.man_meta = json.loads((self.art / "MANIFEST.json").read_text()) if (self.art / "MANIFEST.json").exists() else {}
        self.bak = Path(self.P.backups) / (tag or "exclusividade-2534-%s" % time.strftime("%Y%m%d", time.gmtime(clock())))
        self.state_file = self.bak / "state.json"

    # ---------- estado e autorizacao ----------
    def state(self):
        try:
            return json.loads(self.state_file.read_text())
        except (OSError, ValueError):
            return {"applied": [], "restarts": {}}
    def _save(self, st):
        self.bak.mkdir(parents=True, exist_ok=True); tmp = self.state_file.with_suffix(".tmp"); tmp.write_text(json.dumps(st, sort_keys=True)); os.replace(tmp, self.state_file)
    def authorize(self, phase, token):
        if self.root_pem is None:
            return ["raiz_publica_nao_informada"]
        return RT.verify_phase(token, self.root_pem, phase, self.msha, self.clock())

    # ---------- plano ----------
    def plan(self, phase):
        P = self.P
        steps = {
            "A": ["backup (com SHA256SUMS) de 3 processadores, openclaw.json e lista de extensoes em %s" % self.bak, "conferir hashes do backup contra os arquivos vivos (nada e alterado)"],
            "B": ["instalar %s e attestation_public.pem em %s (root, 0444, diretorio 0755)" % (RT.ROOT_PEM, P.scope_dir), "conferir impressao digital da raiz e fixacao sha256 da chave de atestacao"],
            "C": ["por servico, um de cada vez: instalar gate + copia com gancho (troca atomica), reiniciar a unidade, medir hash EXECUTADO, rollback automatico se falhar"] + ["  - %s: %s" % (k, v[1]) for k, v in PROCS.items()],
            "D": ["copiar a pasta %s para %s (so arquivos novos)" % (PLUGIN, P.extensions), "reiniciar %s (usuario) respeitando 1 reinicio por hora", "aceite: ativo, PID novo, porta %d, arvore do plugin medida, mais antiga que o processo" % P.gateway_port],
            "E": ["gerar pedido de atestacao com o hash EFETIVO de cada processador (ack_rapido, dm_complement, delegation, gateway)", "atestacoes assinadas fora da VPS entram em %s/attestations.json (0444)" % P.scope_dir, "aceite: verify_attestations devolve todos"],
            "F": ["canario sintetico: concessao em JID sintetico, gate e plugin negam so ele, outra conversa livre, liberar; nenhuma mensagem, nenhuma escrita no banco do WhatsApp"],
        }
        return {"phase": phase, "manifest_sha256": self.msha, "artefatos": len(self.man), "steps": steps[phase], "muda_producao": phase in "BCDE"}

    # ---------- backup ----------
    def _backup_targets(self):
        t = [Path(self.P.tools) / PROCS[k][0] for k in PROCS] + [Path(self.P.config)]
        return [p for p in t if p.exists()]
    def _restore(self, name):
        info = self.state().get("backup", {}).get(name)
        if not info:
            return False
        src = self.bak / "files" / info["file"]
        if _sha(src) != info["sha256"]:
            raise OSError("backup corrompido: " + name)
        _atomic_copy(src, name, info["mode"]); return True

    # ---------- fases ----------
    def phase_A(self):
        st = self.state(); files = self.bak / "files"; files.mkdir(parents=True, exist_ok=True); rec, sums = {}, []
        for p in self._backup_targets():
            key = str(p).strip("/").replace("/", "__"); shutil.copy2(p, files / key); h = _sha(p)
            if _sha(files / key) != h:
                return {"ok": False, "problemas": ["backup_divergente:" + str(p)]}
            rec[str(p)] = {"file": key, "sha256": h, "mode": p.stat().st_mode & 0o7777}; sums.append("%s  files/%s" % (h, key))
        ext = sorted(os.listdir(self.P.extensions)) if Path(self.P.extensions).exists() else []
        (self.bak / "extensions.list").write_text("\n".join(ext)); (self.bak / "SHA256SUMS").write_text("\n".join(sums) + "\n")
        st["backup"] = rec; st["extensions_before"] = ext; self._save(st)
        return {"ok": True, "backup": str(self.bak), "arquivos": len(rec)}
    def rollback_A(self):
        return {"ok": True, "nota": "backup preservado; nada a desfazer"}

    def phase_B(self):
        d = Path(self.P.scope_dir); d.mkdir(parents=True, exist_ok=True); os.chmod(d, 0o755); st = self.state(); st["scope_dir_before"] = sorted(os.listdir(d)); prob = []
        for name in (RT.ROOT_PEM, "attestation_public.pem"):
            src = self.art / "chaves" / name
            if not src.exists():
                prob.append("chave_ausente_no_pacote:" + name); continue
            _atomic_copy(src, d / name, 0o444)
        if not prob:
            rootfp = RT.fingerprint((d / RT.ROOT_PEM).read_bytes()); signer_fp = None
            if self.root_pem is not None and RT.fingerprint(self.root_pem) != rootfp:
                prob.append("raiz_instalada_difere_da_raiz_que_autorizou")
            for name in (RT.ROOT_PEM, "attestation_public.pem"):
                prob += ["%s:%s" % (name, x) for x in TR.check_trusted_file(d / name)]
            st["root_fingerprint"] = rootfp; st["attestation_pin_sha256"] = _sha(d / "attestation_public.pem")
        self._save(st)
        return {"ok": not prob, "problemas": prob, "root_fingerprint": st.get("root_fingerprint"), "attestation_pin_sha256": st.get("attestation_pin_sha256")}
    def rollback_B(self):
        d = Path(self.P.scope_dir); before = set(self.state().get("scope_dir_before", []))
        for name in (RT.ROOT_PEM, "attestation_public.pem"):
            if name not in before and (d / name).exists():
                os.chmod(d / name, 0o644); (d / name).unlink()
        return {"ok": True}

    def _restart(self, unit, user=False, lock=False, force=False):
        st = self.state(); now = self.clock()
        if lock and not force and now - st["restarts"].get(unit, 0) < RESTART_LOCK_S:
            raise RuntimeError("trava de 1 reinicio por hora: %s" % unit)
        sc = ["systemctl"] + (["--user"] if user else [])
        self.run(sc + ["restart", unit]); st = self.state(); st["restarts"][unit] = now; self._save(st)
        for _ in range(30):
            if self.run(sc + ["is-active", unit]).strip() == "active":
                return True
            self.sleep(1)
        return False
    def _pid(self, unit, user=False):
        return int(self.run(["systemctl"] + (["--user"] if user else []) + ["show", "-p", "MainPID", "--value", unit]).strip() or 0)

    def phase_C(self):
        st = self.state(); done, prob = [], []
        if "backup" not in st:
            return {"ok": False, "problemas": ["fase_A_nao_aplicada"]}
        gate_src = self.art / "isis_exclusivity_gate.py"
        for name, (fn, unit) in PROCS.items():                        # pre-voo: NADA e tocado se qualquer arquivo diverge do que foi construido e atestado
            live = Path(self.P.tools) / fn; meta = self.man_meta.get(name) or {}
            if _sha(live) != meta.get("original_sha256"):
                prob.append("arquivo_em_producao_mudou_desde_o_build:" + fn)
            if _sha(self.art / fn) != meta.get("patched_sha256"):
                prob.append("artefato_nao_confere_com_o_manifesto:" + fn)
        if prob:
            return {"ok": False, "problemas": prob, "servicos": []}
        for name, (fn, unit) in PROCS.items():
            live = Path(self.P.tools) / fn; meta = self.man_meta.get(name) or {}
            old_pid = self._pid(unit)
            _atomic_copy(gate_src, Path(self.P.tools) / "isis_exclusivity_gate.py", 0o644); _atomic_copy(self.art / fn, live)
            ok = self._restart(unit); h, why = XE.effective({"unit": unit, "file": str(live)}, self.run, self.P.proc_root)
            if not (ok and self._pid(unit) not in (0, old_pid) and h == meta["patched_sha256"]):
                prob.append("aceite_falhou:%s:%s" % (name, ",".join(why) or "pid_ou_hash")); self._restore(str(live)); self._restart(unit); done.append(name + ":revertido"); break
            done.append(name)
        return {"ok": not prob, "problemas": prob, "servicos": done}
    def rollback_C(self):
        """Restaura SO o que esta fase trocou (arquivo vivo == copia com gancho). Se alguem mudou o arquivo depois, nao sobrescreve: avisa."""
        aviso = []
        for name, (fn, unit) in PROCS.items():
            live = Path(self.P.tools) / fn; meta = self.man_meta.get(name) or {}
            cur = _sha(live) if live.exists() else None
            if cur == meta.get("patched_sha256"):
                self._restore(str(live)); self._restart(unit)
            elif cur != meta.get("original_sha256"):
                aviso.append("alterado_depois_nao_restaurado:" + fn)
        g = Path(self.P.tools) / "isis_exclusivity_gate.py"
        if g.exists():
            g.unlink()
        return {"ok": not aviso, "avisos": aviso}

    def phase_D(self):
        st = self.state(); src = self.art / PLUGIN; dst = Path(self.P.extensions) / PLUGIN
        if "backup" not in st:
            return {"ok": False, "problemas": ["fase_A_nao_aplicada"]}
        if dst.exists():
            return {"ok": False, "problemas": ["plugin_ja_existe_no_destino"]}
        want = self.man_meta.get("gateway_auto_reply", {}).get("patched_sha256"); got, _ = XE.tree_sha(src)
        if got != want:
            return {"ok": False, "problemas": ["arvore_do_plugin_nao_confere_com_o_manifesto"]}
        shutil.copytree(src, dst); st["plugin_installed"] = True; self._save(st); old = self._pid(GATEWAY_UNIT, True)
        try:
            ok = self._restart(GATEWAY_UNIT, user=True, lock=True)
        except RuntimeError as e:
            shutil.rmtree(dst); st["plugin_installed"] = False; self._save(st); return {"ok": False, "problemas": [str(e)]}
        h, why = XE.effective({"unit": GATEWAY_UNIT, "user": True, "plugin_dir": str(dst)}, self.run, self.P.proc_root)
        porta = ":%d" % self.P.gateway_port in self.run(["ss", "-ltn"])
        if not (ok and self._pid(GATEWAY_UNIT, True) not in (0, old) and h == want and porta):
            self.rollback_D(force=True); return {"ok": False, "problemas": ["aceite_falhou:" + (",".join(why) or "pid_hash_ou_porta")], "revertido": True}
        return {"ok": True, "plugin_tree_sha256": h}
    def rollback_D(self, force=True):
        dst = Path(self.P.extensions) / PLUGIN
        if dst.exists():
            shutil.rmtree(dst)
        self._restart(GATEWAY_UNIT, user=True, lock=True, force=force)               # a reversao pode passar a trava; fica registrada
        st = self.state(); st["plugin_installed"] = False; self._save(st); return {"ok": True}

    def phase_E(self):
        ex = {"processor_exec": {k: {"unit": u, "file": str(Path(self.P.tools) / f)} for k, (f, u) in PROCS.items()}}
        ex["processor_exec"]["gateway_auto_reply"] = {"unit": GATEWAY_UNIT, "user": True, "plugin_dir": str(Path(self.P.extensions) / PLUGIN)}
        hashes, probs = XE.effective_hashes(ex, self.run, self.P.proc_root); pedido = {k: hashes.get(k) for k in ex["processor_exec"]}
        (Path(self.P.scope_dir) / "pedido_de_atestacao.json").write_text(json.dumps(pedido, sort_keys=True, indent=1))
        att = Path(self.P.scope_dir) / "attestations.json"; prob = ["sem_hash_efetivo:" + k for k, v in pedido.items() if not v]
        if att.exists():
            from .attestations import verify_attestations
            ok = verify_attestations(att, Path(self.P.scope_dir) / "attestation_public.pem", hashes, self.clock() + 1800, self.clock())
            prob += ["atestacao_ausente_ou_invalida:" + k for k in pedido if k not in ok]
        else:
            prob.append("aguardando_atestacoes_assinadas_fora_da_vps")
        return {"ok": not prob, "problemas": prob, "pedido": pedido}
    def rollback_E(self):
        for n in ("attestations.json", "pedido_de_atestacao.json"):
            p = Path(self.P.scope_dir) / n
            if p.exists():
                os.chmod(p, 0o644); p.unlink()
        return {"ok": True}

    def phase_F(self):
        from .exclusivity import ConversationExclusivity
        from .staging_integration import isis_exclusivity_gate as G
        reg = Path(self.P.scope_dir) / "canario_registry.sqlite3"; jid = "5500000000001@s.whatsapp.net"; outro = "5500000000002@s.whatsapp.net"; prob = []
        r = ConversationExclusivity(str(reg), self.clock)
        try:
            r.claim([jid], "canario_2534", "ref-canario", 600)
            for proc in PROCS:
                if G.allowed(jid, proc, str(reg), self.clock())[0]:
                    prob.append("gate_nao_negou:" + proc)
                if not G.allowed(outro, proc, str(reg), self.clock())[0]:
                    prob.append("gate_negou_conversa_livre:" + proc)
            node = shutil.which("node")
            if node:
                import subprocess
                h = Path(self.art) / PLUGIN / "exclusivity_logic.mjs"
                js = "import {decide} from %r; const o={registry:%r}; console.log(JSON.stringify([decide({channel:'whatsapp',to:%r},{},o).suppress,decide({channel:'whatsapp',to:%r},{},o).suppress,decide({channel:'telegram',to:'1'},{},o).suppress]))" % (h.as_uri(), str(reg), jid, outro)
                out = subprocess.run([node, "--no-warnings", "--input-type=module", "-e", js], capture_output=True, text=True)
                if json.loads(out.stdout or "[]") != [True, False, False]:
                    prob.append("plugin_nao_decidiu_como_esperado")
        finally:
            r.release([jid], "canario_2534")
            if reg.exists():
                reg.unlink()
            for ext in ("-wal", "-shm", "-journal"):
                Path(str(reg) + ext).unlink(missing_ok=True)
        return {"ok": not prob, "problemas": prob, "mensagens_enviadas": 0}
    def rollback_F(self):
        for ext in ("", "-wal", "-shm", "-journal"):
            Path(str(Path(self.P.scope_dir) / "canario_registry.sqlite3") + ext).unlink(missing_ok=True)
        return {"ok": True}

    # ---------- orquestracao ----------
    def apply(self, phase, token):
        why = self.authorize(phase, token)
        if why:
            return {"phase": phase, "aplicado": False, "recusado": why}
        res = getattr(self, "phase_" + phase)(); st = self.state()
        if res["ok"]:
            st["applied"] = sorted(set(st.get("applied", [])) | {phase}); self._save(st)
        elif phase in "BCDE":
            res["rollback"] = getattr(self, "rollback_" + phase)()
        return {"phase": phase, "aplicado": res["ok"], **res}
    def rollback(self, phase):
        res = getattr(self, "rollback_" + phase)(); st = self.state(); st["applied"] = [x for x in st.get("applied", []) if x != phase]; self._save(st); return {"phase": phase, **res}

def main(argv=None):
    ap = argparse.ArgumentParser(prog="deploykit"); ap.add_argument("cmd", choices=("plan", "apply", "rollback")); ap.add_argument("--phase", required=True, choices=list(PHASES))
    ap.add_argument("--artifacts", required=True); ap.add_argument("--token"); ap.add_argument("--root-pem"); ap.add_argument("--root-fingerprint")
    a = ap.parse_args(argv); root = Path(a.root_pem).read_bytes() if a.root_pem else None
    if a.root_fingerprint and root is not None and RT.fingerprint(root) != a.root_fingerprint:
        print(json.dumps({"recusado": ["raiz_diferente_da_informada_pelo_valmont"]})); return 3
    k = Kit(a.artifacts, root_pem=root)
    if a.cmd == "plan":
        print(json.dumps(k.plan(a.phase), indent=1)); return 0
    if a.cmd == "rollback":
        print(json.dumps(k.rollback(a.phase))); return 0
    out = k.apply(a.phase, json.loads(Path(a.token).read_text()) if a.token else None); print(json.dumps(out, indent=1)); return 0 if out.get("aplicado") else 3

if __name__ == "__main__":
    sys.exit(main())
