"""PDF Tools page: dashboard of cards + one tab per tool. All processing is local (see core/pdfops.py)."""
import os
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QImageReader, QPixmap
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QGridLayout, QGroupBox,
                               QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidgetItem, QMessageBox, QPlainTextEdit, QProgressBar,
                               QPushButton, QScrollArea, QSpinBox, QStackedWidget, QTabWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ..core import imageops as ops, pdfops
from ..core.config import settings
from .batch_page import open_folder
from .pdf_widgets import FileList, PageGrid, PdfViewer, SigCanvas, pix_to_qimage
from .widgets import pick_image_files, run_task, slider
from PIL import Image

PDF_FILTER = "PDF files (*.pdf);;All files (*)"


def fmt_ranges(idx):
    idx = sorted(set(idx)); out, i = [], 0
    while i < len(idx):
        j = i
        while j + 1 < len(idx) and idx[j + 1] == idx[j] + 1: j += 1
        out.append(f"{idx[i]+1}" if i == j else f"{idx[i]+1}-{idx[j]+1}"); i = j + 1
    return ", ".join(out)


def pick_pdfs(parent, multi=False):
    d = settings.get("last_dir", "")
    if multi: fs, _ = QFileDialog.getOpenFileNames(parent, "Select PDF files", d, PDF_FILTER)
    else:
        f, _ = QFileDialog.getOpenFileName(parent, "Select PDF", d, PDF_FILTER); fs = [f] if f else []
    if fs: settings.set("last_dir", str(Path(fs[0]).parent))
    return fs


def open_with_password(parent, path):
    """-> (info, password) or None if the user cancels / the file is unusable."""
    pw = None
    for _ in range(3):
        try: return pdfops.pdf_info(path, pw), pw
        except pdfops.PdfPasswordRequired:
            pw, ok = QInputDialog.getText(parent, "Password required", f"“{Path(path).name}” is password protected.\nEnter its password (used only on this PC, never stored):", QLineEdit.Password)
            if not ok: return None
        except Exception as e:
            QMessageBox.warning(parent, "Cannot open PDF", str(e)); return None
    QMessageBox.warning(parent, "Password", "Too many wrong attempts."); return None


class ColorButton(QPushButton):
    colorChanged = Signal(tuple)

    def __init__(self, rgb=(0, 0, 0)):
        super().__init__(); self.rgb = rgb; self.clicked.connect(self._pick); self._paint()

    def _paint(self): self.setText("#%02X%02X%02X" % self.rgb); self.setStyleSheet(f"background: rgb{self.rgb}; color: {'#000' if sum(self.rgb) > 380 else '#fff'};")

    def _pick(self):
        c = QColorDialog.getColor(QColor(*self.rgb), self)
        if c.isValid(): self.rgb = (c.red(), c.green(), c.blue()); self._paint(); self.colorChanged.emit(self.rgb)


class PagesChooser(QWidget):
    def __init__(self):
        super().__init__(); h = QHBoxLayout(self); h.setContentsMargins(0, 0, 0, 0)
        self.mode = QComboBox(); self.mode.addItems(["All pages", "Selected pages"]); self.txt = QLineEdit(); self.txt.setPlaceholderText("e.g. 1-3, 5, 8-")
        h.addWidget(self.mode); h.addWidget(self.txt, 1)

    def pages(self, n):
        return None if self.mode.currentIndex() == 0 else pdfops.parse_ranges(self.txt.text(), n)


class PdfTool(QWidget):
    run_label, needs_file, uses_open, show_run = "Run", True, True, True

    def __init__(self, win):
        super().__init__()
        self.win, self.path, self.pw, self.info, self.task, self.last_out = win, None, None, None, None, None
        self.setAcceptDrops(True)
        root = QHBoxLayout(self)
        self.center = self.make_center()
        left = QWidget(); left.setFixedWidth(430); lv = QVBoxLayout(left); lv.setContentsMargins(0, 0, 6, 0)
        if self.uses_open:
            self.open_btn = QPushButton("Open PDF…"); self.open_btn.clicked.connect(lambda: (lambda f: f and self.load(f[0]))(pick_pdfs(self))); lv.addWidget(self.open_btn)
            self.name_lbl = QLabel("No PDF loaded (drop one here)"); self.name_lbl.setObjectName("note"); self.name_lbl.setWordWrap(True); lv.addWidget(self.name_lbl)
        sc = QScrollArea(); sc.setWidgetResizable(True); sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff); sc.viewport().setStyleSheet("background: transparent;")
        host = QWidget(); host.setObjectName("scrollhost"); host.setStyleSheet("#scrollhost{background: transparent;}"); self.opts = QVBoxLayout(host); self.opts.setContentsMargins(0, 0, 8, 0)
        sc.setWidget(host); lv.addWidget(sc, 1)
        self.build_options(self.opts); self.opts.addStretch()
        o = QHBoxLayout(); self.out = QLineEdit(); self.out.setPlaceholderText("Output folder (default: next to the PDF)")
        ob = QPushButton("Browse"); ob.setFixedWidth(76); ob.clicked.connect(self._browse); o.addWidget(self.out, 1); o.addWidget(ob); lv.addLayout(o)
        self.status = QLabel(""); self.status.setObjectName("note"); self.status.setWordWrap(True); self.bar = QProgressBar(); self.bar.setRange(0, 1000); self.bar.hide()
        lv.addWidget(self.status); lv.addWidget(self.bar)
        b = QHBoxLayout()
        self.run_btn = QPushButton(self.run_label); self.run_btn.setObjectName("primary"); self.run_btn.clicked.connect(self.run)
        self.cancel_btn = QPushButton("Cancel"); self.cancel_btn.clicked.connect(self.cancel); self.cancel_btn.hide()
        self.open_out = QPushButton("Open folder"); self.open_out.clicked.connect(self._open_out)
        if self.show_run: b.addWidget(self.run_btn)
        b.addWidget(self.cancel_btn); b.addWidget(self.open_out); lv.addLayout(b)
        root.addWidget(left); root.addWidget(self.center, 1)

    # ---- hooks
    def build_options(self, lay): pass
    def make_center(self): self.viewer = PdfViewer(with_print=False); return self.viewer
    def on_loaded(self): self.viewer.load(str(self.path), self.pw) if hasattr(self, "viewer") else None
    def make_job(self): raise NotImplementedError
    def on_drop(self, paths):
        p = [x for x in paths if x.lower().endswith(".pdf")]
        if p: self.load(p[0])

    def group(self, title):
        g = QGroupBox(title); f = QFormLayout(g); f.setRowWrapPolicy(QFormLayout.WrapLongRows); f.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow); self.opts.addWidget(g); return f

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls(): e.acceptProposedAction()

    def dropEvent(self, e): self.on_drop([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])

    # ---- loading / folders
    def load(self, path):
        r = open_with_password(self, str(path))
        if not r: return False
        self.info, self.pw = r; self.path = Path(path); self.status.setText("")
        if self.uses_open: self.name_lbl.setText(f"{self.path.name}\n{self.info['pages']} pages · {ops.human(self.info['size'])}" + (" · 🔒 encrypted" if self.info["encrypted"] else ""))
        settings.add_recent(path, "input"); self.win.note_recent(); self.on_loaded(); return True

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "Output folder", self.out.text() or settings.get("last_dir", ""))
        if d: self.out.setText(d)

    def outdir(self):
        t = self.out.text().strip()
        if t: return Path(t)
        if settings.get("output_dir"): return Path(settings.get("output_dir"))
        if self.path: return self.path.parent
        raise ValueError("Choose an output folder first (the … button).")

    def _open_out(self):
        try: open_folder(self.last_out or self.outdir())
        except Exception as e: QMessageBox.information(self, "Folder", str(e))

    # ---- running
    def need_file(self):
        if self.needs_file and not self.path: QMessageBox.information(self, "No PDF", "Open or drop a PDF first."); return False
        return True

    def run(self):
        if not self.need_file(): return
        try: job = self.make_job()
        except Exception as e: QMessageBox.warning(self, "Check your settings", str(e)); return
        self.start(job)

    def busy(self, on):
        self.run_btn.setEnabled(not on); self.cancel_btn.setVisible(on); self.bar.setVisible(on)
        if on: self.bar.setValue(0)

    def start(self, job, finish=None):
        self.busy(True); self.status.setText("Working…")
        def ok(res): self.busy(False); (finish or self.finish)(res)
        def bad(m):
            self.busy(False); self.status.setText("Cancelled." if "Cancelled" in m else "")
            if "Cancelled" not in m: QMessageBox.warning(self, "Error", m)
        self.task = run_task(self, job, ok, bad, lambda f, t: (self.bar.setValue(int(f * 1000)), t and self.status.setText(t)))

    def cancel(self):
        if self.task: self.task.cancel(); self.status.setText("Cancelling…")

    def finish(self, res):
        outs = [r for r in (res if isinstance(res, list) else [res]) if isinstance(r, Path)]
        if outs:
            self.last_out = outs[0].parent
            for o in outs: settings.add_recent(o, "output")
            self.win.note_recent()
            self.status.setText(f"Saved {len(outs)} file(s) in {outs[0].parent}\n" + "\n".join(o.name for o in outs[:6]) + ("\n…" if len(outs) > 6 else ""))
        else: self.status.setText("Done.")


# ====================================================================== tools
class MergeTab(PdfTool):
    run_label, needs_file, uses_open = "Merge PDFs", False, False

    def build_options(self, lay):
        f = self.group("Merge PDF documents")
        self.lst = FileList(); self.lst.setMinimumHeight(240); self.lst.filesDropped.connect(self.add); f.addRow(self.lst)
        self.lst.currentItemChanged.connect(lambda it, _: it and self.viewer.load(*it.data(Qt.UserRole)))
        h = QGridLayout()
        for i, (t, fn) in enumerate((("Add PDFs…", lambda: self.add(pick_pdfs(self, True))), ("Remove", self.lst.remove_selected), ("▲ Up", lambda: self.lst.move_selected(-1)),
                                     ("▼ Down", lambda: self.lst.move_selected(1)), ("Clear", self.lst.clear))):
            b = QPushButton(t); b.clicked.connect(lambda _=False, fn=fn: fn()); h.addWidget(b, i // 3, i % 3)
        f.addRow(h)
        self.name = QLineEdit("merged"); f.addRow("Output name", self.name)
        n = QLabel("Drag files here or reorder by dragging rows. Originals are never changed."); n.setObjectName("note"); n.setWordWrap(True); f.addRow(n)

    def add(self, paths):
        for p in paths:
            if not p.lower().endswith(".pdf"): continue
            r = open_with_password(self, p)
            if not r: continue
            it = QListWidgetItem(f"{Path(p).name}   ·   {r[0]['pages']} p · {ops.human(r[0]['size'])}"); it.setData(Qt.UserRole, (p, r[1])); self.lst.addItem(it)

    def on_drop(self, paths): self.add(paths)

    def outdir(self):
        if not self.out.text().strip() and not settings.get("output_dir") and self.lst.count(): return Path(self.lst.item(0).data(Qt.UserRole)[0]).parent
        return super().outdir()

    def make_job(self):
        items = [self.lst.item(i).data(Qt.UserRole) for i in range(self.lst.count())]
        if len(items) < 2: raise ValueError("Add at least two PDF files.")
        d, n = self.outdir(), self.name.text().strip() or "merged"
        return lambda rep, can: pdfops.merge(items, d, n, rep, can)


class SplitTab(PdfTool):
    run_label = "Split"

    def make_center(self):
        self.grid = PageGrid(); self.grid.itemSelectionChanged.connect(self._sel); return self.grid

    def build_options(self, lay):
        f = self.group("Split / extract")
        self.mode = QComboBox()
        for t, k in (("Split every page into its own PDF", "every"), ("Split every N pages", "every_n"), ("Custom ranges → one PDF per range", "ranges"),
                     ("Extract selected pages → separate PDFs", "pages_each"), ("Extract selected pages → ONE new PDF", "pages_one")): self.mode.addItem(t, k)
        f.addRow(self.mode); self.n = QSpinBox(); self.n.setRange(1, 10000); self.n.setValue(2); f.addRow("N pages", self.n)
        self.rng = QLineEdit(); self.rng.setPlaceholderText("e.g. 1-3, 5, 8-10 (or click pages on the right)"); f.addRow("Pages / ranges", self.rng)
        n = QLabel("Tip: click thumbnails (Ctrl/Shift for several) to fill the range automatically."); n.setObjectName("note"); n.setWordWrap(True); f.addRow(n)

    def on_loaded(self): self.grid.clear_all(); self.grid.add_pages(str(self.path), self.pw)
    def _sel(self):
        s = self.grid.selected_pages()
        if s: self.rng.setText(fmt_ranges(s))

    def make_job(self):
        m, n, r, d, p, pw = self.mode.currentData(), self.n.value(), self.rng.text(), self.outdir(), str(self.path), self.pw
        return lambda rep, can: pdfops.split(p, pw, m, d, n, r, rep, can)


class CompressTab(PdfTool):
    run_label = "Compress PDF"

    def build_options(self, lay):
        f = self.group("Compression")
        self.preset = QComboBox(); self.preset.addItems(["Low (best quality)", "Medium (recommended)", "High (smallest)", "Custom"]); self.preset.setCurrentIndex(1); f.addRow("Level", self.preset)
        self.dpi = QSpinBox(); self.dpi.setRange(30, 600); f.addRow("Max image resolution (DPI)", self.dpi)
        self.q = slider(5, 95, 70); f.addRow("Image quality", self.q)
        self.gray = QCheckBox("Convert images to grayscale"); f.addRow(self.gray)
        self.meta = QCheckBox("Remove metadata (author, title, XMP…)"); f.addRow(self.meta)
        self.est = QLabel(""); self.est.setWordWrap(True); eb = QPushButton("Estimate output size"); eb.clicked.connect(self._estimate); f.addRow(eb); f.addRow(self.est)
        n = QLabel("Images above the DPI limit are downsampled and re-encoded as JPEG; text and vector graphics stay sharp. Transparent images are left untouched. "
                   "If the result would be bigger than the original, the original is kept."); n.setObjectName("note"); n.setWordWrap(True); f.addRow(n)
        self.preset.currentIndexChanged.connect(self._preset); self._preset()

    def _preset(self):
        i = self.preset.currentIndex()
        if i < 3:
            v = list(pdfops.PRESETS.values())[i]; self.dpi.setValue(v["dpi"]); self.q.slider.setValue(v["quality"])
        for w in (self.dpi, self.q): w.setEnabled(i == 3)

    def _estimate(self):
        if not self.need_file(): return
        p, pw, d, q, g = str(self.path), self.pw, self.dpi.value(), self.q.slider.value(), self.gray.isChecked()
        self.est.setText("Estimating…")
        run_task(self, lambda r, c: pdfops.estimate_compress(p, pw, d, q, g),
                 lambda v: self.est.setText(f"Estimated size ≈ {ops.human(v)} (original {ops.human(self.info['size'])}). Actual result may differ."), lambda m: self.est.setText(m))

    def make_job(self):
        p, pw, d, q, g, m = str(self.path), self.pw, self.dpi.value(), self.q.slider.value(), self.gray.isChecked(), self.meta.isChecked()
        out = pdfops.ops.unique_path(self.outdir(), self.path.stem + "_compressed", ".pdf")
        def job(rep, can):
            info = pdfops.compress(p, pw, out, d, q, g, m, rep, can); return [out], info
        return job

    def finish(self, res):
        outs, i = res; super().finish(outs)
        self.status.setText(f"Original: {ops.human(i['original'])}  →  Final: {ops.human(i['final'])}  (−{i['reduction']:.1f}%)\n" +
                            ("No reduction possible – the original content was kept." if i["kept_original"] else f"Saved: {outs[0].name}"))


class ImagesToPdfTab(PdfTool):
    run_label, needs_file, uses_open = "Create PDF", False, False

    def make_center(self): self.viewer = PdfViewer(with_print=False); return self.viewer

    def build_options(self, lay):
        f = self.group("Images")
        self.lst = FileList(); self.lst.setMinimumHeight(200); self.lst.setIconSize(QSize(48, 48)); self.lst.filesDropped.connect(self.add); f.addRow(self.lst)
        h = QGridLayout()
        for i, (t, fn) in enumerate((("Add images…", lambda: self.add(pick_image_files(self, True))), ("Remove", self.lst.remove_selected), ("▲ Up", lambda: self.lst.move_selected(-1)),
                                     ("▼ Down", lambda: self.lst.move_selected(1)), ("Clear", self.lst.clear))):
            b = QPushButton(t); b.clicked.connect(lambda _=False, fn=fn: fn()); h.addWidget(b, i // 3, i % 3)
        f.addRow(h)
        g = self.group("Page")
        self.page = QComboBox(); self.page.addItems(["A4", "A3", "Letter", "Legal", "Custom", "Image size"]); g.addRow("Page size", self.page)
        self.cw, self.ch = QDoubleSpinBox(), QDoubleSpinBox()
        for s, v in ((self.cw, 210), (self.ch, 297)): s.setRange(20, 5000); s.setValue(v); s.setSuffix(" mm")
        g.addRow("Custom width", self.cw); g.addRow("Custom height", self.ch)
        self.orient = QComboBox(); self.orient.addItems(["Auto (match image)", "Portrait", "Landscape"]); g.addRow("Orientation", self.orient)
        self.margin = QDoubleSpinBox(); self.margin.setRange(0, 100); self.margin.setValue(10); self.margin.setSuffix(" mm"); g.addRow("Margin", self.margin)
        self.fit = QComboBox(); self.fit.addItem("Fit to page", "fit"); self.fit.addItem("Fill page (crop)", "fill"); self.fit.addItem("Original dimensions", "original"); g.addRow("Image scaling", self.fit)
        self.dpi = QSpinBox(); self.dpi.setRange(36, 1200); self.dpi.setValue(150); g.addRow("DPI for original size", self.dpi)
        self.ha = QComboBox(); self.ha.addItems(["center", "left", "right"]); self.va = QComboBox(); self.va.addItems(["middle", "top", "bottom"]); g.addRow("Horizontal align", self.ha); g.addRow("Vertical align", self.va)
        self.q = slider(40, 100, 90); g.addRow("JPEG quality", self.q)
        self.one = QCheckBox("One PDF per image"); g.addRow(self.one)
        self.name = QLineEdit("images"); g.addRow("Output name", self.name)
        pb = QPushButton("Preview first page"); pb.clicked.connect(self._preview); g.addRow(pb)

    def add(self, paths):
        for p in paths:
            if Path(p).suffix.lower() not in (".jpg", ".jpeg", ".jpe", ".png", ".webp", ".bmp", ".tif", ".tiff"): continue
            it = QListWidgetItem(Path(p).name); it.setData(Qt.UserRole, p); r = QImageReader(p); r.setScaledSize(QSize(48, 48))
            im = r.read()
            if not im.isNull(): it.setIcon(QIcon(QPixmap.fromImage(im)))
            self.lst.addItem(it)

    def on_drop(self, paths): self.add(paths)

    def options(self):
        return dict(page=self.page.currentText(), w_mm=self.cw.value(), h_mm=self.ch.value(), orient=["auto", "portrait", "landscape"][self.orient.currentIndex()], margin_mm=self.margin.value(),
                    fit=self.fit.currentData(), dpi=self.dpi.value(), halign=self.ha.currentText(), valign=self.va.currentText(), quality=self.q.slider.value(), one_per_pdf=self.one.isChecked())

    def files(self):
        f = [self.lst.item(i).data(Qt.UserRole) for i in range(self.lst.count())]
        if not f: raise ValueError("Add at least one image.")
        return f

    def outdir(self):
        if not self.out.text().strip() and not settings.get("output_dir") and self.lst.count(): return Path(self.lst.item(0).data(Qt.UserRole)).parent
        return super().outdir()

    def _preview(self):
        try: f, o = self.files()[:1], self.options()
        except Exception as e: QMessageBox.information(self, "Preview", str(e)); return
        tmp = pdfops.config.temp_dir() / "img_prev"
        o = dict(o, one_per_pdf=False)
        run_task(self, lambda r, c: pdfops.images_to_pdf(f, tmp, o, "preview"), lambda outs: self.viewer.load(str(outs[0])), lambda m: QMessageBox.warning(self, "Preview", m))

    def make_job(self):
        f, o, d, n = self.files(), self.options(), self.outdir(), self.name.text().strip() or "images"
        return lambda rep, can: pdfops.images_to_pdf(f, d, o, n, rep, can)


class PdfToImageTab(PdfTool):
    run_label = "Convert to images"

    def build_options(self, lay):
        f = self.group("PDF → images")
        self.fmt = QComboBox(); self.fmt.addItems(["JPG", "JPEG", "PNG", "TIFF"]); f.addRow("Format", self.fmt)
        self.dpi = QComboBox(); [self.dpi.addItem(f"{d} DPI", d) for d in (72, 150, 200, 300, 600)]; self.dpi.setCurrentIndex(1); f.addRow("Resolution", self.dpi)
        self.q = slider(30, 100, 90); f.addRow("JPEG quality", self.q)
        self.pages = PagesChooser(); f.addRow("Pages", self.pages)
        n = QLabel("600 DPI pages are very large (one A4 page ≈ 100 MB in RAM). Pages are converted one at a time."); n.setObjectName("note"); n.setWordWrap(True); f.addRow(n)

    def make_job(self):
        p, pw, fmt, dpi, q, d = str(self.path), self.pw, self.fmt.currentText(), self.dpi.currentData(), self.q.slider.value(), self.outdir()
        pages = self.pages.pages(self.info["pages"])
        return lambda rep, can: pdfops.pdf_to_images(p, pw, fmt, dpi, pages, q, d, rep, can)


class PdfToWordTab(PdfTool):
    run_label = "Convert to Word (.docx)"

    def build_options(self, lay):
        f = self.group("PDF → Word")
        w = QLabel("⚠ Conversion is best-effort. Simple text documents convert well; complex layouts, columns, forms, unusual fonts and scanned pages may not be reproduced exactly. Always check the result.")
        w.setWordWrap(True); w.setObjectName("note"); f.addRow(w)
        self.ocr = QCheckBox("Use OCR for scanned PDFs (needs Tesseract)"); self.ocr.setEnabled(bool(pdfops.find_tesseract())); f.addRow(self.ocr)
        self.lang = QLineEdit("eng"); f.addRow("OCR language(s)", self.lang)
        if not pdfops.find_tesseract(): f.addRow(QLabel("Tesseract not found – OCR unavailable (see README)."))

    def make_job(self):
        p, pw, d, ocr, lang = str(self.path), self.pw, self.outdir(), self.ocr.isChecked(), self.lang.text().strip() or "eng"
        return lambda rep, can: pdfops.pdf_to_docx(p, pw, d, ocr, lang, rep, can)

    def finish(self, res):
        out, warns = res; super().finish([out]); self.status.setText(self.status.text() + "\n⚠ " + "\n⚠ ".join(warns))


class PageManagerTab(PdfTool):
    run_label, uses_open, needs_file = "Save modified PDF", True, True

    def build_options(self, lay):
        f = self.group("Workspace (drag pages to reorder)")
        def btn(t, fn): b = QPushButton(t); b.clicked.connect(lambda: fn()); return b
        g = QGridLayout(); items = (("➕ Add PDF at end…", lambda: self._add(None)), ("⤴ Insert before…", lambda: self._add("before")), ("⤵ Insert after…", lambda: self._add("after")),
                                    ("🗑 Delete", self.grid.delete_selected), ("⧉ Duplicate", self.grid.duplicate_selected), ("📤 Extract selected", self._extract),
                                    ("⟲ Rotate left", lambda: self.grid.rotate(-90)), ("⟳ Rotate right", lambda: self.grid.rotate(90)), ("⟳ Rotate ALL", lambda: self.grid.rotate(90, False)),
                                    ("◀ Move earlier", lambda: self.grid.move_selected(-1)), ("▶ Move later", lambda: self.grid.move_selected(1)), ("Clear workspace", self.grid.clear_all))
        for i, (t, fn) in enumerate(items): g.addWidget(btn(t, fn), i // 2, i % 2)
        f.addRow(g)
        self.name = QLineEdit("edited"); f.addRow("Output name", self.name)
        self.cnt = QLabel(""); self.cnt.setObjectName("note"); f.addRow(self.cnt)
        n = QLabel("Combine documents by adding more PDFs. The original files are never modified; the result is saved as a new file."); n.setObjectName("note"); n.setWordWrap(True); f.addRow(n)

    def make_center(self):
        self.grid = PageGrid(reorder=True); self.grid.changed.connect(lambda: self.cnt.setText(f"{self.grid.count()} page(s) in workspace")); return self.grid

    def on_loaded(self): self.grid.clear_all(); self.grid.add_pages(str(self.path), self.pw)

    def _add(self, where):
        fs = pick_pdfs(self)
        if not fs: return
        r = open_with_password(self, fs[0])
        if not r: return
        at = None
        if where:
            rows = sorted(self.grid.row(i) for i in self.grid.selectedItems())
            if not rows: QMessageBox.information(self, "Insert", "Select a page first."); return
            at = rows[0] if where == "before" else rows[-1] + 1
        self.grid.add_pages(fs[0], r[1], None, at)
        if not self.path: self.path = Path(fs[0])

    def on_drop(self, paths):
        for p in paths:
            if p.lower().endswith(".pdf"):
                r = open_with_password(self, p)
                if r:
                    self.grid.add_pages(p, r[1])
                    if not self.path: self.path = Path(p)

    def _extract(self):
        sp = self.grid.spec(True)
        if not sp: QMessageBox.information(self, "Extract", "Select pages first."); return
        d = self.outdir()
        self.start(lambda rep, can: pdfops.assemble(sp, d, "extracted_pages", rep, can))

    def make_job(self):
        sp = self.grid.spec(False); d, n = self.outdir(), self.name.text().strip() or "edited"
        if not sp: raise ValueError("The workspace is empty.")
        return lambda rep, can: pdfops.assemble(sp, d, n, rep, can)

    def need_file(self): return True


class SizeTab(PdfTool):
    run_label = "Apply"

    def build_options(self, lay):
        f = self.group("PDF size controller")
        self.mode = QComboBox(); self.mode.addItem("Reach a target size", "target"); self.mode.addItem("Manual (DPI + quality)", "manual"); f.addRow("Mode", self.mode)
        self.target = QDoubleSpinBox(); self.target.setRange(1, 99999); self.target.setValue(500); self.unit = QComboBox(); self.unit.addItems(["KB", "MB"])
        h = QHBoxLayout(); h.addWidget(self.target); h.addWidget(self.unit); f.addRow("Target size", h)
        self.dpi = QSpinBox(); self.dpi.setRange(30, 600); self.dpi.setValue(150); f.addRow("Image resolution (DPI)", self.dpi)
        self.q = slider(5, 95, 70); f.addRow("Image quality", self.q)
        self.est = QLabel(""); self.est.setWordWrap(True); eb = QPushButton("Estimate output size"); eb.clicked.connect(self._estimate); f.addRow(eb); f.addRow(self.est)
        n = QLabel("Target mode lowers image DPI/quality step by step; if the target is smaller than the text/vector content allows, the smallest result is saved and clearly reported as NOT reached. "
                   "If the target is larger than the file, harmless padding is added – this does NOT improve quality.")
        n.setObjectName("note"); n.setWordWrap(True); f.addRow(n)

    def _target(self): return int(self.target.value() * (1024 if self.unit.currentText() == "KB" else 1048576))

    def _estimate(self):
        if not self.need_file(): return
        p, pw, d, q = str(self.path), self.pw, self.dpi.value(), self.q.slider.value(); tgt = self._target(); mode = self.mode.currentData(); cur = self.info["size"]
        if mode == "target" and tgt >= cur: self.est.setText(f"Target ≥ current size → the file would be padded to ≈ {ops.human(tgt)}."); return
        self.est.setText("Estimating…")
        def job(r, c):
            if mode == "manual": return [(d, q, pdfops.estimate_compress(p, pw, d, q))]
            return [(a, b, pdfops.estimate_compress(p, pw, a, b)) for a, b in pdfops.LADDER[::2]]
        run_task(self, job, lambda rs: self.est.setText("\n".join(f"{a} DPI / q{b}: ≈ {ops.human(v)}" for a, b, v in rs) + "\n(estimates from sample pages)"), lambda m: self.est.setText(m))

    def make_job(self):
        p, pw, mode, tgt = str(self.path), self.pw, self.mode.currentData(), self._target(); d, q = self.dpi.value(), self.q.slider.value()
        out = ops.unique_path(self.outdir(), self.path.stem + "_sized", ".pdf")
        def job(rep, can):
            if mode == "manual": i = pdfops.compress(p, pw, out, d, q, False, False, rep, can); i.update(mode="manual", target=None, achieved=True, note="")
            else: i = pdfops.fit_pdf_to_size(p, pw, out, tgt, rep, can)
            return [out], i
        return job

    def finish(self, res):
        outs, i = res; super().finish(outs)
        t = f"Original {ops.human(i['original'])} → actual {ops.human(i['final'])}"
        if i.get("target"): t += f" (target {ops.human(i['target'])}: {'REACHED' if i['achieved'] else 'NOT reached'})"
        self.status.setText(t + (f"\n{i['note']}" if i.get("note") else "") + f"\nSaved: {outs[0].name}")


class PreviewPane(QWidget):
    def __init__(self, on_change):
        super().__init__(); v = QVBoxLayout(self); h = QHBoxLayout(); self.spin = QSpinBox(); self.spin.setRange(1, 1); self.spin.valueChanged.connect(lambda _: on_change())
        h.addWidget(QLabel("Preview page")); h.addWidget(self.spin); h.addStretch(); v.addLayout(h)
        self.area = QScrollArea(); self.area.setWidgetResizable(True); self.lab = QLabel("Open a PDF"); self.lab.setAlignment(Qt.AlignCenter); self.area.setWidget(self.lab); v.addWidget(self.area, 1)

    def show_image(self, im):
        self.lab.setPixmap(QPixmap.fromImage(pix_to_qimage(_pil_pix(im))))


def _pil_pix(im):
    class P:  # minimal adapter so pix_to_qimage can be reused for PIL images
        pass
    p = P(); im = im.convert("RGB"); p.samples = im.tobytes(); p.width, p.height, p.stride, p.n = im.width, im.height, 3 * im.width, 3
    return p


class WatermarkTab(PdfTool):
    run_label = "Apply watermark"

    def make_center(self): self.pv = PreviewPane(self.refresh); self.t = QTimer(self); self.t.setSingleShot(True); self.t.setInterval(400); self.t.timeout.connect(self.refresh); return self.pv

    def build_options(self, lay):
        f = self.group("Watermark")
        self.kind = QComboBox(); self.kind.addItems(["Text", "Image / logo"]); f.addRow("Type", self.kind)
        self.text = QLineEdit("CONFIDENTIAL"); f.addRow("Text", self.text)
        self.fontbox = QComboBox(); self.fontbox.addItems(list(pdfops.BASE_FONTS)); self.fontbox.addItem("Custom font file…"); self.fontfile = None; f.addRow("Font", self.fontbox)
        self.fsize = QSpinBox(); self.fsize.setRange(6, 400); self.fsize.setValue(60); f.addRow("Font size", self.fsize)
        self.color = ColorButton((200, 0, 0)); f.addRow("Colour", self.color)
        self.img = None; self.imgb = QPushButton("Choose image / logo…"); self.imgb.clicked.connect(self._img); f.addRow(self.imgb)
        self.scale = slider(5, 100, 30); f.addRow("Image width (% of page)", self.scale)
        self.op = slider(5, 100, 30); f.addRow("Opacity %", self.op)
        self.rot = slider(-180, 180, 0); f.addRow("Rotation °", self.rot)
        self.posbox = QComboBox(); self.posbox.addItems(["Diagonal"] + list(pdfops.POS)); f.addRow("Position", self.posbox)
        self.pages = PagesChooser(); f.addRow("Pages", self.pages)
        for w in (self.kind, self.fontbox, self.posbox): w.currentIndexChanged.connect(self._changed)
        self.text.textChanged.connect(self._changed); self.fsize.valueChanged.connect(self._changed)
        for s in (self.scale, self.op, self.rot): s.slider.valueChanged.connect(self._changed)
        self.color.colorChanged.connect(self._changed); self.fontbox.currentIndexChanged.connect(self._fontpick)
        rb = QPushButton("Update preview"); rb.clicked.connect(self.refresh); f.addRow(rb)

    def _changed(self, *_): self.t.start()

    def _fontpick(self):
        if self.fontbox.currentText().startswith("Custom"):
            p, _ = QFileDialog.getOpenFileName(self, "Font file", "", "Fonts (*.ttf *.otf *.ttc)")
            if p: self.fontfile = p
            else: self.fontbox.setCurrentIndex(0)

    def _img(self):
        f = pick_image_files(self)
        if f: self.img = f[0]; self.imgb.setText(Path(f[0]).name); self.kind.setCurrentIndex(1); self._changed()

    def spec(self):
        font = self.fontfile if self.fontbox.currentText().startswith("Custom") and self.fontfile else pdfops.BASE_FONTS.get(self.fontbox.currentText(), "helv")
        if self.kind.currentIndex() == 1 and not self.img: raise ValueError("Choose an image or logo first.")
        return dict(kind="text" if self.kind.currentIndex() == 0 else "image", text=self.text.text(), font=font, size=self.fsize.value(), color=self.color.rgb, opacity=self.op.slider.value(),
                    rotation=self.rot.slider.value(), pos=self.posbox.currentText(), image=self.img, img_scale=self.scale.slider.value())

    def on_loaded(self): self.pv.spin.setRange(1, self.info["pages"]); self.refresh()

    def refresh(self):
        if not self.path: return
        try: self.pv.show_image(pdfops.preview_page(str(self.path), self.pw, self.pv.spin.value() - 1, 80, spec=self.spec()))
        except Exception as e: self.pv.lab.setText(str(e))

    def make_job(self):
        s, p, pw, d = self.spec(), str(self.path), self.pw, self.outdir(); pages = self.pages.pages(self.info["pages"])
        return lambda rep, can: pdfops.watermark(p, pw, d, s, pages, rep, can)


class SignatureTab(PdfTool):
    run_label = "Add signature to PDF"

    def make_center(self):
        w = QWidget(); v = QVBoxLayout(w); self.canvas = SigCanvas(); self.canvas.changed.connect(self._from_canvas); v.addWidget(self.canvas, 1)
        h = QHBoxLayout(); self.pg = QSpinBox(); self.pg.setRange(1, 1); self.pg.valueChanged.connect(self._page); h.addWidget(QLabel("Page")); h.addWidget(self.pg); h.addStretch()
        h.addWidget(QLabel("Drag to move · corner handle or mouse wheel to resize")); v.addLayout(h); return w

    def build_options(self, lay):
        self.sig = None
        f = self.group("Visual signature")
        w = QLabel("⚠ This places a picture of your signature on the page. It is NOT a cryptographic digital signature and has no legal certificate/verification."); w.setWordWrap(True); f.addRow(w)
        b = QPushButton("Import signature (PNG / JPG)…"); b.clicked.connect(self._import); f.addRow(b)
        self.wt = QCheckBox("White background → transparent"); self.wt.setChecked(True); self.wt.toggled.connect(self._reload); f.addRow(self.wt)
        self.fsize = slider(3, 90, 25, on_change=self._size); f.addRow("Size (% of page width)", self.fsize)
        self.rot = slider(-180, 180, 0, on_change=self._rot); f.addRow("Rotation °", self.rot)
        self.apply = QComboBox(); self.apply.addItems(["Current page only", "All pages", "Page range"]); self.rng = QLineEdit(); self.rng.setPlaceholderText("e.g. 1-3, 5"); f.addRow("Apply to", self.apply); f.addRow(self.rng)
        self.sigpath = None

    def _import(self):
        fs = pick_image_files(self)
        if fs: self.sigpath = fs[0]; self._reload()

    def _reload(self):
        if not self.sigpath: return
        try: self.sig = pdfops.load_signature(self.sigpath, self.wt.isChecked()); self.canvas.set_sig(self.sig)
        except Exception as e: QMessageBox.warning(self, "Signature", str(e))

    def _size(self, v): self.canvas.wfrac = v / 100.0; self.canvas.update()
    def _rot(self, v): self.canvas.rot = float(v); self.canvas.update()
    def _from_canvas(self):
        self.fsize.slider.blockSignals(True); self.fsize.slider.setValue(int(self.canvas.wfrac * 100)); self.fsize.slider.blockSignals(False); self.fsize.findChild(QLabel).setText(str(int(self.canvas.wfrac * 100)))

    def on_loaded(self): self.pg.setRange(1, self.info["pages"]); self._page()
    def _page(self, *_):
        if self.path:
            try: self.canvas.set_page(pdfops.preview_page(str(self.path), self.pw, self.pg.value() - 1, 90))
            except Exception as e: QMessageBox.warning(self, "Preview", str(e))

    def make_job(self):
        if self.sig is None: raise ValueError("Import a signature image first.")
        n = self.info["pages"]; m = self.apply.currentIndex()
        pages = [self.pg.value() - 1] if m == 0 else list(range(n)) if m == 1 else pdfops.parse_ranges(self.rng.text(), n)
        c = self.canvas; sig, p, pw, d = self.sig, str(self.path), self.pw, self.outdir()
        return lambda rep, can: pdfops.sign_pdf(p, pw, d, sig, pages, c.cx, c.cy, c.wfrac, c.rot, rep, can)


class SecurityTab(PdfTool):
    show_run = False

    def build_options(self, lay):
        f = self.group("Password protection (AES-256)")
        self.u = QLineEdit(); self.u.setEchoMode(QLineEdit.Password); self.u2 = QLineEdit(); self.u2.setEchoMode(QLineEdit.Password); self.o = QLineEdit(); self.o.setEchoMode(QLineEdit.Password)
        f.addRow("Open password", self.u); f.addRow("Repeat password", self.u2); f.addRow("Owner password (optional)", self.o)
        self.pr = QCheckBox("Allow printing"); self.pr.setChecked(True); self.cp = QCheckBox("Allow copying text"); self.ed = QCheckBox("Allow editing"); [f.addRow(c) for c in (self.pr, self.cp, self.ed)]
        b = QPushButton("🔒 Protect PDF"); b.setObjectName("primary"); b.clicked.connect(self._protect); f.addRow(b)
        w = QLabel("Forgotten passwords cannot be recovered. Keep a copy of the password."); w.setObjectName("note"); w.setWordWrap(True); f.addRow(w)
        g = self.group("Unlock (remove password)")
        n = QLabel("Only unlock files you are authorised to open. Open the PDF above (you will be asked for its password), then click Unlock to save a copy without a password."); n.setWordWrap(True); n.setObjectName("note"); g.addRow(n)
        b2 = QPushButton("🔓 Save unlocked copy"); b2.clicked.connect(self._unlock); g.addRow(b2)

    def _protect(self):
        if not self.need_file(): return
        if not self.u.text() or self.u.text() != self.u2.text(): QMessageBox.warning(self, "Password", "Passwords are empty or do not match."); return
        p, pw, d, u, o, a, c, e = str(self.path), self.pw, self.outdir(), self.u.text(), self.o.text() or None, self.pr.isChecked(), self.cp.isChecked(), self.ed.isChecked()
        self.u.clear(); self.u2.clear(); self.o.clear()
        self.start(lambda rep, can: pdfops.protect(p, pw, d, u, o, a, c, e))

    def _unlock(self):
        if not self.need_file(): return
        if not self.info["encrypted"]: QMessageBox.information(self, "Unlock", "This PDF has no password."); return
        p, pw, d = str(self.path), self.pw, self.outdir(); self.start(lambda rep, can: pdfops.unlock(p, pw, d))


class NumbersTab(PdfTool):
    run_label = "Add page numbers"

    def build_options(self, lay):
        f = self.group("Page numbers")
        self.fmt = QLineEdit("Page {n} of {N}"); f.addRow("Format", self.fmt)
        self.posbox = QComboBox(); self.posbox.addItems(["Bottom center", "Bottom right", "Bottom left", "Top center", "Top right", "Top left"]); f.addRow("Position", self.posbox)
        self.fsize = QSpinBox(); self.fsize.setRange(6, 48); self.fsize.setValue(11); f.addRow("Font size", self.fsize)
        self.start_ = QSpinBox(); self.start_.setRange(0, 100000); self.start_.setValue(1); f.addRow("First number", self.start_)
        self.margin = QSpinBox(); self.margin.setRange(5, 200); self.margin.setValue(28); f.addRow("Margin (pt)", self.margin)
        self.color = ColorButton((0, 0, 0)); f.addRow("Colour", self.color)
        self.pages = PagesChooser(); f.addRow("Pages", self.pages)

    def make_job(self):
        p, pw, d, fm, pos, sz, st, mg, col = str(self.path), self.pw, self.outdir(), self.fmt.text(), self.posbox.currentText(), self.fsize.value(), self.start_.value(), self.margin.value(), self.color.rgb
        pages = self.pages.pages(self.info["pages"])
        return lambda rep, can: pdfops.number_pages(p, pw, d, fm, pos, sz, st, pages, mg, col)


class MetadataTab(PdfTool):
    show_run = False
    KEYS = ("title", "author", "subject", "keywords", "creator", "producer")

    def make_center(self):
        w = QWidget(); v = QVBoxLayout(w); self.tbl = QTableWidget(len(self.KEYS), 2); self.tbl.setHorizontalHeaderLabels(["Field", "Value"]); self.tbl.horizontalHeader().setStretchLastSection(True)
        for i, k in enumerate(self.KEYS):
            it = QTableWidgetItem(k); it.setFlags(Qt.ItemIsEnabled); self.tbl.setItem(i, 0, it); self.tbl.setItem(i, 1, QTableWidgetItem(""))
        v.addWidget(self.tbl); self.det = QLabel(""); self.det.setWordWrap(True); v.addWidget(self.det); v.addStretch(); return w

    def build_options(self, lay):
        f = self.group("Metadata")
        a = QPushButton("Save with edited metadata"); a.clicked.connect(self._save); r = QPushButton("🧹 Remove ALL metadata (save clean copy)"); r.setObjectName("primary"); r.clicked.connect(self._clear)
        f.addRow(a); f.addRow(r)
        n = QLabel("Shows the document information of the loaded PDF. Edit the values on the right and save a copy, or remove everything."); n.setObjectName("note"); n.setWordWrap(True); f.addRow(n)

    def on_loaded(self):
        md = self.info["metadata"]
        for i, k in enumerate(self.KEYS): self.tbl.item(i, 1).setText(str(md.get(k, "") or ""))
        self.det.setText(f"Pages: {self.info['pages']}\nFile size: {ops.human(self.info['size'])}\nFormat: {md.get('format','')}\nEncrypted: {'yes' if self.info['encrypted'] else 'no'}\n"
                         f"Page size: {self.info['page_size'][0]:.0f} × {self.info['page_size'][1]:.0f} pt\nXMP metadata present: {'yes' if self.info['has_xmp'] else 'no'}\n"
                         f"Created: {md.get('creationDate','')}\nModified: {md.get('modDate','')}")

    def _save(self):
        if not self.need_file(): return
        md = {k: self.tbl.item(i, 1).text() for i, k in enumerate(self.KEYS)}; p, pw, d = str(self.path), self.pw, self.outdir(); self.start(lambda rep, can: pdfops.set_metadata(p, pw, d, md))

    def _clear(self):
        if not self.need_file(): return
        p, pw, d = str(self.path), self.pw, self.outdir(); self.start(lambda rep, can: pdfops.clear_metadata(p, pw, d))


class TextOcrTab(PdfTool):
    show_run = False

    def make_center(self): self.text = QPlainTextEdit(); self.text.setReadOnly(True); self.text.setPlaceholderText("Extracted text appears here"); return self.text

    def build_options(self, lay):
        f = self.group("Text and OCR")
        t = pdfops.find_tesseract(); langs = pdfops.tesseract_langs()
        self.ocr = QCheckBox("Use OCR for pages without text"); self.ocr.setEnabled(bool(t)); f.addRow(self.ocr)
        self.lang = QLineEdit("+".join(l for l in ("eng", "ben") if l in langs) or "eng"); f.addRow("OCR language(s)", self.lang)
        st = QLabel((f"Tesseract found. Languages: {', '.join(langs) or '?'}" if t else "Tesseract OCR not found. OCR is optional – install it (see README) or set its path in Settings.")); st.setWordWrap(True); st.setObjectName("note"); f.addRow(st)
        self.pages = PagesChooser(); f.addRow("Pages", self.pages)
        a = QPushButton("Extract text"); a.setObjectName("primary"); a.clicked.connect(self._extract); b = QPushButton("Save text as .txt"); b.clicked.connect(self._save)
        c = QPushButton("Make searchable PDF (OCR)"); c.setEnabled(bool(t)); c.clicked.connect(self._searchable); [f.addRow(x) for x in (a, b, c)]

    def on_loaded(self): self.text.clear()

    def _extract(self):
        if not self.need_file(): return
        p, pw, ocr, lang = str(self.path), self.pw, self.ocr.isChecked(), self.lang.text().strip() or "eng"
        try: pages = self.pages.pages(self.info["pages"])
        except Exception as e: QMessageBox.warning(self, "Pages", str(e)); return
        self.start(lambda rep, can: pdfops.extract_text(p, pw, pages, ocr, lang, rep, can), self._shown)

    def _shown(self, res):
        self.text.setPlainText("\n\n".join(f"──── Page {n} ────\n{t.strip()}" for n, t in res)); self.status.setText(f"Extracted {len(res)} page(s). {sum(len(t) for _, t in res)} characters.")
        if not any(t.strip() for _, t in res): self.status.setText(self.status.text() + "\nNo text found – this may be a scanned PDF. Enable OCR.")

    def _save(self):
        if not self.text.toPlainText(): QMessageBox.information(self, "Save", "Extract text first."); return
        d = self.out.text().strip() or (str(self.path.parent) if self.path else "")
        p, _ = QFileDialog.getSaveFileName(self, "Save text", str(ops.unique_path(d or ".", (self.path.stem if self.path else "text"), ".txt")), "Text (*.txt)")
        if p:
            try: ops.safe_write(p, self.text.toPlainText().encode("utf-8-sig")); self.status.setText(f"Saved {Path(p).name}")
            except Exception as e: QMessageBox.warning(self, "Save", str(e))

    def _searchable(self):
        if not self.need_file(): return
        p, pw, lang, d = str(self.path), self.pw, self.lang.text().strip() or "eng", self.outdir()
        def fin(res): out, n = res; PdfTool.finish(self, [out]); self.status.setText(self.status.text() + f"\nOCR applied to {n} page(s).")
        self.start(lambda rep, can: pdfops.make_searchable(p, pw, d, lang, rep, can), fin)


class PreviewTab(PdfTool):
    show_run = False
    def make_center(self): self.viewer = PdfViewer(with_print=True); return self.viewer
    def build_options(self, lay):
        n = QLabel("Open a PDF to read it. Use 🖨 Print… in the viewer toolbar (all pages or a page range)."); n.setWordWrap(True); n.setObjectName("note"); self.opts.addWidget(n)


TABS = [("Merge", MergeTab), ("Split", SplitTab), ("Compress", CompressTab), ("Image → PDF", ImagesToPdfTab), ("PDF → Image", PdfToImageTab), ("PDF → Word", PdfToWordTab),
        ("Page Manager", PageManagerTab), ("Size Controller", SizeTab), ("Watermark", WatermarkTab), ("Signature", SignatureTab), ("Protect / Unlock", SecurityTab),
        ("Page Numbers", NumbersTab), ("Metadata", MetadataTab), ("Text and OCR", TextOcrTab), ("Preview and Print", PreviewTab)]
CARDS = [("🧩", "Merge", "Combine PDFs, reorder, remove"), ("✂", "Split", "Pages, ranges, every N pages"), ("🗜", "Compress", "Low / medium / high / custom"),
         ("🖼", "Image → PDF", "A4/A3/Letter/Legal, margins, fit/fill"), ("📷", "PDF → Image", "JPG PNG TIFF · 72–600 DPI"), ("📝", "PDF → Word", "Editable DOCX (+ optional OCR)"),
         ("🗂", "Page Manager", "Reorder, rotate, insert, delete"), ("⚖", "Size Controller", "Target KB/MB, reduce or increase"), ("💧", "Watermark", "Text / logo, opacity, diagonal"),
         ("✍", "Signature", "Place a signature image (visual)"), ("🔒", "Protect / Unlock", "AES-256 password"), ("🔢", "Page Numbers", "Custom format and position"),
         ("ℹ", "Metadata", "View, edit, remove"), ("🔎", "Text and OCR", "Extract text, searchable PDF"), ("👁", "Preview and Print", "Read and print PDFs")]


class PdfToolsPage(QWidget):
    def __init__(self, win):
        super().__init__()
        v = QVBoxLayout(self); v.setContentsMargins(0, 0, 0, 0); self.stack = QStackedWidget(); v.addWidget(self.stack)
        dash = QWidget(); dv = QVBoxLayout(dash)
        h = QLabel("PDF Toolbox"); h.setObjectName("h1"); dv.addWidget(h); s = QLabel("Everything runs on your PC. Your documents are never uploaded and originals are never modified."); s.setObjectName("sub"); dv.addWidget(s)
        g = QGridLayout(); g.setSpacing(14); dv.addLayout(g)
        for i, (ic, t, d) in enumerate(CARDS):
            b = QPushButton(f"{ic}  {t}\n{d}"); b.setObjectName("tool"); b.setMinimumHeight(86); b.clicked.connect(lambda _=False, t=t: self.open_tool(t)); g.addWidget(b, i // 3, i % 3)
        dv.addStretch(); self.stack.addWidget(dash)
        tabs_page = QWidget(); tv = QVBoxLayout(tabs_page); tv.setContentsMargins(0, 0, 0, 0)
        back = QPushButton("◀ PDF dashboard"); back.setFixedWidth(170); back.clicked.connect(lambda: self.stack.setCurrentIndex(0)); tv.addWidget(back)
        self.tabs = QTabWidget(); self.tabs.setUsesScrollButtons(True); tv.addWidget(self.tabs); self.items = {}
        for name, cls in TABS:
            t = cls(win); self.items[name] = t; self.tabs.addTab(t, name)
        self.stack.addWidget(tabs_page)

    def open_tool(self, name, path=None):
        t = self.items.get(name)
        if not t: return
        self.stack.setCurrentIndex(1); self.tabs.setCurrentWidget(t)
        if path: t.load(path) if hasattr(t, "load") and t.uses_open else t.on_drop([str(path)])
