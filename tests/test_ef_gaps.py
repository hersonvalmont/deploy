"""Fecha os sobreviventes do teste de mutacao: cada camada de defesa e testada isoladamente."""
import unittest
from ef_harness import World, route
from isis_exec_flow import matrix as MX
from isis_exec_flow.store import Store
from isis_exec_flow.util import Blocked, Conflict, SimulatedCrash

class Camadas(unittest.TestCase):
    def test_M04_claim_exige_prova_r1_mesmo_com_estado_forjado(self):
        w = World(); w.mission(1); p = w.plan(); w.approve(); w.disp.dispatch(p, "c1")
        w.transport.evidence = "none"
        w2 = World(); w2.transport.evidence = "none"; w2.mission(1); p2 = w2.plan(); w2.approve(); w2.disp.dispatch(p2, "c1")
        c = w2.store.contact(w2.mid, "c1")
        w2.store.update_contact(w2.mid, "c1", c["version"], state="FOLLOWUP_READY")      # estado forjado sem evidencia
        with self.assertRaises(Blocked) as cm: w2.ho.claim(w2.mid, "c1", "f")
        self.assertEqual(cm.exception.code, "EF_SEM_EVIDENCIA_R1")
    def test_M06_nonce_de_uso_unico_vale_entre_planos(self):
        w = World(); w.mission(1); p1 = w.plan(); w.approve(nonce="mesmo")
        MX.supersede(w.store, w.mid, "x") if False else None
        w2 = World(); w2.mission(1); pa = w2.plan(); w2.approvals.approve(pa, w2.auth(pa, nonce="mesmo"))
        MX.supersede(w2.store, w2.mid, "revisao"); pb = w2.plan(template=["Outro texto", "Outro balao"])
        with self.assertRaises(Blocked) as cm: w2.approvals.approve(pb, w2.auth(pb, nonce="mesmo"))
        self.assertEqual(cm.exception.code, "EF_APROVACAO_REPLAY")
    def test_M10_cas_recusa_versao_defasada(self):
        w = World(); w.mission(1); c = w.store.contact(w.mid, "c1"); v = c["version"]
        w.store.update_contact(w.mid, "c1", v, cursor=1)
        with self.assertRaises(Conflict): w.store.update_contact(w.mid, "c1", v, cursor=2)           # defasada
        with self.assertRaises(Conflict): w.store.update_contact(w.mid, "c1", v + 99, cursor=3)      # do futuro
        m = w.store.mission(w.mid); w.store.update_mission(w.mid, m["version"], state="WAITING")
        with self.assertRaises(Conflict): w.store.update_mission(w.mid, m["version"], state="DONE")
    def test_M11_intervencao_manual_incrementa_fencing_e_limpa_lease(self):
        w = World(); w.ready(1); f = w.ho.claim(w.mid, "c1", "f")["fence"]; w.ho.manual_takeover(w.mid, "c1", "valmont")
        c = w.store.contact(w.mid, "c1"); self.assertGreater(c["fence"], f); self.assertIsNone(c["lease_owner"]); self.assertEqual(c["state"], "MANUAL_HOLD")
    def test_M12_supersede_nunca_reabre_contato_com_tentativa(self):
        w = World(); w.mission(1); p = w.plan(); w.approve(); w.faults.arm("after_reserve")
        with self.assertRaises(SimulatedCrash): w.disp.dispatch(p, "c1")
        w.reopen(); self.assertEqual(w.store.contact(w.mid, "c1")["state"], "OPENING_RESERVED"); self.assertIsNotNone(w.store.contact(w.mid, "c1")["data"].get("attempt"))
        self.assertEqual(MX.supersede(w.store, w.mid, "x"), 0); self.assertEqual(w.store.contact(w.mid, "c1")["state"], "OPENING_RESERVED")
    def test_M13_reconciliar_nao_desfaz_suspensao_manual_nem_ambiguidade(self):
        w = World(); w.ready(1); w.ho.claim(w.mid, "c1", "f"); w.ho.manual_takeover(w.mid, "c1", "valmont")
        self.assertEqual(w.disp.reconcile(w.mid, "c1")["state"], "MANUAL_HOLD"); self.assertEqual(w.store.contact(w.mid, "c1")["state"], "MANUAL_HOLD")
        w2 = World(); w2.ready(1); c = w2.store.contact(w2.mid, "c1"); w2.store.update_contact(w2.mid, "c1", c["version"], state="AMBIGUOUS")
        self.assertEqual(w2.disp.reconcile(w2.mid, "c1")["state"], "AMBIGUOUS")
    def test_M15_entrada_duplicada_depois_de_processada_nao_reprocessa(self):
        w = World(); w.ready(1); f = w.ho.claim(w.mid, "c1", "f")["fence"]; vistos = []
        w.ho.ingest_inbound(route(1), "dup", 1, "oi"); ex = w.executor()
        ex.step(w.mid, "c1", "f", f, lambda c: vistos.append(c["inbound"]["body"]) or None)
        self.assertFalse(w.ho.ingest_inbound(route(1), "dup", 1, "oi")["stored"])
        ex.step(w.mid, "c1", "f", f, lambda c: vistos.append(c["inbound"]["body"] if c["inbound"] else "-") or None)
        self.assertEqual(vistos, ["oi", "-"])
if __name__ == "__main__":
    unittest.main()
