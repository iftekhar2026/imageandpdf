"""AI Image Tools: background remover (imgly, local), background editor, enhance/upscale, optional generative providers."""
import base64, io, json, os, urllib.request
from pathlib import Path
from urllib.parse import urlparse

from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout,
                               QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea,
                               QTabWidget, QVBoxLayout, QWidget)

from ..core import bgmodel, config, imageops as ops
from ..core.bgservice import service
from ..core.config import settings
from .tooltab import Result, ToolTab
from .widgets import ColorPanel, ComparePanel, Preview, pick_image_files, run_task, slider

QUALITY = [("Balanced (recommended)", "medium"), ("Fast (smaller model)", "small")]


# ------------------------------------------------------------------ helpers shared with batch
def prepare_bg_input(img):
    """Cap the longest side (RAM safety) and encode as JPEG for the local AI engine."""
    im = ops.flatten(img) if img.mode == "RGBA" else img.convert("RGB")
    cap = int(settings.get("bg_max_side", 2500))
    if max(im.size) > cap:
        im = im.copy(); im.thumbnail((cap, cap), Image.LANCZOS)
    return ops.encode(im, "JPEG", quality=95, exif=False)


def finish_bg(original, png_bytes):
    res = Image.open(io.BytesIO(png_bytes)); res.load()
    return ops.apply_mask(original, res.convert("RGBA"))


def ensure_model(parent, model):
    if bgmodel.is_installed(model): return True
    QMessageBox.information(parent, "AI model not installed",
                            "The local background-removal model is not installed yet.\nOpen the installer to download it once; afterwards it works fully offline.")
    ModelDialog(parent).exec()
    return bgmodel.is_installed(model)


# ------------------------------------------------------------------ model installer
class ModelDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent); self.setWindowTitle("AI model manager – background removal"); self.setMinimumWidth(520)
        self.task = None
        v = QVBoxLayout(self)
        t = QLabel("Local AI background removal"); t.setObjectName("h2"); v.addWidget(t)
        self.status = QLabel(); self.status.setWordWrap(True); v.addWidget(self.status)
        info = QLabel("Engine: @imgly/background-removal %s (runs on your CPU, nothing is uploaded).\n"
                      "Download: about 130 MB once, from the official npm registry (registry.npmjs.org), integrity-checked (SHA-512).\n"
                      "Stored in: %s\nAfter installing, the app works fully offline.\n"
                      "Licence: the library and its model data are AGPL-3.0 (commercial licence available from IMG.LY)."
                      % (config.IMGLY_VERSION, config.models_dir())); info.setObjectName("note"); info.setWordWrap(True); v.addWidget(info)
        self.cb = {}
        for k, label in bgmodel.MODELS.items():
            c = QCheckBox(f"{k}: {label}"); c.setChecked(True); self.cb[k] = c; v.addWidget(c)
        self.bar = QProgressBar(); self.bar.setRange(0, 1000); self.bar.hide(); v.addWidget(self.bar)
        self.msg = QLabel(""); self.msg.setObjectName("note"); v.addWidget(self.msg)
        h = QHBoxLayout()
        self.inst = QPushButton("Download and install"); self.inst.setObjectName("primary"); self.inst.clicked.connect(self._install)
        self.inst.setText("Download and install")
        self.rm = QPushButton("Remove installed model"); self.rm.clicked.connect(self._remove)
        self.close_b = QPushButton("Close"); self.close_b.clicked.connect(self._close)
        for b in (self.inst, self.rm, self.close_b): h.addWidget(b)
        v.addLayout(h); self._refresh()

    def _refresh(self):
        have = bgmodel.installed_models()
        src = " (bundled with the app)" if bgmodel.bundled() else ""
        self.status.setText(f"✔ Installed models: {', '.join(have)}{src}. Works offline." if have else "✖ Not installed.")
        self.rm.setEnabled(bool(have) and not bgmodel.bundled())

    def _install(self):
        models = [k for k, c in self.cb.items() if c.isChecked()]
        if not models: return
        self.inst.setEnabled(False); self.bar.show(); self.bar.setValue(0)
        def prog(f, t): self.bar.setValue(int(f * 1000)); self.msg.setText(t)
        def ok(_): self.inst.setEnabled(True); self.msg.setText("Installed."); self._refresh()
        def bad(m): self.inst.setEnabled(True); self.bar.hide(); self.msg.setText(""); QMessageBox.warning(self, "Install failed", m)
        self.task = run_task(self, lambda rep, can: bgmodel.install(models, rep, can), ok, bad, prog)

    def _remove(self):
        if QMessageBox.question(self, "Remove model", "Delete the downloaded model files?") == QMessageBox.Yes:
            bgmodel.remove_installed(); self._refresh()

    def _close(self):
        if self.task and self.task.isRunning(): self.task.cancel()
        self.accept()


# ------------------------------------------------------------------ background remover
class BgRemoverTab(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win, self.src, self.src_path, self.subject, self.jid = win, None, None, None, None
        v = QVBoxLayout(self)
        top = QHBoxLayout()
        self.mstat = QLabel(); top.addWidget(self.mstat, 1)
        self.q = QComboBox(); [self.q.addItem(a, b) for a, b in QUALITY]
        self.q.setCurrentIndex(0 if settings.get("bg_model", "medium") == "medium" else 1)
        top.addWidget(QLabel("Quality")); top.addWidget(self.q)
        mb = QPushButton("Model manager…"); mb.clicked.connect(lambda: (ModelDialog(self).exec(), self.refresh_status())); top.addWidget(mb)
        v.addLayout(top)
        self.cmp = ComparePanel(["Original (drop an image here)", "Transparent result"], drops_first=True)
        self.cmp.views[0].filesDropped.connect(lambda fs: fs and self.load(fs[0])); v.addWidget(self.cmp, 1)
        self.bar = QProgressBar(); self.bar.setRange(0, 1000); self.bar.hide(); self.lab = QLabel(""); self.lab.setObjectName("note")
        v.addWidget(self.bar); v.addWidget(self.lab)
        h = QHBoxLayout()
        self.open_b = QPushButton("Open image…"); self.open_b.clicked.connect(lambda: (lambda f: f and self.load(f[0]))(pick_image_files(self)))
        self.go = QPushButton("Remove background"); self.go.setObjectName("primary"); self.go.clicked.connect(self.remove)
        self.cancel_b = QPushButton("Cancel"); self.cancel_b.clicked.connect(self.cancel); self.cancel_b.hide()
        self.save_b = QPushButton("Save transparent PNG…"); self.save_b.clicked.connect(self.save)
        self.send_b = QPushButton("Edit background →"); self.send_b.clicked.connect(self.send)
        for b in (self.open_b, self.go, self.cancel_b, self.save_b, self.send_b): h.addWidget(b)
        v.addLayout(h)
        s = service(); s.progress.connect(self._prog); s.finished.connect(self._fin); s.failed.connect(self._fail)
        self.refresh_status()

    def refresh_status(self):
        have = bgmodel.installed_models()
        self.mstat.setText(f"AI model: ✔ installed ({', '.join(have)}) · offline ready" if have else "AI model: ✖ not installed – click “Model manager…” to install once")

    def load(self, path):
        try: img = ops.load_image(path)
        except Exception as e: QMessageBox.warning(self, "Cannot open image", str(e)); return
        self.src, self.src_path, self.subject = img, Path(path), None
        self.cmp.set(0, img, f"{Path(path).name} · {img.width}×{img.height}"); self.cmp.set(1, None); settings.add_recent(path, "input"); self.win.note_recent()

    def remove(self):
        if self.src is None: QMessageBox.information(self, "No image", "Open or drop an image first."); return
        model = self.q.currentData(); settings.set("bg_model", model)
        if not ensure_model(self, model): self.refresh_status(); return
        self.refresh_status(); self.go.setEnabled(False); self.cancel_b.show(); self.bar.show(); self.bar.setValue(10); self.lab.setText("Preparing…")
        src = self.src
        run_task(self, lambda r, c: prepare_bg_input(src), lambda data: setattr(self, "jid", service().submit(data, model)),
                 lambda m: self._reset_ui(m))

    def cancel(self):
        service().cancel(self.jid); self._reset_ui("Cancelled.")

    def _reset_ui(self, text=""):
        self.go.setEnabled(True); self.cancel_b.hide(); self.bar.hide(); self.lab.setText(text)

    def _prog(self, jid, f, t):
        if jid == self.jid: self.bar.setValue(int(f * 1000)); self.lab.setText(t)

    def _fail(self, jid, msg):
        if jid == self.jid: self._reset_ui(""); QMessageBox.warning(self, "Background removal failed", msg)

    def _fin(self, jid, data):
        if jid != self.jid: return
        try: self.subject = finish_bg(self.src, data)
        except Exception as e: self._reset_ui(""); QMessageBox.warning(self, "Background removal failed", str(e)); return
        self._reset_ui("Done."); self.cmp.set(1, self.subject, "Transparent PNG (original resolution)")
        self.win.bg_subject, self.win.bg_original = self.subject, self.src

    def save(self):
        if self.subject is None: QMessageBox.information(self, "Nothing to save", "Remove the background first."); return
        stem = (self.src_path.stem if self.src_path else "image") + "_nobg"
        folder = settings.get("output_dir") or str(self.src_path.parent)
        path, _ = QFileDialog.getSaveFileName(self, "Save transparent PNG", str(ops.unique_path(folder, stem, ".png")), "PNG (*.png)")
        if path:
            try: ops.safe_write(path, ops.encode(self.subject, "PNG")); settings.add_recent(path, "output"); self.win.note_recent(); self.lab.setText(f"Saved {Path(path).name}")
            except Exception as e: QMessageBox.warning(self, "Save failed", str(e))

    def send(self):
        if self.subject is None: QMessageBox.information(self, "Nothing to send", "Remove the background first."); return
        self.win.bg_subject, self.win.bg_original = self.subject, self.src
        self.win.ai_page.tabs.setCurrentWidget(self.win.ai_page.editor); self.win.ai_page.editor.use_shared()


# ------------------------------------------------------------------ background editor
class BgEditorTab(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.orig = self.subj = self.p_orig = self.p_subj = self.bg = self.p_bg = None
        self.color, self.jid, self.name = (255, 255, 255), None, "image"
        root = QHBoxLayout(self)
        left = QWidget(); left.setFixedWidth(360); lv = QVBoxLayout(left); lv.setContentsMargins(0, 0, 6, 0)
        b = QHBoxLayout(); ob = QPushButton("Open image…"); ob.clicked.connect(self._open)
        sb = QPushButton("Use last removed"); sb.clicked.connect(self.use_shared); b.addWidget(ob); b.addWidget(sb); lv.addLayout(b)
        self.stat = QLabel("Open a photo (background is removed automatically) or a transparent PNG."); self.stat.setObjectName("note"); self.stat.setWordWrap(True); lv.addWidget(self.stat)
        self.bar = QProgressBar(); self.bar.setRange(0, 1000); self.bar.hide(); lv.addWidget(self.bar)
        sc = QScrollArea(); sc.setWidgetResizable(True); sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff); sc.viewport().setStyleSheet('background: transparent;')
        host = QWidget(); host.setObjectName('scrollhost'); host.setStyleSheet('#scrollhost{background: transparent;}'); hv = QVBoxLayout(host); sc.setWidget(host); lv.addWidget(sc, 1)
        g = QGroupBox("Background"); f = QFormLayout(g); f.setRowWrapPolicy(QFormLayout.WrapLongRows); hv.addWidget(g)
        self.mode = QComboBox(); self.mode.addItems(["Transparent", "Solid colour", "Custom image", "Blurred original"]); self.mode.currentIndexChanged.connect(self.refresh); f.addRow("Export mode", self.mode)
        self.cp = ColorPanel(); self.cp.colorChanged.connect(self._color); f.addRow(self.cp)
        self.opacity = slider(0, 100, 100, on_change=lambda _: self.refresh()); f.addRow("Background opacity", self.opacity)
        self.bright = slider(20, 200, 100, on_change=lambda _: self.refresh()); f.addRow("Background brightness %", self.bright)
        self.blur = slider(0, 50, 0, on_change=lambda _: self.refresh()); f.addRow("Background blur", self.blur)
        g2 = QGroupBox("Custom background image"); f2 = QFormLayout(g2); hv.addWidget(g2)
        bb = QPushButton("Choose background image…"); bb.clicked.connect(self._open_bg); f2.addRow(bb)
        self.fit = QComboBox(); self.fit.addItems(["Fill (cover)", "Fit (contain)", "Stretch"]); self.fit.currentIndexChanged.connect(self.refresh); f2.addRow("Fit", self.fit)
        self.scale = slider(50, 300, 100, on_change=lambda _: self.refresh()); f2.addRow("Scale %", self.scale)
        self.ox = slider(-100, 100, 0, on_change=lambda _: self.refresh()); f2.addRow("Move X %", self.ox)
        self.oy = slider(-100, 100, 0, on_change=lambda _: self.refresh()); f2.addRow("Move Y %", self.oy)
        g3 = QGroupBox("Edge refinement"); f3 = QFormLayout(g3); hv.addWidget(g3)
        self.shrink = slider(0, 6, 0, on_change=lambda _: self.refresh()); f3.addRow("Shrink edge (px)", self.shrink)
        self.feather = slider(0, 6, 0, on_change=lambda _: self.refresh()); f3.addRow("Soften edge (px)", self.feather)
        hv.addStretch()
        e = QHBoxLayout()
        for t, m in (("Transparent PNG", "t"), ("White BG", "w"), ("Current mode", "c")):
            x = QPushButton("Save: " + t); x.clicked.connect(lambda _=False, m=m: self.export(m)); e.addWidget(x)
        lv.addLayout(e)
        root.addWidget(left)
        self.cmp = ComparePanel(["Original", "Transparent background", "Solid colour background", "Custom image / blur background"], cols=2, drops_first=True)
        self.cmp.views[0].filesDropped.connect(lambda fs: fs and self.load(fs[0])); root.addWidget(self.cmp, 1)
        s = service(); s.progress.connect(self._prog); s.finished.connect(self._fin); s.failed.connect(self._fail)

    # --- loading
    def _open(self):
        fs = pick_image_files(self)
        if fs: self.load(fs[0])

    def load(self, path):
        try: img = ops.load_image(path)
        except Exception as e: QMessageBox.warning(self, "Cannot open image", str(e)); return
        self.name = Path(path).stem; settings.add_recent(path, "input"); self.win.note_recent()
        if ops.real_transparency(img): self.set_subject(ops.flatten(img, (200, 200, 200)), img); self.stat.setText("Transparent image loaded."); return
        model = settings.get("bg_model", "medium")
        if not ensure_model(self, model): return
        self.orig = img; self.stat.setText("Removing background…"); self.bar.show()
        run_task(self, lambda r, c: prepare_bg_input(img), lambda d: setattr(self, "jid", service().submit(d, model)), lambda m: QMessageBox.warning(self, "Error", m))

    def use_shared(self):
        if self.win.bg_subject is None: QMessageBox.information(self, "Nothing yet", "Remove a background in the Background Remover tab first."); return
        self.set_subject(self.win.bg_original, self.win.bg_subject)

    def _prog(self, jid, f, t):
        if jid == self.jid: self.bar.setValue(int(f * 1000)); self.stat.setText(t)

    def _fail(self, jid, m):
        if jid == self.jid: self.bar.hide(); self.stat.setText(""); QMessageBox.warning(self, "Background removal failed", m)

    def _fin(self, jid, data):
        if jid != self.jid: return
        self.bar.hide()
        try: sub = finish_bg(self.orig, data)
        except Exception as e: QMessageBox.warning(self, "Background removal failed", str(e)); return
        self.set_subject(self.orig, sub); self.stat.setText("Background removed. Choose a colour or image.")

    def set_subject(self, original, subject):
        self.orig, self.subj = original, subject.convert("RGBA")
        self.p_orig = original.copy(); self.p_orig.thumbnail((800, 800)); self.p_subj = self.subj.copy(); self.p_subj.thumbnail((800, 800))
        self.refresh()

    def _open_bg(self):
        fs = pick_image_files(self)
        if not fs: return
        try: self.bg = ops.load_image(fs[0])
        except Exception as e: QMessageBox.warning(self, "Cannot open image", str(e)); return
        self.p_bg = self.bg.copy(); self.p_bg.thumbnail((1600, 1600)); self.mode.setCurrentIndex(2); self.refresh()

    def _color(self, rgb): self.color = rgb; self.mode.setCurrentIndex(1)

    # --- rendering
    def _fitkey(self): return ["fill", "fit", "stretch"][self.fit.currentIndex()]

    def _render(self, mode, subj, orig, bg, k=1.0):
        s = ops.refine_edges(subj, round(self.shrink.slider.value() * k), self.feather.slider.value() * k)
        return ops.composite(s, mode, self.color, bg, orig, blur=self.blur.slider.value() * k, brightness=self.bright.slider.value(),
                             opacity=self.opacity.slider.value(), fit=self._fitkey(), scale=self.scale.slider.value(), ox=self.ox.slider.value(), oy=self.oy.slider.value())

    def refresh(self):
        if self.p_subj is None: return
        self.cmp.set(0, self.p_orig, "Original")
        self.cmp.set(1, self._render("transparent", self.p_subj, self.p_orig, None), "Transparent")
        self.cmp.set(2, self._render("color", self.p_subj, self.p_orig, None), "#%02X%02X%02X" % self.color)
        if self.p_bg is not None: self.cmp.set(3, self._render("image", self.p_subj, self.p_orig, self.p_bg), "Custom image")
        else: self.cmp.set(3, self._render("blur", self.p_subj, self.p_orig, None), "Blurred original (choose a custom image above)")

    def export(self, which):
        if self.subj is None: QMessageBox.information(self, "No image", "Open an image first."); return
        mode = {"t": "transparent", "w": "color", "c": ["transparent", "color", "image", "blur"][self.mode.currentIndex()]}[which]
        if mode == "image" and self.bg is None: QMessageBox.information(self, "No background image", "Choose a custom background image first."); return
        color = (255, 255, 255) if which == "w" else self.color
        suffix = {"transparent": "_transparent", "color": "_bg", "image": "_newbg", "blur": "_blurbg"}[mode]
        folder = settings.get("output_dir") or settings.get("last_dir", "") or "."
        path, _ = QFileDialog.getSaveFileName(self, "Save image", str(ops.unique_path(folder, self.name + suffix, ".png")), "PNG (*.png);;JPEG (*.jpg);;WebP (*.webp)")
        if not path: return
        subj, orig, bg, k = self.subj, self.orig, self.bg, self.subj.width / self.p_subj.width
        old = self.color; self.color = color
        def job(rep, can):
            try: return self._render(mode, subj, orig, bg, k)
            finally: self.color = old
        def done(img):
            try:
                fmt = ops.fmt_from_path(path); ops.safe_write(path, ops.encode(img, fmt, quality=95)); settings.add_recent(path, "output"); self.win.note_recent()
                self.stat.setText(f"Saved {Path(path).name}")
            except Exception as e: QMessageBox.warning(self, "Save failed", str(e))
        run_task(self, job, done)


# ------------------------------------------------------------------ enhance / upscale (classical)
class EnhanceTab(ToolTab):
    run_label = "Enhance + preview"

    def build_options(self, lay):
        n = QLabel("Classical image processing (contrast, sharpening, Lanczos upscaling). It does not invent new detail like generative AI."); n.setObjectName("note"); n.setWordWrap(True); self.opts.addWidget(n)
        f = self.group("Enhance")
        self.st = slider(0, 100, 40); f.addRow("Enhance strength", self.st)
        self.dn = QCheckBox("Reduce noise (slower)"); f.addRow(self.dn)
        self.up = QComboBox(); self.up.addItems(["1× (none)", "2×", "3×", "4×"]); f.addRow("Upscale", self.up)
        self.fmt = QComboBox(); self.fmt.addItems(["PNG", "JPEG", "WebP"]); f.addRow("Output format", self.fmt)

    def process(self, report, cancelled):
        img = self.src
        if self.st.slider.value(): report(0.2, "Enhancing…"); img = ops.enhance_photo(img, self.st.slider.value(), self.dn.isChecked())
        k = self.up.currentIndex() + 1
        if k > 1: report(0.6, "Upscaling…"); img = ops.upscale(img, k)
        return Result(img, None, ops.norm_fmt(self.fmt.currentText()), f"{img.width}×{img.height} px")


# ------------------------------------------------------------------ optional generative providers
class GenerativeTab(ToolTab):
    run_label = "Send to provider"

    def build_options(self, lay):
        n = QLabel("Optional. Portrait editing, dress change and style change need a generative model that is NOT included. "
                   "Point this to your own local server (e.g. http://127.0.0.1:…) or a provider you choose. Requirements: a capable GPU for local models, "
                   "or internet access and (usually paid) credits for hosted providers. Ordinary tools never need this. "
                   "Your image is sent to the URL you enter. The adapter is generic and untested against specific services."); n.setObjectName("note"); n.setWordWrap(True); self.opts.addWidget(n)
        f = self.group("Provider")
        pv = settings.get("provider", {})
        self.task = QComboBox(); self.task.addItems(["AI portrait editing", "AI dress / clothing change", "AI style change"]); f.addRow("Task", self.task)
        self.prompt = QPlainTextEdit(); self.prompt.setFixedHeight(70); self.prompt.setPlaceholderText("Describe the edit…"); f.addRow("Prompt", self.prompt)
        self.url = QLineEdit(pv.get("url", "")); self.url.setPlaceholderText("https://… or http://127.0.0.1:port/…"); f.addRow("Endpoint URL", self.url)
        self.model = QLineEdit(pv.get("model", "")); f.addRow("Model name", self.model)
        self.env = QLineEdit(pv.get("key_env", "")); self.env.setPlaceholderText("env var holding the API key"); f.addRow("API key env var", self.env)
        self.key = QLineEdit(); self.key.setEchoMode(QLineEdit.Password); self.key.setPlaceholderText("or paste key (kept in memory only)"); f.addRow("API key", self.key)

    def process(self, report, cancelled):
        url = self.url.text().strip()
        if not url: raise ValueError("No provider configured. Enter an endpoint URL first.")
        settings.set("provider", {"url": url, "model": self.model.text(), "key_env": self.env.text()})
        key = self.key.text().strip() or os.environ.get(self.env.text().strip(), "")
        im = self.src.copy(); im.thumbnail((1536, 1536))
        payload = json.dumps({"task": self.task.currentText(), "model": self.model.text(), "prompt": self.prompt.toPlainText(),
                              "image": base64.b64encode(ops.encode(im, "PNG")).decode()}).encode()
        headers = {"Content-Type": "application/json"}
        if key: headers["Authorization"] = "Bearer " + key
        report(0.3, "Waiting for provider…")
        with urllib.request.urlopen(urllib.request.Request(url, data=payload, headers=headers), timeout=300) as r:
            ct, body = r.headers.get_content_type(), r.read()
        if ct.startswith("image/"): out = Image.open(io.BytesIO(body))
        else:
            j = json.loads(body.decode("utf-8", "replace")); b64 = j.get("image") or (j.get("data") or [{}])[0].get("b64_json") or ((j.get("images") or [None])[0])
            if not b64: raise ValueError("The provider response did not contain an image.")
            out = Image.open(io.BytesIO(base64.b64decode(b64.split(",")[-1])))
        out.load()
        return Result(out.convert("RGBA") if out.mode not in ("RGB", "RGBA") else out, None, "PNG", f"{out.width}×{out.height} px")

    def run(self):
        host = urlparse(self.url.text().strip()).hostname or ""
        if self.src is not None and host not in ("127.0.0.1", "localhost", "::1", ""):
            if QMessageBox.question(self, "Send image?", f"Your image will be uploaded to {host}.\nContinue?") != QMessageBox.Yes: return
        super().run()


class AIToolsPage(QWidget):
    def __init__(self, win):
        super().__init__()
        v = QVBoxLayout(self); v.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget(); v.addWidget(self.tabs)
        self.remover, self.editor = BgRemoverTab(win), BgEditorTab(win)
        self.enhance, self.gen = EnhanceTab(win), GenerativeTab(win)
        for t, n in ((self.remover, "AI Background Removal"), (self.editor, "Background Editor / Replacement"),
                     (self.enhance, "Enhance + Upscale"), (self.gen, "Generative (optional)")):
            self.tabs.addTab(t, n)
