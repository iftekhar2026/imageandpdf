"""Dashboard, Recent Files, Settings, About."""
import os, platform, subprocess, sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QFormLayout, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QMessageBox, QPushButton, QScrollArea, QSpinBox, QTextBrowser, QVBoxLayout, QWidget)

from ..core import bgmodel, config, imageops as ops
from ..core.config import settings
from .widgets import slider
from .pdf_tools import CARDS as PDF_CARDS

CARDS = [("🗜", "Compress", "JPG · PNG · WebP · TIFF, target size", ("image", "Compress")),
         ("📐", "Resize", "Pixels, percent, presets, DPI", ("image", "Resize")),
         ("✂", "Crop", "Interactive crop, passport and social presets", ("image", "Crop")),
         ("🔄", "Convert", "JPG PNG WebP BMP TIFF GIF ICO", ("image", "Convert")),
         ("↻", "Rotate / Flip", "90° · free angle · perspective", ("image", "Rotate / Flip")),
         ("🎛", "Editor", "Brightness, contrast, filters, undo/redo", ("image", "Editor")),
         ("⚖", "Size Controller", "Reduce or increase file size", ("image", "Size Controller")),
         ("✨", "AI Background Removal", "Local AI · transparent PNG · offline", ("ai", 0)),
         ("🎨", "Background Editor", "Solid colours, custom image, blur", ("ai", 1)),
         ("🖼", "Enhance + Upscale", "Classical enhancement · upscaling", ("ai", 2)),
         ("📦", "Batch Processing", "Queue, progress, cancel", ("batch", None))]


class Dashboard(QWidget):
    def __init__(self, win):
        super().__init__(); self.win = win
        v = QVBoxLayout(self)
        h = QLabel(config.APP_NAME); h.setObjectName("h1"); v.addWidget(h)
        s = QLabel("Fast, private image tools. Everything runs on your PC – nothing is uploaded."); s.setObjectName("sub"); v.addWidget(s)
        self.model = QLabel(); self.model.setObjectName("note"); v.addWidget(self.model)
        for title, cards in (("🖼  IMAGE TOOLBOX", [(ic, t, d, tg) for ic, t, d, tg in CARDS]), ("📄  PDF TOOLBOX", [(ic, t, d, ("pdf", t)) for ic, t, d in PDF_CARDS])):
            hh = QLabel(title); hh.setObjectName("h2"); v.addSpacing(6); v.addWidget(hh)
            g = QGridLayout(); g.setSpacing(12); v.addLayout(g)
            for i, (ic, t, d, tgt) in enumerate(cards):
                b = QPushButton(f"{ic}  {t}\n{d}"); b.setObjectName("tool"); b.setMinimumHeight(74)
                b.clicked.connect(lambda _=False, tg=tgt: win.go(*tg)); g.addWidget(b, i // 4, i % 4)
        v.addStretch(); self.refresh()

    def refresh(self):
        have = bgmodel.installed_models()
        self.model.setText(f"AI background model: ✔ installed ({', '.join(have)})" if have else "AI background model: not installed (optional, one-time download from AI Image Tools)")


class RecentPage(QWidget):
    def __init__(self, win):
        super().__init__(); self.win = win
        v = QVBoxLayout(self); t = QLabel("Recent files"); t.setObjectName("h1"); v.addWidget(t)
        self.lst = QListWidget(); v.addWidget(self.lst, 1); self.lst.itemDoubleClicked.connect(lambda _: self._open("Compress"))
        h = QHBoxLayout()
        for txt, fn in (("Open in Editor", lambda: self._open("Editor")), ("Open in Resize", lambda: self._open("Resize")), ("Remove background…", self._bg),
                        ("Show in folder", self._show), ("Remove from list", self._rm), ("Clear list", self._clear)):
            b = QPushButton(txt); b.clicked.connect(fn); h.addWidget(b)
        v.addLayout(h); self.refresh()

    def refresh(self):
        self.lst.clear()
        for r in settings.get("recent", []):
            p = Path(r["path"]); self.lst.addItem(f"{'⬇' if r['kind']=='output' else '⬆'}  {p.name}    —    {p.parent}")

    def _sel(self):
        i = self.lst.currentRow(); r = settings.get("recent", [])
        return (r[i]["path"], i) if 0 <= i < len(r) else (None, -1)

    def _open(self, tool):
        p, _ = self._sel()
        if not p: return
        if p.lower().endswith(".pdf"):
            if Path(p).is_file(): self.win.go("pdf", "Preview and Print", p)
            return
        if not Path(p).is_file(): QMessageBox.information(self, "Missing", "This file no longer exists."); return
        self.win.go("image", tool, p)

    def _bg(self):
        p, _ = self._sel()
        if p and Path(p).is_file(): self.win.go("ai", 0); self.win.ai_page.remover.load(p)

    def _show(self):
        p, _ = self._sel()
        if not p: return
        if sys.platform == "win32": subprocess.Popen(["explorer", "/select,", str(Path(p))])
        else: from .batch_page import open_folder; open_folder(Path(p).parent)

    def _rm(self):
        _, i = self._sel()
        if i >= 0: r = settings.get("recent"); r.pop(i); settings.save(); self.refresh()

    def _clear(self): settings.data["recent"] = []; settings.save(); self.refresh()


class SettingsPage(QWidget):
    def __init__(self, win):
        super().__init__(); self.win = win
        v = QVBoxLayout(self); t = QLabel("Settings"); t.setObjectName("h1"); v.addWidget(t)
        f = QFormLayout(); v.addLayout(f)
        self.theme = QComboBox(); self.theme.addItems(["dark", "light"]); self.theme.setCurrentText(settings.get("theme", "dark"))
        self.theme.currentTextChanged.connect(lambda t: (settings.set("theme", t), win.apply_theme(t))); f.addRow("Theme", self.theme)
        self.out = QLineEdit(settings.get("output_dir", "")); self.out.editingFinished.connect(lambda: settings.set("output_dir", self.out.text().strip()))
        b = QPushButton("Browse…"); b.clicked.connect(self._browse); h = QHBoxLayout(); h.addWidget(self.out, 1); h.addWidget(b); f.addRow("Default output folder", h)
        self.q = slider(1, 100, settings.get("jpeg_quality", 90), on_change=lambda v: settings.set("jpeg_quality", v)); f.addRow("Default JPEG/WebP quality", self.q)
        self.exif = QCheckBox("Keep EXIF metadata when saving"); self.exif.setChecked(settings.get("keep_exif", True)); self.exif.toggled.connect(lambda v: settings.set("keep_exif", v)); f.addRow(self.exif)
        self.cap = QSpinBox(); self.cap.setRange(800, 6000); self.cap.setSingleStep(100); self.cap.setValue(settings.get("bg_max_side", 2500)); self.cap.valueChanged.connect(lambda v: settings.set("bg_max_side", v))
        f.addRow("AI background: max image side (px)", self.cap)
        n = QLabel("Lower values use less RAM. The final transparent PNG is still produced at the original resolution."); n.setObjectName("note"); f.addRow(n)
        mb = QPushButton("AI model manager…"); mb.clicked.connect(self._models); f.addRow(mb)
        self.tess = QLineEdit(settings.get("tesseract_path", "")); self.tess.setPlaceholderText("Optional: full path to tesseract.exe (auto-detected if installed)")
        self.tess.editingFinished.connect(lambda: settings.set("tesseract_path", self.tess.text().strip())); f.addRow("Tesseract OCR path", self.tess)
        self.info = QLabel(f"Settings folder: {config.user_dir()}"); self.info.setObjectName("note"); self.info.setWordWrap(True); v.addWidget(self.info); v.addStretch()

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "Default output folder", self.out.text())
        if d: self.out.setText(d); settings.set("output_dir", d)

    def _models(self):
        from .ai_tools import ModelDialog
        ModelDialog(self).exec(); self.win.dashboard.refresh(); self.win.ai_page.remover.refresh_status()


class AboutPage(QWidget):
    def __init__(self, win):
        super().__init__()
        v = QVBoxLayout(self); t = QLabel(config.APP_NAME); t.setObjectName("h1"); v.addWidget(t)
        try:
            import cv2, PIL; vers = f"Pillow {PIL.__version__} · OpenCV {cv2.__version__}"
        except Exception: vers = ""
        import PySide6
        tb = QTextBrowser(); tb.setOpenExternalLinks(True)
        tb.setHtml(f"""<h3>Version {config.VERSION} – Image Toolbox + PDF Toolbox</h3>
<p>Python {platform.python_version()} · PySide6 {PySide6.__version__} · {vers}</p>
<p><b>Privacy:</b> all processing happens locally. The only network use is the optional one-time AI model download you start yourself,
and the optional generative provider you configure yourself.</p>
<p><b>Third-party software</b></p><ul>
<li>@imgly/background-removal {config.IMGLY_VERSION} and its model data – <b>GNU AGPL-3.0</b> (IMG.LY GmbH; commercial licensing available from IMG.LY).
If you distribute this application, AGPL obligations (including offering the corresponding source code) apply. Check licence terms before commercial use.</li>
<li>PyMuPDF (<b>AGPL-3.0</b>, Artifex) and pdf2docx (MIT) – PDF engine and PDF→Word.</li>
<li>Tesseract OCR (Apache-2.0) – optional, installed separately by the user.</li>
<li>onnxruntime-web (MIT), Qt / PySide6 (LGPL-3.0), Pillow (HPND), OpenCV (Apache-2.0), numpy (BSD), python-docx (MIT).</li></ul>
<p>See <code>THIRD_PARTY_NOTICES.md</code> in the source package.</p>
<p>Visual PDF signatures are pictures only – not cryptographic digital signatures.</p>""")
        v.addWidget(tb)
