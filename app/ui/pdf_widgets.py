"""PDF-specific widgets: page thumbnail grid (reorderable), single-page viewer with print, signature placement canvas."""
from collections import deque
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton, QScrollArea, QSpinBox,
                               QVBoxLayout, QWidget, QMessageBox)

from ..core import pdfops
from ..core.pdfops import pymupdf


def pix_to_qimage(pix):
    fmt = QImage.Format_RGB888 if pix.n == 3 else QImage.Format_RGBA8888
    return QImage(pix.samples, pix.width, pix.height, pix.stride, fmt).copy()


class FileList(QListWidget):
    """List that supports internal drag-reordering AND dropping files from Explorer."""
    filesDropped = Signal(list)

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True); self.setDragDropMode(QListWidget.DragDrop); self.setDefaultDropAction(Qt.MoveAction)
        self.setSelectionMode(QListWidget.ExtendedSelection)

    def dragEnterEvent(self, e):
        e.acceptProposedAction() if (e.mimeData().hasUrls() or e.source() is self) else super().dragEnterEvent(e)

    def dragMoveEvent(self, e): e.acceptProposedAction()

    def dropEvent(self, e):
        if e.mimeData().hasUrls() and e.source() is not self:
            self.filesDropped.emit([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]); e.acceptProposedAction()
        else:
            super().dropEvent(e)

    def move_selected(self, d):
        rows = sorted((self.row(i) for i in self.selectedItems()), reverse=d > 0)
        for r in rows:
            n = r + d
            if 0 <= n < self.count():
                it = self.takeItem(r); self.insertItem(n, it); it.setSelected(True)

    def remove_selected(self):
        for it in self.selectedItems(): self.takeItem(self.row(it))


class PageGrid(QListWidget):
    TW, TH = 118, 156
    changed = Signal()

    def __init__(self, reorder=False):
        super().__init__()
        self.setViewMode(QListWidget.IconMode); self.setResizeMode(QListWidget.Adjust); self.setIconSize(QSize(self.TW, self.TH))
        self.setSpacing(8); self.setSelectionMode(QListWidget.ExtendedSelection); self.setWordWrap(True); self.setUniformItemSizes(True)
        if reorder:
            self.setMovement(QListWidget.Snap); self.setDragDropMode(QListWidget.InternalMove); self.setDefaultDropAction(Qt.MoveAction)
        else:
            self.setMovement(QListWidget.Static)
        self.docs, self.pending = {}, deque()
        self.timer = QTimer(self); self.timer.setSingleShot(True); self.timer.setInterval(5); self.timer.timeout.connect(self._tick)
        ph = QPixmap(self.TW, self.TH); ph.fill(QColor(120, 125, 160, 60)); self.placeholder = QIcon(ph)

    def _doc(self, path, pw):
        if path not in self.docs: self.docs[path] = pdfops.open_pdf(path, pw)
        return self.docs[path]

    def clear_all(self):
        self.clear(); self.pending.clear()
        for d in self.docs.values(): d.close()
        self.docs = {}

    def add_pages(self, path, pw, idxs=None, at=None):
        d = self._doc(path, pw); name = Path(path).stem[:14]
        for k, i in enumerate(range(d.page_count) if idxs is None else idxs):
            it = QListWidgetItem(self.placeholder, f"{i + 1}\n{name}")
            it.setData(Qt.UserRole, dict(path=str(path), pw=pw, idx=i, rot=0)); it.setSizeHint(QSize(self.TW + 14, self.TH + 44))
            it.setTextAlignment(Qt.AlignHCenter)
            self.insertItem(at + k, it) if at is not None else self.addItem(it)
            self.pending.append(it)
        self.timer.start(); self.changed.emit()

    def _tick(self):
        for _ in range(4):
            if not self.pending: return
            it = self.pending.popleft()
            try:
                if self.row(it) < 0: continue
                s = it.data(Qt.UserRole); page = self._doc(s["path"], s["pw"])[s["idx"]]
                r = page.rect; w, h = (r.height, r.width) if s["rot"] % 180 else (r.width, r.height)
                k = min(self.TW / w, self.TH / h)
                pix = page.get_pixmap(matrix=pymupdf.Matrix(k, k).prerotate(s["rot"]), alpha=False)
                it.setIcon(QIcon(QPixmap.fromImage(pix_to_qimage(pix))))
            except RuntimeError: continue
            except Exception: pass
        if self.pending: self.timer.start()

    def _items(self, selected):
        its = [self.item(i) for i in range(self.count())]
        return [i for i in its if i.isSelected()] if selected else its

    def spec(self, selected=False):
        return [(d["path"], d["pw"], d["idx"], d["rot"]) for d in (i.data(Qt.UserRole) for i in self._items(selected))]

    def selected_pages(self): return [d["idx"] for d in (i.data(Qt.UserRole) for i in self._items(True))]

    def rotate(self, delta, selected=True):
        for it in self._items(selected):
            d = it.data(Qt.UserRole); d["rot"] = (d["rot"] + delta) % 360; it.setData(Qt.UserRole, d); self.pending.append(it)
        self.timer.start(); self.changed.emit()

    def delete_selected(self):
        for it in self.selectedItems(): self.takeItem(self.row(it))
        self.changed.emit()

    def duplicate_selected(self):
        for it in sorted(self.selectedItems(), key=self.row, reverse=True):
            d = dict(it.data(Qt.UserRole)); n = QListWidgetItem(it.icon(), it.text()); n.setData(Qt.UserRole, d)
            n.setSizeHint(it.sizeHint()); n.setTextAlignment(Qt.AlignHCenter); self.insertItem(self.row(it) + 1, n)
        self.changed.emit()

    def move_selected(self, d):
        rows = sorted((self.row(i) for i in self.selectedItems()), reverse=d > 0)
        for r in rows:
            n = r + d
            if 0 <= n < self.count():
                it = self.takeItem(r); self.insertItem(n, it); it.setSelected(True)
        self.changed.emit()

    def dropEvent(self, e):
        super().dropEvent(e); self.changed.emit()


class PdfViewer(QWidget):
    """Single page viewer: navigation, zoom, print. Renders one page at a time (low RAM)."""

    def __init__(self, with_print=True):
        super().__init__()
        self.doc, self.path = None, None
        v = QVBoxLayout(self); v.setContentsMargins(0, 0, 0, 0)
        bar = QHBoxLayout()
        self.prev, self.next = QPushButton("◀"), QPushButton("▶")
        self.spin = QSpinBox(); self.spin.setRange(1, 1); self.lab = QLabel("")
        self.zoom = QComboBox(); self.zoom.addItems(["Fit width", "50%", "75%", "100%", "150%", "200%"])
        for w in (self.prev, self.next): w.setFixedWidth(40)
        bar.addWidget(self.prev); bar.addWidget(self.spin); bar.addWidget(self.lab); bar.addWidget(self.next); bar.addStretch(); bar.addWidget(QLabel("Zoom")); bar.addWidget(self.zoom)
        if with_print:
            self.print_btn = QPushButton("🖨 Print…"); self.print_btn.clicked.connect(self.print_dialog); bar.addWidget(self.print_btn)
        v.addLayout(bar)
        self.area = QScrollArea(); self.area.setWidgetResizable(True); self.img = QLabel("No PDF loaded"); self.img.setAlignment(Qt.AlignCenter)
        self.area.setWidget(self.img); v.addWidget(self.area, 1)
        self.prev.clicked.connect(lambda: self.spin.setValue(self.spin.value() - 1)); self.next.clicked.connect(lambda: self.spin.setValue(self.spin.value() + 1))
        self.spin.valueChanged.connect(self.render); self.zoom.currentIndexChanged.connect(self.render)

    def load(self, path, pw=None):
        self.close_doc()
        try: self.doc = pdfops.open_pdf(path, pw)
        except Exception as e: self.img.setText(str(e)); return False
        self.path = path; self.spin.blockSignals(True); self.spin.setRange(1, max(1, self.doc.page_count)); self.spin.setValue(1); self.spin.blockSignals(False)
        self.lab.setText(f"/ {self.doc.page_count}"); self.render(); return True

    def close_doc(self):
        if self.doc: self.doc.close()
        self.doc = None; self.img.setPixmap(QPixmap()); self.img.setText("No PDF loaded")

    def render(self, *_):
        if not self.doc or self.doc.page_count == 0: return
        pg = self.doc[self.spin.value() - 1]; z = self.zoom.currentText()
        if z == "Fit width": k = max(0.2, (self.area.viewport().width() - 24) / pg.rect.width)
        else: k = int(z[:-1]) / 100.0 * (96 / 72)
        pix = pg.get_pixmap(matrix=pymupdf.Matrix(k, k), alpha=False)
        self.img.setPixmap(QPixmap.fromImage(pix_to_qimage(pix)))

    def print_dialog(self):
        if not self.doc: QMessageBox.information(self, "Print", "Open a PDF first."); return
        from PySide6.QtPrintSupport import QPrintDialog, QPrinter
        pr = QPrinter(QPrinter.HighResolution); dlg = QPrintDialog(pr, self); dlg.setOption(QPrintDialog.PrintPageRange, True)
        dlg.setMinMax(1, self.doc.page_count)
        if dlg.exec():
            a, b = (pr.fromPage(), pr.toPage()) if pr.printRange() == QPrinter.PageRange else (1, self.doc.page_count)
            try: self.print_to(pr, a or 1, b or self.doc.page_count)
            except Exception as e: QMessageBox.warning(self, "Print failed", str(e))

    def print_to(self, printer, a=1, b=None):
        from PySide6.QtGui import QPageLayout
        b = b or self.doc.page_count; pw_ = lambda i: self.doc[i].rect
        orient = lambda i: QPageLayout.Landscape if pw_(i).width > pw_(i).height else QPageLayout.Portrait
        printer.setPageOrientation(orient(a - 1)); p = QPainter(printer); cur = orient(a - 1)
        for i in range(a - 1, b):
            if i > a - 1:
                if orient(i) != cur: cur = orient(i); printer.setPageOrientation(cur)
                printer.newPage()
            img = pix_to_qimage(self.doc[i].get_pixmap(dpi=200, alpha=False)); rect = printer.pageRect(QPrinter_unit())
            s = img.scaled(int(rect.width()), int(rect.height()), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            p.drawImage(int((rect.width() - s.width()) / 2), int((rect.height() - s.height()) / 2), s)
        p.end()


def QPrinter_unit():
    from PySide6.QtPrintSupport import QPrinter
    return QPrinter.DevicePixel


class SigCanvas(QWidget):
    """Shows a page; the signature image can be dragged (move), resized (corner handle / wheel) and rotated (set externally)."""
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.setMinimumSize(420, 520); self.page = None; self.sig = None
        self.cx, self.cy, self.wfrac, self.rot = 0.7, 0.85, 0.25, 0.0
        self.mode, self._cache = None, (None, None)

    def set_page(self, pil):
        im = pil.convert("RGB"); self.page = QPixmap.fromImage(QImage(im.tobytes("raw", "RGB"), im.width, im.height, 3 * im.width, QImage.Format_RGB888).copy()); self.update()

    def set_sig(self, pil): self.sig = pil; self._cache = (None, None); self.update()

    def _prect(self):
        if not self.page: return QRectF()
        s = min((self.width() - 10) / self.page.width(), (self.height() - 10) / self.page.height())
        w, h = self.page.width() * s, self.page.height() * s
        return QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)

    def _overlay(self):
        R = self._prect(); key = (round(self.wfrac, 3), round(self.rot, 1), round(R.width()), id(self.sig))
        if self._cache[0] != key:
            im, w, h = pdfops.signature_image(self.sig, R.width(), self.wfrac, self.rot)
            self._cache = (key, (QPixmap.fromImage(QImage(im.tobytes("raw", "RGBA"), im.width, im.height, 4 * im.width, QImage.Format_RGBA8888).copy()), w, h))
        return self._cache[1]

    def _bbox(self):
        R = self._prect(); pm, w, h = self._overlay(); x, y = R.left() + self.cx * R.width(), R.top() + self.cy * R.height()
        return QRectF(x - w / 2, y - h / 2, w, h)

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.SmoothPixmapTransform); R = self._prect()
        if not self.page: p.drawText(self.rect(), Qt.AlignCenter, "Open a PDF"); return
        p.fillRect(R.adjusted(3, 3, 3, 3), QColor(0, 0, 0, 60)); p.drawPixmap(R, self.page, QRectF(self.page.rect()))
        if self.sig is not None:
            b = self._bbox(); pm = self._overlay()[0]; p.drawPixmap(b, pm, QRectF(pm.rect()))
            p.setPen(QPen(QColor("#7c5cff"), 1.5, Qt.DashLine)); p.drawRect(b); p.setBrush(QColor("#7c5cff")); p.drawRect(QRectF(b.right() - 6, b.bottom() - 6, 12, 12))

    def mousePressEvent(self, e):
        if self.sig is None or not self.page: return
        b = self._bbox(); pos = e.position()
        if abs(pos.x() - b.right()) < 10 and abs(pos.y() - b.bottom()) < 10:
            c = b.center(); self.mode = ("resize", ((pos.x() - c.x()) ** 2 + (pos.y() - c.y()) ** 2) ** .5, self.wfrac)
        elif b.contains(pos): self.mode = ("move", pos - b.center())

    def mouseMoveEvent(self, e):
        if not self.mode: return
        R = self._prect(); pos = e.position()
        if self.mode[0] == "move":
            c = pos - self.mode[1]; self.cx = min(1, max(0, (c.x() - R.left()) / R.width())); self.cy = min(1, max(0, (c.y() - R.top()) / R.height()))
        else:
            c = self._bbox().center(); d = ((pos.x() - c.x()) ** 2 + (pos.y() - c.y()) ** 2) ** .5
            self.wfrac = min(0.9, max(0.03, self.mode[2] * d / max(self.mode[1], 1)))
        self.update(); self.changed.emit()

    def mouseReleaseEvent(self, e): self.mode = None

    def wheelEvent(self, e):
        if self.sig is None: return
        self.wfrac = min(0.9, max(0.03, self.wfrac * (1.06 ** (e.angleDelta().y() / 120)))); self.update(); self.changed.emit()
