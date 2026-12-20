"""Customize page: appearance and layout options (the same set as ELKK Tweaks)."""
from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QColor, QFontDatabase
from PySide6.QtWidgets import (QApplication, QColorDialog, QComboBox, QFileDialog, QGridLayout, QHBoxLayout, QInputDialog, QLineEdit,
                               QMessageBox, QPushButton, QStackedWidget, QTabBar, QVBoxLayout, QWidget)

from .effects import IMAGE_EXT, VIDEO_EXT, page_in
from . import importers
from .looks import ACCENTS, CLIPS_BLOCKS, DEFAULTS, LOGO_PARTS, NAV_PAGES, PC_FONTS, STUDIO_BLOCKS, look
from .widgets import Card, Page, Switch, button, label, row, slider

LIMITS = {"bg": 80, "font": 10}     # MB
APPEARANCE_KEYS = list(DEFAULTS)
FILE_KEYS = ("bg_file", "own_font")


def combo(items, current, on, width: int = 190) -> QComboBox:
    c = QComboBox()
    for value, text in items:
        c.addItem(text, value)
    c.setCurrentIndex(max(0, c.findData(current)))
    c.setFixedWidth(look.s(width))
    c.setCursor(Qt.PointingHandCursor)
    c.currentIndexChanged.connect(lambda i: on(c.itemData(i)))
    return c


def switch(key: str, on=None) -> Switch:
    return Switch(look[key], lambda v: (look.set(key, v), on and on(v)))


def pct(x: float) -> str:
    return f"{round(x * 100)}%"


class Swatch(QPushButton):
    def __init__(self, css: str, text: str = "", on: bool = False, click=None, size: int = 30) -> None:
        super().__init__(text)
        self.setCursor(Qt.PointingHandCursor)
        ring = look.colors()["text"] if on else "transparent"
        h = look.s(size)
        self.setStyleSheet(f"QPushButton{{background:{css};border:2px solid {ring};border-radius:{h // 2 if not text else look.s(10)}px;"
                           f"padding:0 {look.s(10)}px;}} QPushButton:hover{{border-color:{look.colors()['muted']};}}")
        self.setFixedHeight(h)
        if not text:
            self.setFixedWidth(h)
        if click:
            self.clicked.connect(lambda _=False: click())


class Customize(Page):
    # main tab -> its sub-tabs. Each sub-tab is built by the method of the same name with "_" in front.
    TABS = [("Style", [("themes", "Colors"), ("lookfeel", "Look"), ("background", "Background")]),
            ("Layout", [("sidebar", "Sidebar"), ("pages", "Page order")]),
            ("Import && share", [("share", "Import && share")])]

    def __init__(self, win) -> None:
        super().__init__("Customize", "Make Elkk Studio and look the way you like.")
        self.win = win
        self._last: dict[int, int] = {}         # main tab -> the sub-tab last open there
        self.tabs, self.subs = QTabBar(), QTabBar()
        self.subs.setObjectName("sub")
        for bar in (self.tabs, self.subs):
            bar.setDrawBase(False)
            bar.setExpanding(False)
            bar.setCursor(Qt.PointingHandCursor)
            self.body.addWidget(bar)
        for name, _ in self.TABS:
            self.tabs.addTab(name)
        self.host = QWidget()
        self.hv = QVBoxLayout(self.host)
        self.hv.setContentsMargins(0, 0, 0, 0)
        self.hv.setSpacing(look.s(12))
        self.body.addWidget(self.host)
        self.body.addStretch()
        self._fill_subs(0)
        self.tabs.currentChanged.connect(self._main_changed)
        self.subs.currentChanged.connect(self._sub_changed)
        self.redraw()

    def _fill_subs(self, i: int) -> None:
        self.subs.blockSignals(True)
        while self.subs.count():
            self.subs.removeTab(0)
        for _, name in self.TABS[i][1]:
            self.subs.addTab(name)
        self.subs.setCurrentIndex(self._last.get(i, 0))
        self.subs.setVisible(len(self.TABS[i][1]) > 1)
        self.subs.blockSignals(False)

    def _main_changed(self, i: int) -> None:
        self._fill_subs(i)
        self.redraw(animate=True)

    def _sub_changed(self, j: int) -> None:
        self._last[self.tabs.currentIndex()] = j
        self.redraw(animate=True)

    def open_tab(self, key: str) -> None:
        i, j = next((i, j) for i, (_, subs) in enumerate(self.TABS) for j, (k, _n) in enumerate(subs) if k == key)
        self._last[i] = j
        self.tabs.blockSignals(True)
        self.tabs.setCurrentIndex(i)
        self.tabs.blockSignals(False)
        self._fill_subs(i)
        self.redraw(animate=True)

    def redraw(self, animate: bool = False) -> None:
        pos = self.verticalScrollBar().value()
        self.widget().setUpdatesEnabled(False)          # never show a half-built page
        while self.hv.count():
            item = self.hv.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        key = self.TABS[self.tabs.currentIndex()][1][self.subs.currentIndex()][0]
        for card in getattr(self, "_" + key)():
            self.hv.addWidget(card)
            card.show()
        # Size everything now. Otherwise a repaint (or the page animation's picture) catches the cards squashed
        # into the height of what was there before.
        for _ in range(2):
            QApplication.sendPostedEvents(None, QEvent.LayoutRequest)
        self.widget().setUpdatesEnabled(True)
        if animate:
            page_in(self.host)
        else:
            self.verticalScrollBar().setValue(pos)

    def _set(self, key: str, value, redraw: bool = False) -> None:
        look.set(key, value)
        if redraw:
            self.redraw()

    # ---------------------------------------------------------------- files
    def _pick(self, kind: str, title: str, exts) -> str:
        """Ask for a file, check its size and copy it into the app's folder. Returns the new name."""
        p, _ = QFileDialog.getOpenFileName(self, title, "", f"Files ({' '.join('*' + e for e in exts)})")
        if not p:
            return ""
        src = Path(p)
        if src.suffix.lower() not in exts or src.stat().st_size > LIMITS[kind] * 1024 * 1024:
            QMessageBox.information(self, title, f"Pick a {', '.join(exts)} file up to {LIMITS[kind]} MB.")
            return ""
        name = f"{kind}-{int(time.time())}{src.suffix.lower()}"
        shutil.copy2(src, look.files / name)
        return name

    # ================================================================ themes
    def _themes(self):
        b = Card("Theme")
        b.body.addWidget(row("Dark or light", "",
                             combo([("dark", "Dark"), ("light", "Light"), ("system", "Match Windows")], look["theme"],
                                   lambda v: self._set("theme", v, True))))
        sw = QHBoxLayout()
        sw.setSpacing(look.s(8))
        for name, col in ACCENTS:
            s = Swatch(col, "", look["accent"].lower() == col, lambda col=col: self._accent(col))
            s.setToolTip(name)
            sw.addWidget(s)
        sw.addWidget(button("Custom", kind="", on=lambda: self._color(look["accent"], self._accent)))
        b.body.addWidget(row("Accent color", "Buttons, switches and highlights.", sw))

        lg = Card("Logo colors")
        for part, name, _ in LOGO_PARTS:
            lg.body.addWidget(row(name, "", Swatch(look.logo_color(part), "", False,
                                                   lambda part=part: self._color(look.logo_color(part), lambda c, p=part: self._logo(p, c)))))
        lg.body.addWidget(row("Original colors", "Follow the theme again.", button("Reset", on=lambda: self._set("logo", {}, True))))

        return [b, lg]

    def _accent(self, col: str) -> None:
        self._set("accent", col, True)

    def _logo(self, part: str, col: str) -> None:
        self._set("logo", {**look["logo"], part: col}, True)

    def _color(self, current: str, on) -> None:
        c = QColorDialog.getColor(QColor(current), self, "Pick a color")
        if c.isValid():
            on(c.name())

    # ================================================================ look
    def _lookfeel(self):
        a = Card("Shape and text")
        have = set(QFontDatabase.families())
        fonts = [("poppins", "Poppins"), ("segoe", "Segoe"), ("serif", "Serif"), ("mono", "Mono")]
        fonts += [(f, f) for f in PC_FONTS if f in have]
        if look["own_font"]:
            fonts.append(("custom", "My font file"))
        a.body.addWidget(row("Panel style", "", combo([("solid", "Solid"), ("glass", "Liquid glass")], look["panel_style"],
                                                      lambda v: self._set("panel_style", v))))
        h = QHBoxLayout()
        h.addWidget(button("Add font file", kind="ghost", on=self._add_font))
        h.addWidget(combo(fonts, look["ui_font"], lambda v: self._set("ui_font", v)))
        a.body.addWidget(row("Font", "", h))
        for key, name, lo, hi, step, fmt in (("ui_radius", "Corner roundness", 0, 24, 1, lambda x: f"{x:g}"),
                                             ("ui_card", "Card opacity", .4, 1, .05, pct)):
            a.body.addWidget(row(name, "", slider(look[key], lo, hi, step, lambda x, key=key: self._set(key, x), fmt)[0]))
        a.body.addWidget(row("App size", "", combo([(.9, "Small"), (1.0, "Normal"), (1.1, "Large"), (1.25, "Extra large")],
                                                   look["ui_scale"], lambda v: self._set("ui_scale", v, True))))
        a.body.addWidget(row("Compact layout", "", switch("compact")))
        a.body.addWidget(row("High contrast", "", switch("high_contrast")))
        a.body.addWidget(row("Animations", "", switch("animations")))
        a.body.addWidget(row("Visual effects", "Hover glow and soft highlights.", switch("effects")))
        a.body.addWidget(row("Performance mode", "Turns off animations and the background, and records game-first. The snappiest setting.",
                             switch("performance_mode", self.win.set_perf_mode)))
        a.body.addWidget(row("Reset look", "Theme, fonts and layout go back to how they came.",
                             button("Reset", on=self._reset_look)))
        return [a]

    def _add_font(self) -> None:
        name = self._pick("font", "Choose a font", (".ttf", ".otf"))
        if name:
            look.set("own_font", name)
            self._set("ui_font", "custom", True)

    def _reset_look(self) -> None:
        look.reset([k for k in DEFAULTS if k not in FILE_KEYS])
        self.redraw()

    # ================================================================ layout
    def _sidebar(self):
        a = Card("Sidebar")
        for key, name, sub in (("side_right", "Sidebar on the right", ""), ("slim_side", "Slim sidebar", "Icons only, more room for the page."),
                               ("show_status", "Show status card", "Recording, live and performance at a glance."),
                               ("show_search", "Show search box", "")):
            a.body.addWidget(row(name, sub, switch(key)))
        a.body.addWidget(row("Sidebar width", "", slider(look["ui_side"], 180, 300, 4, lambda x: self._set("ui_side", x),
                                                         lambda x: f"{x:g}")[0]))

        b = Card("Sidebar pages", "Pin and reorder. You can also drag a page in the sidebar.")
        names = {k: n for k, n, _ in NAV_PAGES}
        pins = look["nav_pinned"]
        for key in self.win.nav_keys():
            h = QHBoxLayout()
            h.setSpacing(look.s(6))
            h.addWidget(button("Pinned" if key in pins else "Pin", kind="primary" if key in pins else "ghost",
                               on=lambda key=key: self._toggle("nav_pinned", key)))
            h.addWidget(button("", "up", "ghost", lambda key=key: self._move_nav(key, -1), "Move up"))
            h.addWidget(button("", "down", "ghost", lambda key=key: self._move_nav(key, 1), "Move down"))
            b.body.addWidget(row(names[key], "", h))

        return [a, b]

    def _pages(self):
        cards = []
        for title, key, blocks in (("Studio page order", "studio_order", STUDIO_BLOCKS), ("Clips page order", "clips_order", CLIPS_BLOCKS)):
            c = Card(title)
            names = dict(blocks)
            for k in self._order(key, blocks):
                h = QHBoxLayout()
                h.addWidget(button("", "up", "ghost", lambda k=k, key=key, b=blocks: self._move(key, b, k, -1), "Move up"))
                h.addWidget(button("", "down", "ghost", lambda k=k, key=key, b=blocks: self._move(key, b, k, 1), "Move down"))
                c.body.addWidget(row(names[k], "", h))
            cards.append(c)
        return cards

    def _order(self, key: str, blocks) -> list[str]:
        known = [k for k, _ in blocks]
        return [k for k in look[key] if k in known] + [k for k in known if k not in look[key]]

    def _move(self, key: str, blocks, item: str, d: int) -> None:
        order = self._order(key, blocks)
        i, j = order.index(item), order.index(item) + d
        if 0 <= j < len(order):
            order[i], order[j] = order[j], order[i]
            self._set(key, order, True)

    def _move_nav(self, key: str, d: int) -> None:
        self.win.move_nav(key, d)
        self.redraw()

    def _toggle(self, key: str, item: str) -> None:
        cur = list(look[key])
        cur.remove(item) if item in cur else cur.append(item)
        self._set(key, cur, True)

    # ================================================================ background
    def _background(self):
        a = Card("Custom background", "A picture, GIF or short video behind the app (up to 80 MB).")
        have = bool(look["bg_file"])
        h = QHBoxLayout()
        h.addWidget(button("Choose file", "folder", "primary", self._pick_bg))
        rm = button("Remove", on=lambda: self._set("bg_file", "", True))
        rm.setEnabled(have)
        h.addWidget(rm)
        a.body.addWidget(row("Background", "Set" if have else "Default background", h))
        a.body.addWidget(row("Darken", "Dims the picture so text stays easy to read.",
                             slider(look["bg_dim"], 0, .9, .05, lambda x: self._set("bg_dim", x), pct)[0]))
        a.body.addWidget(row("Blur", "Softens the picture behind the app.",
                             slider(look["bg_blur"], 0, 20, 1, lambda x: self._set("bg_blur", x), lambda x: f"{x:g}px")[0]))
        cards = [a]
        if have:
            b = Card("Fit")
            b.body.addWidget(row("Fit", "Fill covers the whole app, Fit shows all of it, Stretch pulls it to the edges.",
                                 combo([("cover", "Fill"), ("contain", "Fit"), ("stretch", "Stretch")], look["bg_fit"],
                                       lambda v: self._set("bg_fit", v))))
            b.body.addWidget(row("Zoom", "Zoom in to crop, or out to make it smaller.",
                                 slider(look["bg_zoom"], .5, 3, .05, lambda x: self._set("bg_zoom", x), lambda x: f"{x:g}x")[0]))
            for key, name in (("bg_x", "Crop: left to right"), ("bg_y", "Crop: top to bottom")):
                b.body.addWidget(row(name, "Which part stays in view.",
                                     slider(look[key], 0, 100, 1, lambda x, key=key: self._set(key, x), lambda x: f"{x:g}%")[0]))
            ext = Path(look["bg_file"]).suffix.lower()
            if ext in VIDEO_EXT or ext == ".gif":
                b.body.addWidget(row("Stationary", "Hold one frame instead of playing.", switch("bg_still", lambda _: self.redraw())))
                if look["bg_still"] and ext in VIDEO_EXT:
                    b.body.addWidget(row("Frame", "Where in the video to freeze.",
                                         slider(look["bg_time"], 0, 60, .5, lambda x: self._set("bg_time", x), lambda x: f"{x:g}s")[0]))
                elif not look["bg_still"]:
                    b.body.addWidget(row("Speed", "Slower or faster playback.",
                                         slider(look["bg_speed"], .25, 2, .05, lambda x: self._set("bg_speed", x), lambda x: f"{x:g}x")[0]))
            cards.append(b)
        return cards

    def _pick_bg(self) -> None:
        name = self._pick("bg", "Choose a background", IMAGE_EXT + VIDEO_EXT)
        if name:
            self._set("bg_file", name, True)

    # ================================================================ share
    def _share(self):
        b = Card("Bring your settings over", "From another app on this PC. Its own settings are only read, never changed.")
        for name, sub, there, run in (
                ("ELKK Tweaks", "Colors, layout, background and font.",
                 (importers.tweaks_dir() / "ui.json").is_file(), self._from_tweaks),
                ("OBS Studio", "Scenes, sources, video, output, stream and shortcuts.",
                 (importers.obs_dir() / "basic").is_dir(), lambda: self._from_app("obs")),
                ("Streamlabs", "Scenes, sources, video, output and stream.",
                 (importers.streamlabs_dir() / "basic.ini").is_file(), lambda: self._from_app("streamlabs"))):
            go = button("Import", "save", on=run)
            go.setEnabled(there)
            b.body.addWidget(row(name, sub if there else "Not found on this PC.", go))
        a = Card("Share with a friend", "Saves a small file. Your stream key, clips and folders are never in it.")
        for kind, name, sub in (("setup", "Everything", "Appearance and clip settings together."),
                                ("appearance", "App appearance", "Theme, colors and layout."),
                                ("settings", "Clip settings", "Replay length, quality, sound and shortcuts.")):
            a.body.addWidget(row(name, sub, button("Save file", "save", on=lambda k=kind: self._export(k))))
        a.body.addWidget(row("Use a friend's file", "An Elkk Studio file, or a shared ELKK Tweaks .zip.",
                             button("Choose file", "folder", on=self._import)))
        a.body.addWidget(label("Your own background and font stay on this PC and are not shared.", "dim", wrap=True))
        return [b, a]

    def _from_tweaks(self) -> None:
        if QMessageBox.question(self, "ELKK Tweaks", "Use your ELKK Tweaks colors and layout here? "
                                "This replaces the look you have now.") != QMessageBox.Yes:
            return
        self._tell("ELKK Tweaks", importers.from_tweaks)

    def _from_app(self, app: str) -> None:
        win = self.win
        if win._busy():
            return
        win.clips.stop_replay()
        win.history.clear()
        win.edit_prev.set_scene(None)
        self._tell("OBS Studio" if app == "obs" else "Streamlabs", lambda: importers.bring_over(win.core, app))
        win._settings_applied(True, True, True)         # video, shortcuts and outputs take effect now
        win.clips_panel.refresh_status()
        win.refresh_all()

    def _tell(self, title: str, run) -> None:
        try:
            said = run()
        except (ValueError, OSError) as e:
            QMessageBox.warning(self, title, str(e))
            return
        QMessageBox.information(self, title, said)
        self.redraw()

    PRIVATE_CLIP_KEYS = ("folder", "mic", "monitor")

    def _export(self, kind: str) -> None:
        p, _ = QFileDialog.getSaveFileName(self, "Save file", f"elkk-{kind}.json", "Elkk Studio file (*.json)")
        if not p:
            return
        data: dict = {"elkk_app": 1}
        if kind in ("setup", "appearance"):
            data["appearance"] = {k: look[k] for k in APPEARANCE_KEYS if k not in FILE_KEYS}
        if kind in ("setup", "settings"):
            data["clips"] = {k: v for k, v in self.win.clips.s.items() if k not in self.PRIVATE_CLIP_KEYS}
        Path(p).write_text(json.dumps(data, indent=1), "utf-8")
        self.win.notify("Saved.")

    def _import(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Use a friend's file", "", "Shared file (*.json *.zip)")
        if not p:
            return
        if p.lower().endswith(".zip"):
            self._tell("Use a friend's file", lambda: importers.from_tweaks_file(Path(p)))
            return
        try:
            if Path(p).stat().st_size > 1_000_000:
                raise ValueError
            data = json.loads(Path(p).read_text("utf-8"))
            if data.get("elkk_app") != 1:
                raise ValueError
        except (OSError, ValueError, AttributeError):
            QMessageBox.warning(self, "Use a friend's file", "That is not an Elkk Studio file.")
            return
        ap = data.get("appearance")
        if isinstance(ap, dict):
            look.merge({k: v for k, v in ap.items() if k not in FILE_KEYS})
            look.save()
            look.changed.emit("")
        cl = data.get("clips")
        if isinstance(cl, dict):
            values = {k: v for k, v in cl.items() if k not in self.PRIVATE_CLIP_KEYS}
            hk = values.pop("hotkeys", None)
            try:
                self.win.clips.update(values)
                if isinstance(hk, dict):
                    self.win.clips.s["hotkeys"].update({k: str(v) for k, v in hk.items() if k in self.win.clips.s["hotkeys"]})
                    self.win.clips.store.save()
                    self.win.apply_hotkeys()
            except (TypeError, ValueError, KeyError):
                QMessageBox.warning(self, "Use a friend's file", "Some clip settings in that file could not be used.")
        self.win.notify("Applied.")
        self.redraw()
