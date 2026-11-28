from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QApplication, QButtonGroup, QFrame, QHBoxLayout, QLabel, QMainWindow, QPushButton, QStackedWidget, QVBoxLayout, QWidget)

from ..core import config
from ..core.config import settings
from . import theme
from .ai_tools import AIToolsPage
from .batch_page import BatchPage
from .image_tools import ImageToolsPage
from .pdf_tools import PdfToolsPage
from .pages import AboutPage, Dashboard, RecentPage, SettingsPage

NAV = [("🏠  Dashboard", "dash"), ("🖼  Image Tools", "image"), ("✨  AI Image Tools", "ai"), ("📄  PDF Tools", "pdf"), ("📦  Batch Processing", "batch"),
       ("🕘  Recent Files", "recent"), ("⚙  Settings", "settings"), ("ℹ  About", "about")]


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(config.APP_NAME); self.resize(1360, 840); self.setMinimumSize(1100, 700)
        self.bg_subject = self.bg_original = None
        root = QWidget(); root.setObjectName("root"); self.setCentralWidget(root)
        h = QHBoxLayout(root); h.setContentsMargins(0, 0, 0, 0); h.setSpacing(0)
        side = QFrame(); side.setObjectName("sidebar"); side.setFixedWidth(230); sv = QVBoxLayout(side); sv.setContentsMargins(12, 16, 12, 12)
        logo = QLabel("PDF & Image\nToolbox Pro"); logo.setObjectName("h2"); sv.addWidget(logo); sv.addSpacing(10)
        self.stack = QStackedWidget(); self.group = QButtonGroup(self); self.group.setExclusive(True); self.idx = {}
        self.dashboard, self.image_page, self.ai_page = Dashboard(self), ImageToolsPage(self), AIToolsPage(self)
        self.pdf_page = PdfToolsPage(self)
        self.batch_page, self.recent_page = BatchPage(self), RecentPage(self)
        pages = {"dash": self.dashboard, "image": self.image_page, "ai": self.ai_page, "pdf": self.pdf_page, "batch": self.batch_page,
                 "recent": self.recent_page, "settings": SettingsPage(self), "about": AboutPage(self)}
        for i, (label, key) in enumerate(NAV):
            b = QPushButton(label); b.setObjectName("nav"); b.setCheckable(True); b.clicked.connect(lambda _=False, k=key: self.go(k))
            sv.addWidget(b); self.group.addButton(b); self.idx[key] = (i, b)
            w = QWidget(); l = QVBoxLayout(w); l.setContentsMargins(22, 18, 22, 18); l.addWidget(pages[key]); self.stack.addWidget(w)
        sv.addStretch(); v = QLabel(f"v{config.VERSION} · Image + PDF"); v.setObjectName("note"); sv.addWidget(v)
        h.addWidget(side); h.addWidget(self.stack, 1)
        self.apply_theme(settings.get("theme", "dark")); self.go("dash")

    def go(self, key, tool=None, path=None):
        i, b = self.idx[key]; self.stack.setCurrentIndex(i); b.setChecked(True)
        if key == "image" and tool: self.image_page.open_tool(tool, path)
        if key == "ai" and isinstance(tool, int): self.ai_page.tabs.setCurrentIndex(tool)
        if key == "pdf": (self.pdf_page.open_tool(tool, path) if tool else self.pdf_page.stack.setCurrentIndex(0))
        if key == "dash": self.dashboard.refresh()

    def note_recent(self): self.recent_page.refresh()

    def apply_theme(self, name):
        QApplication.instance().setStyleSheet(theme.qss(name))
