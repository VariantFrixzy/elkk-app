"""Customize page: every appearance, motion, sound and layout option (the same set as ELKK Tweaks)."""
from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFontDatabase
from PySide6.QtWidgets import (QColorDialog, QComboBox, QFileDialog, QGridLayout, QHBoxLayout, QInputDialog, QLineEdit,
                               QMessageBox, QPushButton, QStackedWidget, QTabBar, QVBoxLayout, QWidget)

from .effects import IMAGE_EXT, VIDEO_EXT, page_in
from .looks import (ACCENTS, CLICK_FX, CLIPS_BLOCKS, CURSORS, DEFAULTS, FX, FX_PARTS, LOGO_PARTS, NAV_PAGES, NOT_HIDEABLE,
                    PC_FONTS, SKINS, STUDIO_BLOCKS, look, mix)
from .sounds import AUDIO_EXT, SLOTS, STYLES, sounds
from .widgets import Card, Page, Switch, button, label, row, slider

LIMITS = {"bg": 80, "font": 10, "cursor": 2, "music": 30, "image": 8, "sound": 5}     # MB
APPEARANCE_KEYS = [k for k in DEFAULTS if k != "widgets"]
FILE_KEYS = ("bg_file", "own_font", "cursor_file", "music_file")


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
    TABS = [("themes", "Themes"), ("lookfeel", "Look"), ("layout_", "Layout"), ("background", "Background"), ("motion", "Motion && mouse"),
            ("sound", "Sounds"), ("mine", "My widgets"), ("share", "Share")]

    def __init__(self, win) -> None:
        super().__init__("Customize", "Make Elkk Studio look, move and sound the way you like.")
        self.win = win
        self.tabs = QTabBar()
        self.tabs.setDrawBase(False)
        self.tabs.setExpanding(False)
        self.tabs.setCursor(Qt.PointingHandCursor)
        for _, name in self.TABS:
            self.tabs.addTab(name)
        self.body.addWidget(self.tabs)
        self.host = QWidget()
        self.hv = QVBoxLayout(self.host)
        self.hv.setContentsMargins(0, 0, 0, 0)
        self.hv.setSpacing(look.s(12))
        self.body.addWidget(self.host)
        self.body.addStretch()
        self.tabs.currentChanged.connect(lambda _: self.redraw(animate=True))
        self.redraw()

    def open_tab(self, key: str) -> None:
        self.tabs.setCurrentIndex([k for k, _ in self.TABS].index(key))

    def redraw(self, animate: bool = False) -> None:
        pos = self.verticalScrollBar().value()
        while self.hv.count():
            item = self.hv.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        key = self.TABS[self.tabs.currentIndex()][0]
        for card in getattr(self, "_" + key)():
            self.hv.addWidget(card)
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
        a = Card("Color themes")
        grid = QGridLayout()
        grid.setSpacing(look.s(8))
        now = look["skin"]
        skins = [("none", "Default", "#161b1a", "#1e2524", look["accent"])] + [(k, s[0], s[2], s[3], s[4]) for k, s in SKINS.items()]
        for i, (k, name, bg, panel, acc) in enumerate(skins):
            box = QVBoxLayout()
            box.setSpacing(2)
            css = f"qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 {bg},stop:.33 {bg},stop:.34 {panel},stop:.66 {panel},stop:.67 {acc},stop:1 {acc})"
            b = Swatch(css, " ", now == k, lambda k=k: self._set("skin", k, True), 34)
            b.setFixedWidth(look.s(96))
            b.setToolTip(name)
            box.addWidget(b, 0, Qt.AlignHCenter)
            box.addWidget(label(name, "dim"), 0, Qt.AlignHCenter)
            grid.addLayout(box, i // 5, i % 5)
        a.body.addLayout(grid)

        b = Card("Theme")
        b.body.addWidget(row("Dark or light", "Used by the Default color theme.",
                             combo([("dark", "Dark"), ("light", "Light"), ("system", "Match Windows")], look["theme"],
                                   lambda v: self._set("theme", v, True))))
        sw = QHBoxLayout()
        sw.setSpacing(look.s(8))
        for name, col in ACCENTS:
            s = Swatch(col, "", look["accent"].lower() == col and now == "none", lambda col=col: self._accent(col))
            s.setToolTip(name)
            sw.addWidget(s)
        sw.addWidget(button("Custom", kind="", on=lambda: self._color(look["accent"], self._accent)))
        b.body.addWidget(row("Accent color", "Buttons, switches and highlights.", sw))

        lg = Card("Logo colors")
        for part, name, _ in LOGO_PARTS:
            lg.body.addWidget(row(name, "", Swatch(look.logo_color(part), "", False,
                                                   lambda part=part: self._color(look.logo_color(part), lambda c, p=part: self._logo(p, c)))))
        lg.body.addWidget(row("Original colors", "Follow the theme again.", button("Reset", on=lambda: self._set("logo", {}, True))))

        t = Card("Theme by time or game")
        choices = [("none", "Default")] + [(k, s[0]) for k, s in SKINS.items()]
        t.body.addWidget(row("Day and night themes", "Day is 7 AM to 7 PM.", switch("theme_schedule")))
        t.body.addWidget(row("Day theme", "", combo(choices, look["day_skin"], lambda v: self._set("day_skin", v))))
        t.body.addWidget(row("Night theme", "", combo(choices, look["night_skin"], lambda v: self._set("night_skin", v))))
        t.body.addWidget(row("Theme while playing", "When a game on your auto replay list is open.",
                             combo([("", "Don't change")] + choices[1:], look["game_skin"], lambda v: self._set("game_skin", v))))
        return [a, b, lg, t]

    def _accent(self, col: str) -> None:
        look.set("skin", "none")
        self._set("accent", col, True)

    def _logo(self, part: str, col: str) -> None:
        self._set("logo", {**look["logo"], part: col}, True)

    def _color(self, current: str, on) -> None:
        c = QColorDialog.getColor(QColor(current), self, "Pick a color")
        if c.isValid():
            on(c.name())

    # ================================================================ look
    def _lookfeel(self):
        a = Card("Look")
        have = set(QFontDatabase.families())
        fonts = [("poppins", "Poppins"), ("segoe", "Segoe"), ("serif", "Serif"), ("mono", "Mono")]
        fonts += [(f, f) for f in PC_FONTS if f in have]
        if look["own_font"]:
            fonts.append(("custom", "My font file"))
        a.body.addWidget(row("Panel style", "", combo([("solid", "Solid"), ("glass", "Liquid glass")], look["panel_style"],
                                                      lambda v: self._set("panel_style", v))))
        a.body.addWidget(row("Font", "", combo(fonts, look["ui_font"], lambda v: self._set("ui_font", v))))
        a.body.addWidget(row("Your own font", "A TTF or OTF file.", button("Add font file", on=self._add_font)))
        for key, name, lo, hi, step, fmt in (("ui_radius", "Corner roundness", 0, 24, 1, lambda x: f"{x:g}"),
                                             ("ui_card", "Card opacity", .4, 1, .05, pct),
                                             ("ui_side", "Sidebar width", 180, 300, 4, lambda x: f"{x:g}"),
                                             ("anim_speed", "Animation speed", .5, 2, .25, lambda x: f"{x:g}x")):
            a.body.addWidget(row(name, "", slider(look[key], lo, hi, step, lambda x, key=key: self._set(key, x), fmt)[0]))
        a.body.addWidget(row("App size", "Make everything bigger or smaller.",
                             combo([(.9, "Small"), (1.0, "Normal"), (1.1, "Large"), (1.25, "Extra large")], look["ui_scale"],
                                   lambda v: self._set("ui_scale", v, True))))
        b = Card("Comfort")
        for key, name, sub in (("compact", "Compact layout", "Tighter spacing so more fits on screen."),
                               ("animations", "Animations", "Turn off for a calmer, snappier feel."),
                               ("effects", "Visual effects", "Hover glow and soft highlights."),
                               ("high_contrast", "High contrast", "Stronger text and borders.")):
            b.body.addWidget(row(name, sub, switch(key)))
        b.body.addWidget(row("Performance mode", "Turns off animations, liquid glass, click effects and background motion, and uses "
                             "game-first recording. Your choices come back when you turn it off.",
                             switch("performance_mode", self.win.set_perf_mode)))
        b.body.addWidget(row("Reset look", "Theme, fonts and layout go back to how they came.",
                             button("Reset", on=self._reset_look)))
        return [a, b]

    def _add_font(self) -> None:
        name = self._pick("font", "Choose a font", (".ttf", ".otf"))
        if name:
            look.set("own_font", name)
            self._set("ui_font", "custom", True)

    def _reset_look(self) -> None:
        look.reset([k for k in DEFAULTS if k not in FILE_KEYS + ("widgets", "sound_presets", "sound_own", "sound_map")])
        self.redraw()

    # ================================================================ layout
    def _layout_(self):
        a = Card("Sidebar")
        for key, name, sub in (("side_right", "Sidebar on the right", ""), ("slim_side", "Slim sidebar", "Icons only, more room for the page."),
                               ("show_status", "Show status card", "Recording, live and performance at a glance."),
                               ("show_search", "Show search box", "")):
            a.body.addWidget(row(name, sub, switch(key)))

        b = Card("Sidebar pages", "Show, hide, pin and reorder. You can also drag a page in the sidebar.")
        names = {k: n for k, n, _ in NAV_PAGES}
        pins, hidden = look["nav_pinned"], look["nav_hidden"]
        for key in self.win.nav_keys():
            h = QHBoxLayout()
            h.setSpacing(look.s(6))
            h.addWidget(button("Pinned" if key in pins else "Pin", kind="primary" if key in pins else "ghost",
                               on=lambda key=key: self._toggle("nav_pinned", key)))
            h.addWidget(button("", "up", "ghost", lambda key=key: self._move_nav(key, -1), "Move up"))
            h.addWidget(button("", "down", "ghost", lambda key=key: self._move_nav(key, 1), "Move down"))
            sw = Switch(key not in hidden, lambda on, key=key: self._toggle("nav_hidden", key))
            sw.setEnabled(key not in NOT_HIDEABLE)
            h.addWidget(sw)
            b.body.addWidget(row(names[key], "", h))

        cards = [a, b]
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

    # ================================================================ motion & mouse
    def _motion(self):
        a = Card("How things appear")
        for key, name, sub in FX_PARTS:
            a.body.addWidget(row(name, sub, combo(FX, look[key], lambda v, key=key: self._fx(key, v))))
        b = Card("Mouse")
        b.body.addWidget(row("Cursor", "Inside Elkk Studio only.", combo(CURSORS, look["cursor_style"], lambda v: self._set("cursor_style", v))))
        b.body.addWidget(row("Cursor size", "", slider(look["cursor_size"], 16, 64, 4, lambda x: self._set("cursor_size", int(x)))[0]))
        b.body.addWidget(row("Your cursor picture", "A small PNG with a clear background works best.",
                             button("Choose picture", on=self._pick_cursor)))
        b.body.addWidget(row("Click effect", "", combo(CLICK_FX, look["click_fx"], lambda v: self._set("click_fx", v))))
        return [a, b]

    def _fx(self, key: str, v: str) -> None:
        look.set(key, v)
        if key == "fx_page":
            page_in(self.host)
        elif key == "fx_card":
            self.redraw()
        elif key == "fx_toast":
            self.win.toast.show_msg("clip", "Notification", "This is how they appear.")
        elif key == "fx_popup":
            QMessageBox.information(self, "Pop-up window", "This is how pop-up windows appear.")

    def _pick_cursor(self) -> None:
        name = self._pick("cursor", "Choose a cursor picture", (".png", ".gif", ".jpg", ".webp"))
        if name:
            look.set("cursor_file", name)
            self._set("cursor_style", "own", True)

    # ================================================================ sounds
    def _sound(self):
        a = Card("Sounds", "Off by default: desktop sound is recorded, so app noises can end up in your videos.")
        a.body.addWidget(row("Interface sounds", "", switch("sounds", lambda on: on and sounds.play("on", True))))
        a.body.addWidget(row("Volume", "", slider(look["sound_volume"], 0, 1, .05, lambda x: self._set("sound_volume", x), pct)[0]))
        a.body.addWidget(row("Silent while recording", "No interface sounds or music while you record or stream.", switch("sound_quiet_rec")))
        a.body.addWidget(row("Style", "", combo(STYLES, look["sound_pack"], self._style)))

        b = Card("Sound for each action")
        choices = sounds.choices()
        for slot, name in SLOTS:
            h = QHBoxLayout()
            own = look["sound_own"].get(slot)
            opts = [("", "Style default")] + ([("file", "My own file")] if own else []) + choices
            h.addWidget(combo(opts, "file" if own else look["sound_map"].get(slot, ""), lambda v, s=slot: self._map(s, v), 210))
            h.addWidget(button("Play", kind="ghost", on=lambda s=slot: sounds.play(s, True)))
            h.addWidget(button("My file", kind="ghost", on=lambda s=slot: self._own_sound(s)))
            b.body.addWidget(row(name, "", h))

        c = Card("Shortcut sounds", "A sound when a keyboard shortcut works, so you know without looking.")
        opts = [("", "None")] + choices
        for key, name in (("save", "Save clip"), ("record", "Start / stop recording"), ("screenshot", "Screenshot"),
                          ("replay", "Instant replay on / off"), ("mic_mute", "Mute microphone")):
            c.body.addWidget(row(name, "", combo(opts, look["hotkey_sounds"].get(key, ""), lambda v, k=key: self._hk_sound(k, v), 210)))

        d = Card("Sound library", "Add your own sound files or a zip of them (up to 5 MB each). Folders in a zip become categories.")
        h = QHBoxLayout()
        h.addWidget(button("Add sounds", "plus", "primary", self._lib_add))
        h.addWidget(button("Save current sounds as a preset", on=self._preset_save))
        h.addStretch()
        d.body.addLayout(h)
        for i, p in enumerate(look["sound_presets"]):
            h = QHBoxLayout()
            h.addWidget(button("Use", on=lambda p=p: self._preset_use(p)))
            h.addWidget(button("Delete", kind="ghost", on=lambda i=i: self._preset_delete(i)))
            d.body.addWidget(row(str(p.get("name", "Preset")), "Preset", h))
        for cat, files in sounds.library().items():
            d.body.addWidget(row(cat, f"{len(files)} sound(s)", button("Remove", kind="ghost", on=lambda cat=cat: self._lib_remove(cat))))

        e = Card("Background music", "Your own audio on repeat. Never heard while the window is hidden.")
        e.body.addWidget(row("Play music", "", switch("bg_music")))
        e.body.addWidget(row("Music file", "Chosen" if look["music_file"] else "None yet", button("Choose file", "folder", on=self._pick_music)))
        e.body.addWidget(row("Music volume", "", slider(look["music_volume"], 0, 1, .05, lambda x: self._set("music_volume", x), pct)[0]))
        return [a, b, c, d, e]

    def _style(self, v: str) -> None:
        look.set("sound_pack", v)
        sounds.play("apply", True)

    def _map(self, slot: str, v: str) -> None:
        if v == "file":
            return
        own = {k: x for k, x in look["sound_own"].items() if k != slot}
        m = {k: x for k, x in look["sound_map"].items() if k != slot}
        if v:
            m[slot] = v
        look.set("sound_own", own)
        look.set("sound_map", m)
        sounds.play(slot, True)

    def _hk_sound(self, key: str, v: str) -> None:
        look.set("hotkey_sounds", {**look["hotkey_sounds"], key: v})
        sounds.shortcut(key)

    def _own_sound(self, slot: str) -> None:
        name = self._pick("sound", "Choose a sound", AUDIO_EXT)
        if name:
            self._set("sound_own", {**look["sound_own"], slot: name}, True)
            sounds.play(slot, True)

    def _lib_add(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Add sounds", "", f"Sounds or zip (*.zip {' '.join('*' + e for e in AUDIO_EXT)})")
        if paths:
            added, skipped = sounds.add(paths)
            self.win.notify(f"Added {added} sound(s)." + (f" {skipped} skipped (too big or not a sound)." if skipped else ""))
            self.redraw()

    def _lib_remove(self, cat: str) -> None:
        if QMessageBox.question(self, "Remove category", f"Remove the copies of the sounds in '{cat}'? Your original files stay.") == QMessageBox.Yes:
            sounds.remove_category(cat)
            self.redraw()

    def _preset_save(self) -> None:
        name, ok = QInputDialog.getText(self, "Sound preset", "Preset name:")
        if ok and name.strip():
            keep = [p for p in look["sound_presets"] if p.get("name") != name.strip()]
            self._set("sound_presets", (keep + [{"name": name.strip(), "pack": look["sound_pack"], "map": dict(look["sound_map"])}])[-30:], True)

    def _preset_use(self, p: dict) -> None:
        look.set("sound_pack", p.get("pack", "soft"))
        self._set("sound_map", dict(p.get("map", {})), True)
        sounds.play("apply", True)

    def _preset_delete(self, i: int) -> None:
        self._set("sound_presets", [p for n, p in enumerate(look["sound_presets"]) if n != i], True)

    def _pick_music(self) -> None:
        name = self._pick("music", "Choose music", AUDIO_EXT)
        if name:
            look.set("music_file", name)
            self._set("bg_music", True, True)

    # ================================================================ my widgets
    def _mine(self):
        a = Card("Add your own", "Text, a picture or GIF, a web link or a clock. Then drag it wherever you want.")
        text, url = QLineEdit(), QLineEdit()
        text.setPlaceholderText("Text, or the name of your link")
        url.setPlaceholderText("https://... (for a link)")
        a.body.addWidget(text)
        a.body.addWidget(url)
        h = QHBoxLayout()
        h.addWidget(button("Add text", on=lambda: self._add_widget("text", text.text().strip(), "")))
        h.addWidget(button("Add link", on=lambda: self._add_widget("link", text.text().strip(), url.text().strip())))
        h.addWidget(button("Add clock", "clock", on=lambda: self._add_widget("clock", "", "")))
        h.addWidget(button("Add picture or GIF", on=self._add_picture))
        h.addStretch()
        h.addWidget(button("Move them", kind="primary", on=self.win.move_widgets))
        a.body.addLayout(h)

        b = Card("Your widgets")
        pages = [("all", "Every page")] + [(k, n) for k, n, _ in NAV_PAGES if k != "settings"]
        for w in look["widgets"]:
            h = QHBoxLayout()
            h.addWidget(combo(pages, w.get("page", "all"), lambda v, i=w.get("id"): self._change(i, page=v), 140))
            h.addWidget(slider(w.get("size", 180), 40, 600, 10, lambda x, i=w.get("id"): self._change(i, size=int(x)), width=120)[0])
            h.addWidget(button("Remove", kind="ghost", on=lambda i=w.get("id"): self._remove_widget(i)))
            name = {"image": "Picture", "clock": "Clock"}.get(w.get("type"), w.get("text") or w.get("url") or "Widget")
            b.body.addWidget(row(str(name)[:30], "", h))
        if not look["widgets"]:
            b.body.addWidget(label("Nothing added yet.", "muted"))
        return [a, b]

    def _add_widget(self, kind: str, text: str, url: str, file: str = "") -> None:
        if kind == "text" and not text:
            return self.win.notify("Type the text first.", "error")
        if kind == "link" and not url.startswith(("https://", "http://")):
            return self.win.notify("Type a link that starts with https://", "error")
        new = {"id": f"w{int(time.time() * 1000)}", "type": kind, "text": text[:500], "url": url[:500], "file": file,
               "page": "all", "x": 62, "y": 8, "size": 180}
        self._set("widgets", look["widgets"] + [new], True)

    def _add_picture(self) -> None:
        name = self._pick("image", "Choose a picture", IMAGE_EXT)
        if name:
            self._add_widget("image", "", "", name)

    def _change(self, wid: str, **patch) -> None:
        look.set("widgets", [{**w, **patch} if w.get("id") == wid else w for w in look["widgets"]])

    def _remove_widget(self, wid: str) -> None:
        self._set("widgets", [w for w in look["widgets"] if w.get("id") != wid], True)

    # ================================================================ share
    def _share(self):
        a = Card("Share with a friend", "Saves a small file. Your stream key, clips and folders are never in it.")
        for kind, name, sub in (("setup", "Everything", "Appearance and clip settings together."),
                                ("appearance", "App appearance", "Theme, colors, layout, motion and cursor."),
                                ("settings", "Clip settings", "Replay length, quality, sound and shortcuts.")):
            a.body.addWidget(row(name, sub, button("Save file", "save", on=lambda k=kind: self._export(k))))
        a.body.addWidget(row("Use a friend's file", "Applies what is in it.", button("Choose file", "folder", on=self._import)))
        a.body.addWidget(label("Your own background, font, sounds and pictures stay on this PC and are not shared.", "dim", wrap=True))
        return [a]

    PRIVATE_CLIP_KEYS = ("folder", "mic", "monitor", "auto_games")

    def _export(self, kind: str) -> None:
        p, _ = QFileDialog.getSaveFileName(self, "Save file", f"elkk-{kind}.json", "Elkk Studio file (*.json)")
        if not p:
            return
        data: dict = {"elkk_app": 1}
        if kind in ("setup", "appearance"):
            data["appearance"] = {k: look[k] for k in APPEARANCE_KEYS if k not in FILE_KEYS + ("sound_own",)}
        if kind in ("setup", "settings"):
            data["clips"] = {k: v for k, v in self.win.clips.s.items() if k not in self.PRIVATE_CLIP_KEYS}
        Path(p).write_text(json.dumps(data, indent=1), "utf-8")
        self.win.notify("Saved.")

    def _import(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Use a friend's file", "", "Elkk Studio file (*.json)")
        if not p:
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
            look.merge({k: v for k, v in ap.items() if k not in FILE_KEYS + ("widgets", "sound_own")})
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
