"""Dark theme (Fusion + stylesheet)."""
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

ACCENT = "#9fd18b"
BG, PANEL, FIELD, LINE, TEXT, MUTED = "#15181a", "#1c2124", "#101315", "#2b3236", "#e6ebe8", "#8a9690"

QSS = f"""
* {{ font-family: 'Segoe UI'; font-size: 9pt; }}
QMainWindow, QDialog, QDockWidget > QWidget {{ background: {BG}; color: {TEXT}; }}
QWidget {{ color: {TEXT}; }}
QDockWidget {{ titlebar-close-icon: none; }}
QDockWidget::title {{ background: {PANEL}; padding: 5px 8px; border-bottom: 1px solid {LINE}; font-weight: 600; }}
QMenuBar {{ background: {PANEL}; }} QMenuBar::item:selected {{ background: {LINE}; }}
QMenu {{ background: {PANEL}; border: 1px solid {LINE}; }} QMenu::item {{ padding: 5px 24px; }}
QMenu::item:selected {{ background: #2a3a30; }} QMenu::separator {{ height: 1px; background: {LINE}; margin: 4px 8px; }}
QListWidget, QTreeWidget, QTableWidget, QPlainTextEdit, QTextEdit, QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background: {FIELD}; border: 1px solid {LINE}; border-radius: 4px; selection-background-color: #2f4a38; padding: 3px 5px; }}
QListWidget::item, QTreeWidget::item {{ padding: 3px 2px; }}
QListWidget::item:selected, QTreeWidget::item:selected {{ background: #2f4a38; color: #fff; }}
QPushButton {{ background: #262e32; border: 1px solid {LINE}; border-radius: 4px; padding: 5px 12px; }}
QPushButton:hover {{ background: #2f393e; }} QPushButton:pressed {{ background: #222a2e; }}
QPushButton:disabled {{ color: #5a6560; }}
QPushButton#primary {{ background: {ACCENT}; color: #0e1a10; border: none; font-weight: 600; }}
QPushButton#primary:hover {{ background: #b3e19f; }}
QPushButton#danger {{ background: #c0504d; color: white; border: none; font-weight: 600; }}
QPushButton#danger:hover {{ background: #d4625f; }}
QToolButton {{ background: transparent; border: 1px solid transparent; border-radius: 4px; padding: 3px 6px; }}
QToolButton:hover {{ background: #2a3338; border-color: {LINE}; }}
QTabWidget::pane {{ border: 1px solid {LINE}; border-radius: 4px; top: -1px; }}
QTabBar::tab {{ background: {PANEL}; padding: 6px 14px; border: 1px solid {LINE}; border-bottom: none; margin-right: 2px;
    border-top-left-radius: 4px; border-top-right-radius: 4px; }}
QTabBar::tab:selected {{ background: {BG}; color: {ACCENT}; }}
QSlider::groove:horizontal {{ height: 4px; background: {LINE}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {ACCENT}; width: 12px; margin: -5px 0; border-radius: 6px; }}
QSlider::sub-page:horizontal {{ background: #5d8a52; border-radius: 2px; }}
QScrollBar:vertical {{ background: {BG}; width: 10px; }} QScrollBar::handle:vertical {{ background: #333c41; border-radius: 5px; min-height: 24px; }}
QScrollBar:horizontal {{ background: {BG}; height: 10px; }} QScrollBar::handle:horizontal {{ background: #333c41; border-radius: 5px; min-width: 24px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QGroupBox {{ border: 1px solid {LINE}; border-radius: 6px; margin-top: 12px; padding-top: 8px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; color: {MUTED}; }}
QCheckBox::indicator {{ width: 15px; height: 15px; border: 1px solid #44504f; border-radius: 3px; background: {FIELD}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}
QStatusBar {{ background: {PANEL}; border-top: 1px solid {LINE}; }} QStatusBar QLabel {{ padding: 0 8px; color: {MUTED}; }}
QToolTip {{ background: {PANEL}; color: {TEXT}; border: 1px solid {LINE}; }}
QHeaderView::section {{ background: {PANEL}; border: none; border-bottom: 1px solid {LINE}; padding: 4px; }}
"""


def apply(app: QApplication) -> None:
    app.setStyle("Fusion")
    p = QPalette()
    p.setColor(QPalette.Window, QColor(BG))
    p.setColor(QPalette.WindowText, QColor(TEXT))
    p.setColor(QPalette.Base, QColor(FIELD))
    p.setColor(QPalette.AlternateBase, QColor(PANEL))
    p.setColor(QPalette.Text, QColor(TEXT))
    p.setColor(QPalette.Button, QColor(PANEL))
    p.setColor(QPalette.ButtonText, QColor(TEXT))
    p.setColor(QPalette.Highlight, QColor("#2f4a38"))
    p.setColor(QPalette.HighlightedText, QColor("#ffffff"))
    p.setColor(QPalette.ToolTipBase, QColor(PANEL))
    p.setColor(QPalette.ToolTipText, QColor(TEXT))
    app.setPalette(p)
    app.setStyleSheet(QSS)
