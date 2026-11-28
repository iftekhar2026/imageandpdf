"""Headless self-test used by CI on the compiled EXE:  PDF_Image_Toolbox_Professional.exe --selftest --selftest-out result.txt
Add --selftest-bg to also run the local AI background removal (needs the model installed or bundled)."""
import hashlib, io, os, sys, tempfile, time, traceback
from pathlib import Path


def run(argv):
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    out_path = argv[argv.index("--selftest-out") + 1] if "--selftest-out" in argv else None
    lines, failed = [], []

    def log(s):
        lines.append(s)
        if sys.stdout:
            try: print(s)
            except Exception: pass

    def check(name, fn):
        t = time.time()
        try:
            r = fn(); log(f"PASS  {name}" + (f"  [{r}]" if r else "") + f"  ({time.time()-t:.1f}s)")
        except Exception:
            failed.append(name); log(f"FAIL  {name}\n" + traceback.format_exc())

    from PIL import Image, ImageDraw
    from .core import batch, bgmodel, config, imageops as ops
    tmp = Path(tempfile.mkdtemp(prefix="pit_selftest_"))
    # Bangla + space filename on purpose
    src = tmp / "ছবি টেস্ট ১.png"
    im = Image.new("RGB", (900, 600), (210, 230, 255)); d = ImageDraw.Draw(im)
    d.ellipse((300, 100, 600, 500), fill=(190, 70, 50)); d.rectangle((0, 520, 900, 600), fill=(30, 90, 30))
    for i in range(0, 900, 7): d.line((i, 0, 900 - i, 600), fill=(i % 255, 120, 200))
    im.save(src); h0 = hashlib.md5(src.read_bytes()).hexdigest()

    def web_assets():
        for f in ("bg.html", "bg.bundle.js"):
            assert (config.web_dir() / f).is_file(), f"missing web asset {f}"
        return f"web_dir={config.web_dir()}"

    def formats():
        base = ops.load_image(src)
        for f in ("JPG", "JPEG", "PNG", "WEBP", "BMP", "TIFF", "GIF", "ICO"):
            data = ops.encode(base, f); Image.open(io.BytesIO(data)).load()
        rgba = base.convert("RGBA"); rgba.putpixel((0, 0), (0, 0, 0, 0))
        assert Image.open(io.BytesIO(ops.encode(rgba, "PNG"))).mode == "RGBA"
        assert Image.open(io.BytesIO(ops.encode(rgba, "WEBP"))).mode == "RGBA"

    def target_size():
        base = ops.load_image(src)
        for fmt, kb in (("JPEG", 40), ("WEBP", 30), ("PNG", 150)):
            data, info = ops.fit_to_size(base, fmt, kb * 1024)
            assert info["achieved"] and len(data) <= kb * 1024, (fmt, len(data), info)
        j = ops.encode(base, "JPEG", quality=70); p, _ = ops.pad_to_size(j, "JPEG", len(j) + 50000); Image.open(io.BytesIO(p)).load()
        assert abs(len(p) - len(j) - 50000) <= 4
        n = ops.encode(base, "PNG"); p, _ = ops.pad_to_size(n, "PNG", len(n) + 50000); Image.open(io.BytesIO(p)).load()

    def transforms():
        base = ops.load_image(src)
        r = ops.apply_ops(base, [("rot", 90), ("flip", "h"), ("free", 12.5, None), ("persp", [(.1, .1), (.9, .1), (.9, .9), (.1, .9)])])
        assert r.mode == "RGBA" and r.width > 100
        assert ops.apply_edits(base, dict(ops.EDIT_DEFAULTS, brightness=20, contrast=10, saturation=-30, sharpness=20, exposure=10, blur=1, filter="Sepia", auto=True)).size == base.size
        assert ops.upscale(base, 2).width == 1800

    def background_compose():
        base = ops.load_image(src).convert("RGBA"); sub = base.copy(); a = Image.new("L", base.size, 0)
        ImageDraw.Draw(a).ellipse((300, 100, 600, 500), fill=255); sub.putalpha(a)
        for h, e in (("#FFFFFF", (255, 255, 255)), ("#007BFF", (0, 123, 255)), ("#003399", (0, 51, 153))):
            c = ops.composite(sub, "color", ops.hex_to_rgb(h)); assert c.getpixel((5, 5))[:3] == e
            assert c.getpixel((450, 300))[:3] == base.getpixel((450, 300))[:3], "subject pixels must be preserved"
        assert ops.composite(sub, "transparent").getpixel((5, 5))[3] == 0
        assert ops.composite(sub, "image", bg_image=Image.new("RGB", (50, 50), (1, 2, 3)), fit="fill").getpixel((5, 5))[:3] == (1, 2, 3)
        assert ops.composite(sub, "blur", original=base, blur=5).getpixel((5, 5))[3] == 255

    def batch_ops():
        files = []
        for i, nm in enumerate(("ছবি এক.png", "photo two.png", "ছবি তিন.png")):
            p = tmp / nm
            if not p.exists(): p.write_bytes(src.read_bytes())
            files.append(p)
        out = tmp / "out"; out.mkdir()
        cases = {"Compress": dict(format="JPEG", mode="quality", quality=70, keep_exif=True),
                 "Resize": dict(mode="percent", percent=50, w=1, h=1, keep_ratio=True, format="PNG", quality=90, dpi=300, keep_exif=True),
                 "Convert format": dict(format="WEBP", quality=80, keep_exif=True),
                 "Rotate / Flip": dict(angle=90, flip_h=True, flip_v=False, quality=90, keep_exif=True)}
        for op, o in cases.items():
            for f in files:
                r = batch.run_item(op, f, out, o); assert r.is_file() and r.stat().st_size > 0
        assert len(list(out.iterdir())) == 12, "outputs must never overwrite each other"
        assert hashlib.md5(src.read_bytes()).hexdigest() == h0, "original was modified!"

    def gui():
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])
        from .ui.main_window import MainWindow
        w = MainWindow(); w.show(); rep, can = (lambda *a: None), (lambda: False)
        pg = w.image_page
        for name in ("Compress", "Resize", "Crop", "Convert", "Rotate / Flip", "Editor", "Size Controller"):
            t = pg.items[name]; assert t.load(str(src)), name
            if name == "Rotate / Flip": t._add(("rot", 90)); t._free()
            if name == "Crop":
                t.preset.setCurrentIndex(1); t.rot.slider.setValue(10); t._rot()
            if name == "Compress": t.mode.setCurrentIndex(1); t.target.setValue(60)
            if name == "Size Controller": t.target.setValue(500)          # increase path
            r = t.process(rep, can); assert r.img is not None, name
            if name == "Compress": assert len(r.data) <= 60 * 1024, len(r.data)
            if name == "Size Controller": assert abs(len(r.data) - 500 * 1024) < 4096, len(r.data)
            if name == "Crop": assert (r.img.width, r.img.height) == (413, 531), r.img.size
        t = pg.items["Editor"]; t._set("brightness", 25); t._commit(); t._step(-1); t._step(1)
        for tab in (w.ai_page.enhance,):
            tab.load(str(src)); assert tab.process(rep, can).img is not None
        ed = w.ai_page.editor; base = ops.load_image(src); sub = base.convert("RGBA"); a = Image.new("L", base.size, 0)
        ImageDraw.Draw(a).ellipse((300, 100, 600, 500), fill=255); sub.putalpha(a); ed.set_subject(base, sub)
        ed.cp._commit((0, 51, 153), True); ed.refresh()
        return "all tabs processed"

    pdf_src = None
    check("web assets present", web_assets)
    check("encode all formats + transparency", formats)
    check("target size / increase size", target_size)
    check("rotate, flip, perspective, edits, upscale", transforms)
    check("solid / image / blur background compositing", background_compose)
    check("batch ops (Bangla names, no overwrite, original untouched)", batch_ops)
    check("GUI tabs (offscreen)", gui)
    from . import selftest_pdf
    try: pdf_src = selftest_pdf.register(check, tmp, log)
    except Exception: failed.append("pdf setup"); log("FAIL  PDF setup\n" + traceback.format_exc())
    if pdf_src is not None:
        from PySide6.QtWidgets import QApplication
        _app = QApplication.instance() or QApplication([])
        from .ui.main_window import MainWindow
        _w = MainWindow(); _w.show()
        selftest_pdf.gui_tests(check, pdf_src, tmp, _w, _app.processEvents)

    if "--selftest-bg" in argv:
        def bg():
            from PySide6.QtWidgets import QApplication
            from PySide6.QtCore import QTimer
            app = QApplication.instance() or QApplication([])
            if not bgmodel.installed_models(): raise RuntimeError("AI model not installed/bundled")
            from .core.bgservice import service
            from .ui.ai_tools import finish_bg, prepare_bg_input
            base = ops.load_image(src); s = service(); box = {}
            s.finished.connect(lambda j, d: (box.update(ok=d), app.quit())); s.failed.connect(lambda j, m: (box.update(err=m), app.quit()))
            model = os.environ.get("PIT_TEST_MODEL") or bgmodel.installed_models()[0]; s.submit(prepare_bg_input(base), model)
            QTimer.singleShot(420000, app.quit); app.exec()
            if "err" in box: raise RuntimeError(box["err"])
            assert "ok" in box, "timeout"
            sub = finish_bg(base, box["ok"]); lo, hi = sub.getchannel("A").getextrema()
            assert lo < 30 and hi > 225, f"mask looks empty: {lo},{hi}"
            return f"model={model}, alpha range {lo}-{hi}"
        check("local AI background removal (@imgly/background-removal)", bg)

    log("RESULT: " + ("ALL PASSED" if not failed else "FAILED: " + ", ".join(failed)))
    if out_path:
        try: Path(out_path).write_text("\n".join(lines), encoding="utf-8")
        except Exception: pass
    return 1 if failed else 0
