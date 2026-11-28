"""All PDF logic (PyMuPDF + Pillow + optional Tesseract CLI + pdf2docx). No Qt imports. Everything is local."""
import io, logging, math, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path

try:
    import pymupdf
except ImportError:                      # older PyMuPDF
    import fitz as pymupdf
from PIL import Image, ImageOps, ImageSequence

from . import config, imageops as ops

CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


class PdfPasswordRequired(Exception):
    pass


# ---------------------------------------------------------------- open / info / ranges
def open_pdf(path, password=None):
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"File not found: {p.name}")
    if p.suffix.lower() != ".pdf":
        raise ValueError(f"Not a PDF file: {p.name}")
    try:
        doc = pymupdf.open(str(p))
    except Exception as e:
        raise ValueError(f"Cannot open '{p.name}': {e}")
    if doc.needs_pass:
        if not password or not doc.authenticate(password):
            doc.close()
            raise PdfPasswordRequired(p.name if not password else f"Wrong password for {p.name}")
    return doc


def is_encrypted(doc):
    """True if the file is password protected (is_encrypted flips to False after authenticate, metadata does not)."""
    return bool(doc.needs_pass or (doc.metadata or {}).get("encryption"))


def pdf_info(path, password=None):
    doc = open_pdf(path, password)
    try:
        pg = doc[0] if doc.page_count else None
        return dict(pages=doc.page_count, size=os.path.getsize(path), encrypted=is_encrypted(doc),
                    metadata=dict(doc.metadata or {}), page_size=(pg.rect.width, pg.rect.height) if pg else (0, 0),
                    has_xmp=bool(doc.xref_xml_metadata()) if hasattr(doc, "xref_xml_metadata") else False,
                    version=(doc.metadata or {}).get("format", ""))
    finally:
        doc.close()


def parse_ranges(text, n, grouped=False):
    """'1-3, 5, 8-' / 'all' / 'odd' / 'even' -> list of 0-based page indices (or list of groups when grouped)."""
    text = (text or "").strip().lower()
    if not text:
        raise ValueError("Enter pages, e.g. 1-3, 5, 8-10")
    groups = []
    for tok in re.split(r"[,\s;]+", text):
        if not tok: continue
        if tok == "all": g = list(range(n))
        elif tok == "odd": g = list(range(0, n, 2))
        elif tok == "even": g = list(range(1, n, 2))
        else:
            m = re.fullmatch(r"(\d*)-(\d*)", tok) or re.fullmatch(r"(\d+)", tok)
            if not m: raise ValueError(f"Cannot understand '{tok}'. Use forms like 3, 2-5, 7-")
            if len(m.groups()) == 1: a = b = int(m.group(1))
            else:
                a = int(m.group(1)) if m.group(1) else 1
                b = int(m.group(2)) if m.group(2) else n
            if a < 1 or b < 1 or a > n or b > n:
                raise ValueError(f"Page range '{tok}' is outside 1–{n}")
            g = list(range(a - 1, b)) if a <= b else list(range(a - 1, b - 2, -1))
        groups.append(g)
    return groups if grouped else [i for g in groups for i in g]


def _save(doc, out, **kw):
    out = Path(out)
    tmp = out.with_name(out.name + ".part")
    doc.save(str(tmp), **kw)
    os.replace(tmp, out)
    return out


def _out(outdir, stem, ext=".pdf"):
    Path(outdir).mkdir(parents=True, exist_ok=True)
    return ops.unique_path(outdir, stem, ext)


SAVE_OPT = dict(garbage=3, deflate=True)


# ---------------------------------------------------------------- merge / split
def merge(items, outdir, name="merged", report=lambda f, t="": None, cancelled=lambda: False):
    """items: [(path, password)]"""
    if len(items) < 2:
        raise ValueError("Add at least two PDF files to merge.")
    new = pymupdf.open()
    for i, (p, pw) in enumerate(items):
        if cancelled(): raise RuntimeError("Cancelled")
        d = open_pdf(p, pw)
        try: new.insert_pdf(d)
        finally: d.close()
        report((i + 1) / len(items), f"Merged {Path(p).name}")
    out = _out(outdir, name)
    _save(new, out, **SAVE_OPT); new.close()
    return [out]


def split(path, pw, mode, outdir, n=1, ranges="", report=lambda f, t="": None, cancelled=lambda: False):
    """mode: every | every_n | ranges (each range own PDF) | pages_each (each listed page own PDF) | pages_one (listed pages -> one PDF)"""
    doc = open_pdf(path, pw); stem = Path(path).stem; total = doc.page_count; outs = []
    try:
        if mode == "every": groups = [[i] for i in range(total)]
        elif mode == "every_n":
            if n < 1: raise ValueError("N must be at least 1")
            groups = [list(range(i, min(i + n, total))) for i in range(0, total, n)]
        elif mode == "ranges": groups = parse_ranges(ranges, total, grouped=True)
        elif mode == "pages_each": groups = [[i] for i in parse_ranges(ranges, total)]
        elif mode == "pages_one": groups = [parse_ranges(ranges, total)]
        else: raise ValueError("Unknown split mode")
        for k, g in enumerate(groups):
            if cancelled(): raise RuntimeError("Cancelled")
            new = pymupdf.open()
            for i in g: new.insert_pdf(doc, from_page=i, to_page=i)
            lab = f"page_{g[0]+1:03d}" if len(g) == 1 else f"pages_{g[0]+1}-{g[-1]+1}"
            if mode == "pages_one": lab = "selected_pages"
            out = _out(outdir, f"{stem}_{lab}")
            _save(new, out, **SAVE_OPT); new.close(); outs.append(out)
            report((k + 1) / len(groups), out.name)
    finally:
        doc.close()
    return outs


# ---------------------------------------------------------------- compression
PRESETS = {"Low": dict(dpi=200, quality=85), "Medium": dict(dpi=150, quality=70), "High": dict(dpi=110, quality=50)}


def _recompress_images(doc, dpi, quality, gray, cancelled, report=lambda f, t="": None):
    done = set()
    for pno in range(doc.page_count):
        if cancelled(): raise RuntimeError("Cancelled")
        page = doc[pno]
        for img in page.get_images(full=True):
            xref, smask = img[0], img[1]
            if xref in done: continue
            done.add(xref)
            if smask: continue                       # keep transparent images untouched (safe)
            try:
                rects = page.get_image_rects(xref)
                info = doc.extract_image(xref)
                if not info or info.get("width", 0) < 48 or info.get("height", 0) < 48: continue
                old = info["image"]; im = Image.open(io.BytesIO(old)); im.load()
                if im.mode in ("1", "P", "PA"): continue
                w, h = im.size
                if rects and dpi:
                    r = rects[0]; cur = w / max(r.width / 72.0, 0.01)
                    scale = min(1.0, dpi / cur) if cur > 0 else 1.0
                else: scale = 1.0
                if scale < 0.98: im = im.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.LANCZOS)
                if gray or im.mode == "L": im = im.convert("L")
                elif im.mode != "RGB": im = im.convert("RGB")
                b = io.BytesIO(); im.save(b, "JPEG", quality=int(quality), optimize=True); new = b.getvalue()
                if len(new) < len(old) * 0.95: page.replace_image(xref, stream=new)
            except Exception:
                continue                                   # never fail the whole file because of one odd image
        report((pno + 1) / doc.page_count, f"Page {pno + 1}/{doc.page_count}")


def compress(path, pw, out, dpi=150, quality=70, gray=False, remove_meta=False, report=lambda f, t="": None, cancelled=lambda: False):
    doc = open_pdf(path, pw)
    try:
        _recompress_images(doc, dpi, quality, gray, cancelled, report)
        if remove_meta: doc.set_metadata({}); doc.del_xml_metadata()
        _save(doc, out, garbage=4, deflate=True, deflate_images=True, deflate_fonts=True, clean=True)
    finally:
        doc.close()
    a, b = os.path.getsize(path), os.path.getsize(out)
    info = dict(original=a, final=b, reduction=(1 - b / a) * 100 if a else 0, kept_original=False)
    if b >= a:                                             # never hand back something bigger than the input
        shutil.copyfile(path, out)
        info.update(final=a, reduction=0.0, kept_original=True)
    return info


def estimate_compress(path, pw, dpi, quality, gray=False, sample_pages=6):
    """Fast estimate: compress an evenly spaced sample of pages and extrapolate (shown as an ESTIMATE)."""
    doc = open_pdf(path, pw)
    try:
        n = doc.page_count; idx = sorted({int(i * (n - 1) / max(sample_pages - 1, 1)) for i in range(min(sample_pages, n))})
        s = pymupdf.open()
        for i in idx: s.insert_pdf(doc, from_page=i, to_page=i)
        before = len(s.tobytes(garbage=4, deflate=True))
        _recompress_images(s, dpi, quality, gray, lambda: False)
        after = len(s.tobytes(garbage=4, deflate=True, deflate_images=True, deflate_fonts=True, clean=True)); s.close()
    finally:
        doc.close()
    return int(os.path.getsize(path) * min(1.0, after / max(before, 1)))


# ---------------------------------------------------------------- PDF size controller
LADDER = [(300, 92), (200, 82), (150, 72), (120, 62), (100, 52), (80, 42), (72, 32), (60, 26), (50, 20)]


def _pad_pdf(src, out, target):
    """Increase size with an unused, uncompressed stream object (valid PDF, no visible change)."""
    def build(n):
        d = pymupdf.open(str(src))
        if n > 0:
            x = d.get_new_xref(); d.update_object(x, "<< >>"); d.update_stream(x, b"\0" * n, new=True, compress=False)
        _save(d, out, garbage=0, deflate=False); d.close(); return os.path.getsize(out)
    base = build(0)
    if base >= target: return base
    n = target - base
    for _ in range(4):
        size = build(n)
        if size == target: break
        n = max(1, n + (target - size))
    return os.path.getsize(out)


def fit_pdf_to_size(path, pw, out, target, report=lambda f, t="": None, cancelled=lambda: False):
    cur = os.path.getsize(path)
    if target >= cur:
        doc = open_pdf(path, pw)                             # decrypt/normalise first
        tmp = config.temp_dir() / "pad_src.pdf"; _save(doc, tmp, garbage=0, deflate=False); doc.close()
        size = _pad_pdf(tmp, out, target)
        return dict(original=cur, final=size, target=target, mode="increase", achieved=abs(size - target) <= 64,
                    note="File was padded with an unused data object. This does NOT improve quality.")
    best, note = None, ""
    for k, (dpi, q) in enumerate(LADDER):
        if cancelled(): raise RuntimeError("Cancelled")
        tmp = config.temp_dir() / f"try_{k}.pdf"
        report(k / len(LADDER), f"Trying {dpi} DPI / quality {q}…")
        compress(path, pw, tmp, dpi=dpi, quality=q)
        size = os.path.getsize(tmp)
        if best is None or size < best[0]: best = (size, tmp, dpi, q)
        if size <= target: best = (size, tmp, dpi, q); break
    size, tmp, dpi, q = best
    shutil.copyfile(tmp, out)
    ok = size <= target
    if not ok: note = "Target NOT reached – this is the smallest result found (text/vector content cannot be shrunk further)."
    return dict(original=cur, final=size, target=target, mode="reduce", achieved=ok, dpi=dpi, quality=q, note=note)


# ---------------------------------------------------------------- image -> PDF
PAGE_MM = {"A4": (210, 297), "A3": (297, 420), "Letter": (215.9, 279.4), "Legal": (215.9, 355.6)}
MM = 72 / 25.4


def _frames(path):
    im = Image.open(path)
    n = getattr(im, "n_frames", 1) if im.format == "TIFF" else 1
    for i in range(n):
        im.seek(i); fr = ImageOps.exif_transpose(im.copy()); fr.load()
        yield fr


def _image_page(doc, im, o):
    alpha = im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info)
    im = im.convert("RGBA") if alpha else im.convert("RGB")
    iw, ih = im.size; dpi = o.get("dpi", 96) or 96; m = o.get("margin_mm", 10) * MM
    iw_pt, ih_pt = iw * 72.0 / dpi, ih * 72.0 / dpi
    if o["page"] == "Image size": pw, ph = iw_pt + 2 * m, ih_pt + 2 * m
    else:
        mm = PAGE_MM.get(o["page"]) or (o.get("w_mm", 210), o.get("h_mm", 297)); pw, ph = mm[0] * MM, mm[1] * MM
        orient = o.get("orient", "auto")
        land = (iw > ih) if orient == "auto" else orient == "landscape"
        if land != (pw > ph): pw, ph = ph, pw
    cw, ch = max(pw - 2 * m, 1), max(ph - 2 * m, 1)
    fit = o.get("fit", "fit")
    if fit == "fill":
        k = max(cw / iw_pt, ch / ih_pt); tw, th = cw / k, ch / k          # visible window in image-pt units
        l = (iw_pt - tw) * {"left": 0, "center": .5, "right": 1}[o.get("halign", "center")]
        t = (ih_pt - th) * {"top": 0, "middle": .5, "bottom": 1}[o.get("valign", "middle")]
        im = im.crop((round(l * iw / iw_pt), round(t * ih / ih_pt), round((l + tw) * iw / iw_pt), round((t + th) * ih / ih_pt)))
        w, h = cw, ch
    else:
        k = min(cw / iw_pt, ch / ih_pt) if fit == "fit" else min(1.0, cw / iw_pt, ch / ih_pt)
        w, h = iw_pt * k, ih_pt * k
    x = m + (cw - w) * {"left": 0, "center": .5, "right": 1}[o.get("halign", "center")]
    y = m + (ch - h) * {"top": 0, "middle": .5, "bottom": 1}[o.get("valign", "middle")]
    b = io.BytesIO()
    if alpha: im.save(b, "PNG", optimize=True)
    else: im.save(b, "JPEG", quality=int(o.get("quality", 90)), optimize=True)
    page = doc.new_page(width=pw, height=ph)
    page.insert_image(pymupdf.Rect(x, y, x + w, y + h), stream=b.getvalue())


def images_to_pdf(files, outdir, o, name="images", report=lambda f, t="": None, cancelled=lambda: False):
    if not files: raise ValueError("Add at least one image.")
    outs, doc = [], None
    for i, f in enumerate(files):
        if cancelled(): raise RuntimeError("Cancelled")
        ops.validate_image(f)
        if o.get("one_per_pdf") or doc is None: doc = pymupdf.open()
        try:
            for fr in _frames(f): _image_page(doc, fr, o)
        except Exception as e:
            raise ValueError(f"Cannot convert '{Path(f).name}': {e}")
        if o.get("one_per_pdf"):
            out = _out(outdir, Path(f).stem); _save(doc, out, **SAVE_OPT); doc.close(); outs.append(out)
        report((i + 1) / len(files), Path(f).name)
    if not o.get("one_per_pdf"):
        out = _out(outdir, name); _save(doc, out, **SAVE_OPT); doc.close(); outs.append(out)
    return outs


# ---------------------------------------------------------------- PDF -> images
def pdf_to_images(path, pw, fmt, dpi, pages, quality, outdir, report=lambda f, t="": None, cancelled=lambda: False):
    fmt = ops.norm_fmt(fmt)
    if fmt not in ("JPEG", "PNG", "TIFF"): raise ValueError("Choose JPG, JPEG, PNG or TIFF")
    doc = open_pdf(path, pw); stem = Path(path).stem; outs = []
    try:
        idx = list(range(doc.page_count)) if pages is None else pages
        for k, i in enumerate(idx):
            if cancelled(): raise RuntimeError("Cancelled")
            page = doc[i]; r = page.rect
            if (r.width * dpi / 72) * (r.height * dpi / 72) > 180_000_000:
                raise ValueError(f"Page {i+1} at {dpi} DPI is too large for memory. Use a lower DPI.")
            pix = page.get_pixmap(dpi=dpi, alpha=False)
            im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples); del pix
            data = ops.encode(im, fmt, quality=quality, dpi=dpi, tiff_comp="tiff_lzw", exif=False); del im
            out = _out(outdir, f"{stem}_page_{i+1:03d}", ops.EXT[fmt]); ops.safe_write(out, data); outs.append(out)
            report((k + 1) / len(idx), out.name)
    finally:
        doc.close()
    return outs


# ---------------------------------------------------------------- OCR (optional Tesseract CLI)
def find_tesseract():
    cand = [config.settings.get("tesseract_path", "")] if hasattr(config, "settings") else []
    cand.append(shutil.which("tesseract") or "")
    for base in (os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                 os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs")):
        cand.append(os.path.join(base, "Tesseract-OCR", "tesseract.exe"))
    for c in cand:
        if c and os.path.isfile(c): return c
    return None


def tesseract_langs():
    t = find_tesseract()
    if not t: return []
    try:
        r = subprocess.run([t, "--list-langs"], capture_output=True, text=True, timeout=30, creationflags=CREATE_NO_WINDOW)
        return [l.strip() for l in (r.stdout + r.stderr).splitlines()[1:] if l.strip() and l.strip() != "osd" and " " not in l.strip()]
    except Exception:
        return []


def _tess(args, cancelled):
    t = find_tesseract()
    if not t: raise RuntimeError("Tesseract OCR is not installed. Install it (see README) or set its path in Settings.")
    p = subprocess.Popen([t] + args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=CREATE_NO_WINDOW)
    while True:
        try:
            out, err = p.communicate(timeout=0.2); break
        except subprocess.TimeoutExpired:
            if cancelled(): p.kill(); raise RuntimeError("Cancelled")
    if p.returncode != 0: raise RuntimeError("Tesseract failed: " + err.decode("utf-8", "replace")[:300])
    return out


def _page_png(page, dpi, tmp):
    pix = page.get_pixmap(dpi=dpi, alpha=False); pix.save(str(tmp)); del pix


def ocr_page_text(page, lang, cancelled, dpi=300):
    tmp = config.temp_dir() / "ocr_page.png"; _page_png(page, dpi, tmp)
    return _tess([str(tmp), "stdout", "-l", lang or "eng"], cancelled).decode("utf-8", "replace").strip()


def page_has_text(page, min_chars=12):
    return len(page.get_text("text").strip()) >= min_chars


def extract_text(path, pw, pages=None, ocr=False, lang="eng", report=lambda f, t="": None, cancelled=lambda: False):
    doc = open_pdf(path, pw); res = []
    try:
        idx = list(range(doc.page_count)) if pages is None else pages
        for k, i in enumerate(idx):
            if cancelled(): raise RuntimeError("Cancelled")
            pg = doc[i]; t = pg.get_text("text")
            if ocr and not page_has_text(pg): t = ocr_page_text(pg, lang, cancelled)
            res.append((i + 1, t)); report((k + 1) / len(idx), f"Page {i+1}")
    finally:
        doc.close()
    return res


def make_searchable(path, pw, outdir, lang="eng", report=lambda f, t="": None, cancelled=lambda: False):
    """OCR pages that have no text layer and keep the others untouched. Output = new PDF."""
    doc = open_pdf(path, pw); new = pymupdf.open(); done = 0
    try:
        for i in range(doc.page_count):
            if cancelled(): raise RuntimeError("Cancelled")
            pg = doc[i]
            if page_has_text(pg): new.insert_pdf(doc, from_page=i, to_page=i)
            else:
                png = config.temp_dir() / "ocr_src.png"; base = config.temp_dir() / "ocr_out"
                _page_png(pg, 300, png)
                _tess([str(png), str(base), "-l", lang or "eng", "pdf"], cancelled)
                part = pymupdf.open(str(base) + ".pdf")
                part[0].set_rotation(0)
                new.insert_pdf(part); part.close(); done += 1
            report((i + 1) / doc.page_count, f"Page {i+1}/{doc.page_count}")
        out = _out(outdir, Path(path).stem + "_searchable"); _save(new, out, **SAVE_OPT)
    finally:
        doc.close(); new.close()
    return out, done


# ---------------------------------------------------------------- PDF -> Word
def pdf_to_docx(path, pw, outdir, ocr=False, lang="eng", report=lambda f, t="": None, cancelled=lambda: False):
    doc = open_pdf(path, pw); n = doc.page_count
    scanned = [i for i in range(n) if not page_has_text(doc[i], 5)]
    warnings = ["Complex layouts (columns, overlapping objects, unusual fonts, forms) may not convert exactly. Always review the Word file."]
    out = _out(outdir, Path(path).stem, ".docx")
    if len(scanned) > n * 0.6:                                         # mostly scanned
        if not ocr: doc.close(); raise ValueError("This PDF looks scanned (no text layer). Tick 'Use OCR' (needs Tesseract) to get editable text.")
        import docx
        d = docx.Document()
        try:
            for k, i in enumerate(range(n)):
                if cancelled(): raise RuntimeError("Cancelled")
                t = doc[i].get_text("text") if i not in scanned else ocr_page_text(doc[i], lang, cancelled)
                for para in re.split(r"\n\s*\n", t): 
                    if para.strip(): d.add_paragraph(" ".join(para.split("\n")))
                if i < n - 1: d.add_page_break()
                report((k + 1) / n, f"OCR page {i+1}/{n}")
        finally: doc.close()
        d.save(str(out)); warnings.append("Scanned PDF: OCR text only (paragraphs); images, tables and formatting are not reproduced.")
        return out, warnings
    doc.close()
    from pdf2docx import Converter
    pat, root = re.compile(r"\((\d+)/(\d+)\) Page"), logging.getLogger()
    class H(logging.Handler):
        def emit(self, rec):
            m = pat.search(rec.getMessage())
            if m: report(0.5 * int(m.group(1)) / int(m.group(2)), f"Converting page {m.group(1)}/{m.group(2)}")
    h, old = H(), root.level; root.addHandler(h); root.setLevel(logging.INFO)
    try:
        cv = Converter(str(path), password=pw or "")
        try: cv.convert(str(out))
        finally: cv.close()
    finally:
        root.removeHandler(h); root.setLevel(old)
    if scanned: warnings.append(f"{len(scanned)} page(s) have no text layer and stay as pictures in the Word file (page numbers: {', '.join(str(i+1) for i in scanned[:15])}).")
    return out, warnings


# ---------------------------------------------------------------- page assembly (page manager)
def assemble(items, outdir, name="edited", report=lambda f, t="": None, cancelled=lambda: False):
    """items: [(path, password, page_index, extra_rotation)] -> new PDF in that order."""
    if not items: raise ValueError("The document has no pages.")
    new, cache = pymupdf.open(), {}
    try:
        for k, (p, pw, i, rot) in enumerate(items):
            if cancelled(): raise RuntimeError("Cancelled")
            if p not in cache: cache[p] = open_pdf(p, pw)
            src = cache[p]; new.insert_pdf(src, from_page=i, to_page=i)
            if rot % 360: new[-1].set_rotation((new[-1].rotation + rot) % 360)
            report((k + 1) / len(items), f"Page {k+1}/{len(items)}")
        out = _out(outdir, name); _save(new, out, **SAVE_OPT)
    finally:
        for d in cache.values(): d.close()
        new.close()
    return [out]


# ---------------------------------------------------------------- watermark
POS = {"Center": (.5, .5), "Top left": (0, 0), "Top center": (.5, 0), "Top right": (1, 0), "Middle left": (0, .5),
       "Middle right": (1, .5), "Bottom left": (0, 1), "Bottom center": (.5, 1), "Bottom right": (1, 1)}
BASE_FONTS = {"Helvetica": "helv", "Helvetica Bold": "hebo", "Times": "tiro", "Times Bold": "tibo", "Courier": "cour"}


def find_unicode_font():
    for p in (r"C:\Windows\Fonts\Nirmala.ttf", r"C:\Windows\Fonts\NirmalaUI.ttf", r"C:\Windows\Fonts\vrinda.ttf", r"C:\Windows\Fonts\arialuni.ttf",
              r"C:\Windows\Fonts\seguisym.ttf", "/usr/share/fonts/truetype/noto/NotoSansBengali-Regular.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        if os.path.isfile(p): return p
    return None


def _anchor(pw, ph, pos, margin, w, h):
    fx, fy = POS[pos]
    return margin + (pw - 2 * margin - w) * fx + w / 2, margin + (ph - 2 * margin - h) * fy + h / 2   # center of the object


def apply_watermark(page, s):
    """s: kind, text, font(name or file path), size, color(r,g,b 0-255), opacity(0-100), rotation(deg, CCW), pos or 'Diagonal', margin(pt),
       image(path), img_scale(% of page width)"""
    pw, ph = page.rect.width, page.rect.height; op = s["opacity"] / 100.0; m = s.get("margin", 36)
    diag = s["pos"] == "Diagonal"
    rot = math.degrees(math.atan2(ph, pw)) if diag else s.get("rotation", 0)   # CCW degrees
    if s["kind"] == "text":
        text = s["text"]
        if not text.strip(): raise ValueError("Enter the watermark text.")
        font = s.get("font", "helv"); fontfile = None
        if font in BASE_FONTS.values() and any(ord(c) > 0x24F for c in text):
            fontfile = find_unicode_font()
            if not fontfile: raise ValueError("The text has non-Latin characters. Choose a custom font file that supports them (e.g. Nirmala UI for Bangla).")
        elif font not in BASE_FONTS.values(): fontfile = font
        if fontfile: f = pymupdf.Font(fontfile=fontfile); tw = f.text_length(text, fontsize=s["size"]); name = "WMF"
        else: tw = pymupdf.get_text_length(text, fontname=font, fontsize=s["size"]); name = font
        th = s["size"]
        cx, cy = (pw / 2, ph / 2) if diag else _anchor(pw, ph, s["pos"], m, abs(tw * math.cos(math.radians(rot))) + th * abs(math.sin(math.radians(rot))),
                                                         abs(tw * math.sin(math.radians(rot))) + th * abs(math.cos(math.radians(rot))))
        pt = pymupdf.Point(cx - tw / 2, cy + th * 0.3)
        col = tuple(c / 255.0 for c in s["color"])
        kw = dict(fontsize=s["size"], fontname=name, color=col, fill_opacity=op, stroke_opacity=op, overlay=True,
                  morph=(pymupdf.Point(cx, cy), pymupdf.Matrix(rot)))
        if fontfile: kw["fontfile"] = fontfile
        page.insert_text(pt, text, **kw)
    else:
        im = Image.open(s["image"]); im = ImageOps.exif_transpose(im).convert("RGBA")
        w = pw * s.get("img_scale", 30) / 100.0; im = im.resize((max(1, int(w * 4)), max(1, int(w * 4 * im.height / im.width))), Image.LANCZOS)   # 4 px/pt
        if rot: im = im.rotate(rot, expand=True, resample=Image.BICUBIC)
        a = im.getchannel("A").point(lambda v: int(v * op)); im.putalpha(a)
        rw, rh = im.width / 4.0, im.height / 4.0
        cx, cy = (pw / 2, ph / 2) if diag else _anchor(pw, ph, s["pos"], m, rw, rh)
        b = io.BytesIO(); im.save(b, "PNG")
        page.insert_image(pymupdf.Rect(cx - rw / 2, cy - rh / 2, cx + rw / 2, cy + rh / 2), stream=b.getvalue(), overlay=True)


def watermark(path, pw, outdir, spec, pages=None, report=lambda f, t="": None, cancelled=lambda: False):
    doc = open_pdf(path, pw)
    try:
        idx = range(doc.page_count) if pages is None else pages
        for k, i in enumerate(idx):
            if cancelled(): raise RuntimeError("Cancelled")
            apply_watermark(doc[i], spec); report((k + 1) / len(idx), f"Page {i+1}")
        out = _out(outdir, Path(path).stem + "_watermarked"); _save(doc, out, **SAVE_OPT)
    finally:
        doc.close()
    return [out]


def preview_page(path, pw, page_index, dpi=80, spec=None, sig=None, numbers=None):
    """Render one page (optionally with watermark / signature applied on a throw-away copy)."""
    doc = open_pdf(path, pw)
    try:
        one = pymupdf.open(); one.insert_pdf(doc, from_page=page_index, to_page=page_index)
        if spec: apply_watermark(one[0], spec)
        if sig: place_signature(one[0], **sig)
        pix = one[0].get_pixmap(dpi=dpi, alpha=False)
        return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    finally:
        doc.close()


# ---------------------------------------------------------------- signature (visual only)
def load_signature(path, white_transparent=True, threshold=235):
    im = ImageOps.exif_transpose(Image.open(path)).convert("RGBA")
    if white_transparent and not ops.real_transparency(im):
        px = im.load()
        a = Image.new("L", im.size, 255); ap = a.load()
        for y in range(im.height):
            for x in range(im.width):
                r, g, b, _ = px[x, y]
                if r >= threshold and g >= threshold and b >= threshold: ap[x, y] = 0
        im.putalpha(a)
    return im


def signature_image(sig, page_w, wfrac, rot):
    """-> RGBA image scaled to the page (1 px = 1 pt unit * scale) and rotated; returns (img, width_pt, height_pt)"""
    w = page_w * wfrac; h = w * sig.height / sig.width
    s = sig.resize((max(1, int(w * 3)), max(1, int(h * 3))), Image.LANCZOS)
    if rot: s = s.rotate(rot, expand=True, resample=Image.BICUBIC)
    return s, s.width / 3.0, s.height / 3.0


def place_signature(page, sig_image, cx, cy, wfrac, rot=0):
    """cx, cy: centre as fractions of the page; wfrac: signature width as fraction of page width; rot degrees CCW."""
    pw, ph = page.rect.width, page.rect.height
    s, w, h = signature_image(sig_image, pw, wfrac, rot)
    b = io.BytesIO(); s.save(b, "PNG")
    x, y = cx * pw, cy * ph
    page.insert_image(pymupdf.Rect(x - w / 2, y - h / 2, x + w / 2, y + h / 2), stream=b.getvalue(), overlay=True)


def sign_pdf(path, pw, outdir, sig_image, pages, cx, cy, wfrac, rot, report=lambda f, t="": None, cancelled=lambda: False):
    doc = open_pdf(path, pw)
    try:
        for k, i in enumerate(pages):
            if cancelled(): raise RuntimeError("Cancelled")
            place_signature(doc[i], sig_image, cx, cy, wfrac, rot); report((k + 1) / len(pages), f"Page {i+1}")
        out = _out(outdir, Path(path).stem + "_signed"); _save(doc, out, **SAVE_OPT)
    finally:
        doc.close()
    return [out]


# ---------------------------------------------------------------- password / numbering / metadata
def protect(path, pw, outdir, user_pw, owner_pw=None, allow_print=True, allow_copy=False, allow_edit=False):
    if not user_pw: raise ValueError("Enter a password.")
    doc = open_pdf(path, pw)
    perm = pymupdf.PDF_PERM_ACCESSIBILITY
    if allow_print: perm |= pymupdf.PDF_PERM_PRINT | pymupdf.PDF_PERM_PRINT_HQ
    if allow_copy: perm |= pymupdf.PDF_PERM_COPY
    if allow_edit: perm |= pymupdf.PDF_PERM_MODIFY | pymupdf.PDF_PERM_ANNOTATE | pymupdf.PDF_PERM_FORM | pymupdf.PDF_PERM_ASSEMBLE
    try:
        out = _out(outdir, Path(path).stem + "_protected")
        _save(doc, out, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw=user_pw, owner_pw=owner_pw or user_pw, permissions=perm, garbage=3, deflate=True)
    finally:
        doc.close()
    return [out]


def unlock(path, pw, outdir):
    """Removes the password from a file you are authorised to open (password must be supplied)."""
    doc = open_pdf(path, pw)
    try:
        if not is_encrypted(doc): raise ValueError("This PDF is not password protected.")
        out = _out(outdir, Path(path).stem + "_unlocked"); _save(doc, out, encryption=pymupdf.PDF_ENCRYPT_NONE, garbage=3, deflate=True)
    finally:
        doc.close()
    return [out]


def number_pages(path, pw, outdir, fmt="Page {n} of {N}", pos="Bottom center", size=11, start=1, pages=None, margin=28, color=(0, 0, 0), font="helv"):
    doc = open_pdf(path, pw)
    try:
        N = doc.page_count; idx = list(range(N)) if pages is None else pages
        for k, i in enumerate(idx):
            pg = doc[i]; text = fmt.replace("{n}", str(start + k)).replace("{N}", str(start + len(idx) - 1))
            tw = pymupdf.get_text_length(text, fontname=font, fontsize=size)
            cx, cy = _anchor(pg.rect.width, pg.rect.height, pos, margin, tw, size)
            pg.insert_text(pymupdf.Point(cx - tw / 2, cy + size * 0.3), text, fontsize=size, fontname=font, color=tuple(c / 255 for c in color), overlay=True)
        out = _out(outdir, Path(path).stem + "_numbered"); _save(doc, out, **SAVE_OPT)
    finally:
        doc.close()
    return [out]


def clear_metadata(path, pw, outdir):
    doc = open_pdf(path, pw)
    try:
        doc.set_metadata({}); doc.del_xml_metadata()
        out = _out(outdir, Path(path).stem + "_clean"); _save(doc, out, garbage=4, deflate=True, clean=True)
    finally:
        doc.close()
    return [out]


def set_metadata(path, pw, outdir, md):
    doc = open_pdf(path, pw)
    try:
        doc.set_metadata({k: v for k, v in md.items() if k in ("title", "author", "subject", "keywords", "creator", "producer")})
        out = _out(outdir, Path(path).stem + "_meta"); _save(doc, out, **SAVE_OPT)
    finally:
        doc.close()
    return [out]
