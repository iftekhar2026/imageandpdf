"""Shared Qt widgets: previews, compare panel, worker threads, colour panel, crop widget, perspective picker."""
import io
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QPointF, QRectF, Qt, QThread, Signal
from PySide6.QtGui import QBrush, QColor, QCursor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QColorDialog, QDialog, QDialogButtonBox, QFileDialog, QGridLayout, QHBoxLayout, QLabel,
                               QLineEdit, QMessageBox, QPushButton, QSlider, QSpinBox, QVBoxLayout, QWidget)

from ..core import imageops as ops
from ..core.config import settings

_checker = None


def checker_brush():
    global _checker
    if _checker is None:
        pm = QPixmap(16, 16)
        pm.fill(QColor("#ffffff"))
        p = QPainter(pm)
        p.fillRect(0, 0, 8, 8, QColor("#d9d9d9")); p.fillRect(8, 8, 8, 8, QColor("#d9d9d9"))
        p.end()
        _checker = QBrush(pm)
    return _checker


def pil_to_pixmap(img, max_side=1600):
    im = img.convert("RGBA")
    if max(im.size) > max_side:
        im = im.copy(); im.thumbnail((max_side, max_side), Image.BILINEAR)
    data = im.tobytes("raw", "RGBA")
    qi = QImage(data, im.width, im.height, 4 * im.width, QImage.Format_RGBA8888).copy()
    return QPixmap.fromImage(qi)


class Preview(QWidget):
    filesDropped = Signal(list)

    def __init__(self, title="", drops=False):
        super().__init__()
        self.title, self.pm, self.alpha, self.hint = title, None, False, "Drop an image here"
        self.setMinimumSize(200, 160)
        self.setAcceptDrops(drops)
        self.drops = drops

    def set_image(self, img):
        self.alpha = img is not None and (img.mode == "RGBA" and ops.real_transparency(img))
        self.pm = pil_to_pixmap(img) if img is not None else None
        self.update()

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls(): e.acceptProposedAction()

    def dropEvent(self, e):
        self.filesDropped.emit([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing); p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(QPen(QColor(128, 128, 160, 90), 1, Qt.DashLine if self.drops and not self.pm else Qt.SolidLine))
        p.setBrush(QColor(0, 0, 0, 40)); p.drawRoundedRect(r, 12, 12)
        if self.pm:
            area = r.adjusted(8, 26, -8, -8)
            s = min(area.width() / self.pm.width(), area.height() / self.pm.height())
            w, h = self.pm.width() * s, self.pm.height() * s
            t = QRectF(area.center().x() - w / 2, area.center().y() - h / 2, w, h)
            if self.alpha: p.fillRect(t, checker_brush())
            p.drawPixmap(t, self.pm, QRectF(self.pm.rect()))
        elif self.drops:
            p.setPen(QColor(150, 155, 200)); p.drawText(r, Qt.AlignCenter, self.hint)
        p.setPen(QColor(150, 155, 200)); p.drawText(QRectF(r.left() + 12, r.top() + 6, r.width() - 24, 20), Qt.AlignLeft, self.title)


class ComparePanel(QWidget):
    def __init__(self, titles, cols=None, drops_first=False):
        super().__init__()
        g = QGridLayout(self); g.setContentsMargins(0, 0, 0, 0)
        self.views, self.infos = [], []
        cols = cols or len(titles)
        for i, t in enumerate(titles):
            v, lab = Preview(t, drops=(drops_first and i == 0)), QLabel("")
            lab.setObjectName("note"); lab.setAlignment(Qt.AlignCenter)
            box = QVBoxLayout(); box.addWidget(v, 1); box.addWidget(lab)
            g.addLayout(box, i // cols, i % cols)
            self.views.append(v); self.infos.append(lab)

    def set(self, i, img, info=""):
        self.views[i].set_image(img); self.infos[i].setText(info)


class Task(QThread):
    done, failed, progress = Signal(object), Signal(str), Signal(float, str)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self.fn, self._cancel = fn, False
        self.finished.connect(self.deleteLater)

    def cancel(self): self._cancel = True

    def run(self):
        try:
            self.done.emit(self.fn(lambda f, t="": self.progress.emit(f, t), lambda: self._cancel))
        except Exception as e:                       # shown to the user, never swallowed silently
            self.failed.emit(str(e) or e.__class__.__name__)


_live = set()


def run_task(parent, fn, on_done, on_fail=None, on_progress=None):
    t = Task(fn)
    _live.add(t)
    t.done.connect(on_done)
    t.failed.connect(on_fail or (lambda m: QMessageBox.warning(parent, "Error", m)))
    if on_progress: t.progress.connect(on_progress)
    t.finished.connect(lambda: _live.discard(t))
    t.start()
    return t


def slider(lo, hi, val, on_change=None, on_release=None):
    box, s, lab = QWidget(), QSlider(Qt.Horizontal), QLabel(str(val))
    s.setRange(lo, hi); s.setValue(val); lab.setMinimumWidth(34); lab.setAlignment(Qt.AlignRight)
    s.valueChanged.connect(lambda v: lab.setText(str(v)))
    if on_change: s.valueChanged.connect(on_change)
    if on_release: s.sliderReleased.connect(on_release)
    h = QHBoxLayout(box); h.setContentsMargins(0, 0, 0, 0); h.addWidget(s, 1); h.addWidget(lab)
    box.slider = s
    return box


def pick_image_files(parent, multi=False):
    flt = "Images (*.jpg *.jpeg *.jpe *.png *.webp *.bmp *.tif *.tiff *.gif *.ico);;All files (*)"
    d = settings.get("last_dir", "")
    if multi:
        fs, _ = QFileDialog.getOpenFileNames(parent, "Select images", d, flt)
    else:
        f, _ = QFileDialog.getOpenFileName(parent, "Select image", d, flt); fs = [f] if f else []
    if fs: settings.set("last_dir", str(Path(fs[0]).parent))
    return fs


# ------------------------------------------------------------------ colour panel
PRESETS = [("Pure White", "#FFFFFF"), ("Black", "#000000"), ("Blue", "#007BFF"), ("Dark Blue", "#003399"),
           ("Sky Blue", "#87CEEB"), ("Green", "#008000"), ("Red", "#FF0000"), ("Light Gray", "#D3D3D3"),
           ("Dark Gray", "#404040"), ("Yellow", "#FFFF00"), ("Pink", "#FFC0CB"), ("Purple", "#800080"),
           ("Orange", "#FFA500")]


class ColorPanel(QWidget):
    colorChanged = Signal(tuple)

    def __init__(self, initial=(255, 255, 255)):
        super().__init__()
        self.rgb = tuple(initial)
        v = QVBoxLayout(self); v.setContentsMargins(0, 0, 0, 0)
        g = QGridLayout(); g.setSpacing(5)
        for i, (name, hx) in enumerate(PRESETS):
            b = QPushButton(); b.setFixedSize(34, 34); b.setToolTip(f"{name} ({hx})")
            b.setStyleSheet(f"background:{hx}; border:2px solid #7f87b8; border-radius:17px; padding:0;")
            b.clicked.connect(lambda _=False, h=hx: self._commit(ops.hex_to_rgb(h), True))
            g.addWidget(b, i // 7, i % 7)
        v.addLayout(g)
        row = QHBoxLayout()
        self.hexe = QLineEdit("#FFFFFF"); self.hexe.setMaximumWidth(90); self.hexe.editingFinished.connect(self._hex)
        pick = QPushButton("Pick…"); pick.clicked.connect(self._pick)
        self.sw = QLabel(); self.sw.setFixedSize(34, 26)
        row.addWidget(self.sw); row.addWidget(self.hexe); row.addWidget(pick); row.addStretch(); v.addLayout(row)
        rr = QHBoxLayout(); self.spins = []
        for n in "RGB":
            s = QSpinBox(); s.setRange(0, 255); s.setPrefix(n + " "); s.valueChanged.connect(self._rgb)
            rr.addWidget(s); self.spins.append(s)
        v.addLayout(rr)
        v.addWidget(QLabel("Recently used"))
        self.recent = QHBoxLayout(); self.recent.setSpacing(4); v.addLayout(self.recent)
        self._fill_recent(); self.set_color(initial, emit=False)

    def _fill_recent(self):
        while self.recent.count():
            w = self.recent.takeAt(0).widget()
            if w: w.deleteLater()
        for hx in settings.get("recent_colors", [])[:10]:
            b = QPushButton(); b.setFixedSize(22, 22); b.setToolTip(hx)
            b.setStyleSheet(f"background:{hx}; border:1px solid #7f87b8; border-radius:11px; padding:0;")
            b.clicked.connect(lambda _=False, h=hx: self._commit(ops.hex_to_rgb(h), False))
            self.recent.addWidget(b)
        self.recent.addStretch()

    def set_color(self, rgb, emit=True):
        self.rgb = tuple(rgb)
        hx = "#%02X%02X%02X" % self.rgb
        self.hexe.setText(hx); self.sw.setStyleSheet(f"background:{hx}; border:1px solid #7f87b8; border-radius:6px;")
        for s, c in zip(self.spins, self.rgb):
            s.blockSignals(True); s.setValue(c); s.blockSignals(False)
        if emit: self.colorChanged.emit(self.rgb)

    def _commit(self, rgb, remember):
        self.set_color(rgb)
        if remember:
            settings.add_color("#%02X%02X%02X" % tuple(rgb)); self._fill_recent()

    def _hex(self):
        try: self._commit(ops.hex_to_rgb(self.hexe.text()), True)
        except ValueError:
            self.set_color(self.rgb, emit=False)
            QMessageBox.information(self, "Colour", "Enter a valid HEX colour such as #1A2B3C.")

    def _rgb(self):
        self.set_color(tuple(s.value() for s in self.spins))

    def _pick(self):
        c = QColorDialog.getColor(QColor(*self.rgb), self, "Choose colour")
        if c.isValid(): self._commit((c.red(), c.green(), c.blue()), True)


# ------------------------------------------------------------------ interactive crop
class CropWidget(QWidget):
    changed = Signal()
    HANDLES = ("tl", "t", "tr", "r", "br", "b", "bl", "l")

    def __init__(self):
        super().__init__()
        self.setMinimumSize(440, 340); self.setMouseTracking(True)
        self.base = self.work = self.pm = None
        self.angle, self.ratio, self.zoom, self.pan = 0.0, None, 1.0, QPointF()
        self.rect, self.drag = QRectF(), None

    # -- state
    def set_image(self, pil):
        self.base = pil.convert("RGBA"); self.base.thumbnail((1600, 1600)); self.angle = 0.0
        self._rebuild()

    def set_angle(self, a):
        self.angle = float(a); self._rebuild()

    def _rebuild(self):
        if self.base is None: return
        self.work = self.base.rotate(-self.angle, expand=True, resample=Image.BICUBIC, fillcolor=(255, 255, 255, 0)) if self.angle else self.base
        self.pm = pil_to_pixmap(self.work); self.zoom, self.pan = 1.0, QPointF()
        self.reset_rect(); self.changed.emit()

    def set_ratio(self, r):
        self.ratio = r
        if r: self.reset_rect(); self.changed.emit()

    def reset_rect(self):
        if self.work is None: return
        w, h = self.work.size
        if self.ratio:
            rw, rh = (h * self.ratio, h) if w / h > self.ratio else (w, w / self.ratio)
            rw, rh = rw * .9, rh * .9
        else:
            rw, rh = w * .8, h * .8
        self.rect = QRectF((w - rw) / 2, (h - rh) / 2, rw, rh); self.update()

    def norm_box(self):
        w, h = self.work.size; r = self.rect.normalized()
        return r.left() / w, r.top() / h, r.right() / w, r.bottom() / h

    def box_size_px(self, full):
        """crop size in pixels if applied to the full-resolution image"""
        rot = ops.rotate_free(full, self.angle) if self.angle else full
        x0, y0, x1, y1 = self.norm_box()
        return round((x1 - x0) * rot.width), round((y1 - y0) * rot.height)

    def crop_full(self, full):
        rot = ops.rotate_free(full, self.angle) if self.angle else full.convert("RGBA") if full.mode == "RGBA" else full
        x0, y0, x1, y1 = self.norm_box()
        box = (round(x0 * rot.width), round(y0 * rot.height), round(x1 * rot.width), round(y1 * rot.height))
        return ops.carry(full, rot.crop(box))

    # -- geometry
    def _s(self):
        w, h = self.work.size
        return min(self.width() / w, self.height() / h) * .95 * self.zoom

    def _origin(self):
        w, h = self.work.size; s = self._s()
        return QPointF(self.width() / 2 + self.pan.x() - w * s / 2, self.height() / 2 + self.pan.y() - h * s / 2)

    def _tw(self, p): o, s = self._origin(), self._s(); return QPointF(o.x() + p.x() * s, o.y() + p.y() * s)
    def _ti(self, p): o, s = self._origin(), self._s(); return QPointF((p.x() - o.x()) / s, (p.y() - o.y()) / s)

    def _hpos(self, r):
        cx, cy = r.center().x(), r.center().y()
        return {"tl": QPointF(r.left(), r.top()), "t": QPointF(cx, r.top()), "tr": QPointF(r.right(), r.top()),
                "r": QPointF(r.right(), cy), "br": QPointF(r.right(), r.bottom()), "b": QPointF(cx, r.bottom()),
                "bl": QPointF(r.left(), r.bottom()), "l": QPointF(r.left(), cy)}

    def _hit(self, pos):
        if self.work is None: return None
        for k, pt in self._hpos(self.rect.normalized()).items():
            q = self._tw(pt)
            if abs(q.x() - pos.x()) < 9 and abs(q.y() - pos.y()) < 9: return k
        return None

    # -- events
    def mousePressEvent(self, e):
        if self.work is None: return
        if e.button() in (Qt.RightButton, Qt.MiddleButton):
            self.drag = ("pan", e.position()); return
        h = self._hit(e.position())
        if h: self.drag = ("h", h, QRectF(self.rect.normalized()))
        elif self.rect.normalized().contains(self._ti(e.position())):
            self.drag = ("move", self._ti(e.position()) - self.rect.topLeft())

    def mouseMoveEvent(self, e):
        if self.work is None: return
        if not self.drag:
            h = self._hit(e.position())
            cur = {"tl": Qt.SizeFDiagCursor, "br": Qt.SizeFDiagCursor, "tr": Qt.SizeBDiagCursor, "bl": Qt.SizeBDiagCursor,
                   "t": Qt.SizeVerCursor, "b": Qt.SizeVerCursor, "l": Qt.SizeHorCursor, "r": Qt.SizeHorCursor}.get(h)
            self.setCursor(QCursor(cur) if cur else QCursor(Qt.SizeAllCursor if self.rect.normalized().contains(self._ti(e.position())) else Qt.ArrowCursor))
            return
        W, H = self.work.size
        if self.drag[0] == "pan":
            d = e.position() - self.drag[1]; self.pan += d; self.drag = ("pan", e.position())
        elif self.drag[0] == "move":
            p = self._ti(e.position()) - self.drag[1]; r = self.rect
            self.rect = QRectF(min(max(0, p.x()), W - r.width()), min(max(0, p.y()), H - r.height()), r.width(), r.height())
        else:
            _, h, r0 = self.drag; p = self._ti(e.position())
            x0, y0, x1, y1 = r0.left(), r0.top(), r0.right(), r0.bottom()
            px, py = min(max(0, p.x()), W), min(max(0, p.y()), H)
            if "l" in h: x0 = px
            if "r" in h: x1 = px
            if "t" in h: y0 = py
            if "b" in h: y1 = py
            if self.ratio:
                w, hh = abs(x1 - x0), abs(y1 - y0)
                if h in ("l", "r"):
                    nh = w / self.ratio; cy = (r0.top() + r0.bottom()) / 2; y0, y1 = cy - nh / 2, cy + nh / 2
                elif h in ("t", "b"):
                    nw = hh * self.ratio; cx = (r0.left() + r0.right()) / 2; x0, x1 = cx - nw / 2, cx + nw / 2
                else:
                    nh = w / self.ratio
                    if "t" in h: y0 = y1 - nh
                    else: y1 = y0 + nh
            if min(x0, x1) >= 0 and min(y0, y1) >= 0 and max(x0, x1) <= W and max(y0, y1) <= H and abs(x1 - x0) > 8 and abs(y1 - y0) > 8:
                self.rect = QRectF(QPointF(x0, y0), QPointF(x1, y1))
        self.update()

    def mouseReleaseEvent(self, e):
        if self.drag and self.drag[0] != "pan": self.rect = self.rect.normalized(); self.changed.emit()
        self.drag = None

    def wheelEvent(self, e):
        if self.work is None: return
        pos = e.position(); before = self._ti(pos)
        self.zoom = min(8.0, max(0.5, self.zoom * (1.15 ** (e.angleDelta().y() / 120))))
        self.pan += pos - self._tw(before)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.SmoothPixmapTransform); p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect_(), QColor(0, 0, 0, 60))
        if self.pm is None:
            p.setPen(QColor(150, 155, 200)); p.drawText(self.rect_(), Qt.AlignCenter, "Load an image to start cropping"); return
        o, s = self._origin(), self._s(); w, h = self.work.size
        img = QRectF(o.x(), o.y(), w * s, h * s)
        p.fillRect(img, checker_brush()); p.drawPixmap(img, self.pm, QRectF(self.pm.rect()))
        r = self.rect.normalized(); tl, br = self._tw(r.topLeft()), self._tw(r.bottomRight()); cr = QRectF(tl, br)
        dim = QColor(0, 0, 0, 150)
        for part in (QRectF(img.left(), img.top(), img.width(), cr.top() - img.top()),
                     QRectF(img.left(), cr.bottom(), img.width(), img.bottom() - cr.bottom()),
                     QRectF(img.left(), cr.top(), cr.left() - img.left(), cr.height()),
                     QRectF(cr.right(), cr.top(), img.right() - cr.right(), cr.height())):
            p.fillRect(part, dim)
        p.setPen(QPen(QColor("#ffffff"), 2)); p.setBrush(Qt.NoBrush); p.drawRect(cr)
        p.setPen(QPen(QColor(255, 255, 255, 110), 1))
        for i in (1, 2):
            p.drawLine(QPointF(cr.left() + cr.width() * i / 3, cr.top()), QPointF(cr.left() + cr.width() * i / 3, cr.bottom()))
            p.drawLine(QPointF(cr.left(), cr.top() + cr.height() * i / 3), QPointF(cr.right(), cr.top() + cr.height() * i / 3))
        p.setBrush(QColor("#7c5cff")); p.setPen(QPen(QColor("#ffffff"), 1.5))
        for pt in self._hpos(r).values():
            q = self._tw(pt); p.drawRect(QRectF(q.x() - 5, q.y() - 5, 10, 10))

    def rect_(self): return QRectF(self.rect_geom())
    def rect_geom(self): return super().rect()


# ------------------------------------------------------------------ perspective corner picker
class _Canvas(QWidget):
    def __init__(self, pm):
        super().__init__(); self.pm, self.pts = pm, []; self.setMinimumSize(640, 460)

    def _area(self):
        s = min(self.width() / self.pm.width(), self.height() / self.pm.height())
        w, h = self.pm.width() * s, self.pm.height() * s
        return QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)

    def mousePressEvent(self, e):
        a = self._area()
        if len(self.pts) < 4 and a.contains(e.position()):
            self.pts.append(((e.position().x() - a.left()) / a.width(), (e.position().y() - a.top()) / a.height()))
            self.update(); self.parent().changed()

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing); a = self._area()
        p.drawPixmap(a, self.pm, QRectF(self.pm.rect()))
        p.setPen(QPen(QColor("#22d3ee"), 2)); p.setBrush(QColor("#7c5cff"))
        pts = [QPointF(a.left() + x * a.width(), a.top() + y * a.height()) for x, y in self.pts]
        for i, q in enumerate(pts):
            p.drawEllipse(q, 6, 6)
            if i: p.drawLine(pts[i - 1], q)
        if len(pts) == 4: p.drawLine(pts[3], pts[0])


class PerspectiveDialog(QDialog):
    def __init__(self, parent, pil):
        super().__init__(parent); self.setWindowTitle("Perspective correction – click the 4 corners of the area to straighten")
        v = QVBoxLayout(self); self.cv = _Canvas(pil_to_pixmap(pil, 1200)); v.addWidget(self.cv)
        self.bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel); self.bb.button(QDialogButtonBox.Ok).setEnabled(False)
        reset = self.bb.addButton("Reset points", QDialogButtonBox.ResetRole); reset.clicked.connect(self._reset)
        self.bb.accepted.connect(self.accept); self.bb.rejected.connect(self.reject); v.addWidget(self.bb)

    def changed(self): self.bb.button(QDialogButtonBox.Ok).setEnabled(len(self.cv.pts) == 4)
    def _reset(self): self.cv.pts = []; self.cv.update(); self.changed()
    def points(self): return list(self.cv.pts)
