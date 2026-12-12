"""OCR local (Tesseract CLI) com CONSENSO de leituras independentes.

Cada imagem é lida em variantes (escala x binarização). Tokens são alinhados por
posição; um token com dígitos só é 'consenso' quando >=2 variantes leem o mesmo
texto no mesmo lugar. Leitura única ou conflitante fica 'inconclusiva' e o campo
correspondente NUNCA é aceito em silêncio. Confiança do OCR é só indicador.

Também gera um bloco 'Rótulo: valor' para telas/formulários (rótulo acima ou à
esquerda do valor), consumido pelo extrator de campos.
"""
import io
import os
import re
import subprocess
from collections import Counter

from PIL import Image, ImageOps

from . import textnorm as tn

VERSION = "ocr-cons-1.1.0"

LABELS = [
    "favorecido / fornecedor", "favorecido", "fornecedor", "beneficiario", "pagador", "vencimento",
    "valor da conta", "valor do documento", "valor pago", "valor total", "valor", "categoria",
    "previsao de pagamento", "data de pagamento", "data do pagamento", "conta corrente", "nota fiscal",
    "data de emissao", "data de registro", "projeto", "observacoes", "historico", "descricao", "cnpj",
    "documento", "data", "total",
]


def _env(threads):
    return {"OMP_THREAD_LIMIT": str(threads), "PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8"}


def tesseract_tsv(img, threads=2, psm=6, timeout=120, lang="por+eng"):
    b = io.BytesIO()
    img.save(b, format="PNG")
    r = subprocess.run(["/usr/bin/tesseract", "stdin", "stdout", "-l", lang, "--psm", str(psm), "tsv"],
                       input=b.getvalue(), capture_output=True, timeout=timeout, env=_env(threads))
    words = []
    for ln in r.stdout.decode("utf-8", "replace").splitlines()[1:]:
        p = ln.split("\t")
        if len(p) != 12 or not p[11].strip():
            continue
        try:
            conf = float(p[10])
        except ValueError:
            conf = -1
        words.append({"block": int(p[2]), "par": int(p[3]), "line": int(p[4]), "x": int(p[6]), "y": int(p[7]),
                      "w": int(p[8]), "h": int(p[9]), "conf": conf, "text": p[11].strip()})
    return words


def _otsu(gray):
    hist = gray.histogram()
    total = sum(hist)
    sum_all = sum(i * h for i, h in enumerate(hist))
    wb = sb = 0
    best, thr = 0, 128
    for t in range(256):
        wb += hist[t]
        if wb == 0:
            continue
        wf = total - wb
        if wf == 0:
            break
        sb += t * hist[t]
        mb, mf = sb / wb, (sum_all - sb) / wf
        between = wb * wf * (mb - mf) ** 2
        if between > best:
            best, thr = between, t
    return thr


def variants_for(im, max_pixels=12_000_000):
    g = ImageOps.exif_transpose(im).convert("L")
    L = max(g.size)
    scales = [1, 2] if L <= 1600 else ([1, 1.5] if L <= 2600 else [1])
    out = []
    for s in scales:
        if g.width * g.height * s * s > max_pixels:
            continue
        gs = g if s == 1 else g.resize((int(g.width * s), int(g.height * s)), Image.LANCZOS)
        thr = _otsu(gs)
        out.append((f"g{s}", s, gs))
        out.append((f"b{s}", s, gs.point(lambda x, t=thr: 255 if x > t else 0)))
    if len(out) < 2:  # imagem enorme: ao menos duas leituras na escala 1
        out = [("g1", 1, g), ("b1", 1, g.point(lambda x, t=_otsu(g): 255 if x > t else 0))]
    return out


def _norm_tok(t):
    t = t.strip("|[](){}\"'«»~—-_:;,")
    return t


def _iou(a, b):
    ax0, ay0, ax1, ay1 = a
    bx0, by0, bx1, by1 = b
    ix = max(0, min(ax1, bx1) - max(ax0, bx0))
    iy = max(0, min(ay1, by1) - max(ay0, by0))
    inter = ix * iy
    ua = (ax1 - ax0) * (ay1 - ay0) + (bx1 - bx0) * (by1 - by0) - inter
    return inter / ua if ua > 0 else 0


def read_image(path, threads=2, timeout=120, max_pixels=12_000_000):
    im = Image.open(path)
    im.load()
    if im.width * im.height > max_pixels * 4:
        raise ValueError("imagem acima do limite de pixels")
    runs = []
    for name, s, img in variants_for(im, max_pixels):
        ws = tesseract_tsv(img, threads=threads, timeout=timeout)
        for w in ws:
            w["box"] = (w["x"] / s, w["y"] / s, (w["x"] + w["w"]) / s, (w["y"] + w["h"]) / s)
            w["variant"] = name
        mean = sum(max(w["conf"], 0) for w in ws) / len(ws) if ws else 0
        runs.append({"name": name, "words": ws, "mean_conf": mean})
    return consensus(runs, im.size)


def consensus(runs, size):
    runs = [r for r in runs if r["words"]]
    if not runs:
        return {"text": "", "quality": [], "kv": [], "mean_conf": 0, "variants": 0, "status": "sem_texto"}
    ref = max(runs, key=lambda r: (r["mean_conf"] * min(len(r["words"]), 400)))
    lines = {}
    for w in ref["words"]:
        readings = [(_norm_tok(w["text"]), w["variant"], w["conf"])]
        for r in runs:
            if r is ref:
                continue
            best, bi = None, 0.25
            for o in r["words"]:
                v = _iou(w["box"], o["box"])
                if v > bi:
                    best, bi = o, v
            if best is not None:
                readings.append((_norm_tok(best["text"]), r["name"], best["conf"]))
        cnt = Counter(t for t, _, _ in readings if t)
        top, n = (cnt.most_common(1)[0] if cnt else ("", 0))
        has_digit = bool(re.search(r"\d", " ".join(t for t, _, _ in readings)))
        if n >= 2:
            status, text = "consenso", top
        elif len(cnt) >= 2:
            status, text = "conflito", _norm_tok(w["text"])
        else:
            status, text = "leitura_unica", _norm_tok(w["text"])
        # dígitos: se a referência discorda do consenso, vale o consenso (registrado)
        w2 = dict(w, ctext=text or w["text"], cstatus=status, digit=has_digit,
                  readings=[t for t, _, _ in readings])
        lines.setdefault((w["block"], w["par"], w["line"]), []).append(w2)
    ordered = sorted(lines.values(), key=lambda ws: (min(x["box"][1] for x in ws), min(x["box"][0] for x in ws)))
    text_lines, quality, pos = [], [], 0
    line_objs = []
    for ws in ordered:
        ws.sort(key=lambda x: x["box"][0])
        parts = []
        for w in ws:
            tok = w["ctext"]
            start = pos + sum(len(p) + 1 for p in parts)
            parts.append(tok)
            if w["digit"]:
                quality.append([start, start + len(tok), w["cstatus"], w["readings"]])
        line = " ".join(parts)
        text_lines.append(line)
        line_objs.append(ws)
        pos += len(line) + 1
    text = "\n".join(text_lines)
    kv_lines, kv_quality = _kv(line_objs)
    if kv_lines:
        base = len(text) + 1 + len("[campos lidos por posição]\n")
        text = text + "\n[campos lidos por posição]\n" + "\n".join(kv_lines)
        for s, e, st, rd in kv_quality:
            quality.append([base + s, base + e, st, rd])
    mean = sum(max(w["conf"], 0) for w in ref["words"]) / len(ref["words"])
    return {"text": text, "quality": quality, "mean_conf": round(mean, 1), "variants": len(runs),
            "reference_variant": ref["name"], "status": "ok" if len(text.strip()) >= 3 else "sem_texto"}


def _kv(line_objs):
    """Rótulo acima (mesma coluna) ou à direita na mesma linha -> 'Rótulo: valor'."""
    out, qual, pos = [], [], 0
    norm_lines = []
    for ws in line_objs:
        toks = [tn.norm(w["ctext"]) for w in ws]
        norm_lines.append(toks)
    used = set()
    for li, ws in enumerate(line_objs):
        toks = norm_lines[li]
        found = []
        i = 0
        while i < len(toks):
            hit = None
            for lab in LABELS:
                lt = lab.split()
                if toks[i:i + len(lt)] == lt:
                    hit = lab
                    break
            if hit:
                n = len(hit.split())
                found.append((hit, i, i + n))
                i += n
            else:
                i += 1
        if not found:
            continue
        for k, (lab, a, b) in enumerate(found):
            x0 = ws[a]["box"][0] - 6
            x1 = ws[found[k + 1][1]]["box"][0] - 2 if k + 1 < len(found) else 1e9
            lh = max(w["box"][3] - w["box"][1] for w in ws[a:b]) or 10
            ytop = max(w["box"][3] for w in ws[a:b])
            val = []
            # mesma linha, logo após o rótulo (antes do próximo rótulo)
            same = [w for w in ws[b:(found[k + 1][1] if k + 1 < len(found) else len(ws))]]
            if same and len(found) == 1:
                val = same
            if not val:
                for lj in range(li + 1, min(li + 3, len(line_objs))):
                    cand = [w for w in line_objs[lj]
                            if x0 <= (w["box"][0] + w["box"][2]) / 2 < x1 and w["box"][1] - ytop < 3.2 * lh]
                    cand = [w for w in cand if not any(tn.norm(w["ctext"]) == l for l in ("q", "|", "[e]"))]
                    if cand:
                        val = cand
                        break
            val = [w for w in val if re.search(r"[\w$]", w["ctext"])]
            if not val:
                continue
            key = (lab, id(val[0]))
            if key in used:
                continue
            used.add(key)
            label_txt = " ".join(w["ctext"] for w in ws[a:b])
            line = label_txt + ": "
            for w in val:
                st = len(line)
                line += w["ctext"] + " "
                if w["digit"]:
                    qual.append([pos + st, pos + st + len(w["ctext"]), w["cstatus"], w["readings"]])
            line = line.rstrip()
            out.append(line)
            pos += len(line) + 1
    return out, qual


def span_status(quality, start, end):
    """Pior status entre os tokens com dígitos que cruzam [start,end)."""
    rank = {"consenso": 0, "leitura_unica": 1, "conflito": 2}
    worst = None
    for q in quality or []:
        s, e, st = q[0], q[1], q[2]
        if s < end and e > start:
            if worst is None or rank.get(st, 2) > rank.get(worst, 2):
                worst = st
    return worst
