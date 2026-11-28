"""Base class shared by every single-image tool tab (load / run / compare / save-as)."""
import io, os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QMessageBox, QProgressBar,
                               QPushButton, QScrollArea, QVBoxLayout, QWidget)

from ..core import imageops as ops
from ..core.config import settings
from .widgets import ComparePanel, pick_image_files, run_task


@dataclass
class Result:
    img: Optional[Image.Image] = None
    data: Optional[bytes] = None
    fmt: str = "PNG"
    info: str = ""


class ToolTab(QWidget):
    run_label = "Apply / Preview"
    live = False                      # True: result is computed from current settings at save time
    compare_titles = ("Original", "Result")

    def __init__(self, win):
        super().__init__()
        self.win, self.src, self.src_path, self.src_bytes, self.result = win, None, None, 0, None
        root = QHBoxLayout(self)
        left = QWidget(); left.setFixedWidth(345)
        lv = QVBoxLayout(left); lv.setContentsMargins(0, 0, 6, 0)
        top = QHBoxLayout()
        self.load_btn = QPushButton("Open image…"); self.load_btn.clicked.connect(self.load_dialog)
        top.addWidget(self.load_btn); lv.addLayout(top)
        self.name_lbl = QLabel("No image loaded"); self.name_lbl.setObjectName("note"); self.name_lbl.setWordWrap(True)
        lv.addWidget(self.name_lbl)
        sc = QScrollArea(); sc.setWidgetResizable(True); sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff); sc.viewport().setStyleSheet('background: transparent;')
        host = QWidget(); host.setObjectName('scrollhost'); host.setStyleSheet('#scrollhost{background: transparent;}'); self.opts = QVBoxLayout(host)
        self.opts.setContentsMargins(0, 0, 8, 0); sc.setWidget(host); lv.addWidget(sc, 1)
        self.build_options(self.opts); self.opts.addStretch()
        self.status = QLabel(""); self.status.setWordWrap(True); self.status.setObjectName("note")
        self.bar = QProgressBar(); self.bar.setRange(0, 0); self.bar.hide()
        lv.addWidget(self.status); lv.addWidget(self.bar)
        b = QHBoxLayout()
        self.run_btn = QPushButton(self.run_label); self.run_btn.setObjectName("primary"); self.run_btn.clicked.connect(self.run)
        self.save_btn = QPushButton("Save as…"); self.save_btn.clicked.connect(self.save)
        if not self.live: b.addWidget(self.run_btn)
        b.addWidget(self.save_btn); lv.addLayout(b)
        root.addWidget(left)
        self.center = self.make_center(); root.addWidget(self.center, 1)

    # ---- hooks
    def build_options(self, lay): pass
    def on_loaded(self): pass
    def process(self, report, cancelled) -> Result: raise NotImplementedError

    def make_center(self):
        self.cmp = ComparePanel(self.compare_titles, drops_first=True)
        self.cmp.views[0].filesDropped.connect(lambda fs: fs and self.load(fs[0]))
        return self.cmp

    def group(self, title):
        g = QGroupBox(title); f = QFormLayout(g); f.setLabelAlignment(Qt.AlignLeft)
        f.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow); f.setRowWrapPolicy(QFormLayout.WrapLongRows); self.opts.addWidget(g)
        return f

    def show_result(self, res: Result):
        if res.img is not None: self.cmp.set(1, res.img, res.info)

    # ---- loading
    def load_dialog(self):
        fs = pick_image_files(self)
        if fs: self.load(fs[0])

    def load(self, path):
        try:
            img = ops.load_image(path)
        except Exception as e:
            QMessageBox.warning(self, "Cannot open image", str(e)); return False
        self.src, self.src_path, self.result = img, Path(path), None
        self.src_bytes = os.path.getsize(path)
        self.name_lbl.setText(f"{Path(path).name}\n{img.width}×{img.height} px · {ops.human(self.src_bytes)}")
        self.cmp.set(0, img, f"Original · {img.width}×{img.height} · {ops.human(self.src_bytes)}")
        self.cmp.set(1, None); self.status.setText("")
        settings.add_recent(path, "input"); self.win.note_recent()
        self.on_loaded()
        return True

    # ---- running
    def need_image(self):
        if self.src is None:
            QMessageBox.information(self, "No image", "Open or drop an image first."); return False
        return True

    def busy(self, on, text=""):
        self.bar.setVisible(on); self.run_btn.setEnabled(not on); self.save_btn.setEnabled(not on)
        if text: self.status.setText(text)

    def run(self):
        if not self.need_image(): return
        self.busy(True, "Working…")
        def ok(res):
            self.busy(False); self.result = res; self.show_result(res); self.status.setText(res.info)
        def bad(msg):
            self.busy(False); self.status.setText(""); QMessageBox.warning(self, "Error", msg)
        run_task(self, self.process, ok, bad)

    def finalize(self, cb):
        """Provide a finished Result to cb (computing it first for live tabs)."""
        if self.live:
            self.busy(True, "Rendering full resolution…")
            def ok(res): self.busy(False); self.result = res; cb(res)
            def bad(m): self.busy(False); QMessageBox.warning(self, "Error", m)
            run_task(self, self.process, ok, bad)
        elif self.result is None:
            QMessageBox.information(self, "Nothing to save", f"Click “{self.run_label}” first."); 
        else:
            cb(self.result)

    def encode_result(self, res, fmt):
        return res.data if res.data is not None else ops.encode(
            res.img, fmt, quality=settings.get("jpeg_quality", 90), exif=settings.get("keep_exif", True))

    def save(self):
        if not self.need_image(): return
        self.finalize(self._save_result)

    def _save_result(self, res):
        fmt = res.fmt
        stem = (self.src_path.stem if self.src_path else "image") + "_out"
        folder = settings.get("output_dir") or (str(self.src_path.parent) if self.src_path else "")
        ext = ops.EXT[fmt]
        path, _ = QFileDialog.getSaveFileName(self, "Save as", str(ops.unique_path(folder or ".", stem, ext)),
                                              f"{fmt} (*{ext});;All files (*)")
        if not path: return
        if self.src_path and Path(path).resolve() == self.src_path.resolve():
            if QMessageBox.question(self, "Overwrite original?", "This would overwrite your ORIGINAL file.\nContinue?",
                                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return
        try:
            data = self.encode_result(res, fmt)
            ops.safe_write(path, data)
        except Exception as e:
            QMessageBox.warning(self, "Save failed", str(e)); return
        settings.add_recent(path, "output"); self.win.note_recent()
        self.status.setText(f"Saved: {Path(path).name} ({ops.human(len(data))})")
