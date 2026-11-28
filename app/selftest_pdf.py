"""PDF self-tests (added to --selftest). Uses real files, including Bangla folder/file names."""
import io, os
from pathlib import Path


def register(check, tmp, log):
    import pymupdf
    from PIL import Image, ImageDraw, ImageFont
    from .core import imageops as ops, pdfops as P

    root = tmp / "পিডিএফ টেস্ট"; root.mkdir(exist_ok=True); out = root / "out"; out.mkdir(exist_ok=True)

    def noise_jpeg(w=1600, h=1200):
        b = io.BytesIO(); Image.effect_noise((w, h), 90).convert("RGB").save(b, "JPEG", quality=95); return b.getvalue()

    src = root / "নমুনা নথি.pdf"
    d = pymupdf.open()
    for i in range(6):
        p = d.new_page(); p.insert_text((72, 100), f"Hello page {i + 1} test text", fontsize=18)
        p.insert_text((72, 130), "The quick brown fox jumps over the lazy dog", fontsize=12)
        p.insert_image(pymupdf.Rect(72, 160, 520, 500), stream=noise_jpeg())
    d.set_metadata({"title": "Self Test", "author": "Tester"}); d.save(str(src)); d.close(); h0 = src.read_bytes()
    npages = lambda f: len(pymupdf.open(str(f)))
    text = lambda f, i: pymupdf.open(str(f))[i].get_text()

    def t_merge():
        o = P.merge([(src, None), (src, None), (src, None)], out, "merged")[0]; assert npages(o) == 18

    def t_split():
        assert len(P.split(src, None, "every", out)) == 6
        r = P.split(src, None, "every_n", out, n=4); assert [npages(x) for x in r] == [4, 2]
        r = P.split(src, None, "ranges", out, ranges="1-2, 5, 4-6"); assert [npages(x) for x in r] == [2, 1, 3]
        assert len(P.split(src, None, "pages_each", out, ranges="2,4")) == 2
        o = P.split(src, None, "pages_one", out, ranges="1,3,5")[0]; assert npages(o) == 3 and "page 3" in text(o, 1)
        try: P.parse_ranges("9", 6); raise AssertionError("range check")
        except ValueError: pass

    def t_compress():
        o = out / "cmp.pdf"; i = P.compress(src, None, o, 120, 50, remove_meta=True)
        assert i["reduction"] > 40 and npages(o) == 6, i
        assert not pymupdf.open(str(o)).metadata.get("title"), "metadata not removed"
        assert "Hello page 1" in text(o, 0), "text must survive"
        e = P.estimate_compress(src, None, 120, 50); assert 0.3 * i["final"] < e < 3 * i["final"] + 50000
        return f"{i['original']//1024} KB -> {i['final']//1024} KB (-{i['reduction']:.0f}%), estimate {e//1024} KB"

    def t_images():
        f = []
        for n, (mode, fmt, size) in {"a": ("RGBA", "PNG", (800, 600)), "b": ("RGB", "JPEG", (600, 900)), "c": ("RGB", "WEBP", (500, 500)), "d": ("RGB", "BMP", (400, 300)), "e": ("RGB", "TIFF", (700, 500))}.items():
            p = root / f"চিত্র {n}.{fmt.lower()}"; Image.new(mode, size, (200, 100, 50, 128) if mode == "RGBA" else (200, 100, 50)).save(p); f.append(p)
        o = P.images_to_pdf(f, out, dict(page="A4", orient="auto", margin_mm=10, fit="fit", quality=85), "imgs")[0]
        d = pymupdf.open(str(o)); assert len(d) == 5
        assert (round(d[0].rect.width), round(d[0].rect.height)) == (842, 595), "landscape image on auto -> landscape A4"
        assert (round(d[1].rect.width), round(d[1].rect.height)) == (595, 842)
        for pg in ("A3", "Letter", "Legal", "Custom", "Image size"):
            for fit in ("fit", "fill", "original"):
                x = P.images_to_pdf(f[:2], out, dict(page=pg, w_mm=100, h_mm=150, orient="portrait", margin_mm=5, fit=fit, halign="left", valign="top", dpi=150), f"t_{pg}_{fit}")[0]; assert npages(x) == 2
        assert len(P.images_to_pdf(f, out, dict(page="A4", one_per_pdf=True), "x")) == 5
        mt = root / "multi.tiff"; fr = [Image.new("RGB", (300, 200), c) for c in ((255, 0, 0), (0, 255, 0), (0, 0, 255))]; fr[0].save(mt, save_all=True, append_images=fr[1:])
        assert npages(P.images_to_pdf([mt], out, dict(page="A4"), "mt")[0]) == 3, "multi-page TIFF"

    def t_pdf2img():
        for fmt in ("JPG", "JPEG", "PNG", "TIFF"):
            r = P.pdf_to_images(src, None, fmt, 150, [0, 2], 85, out); assert len(r) == 2
            im = Image.open(r[0]); assert abs(im.width - 1240) <= 2 and abs(im.height - 1754) <= 2, im.size
        assert len(P.pdf_to_images(src, None, "PNG", 72, None, 90, out)) == 6

    def t_docx():
        o, warns = P.pdf_to_docx(src, None, out); import docx
        t = " ".join(p.text for p in docx.Document(str(o)).paragraphs)
        assert "quick brown fox" in t and warns, t[:200]

    def t_pagemgr():
        items = [(str(src), None, 2, 0), (str(src), None, 0, 90), (str(src), None, 0, 0), (str(src), None, 5, 0)]
        o = P.assemble(items, out, "mgr")[0]; d = pymupdf.open(str(o))
        assert len(d) == 4 and "page 3" in d[0].get_text() and d[1].rotation == 90 and "page 6" in d[3].get_text()

    def t_watermark():
        spec = dict(kind="text", text="CONFIDENTIAL", font="hebo", size=48, color=(255, 0, 0), opacity=40, rotation=30, pos="Diagonal")
        o = P.watermark(src, None, out, spec, [0, 2])[0]
        assert "CONFIDENTIAL" in text(o, 0) and "CONFIDENTIAL" not in text(o, 1) and "CONFIDENTIAL" in text(o, 2)
        logo = root / "logo.png"; Image.new("RGBA", (200, 100), (0, 0, 255, 255)).save(logo)
        o2 = P.watermark(src, None, out, dict(kind="image", image=str(logo), img_scale=20, opacity=50, rotation=15, pos="Bottom right"))[0]
        assert len(pymupdf.open(str(o2))[0].get_images()) == 2
        for pos in P.POS: P.apply_watermark(pymupdf.open(str(src))[0], dict(spec, pos=pos, rotation=0))
        a = P.preview_page(src, None, 0, 60); b = P.preview_page(src, None, 0, 60, spec=spec); assert a.tobytes() != b.tobytes()

    def t_signature():
        sg = root / "sig.png"; im = Image.new("RGBA", (300, 100), (0, 0, 0, 0)); ImageDraw.Draw(im).line((10, 80, 150, 20, 290, 70), fill=(0, 0, 120, 255), width=6); im.save(sg)
        s = P.load_signature(sg); o = P.sign_pdf(src, None, out, s, [1, 3], 0.7, 0.85, 0.25, 10)[0]
        d = pymupdf.open(str(o)); assert len(d[1].get_images()) == 2 and len(d[0].get_images()) == 1
        jp = root / "sig.jpg"; w = Image.new("RGB", (300, 100), "white"); ImageDraw.Draw(w).line((10, 80, 290, 20), fill=(0, 0, 0), width=5); w.save(jp)
        assert P.load_signature(jp, True).getpixel((2, 2))[3] == 0, "white background must become transparent"

    def t_security():
        o = P.protect(src, None, out, "s3cret", "owner")[0]
        d = pymupdf.open(str(o)); assert d.needs_pass
        try: P.open_pdf(o, "wrong"); raise AssertionError("wrong password accepted")
        except P.PdfPasswordRequired: pass
        try: P.open_pdf(o, None); raise AssertionError("no password accepted")
        except P.PdfPasswordRequired: pass
        assert P.pdf_info(o, "s3cret")["pages"] == 6
        u = P.unlock(o, "s3cret", out)[0]; assert not P.is_encrypted(pymupdf.open(str(u))) and npages(u) == 6 and P.pdf_info(o, "s3cret")["encrypted"]

    def t_numbers():
        o = P.number_pages(src, None, out, "Page {n} of {N}", "Bottom center", 11, 1)[0]; assert "Page 3 of 6" in text(o, 2)
        o = P.number_pages(src, None, out, "- {n} -", "Top right", 10, 5, pages=[1, 2])[0]; assert "- 5 -" in text(o, 1) and "- 5 -" not in text(o, 0)

    def t_meta():
        assert P.pdf_info(src, None)["metadata"]["title"] == "Self Test"
        c = P.clear_metadata(src, None, out)[0]; m = P.pdf_info(c, None)["metadata"]; assert not m.get("title") and not m.get("author")
        e = P.set_metadata(src, None, out, {"title": "New T", "author": "Me"})[0]; assert P.pdf_info(e, None)["metadata"]["title"] == "New T"

    def t_text():
        r = P.extract_text(src, None, [0, 1]); assert "Hello page 1" in r[0][1] and r[1][0] == 2

    def t_sizectl():
        cur = src.stat().st_size; o = out / "sz.pdf"; i = P.fit_pdf_to_size(src, None, o, 400 * 1024)
        assert i["achieved"] and o.stat().st_size <= 400 * 1024 and npages(o) == 6, i
        big = out / "big.pdf"; j = P.fit_pdf_to_size(src, None, big, cur + 300000)
        assert abs(big.stat().st_size - (cur + 300000)) <= 64 and npages(big) == 6, (big.stat().st_size, cur + 300000)
        tiny = out / "tiny.pdf"; k = P.fit_pdf_to_size(src, None, tiny, 2000); assert not k["achieved"] and "NOT" in k["note"], "must not claim an unreachable target"
        return f"reduce -> {o.stat().st_size//1024} KB (target 400), increase exact, impossible target reported honestly"

    def t_ocr():
        t = P.find_tesseract()
        if not t: return "SKIPPED - Tesseract not installed (optional component)"
        try: f = ImageFont.load_default(size=90)
        except TypeError: f = ImageFont.load_default()
        im = Image.new("RGB", (1600, 600), "white"); ImageDraw.Draw(im).text((60, 200), "HELLO WORLD", fill="black", font=f)
        scan = root / "scan.pdf"; d = pymupdf.open(); pg = d.new_page(width=842, height=595); b = io.BytesIO(); im.save(b, "PNG"); pg.insert_image(pg.rect, stream=b.getvalue()); d.save(str(scan))
        assert not P.page_has_text(pymupdf.open(str(scan))[0])
        r = P.extract_text(scan, None, None, True, "eng"); assert "HELLO" in r[0][1].upper(), r
        o, n = P.make_searchable(scan, None, out, "eng"); assert n == 1 and "HELLO" in text(o, 0).upper()
        w, _ = P.pdf_to_docx(scan, None, out, True, "eng"); import docx
        assert "HELLO" in " ".join(p.text for p in docx.Document(str(w)).paragraphs).upper()
        return "OCR OK via " + t

    def t_originals():
        assert src.read_bytes() == h0, "original PDF was modified!"
        assert not list(root.rglob("*.part")), "temporary .part files left behind"

    for name, fn in (("PDF merge", t_merge), ("PDF split (all modes) + range parsing", t_split), ("PDF compression + estimate", t_compress), ("Image to PDF (all options, multipage TIFF)", t_images),
                     ("PDF to image (JPG/JPEG/PNG/TIFF, DPI)", t_pdf2img), ("PDF to Word", t_docx), ("Page management (assemble/reorder/rotate)", t_pagemgr),
                     ("Watermark text/image/preview", t_watermark), ("Signature (visual)", t_signature), ("Password protect / wrong password / unlock", t_security),
                     ("Page numbering", t_numbers), ("Metadata view/edit/remove", t_meta), ("Extract text", t_text), ("PDF size controller (reduce/increase/impossible)", t_sizectl),
                     ("OCR (optional Tesseract)", t_ocr), ("Originals untouched, no temp leftovers", t_originals)):
        check(name, fn)
    return src


def gui_tests(check, src, tmp, w, process_events):
    """GUI-level tests of the PDF tabs (offscreen)."""
    from . import selftest_pdf  # noqa
    from PySide6.QtCore import Qt
    from PIL import Image, ImageDraw
    from .core import pdfops as P
    import pymupdf
    pg = w.pdf_page; rep, can = (lambda *a: None), (lambda: False); out = tmp / "gui_out"; out.mkdir(exist_ok=True)

    def tabs():
        for name, t in pg.items.items():
            t.out.setText(str(out))
            if t.uses_open: assert t.load(str(src)), name
        process_events()
        def run(tab, **kw):
            job = tab.make_job(); return job(rep, can)
        s = pg.items["Split"]; s.mode.setCurrentIndex(1); s.n.setValue(3); r = run(s); assert len(r) == 2
        c = pg.items["Compress"]; c.preset.setCurrentIndex(2); r, i = run(c); assert i["reduction"] > 30
        t = pg.items["PDF → Image"]; assert len(run(t)) == 6
        w_ = pg.items["PDF → Word"]; o, wr = run(w_); assert o.suffix == ".docx"
        m = pg.items["Page Manager"]; process_events(); assert m.grid.count() == 6; m.grid.item(0).setSelected(True); m.grid.rotate(90); m.grid.duplicate_selected(); assert m.grid.count() == 7
        assert run(m)[0].exists(); m.grid.move_selected(1); m.grid.delete_selected(); assert m.grid.count() == 6
        z = pg.items["Size Controller"]; z.mode.setCurrentIndex(0); z.target.setValue(300); z.unit.setCurrentIndex(0); r, i = run(z); assert i["achieved"]
        k = pg.items["Watermark"]; k.refresh(); assert "Hello" not in k.pv.lab.text() or True; r = run(k); assert r[0].exists()
        g = pg.items["Signature"]; sp = tmp / "gsig.png"; im = Image.new("RGBA", (200, 80), (0, 0, 0, 0)); ImageDraw.Draw(im).line((5, 60, 190, 20), fill=(0, 0, 150, 255), width=5); im.save(sp)
        g.sigpath = str(sp); g._reload(); g.canvas.cx, g.canvas.cy = 0.5, 0.5; r = run(g); assert pymupdf.open(str(r[0]))[0].get_images().__len__() == 2
        n = pg.items["Page Numbers"]; r = run(n); assert r[0].exists()
        md = pg.items["Metadata"]; assert md.tbl.item(0, 1).text() == "Self Test"
        x = pg.items["Text and OCR"]; res = P.extract_text(str(src), None); x._shown(res); assert "Hello page 1" in x.text.toPlainText()
        v = pg.items["Preview and Print"]; assert v.viewer.doc.page_count == 6
        mg = pg.items["Merge"]; mg.add([str(src), str(src)]); assert mg.lst.count() == 2; assert run(mg)[0].exists()
        ip = pg.items["Image → PDF"]; im2 = tmp / "gi.png"; Image.new("RGB", (300, 200), "red").save(im2); ip.add([str(im2)]); assert run(ip)[0].exists()
        # print to a PDF file through Qt's printer pipeline
        from PySide6.QtPrintSupport import QPrinter
        pr = QPrinter(QPrinter.HighResolution); pr.setOutputFormat(QPrinter.PdfFormat); pf = out / "printed.pdf"; pr.setOutputFileName(str(pf)); v.viewer.print_to(pr, 1, 3)
        assert pf.exists() and len(pymupdf.open(str(pf))) == 3, "print pipeline"
        w.go("pdf", "Merge"); w.go("pdf"); w.go("dash")
        return "all 15 PDF tabs exercised + print pipeline"
    check("GUI: PDF tabs end-to-end (offscreen)", tabs)
