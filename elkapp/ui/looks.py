"""Appearance: everything the user can change about the look, saved in appearance.json, turned into a Qt stylesheet.

The option set mirrors ELKK Tweaks (Settings > Appearance)."""
from __future__ import annotations

import copy
import json
import logging
import sys
import time
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette
from PySide6.QtWidgets import QApplication

log = logging.getLogger("elkk")

ACCENTS = [("Sage", "#9fd18b"), ("Mint", "#5fe0b0"), ("Sky", "#6cb8ff"), ("Violet", "#a98bff"), ("Pink", "#ff7eb6"),
           ("Red", "#ff6b6b"), ("Orange", "#ffa456"), ("Gold", "#f2c25c")]

# key: (label, base, background, panel, accent)
SKINS = {
    "christmas": ("Christmas", "dark", "#0d1f17", "#16352a", "#e8424e"),
    "midnight": ("Midnight", "dark", "#0a0f1f", "#141c36", "#6c8cff"),
    "ocean": ("Ocean", "dark", "#06202a", "#0e3240", "#35d0e0"),
    "forest": ("Forest", "dark", "#0e1a0f", "#1b2f1d", "#8fd36a"),
    "sunset": ("Sunset", "dark", "#22101a", "#3a1c2b", "#ff8a4c"),
    "grape": ("Grape", "dark", "#170f26", "#281b42", "#b78cff"),
    "crimson": ("Crimson", "dark", "#1a0a0c", "#301316", "#ff5560"),
    "neon": ("Neon", "dark", "#07070d", "#14141f", "#39ffb0"),
    "cyberpunk": ("Cyberpunk", "dark", "#12041c", "#24093a", "#ffe135"),
    "synthwave": ("Synthwave", "dark", "#190b2e", "#2c1550", "#ff4fd8"),
    "gold": ("Black gold", "dark", "#0c0b08", "#1b1811", "#e6b84a"),
    "carbon": ("Carbon", "dark", "#000000", "#101010", "#ffffff"),
    "slate": ("Slate", "dark", "#14181d", "#222a33", "#9db4cc"),
    "coffee": ("Coffee", "dark", "#1b130e", "#2e2119", "#d9a066"),
    "halloween": ("Halloween", "dark", "#120a02", "#24160a", "#ff7a18"),
    "ice": ("Ice", "light", "#eaf4fb", "#ffffff", "#2b8fd6"),
    "sakura": ("Sakura", "light", "#fdeef3", "#ffffff", "#e0567f"),
    "mint": ("Mint", "light", "#e9f8f1", "#ffffff", "#1f9d6c"),
    "sand": ("Sand", "light", "#f6efe2", "#fffaf0", "#b0762b"),
    "lavender": ("Lavender", "light", "#f1eefc", "#ffffff", "#7458d6"),
}

BUILTIN_FONTS = {"poppins": "Poppins", "segoe": "Segoe UI", "serif": "Georgia", "mono": "Cascadia Mono"}
PC_FONTS = ["Arial", "Arial Black", "Arial Narrow", "Bahnschrift", "Book Antiqua", "Bookman Old Style", "Calibri", "Cambria",
            "Candara", "Century", "Century Gothic", "Comic Sans MS", "Consolas", "Constantia", "Corbel", "Courier New", "Ebrima",
            "Franklin Gothic Medium", "Gabriola", "Gadugi", "Garamond", "Georgia", "Impact", "Ink Free", "Leelawadee UI",
            "Lucida Console", "Lucida Sans Unicode", "Microsoft Sans Serif", "MV Boli", "Nirmala UI", "Palatino Linotype",
            "Rockwell", "Segoe Print", "Segoe Script", "Sitka Text", "Sylfaen", "Tahoma", "Times New Roman", "Trebuchet MS",
            "Verdana", "Yu Gothic UI"]

FX = [("", "Default"), ("none", "None"), ("fade", "Fade"), ("rise", "Rise"), ("drop", "Drop"), ("left", "From the left"),
      ("right", "From the right"), ("zoomin", "Zoom in"), ("zoomout", "Zoom out"), ("flip", "Flip"), ("turn", "Turn"),
      ("swing", "Swing"), ("spin", "Spin"), ("blur", "Blur"), ("unfold", "Unfold"), ("skew", "Skew"), ("bounce", "Bounce"),
      ("pop", "Pop")]
FX_PARTS = [("fx_page", "Pages", "When you change page."), ("fx_card", "Cards", "The boxes on a page."),
            ("fx_popup", "Pop-up windows", "Questions and dialogs."), ("fx_toast", "Notifications", "The messages in the corner.")]
LOGO_PARTS = [("e", "The E", "#9fd18b"), ("small", "Small word", "#95a19d"), ("big", "Big word", "#e8ede9")]
NAV_PAGES = [("studio", "Studio", "Main"), ("clips", "Clips", "Main"), ("clipsetup", "Clip setup", "Main"),
             ("customize", "Customize", "Tools"), ("updates", "Updates", "Tools"), ("settings", "Settings", "Tools")]
NOT_HIDEABLE = ("studio", "customize")
STUDIO_BLOCKS = [("preview", "Preview"), ("actions", "Record and stream buttons"), ("panels", "Scenes, sources and audio")]
CLIPS_BLOCKS = [("cards", "Replay, record and screenshot"), ("library", "Your clips")]

DEFAULTS = {
    # theme
    "theme": "dark", "accent": "#9fd18b", "skin": "none", "logo": {},
    "theme_schedule": False, "day_skin": "none", "night_skin": "none", "game_skin": "",
    # look
    "panel_style": "solid", "ui_font": "poppins", "own_font": "", "ui_radius": 14, "ui_card": 1.0, "ui_side": 216,
    "shared_auto": False, "ui_scale": 1.0, "anim_speed": 1.0, "compact": False, "animations": True, "effects": True, "high_contrast": False,
    "performance_mode": False,
    # layout
    "side_right": False, "slim_side": False, "show_status": True, "show_search": True, "nav_hidden": [], "nav_order": [],
    "nav_pinned": [], "studio_order": [], "clips_order": [],
    # background
    "bg_file": "", "bg_dim": 0.55, "bg_blur": 0, "bg_fit": "cover", "bg_zoom": 1.0, "bg_x": 50, "bg_y": 50,
    "bg_still": False, "bg_time": 0.0, "bg_speed": 1.0,
    # motion
    "fx_page": "", "fx_card": "", "fx_popup": "", "fx_toast": "",
    # sounds (off by default: interface sounds would end up in recordings)
    "sounds": False, "sound_volume": 0.5, "sound_quiet_rec": True, "sound_pack": "soft", "sound_map": {}, "sound_own": {},
    "sound_presets": [], "hotkey_sounds": {}, "bg_music": False, "music_file": "", "music_volume": 0.3,
}


def res_dir() -> Path:
    """Folder holding bundled data files (fonts): next to Elkk.exe when packaged, assets\\ from source."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parents[2] / "assets"


def mix(a: str, b: str, t: float) -> str:
    """Colour `a` moved a fraction `t` of the way to `b`."""
    x, y = QColor(a), QColor(b)
    return QColor(round(x.red() + (y.red() - x.red()) * t), round(x.green() + (y.green() - x.green()) * t),
                  round(x.blue() + (y.blue() - x.blue()) * t)).name()


def rgba(c: str, a: float) -> str:
    q = QColor(c)
    return f"rgba({q.red()},{q.green()},{q.blue()},{round(max(0.0, min(1.0, a)) * 255)})"


def ink_for(c: str) -> str:
    """Text colour that stays readable on top of `c`."""
    q = QColor(c)

    def lin(v: float) -> float:
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    lum = 0.2126 * lin(q.redF()) + 0.7152 * lin(q.greenF()) + 0.0722 * lin(q.blueF())
    return "#12200e" if lum > 0.18 else "#ffffff"


def _system_light() -> bool:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return bool(winreg.QueryValueEx(k, "AppsUseLightTheme")[0])
    except OSError:
        return False


class Look(QObject):
    changed = Signal(str)       # the key that changed ("" = everything)

    def __init__(self) -> None:
        super().__init__()
        self.path: Path | None = None
        self.v: dict = copy.deepcopy(DEFAULTS)
        self.playing = False    # a listed game is open (theme while playing)
        self.busy = False       # recording / replay running (keeps interface sounds quiet)
        self._families: dict[str, str] = {}

    # ---------------------------------------------------------------- storage
    def load(self, root: Path) -> None:
        self.path = Path(root) / "appearance.json"
        self.v = copy.deepcopy(DEFAULTS)
        try:
            raw = json.loads(self.path.read_text("utf-8"))
            self.merge(raw)
        except (OSError, ValueError):
            pass

    def merge(self, raw: dict) -> None:
        """Take only known keys with the right type (files can come from a friend)."""
        for k, v in (raw or {}).items():
            d = DEFAULTS.get(k)
            if d is None:
                continue
            number = isinstance(d, (int, float)) and not isinstance(d, bool)
            if number and isinstance(v, (int, float)) and not isinstance(v, bool):
                self.v[k] = v
            elif not number and isinstance(v, type(d)):
                self.v[k] = v

    def save(self) -> None:
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.v, indent=1), "utf-8")
        tmp.replace(self.path)

    @property
    def files(self) -> Path:
        """Folder for the copies of the user's own background, font, cursor, music and sounds."""
        d = (self.path.parent if self.path else Path.cwd()) / "custom"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def __getitem__(self, k: str):
        return self.v[k]

    def set(self, key: str, value) -> None:
        if self.v.get(key) == value:
            return
        self.v[key] = value
        self.save()
        self.changed.emit(key)

    def reset(self, keys=None) -> None:
        for k in keys or DEFAULTS:
            self.v[k] = copy.deepcopy(DEFAULTS[k])
        self.save()
        self.changed.emit("")

    # ---------------------------------------------------------------- derived values
    def skin_now(self) -> str:
        if self.v["game_skin"] and self.playing:
            return self.v["game_skin"]
        if self.v["theme_schedule"]:
            return self.v["day_skin"] if 7 <= time.localtime().tm_hour < 19 else self.v["night_skin"]
        return self.v["skin"]

    def anim(self, ms: int) -> int:
        """Duration of an animation, 0 when animations are off."""
        if not self.v["animations"] or self.v["performance_mode"]:
            return 0
        return int(ms / max(0.25, float(self.v["anim_speed"])))

    def s(self, px: float) -> int:
        return max(1, round(px * float(self.v["ui_scale"])))

    def font_family(self) -> str:
        key = self.v["ui_font"]
        if key == "custom" and self.v["own_font"]:
            return self._load_font(self.files / self.v["own_font"]) or "Poppins"
        return BUILTIN_FONTS.get(key, key) or "Poppins"

    def _load_font(self, p: Path) -> str:
        if str(p) not in self._families:
            i = QFontDatabase.addApplicationFont(str(p))
            fams = QFontDatabase.applicationFontFamilies(i) if i >= 0 else []
            self._families[str(p)] = fams[0] if fams else ""
        return self._families[str(p)]

    def load_bundled_fonts(self) -> None:
        for f in sorted((res_dir() / "fonts").glob("*.ttf")):
            self._load_font(f)

    def colors(self) -> dict:
        v = self.v
        base = v["theme"] if v["theme"] in ("dark", "light") else ("light" if _system_light() else "dark")
        accent = v["accent"] if QColor(v["accent"]).isValid() else "#9fd18b"
        skin = SKINS.get(self.skin_now())
        if skin:
            _, base, bg, panel, accent = skin
            tone = "#000000" if base == "light" else "#ffffff"
            c = dict(bg=bg, side=mix(bg, panel, .45), panel=panel, panel2=mix(panel, tone, .05), panel3=mix(panel, tone, .10),
                     line=mix(panel, tone, .09), line2=mix(panel, tone, .18))
            text = "#18201d" if base == "light" else "#eef2ef"
            c.update(text=text, muted=mix(text, panel, .35), dim=mix(text, panel, .55))
        elif base == "light":
            c = dict(bg="#f3f6f4", side="#e9eeeb", panel="#ffffff", panel2="#eef3f0", panel3="#e2e9e5", line="#dbe3de",
                     line2="#c9d4ce", text="#18201d", muted="#5b6963", dim="#8a968f")
        else:
            c = dict(bg="#161b1a", side="#131817", panel="#1e2524", panel2="#252d2c", panel3="#2e3836", line="#2c3634",
                     line2="#3a4644", text="#e8ede9", muted="#95a19d", dim="#64706c")
        if v["high_contrast"]:
            strong = "#000000" if base == "light" else "#ffffff"
            c.update(text=strong, muted=mix(strong, c["panel"], .18), dim=mix(strong, c["panel"], .35),
                     line=mix(c["line2"], strong, .25), line2=mix(c["line2"], strong, .45))
        c.update(base=base, accent=accent, ink=ink_for(accent),
                 accent2=mix(accent, "#000000" if base == "light" else "#ffffff", .3),
                 soft=rgba(accent, .16 if base == "light" else .13), bad="#f08a8a", warn="#f5c76b", good="#7ee0a6")
        return c

    def logo_color(self, part: str) -> str:
        own = self.v["logo"].get(part)
        if own and QColor(own).isValid():
            return own
        c = self.colors()
        return {"e": c["accent"], "small": c["muted"], "big": c["text"]}[part]


look = Look()


def _arrow(color: str) -> str:
    """Chevron for drop-downs, in the theme's colour (style sheets can only load it from a file)."""
    path = look.files / f"chevron-{color.lstrip('#')}.svg"
    try:
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><path d="M2 3.5 5 6.5 8 3.5" '
                            f'fill="none" stroke="{color}" stroke-width="1.5" stroke-linecap="round"/></svg>', encoding="utf-8")
    except OSError:
        return ""
    return path.as_posix()


def qss() -> str:
    v, c, S = look.v, look.colors(), look.s
    arrow = _arrow(c["muted"])
    r = int(v["ui_radius"])
    rs = max(0, round(r * .72))             # controls are a little less round than cards
    compact = bool(v["compact"])
    over = bool(v["bg_file"]) and not v["performance_mode"]     # a custom background shows through the panels
    glass = v["panel_style"] == "glass" and not v["performance_mode"]
    card_a = float(v["ui_card"]) * (0.62 if glass else (0.9 if over else 1.0))
    side_a = 0.6 if glass else (0.82 if over else 1.0)
    card, side = rgba(c["panel"], card_a), rgba(c["side"], side_a)
    edge = rgba("#ffffff" if c["base"] == "dark" else "#000000", .12) if glass else c["line"]
    pv, ph = (S(5), S(11)) if compact else (S(8), S(15))
    fam = look.font_family()
    return f"""
* {{ font-family: '{fam}', 'Segoe UI'; font-size: {S(12)}px; }}
QWidget {{ color: {c['text']}; }}
QMainWindow, QDialog {{ background: {c['bg']}; }}
QFrame#side {{ background: {side}; border: none; }}
QFrame#card {{ background: {card}; border: 1px solid {edge}; border-radius: {r}px; }}
QFrame#card[on="true"] {{ border-color: {rgba(c['accent'], .5)}; }}
QLabel#h1 {{ font-size: {S(22)}px; font-weight: 600; }}
QLabel#h2 {{ font-size: {S(14)}px; font-weight: 600; }}
QLabel#muted {{ color: {c['muted']}; }}
QLabel#dim {{ color: {c['dim']}; font-size: {S(11)}px; }}
QLabel#sec {{ color: {c['dim']}; font-size: {S(10)}px; font-weight: 700; padding: {S(10)}px {S(8)}px {S(3)}px {S(8)}px; }}
QLabel#tag {{ background: {c['panel3']}; color: {c['muted']}; border-radius: 6px; padding: 2px {S(8)}px; font-size: {S(10)}px; font-weight: 700; }}
QLabel#tag[on="true"] {{ background: {c['soft']}; color: {c['accent']}; }}
QLabel#error {{ color: {c['bad']}; }}
QPushButton {{ background: {c['panel2']}; border: 1px solid transparent; border-radius: {max(rs, S(14))}px; padding: {pv}px {ph}px; font-weight: 500; }}
QPushButton:hover {{ background: {c['panel3']}; border-color: {rgba(c['accent'], .45) if v['effects'] and not v['performance_mode'] else c['line2']}; }}
QPushButton:pressed {{ background: {c['panel2']}; }}
QPushButton:disabled {{ color: {c['dim']}; border-color: {c['line']}; }}
QPushButton:checked {{ background: {c['soft']}; border-color: {c['accent']}; color: {c['accent']}; }}
QPushButton#primary {{ background: {c['accent']}; color: {c['ink']}; border-color: {c['accent']}; font-weight: 600; }}
QPushButton#primary:hover {{ background: {c['accent2']}; }}
QPushButton#primary:disabled {{ background: {c['panel3']}; color: {c['dim']}; border-color: {c['panel3']}; }}
QPushButton#danger {{ background: #c4514e; color: #ffffff; border-color: #c4514e; }}
QPushButton#danger:hover {{ background: #d5625f; }}
QPushButton#ghost {{ background: transparent; border-color: transparent; color: {c['muted']}; }}
QPushButton#ghost:hover {{ background: {c['panel2']}; color: {c['text']}; }}
QPushButton#nav {{ background: transparent; border: none; text-align: left; color: {c['muted']}; font-weight: 500; padding: {pv}px {S(12)}px; border-radius: {rs}px; }}
QPushButton#nav:hover {{ background: {c['panel']}; color: {c['text']}; }}
QPushButton#nav:checked {{ background: {c['soft']}; color: {c['text']}; font-weight: 600; }}
QToolButton {{ background: transparent; border: 1px solid transparent; border-radius: {max(4, rs - 2)}px; padding: {S(4)}px; }}
QToolButton:hover {{ background: {c['panel3']}; }}
QToolButton::menu-indicator {{ image: none; }}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit, QTextEdit {{
    background: {c['panel2']}; border: 1px solid transparent; border-radius: {rs}px; padding: {S(5)}px {S(10)}px;
    selection-background-color: {c['accent']}; selection-color: {c['ink']}; }}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus {{ border-color: {c['accent']}; }}
QComboBox:disabled, QSpinBox:disabled, QLineEdit:disabled {{ color: {c['dim']}; border-color: {c['line']}; }}
QComboBox::drop-down {{ border: none; width: {S(22)}px; }}
QComboBox::down-arrow {{ image: url("{arrow}"); width: {S(10)}px; height: {S(10)}px; }}
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{ width: 0; border: none; }}
QComboBox QAbstractItemView, QListView#suggest {{ background: {c['panel2']}; border: 1px solid {c['line2']}; outline: none; padding: 4px; selection-background-color: {c['panel3']}; selection-color: {c['text']}; }}
QListWidget, QTreeWidget, QTableWidget {{ background: transparent; border: none; outline: none; }}
QListWidget::item, QTreeWidget::item {{ padding: {S(3) if compact else S(6)}px {S(4)}px; border-radius: {max(4, rs - 3)}px; }}
QListWidget::item:hover, QTreeWidget::item:hover {{ background: {c['panel2']}; }}
QListWidget::item:selected, QTreeWidget::item:selected {{ background: {c['soft']}; color: {c['text']}; }}
QTreeWidget::branch {{ background: transparent; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: {S(9)}px; margin: 0; }}
QScrollBar:horizontal {{ background: transparent; height: {S(9)}px; margin: 0; }}
QScrollBar::handle {{ background: {c['panel3']}; border-radius: {S(4)}px; min-height: 28px; min-width: 28px; }}
QScrollBar::handle:hover {{ background: {c['line2']}; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ width: 0; height: 0; background: none; }}
QSlider::groove:horizontal {{ height: {S(5)}px; background: {c['panel3']}; border-radius: {S(2)}px; }}
QSlider::sub-page:horizontal {{ background: {c['accent']}; border-radius: {S(2)}px; }}
QSlider::handle:horizontal {{ background: {c['accent']}; border: 3px solid {c['panel']}; width: {S(10)}px; margin: -{S(6)}px 0; border-radius: {(S(10) + 6) // 2}px; }}
QCheckBox {{ spacing: {S(8)}px; }}
QCheckBox::indicator, QRadioButton::indicator {{ width: {S(15)}px; height: {S(15)}px; border: 1px solid {c['line2']}; border-radius: 5px; background: {c['panel2']}; }}
QCheckBox::indicator:checked, QRadioButton::indicator:checked {{ background: {c['accent']}; border-color: {c['accent']}; }}
QRadioButton::indicator {{ border-radius: {S(8)}px; }}
QMenu {{ background: {c['panel2']}; border: 1px solid {c['line2']}; padding: 5px; }}
QMenu::item {{ padding: {S(7)}px {S(26)}px {S(7)}px {S(12)}px; border-radius: 6px; }}
QMenu::item:selected {{ background: {c['panel3']}; }}
QMenu::item:disabled {{ color: {c['dim']}; }}
QMenu::separator {{ height: 1px; background: {c['line2']}; margin: 5px 8px; }}
QTabWidget::pane {{ border: none; border-top: 1px solid {c['line']}; }}
QTabBar {{ background: transparent; }}
QTabBar::tab {{ background: transparent; color: {c['muted']}; border: none; border-radius: {rs}px; padding: {S(7)}px {S(13)}px; margin: 0 2px {S(6)}px 0; font-weight: 600; }}
QTabBar::tab:hover {{ color: {c['text']}; }}
QTabBar::tab:selected {{ background: {c['soft']}; color: {c['text']}; }}
QTabBar#sub::tab {{ font-weight: 500; font-size: {S(11)}px; padding: {S(4)}px {S(11)}px; }}
QTabBar#sub::tab:selected {{ background: {c['soft']}; color: {c['accent']}; }}
QGroupBox {{ background: {card}; border: 1px solid {edge}; border-radius: {r}px; margin-top: {S(20)}px; padding: {S(10)}px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: {S(12)}px; top: 0; color: {c['muted']}; font-weight: 600; }}
QProgressBar {{ background: {c['panel3']}; border: none; border-radius: {S(4)}px; height: {S(8)}px; text-align: center; }}
QProgressBar::chunk {{ background: {c['accent']}; border-radius: {S(4)}px; }}
QHeaderView::section {{ background: transparent; border: none; border-bottom: 1px solid {c['line']}; padding: {S(6)}px; color: {c['muted']}; }}
QToolTip {{ background: {c['panel2']}; color: {c['text']}; border: 1px solid {c['line2']}; padding: 4px 6px; }}
"""


def apply(app: QApplication) -> None:
    """Push the current look onto the whole application."""
    c = look.colors()
    p = QPalette()
    for role, val in ((QPalette.Window, c["bg"]), (QPalette.WindowText, c["text"]), (QPalette.Base, c["panel2"]),
                      (QPalette.AlternateBase, c["panel"]), (QPalette.Text, c["text"]), (QPalette.Button, c["panel2"]),
                      (QPalette.ButtonText, c["text"]), (QPalette.Highlight, c["panel3"]), (QPalette.HighlightedText, c["text"]),
                      (QPalette.ToolTipBase, c["panel2"]), (QPalette.ToolTipText, c["text"]), (QPalette.PlaceholderText, c["dim"]),
                      (QPalette.Link, c["accent"])):
        p.setColor(role, QColor(val))
    app.setPalette(p)
    f = QFont(look.font_family())
    f.setPixelSize(look.s(12))
    f.setHintingPreference(QFont.PreferNoHinting)
    app.setFont(f)
    sheet = qss()
    if app.styleSheet() != sheet:           # restyling every widget is the slow part: only when it changed
        app.setStyleSheet("")               # swapping one sheet for another takes Qt several times as long
        app.setStyleSheet(sheet)


def send_shared() -> None:
    """Saves this app's look where the other Elkk apps can use it (see elkapp/shared.py)."""
    from .. import shared
    bg = look.files / look["bg_file"] if look["bg_file"] else None
    shared.write("studio", {"theme": look["theme"] if look["theme"] in ("dark", "light") else "dark", "accent": look["accent"],
                            "dim": look["bg_dim"], "blur": look["bg_blur"], "fit": look["bg_fit"], "anim": bool(look["animations"])}, bg)


def use_shared() -> bool:
    """Takes the look the other Elkk apps saved. False when there is none."""
    import shutil
    from .. import shared
    sl = shared.read()
    if not sl:
        return False
    for k, v in (("theme", sl["theme"]), ("accent", sl["accent"]), ("bg_dim", sl["dim"]), ("bg_blur", sl["blur"]), ("bg_fit", sl["fit"]), ("animations", sl["anim"])):
        look.set(k, v)
    p = shared.bg_path(sl)
    if p:
        name = "bg" + p.suffix.lower()
        for old in look.files.glob("bg.*"):
            try:
                old.unlink()
            except OSError:
                pass
        shutil.copyfile(p, look.files / name)
        look.set("bg_file", name)
    else:
        look.set("bg_file", "")
    return True
