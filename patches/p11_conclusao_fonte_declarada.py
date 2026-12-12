#!/usr/bin/env python3
"""P11 (preexistente, AE-V1 rodada 3): PATCH /tasks/{id}/status isenta dos portões de conclusão (prontidão e continuidade) as
fontes "painel-web" e "chatgpt-isis-context-bridge", que são DECLARADAS no corpo da requisição. O uvicorn escuta em 127.0.0.1
sem autenticação própria (a sessão é conferida só pelo nginx), então qualquer processo local pode declará-las, e a conclusão
não exige evidência alguma. Em 11/12/2026 foram 34 conclusões assim pela ponte do GPT, todas sem source_ref.

Correção mínima e separada, só no app/main.py do painel (os módulos de prontidão e continuidade não mudam):
- "painel-web" COM sessão válida do painel (cookie repassado pelo nginx, conferido por sessoes_mod.sessao_da_requisicao):
  nada muda, segue isenta como conclusão humana;
- "painel-web" sem sessão e "chatgpt-isis-context-bridge": os portões passam a rodar e a conclusão exige source_ref
  verificável: whatsapp:<id>, mensagem RECEBIDA de um contato vinculado à tarefa (isis_prontidao_operacional.source_text),
  posterior à criação da tarefa, à última mudança de status e ao próprio vínculo do contato, e ainda não usada em outra
  conclusão. Revisão da rodada 3 (DR-1): attachment:<id> deixou de valer para fonte declarada, porque o anexo, o vínculo e o
  evento que os registra são gravados pela mesma API sem autenticação (a fonte do evento também é declarada) e qualquer
  processo local fabricaria a prova; a mensagem recebida vem do coletor do WhatsApp, que a API do painel não escreve. Nota de
  task_event também não vale (repetiria a brecha da fonte declarada). Segunda verificação (DADOS_ROLLBACK-1 e 2, TESTES_INFRA-1):
  o vínculo do contato (task_context_refs) também é gravado pela API sem autenticação e não tem autoria; por isso a mensagem
  precisa ainda (a) RESPONDER citando (stanzaId) uma mensagem que o livro R1 registra como envio da Ísis NESTA tarefa, na mesma
  conversa; (b) afirmar a conclusão (sem negação nem pergunta); (c) não vir de grupo. A referência é canônica (whatsapp:<n> sem
  zero à esquerda) e o uso único compara pelo número. update_status já abre BEGIN IMMEDIATE antes da conferência, então duas
  requisições com a mesma referência são serializadas. Limite: um processo local com acesso de escrita ao banco do coletor e ao
  livro R1 ainda forjaria a prova; o patch não cria autenticação no uvicorn;
- sem referência verificável: a tarefa fica como está, grava-se um evento completion_review_required e a resposta é 409.
- não reabre nem altera conclusões anteriores; a chamada interna da reavaliação leve (sem request) não muda.

Uso: p11_conclusao_fonte_declarada.py --dir PASTA_COM_main.py [--reverter] [--verificar]
Não toca produção por conta própria e não reinicia serviço. Backup .bak-p11 ao lado do alvo."""
import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

ALVO = "main.py"
MARCA = "P11-CONCLUSAO-DECLARADA"
BAK = ".bak-p11"
SHA_ORIGINAL = "cc622a165e84e54949cb83e9c1be5db61cb563059b16bced2873e16b4c053700"

HUNKS = [
    ('''@app.patch("/tasks/{task_id}/status")
def update_status(task_id: int, payload: TaskStatusUpdate):
''', '''# P11-CONCLUSAO-DECLARADA (AE-V1 rodada 3): "painel-web" e "chatgpt-isis-context-bridge" são fontes DECLARADAS no corpo; o
# uvicorn não autentica. A isenção dos portões de conclusão vale só para "painel-web" com sessão válida do painel. Sem sessão,
# os portões rodam e a conclusão exige source_ref verificável: whatsapp:<id> recebido de contato vinculado à tarefa, posterior à
# criação da tarefa, à última mudança de status e ao vínculo, de uso único, que afirma a conclusão e responde citando um envio
# da Ísis registrado no livro R1 nesta tarefa (anexo e vínculo não bastam: a mesma API sem autenticação os grava); sem isso a
# tarefa é preservada, grava-se completion_review_required e a resposta é 409.
_P11_DECLARADAS = {"painel-web", "chatgpt-isis-context-bridge"}
_P11_R1 = "/root/.openclaw/workspace/state/isis_r1_integridade_v1/attempts.sqlite3"
# Terceira verificação (DADOS_ROLLBACK-1): o texto é lido por LISTA DE PERMISSÕES. Cada palavra precisa ser afirmação de
# conclusão, palavra neutra (saudação, agradecimento, artigo) ou palavra do título da tarefa; qualquer outra ("n recebi",
# "recebi sua mensagem, vou verificar", "pago amanhã", "chegou errado") e a resposta não prova a conclusão (409).
_P11_AFIRMA = {"chegou", "chegaram", "recebi", "recebemos", "recebido", "recebida", "recebidos", "recebidas", "entregue", "entregues",
               "entregamos", "entreguei", "feito", "feita", "pronto", "pronta", "concluido", "concluida", "resolvido", "resolvida",
               "finalizado", "finalizada", "pago", "paga", "paguei", "tudocerto", "deucerto"}
_P11_NEUTRAS = {"sim", "ja", "aqui", "tudo", "ok", "okay", "obrigado", "obrigada", "obg", "valeu", "grato", "grata", "bom", "boa", "dia",
                "tarde", "noite", "oi", "ola", "opa", "perfeito", "beleza", "blz", "show", "otimo", "otima", "sr", "sra", "senhor", "senhora",
                "amigo", "amiga", "isis", "ta", "esta", "foi", "e", "o", "a", "os", "as", "um", "uma", "do", "da", "de", "dos", "das", "no",
                "na", "sua", "seu", "suas", "seus", "muito", "mesmo", "pedido", "certinho", "combinado"}
_P11_TEMPO = {"amanha", "depois", "logo", "hoje", "semana", "mes", "vou", "vamos", "vai", "sera", "quando", "previsao", "breve",
              "segunda", "terca", "quarta", "quinta", "sexta", "sabado", "domingo", "ate", "mais", "tarde", "noite", "cedo"}
_P11_NEGA = re.compile(r"\\b(?:nao|nada|nem|nunca|n|falta|faltando|faltou|pendente|ainda)\\b")


def _p11_utc_ms(txt):
    from datetime import datetime as _p11_dt, timezone as _p11_tz
    try:
        d = _p11_dt.fromisoformat(str(txt or "").strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=_p11_tz.utc)  # CURRENT_TIMESTAMP do SQLite é UTC
    return int(d.timestamp() * 1000)


def _p11_vinculos_da_tarefa(con, task_id):
    """chat -> instante (ms) do vínculo mais antigo desse contato com a tarefa."""
    chats = {}
    for row in con.execute("SELECT ref_value, created_at FROM task_context_refs WHERE task_id = ? AND ref_type IN ('whatsapp','whatsapp_contact')",
                           (task_id,)).fetchall():
        v, quando = str(row[0] or "").strip(), _p11_utc_ms(row[1])
        if not v or quando is None:
            continue
        d = re.sub(r"\\D", "", v)
        for chat in ([v] + ([d + "@s.whatsapp.net"] if "@" not in v and 10 <= len(d) <= 15 else [])):
            chats[chat] = min(chats.get(chat, quando), quando)
    return chats


def _p11_norm(texto):
    import unicodedata as _p11_ud
    return "".join(c for c in _p11_ud.normalize("NFKD", str(texto or "").lower()) if not _p11_ud.combining(c))


def _p11_texto_conclui(texto, titulo=""):
    t = _p11_norm(texto)
    if "?" in t or _P11_NEGA.search(t):
        return False
    t = re.sub(r"\\btudo certo\\b", " tudocerto ", re.sub(r"\\bdeu certo\\b", " deucerto ", t))
    toks = re.findall(r"[a-z0-9#]+", t)
    # Palavra do título vale como assunto, nunca como tempo ou promessa (terceira verificação, TESTES_INFRA-1).
    do_titulo = {w for w in re.findall(r"[a-z]+", _p11_norm(titulo)) if len(w) >= 3 and not _P11_NEGA.search(w) and w not in _P11_TEMPO}
    if not toks or not any(w in _P11_AFIRMA for w in toks):
        return False
    return all(w in _P11_AFIRMA or w in _P11_NEUTRAS or w in do_titulo or re.fullmatch(r"#?[0-9]+", w) for w in toks)


def _p11_cita_envio_da_tarefa(w, raw, chat, task_id):
    """A mensagem responde (stanzaId) a uma mensagem que o livro R1 registra como envio da Ísis nesta tarefa, e essa mensagem
    citada está na mesma conversa no coletor."""
    m = re.search(r'"stanzaId"\\s*:\\s*"([A-Za-z0-9_-]{6,64})"', str(raw or ""))
    if not m:
        return False
    stanza = m.group(1)
    import sqlite3 as _p11_sql
    c = _p11_sql.connect("file:" + _P11_R1 + "?mode=ro", uri=True, timeout=5)
    try:
        r = c.execute("SELECT a.task_id FROM receipt_owner o JOIN attempts a ON a.id = o.attempt_id WHERE o.mid = ?", (stanza,)).fetchone()
    finally:
        c.close()
    if not r or int(r[0] or 0) != int(task_id):
        return False
    return w.execute("SELECT 1 FROM messages WHERE message_id = ? AND chat_jid = ? AND direction = 'outbound' LIMIT 1", (stanza, chat)).fetchone() is not None


def _p11_ref_verificavel(con, task_id, ref, _po):
    ref = str(ref or "").strip()
    m = re.fullmatch(r"whatsapp:([1-9][0-9]{0,11})", ref)
    if not m:
        return False
    rid = int(m.group(1))
    try:
        t = con.execute("SELECT created_at, coalesce(title, '') FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if not t:
            return False
        marcos = [_p11_utc_ms(t[0])] + [_p11_utc_ms(r[0]) for r in con.execute(
            "SELECT created_at FROM task_events WHERE task_id = ? AND event_type = 'status_changed'", (task_id,)).fetchall()]
        if any(x is None for x in marcos):
            return False
        # Uso único pelo NÚMERO da mensagem (whatsapp:098765 e " whatsapp:98765" são a mesma prova).
        for (sr,) in con.execute("SELECT source_ref FROM task_events WHERE event_type = 'status_changed' AND source_ref LIKE '%whatsapp:%'").fetchall():
            u = re.search(r"whatsapp:\\s*([0-9]+)", str(sr or ""), re.ASCII)
            if u and int(u.group(1)) == rid:
                return False
        vinculos = _p11_vinculos_da_tarefa(con, task_id)
        if not _po.source_text(con, {"kind": "whatsapp", "id": rid}, {task_id}, set(vinculos)):
            return False
        w = _po.ro(_po.WA)
        try:
            r = w.execute("SELECT ts_ms, chat_jid, coalesce(nullif(transcript,''), content, ''), coalesce(raw_json,''), direction FROM messages WHERE id = ?",
                          (rid,)).fetchone()
            if not r or r[1] not in vinculos or str(r[1]).endswith("@g.us") or r[4] != "inbound":
                return False
            if not (int(r[0]) > max(marcos) and int(r[0]) > vinculos[r[1]]):
                return False
            if not _p11_texto_conclui(r[2], t[1]):
                return False
            return _p11_cita_envio_da_tarefa(w, r[3], r[1], task_id)
        finally:
            w.close()
    except Exception:
        return False


def _p11_fonte_dos_portoes(con, task_id, payload, request, old_status, _po):
    fonte = _po.norm(payload.source)
    if fonte not in _P11_DECLARADAS:
        return payload.source
    if fonte == "painel-web" and request is not None:
        try:
            from sessoes_mod import sessao_da_requisicao as _p11_sessao
            if _p11_sessao(request):
                return payload.source
        except Exception:
            pass
    if _p11_ref_verificavel(con, task_id, payload.source_ref, _po):
        return fonte + ":declarada"
    con.execute(
        "INSERT INTO task_events (task_id, event_type, old_status, new_status, note, source, source_ref) VALUES (?, 'completion_review_required', ?, ?, ?, ?, ?)",
        (task_id, old_status, payload.status,
         ("Conclusão por fonte declarada sem referência verificável; tarefa preservada para revisão. Nota: " + str(payload.note or ""))[:1500],
         payload.source, payload.source_ref))
    con.commit()
    raise HTTPException(status_code=409, detail="REVISAO_CONCLUSAO: conclusão por fonte declarada exige source_ref verificável (whatsapp:<id> recebido do contato da tarefa depois da última mudança de status) ou confirmação do Valmont no painel. Nada foi alterado.")


@app.patch("/tasks/{task_id}/status")
def update_status(task_id: int, payload: TaskStatusUpdate, request: Request = None):
'''),
    ('''            import isis_prontidao_operacional as _po
            try:
                _pending_gates = _po.block_close(con, task_id, payload.source)
''', '''            import isis_prontidao_operacional as _po
            _gate_source = _p11_fonte_dos_portoes(con, task_id, payload, request, old_status, _po)
            try:
                _pending_gates = _po.block_close(con, task_id, _gate_source)
'''),
    ('''            _continuity_pending = _continuity_close(con, task_id, payload.source)
''', '''            _continuity_pending = _continuity_close(con, task_id, _gate_source)
'''),
]


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def aplicar(pasta, verificar=False):
    f = Path(pasta) / ALVO
    s = f.read_text(encoding="utf-8")
    if MARCA in s:
        return {"arquivo": str(f), "estado": "ja_aplicado", "sha256": sha(f)}
    if sha(f) != SHA_ORIGINAL:
        return {"arquivo": str(f), "estado": "recusado_original_diverge", "sha256": sha(f)}
    for antes, _depois in HUNKS:
        if s.count(antes) != 1:
            return {"arquivo": str(f), "estado": "recusado_ancora", "ancora": antes[:80], "ocorrencias": s.count(antes)}
    novo = s
    for antes, depois in HUNKS:
        novo = novo.replace(antes, depois, 1)
    compile(novo, str(f), "exec")
    if verificar:
        return {"arquivo": str(f), "estado": "aplicavel"}
    shutil.copy2(f, str(f) + BAK)
    f.write_text(novo, encoding="utf-8")
    return {"arquivo": str(f), "estado": "aplicado", "sha256_antes": SHA_ORIGINAL, "sha256_depois": sha(f), "backup": str(f) + BAK}


def reverter(pasta):
    f = Path(pasta) / ALVO
    b = Path(str(f) + BAK)
    if not b.exists():
        return {"arquivo": str(f), "estado": "sem_backup", "sha256": sha(f)}
    if sha(b) != SHA_ORIGINAL:
        return {"arquivo": str(f), "estado": "backup_diverge_do_original", "sha256_backup": sha(b)}
    shutil.copy2(b, f)
    b.unlink()
    return {"arquivo": str(f), "estado": "revertido", "sha256": sha(f), "confere_original": sha(f) == SHA_ORIGINAL}


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--dir", required=True)
    a.add_argument("--reverter", action="store_true")
    a.add_argument("--verificar", action="store_true")
    o = a.parse_args()
    r = reverter(o.dir) if o.reverter else aplicar(o.dir, o.verificar)
    print(json.dumps(r, ensure_ascii=False, indent=1))
    return 0 if r["estado"] in ("aplicado", "ja_aplicado", "aplicavel", "revertido") else 2


if __name__ == "__main__":
    sys.exit(main())
