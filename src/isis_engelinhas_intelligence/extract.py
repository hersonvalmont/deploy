"""Extração local multimodal (sem rede, sem provedores externos).

PDF: texto nativo por página (PyMuPDF); página escaneada -> render + OCR com consenso.
Imagem: OCR com consenso (ocr.py). Áudio: Whisper Small local, CPU, caminho explícito
do peso, sem download e sem fallback. XLSX: openpyxl read_only/data_only (fórmulas
não são executadas). CSV/DOCX: parsers da biblioteca padrão.

Fila com tentativas limitadas e atraso progressivo; falha vira pendência
rastreável. Cobertura registrada página a página.
"""
import csv
import io
import json
import os
import re
import time
import zipfile
from datetime import datetime, timedelta, timezone

from . import config, db, ocr, textnorm as tn

PDF_VERSION = "pdf-1.1.0"
XLSX_VERSION = "xlsx-1.1.0"
AUDIO_VERSION = "whisper-small-cpu-1.1.0"
MSG_VERSION = "msg-1.1.0"

_WHISPER = None


def _mem_available_mb():
    try:
        with open("/proc/meminfo") as f:
            for ln in f:
                if ln.startswith("MemAvailable:"):
                    return int(ln.split()[1]) // 1024
    except OSError:
        pass
    return 10 ** 6


def resources_ok(cfg):
    lim = cfg["limites"]
    la = os.getloadavg()[0]
    mem = _mem_available_mb()
    return (la <= lim["pausa_loadavg"] and mem >= lim["pausa_mem_disponivel_mb"]), {"loadavg": round(la, 2), "mem_mb": mem}


# ------------------------------------------------------------------ PDF
def extract_pdf(path, cfg):
    import fitz  # PyMuPDF (local)
    lim = cfg["limites"]
    if os.path.getsize(path) > lim["pdf_max_bytes"]:
        return [], {"status": "parcial", "motivo": "arquivo acima do limite de bytes"}
    doc = fitz.open(path)
    if doc.needs_pass:
        return [], {"status": "falha", "motivo": "PDF protegido por senha (não é aberto)"}
    n = doc.page_count
    pages, cov = [], []
    # texto nativo com layout (pdftotext/poppler local): mantém 'Rótulo: valor' na mesma linha
    import subprocess
    try:
        lay = subprocess.run(["/usr/bin/pdftotext", "-layout", "-l", str(lim["pdf_max_paginas"]), path, "-"],
                             capture_output=True, timeout=120).stdout.decode("utf-8", "replace").split("\f")
    except Exception:
        lay = []
    for i in range(min(n, lim["pdf_max_paginas"])):
        pg = doc.load_page(i)
        txt = lay[i] if i < len(lay) and lay[i].strip() else (pg.get_text("text") or "")
        txt = tn.fix_mojibake("\n".join(l.rstrip() for l in txt.splitlines() if l.strip()))
        if len(re.sub(r"\s", "", txt)) >= 40:
            pages.append({"page": i + 1, "method": "pdf_nativo", "text": txt, "conf": None, "status": "extraida", "quality": []})
            cov.append({"pagina": i + 1, "metodo": "nativo", "status": "extraida"})
            continue
        pix = pg.get_pixmap(matrix=fitz.Matrix(300 / 72, 300 / 72), colorspace=fitz.csGRAY)
        from PIL import Image
        img = Image.frombytes("L", (pix.width, pix.height), pix.samples)
        thr = ocr._otsu(img)
        runs = []
        for name, im in (("g1", img), ("b1", img.point(lambda x, t=thr: 255 if x > t else 0))):
            ws = ocr.tesseract_tsv(im, threads=lim["ocr_threads"], timeout=lim["timeout_ocr_s"])
            for w in ws:
                w["box"] = (w["x"], w["y"], w["x"] + w["w"], w["y"] + w["h"])
                w["variant"] = name
            runs.append({"name": name, "words": ws,
                         "mean_conf": (sum(max(w["conf"], 0) for w in ws) / len(ws)) if ws else 0})
        r = ocr.consensus(runs, img.size)
        st = "extraida" if r["status"] == "ok" else "sem_texto"
        pages.append({"page": i + 1, "method": "pdf_ocr", "text": r["text"], "conf": r["mean_conf"], "status": st,
                      "quality": r["quality"]})
        cov.append({"pagina": i + 1, "metodo": "ocr_consenso", "status": st, "conf_media": r["mean_conf"]})
    status = "extraida" if n <= lim["pdf_max_paginas"] else "parcial"
    motivo = None if status == "extraida" else f"processadas {lim['pdf_max_paginas']} de {n} páginas"
    return pages, {"status": status, "motivo": motivo, "paginas_total": n, "paginas": cov}


# ------------------------------------------------------------------ imagem
def extract_image(path, cfg):
    lim = cfg["limites"]
    r = ocr.read_image(path, threads=lim["ocr_threads"], timeout=lim["timeout_ocr_s"], max_pixels=lim["imagem_max_pixels"])
    if r["status"] != "ok" or len(re.sub(r"\W", "", r["text"])) < 6:
        return [{"page": 1, "method": "ocr", "text": r["text"], "conf": r["mean_conf"], "status": "sem_texto",
                 "quality": r["quality"]}], {"status": "sem_texto",
                                             "motivo": "imagem sem texto legível: conteúdo visual não textual NÃO interpretado (lacuna)"}
    return [{"page": 1, "method": "ocr", "text": r["text"], "conf": r["mean_conf"], "status": "extraida",
             "quality": r["quality"]}], {"status": "extraida", "variantes": r["variants"], "conf_media": r["mean_conf"],
                                         "variante_referencia": r.get("reference_variant")}


# ------------------------------------------------------------------ áudio
def _whisper(cfg):
    global _WHISPER
    if _WHISPER is None:
        if not os.path.isfile(config.WHISPER_MODEL):
            raise RuntimeError("peso Whisper local ausente; sem download automático")
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        import torch
        import whisper
        torch.set_num_threads(cfg["limites"]["whisper_threads"])
        _WHISPER = whisper.load_model(config.WHISPER_MODEL, device="cpu")  # caminho explícito: não baixa nada
    return _WHISPER


def extract_audio(path, cfg):
    m = _whisper(cfg)
    t0 = time.time()
    r = m.transcribe(path, language="pt", fp16=False, temperature=0.0, condition_on_previous_text=False,
                     verbose=None)
    txt = (r.get("text") or "").strip()
    st = "extraida" if txt else "sem_texto"
    return [{"page": 1, "method": "whisper_local", "text": txt, "conf": None, "status": st, "quality": []}], \
        {"status": st, "segundos_processamento": round(time.time() - t0, 2), "modelo": "whisper small (local)",
         "aviso": "valores, datas, nomes, negações e autorizações vindos de áudio são CANDIDATOS"}


# ------------------------------------------------------------------ planilhas
def _cell(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "sim" if v else "não"
    if isinstance(v, (int,)) and not isinstance(v, bool):
        return str(v)
    if isinstance(v, float):
        s = f"{v:,.2f}"
        return s.replace(",", "X").replace(".", ",").replace("X", ".")
    if hasattr(v, "strftime"):
        return v.strftime("%d/%m/%Y")
    return re.sub(r"\s+", " ", str(v)).strip()


def extract_xlsx(path, cfg):
    import openpyxl
    lim = cfg["limites"]
    with zipfile.ZipFile(path) as z:
        if any(n.lower().endswith("vbaproject.bin") for n in z.namelist()):
            return [], {"status": "falha", "motivo": "planilha com macro: não é aberta"}
        if sum(i.file_size for i in z.infolist()) > 200 * 1024 * 1024:
            return [], {"status": "falha", "motivo": "conteúdo descompactado acima do limite (proteção)"}
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)  # data_only: valores cacheados, fórmula não roda
    pages, cov = [], []
    HEAD = re.compile(r"(?i)^(valor|total|saldo|fornecedor|favorecido|cliente|vencimento|previs|data|categoria|descri|"
                      r"hist[oó]rico|situa|nf|nota|documento|projeto|observa|conta)")
    for si, ws in enumerate(wb.worksheets[:lim["xlsx_max_abas"]]):
        lines, n, trunc, header = [], 0, False, None
        for row in ws.iter_rows(values_only=True):
            n += 1
            if n > lim["xlsx_max_linhas_por_aba"]:
                trunc = True
                break
            raw = list(row)
            cells = [_cell(v) for v in raw]
            if not any(cells):
                continue
            if header is None and n <= 15 and sum(1 for c in cells if c and HEAD.match(c)) >= 3:
                header = cells
                lines.append(" | ".join(c for c in cells if c))
                continue
            if header:
                parts = []
                for h, v, c in zip(header + [""] * max(0, len(cells) - len(header)), raw, cells):
                    if c == "":
                        continue
                    if h and re.match(r"(?i)(valor|total|saldo)", h) and isinstance(v, (int, float)) and not isinstance(v, bool):
                        c = _cell(float(v))  # coluna monetária: 2 casas, formato BR
                    parts.append(f"{h}: {c}" if h else c)
                lines.append(" | ".join(parts))
            else:
                lines.append(" | ".join(c for c in cells if c != ""))
        txt = f"[aba: {ws.title}]\n" + "\n".join(lines)
        st = "parcial" if trunc else "extraida"
        pages.append({"page": si + 1, "method": "xlsx", "text": txt, "conf": None, "status": st, "quality": []})
        cov.append({"aba": ws.title, "linhas": min(n, lim["xlsx_max_linhas_por_aba"]), "status": st})
    wb.close()
    total_abas = len(wb.sheetnames)
    st = "parcial" if (total_abas > lim["xlsx_max_abas"] or any(c["status"] == "parcial" for c in cov)) else "extraida"
    return pages, {"status": st, "abas": cov, "abas_total": total_abas,
                   "aviso": "fórmulas não executadas; valores são os cacheados no arquivo"}


def extract_csv(path, cfg):
    with open(path, "rb") as f:
        raw = f.read(20 * 1024 * 1024)
    txt = raw.decode("utf-8", "replace") if b"\xc3" in raw[:5000] else raw.decode("latin-1", "replace")
    try:
        dialect = csv.Sniffer().sniff(txt[:5000], delimiters=";,\t|")
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.reader(io.StringIO(txt), dialect))
    lines = [" | ".join(c.strip() for c in r if c.strip()) for r in rows[:20000]]
    return [{"page": 1, "method": "csv", "text": "\n".join(l for l in lines if l), "conf": None, "status": "extraida",
             "quality": []}], {"status": "extraida", "linhas": len(rows)}


def extract_docx(path, cfg):
    with zipfile.ZipFile(path) as z:
        info = z.getinfo("word/document.xml")
        if info.file_size > 30 * 1024 * 1024:
            return [], {"status": "falha", "motivo": "document.xml acima do limite"}
        xml = z.read("word/document.xml").decode("utf-8", "replace")
    paras = re.findall(r"<w:p[ >].*?</w:p>", xml, flags=re.S)
    lines = [re.sub(r"<[^>]+>", "", re.sub(r"<w:tab/>", "\t", p)) for p in paras]
    txt = "\n".join(l for l in lines if l.strip())
    return [{"page": 1, "method": "docx", "text": txt, "conf": None, "status": "extraida", "quality": []}], \
        {"status": "extraida"}


EXTRACTORS = {"pdf": extract_pdf, "image": extract_image, "audio": extract_audio, "xlsx": extract_xlsx,
              "csv": extract_csv, "docx": extract_docx}
METHOD_VERSION = {"pdf": PDF_VERSION, "image": ocr.VERSION, "audio": AUDIO_VERSION, "xlsx": XLSX_VERSION,
                  "csv": XLSX_VERSION, "docx": XLSX_VERSION}


def _occurrences(c, doc_id):
    return c.execute("""SELECT o.source_message_id, o.path, sm.available_at_utc, sm.scope FROM document_occurrence o
                        JOIN source_message sm ON sm.id=o.source_message_id
                        WHERE o.document_id=? AND o.availability IN ('disponivel','alterado')""", (doc_id,)).fetchall()


def _write_units(c, doc_id, kind, pages, now):
    """Uma unidade de texto por ocorrência (mensagem) e página; disponibilidade = da mensagem."""
    mv = METHOD_VERSION[kind]
    unit_kind = "transcricao_local" if kind == "audio" else "documento"
    for occ in _occurrences(c, doc_id):
        for p in pages:
            if not (p["text"] or "").strip():
                continue
            c.execute("""INSERT INTO text_unit(scope, source_message_id, document_id, page_no, unit_kind, method, method_version,
                         text, quality, available_at_utc, created_utc) VALUES(?,?,?,?,?,?,?,?,?,?,?)
                         ON CONFLICT(source_message_id, unit_kind, page_no, method_version) DO UPDATE SET text=excluded.text,
                         quality=excluded.quality, document_id=excluded.document_id""",
                      (occ["scope"], occ["source_message_id"], doc_id, p["page"], unit_kind, p["method"], mv, p["text"],
                       json.dumps(p.get("quality") or [], ensure_ascii=False), occ["available_at_utc"], now))


def process_queue(c, cfg, kinds=None, limit=None, deadline_s=None, log=None, doc_ids=None):
    """Processa a fila (uma mídia por vez). Retorna estatísticas. Nunca chama rede."""
    lim = cfg["limites"]
    limit = limit or lim["lote_extracao"]
    t_start = time.time()
    stats = {"processados": 0, "ok": 0, "sem_texto": 0, "parcial": 0, "falha": 0, "adiado": 0, "pausa_recursos": None}
    now_dt = datetime.now(timezone.utc)
    q = """SELECT q.id, q.document_id, q.kind, q.attempts, d.sha256 FROM extraction_queue q JOIN source_document d ON d.id=q.document_id
           WHERE q.state IN ('pendente','reprocessar') AND (q.next_attempt_utc IS NULL OR q.next_attempt_utc<=?)"""
    args = [now_dt.strftime("%Y-%m-%dT%H:%M:%SZ")]
    if kinds:
        q += " AND q.kind IN (%s)" % ",".join("?" * len(kinds))
        args += list(kinds)
    if doc_ids:
        q += " AND q.document_id IN (%s)" % ",".join("?" * len(doc_ids))
        args += list(doc_ids)
    q += " ORDER BY q.priority, q.id LIMIT ?"
    args.append(limit)
    for item in c.execute(q, args).fetchall():
        if deadline_s and time.time() - t_start > deadline_s:
            break
        ok, res = resources_ok(cfg)
        if not ok:
            stats["pausa_recursos"] = res
            break
        occ = c.execute("SELECT path FROM document_occurrence WHERE document_id=? AND availability IN ('disponivel','alterado')"
                        " AND path IS NOT NULL LIMIT 1", (item["document_id"],)).fetchone()
        now = db.now_utc()
        stats["processados"] += 1
        if not occ or not os.path.exists(occ["path"]) or not config.media_permitida(occ["path"]):
            c.execute("UPDATE extraction_queue SET state='falha', last_error=?, updated_utc=? WHERE id=?",
                      ("arquivo indisponível no momento da extração", now, item["id"]))
            c.execute("UPDATE source_document SET read_status='ausente', read_reason=?, updated_utc=? WHERE id=?",
                      ("arquivo indisponível no momento da extração", now, item["document_id"]))
            stats["falha"] += 1
            c.commit()
            continue
        fn = EXTRACTORS.get(item["kind"])
        try:
            from .ingest import _sha256
            if _sha256(occ["path"]) != item["sha256"]:
                raise RuntimeError("hash do arquivo mudou desde o inventário (alterado): reinventariar")
            pages, cov = fn(occ["path"], cfg)
            for p in pages:
                c.execute("""INSERT INTO document_page(document_id, page_no, method, text, char_count, mean_conf, status, detail_json)
                             VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(document_id, page_no, method) DO UPDATE SET text=excluded.text,
                             char_count=excluded.char_count, mean_conf=excluded.mean_conf, status=excluded.status,
                             detail_json=excluded.detail_json""",
                          (item["document_id"], p["page"], p["method"], p["text"], len(p["text"] or ""), p["conf"], p["status"],
                           json.dumps({"quality": p.get("quality") or []}, ensure_ascii=False)))
            _write_units(c, item["document_id"], item["kind"], pages, now)
            st = cov.get("status", "extraida")
            c.execute("UPDATE source_document SET read_status=?, read_reason=?, coverage_json=?, extractor_version=?, attempts=attempts+1,"
                      " pages=COALESCE(?, pages), updated_utc=? WHERE id=?",
                      (st, cov.get("motivo"), json.dumps(cov, ensure_ascii=False), METHOD_VERSION[item["kind"]],
                       cov.get("paginas_total"), now, item["document_id"]))
            c.execute("UPDATE extraction_queue SET state=?, attempts=attempts+1, last_error=NULL, updated_utc=? WHERE id=?",
                      ("ok" if st in ("extraida", "sem_texto") else ("parcial" if st == "parcial" else "falha"), now, item["id"]))
            key = {"extraida": "ok", "sem_texto": "sem_texto", "parcial": "parcial"}.get(st, "falha")
            stats[key] += 1
        except Exception as e:  # falha local: pendência rastreável, sem fallback externo
            att = item["attempts"] + 1
            final = att >= lim["tentativas_max"]
            nxt = (now_dt + timedelta(minutes=5 * (2 ** att))).strftime("%Y-%m-%dT%H:%M:%SZ")
            err = f"{type(e).__name__}: {str(e)[:300]}"
            c.execute("UPDATE extraction_queue SET state=?, attempts=?, next_attempt_utc=?, last_error=?, updated_utc=? WHERE id=?",
                      ("falha" if final else "pendente", att, None if final else nxt, err, now, item["id"]))
            c.execute("UPDATE source_document SET read_status=?, read_reason=?, attempts=?, updated_utc=? WHERE id=?",
                      ("falha" if final else "pendente", err, att, now, item["document_id"]))
            stats["falha" if final else "adiado"] += 1
            if log:
                log(f"falha doc {item['document_id']}: {err}")
        c.commit()
    return stats


# ------------------------------------------------------------------ unidades de texto das mensagens
def build_message_units(c, scope):
    """Texto da mensagem, legenda citada e transcrição preexistente viram unidades de texto."""
    now = db.now_utc()
    n = 0
    for r in c.execute("""SELECT id, text_original, transcript_preexisting, quoted_text, available_at_utc, mentions
                          FROM source_message WHERE scope=? AND origin_state='presente'""", (scope,)).fetchall():
        units = []
        txt = r["text_original"] or ""
        try:
            for m in json.loads(r["mentions"] or "[]"):
                if m.get("nome"):
                    txt = txt.replace("@" + m["id"], "@" + m["nome"])
        except ValueError:
            pass
        if txt.strip():
            units.append(("mensagem", "texto", txt))
        if r["transcript_preexisting"]:
            units.append(("transcricao_preexistente", "coletor", r["transcript_preexisting"]))
        for kind, method, text in units:
            cur = c.execute("""INSERT INTO text_unit(scope, source_message_id, document_id, page_no, unit_kind, method, method_version,
                               text, quality, available_at_utc, created_utc) VALUES(?,?,NULL,0,?,?,?,?,?,?,?)
                               ON CONFLICT(source_message_id, unit_kind, page_no, method_version) DO NOTHING""",
                            (scope, r["id"], kind, method, MSG_VERSION, text, "[]", r["available_at_utc"], now))
            n += cur.rowcount
    c.commit()
    return n
