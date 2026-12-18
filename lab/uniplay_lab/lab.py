"""Contexto de laboratorio: monta base, relogio, adaptadores falsos e motor; simula reinicio."""
import os
from datetime import datetime

from . import guard
from .core import DB, EventLog, Idem, VirtualClock, TZ, reset_ids
from .adapters.fakes import Falhas, FakeWhatsAppR1, FakePushover, FakeControl, FakePanel
from .engine import Motor


class AprovadorR1Simulado:
    """Representa o OK do Valmont na previa R1 DENTRO do lab. Nao e aprovacao real."""

    def __init__(self):
        self.negar = set()
        self.chamadas = 0

    def __call__(self, destino, texto):
        self.chamadas += 1
        return destino not in self.negar


class Lab:
    def __init__(self, dirpath, inicio=datetime(2026, 12, 21, 9, 0, tzinfo=TZ), run_id="LAB"):
        if not guard.is_active():
            raise guard.IsolationError("Lab exige guard.activate() antes")
        guard.check_path(dirpath)
        os.makedirs(dirpath, exist_ok=True)
        reset_ids()
        self.dir, self.run_id = dirpath, run_id
        self.clock = VirtualClock(inicio)
        self.falhas = Falhas()
        self.aprovador = AprovadorR1Simulado()
        self.wa = FakeWhatsAppR1(self.clock, self.falhas, self.aprovador)
        self.push = FakePushover(self.clock, self.falhas)
        self.panel = FakePanel(os.path.join(dirpath, "panel.db"), self.clock, self.falhas)
        self._abrir()

    def _abrir(self):
        self.db = DB(os.path.join(self.dir, "lab.db"))
        self.ev = EventLog(self.db, self.clock, self.run_id, os.path.join(self.dir, "events.jsonl"))
        self.idem = Idem(self.db, self.clock)
        self.ctl = FakeControl(self.db, self.clock)
        self.motor = Motor(self)

    def reiniciar(self):
        """Simula queda e reinicio do processo da Isis: memoria (segredos) se perde; base e painel persistem.
        O WhatsApp e o Pushover simulados sao 'externos' e continuam com seu historico."""
        self.ev.log("reinicio_simulado")
        self.db.close()
        self._abrir()
        rec = self.motor.recuperar()
        self.ev.log("recuperacao_concluida", detalhe_rec=rec)
        return rec

    def contadores(self):
        q = self.db.one
        return {
            "wa_simulado_entregue": len(self.wa.entregues),
            "wa_previas": self.wa.chamadas["previa"],
            "wa_bloqueios_r1": self.wa.chamadas["bloqueado"],
            "pushover_simulado": len(self.push.enviados),
            "painel_ops_ok": self.panel.contagem(),
            "painel_creditos_reais_consumidos": self.panel.saldo()["creditos_reais_consumidos"],
            "outbox": {r["status"]: r["n"] for r in self.db.q("SELECT status, COUNT(*) n FROM outbox GROUP BY status")},
            "eventos": q("SELECT COUNT(*) n FROM eventos")["n"],
            "envios_reais": 0, "pushover_real": 0, "contas_reais": 0, "pix_real": 0,
        }

    def fechar(self):
        self.db.close()
        self.panel.db.close()
