"""Image Tools page: Compress, Resize, Crop, Convert, Transform, Editor, Size Controller."""
import io, math
from PIL import Image
from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QDoubleSpinBox, QGridLayout, QHBoxLayout, QLabel,
                               QMessageBox, QPushButton, QSpinBox, QTabWidget, QVBoxLayout, QWidget)

from ..core import imageops as ops
from ..core.config import settings
from .tooltab import Result, ToolTab
from .widgets import ComparePanel, CropWidget, PerspectiveDialog, Preview, slider

FMT_CHOICES = ["Same as source", "JPEG", "PNG", "WebP", "TIFF", "BMP"]
TIFF_COMP = [("LZW (lossless)", "tiff_lzw"), ("Deflate (lossless)", "tiff_adobe_deflate"), ("JPEG (lossy)", "tiff_jpeg"), ("None", "none")]


def pick_fmt(tab, text):
    return ops.fmt_from_path(tab.src_path) if text.startswith("Same") else ops.norm_fmt(text)


def sizeline(orig, out):
    pct = (1 - out / orig) * 100 if orig else 0
    return f"{ops.human(orig)} → {ops.human(out)}  ({pct:+.1f}% {'smaller' if pct >= 0 else 'larger'})"


def decode(data):
    im = Image.open(io.BytesIO(data)); im.load(); return im


# ------------------------------------------------------------------ Compress
class CompressTab(ToolTab):
    run_label = "Compress + preview"

    def build_options(self, lay):
        f = self.group("Compression")
        self.fmt = QComboBox(); self.fmt.addItems(FMT_CHOICES[:5]); f.addRow("Output format", self.fmt)
        self.mode = QComboBox(); self.mode.addItems(["Quality slider", "Target file size"]); f.addRow("Mode", self.mode)
        self.q = slider(1, 100, settings.get("jpeg_quality", 90)); f.addRow("Quality", self.q)
        self.target = QDoubleSpinBox(); self.target.setRange(1, 99999); self.target.setValue(200)
        self.unit = QComboBox(); self.unit.addItems(["KB", "MB"])
        h = QHBoxLayout(); h.addWidget(self.target); h.addWidget(self.unit); f.addRow("Target size", h)
        self.png = slider(0, 9, 9); f.addRow("PNG compression", self.png)
        self.tiff = QComboBox(); [self.tiff.addItem(a, b) for a, b in TIFF_COMP]; f.addRow("TIFF compression", self.tiff)
        self.down = QCheckBox("Allow scaling down to reach target"); self.down.setChecked(True); f.addRow(self.down)
        self.exif = QCheckBox("Keep EXIF metadata"); self.exif.setChecked(settings.get("keep_exif", True)); f.addRow(self.exif)
        n = QLabel("Target size is approached iteratively. If it can't be reached, the result says so."); n.setObjectName("note"); n.setWordWrap(True); f.addRow(n)

    def process(self, report, cancelled):
        fmt = pick_fmt(self, self.fmt.currentText()); tc = self.tiff.currentData()
        report(0.1, "Compressing…")
        if self.mode.currentIndex() == 0:
            data = ops.encode(self.src, fmt, quality=self.q.slider.value(), png_level=self.png.slider.value(), exif=self.exif.isChecked(), tiff_comp=tc)
            info = {"achieved": True, "note": ""}
        else:
            tgt = int(self.target.value() * (1024 if self.unit.currentText() == "KB" else 1048576))
            data, info = ops.fit_to_size(self.src, fmt, tgt, quality=self.q.slider.value(), png_level=self.png.slider.value(),
                                         exif=self.exif.isChecked(), allow_downscale=self.down.isChecked(), tiff_comp=tc, cancelled=cancelled)
        out = decode(data)
        txt = sizeline(self.src_bytes, len(data)) + (f"\n{info['note']}" if info["note"] else "")
        if self.mode.currentIndex() == 1: txt += "\nTarget reached." if info["achieved"] else ""
        return Result(out, data, fmt, txt)

    def show_result(self, res):
        self.cmp.set(1, res.img, res.info.split("\n")[0])


# ------------------------------------------------------------------ Resize
RESIZE_PRESETS = [("Custom", None), ("100 × 100", (100, 100, None)), ("300 × 300", (300, 300, None)), ("600 × 600", (600, 600, None)),
                  ("1024 × 1024", (1024, 1024, None)), ("1920 × 1080 (HD)", (1920, 1080, None)), ("1080 × 1920 (vertical)", (1080, 1920, None)),
                  ("Passport photo 35×45 mm @300 DPI", (413, 531, 300)), ("ID photo 2×2 in @300 DPI", (600, 600, 300))]


class ResizeTab(ToolTab):
    run_label = "Resize + preview"

    def build_options(self, lay):
        f = self.group("Resize")
        self.mode = QComboBox(); self.mode.addItems(["By pixels", "By percentage"]); f.addRow("Mode", self.mode)
        self.preset = QComboBox(); [self.preset.addItem(a, b) for a, b in RESIZE_PRESETS]; f.addRow("Preset", self.preset)
        self.w, self.h = QSpinBox(), QSpinBox()
        for s in (self.w, self.h): s.setRange(1, 30000); s.setValue(1024)
        f.addRow("Width (px)", self.w); f.addRow("Height (px)", self.h)
        self.lock = QCheckBox("Maintain aspect ratio"); self.lock.setChecked(True); f.addRow(self.lock)
        self.pct = QDoubleSpinBox(); self.pct.setRange(1, 1000); self.pct.setValue(50); self.pct.setSuffix(" %"); f.addRow("Percent", self.pct)
        self.dpi = QSpinBox(); self.dpi.setRange(0, 1200); self.dpi.setSpecialValueText("Keep"); f.addRow("DPI", self.dpi)
        self.fmt = QComboBox(); self.fmt.addItems(FMT_CHOICES); f.addRow("Output format", self.fmt)
        self.q = slider(1, 100, settings.get("jpeg_quality", 90)); f.addRow("Quality", self.q)
        self._busy = False
        self.w.valueChanged.connect(lambda v: self._sync("w")); self.h.valueChanged.connect(lambda v: self._sync("h"))
        self.preset.currentIndexChanged.connect(self._preset)

    def on_loaded(self):
        self._busy = True; self.w.setValue(self.src.width); self.h.setValue(self.src.height); self._busy = False

    def _sync(self, who):
        if self._busy or not self.lock.isChecked() or self.src is None: return
        self._busy = True
        if who == "w": self.h.setValue(max(1, round(self.w.value() * self.src.height / self.src.width)))
        else: self.w.setValue(max(1, round(self.h.value() * self.src.width / self.src.height)))
        self._busy = False

    def _preset(self):
        d = self.preset.currentData()
        if not d: return
        self._busy = True; self.w.setValue(d[0]); self.h.setValue(d[1]); self._busy = False
        self.lock.setChecked(False)
        if d[2]: self.dpi.setValue(d[2])
        self.mode.setCurrentIndex(0)

    def process(self, report, cancelled):
        if self.mode.currentIndex() == 1: img = ops.resize_percent(self.src, self.pct.value())
        else: img = ops.resize_to(self.src, self.w.value(), self.h.value())
        fmt = pick_fmt(self, self.fmt.currentText()); self._fmt = fmt
        data = ops.encode(img, fmt, quality=self.q.slider.value(), exif=settings.get("keep_exif", True), dpi=self.dpi.value() or None)
        return Result(img, data, fmt, f"{img.width}×{img.height} px · {ops.human(len(data))}")


# ------------------------------------------------------------------ Crop
ASPECTS = [("Free", None), ("1:1", 1.0), ("4:3", 4 / 3), ("3:2", 3 / 2), ("16:9", 16 / 9), ("9:16", 9 / 16), ("3:4", 3 / 4), ("2:3", 2 / 3), ("Custom W×H", "custom")]
CROP_PRESETS = [("None", None), ("Passport photo 35×45 mm (413×531)", (413, 531)), ("ID card photo 2×2 in (600×600)", (600, 600)),
                ("Facebook profile (720×720)", (720, 720)), ("Instagram square (1080×1080)", (1080, 1080)),
                ("Instagram portrait 4:5 (1080×1350)", (1080, 1350)), ("YouTube thumbnail (1280×720)", (1280, 720)),
                ("A4 @300 DPI (2480×3508)", (2480, 3508)), ("Custom size…", "custom")]


class CropTab(ToolTab):
    run_label = "Preview crop"

    def make_center(self):
        w = QWidget(); h = QHBoxLayout(w); h.setContentsMargins(0, 0, 0, 0)
        self.crop = CropWidget(); self.crop.changed.connect(self._update_preview)
        self.pv = Preview("Crop preview"); self.pv.setMinimumWidth(220)
        v = QVBoxLayout(); v.addWidget(self.crop, 1)
        hint = QLabel("Drag the box or its handles · mouse wheel = zoom · right-drag = pan"); hint.setObjectName("note"); v.addWidget(hint)
        h.addLayout(v, 3); h.addWidget(self.pv, 1)
        self.cmp = ComparePanel(["x", "y"])  # hidden placeholder so base-class calls are safe
        return w

    def build_options(self, lay):
        f = self.group("Crop")
        self.aspect = QComboBox(); [self.aspect.addItem(a, b) for a, b in ASPECTS]; f.addRow("Aspect ratio", self.aspect)
        self.preset = QComboBox(); [self.preset.addItem(a, b) for a, b in CROP_PRESETS]; f.addRow("Preset", self.preset)
        self.cw, self.ch = QSpinBox(), QSpinBox()
        for s in (self.cw, self.ch): s.setRange(1, 30000); s.setValue(1000)
        f.addRow("Width (px)", self.cw); f.addRow("Height (px)", self.ch)
        self.resize = QCheckBox("Resize output to this width × height"); f.addRow(self.resize)
        self.lock = QCheckBox("Lock current aspect ratio"); f.addRow(self.lock)
        self.rot = slider(-180, 180, 0, on_release=self._rot); f.addRow("Rotate (°)", self.rot)
        r90 = QHBoxLayout()
        for t, d in (("⟲ 90°", -90), ("⟳ 90°", 90)):
            b = QPushButton(t); b.clicked.connect(lambda _=False, d=d: self.rot.slider.setValue(((self.rot.slider.value() + d + 180) % 360) - 180) or self._rot()); r90.addWidget(b)
        f.addRow(r90)
        self.zoom = slider(50, 400, 100, on_change=self._zoom); f.addRow("Zoom (%)", self.zoom)
        rv = QPushButton("Reset view / box"); rv.clicked.connect(self._reset); f.addRow(rv)
        self.fmt = QComboBox(); self.fmt.addItems(FMT_CHOICES); f.addRow("Output format", self.fmt)
        self.aspect.currentIndexChanged.connect(self._aspect); self.preset.currentIndexChanged.connect(self._preset)
        self.cw.valueChanged.connect(self._custom); self.ch.valueChanged.connect(self._custom); self.lock.toggled.connect(self._lock)

    def on_loaded(self):
        self.crop.set_image(self.src); self.rot.slider.setValue(0); self.zoom.slider.setValue(100); self._update_preview()

    def _aspect(self):
        d = self.aspect.currentData()
        if d == "custom": self.crop.set_ratio(self.cw.value() / self.ch.value())
        else: self.crop.set_ratio(d)

    def _preset(self):
        d = self.preset.currentData()
        if d and d != "custom":
            self.cw.blockSignals(True); self.ch.blockSignals(True); self.cw.setValue(d[0]); self.ch.setValue(d[1])
            self.cw.blockSignals(False); self.ch.blockSignals(False)
            self.resize.setChecked(True); self.crop.set_ratio(d[0] / d[1])
        elif d == "custom": self.resize.setChecked(True); self.crop.set_ratio(self.cw.value() / self.ch.value())

    def _custom(self):
        if self.aspect.currentData() == "custom" or self.preset.currentData() == "custom": self.crop.set_ratio(self.cw.value() / self.ch.value())

    def _lock(self, on):
        r = self.crop.rect.normalized()
        self.crop.ratio = (r.width() / r.height()) if on and r.height() else None

    def _rot(self): self.crop.set_angle(self.rot.slider.value())
    def _zoom(self, v): self.crop.zoom = v / 100.0; self.crop.update()
    def _reset(self): self.rot.slider.setValue(0); self.zoom.slider.setValue(100); self.crop.set_angle(0); self.crop.pan.setX(0); self.crop.pan.setY(0)

    def _update_preview(self):
        if self.crop.work is not None: self.pv.set_image(self.crop.crop_full(self.crop.base))

    def process(self, report, cancelled):
        img = self.crop.crop_full(self.src)
        if self.resize.isChecked(): img = ops.resize_to(img, self.cw.value(), self.ch.value())
        fmt = pick_fmt(self, self.fmt.currentText())
        return Result(img, None, fmt, f"{img.width}×{img.height} px")

    def show_result(self, res): self.pv.set_image(res.img); self.status.setText(res.info)

    def load(self, path):
        ok = super().load(path); return ok


# ------------------------------------------------------------------ Convert
CONV_FORMATS = ["JPG", "JPEG", "PNG", "WebP", "BMP", "TIFF", "GIF", "ICO"]


class ConvertTab(ToolTab):
    run_label = "Convert + preview"

    def build_options(self, lay):
        f = self.group("Convert")
        self.fmt = QComboBox(); self.fmt.addItems(CONV_FORMATS); f.addRow("Target format", self.fmt)
        self.q = slider(1, 100, settings.get("jpeg_quality", 90)); f.addRow("Quality", self.q)
        self.tiff = QComboBox(); [self.tiff.addItem(a, b) for a, b in TIFF_COMP]; f.addRow("TIFF compression", self.tiff)
        self.ico = {}
        h = QHBoxLayout()
        for s in (16, 32, 48, 64, 128, 256):
            c = QCheckBox(str(s)); c.setChecked(True); self.ico[s] = c; h.addWidget(c)
        f.addRow("ICO sizes", h)
        self.bg = (255, 255, 255); self.bgb = QPushButton("White"); self.bgb.clicked.connect(self._bg); f.addRow("Fill for formats without transparency", self.bgb)
        self.exif = QCheckBox("Keep EXIF metadata"); self.exif.setChecked(True); f.addRow(self.exif)
        n = QLabel("PNG, WebP, TIFF, GIF and ICO keep transparency. JPG/BMP flatten it onto the fill colour. GIF = static first frame."); n.setObjectName("note"); n.setWordWrap(True); f.addRow(n)

    def _bg(self):
        from PySide6.QtGui import QColor
        c = QColorDialog.getColor(QColor(*self.bg), self)
        if c.isValid(): self.bg = (c.red(), c.green(), c.blue()); self.bgb.setText("#%02X%02X%02X" % self.bg)

    def process(self, report, cancelled):
        fmt = ops.norm_fmt(self.fmt.currentText())
        data = ops.encode(self.src, fmt, quality=self.q.slider.value(), exif=self.exif.isChecked(), bg=self.bg, tiff_comp=self.tiff.currentData(),
                          ico_sizes=[s for s, c in self.ico.items() if c.isChecked()] or [256])
        return Result(decode(data), data, fmt, f"{fmt} · {ops.human(len(data))} (source {ops.human(self.src_bytes)})")


# ------------------------------------------------------------------ Transform
class TransformTab(ToolTab):
    live = True

    def build_options(self, lay):
        self.ops_list, self.proxy = [], None
        f = self.group("Rotate / flip")
        g = QGridLayout()
        for i, (t, op) in enumerate((("⟳ 90°", ("rot", 90)), ("⟲ 270°", ("rot", 270)), ("↻ 180°", ("rot", 180)),
                                     ("⇄ Flip horizontal", ("flip", "h")), ("⇅ Flip vertical", ("flip", "v")))):
            b = QPushButton(t); b.clicked.connect(lambda _=False, op=op: self._add(op)); g.addWidget(b, i // 2, i % 2)
        f.addRow(g)
        self.angle = QDoubleSpinBox(); self.angle.setRange(-180, 180); self.angle.setDecimals(1); self.angle.setSuffix(" °")
        self.fill = QComboBox(); self.fill.addItems(["Transparent", "White", "Black"])
        b = QPushButton("Apply free rotation"); b.clicked.connect(self._free)
        f.addRow("Free angle", self.angle); f.addRow("Empty corners", self.fill); f.addRow(b)
        g2 = self.group("Perspective correction")
        pb = QPushButton("Pick 4 corners…"); pb.clicked.connect(self._persp); g2.addRow(pb)
        u = QHBoxLayout()
        self.undo = QPushButton("Undo last"); self.undo.clicked.connect(self._undo)
        rs = QPushButton("Reset original"); rs.clicked.connect(self._reset); u.addWidget(self.undo); u.addWidget(rs)
        g2.addRow(u)
        self.fmt = QComboBox(); self.fmt.addItems(FMT_CHOICES); g2.addRow("Output format", self.fmt)
        n = QLabel("Non-destructive: edits are applied to the full-resolution image only when you save."); n.setObjectName("note"); n.setWordWrap(True); g2.addRow(n)

    def on_loaded(self):
        self.proxy = self.src.copy(); self.proxy.thumbnail((1100, 1100)); self.ops_list = []; self._refresh()

    def _refresh(self):
        if self.proxy is None: return
        try: self.cmp.set(1, ops.apply_ops(self.proxy, self.ops_list), f"{len(self.ops_list)} step(s) · full-res rendered on save")
        except Exception as e: QMessageBox.warning(self, "Error", str(e)); self.ops_list.pop(); self._refresh()

    def _add(self, op):
        if self.src is None: return
        self.ops_list.append(op); self._refresh()

    def _free(self):
        if self.src is None or not self.angle.value(): return
        fill = {"Transparent": None, "White": (255, 255, 255), "Black": (0, 0, 0)}[self.fill.currentText()]
        self._add(("free", self.angle.value(), fill))

    def _persp(self):
        if self.src is None: return
        cur = ops.apply_ops(self.proxy, self.ops_list); d = PerspectiveDialog(self, cur)
        if d.exec() and len(d.points()) == 4: self._add(("persp", d.points()))

    def _undo(self):
        if self.ops_list: self.ops_list.pop(); self._refresh()

    def _reset(self): self.ops_list = []; self._refresh()

    def process(self, report, cancelled):
        img = ops.apply_ops(self.src, self.ops_list); fmt = pick_fmt(self, self.fmt.currentText())
        if fmt in ("JPEG", "BMP") and img.mode == "RGBA": img = ops.flatten(img)
        return Result(img, None, fmt, f"{img.width}×{img.height} px")


# ------------------------------------------------------------------ Editor
class EditorTab(ToolTab):
    live = True

    def build_options(self, lay):
        self.p, self.hist, self.hi, self.proxy, self._load = dict(ops.EDIT_DEFAULTS), [dict(ops.EDIT_DEFAULTS)], 0, None, False
        f = self.group("Adjustments"); self.sl = {}
        for key, lo, hi in (("brightness", -100, 100), ("contrast", -100, 100), ("saturation", -100, 100),
                            ("sharpness", -100, 100), ("exposure", -100, 100), ("blur", 0, 20)):
            w = slider(lo, hi, 0, on_change=lambda v, k=key: self._set(k, v), on_release=self._commit); self.sl[key] = w; f.addRow(key.title(), w)
        g = self.group("Effects")
        self.gray = QCheckBox("Grayscale"); self.bw = QCheckBox("Black and white (threshold)"); self.auto = QCheckBox("Auto enhance (contrast)")
        self.bw.setText("Black and white (threshold)")
        for c, k in ((self.gray, "grayscale"), (self.bw, "bw"), (self.auto, "auto")):
            c.toggled.connect(lambda v, k=k: (self._set(k, v), self._commit())); g.addRow(c)
        self.thr = slider(0, 255, 128, on_change=lambda v: self._set("bw_threshold", v), on_release=self._commit); g.addRow("B&W threshold", self.thr)
        self.flt = QComboBox(); self.flt.addItems(ops.FILTER_NAMES); self.flt.currentTextChanged.connect(lambda t: (self._set("filter", t), self._commit())); g.addRow("Filter", self.flt)
        h = QHBoxLayout()
        self.ub, self.rb, rs = QPushButton("Undo"), QPushButton("Redo"), QPushButton("Reset original")
        self.ub.clicked.connect(lambda: self._step(-1)); self.rb.clicked.connect(lambda: self._step(1)); rs.clicked.connect(self._reset)
        for b in (self.ub, self.rb, rs): h.addWidget(b)
        g.addRow(h)
        self.fmt = QComboBox(); self.fmt.addItems(FMT_CHOICES); g.addRow("Output format", self.fmt)
        self.timer = QTimer(self); self.timer.setSingleShot(True); self.timer.setInterval(50); self.timer.timeout.connect(self._preview)
        self._btns()

    def on_loaded(self):
        self.proxy = self.src.copy(); self.proxy.thumbnail((1000, 1000)); self._reset(); 

    def _set(self, k, v):
        if self._load: return
        self.p[k] = v; self.timer.start()

    def _commit(self):
        if self._load or self.hist[self.hi] == self.p: return
        self.hist = self.hist[:self.hi + 1] + [dict(self.p)]; self.hi += 1; self._btns()

    def _btns(self): self.ub.setEnabled(self.hi > 0); self.rb.setEnabled(self.hi < len(self.hist) - 1)

    def _apply_to_widgets(self):
        self._load = True
        for k, w in self.sl.items(): w.slider.setValue(self.p[k])
        self.gray.setChecked(self.p["grayscale"]); self.bw.setChecked(self.p["bw"]); self.auto.setChecked(self.p["auto"])
        self.thr.slider.setValue(self.p["bw_threshold"]); self.flt.setCurrentText(self.p["filter"]); self._load = False
        self._preview(); self._btns()

    def _step(self, d):
        n = self.hi + d
        if 0 <= n < len(self.hist): self.hi = n; self.p = dict(self.hist[n]); self._apply_to_widgets()

    def _reset(self):
        self.p = dict(ops.EDIT_DEFAULTS); self.hist, self.hi = [dict(self.p)], 0; self._apply_to_widgets()

    def _preview(self):
        if self.proxy is not None: self.cmp.set(1, ops.apply_edits(self.proxy, self.p), "Preview (full quality applied on save)")

    def process(self, report, cancelled):
        img = ops.apply_edits(self.src, dict(self.p)); fmt = pick_fmt(self, self.fmt.currentText())
        return Result(img, None, fmt, f"{img.width}×{img.height} px")


# ------------------------------------------------------------------ Size controller
class SizeTab(ToolTab):
    run_label = "Apply + preview"

    def build_options(self, lay):
        f = self.group("Output size")
        self.fmt = QComboBox(); self.fmt.addItems(FMT_CHOICES[:5]); f.addRow("Format", self.fmt)
        self.use_t = QCheckBox("Control file size (KB / MB)"); self.use_t.setChecked(True); f.addRow(self.use_t)
        self.target = QDoubleSpinBox(); self.target.setRange(1, 99999); self.target.setValue(100)
        self.unit = QComboBox(); self.unit.addItems(["KB", "MB"])
        h = QHBoxLayout(); h.addWidget(self.target); h.addWidget(self.unit); f.addRow("Target size", h)
        self.down = QCheckBox("Allow scaling down to reach a smaller target"); self.down.setChecked(True); f.addRow(self.down)
        self.dim = QCheckBox("Also set dimensions"); f.addRow(self.dim)
        self.w, self.h = QSpinBox(), QSpinBox()
        for s in (self.w, self.h): s.setRange(1, 30000); s.setValue(1000)
        f.addRow("Width", self.w); f.addRow("Height", self.h)
        self.lock = QCheckBox("Maintain aspect ratio"); self.lock.setChecked(True); f.addRow(self.lock)
        self.q = slider(1, 100, 90); f.addRow("Quality (when not targeting size)", self.q)
        self.png = slider(0, 9, 9); f.addRow("PNG compression", self.png)
        n = QLabel("Reducing: quality/colours (then optional scaling) are lowered step by step.\nIncreasing (JPEG/PNG): harmless padding is added. "
                   "Increasing file size does NOT restore lost image quality.")
        n.setObjectName("note"); n.setWordWrap(True); f.addRow(n)
        self._b = False
        self.w.valueChanged.connect(lambda v: self._sync("w")); self.h.valueChanged.connect(lambda v: self._sync("h"))

    def on_loaded(self): self._b = True; self.w.setValue(self.src.width); self.h.setValue(self.src.height); self._b = False

    def _sync(self, who):
        if self._b or not self.lock.isChecked() or self.src is None: return
        self._b = True
        if who == "w": self.h.setValue(max(1, round(self.w.value() * self.src.height / self.src.width)))
        else: self.w.setValue(max(1, round(self.h.value() * self.src.width / self.src.height)))
        self._b = False

    def process(self, report, cancelled):
        img = ops.resize_to(self.src, self.w.value(), self.h.value()) if self.dim.isChecked() else self.src
        fmt = pick_fmt(self, self.fmt.currentText()); note = ""
        if not self.use_t.isChecked():
            data = ops.encode(img, fmt, quality=self.q.slider.value(), png_level=self.png.slider.value())
        else:
            tgt = int(self.target.value() * (1024 if self.unit.currentText() == "KB" else 1048576))
            base = ops.encode(img, fmt, quality=95 if fmt in ("JPEG", "WEBP") else 90, png_level=self.png.slider.value())
            if tgt > len(base):
                data, note = ops.pad_to_size(base, fmt, tgt)
            else:
                data, info = ops.fit_to_size(img, fmt, tgt, png_level=self.png.slider.value(), allow_downscale=self.down.isChecked(), cancelled=cancelled)
                note = info["note"]
        res = f"{ops.human(self.src_bytes)} → {ops.human(len(data))}"
        if self.use_t.isChecked():
            res += f"  (target {ops.human(tgt)}: {'reached' if len(data) <= tgt and abs(len(data) - tgt) < max(2048, tgt * .02) else 'not exactly reached'})"
        return Result(decode(data), data, fmt, res + (f"\n{note}" if note else ""))

    def show_result(self, res): self.cmp.set(1, res.img, res.info.split("\n")[0])


class ImageToolsPage(QWidget):
    def __init__(self, win):
        super().__init__()
        v = QVBoxLayout(self); v.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget(); v.addWidget(self.tabs)
        self.items = {}
        for name, cls in (("Compress", CompressTab), ("Resize", ResizeTab), ("Crop", CropTab), ("Convert", ConvertTab),
                          ("Rotate / Flip", TransformTab), ("Editor", EditorTab), ("Size Controller", SizeTab)):
            t = cls(win); self.items[name] = t; self.tabs.addTab(t, name)

    def open_tool(self, name, path=None):
        t = self.items.get(name)
        if t: self.tabs.setCurrentWidget(t)
        if path and t: t.load(path)
