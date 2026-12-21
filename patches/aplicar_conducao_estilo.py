#!/usr/bin/env python3
"""Integra o estilo por interlocutor ao @conducao (21/12/2026). Idempotente, âncoras verificadas, backup .bak-conducao-estilo ao lado de cada alvo.
Uso: aplicar_conducao_estilo.py [--modulo SRC/isis_conducao_estilo.py] [--reverter]
Alvos: ponte (whatsapp-read.js, isis-poderes.js), catálogo de atalhos (instrução do @conducao), protocolo subagents/conducao-estilo.md, tools/isis_conducao_estilo.py.
Falha SEM alterar nada se alguma âncora não aparecer exatamente uma vez."""
import argparse, hashlib, json, os, shutil, subprocess, sys
from pathlib import Path

MARCA = "CONDUCAO-ESTILO-PESSOA"
SUF = ".bak-conducao-estilo"
WS = Path(os.environ.get("CE_WS") or "/root/.openclaw/workspace")      # CE_WS/CE_PONTE: só para homologar em cópia
PONTE = Path(os.environ.get("CE_PONTE") or "/root/isis-mcp-bridge")
WA = PONTE / "whatsapp-read.js"
POD = PONTE / "isis-poderes.js"
CAT = WS / "config/isis_atalhos.json"
PROTO = WS / "subagents/conducao-estilo.md"
MOD = WS / "tools/isis_conducao_estilo.py"

# ---------- whatsapp-read.js ----------
WA_HELPER_ANCORA = "function createWhatsappServer() {"
WA_HELPER = '''// CONDUCAO-ESTILO-PESSOA (21/12/2026): com @conducao ativo, ler_conversa traz como o VALMONT escreve para essa pessoa
// (tools/isis_conducao_estilo.py: só mensagens digitadas por ele, incremental, resumo na memória governada). Somente leitura do WhatsApp.
function conducaoAtiva() {
  try { const d = JSON.parse(fs.readFileSync(WS + '/state/isis_conducao/ativo.json', 'utf8')); return new Date(d.ate) > new Date(); } catch { return false; }
}
// uma pessoa só: 1 jid, ou o par @lid + telefone com o mesmo nome; grupo vale como interlocutor próprio
function interlocutorUnico(jids) {
  if (jids.length === 1) return true;
  if (jids.length !== 2 || jids.some((j) => j.endsWith('@g.us'))) return false;
  const tipos = new Set(jids.map((j) => j.split('@')[1]));
  return tipos.has('lid') && tipos.has('s.whatsapp.net') && nomeDe(jids[0]) === nomeDe(jids[1]);
}
function estiloValmont(jids, nome) {
  return new Promise((resolve) => execFile('python3', [WS + '/tools/isis_conducao_estilo.py', 'perfil', '--jids', jids.join(','), '--nome', String(nome || '').slice(0, 80)],
    { timeout: 20000, cwd: WS, maxBuffer: 2 * 1024 * 1024 }, (err, stdout) => {
      let r; try { r = JSON.parse(String(stdout || '')); } catch { r = { ok: false, erro: String((err && err.message) || 'saída inválida').slice(0, 200) }; }
      resolve(r);
    }));
}

'''
WA_RET_A = "        return ok({ conversa: nomeDe(rows[0]?.chat_jid || jids[0]), chat_ids: jids,"
WA_RET_A_NOVO = "        const _resp = ({ conversa: nomeDe(rows[0]?.chat_jid || jids[0]), chat_ids: jids,"
WA_RET_B = "até vir null; ou antes_de_id para voltar.' } });\n      } finally { d.close(); }"
WA_RET_B_NOVO = ("até vir null; ou antes_de_id para voltar.' } });\n"
                 "        // CONDUCAO-ESTILO-PESSOA: só na página mais recente, com o modo ativo e interlocutor inequívoco\n"
                 "        if (rows.length && !antes_de_id && !do_inicio && !depois_de_id && conducaoAtiva() && interlocutorUnico(jids)) _resp.estilo_valmont = await estiloValmont(jids, _resp.conversa);\n"
                 "        return ok(_resp);\n"
                 "      } finally { d.close(); }")
WA_DESC = "Use chat_id de buscar_conversa ou um nome/telefone. Somente leitura.',"
WA_DESC_NOVO = ("Use chat_id de buscar_conversa ou um nome/telefone. Somente leitura. Com @conducao ativo, traz estilo_valmont: como o VALMONT escreve para essa pessoa "
                "(medido só nas mensagens dele; use para redigir como ele, nunca para a voz da Ísis).',")
WA_EXP = "module.exports = { createWhatsappServer, _resolver: resolver, _indice: indice, _resolverDestino: resolverDestino };"
WA_EXP_NOVO = "module.exports = { createWhatsappServer, _resolver: resolver, _indice: indice, _resolverDestino: resolverDestino, _resolverLeitura: resolverLeitura, _nomeDe: nomeDe };"

# ---------- isis-poderes.js (memoria_governada) ----------
POD_DESC = "Nunca diga \"memorizei\" sem retorno com sucesso; falha = \"Persistência não confirmada.\"',"
POD_DESC_NOVO = ("Nunca diga \"memorizei\" sem retorno com sucesso; falha = \"Persistência não confirmada.\" ESTILO DO VALMONT POR PESSOA (@conducao): entidade=\"estilo:<nome ou chat_id>\"; "
                 "lembrar devolve o perfil dessa pessoa; registrar grava correção de ESTILO dele (escopo permanente quando ele diz que vale sempre, pontual só para esta sessão; "
                 "sem escopo, infere; pontual repetido em outra ocasião vira permanente).',")
POD_SCHEMA = "      evidencia: z.string().max(600).optional()\n    },\n    annotations: RW\n  }, async ({ acao, texto, kind, entidade, id, evidencia }) => {\n"
POD_SCHEMA_NOVO = ("      evidencia: z.string().max(600).optional(),\n"
                   "      escopo: z.enum(['pontual', 'permanente']).optional().describe('só com entidade estilo:<pessoa>: pontual (esta sessão) ou permanente')\n"
                   "    },\n    annotations: RW\n  }, async ({ acao, texto, kind, entidade, id, evidencia, escopo }) => {\n"
                   "    // CONDUCAO-ESTILO-PESSOA (21/12/2026): estilo do Valmont por interlocutor (tools/isis_conducao_estilo.py); acao=corrigir por id segue o fluxo normal\n"
                   "    if (entidade && /^estilo\\s*:/i.test(entidade) && acao !== 'corrigir') {\n"
                   "      const alvo = entidade.replace(/^estilo\\s*:/i, '').trim();\n"
                   "      let jids = [], nomeDe;\n"
                   "      try { const wa = require('./whatsapp-read'); jids = wa._resolverLeitura(alvo).filter((j) => !/broadcast/.test(j)); nomeDe = wa._nomeDe; }\n"
                   "      catch (e) { return falha('Não consegui identificar o interlocutor: ' + e.message); }\n"
                   "      if (!jids.length) return falha('Interlocutor \"' + alvo + '\" não encontrado no WhatsApp. Use o chat_id de buscar_conversa.');\n"
                   "      const pessoas = new Map(); for (const j of jids) { const n = nomeDe(j); pessoas.set(n, [...(pessoas.get(n) || []), j]); }\n"
                   "      const par = jids.length === 2 && jids.some((j) => j.endsWith('@lid')) && jids.some((j) => j.endsWith('@s.whatsapp.net'));\n"
                   "      if (pessoas.size > 1 || jids.length > 2 || (jids.length === 2 && !par)) return falha({ ok: false, erro: 'Mais de uma conversa para \"' + alvo + '\": repita com entidade=\"estilo:<chat_id>\".',\n"
                   "        opcoes: jids.slice(0, 10).map((j) => ({ chat_id: j, nome: nomeDe(j) })) });\n"
                   "      const nome = [...pessoas.keys()][0];\n"
                   "      const args = acao === 'lembrar' ? ['perfil', '--jids', jids.join(','), '--nome', nome]\n"
                   "        : ['corrigir', '--jids', jids.join(','), '--texto', texto, '--nome', nome, ...(escopo ? ['--escopo', escopo] : [])];\n"
                   "      return devolve(await rodar('isis_conducao_estilo.py', args, { timeout: 30000 }));\n"
                   "    }\n")

# ---------- catálogo e protocolo ----------
INSTR_EXTRA = (" 8) ESTILO POR PESSOA (21/12/2026): com o modo ativo, ler_conversa devolve estilo_valmont: perfil medido SÓ nas mensagens que ele digitou para essa pessoa "
               "(vocabulário, apelidos, informalidade, pontuação, abreviações, tamanho, tom), mais preferencias_permanentes e ajustes_desta_sessao. Prioridade: ajuste desta sessão > "
               "preferência permanente > perfil da pessoa > perfil geral; amostra pequena = perfil geral. Se não vier, chame memoria_governada acao=lembrar entidade='estilo:<nome ou chat_id>'. "
               "9) Correção de ESTILO dele ('mais curto', 'não chamo ele assim', 'com ela é mais formal'): memoria_governada acao=registrar entidade='estilo:<pessoa>' texto=a regra em uma frase; "
               "escopo='permanente' se ele disser que vale sempre (sempre, nunca, com ele é assim, daqui pra frente), 'pontual' se for só esta mensagem; na dúvida, pontual (repetida em outra ocasião, vira permanente sozinha). "
               "Correção de conteúdo ou fato não é estilo: não registre aí. 10) O QUE dizer é análise da Ísis (risco, dado faltando, contraponto, momento); COMO dizer é o estilo dele. "
               "Ponto estratégico vai em UMA linha antes do rascunho, marcada 'Ísis:', nunca dentro do texto a enviar; o rascunho continua só o texto, como ele escreveria.")
PROTO_ANCORA = "\n## Transporte em balões reais (27/11/2026)"
PROTO_EXTRA = '''
## Estilo por pessoa, aprendido aos poucos (21/12/2026)
- O perfil geral acima é o ponto de partida. Para cada interlocutor, `ler_conversa` (com o modo ativo) traz `estilo_valmont`: como o Valmont escreve PARA ESSA PESSOA, medido só em mensagens que ele digitou no iPhone ou no MacBook (nunca as da Ísis, nem rascunhos do @conducao, nem encaminhadas).
- O resumo fica na memória governada (`entity=estilo_valmont:<chat_id>`, `source=conducao-estilo`) e é atualizado de forma incremental: só as mensagens novas desde a última leitura são medidas; o resumo é regravado (superando a versão anterior) quando há 3 ou mais mensagens novas dele.
- Ordem de prioridade: ajuste desta sessão > preferência permanente > perfil da pessoa > perfil geral. Confiança baixa (menos de 20 mensagens) = use o perfil geral e só pegue do perfil da pessoa o que for evidente (apelido, saudação).
- Correções de ESTILO do Valmont: `memoria_governada acao=registrar entidade="estilo:<pessoa>" texto="<regra em uma frase>"` com `escopo`:
  - `permanente`: ele disse que vale sempre ("nunca chamo ele de filhão", "com a Maíra é sempre pf no fim", "daqui pra frente"). Vai para a memória governada.
  - `pontual`: só esta mensagem ("mais curto", "tira o ponto"). Vale nesta sessão por até 12 h. O mesmo ajuste repetido em outra ocasião vira permanente sozinho.
  - Correção de conteúdo (valor, data, o que dizer) NÃO é estilo: não registre como estilo.
- Separação de papéis: a Ísis decide O QUE comunicar com análise própria (risco, dado faltando, contraponto, momento certo) e avisa o Valmont em uma linha marcada "Ísis:" antes do rascunho, quando houver algo a dizer. O rascunho é só o texto, escrito COMO ELE escreveria para aquela pessoa.
'''


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def trocar(path, pares, checar_js=False):
    t = Path(path).read_text(encoding="utf-8")
    if MARCA in t or all(n in t for _, n in pares if n):
        print(f"[ok] {path}: já aplicado"); return
    for a, _ in pares:
        if t.count(a) != 1:
            sys.exit(f"[ERRO] {path}: âncora {t.count(a)}x (esperado 1); nada alterado: {a[:90]!r}")
    novo = t
    for a, n in pares:
        novo = novo.replace(a, n)
    if checar_js:
        tmp = Path(str(path) + ".tmp-check.js"); tmp.write_text(novo, encoding="utf-8")
        r = subprocess.run(["node", "--check", str(tmp)], capture_output=True, text=True); tmp.unlink()
        if r.returncode:
            sys.exit(f"[ERRO] {path}: JS inválido após o patch; nada alterado: {r.stderr[-300:]}")
    shutil.copy2(path, str(path) + SUF)
    Path(path).write_text(novo, encoding="utf-8")
    print(f"[ok] {path}: aplicado; sha256 antes={sha(str(path) + SUF)} depois={sha(path)}")


def catalogo():
    t = CAT.read_text(encoding="utf-8")
    d = json.loads(t)
    c = d["atalhos"]["conducao"]
    if "ESTILO POR PESSOA" in c["instrucao"]:
        print(f"[ok] {CAT}: já aplicado"); return
    shutil.copy2(CAT, str(CAT) + SUF)
    c["instrucao"] = c["instrucao"] + INSTR_EXTRA
    CAT.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    json.loads(CAT.read_text(encoding="utf-8"))
    print(f"[ok] {CAT}: aplicado; sha256 depois={sha(CAT)}")


def protocolo():
    t = PROTO.read_text(encoding="utf-8")
    if "## Estilo por pessoa" in t:
        print(f"[ok] {PROTO}: já aplicado"); return
    if t.count(PROTO_ANCORA) != 1:
        sys.exit(f"[ERRO] {PROTO}: âncora ausente; nada alterado")
    shutil.copy2(PROTO, str(PROTO) + SUF)
    PROTO.write_text(t.replace(PROTO_ANCORA, PROTO_EXTRA + PROTO_ANCORA), encoding="utf-8")
    print(f"[ok] {PROTO}: aplicado; sha256 depois={sha(PROTO)}")


def reverter():
    for p in (WA, POD, CAT, PROTO):
        b = Path(str(p) + SUF)
        if b.exists():
            shutil.copy2(b, p); print(f"[ok] {p}: revertido; sha256={sha(p)}")
    print(f"[info] {MOD} fica no lugar (sem chamadores após reverter); os perfis na memória governada ficam (invalidar por id se quiser).")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--modulo")
    ap.add_argument("--reverter", action="store_true")
    a = ap.parse_args()
    if a.reverter:
        reverter(); sys.exit(0)
    if a.modulo:
        if MOD.exists() and sha(MOD) != sha(a.modulo):
            shutil.copy2(MOD, str(MOD) + SUF)
        shutil.copy2(a.modulo, MOD); print(f"[ok] {MOD}: instalado; sha256={sha(MOD)}")
    trocar(WA, [(WA_HELPER_ANCORA, WA_HELPER + WA_HELPER_ANCORA), (WA_RET_A, WA_RET_A_NOVO), (WA_RET_B, WA_RET_B_NOVO), (WA_DESC, WA_DESC_NOVO), (WA_EXP, WA_EXP_NOVO)], checar_js=True)
    trocar(POD, [(POD_DESC, POD_DESC_NOVO), (POD_SCHEMA, POD_SCHEMA_NOVO)], checar_js=True)
    catalogo()
    protocolo()
