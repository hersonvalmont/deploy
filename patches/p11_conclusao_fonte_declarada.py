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
  task_event também não vale (repetiria a brecha da fonte declarada). Limite: um processo local com acesso de escrita ao banco
  do coletor ainda forjaria a mensagem; o patch não cria autenticação no uvicorn;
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
# criação da tarefa, à última mudança de status e ao vínculo, e de uso único (anexo não vale: a mesma API sem autenticação o
# grava); sem isso a tarefa é preservada, grava-se completion_review_required e a resposta é 409.
_P11_DECLARADAS = {"painel-web", "chatgpt-isis-context-bridge"}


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
    for row in con.execute("SELECT ref_value, created_at FROM task_context_refs WHERE task_id = ? AND ref_type IN ('whatsapp','whatsapp_contact','whatsapp_group')",
                           (task_id,)).fetchall():
        v, quando = str(row[0] or "").strip(), _p11_utc_ms(row[1])
        if not v or quando is None:
            continue
        d = re.sub(r"\\D", "", v)
        for chat in ([v] + ([d + "@s.whatsapp.net"] if "@" not in v and 10 <= len(d) <= 15 else [])):
            chats[chat] = min(chats.get(chat, quando), quando)
    return chats


def _p11_ref_verificavel(con, task_id, ref, _po):
    ref = str(ref or "").strip()
    m = re.fullmatch(r"whatsapp:(\\d{1,12})", ref)
    if not m:
        return False
    rid = int(m.group(1))
    try:
        t = con.execute("SELECT created_at FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if not t:
            return False
        marcos = [_p11_utc_ms(t[0])] + [_p11_utc_ms(r[0]) for r in con.execute(
            "SELECT created_at FROM task_events WHERE task_id = ? AND event_type = 'status_changed'", (task_id,)).fetchall()]
        if any(x is None for x in marcos):
            return False
        if con.execute("SELECT 1 FROM task_events WHERE event_type = 'status_changed' AND source_ref = ? LIMIT 1", (ref,)).fetchone():
            return False  # uso único: a mesma mensagem não prova duas conclusões
        vinculos = _p11_vinculos_da_tarefa(con, task_id)
        if not _po.source_text(con, {"kind": "whatsapp", "id": rid}, {task_id}, set(vinculos)):
            return False
        w = _po.ro(_po.WA)
        try:
            r = w.execute("SELECT ts_ms, chat_jid FROM messages WHERE id = ?", (rid,)).fetchone()
        finally:
            w.close()
        if not r or r[1] not in vinculos:
            return False
        return int(r[0]) > max(marcos) and int(r[0]) > vinculos[r[1]]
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
