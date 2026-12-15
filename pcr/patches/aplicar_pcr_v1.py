#!/usr/bin/env python3
"""Aplica o PCR-V1.0 (NÃO EXECUTADO em produção; depende de auditoria independente e decisão expressa do Valmont).
Padrão = simulação (não grava nada). Só grava com --aplicar. Idempotente (marca PCR-V1.0). Falha SEM alterar nada se:
  - algum alvo tiver hash diferente do baseline auditado em 15/12/2026 (produção mudou: apurar delta e refazer testes);
  - alguma âncora do index.js não existir exatamente uma vez.
Backup completo em /root/.openclaw/_backups_seguros/pcr-v1-<AAAAMMDD-HHMMSS>/ antes de qualquer escrita (regra da VPS).
Reversão: --reverter <pasta do backup> restaura os 3 arquivos originais e move os 2 arquivos novos para a mesma pasta (nada é apagado).
Depois de aplicar no plugin, o gateway precisa recarregar (respeitar a trava de 1 reinício por hora); o fechamento (Python) vale na próxima execução.

Uso: aplicar_pcr_v1.py [--aplicar] [--raiz /root/.openclaw] [--pacote <pasta lab>]
     aplicar_pcr_v1.py --reverter /root/.openclaw/_backups_seguros/pcr-v1-AAAAMMDD-HHMMSS [--aplicar]"""
import argparse, hashlib, json, shutil, sys, time
from pathlib import Path

MARCA = "PCR-V1.0"
PLUGIN = "extensions/isis-whatsapp-policy-pipeline-v1"
TOOLS = "workspace/tools"
BASELINE = {   # SHA-256 auditado em 15/12/2026 (documento PCR V1.0 + revalidação desta entrega)
    f"{PLUGIN}/indisponivel.mjs": "a5deeaf86cfb6efd46ef8599d622bd49290d4f7969490955b7108806e90aa2fa",
    f"{PLUGIN}/index.js": "247188b67621e5a07f6debd53d153761c35c3bc1e870738809ec43f19735d103",
    f"{TOOLS}/isis_fechamento_dia.py": "f82f3a09f10996090ecd037f09345138abe8bb70ded5f1fd524811a0b1048683",
}
SUBSTITUIR = {  # alvo -> arquivo do pacote (versão completa testada no laboratório)
    f"{PLUGIN}/indisponivel.mjs": "indisponivel.mjs",
    f"{TOOLS}/isis_fechamento_dia.py": "isis_fechamento_dia.py",
}
NOVOS = {f"{PLUGIN}/pcr-registro.mjs": "pcr-registro.mjs", f"{TOOLS}/isis_pcr_retornos.py": "isis_pcr_retornos.py"}

IMPORT_ANT = 'import { decidir as decidirIndisponivel } from "./indisponivel.mjs";'
IMPORT_NOVO = ('import { decidir as decidirIndisponivel, classificarContato as classificarContatoPcr, CONTATO_PESSOAL as CONTATO_PESSOAL_PCR } from "./indisponivel.mjs"; '
               'import { registrar as registrarPcr } from "./pcr-registro.mjs";   // PCR-V1.0')
RETOMADA_ANT = "    if (!grupo && est?.active && est.dm_enabled!==false && (!est.expires_at || Date.parse(est.expires_at)>Date.now()) && /boa tarde|bom dia|boa noite|tudo bem|desculp|demora|correria|demanda|pedidos|mensagens/i.test(ib.text)) {\n"
RETOMADA_NOVO = "    // PCR-V1.0: pedido explícito de falar com o Valmont nunca vira retomada de cobrança (ex.: \"desculpe a demora, preciso falar pessoalmente com ele\").\n" + RETOMADA_ANT.replace("&& /boa tarde", "&& !CONTATO_PESSOAL_PCR.has(classificarContatoPcr(ib.text).tipo) && /boa tarde", 1)
DECIDIR_ANT = "    const r = decidirIndisponivel({ grupo, jid: grupo ? jidDaSessao(sk) : chave, texto: ib.text, est, avisados: { [grupo ? jidDaSessao(sk) : chave]: av[chave] }, agora: Date.now() });\n"
DECIDIR_NOVO = '''    // PCR-V1.0 (15/12/2026): pedido EXPLÍCITO de falar com o Valmont (ou recusa da intermediação) com a Delegação ativa: registra de forma idempotente ANTES
    // de orientar a resposta; só com registro confirmado a Ísis pode dizer "deixei registrado". Valmont conduzindo (fala dele nos últimos 5 min) = sem registro.
    let registroPcr;
    try {
      const cPcr = classificarContatoPcr(ib.text);
      const gj = grupo ? jidDaSessao(sk) : "";
      const delegOk = est?.active === true && (!est.expires_at || Date.parse(est.expires_at) > Date.now()) && (grupo ? (Array.isArray(est.groups) && est.groups.map(String).includes(String(gj))) : est.dm_enabled !== false);
      if (CONTATO_PESSOAL_PCR.has(cPcr.tipo) && !ib.dono && delegOk) {
        const presente = !grupo && donoPresente(jidDaSessao(sk), { minutos: 5 });
        if (presente) registroPcr = { ok: false, motivo: "dono_conduzindo" };
        else {
          let jids = grupo ? [gj] : [];
          if (!grupo) { const dbp = new DatabaseSyncTop(WS + "/state/isis_whatsapp_memory/whatsapp-memory.sqlite3", { readOnly: true }); try { jids = jidsDaConversa(dbp, foneDaSessao(sk) + "@s.whatsapp.net"); } finally { try { dbp.close(); } catch {} } }
          registroPcr = registrarPcr({ arquivo: `${WS}/state/isis_indisponivel/pcr.json`, conversa: grupo ? gj : sk, jids, grupo, remetente: grupo ? String(ib.senderId || "") : "", msgId: ib.messageId, tipo: cPcr.tipo, nome: ib.senderName });
        }
        log({ hook: "before_prompt_build", stage: "PCR1", action: registroPcr?.ok ? "contato_pessoal_registrado" : "contato_pessoal_sem_registro", motivo: registroPcr?.motivo || null, tipo: cPcr.tipo, grupo, sessionKey: sk });
      }
    } catch { registroPcr = { ok: false, motivo: "falha" }; }
    const r = decidirIndisponivel({ grupo, jid: grupo ? jidDaSessao(sk) : chave, texto: ib.text, est, avisados: { [grupo ? jidDaSessao(sk) : chave]: av[chave] }, agora: Date.now(), registro: registroPcr });
'''


def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def patch_index(txt):
    if MARCA in txt:
        return txt, "ja_aplicado"
    for a in (IMPORT_ANT, RETOMADA_ANT, DECIDIR_ANT):
        n = txt.count(a)
        if n != 1:
            raise SystemExit(f"ABORTADO: âncora encontrada {n} vez(es) no index.js (esperado 1): {a[:70]}...  Nada foi alterado.")
    return txt.replace(IMPORT_ANT, IMPORT_NOVO, 1).replace(RETOMADA_ANT, RETOMADA_NOVO, 1).replace(DECIDIR_ANT, DECIDIR_NOVO, 1), "ok"


def aplicar(raiz, pacote, gravar, esperado_index=None):
    raiz, pacote = Path(raiz), Path(pacote)
    plano = []
    for rel, h in BASELINE.items():
        alvo = raiz / rel
        atual = sha(alvo)
        esperado = esperado_index if (rel.endswith("index.js") and esperado_index) else h
        txt = alvo.read_text("utf-8")
        if MARCA in txt:
            plano.append((rel, "ja_aplicado")); continue
        if atual != esperado:
            raise SystemExit(f"ABORTADO: {rel} mudou desde o baseline ({atual[:12]} != {esperado[:12]}). Apurar delta e refazer os testes. Nada foi alterado.")
        plano.append((rel, "aplicar"))
    novo_index, _ = patch_index((raiz / f"{PLUGIN}/index.js").read_text("utf-8"))
    for rel, arq in {**SUBSTITUIR, **NOVOS}.items():
        if not (pacote / arq).is_file():
            raise SystemExit(f"ABORTADO: pacote sem {arq}. Nada foi alterado.")
    for rel in NOVOS:
        if (raiz / rel).exists() and MARCA not in (raiz / rel).read_text("utf-8"):
            raise SystemExit(f"ABORTADO: {rel} já existe e não é do PCR. Nada foi alterado.")
    if all(s == "ja_aplicado" for _, s in plano):
        print(json.dumps({"ok": True, "estado": "ja_aplicado"})); return
    if not gravar:
        print(json.dumps({"ok": True, "simulacao": True, "plano": plano, "novos": list(NOVOS)}, ensure_ascii=False)); return
    bk = raiz / f"_backups_seguros/pcr-v1-{time.strftime('%Y%m%d-%H%M%S')}"
    bk.mkdir(parents=True, exist_ok=False)
    manifesto = {}
    for rel in BASELINE:
        dst = bk / rel; dst.parent.mkdir(parents=True, exist_ok=True); shutil.copy2(raiz / rel, dst); manifesto[rel] = sha(dst)
    (bk / "MANIFESTO.json").write_text(json.dumps({"marca": MARCA, "originais": manifesto, "novos": list(NOVOS)}, indent=1))
    for rel, arq in SUBSTITUIR.items():
        shutil.copy2(pacote / arq, raiz / rel)
    for rel, arq in NOVOS.items():
        shutil.copy2(pacote / arq, raiz / rel)
    (raiz / f"{PLUGIN}/index.js").write_text(novo_index, "utf-8")
    print(json.dumps({"ok": True, "aplicado": True, "backup": str(bk), "reverter": f"aplicar_pcr_v1.py --reverter {bk} --aplicar"}, ensure_ascii=False))


def reverter(raiz, bk, gravar):
    raiz, bk = Path(raiz), Path(bk)
    m = json.loads((bk / "MANIFESTO.json").read_text())
    for rel, h in m["originais"].items():
        if sha(bk / rel) != h:
            raise SystemExit(f"ABORTADO: backup corrompido em {rel}. Nada foi alterado.")
    if not gravar:
        print(json.dumps({"ok": True, "simulacao": True, "restaurar": list(m["originais"]), "mover_para_backup": m["novos"]})); return
    for rel in m["originais"]:
        shutil.copy2(bk / rel, raiz / rel)
    for rel in m["novos"]:
        if (raiz / rel).exists():
            dst = bk / "removidos" / rel; dst.parent.mkdir(parents=True, exist_ok=True); shutil.move(str(raiz / rel), dst)
    print(json.dumps({"ok": True, "revertido": True, "estado_pcr_json": "state/isis_indisponivel/pcr.json fica intacto (só dado; sem leitor depois da reversão)"}))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--raiz", default="/root/.openclaw")
    ap.add_argument("--pacote", default=str(Path(__file__).resolve().parent.parent / "lab"))
    ap.add_argument("--aplicar", action="store_true")
    ap.add_argument("--reverter")
    ap.add_argument("--esperado-index", help="SÓ PARA TESTE DE LABORATÓRIO (index.js sintético)")
    a = ap.parse_args()
    if a.reverter:
        reverter(a.raiz, a.reverter, a.aplicar)
    else:
        aplicar(a.raiz, a.pacote, a.aplicar, a.esperado_index)
