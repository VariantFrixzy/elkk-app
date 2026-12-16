"""Theme start-up. The look itself (and every option for it) lives in looks.py."""
from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtWidgets import QApplication

from ..engine import data_dir
from . import looks


def apply(app: QApplication, root=None) -> None:
    # keep the preview's native window from turning its neighbours native (they must stay see-through)
    QCoreApplication.setAttribute(Qt.AA_DontCreateNativeWidgetSiblings, True)
    app.setStyle("Fusion")
    looks.look.load(root or data_dir())
    looks.look.load_bundled_fonts()
    looks.apply(app)
