"""Batch Processing page: queue, progress, cancel, output folder."""
import os, subprocess, sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QSpinBox,
                               QStackedWidget, QVBoxLayout, QWidget)

from ..core import batch, bgmodel, imageops as ops
from ..core.bgservice import service
from ..core.config import settings
from .ai_tools import ensure_model, finish_bg, prepare_bg_input
from .widgets import PRESETS, pick_image_files, run_task, slider


def expand(paths):
    out = []
    for p in paths:
        p = Path(p)
        if p.is_dir():
            out += sorted(f for f in p.iterdir() if f.suffix.lower() in ops.READ_EXTS)
        elif p.suffix.lower() in ops.READ_EXTS:
            out.append(p)
    return out


def open_folder(path):
    path = str(path)
    if sys.platform == "win32": os.startfile(path)
    else: QDesktopServices.openUrl(QUrl.fromLocalFile(path))


class DropList(QListWidget):
    def __init__(self, on_files):
        super().__init__(); self.on_files = on_files; self.setAcceptDrops(True); self.setSelectionMode(QListWidget.ExtendedSelection)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls(): e.acceptProposedAction()
    def dragMoveEvent(self, e): e.acceptProposedAction()
    def dropEvent(self, e): self.on_files([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])


class BatchPage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win, self.files, self.task, self.stop = win, [], None, False
        root = QHBoxLayout(self)
        l = QVBoxLayout(); root.addLayout(l, 1)
        t = QLabel("Queue (drop images or folders here)"); t.setObjectName("h2"); l.addWidget(t)
        self.lst = DropList(self.add); l.addWidget(self.lst, 1)
        h = QHBoxLayout()
        for txt, fn in (("Add files…", self._add_files), ("Add folder…", self._add_folder), ("Remove selected", self._remove), ("Clear", self._clear)):
            b = QPushButton(txt); b.clicked.connect(fn); h.addWidget(b)
        l.addLayout(h)
        self.log = QPlainTextEdit(); self.log.setReadOnly(True); self.log.setMaximumHeight(150); l.addWidget(self.log)

        r = QVBoxLayout(); root.addLayout(r, 1)
        g = QGroupBox("Operation"); f = QFormLayout(g); r.addWidget(g)
        self.op = QComboBox(); self.op.addItems(batch.OPS); f.addRow("Task", self.op)
        self.stack = QStackedWidget(); f.addRow(self.stack); self.op.currentIndexChanged.connect(self.stack.setCurrentIndex)
        self._forms()
        self.keep = QCheckBox("Keep EXIF metadata"); self.keep.setChecked(settings.get("keep_exif", True)); f.addRow(self.keep)
        o = QGroupBox("Output"); of = QFormLayout(o); r.addWidget(o)
        self.out = QLineEdit(settings.get("output_dir", "")); self.out.setPlaceholderText("Default: “Toolbox Output” next to the first image")
        ob = QPushButton("Browse…"); ob.clicked.connect(self._browse)
        hh = QHBoxLayout(); hh.addWidget(self.out, 1); hh.addWidget(ob); of.addRow(hh)
        n = QLabel("Originals are never modified. Existing files are never overwritten (names get “(1)”, “(2)”…)."); n.setObjectName("note"); n.setWordWrap(True); of.addRow(n)
        self.bar = QProgressBar(); r.addWidget(self.bar)
        bb = QHBoxLayout()
        self.go = QPushButton("Start"); self.go.setObjectName("primary"); self.go.clicked.connect(self.start)
        self.cancel_b = QPushButton("Cancel"); self.cancel_b.setEnabled(False); self.cancel_b.clicked.connect(self.cancel)
        self.open_b = QPushButton("Open output folder"); self.open_b.clicked.connect(self._open_out)
        for b in (self.go, self.cancel_b, self.open_b): bb.addWidget(b)
        r.addLayout(bb); r.addStretch()

    def _forms(self):
        fm = ["Same", "JPEG", "PNG", "WebP", "TIFF"]
        w = QWidget(); f = QFormLayout(w); self.c_fmt = QComboBox(); self.c_fmt.addItems(fm); self.c_mode = QComboBox(); self.c_mode.addItems(["Quality", "Target size (KB)"])
        self.c_q = slider(1, 100, 80); self.c_kb = QDoubleSpinBox(); self.c_kb.setRange(1, 99999); self.c_kb.setValue(200); self.c_dn = QCheckBox("Allow scaling down")
        for a, b in (("Format", self.c_fmt), ("Mode", self.c_mode), ("Quality", self.c_q), ("Target KB", self.c_kb)): f.addRow(a, b)
        f.addRow(self.c_dn); self.stack.addWidget(w)
        w = QWidget(); f = QFormLayout(w); self.r_mode = QComboBox(); self.r_mode.addItems(["pixels", "percent"])
        self.r_w, self.r_h = QSpinBox(), QSpinBox()
        for s in (self.r_w, self.r_h): s.setRange(1, 30000); s.setValue(1024)
        self.r_keep = QCheckBox("Keep aspect ratio (fit inside)"); self.r_keep.setChecked(True)
        self.r_pct = QDoubleSpinBox(); self.r_pct.setRange(1, 1000); self.r_pct.setValue(50); self.r_fmt = QComboBox(); self.r_fmt.addItems(fm)
        self.r_q = slider(1, 100, 90); self.r_dpi = QSpinBox(); self.r_dpi.setRange(0, 1200); self.r_dpi.setSpecialValueText("Keep")
        for a, b in (("Mode", self.r_mode), ("Width", self.r_w), ("Height", self.r_h)): f.addRow(a, b)
        f.addRow(self.r_keep)
        for a, b in (("Percent", self.r_pct), ("Format", self.r_fmt), ("Quality", self.r_q), ("DPI", self.r_dpi)): f.addRow(a, b)
        self.stack.addWidget(w)
        w = QWidget(); f = QFormLayout(w); self.v_fmt = QComboBox(); self.v_fmt.addItems(["JPG", "PNG", "WebP", "BMP", "TIFF", "GIF", "ICO"]); self.v_q = slider(1, 100, 90)
        f.addRow("Target format", self.v_fmt); f.addRow("Quality", self.v_q); self.stack.addWidget(w)
        w = QWidget(); f = QFormLayout(w); self.t_ang = QComboBox(); self.t_ang.addItems(["0", "90", "180", "270"]); self.t_h = QCheckBox("Flip horizontal"); self.t_v = QCheckBox("Flip vertical")
        f.addRow("Rotate clockwise °", self.t_ang); f.addRow(self.t_h); f.addRow(self.t_v); self.stack.addWidget(w)
        w = QWidget(); f = QFormLayout(w); self.b_q = QComboBox(); self.b_q.addItem("Balanced", "medium"); self.b_q.addItem("Fast", "small")
        self.b_bg = QComboBox(); self.b_bg.addItem("Transparent PNG", None); [self.b_bg.addItem(n + " background", h) for n, h in PRESETS]
        f.addRow("Quality", self.b_q); f.addRow("Background", self.b_bg)
        n = QLabel("Uses the local AI model (install it in AI Image Tools → Model manager). Processes one image at a time to save RAM."); n.setObjectName("note"); n.setWordWrap(True); f.addRow(n); self.stack.addWidget(w)

    # --- queue
    def add(self, paths):
        for p in expand(paths):
            if p not in self.files: self.files.append(p); self.lst.addItem(p.name)

    def _add_files(self): self.add(pick_image_files(self, multi=True))
    def _add_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Select folder", settings.get("last_dir", ""))
        if d: self.add([d])
    def _remove(self):
        for it in self.lst.selectedItems():
            i = self.lst.row(it); self.lst.takeItem(i); self.files.pop(i)
    def _clear(self): self.files.clear(); self.lst.clear()
    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "Output folder", self.out.text())
        if d: self.out.setText(d)
    def _outdir(self):
        d = Path(self.out.text().strip()) if self.out.text().strip() else self.files[0].parent / "Toolbox Output"
        d.mkdir(parents=True, exist_ok=True); return d
    def _open_out(self):
        try:
            d = self._outdir() if (self.files or self.out.text().strip()) else None
            if d: open_folder(d)
        except Exception as e: QMessageBox.warning(self, "Error", str(e))
    def say(self, t): self.log.appendPlainText(t)

    def opts(self):
        o = self.op.currentText(); k = self.keep.isChecked()
        if o == "Compress": return dict(format=self.c_fmt.currentText(), mode="target" if self.c_mode.currentIndex() else "quality", quality=self.c_q.slider.value(), target_kb=self.c_kb.value(), downscale=self.c_dn.isChecked(), keep_exif=k)
        if o == "Resize": return dict(mode=self.r_mode.currentText(), w=self.r_w.value(), h=self.r_h.value(), keep_ratio=self.r_keep.isChecked(), percent=self.r_pct.value(), format=self.r_fmt.currentText(), quality=self.r_q.slider.value(), dpi=self.r_dpi.value() or None, keep_exif=k)
        if o == "Convert format": return dict(format=self.v_fmt.currentText(), quality=self.v_q.slider.value(), keep_exif=k)
        return dict(angle=int(self.t_ang.currentText()), flip_h=self.t_h.isChecked(), flip_v=self.t_v.isChecked(), quality=95, keep_exif=k)

    # --- run
    def _busy(self, on):
        self.go.setEnabled(not on); self.cancel_b.setEnabled(on)

    def start(self):
        if not self.files: QMessageBox.information(self, "Empty queue", "Add images first."); return
        try: outdir = self._outdir()
        except Exception as e: QMessageBox.warning(self, "Output folder", str(e)); return
        self.log.clear(); self.bar.setValue(0); self.stop = False
        op = self.op.currentText(); files = list(self.files)
        if op == "Remove background": return self._start_bg(files, outdir)
        o = self.opts(); self._busy(True)
        def job(rep, can):
            ok = 0
            for i, p in enumerate(files):
                if can(): rep(i / len(files), "Cancelled."); break
                try: out = batch.run_item(op, p, outdir, o, can); rep((i + 1) / len(files), f"✔ {p.name} → {out.name}"); ok += 1
                except Exception as e: rep((i + 1) / len(files), f"✖ {p.name}: {e}")
            return ok
        def done(ok): self._busy(False); self.say(f"Finished: {ok}/{len(files)} succeeded."); self.bar.setValue(100)
        self.task = run_task(self, job, done, lambda m: (self._busy(False), self.say("Error: " + m)), lambda f, t: (self.bar.setValue(int(f * 100)), self.say(t) if t else None))

    def cancel(self):
        self.stop = True
        if self.task: self.task.cancel()
        service().cancel(); self.say("Cancelling…")

    def _start_bg(self, files, outdir):
        model = self.b_q.currentData()
        if not ensure_model(self, model): return
        self._busy(True); self.n_ok, self.idx, self.files_run, self.outdir_run, self.model_run = 0, -1, files, outdir, model
        s = service()
        if not getattr(self, "_wired", False):
            s.finished.connect(self._bg_fin); s.failed.connect(self._bg_fail); self._wired = True
        self._next_bg()

    def _next_bg(self):
        self.idx += 1
        if self.stop or self.idx >= len(self.files_run):
            self._busy(False); self.say(("Cancelled. " if self.stop else "") + f"Finished: {self.n_ok}/{len(self.files_run)} succeeded."); self.bar.setValue(100); self.bg_jid = None; return
        p = self.files_run[self.idx]; self.bar.setValue(int(100 * self.idx / len(self.files_run))); self.say(f"… {p.name}")
        try:
            self.cur = ops.load_image(p); data = prepare_bg_input(self.cur)
        except Exception as e:
            self.say(f"✖ {p.name}: {e}"); return self._next_bg()
        self.bg_jid = service().submit(data, self.model_run)

    def _bg_fin(self, jid, data):
        if jid != getattr(self, "bg_jid", None): return
        p = self.files_run[self.idx]
        try:
            sub = finish_bg(self.cur, data); col = self.b_bg.currentData()
            if col: sub = ops.composite(sub, "color", ops.hex_to_rgb(col))
            out = ops.unique_path(self.outdir_run, p.stem + "_nobg", ".png"); ops.safe_write(out, ops.encode(sub, "PNG"))
            self.say(f"✔ {p.name} → {out.name}"); self.n_ok += 1
        except Exception as e: self.say(f"✖ {p.name}: {e}")
        self._next_bg()

    def _bg_fail(self, jid, msg):
        if jid != getattr(self, "bg_jid", None): return
        self.say(f"✖ {self.files_run[self.idx].name}: {msg}"); self._next_bg()
