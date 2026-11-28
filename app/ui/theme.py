DARK = dict(bg="#0f1220", panel="#171b2e", card="#1e2340", card2="#252b4d", text="#e8ebff", sub="#9aa3cf",
            accent="#7c5cff", accent2="#22d3ee", border="#2c3359", input="#12162a", danger="#ff5c7a")
LIGHT = dict(bg="#f3f5fb", panel="#ffffff", card="#ffffff", card2="#eceffa", text="#1b2038", sub="#5a6390",
             accent="#5b3df5", accent2="#0891b2", border="#d5daf0", input="#f7f8fd", danger="#d6204a")


def palette(name):
    return DARK if name == "dark" else LIGHT


def qss(name="dark"):
    c = palette(name)
    return f"""
* {{ font-family: 'Segoe UI','Noto Sans Bengali','Nirmala UI',sans-serif; font-size: 13px; }}
QMainWindow, QDialog, QWidget#root {{ background: {c['bg']}; }}
QWidget {{ color: {c['text']}; }}
QLabel {{ background: transparent; }}
QLabel#h1 {{ font-size: 24px; font-weight: 700; }}
QLabel#h2 {{ font-size: 15px; font-weight: 600; }}
QLabel#sub {{ color: {c['sub']}; }}
QLabel#note {{ color: {c['sub']}; font-size: 12px; }}
QFrame#sidebar {{ background: {c['panel']}; border-right: 1px solid {c['border']}; }}
QPushButton#nav {{ text-align: left; padding: 11px 16px; border: none; border-radius: 10px; background: transparent; color: {c['sub']}; font-size: 14px; }}
QPushButton#nav:hover {{ background: {c['card2']}; color: {c['text']}; }}
QPushButton#nav:checked {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {c['accent']}, stop:1 {c['accent2']}); color: white; font-weight: 600; }}
QFrame#card, QGroupBox {{ background: {c['card']}; border: 1px solid {c['border']}; border-radius: 14px; }}
QGroupBox {{ margin-top: 14px; padding: 14px 10px 10px 10px; font-weight: 600; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 14px; padding: 0 6px; color: {c['sub']}; }}
QPushButton#tool {{ text-align: left; padding: 16px; border-radius: 16px; border: 1px solid {c['border']};
   background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 {c['card']}, stop:1 {c['card2']}); font-size: 14px; font-weight: 600; }}
QPushButton#tool:hover {{ border: 1px solid {c['accent']}; }}
QPushButton {{ padding: 8px 16px; border-radius: 9px; background: {c['card2']}; border: 1px solid {c['border']}; }}
QPushButton:hover {{ border: 1px solid {c['accent']}; }}
QPushButton:disabled {{ color: {c['sub']}; background: {c['panel']}; }}
QPushButton#primary {{ border: none; color: white; font-weight: 600;
   background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {c['accent']}, stop:1 {c['accent2']}); }}
QPushButton#primary:disabled {{ background: {c['card2']}; color: {c['sub']}; }}
QPushButton#danger {{ color: {c['danger']}; }}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit, QTextEdit {{ background: {c['input']}; border: 1px solid {c['border']}; border-radius: 8px; padding: 5px 8px; selection-background-color: {c['accent']}; }}
QComboBox QAbstractItemView {{ background: {c['panel']}; selection-background-color: {c['accent']}; border: 1px solid {c['border']}; }}
QListWidget {{ background: {c['input']}; border: 1px solid {c['border']}; border-radius: 10px; padding: 4px; }}
QListWidget::item {{ padding: 6px; border-radius: 6px; }}
QListWidget::item:selected {{ background: {c['accent']}; color: white; }}
QTabWidget::pane {{ border: none; }}
QTabBar::tab {{ padding: 9px 16px; margin-right: 4px; border-radius: 9px; background: {c['panel']}; color: {c['sub']}; }}
QTabBar::tab:selected {{ background: {c['card2']}; color: {c['text']}; font-weight: 600; border-bottom: 2px solid {c['accent']}; }}
QProgressBar {{ background: {c['input']}; border: 1px solid {c['border']}; border-radius: 8px; text-align: center; height: 16px; }}
QProgressBar::chunk {{ border-radius: 7px; background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {c['accent']}, stop:1 {c['accent2']}); }}
QSlider::groove:horizontal {{ height: 6px; background: {c['input']}; border-radius: 3px; }}
QSlider::sub-page:horizontal {{ background: {c['accent']}; border-radius: 3px; }}
QSlider::handle:horizontal {{ width: 16px; height: 16px; margin: -5px 0; border-radius: 8px; background: {c['text']}; }}
QCheckBox::indicator, QRadioButton::indicator {{ width: 16px; height: 16px; }}
QScrollArea {{ border: none; background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; }}
QScrollBar::handle:vertical {{ background: {c['border']}; border-radius: 5px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QToolTip {{ background: {c['panel']}; color: {c['text']}; border: 1px solid {c['border']}; }}
"""
