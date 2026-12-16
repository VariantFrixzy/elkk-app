"""Which sound the mouse makes, on every control: buttons, switches, boxes, sliders, tabs, lists and menus."""
from __future__ import annotations

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QAbstractSlider, QAbstractSpinBox, QComboBox, QMenu,
                               QScrollBar, QTabBar)

from .sounds import sounds
from .widgets import Switch

WHOLE = (QAbstractButton, QComboBox, QAbstractSlider, QAbstractSpinBox)     # one control, one hover sound


class UiSounds:
    """Fed every event of the app."""

    def __init__(self) -> None:
        self._over: tuple | None = None         # the tab, row or menu entry under the mouse

    def event(self, obj, e) -> None:
        t = e.type()
        if t == QEvent.Show:
            # tab bars and list rows are parts of one widget: ask to be told when the mouse moves over them
            if isinstance(obj, QTabBar):
                obj.setAttribute(Qt.WA_Hover)
            elif isinstance(obj, QAbstractItemView):
                obj.viewport().setAttribute(Qt.WA_Hover)
        elif t == QEvent.Enter:
            if isinstance(obj, WHOLE) and not isinstance(obj, QScrollBar) and obj.isEnabled():
                sounds.play("hover")
        elif t in (QEvent.HoverEnter, QEvent.HoverMove, QEvent.MouseMove):
            part = self._part(obj, e)
            if part and part != self._over:
                sounds.play("hover")
            if part is not None or isinstance(obj, (QTabBar, QMenu)):
                self._over = part
        elif t == QEvent.HoverLeave:
            self._over = None
        elif t == QEvent.MouseButtonRelease:
            if isinstance(obj, Switch):
                if obj.isEnabled():
                    sounds.play("off" if obj.isChecked() else "on")     # state flips right after this
            elif isinstance(obj, (QAbstractButton, QComboBox)):
                if obj.isEnabled():
                    sounds.play("click")
            elif self._part(obj, e):
                sounds.play("click")

    def _part(self, obj, e) -> tuple | None:
        """The enabled tab, row or menu entry at the mouse, if `obj` is a widget made of such parts."""
        if isinstance(obj, QTabBar):
            i = obj.tabAt(e.position().toPoint())
            return (id(obj), i) if i >= 0 and obj.isTabEnabled(i) else None
        if isinstance(obj, QMenu):
            a = obj.actionAt(e.position().toPoint())
            return (id(obj), a.text()) if a and a.isEnabled() and not a.isSeparator() else None
        view = obj.parent() if obj.isWidgetType() else None
        if isinstance(view, QAbstractItemView) and view.viewport() is obj:
            index = view.indexAt(e.position().toPoint())
            if index.isValid() and index.flags() & Qt.ItemIsEnabled:
                return id(obj), index.row(), index.parent().row()
        return None
