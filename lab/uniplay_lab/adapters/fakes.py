"""Adaptadores FALSOS. Nenhum faz I/O de rede; todos exigem guard ativo.

Contratos espelhados (sem importar codigo de producao):
  - WhatsApp/R1: previa confirmado=false -> r1_aprovacao_id (32 hex); confirmacao exige texto identico e id
    valido; veredito do lab e SIMULADO_ENTREGUE/SIMULADO_FALHA (nunca ENTREGUE real).
  - Pushover: alerta critico com chave de deduplicacao; recibo SIMULADO.
  - Isis Control: tarefas com external_id unico, due_at e lembrete interno (simulados).
  - Painel Uniplay: base propria (panel.db), SEM idempotencia nativa (contrato real desconhecido ate F3):
    cada chamada de gerar/criar cria um usuario novo, para que duplicidades do motor fiquem visiveis."""
import hashlib
import hmac
import json
import secrets
import threading
from datetime import timedelta

from .. import guard
from ..core import DB, iso, parse, new_id, h
from ..policy import R1_VALIDADE_MIN, CICLO_DIAS, TESTE_HORAS


def _exige_guard():
    if not guard.is_active():
        raise guard.IsolationError("adaptador falso exige guard ativo")


class Falhas:
    """Injecao de falhas: fila por operacao. Ex.: falhas.programar('wa.enviar', ['FALHA'])."""

    def __init__(self):
        self._f = {}
        self._lock = threading.Lock()

    def programar(self, op, lista):
        with self._lock:
            self._f.setdefault(op, []).extend(lista)

    def proxima(self, op):
        with self._lock:
            fila = self._f.get(op) or []
            return fila.pop(0) if fila else None


class FakeWhatsAppR1:
    def __init__(self, clock, falhas, aprovador):
        _exige_guard()
        self.clock, self.falhas, self.aprovador = clock, falhas, aprovador
        self._chave = secrets.token_bytes(32)  # efemera, so em memoria
        self.previas = {}
        self.entregues = []   # (destino, texto_hash, tipo) - simulados
        self.chamadas = {"previa": 0, "confirmar": 0, "bloqueado": 0}
        self._lock = threading.Lock()

    def previa(self, destino, texto):
        guard.check_destino(destino)
        with self._lock:
            self.chamadas["previa"] += 1
            nonce = secrets.token_hex(4)
            aid = hmac.new(self._chave, f"{destino}|{texto}|{nonce}".encode(), hashlib.sha256).hexdigest()[:32]
            self.previas[aid] = {"destino": destino, "hash": h(texto, 64),
                                 "expira": self.clock.now() + timedelta(minutes=R1_VALIDADE_MIN),
                                 "aprovada": False}
        aprovado = self.aprovador(destino, texto)
        if aprovado:
            self.previas[aid]["aprovada"] = True
        return {"r1_aprovacao_id": aid, "destino": destino, "aprovada_simulacao": aprovado}

    def confirmar(self, destino, texto, aprovacao_id):
        guard.check_destino(destino)
        with self._lock:
            self.chamadas["confirmar"] += 1
            p = self.previas.get(aprovacao_id)
            if not p or p["destino"] != destino or p["hash"] != h(texto, 64):
                self.chamadas["bloqueado"] += 1
                return {"ok": False, "veredito": "BLOQUEADO_R1", "motivo": "previa_divergente_ou_inexistente"}
            if not p["aprovada"]:
                self.chamadas["bloqueado"] += 1
                return {"ok": False, "veredito": "BLOQUEADO_R1", "motivo": "sem_aprovacao"}
            if self.clock.now() > p["expira"]:
                self.chamadas["bloqueado"] += 1
                return {"ok": False, "veredito": "BLOQUEADO_R1", "motivo": "previa_expirada"}
            falha = self.falhas.proxima("wa.enviar")
            if falha == "TIMEOUT":
                raise TimeoutError("LAB: timeout simulado no WhatsApp")
            if falha and falha != "CRASH_APOS":
                return {"ok": False, "veredito": "SIMULADO_FALHA", "motivo": falha}
            del self.previas[aprovacao_id]  # previa consumida
            if falha == "CRASH_APOS":
                self.entregues.append({"destino": destino, "hash": h(texto, 16), "em": iso(self.clock.now())})
                raise ConnectionAbortedError("LAB: queda simulada apos o WhatsApp aceitar")
            self.entregues.append({"destino": destino, "hash": h(texto, 16), "em": iso(self.clock.now())})
            return {"ok": True, "veredito": "SIMULADO_ENTREGUE", "message_id": f"SIM-{h(aprovacao_id, 10)}"}


    def consultar_entrega(self, destino, texto_hash16):
        """Equivalente simulado de confirmar_entrega: procura por destino + hash do texto."""
        return any(e["destino"] == destino and e["hash"] == texto_hash16 for e in self.entregues)


class FakePushover:
    def __init__(self, clock, falhas):
        _exige_guard()
        self.clock, self.falhas = clock, falhas
        self.enviados = []
        self._lock = threading.Lock()

    def enviar(self, chave, texto, prioridade=2):
        with self._lock:
            falha = self.falhas.proxima("pushover")
            if falha:
                return {"ok": False, "status": "SIMULADO_FALHA", "motivo": falha}
            self.enviados.append({"chave": chave, "texto": texto, "prioridade": prioridade,
                                  "em": iso(self.clock.now())})
            return {"ok": True, "status": "SIMULADO", "recibo": f"SIMRCPT-{h(chave, 12)}"}


class FakeControl:
    """Simula o Isis Control. Nunca toca a tarefa real #2798: o pai e a referencia LAB-PARENT-2798."""
    PAI = "LAB-PARENT-2798"

    def __init__(self, db, clock):
        _exige_guard()
        self.db, self.clock = db, clock
        db.conn.executescript("""CREATE TABLE IF NOT EXISTS ctl_tarefas(
            id INTEGER PRIMARY KEY AUTOINCREMENT, external_id TEXT UNIQUE, pai TEXT, titulo TEXT,
            due_at TEXT, status TEXT, contexto TEXT);
            CREATE TABLE IF NOT EXISTS ctl_lembretes(id INTEGER PRIMARY KEY AUTOINCREMENT, tarefa_id INTEGER,
            em TEXT, canal TEXT, UNIQUE(tarefa_id, em));""")

    def criar_tarefa(self, external_id, titulo, due_at):
        with self.db.tx() as c:
            row = c.execute("SELECT id FROM ctl_tarefas WHERE external_id=?", (external_id,)).fetchone()
            if row:
                return {"ok": True, "id": row[0], "duplicada": True}
            cur = c.execute("INSERT INTO ctl_tarefas(external_id,pai,titulo,due_at,status,contexto) VALUES(?,?,?,?,?,?)",
                            (external_id, self.PAI, titulo, iso(due_at), "em_acompanhamento", "[]"))
            tid = cur.lastrowid
            c.execute("INSERT OR IGNORE INTO ctl_lembretes(tarefa_id,em,canal) VALUES(?,?,?)",
                      (tid, iso(due_at), "painel"))
            return {"ok": True, "id": tid, "duplicada": False}

    def contexto(self, external_id, nota):
        with self.db.tx() as c:
            row = c.execute("SELECT id, contexto FROM ctl_tarefas WHERE external_id=?", (external_id,)).fetchone()
            if not row:
                return {"ok": False}
            ctx = json.loads(row[1]) + [{"em": iso(self.clock.now()), "nota": nota}]
            c.execute("UPDATE ctl_tarefas SET contexto=? WHERE id=?", (json.dumps(ctx, ensure_ascii=False), row[0]))
            return {"ok": True}


PANEL_SCHEMA = """
CREATE TABLE IF NOT EXISTS usuarios(usuario TEXT PRIMARY KEY, modalidade TEXT, senha TEXT, tipo TEXT,
  criado_em TEXT, expira_em TEXT, mac_ref TEXT, status TEXT, nota TEXT);
CREATE TABLE IF NOT EXISTS chamadas(seq INTEGER PRIMARY KEY AUTOINCREMENT, op TEXT, usuario TEXT, em TEXT,
  resultado TEXT);
CREATE TABLE IF NOT EXISTS saldo(id INTEGER PRIMARY KEY CHECK(id=1), creditos_simulados REAL,
  creditos_reais_consumidos REAL);
"""


class FakePanel:
    """Simulador do painel Uniplay em base separada (o 'sistema externo' do lab)."""

    def __init__(self, path, clock, falhas):
        _exige_guard()
        self.db = DB(path, PANEL_SCHEMA)
        self.clock, self.falhas = clock, falhas
        self.db.conn.execute("INSERT OR IGNORE INTO saldo VALUES(1, 30.0, 0.0)")
        self._seq = {"n": self.db.one("SELECT COUNT(*) n FROM usuarios")["n"]}
        self._lock = threading.Lock()

    def _registrar(self, op, usuario, resultado):
        self.db.conn.execute("INSERT INTO chamadas(op,usuario,em,resultado) VALUES(?,?,?,?)",
                             (op, usuario, iso(self.clock.now()), resultado))

    def _falha(self, op):
        f = self.falhas.proxima(f"panel.{op}")
        if f == "TIMEOUT":
            raise TimeoutError(f"LAB: timeout simulado no painel ({op})")
        if f == "CRASH_APOS":
            return "CRASH_APOS"   # executa e depois o chamador "cai"
        if f:
            return f
        return None

    def gerar_teste(self, modalidade, mac_ref=None, nota=None):
        with self._lock:
            f = self._falha("gerar_teste")
            if f and f != "CRASH_APOS":
                self._registrar("gerar_teste", None, f)
                return {"ok": False, "erro": f}
            self._seq["n"] += 1
            usuario = f"LAB-U{self._seq['n']:03d}"
            senha = "LABPW-" + h(f"senha-sintetica:{usuario}", 8)  # deterministica, ficticia
            agora = self.clock.now()
            self.db.conn.execute("INSERT INTO usuarios VALUES(?,?,?,?,?,?,?,?,?)",
                                 (usuario, modalidade, senha, "teste", iso(agora),
                                  iso(agora + timedelta(hours=TESTE_HORAS)), mac_ref, "ativo", nota))
            self.db.conn.execute("UPDATE saldo SET creditos_simulados = creditos_simulados - 0 WHERE id=1")
            self._registrar("gerar_teste", usuario, "ok")
            res = {"ok": True, "usuario": usuario, "senha": senha, "gerado_em": iso(agora),
                   "expira_em": iso(agora + timedelta(hours=TESTE_HORAS))}
            if f == "CRASH_APOS":
                raise ConnectionAbortedError("LAB: queda simulada apos o painel executar")
            return res

    def criar_usuario(self, modalidade, mac_ref=None, nota=None):
        with self._lock:
            f = self._falha("criar_usuario")
            if f and f != "CRASH_APOS":
                self._registrar("criar_usuario", None, f)
                return {"ok": False, "erro": f}
            self._seq["n"] += 1
            usuario = f"LAB-U{self._seq['n']:03d}"
            agora = self.clock.now()
            exp = agora + timedelta(days=CICLO_DIAS)
            self.db.conn.execute("INSERT INTO usuarios VALUES(?,?,?,?,?,?,?,?,?)",
                                 (usuario, modalidade, "LABPW-" + h(f"senha-sintetica:{usuario}", 8), "assinatura", iso(agora),
                                  iso(exp), mac_ref, "ativo", nota))
            self.db.conn.execute("UPDATE saldo SET creditos_simulados = creditos_simulados - 1 WHERE id=1")
            self._registrar("criar_usuario", usuario, "ok")
            if f == "CRASH_APOS":
                raise ConnectionAbortedError("LAB: queda simulada apos o painel executar")
            return {"ok": True, "usuario": usuario, "expira_em": iso(exp)}

    def renovar(self, usuario, dias=CICLO_DIAS, expira_override=None):
        """Renova o MESMO usuario: a partir do vencimento se vigente, ou de agora se vencido."""
        with self._lock:
            f = self._falha("renovar")
            if f and f not in ("CRASH_APOS", "AMBIGUO") and not f.startswith("DESVIO_DIAS:"):
                self._registrar("renovar", usuario, f)
                return {"ok": False, "erro": f}
            u = self.db.one("SELECT * FROM usuarios WHERE usuario=?", (usuario,))
            if not u:
                self._registrar("renovar", usuario, "inexistente")
                return {"ok": False, "erro": "usuario_inexistente"}
            agora = self.clock.now()
            base = max(agora, parse(u["expira_em"])) if u["tipo"] == "assinatura" else agora
            if f and f.startswith("DESVIO_DIAS:"):  # painel devolve prazo diferente do esperado
                dias = dias + int(f.split(":")[1])
            exp = expira_override or (base + timedelta(days=dias))
            self.db.conn.execute("UPDATE usuarios SET tipo='assinatura', expira_em=?, status='ativo' WHERE usuario=?",
                                 (iso(exp), usuario))
            self.db.conn.execute("UPDATE saldo SET creditos_simulados = creditos_simulados - 1 WHERE id=1")
            self._registrar("renovar", usuario, "ok")
            if f == "CRASH_APOS":
                raise ConnectionAbortedError("LAB: queda simulada apos o painel executar")
            if f == "AMBIGUO":
                return {"ok": None, "erro": "resposta_ambigua"}
            return {"ok": True, "usuario": usuario, "expira_em": iso(exp)}

    def migrar(self, usuario, nova_modalidade):
        with self._lock:
            u = self.db.one("SELECT * FROM usuarios WHERE usuario=?", (usuario,))
            if not u:
                return {"ok": False, "erro": "usuario_inexistente"}
            self.db.conn.execute("UPDATE usuarios SET modalidade=? WHERE usuario=?", (nova_modalidade, usuario))
            self._registrar("migrar", usuario, "ok")
            return {"ok": True, "usuario": usuario, "modalidade": nova_modalidade, "expira_em": u["expira_em"]}

    def consultar(self, usuario):
        u = self.db.one("SELECT usuario, modalidade, tipo, expira_em, status FROM usuarios WHERE usuario=?", (usuario,))
        return u

    def buscar_por_nota(self, nota):
        """HIPOTESE para F3: o painel real precisa permitir localizar usuario por referencia individual."""
        return self.db.q("SELECT usuario, modalidade, tipo, expira_em FROM usuarios WHERE nota=?", (nota,))

    def contagem(self, op=None):
        if op:
            return self.db.one("SELECT COUNT(*) n FROM chamadas WHERE op=? AND resultado='ok'", (op,))["n"]
        return self.db.one("SELECT COUNT(*) n FROM chamadas WHERE resultado='ok'")["n"]

    def saldo(self):
        return self.db.one("SELECT * FROM saldo WHERE id=1")
