"""Preview / program canvas: a native window that libobs draws into, plus mouse editing of scene items."""
from __future__ import annotations

import ctypes as C
import math

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt, QTimer, Signal
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QWidget

from .. import obs as O
from ..engine import DRAW_CB, Engine

HANDLE_PX = 9
SNAP_PX = 10        # OBS's default snap distance, in screen pixels
DRAG_PX = 3         # a click that wobbles less than this moves nothing
ROT_OFFSET = 28


def _dist(a, b) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _bounds(pts) -> tuple[float, float, float, float]:
    """(left, top, right, bottom) around some points."""
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def snap_offset(box, canvas, others, tol) -> tuple[float, float]:
    """How far to push `box` (left, top, right, bottom) so it snaps, the way OBS does it: screen edges first,
    then edges of other sources that sit beside it. Centres are not snapped to (OBS's default)."""
    found = []
    for axis in (0, 1):
        lo, hi, size, side = box[axis], box[axis + 2], canvas[axis], 1 - axis
        screen = [d for d in (-lo, size - hi) if abs(d) < tol]
        if screen:
            found.append(screen[0])
            continue
        near = [d for o in others if box[side] < o[side + 2] and box[side + 2] > o[side]        # beside it, not far away
                for d in (o[axis + 2] - lo, o[axis] - hi) if abs(d) < tol]
        found.append(min(near, key=abs, default=0.0))
    return found[0], found[1]


def _in_poly(p, poly) -> bool:
    inside, j = False, len(poly) - 1
    for i in range(len(poly)):
        xi, yi, xj, yj = *poly[i], *poly[j]
        if (yi > p[1]) != (yj > p[1]) and p[0] < (xj - xi) * (p[1] - yi) / ((yj - yi) or 1e-9) + xi:
            inside = not inside
        j = i
    return inside


class Preview(QWidget):
    """mode 'edit' = shows `scene_src` (studio preview or the program scene) and edits items;
    mode 'program' = shows the main output texture, no editing."""
    selection_changed = Signal()
    item_changed = Signal()
    edited = Signal()               # a drag or nudge finished
    context_requested = Signal(QPoint)

    def __init__(self, engine: Engine, mode: str = "edit", parent=None) -> None:
        super().__init__(parent)
        self.E = engine
        self.mode = mode
        self.setAttribute(Qt.WA_DontCreateNativeAncestors, True)
        self.setAttribute(Qt.WA_NativeWindow, True)
        self.setAttribute(Qt.WA_PaintOnScreen, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WA_OpaquePaintEvent, True)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumSize(160, 90)
        self.display = None
        self.background = 0xFF1B1B1F
        self._cb = DRAW_CB(self._draw)
        self.scene_src = None        # source drawn instead of the program output (studio preview)
        self.edit_src = None
        self.scene = None            # obs_scene_t being edited
        self.sel: list[int] = []     # selected item pointers (addref'd while selected)
        self.snap = True
        self.show_overlays = True
        self.safe_areas = False
        self._drag: dict | None = None
        self._canvas = (1920, 1080)

    def paintEngine(self):          # libobs paints, not Qt
        return None

    # ------------------------------------------------------------ display lifecycle
    def ensure_display(self) -> None:
        if self.display or not self.isVisible():
            return
        dpr = self.devicePixelRatioF()
        w, h = max(2, int(self.width() * dpr)), max(2, int(self.height() * dpr))
        data = O.InitData(int(self.winId()), w, h, 2, O.GS_RGBA, 0, 0)
        self.display = self.E.lib.obs_display_create(C.byref(data), self.background)
        if self.display:
            self.E.lib.obs_display_add_draw_callback(self.display, C.cast(self._cb, O.P), None)

    def set_background(self, r: int, g: int, b: int) -> None:
        """Colour around the canvas, to match the card the preview sits in."""
        self.background = 0xFF000000 | (b << 16) | (g << 8) | r
        if self.display:
            self.E.lib.obs_display_set_background_color(self.display, self.background)

    def destroy_display(self) -> None:
        if self.display:
            self.E.lib.obs_display_remove_draw_callback(self.display, C.cast(self._cb, O.P), None)
            self.E.lib.obs_display_destroy(self.display)
            self.display = None

    def set_enabled(self, on: bool) -> None:
        """Pause drawing (e.g. window minimised): saves GPU while a game runs."""
        if self.display:
            self.E.lib.obs_display_set_enabled(self.display, on)

    def showEvent(self, e) -> None:
        super().showEvent(e)
        w = self.parentWidget()
        while w and not w.isWindow():
            w.installEventFilter(self)
            w = w.parentWidget()
        self.ensure_display()
        self._follow()

    def eventFilter(self, obj, e) -> bool:
        if e.type() == QEvent.Move:     # Qt leaves this native window behind when only an ancestor moves
            QTimer.singleShot(0, self, self._follow)
        return False

    def _follow(self) -> None:
        win, handle = self.nativeParentWidget(), self.windowHandle()
        if win and handle and self.isVisible():
            pos = self.mapTo(win, QPoint(0, 0))
            if handle.position() != pos:
                handle.setPosition(pos)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self.ensure_display()
        if self.display:
            dpr = self.devicePixelRatioF()
            self.E.lib.obs_display_resize(self.display, max(2, int(self.width() * dpr)), max(2, int(self.height() * dpr)))

    def set_scene(self, scene_src, draw: bool = False) -> None:
        """Scene source to edit. draw=True (studio preview) also renders it; otherwise the program output is drawn."""
        L = self.E.lib
        if self.scene_src:
            L.obs_source_dec_showing(self.scene_src)
        self.clear_selection()
        self.edit_src = scene_src
        self.scene = self.E.scene_of(scene_src) if scene_src else None
        self.scene_src = scene_src if draw else None
        if self.scene_src:
            L.obs_source_inc_showing(self.scene_src)

    # ------------------------------------------------------------ geometry
    def _layout(self) -> tuple[float, float, float, float, float]:
        """(scale, x, y, w, h) of the canvas inside the widget, in *device* pixels."""
        v = self.E.video
        cw, ch = v.base_w, v.base_h
        self._canvas = (cw, ch)
        dpr = self.devicePixelRatioF()
        W, H = self.width() * dpr, self.height() * dpr
        pad = 8 * dpr
        sc = min((W - 2 * pad) / cw, (H - 2 * pad) / ch)
        sc = max(sc, 0.01)
        return sc, (W - cw * sc) / 2, (H - ch * sc) / 2, cw * sc, ch * sc

    def to_canvas(self, pos: QPointF) -> tuple[float, float]:
        sc, x, y, _, _ = self._layout()
        dpr = self.devicePixelRatioF()
        return ((pos.x() * dpr - x) / sc, (pos.y() * dpr - y) / sc)

    def _screen_len(self, px: float) -> float:
        """canvas units that correspond to `px` screen pixels"""
        sc, *_ = self._layout()
        return px * self.devicePixelRatioF() / sc

    # ------------------------------------------------------------ drawing (graphics thread)
    def _draw(self, _p, cx, cy) -> None:
        L = self.E.lib
        try:
            v = self.E.video
            cw, ch = v.base_w, v.base_h
            pad = 8 * self.devicePixelRatioF()
            sc = max(min((cx - 2 * pad) / cw, (cy - 2 * pad) / ch), 0.01)
            x, y, w, h = int((cx - cw * sc) / 2), int((cy - ch * sc) / 2), int(cw * sc), int(ch * sc)
            L.gs_viewport_push()
            L.gs_projection_push()
            L.gs_ortho(0.0, float(cw), 0.0, float(ch), -100.0, 100.0)
            L.gs_set_viewport(x, y, w, h)
            if self.scene_src:
                L.obs_source_video_render(self.scene_src)
            else:
                L.obs_render_main_texture()
            for inset in (0.5, 1.5):    # the edge of the screen: what is outside it is not recorded
                i = inset / sc
                self._lines([(i, i), (cw - i, i), (cw - i, ch - i), (i, ch - i), (i, i)], (0.55, 0.62, 0.6, 1.0))
            if self.show_overlays and self.mode == "edit":
                self._draw_overlays(sc)
            L.gs_projection_pop()
            L.gs_viewport_pop()
        except Exception:  # noqa: BLE001
            pass

    def _lines(self, pts, color, mode=O.GS_LINESTRIP) -> None:
        L = self.E.lib
        solid = L.obs_get_base_effect(O.EFFECT_SOLID)
        par = L.gs_effect_get_param_by_name(solid, b"color")
        L.gs_effect_set_vec4(par, C.byref(O.Vec4(*color)))
        while L.gs_effect_loop(solid, b"Solid"):
            L.gs_render_start(True)
            for px, py in pts:
                L.gs_vertex2f(px, py)
            L.gs_render_stop(mode)

    def _draw_overlays(self, sc: float) -> None:
        E = self.E
        hs = HANDLE_PX / sc / 2
        for it in list(self.sel):
            c = E.item_corners(it)
            self._lines(c + [c[0]], (0.25, 0.65, 1.0, 1.0))
            if E.lib.obs_sceneitem_locked(it):
                continue
            for hx, hy in self._handle_pts(c):
                self._lines([(hx - hs, hy - hs), (hx + hs, hy - hs), (hx - hs, hy + hs), (hx + hs, hy + hs)],
                            (0.25, 0.65, 1.0, 1.0), 4)
        if self.safe_areas:
            cw, ch = self._canvas
            for f in (0.9, 0.8):
                x0, y0 = cw * (1 - f) / 2, ch * (1 - f) / 2
                self._lines([(x0, y0), (cw - x0, y0), (cw - x0, ch - y0), (x0, ch - y0), (x0, y0)], (0.9, 0.9, 0.3, 0.8))

    @staticmethod
    def _handle_pts(c):
        tl, tr, br, bl = c
        mid = lambda a, b: ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)  # noqa: E731
        return [tl, mid(tl, tr), tr, mid(tr, br), br, mid(br, bl), bl, mid(bl, tl)]

    # ------------------------------------------------------------ selection
    def clear_selection(self) -> None:
        for it in self.sel:
            self.E.lib.obs_sceneitem_release(it)
        self.sel = []

    def select(self, items: list[int], emit: bool = True) -> None:
        keep = list(items)
        for it in keep:
            self.E.lib.obs_sceneitem_addref(it)
        old, self.sel = self.sel, keep
        for it in old:
            self.E.lib.obs_sceneitem_release(it)
        if emit:
            self.selection_changed.emit()

    def selected_ids(self) -> list[int]:
        return [self.E.lib.obs_sceneitem_get_id(i) for i in self.sel]

    def _items_top_first(self) -> list[int]:
        if not self.scene:
            return []
        its = self.E.items(self.scene)
        its.reverse()
        return its

    def _hit_item(self, p, its) -> int | None:
        L = self.E.lib
        for it in its:
            if L.obs_sceneitem_visible(it) and _in_poly(p, self.E.item_corners(it)):
                return it
        return None

    # ------------------------------------------------------------ mouse
    def _handle_at(self, p) -> tuple[int, int] | None:
        """Handle under canvas point p on the (single) selected item: (hx, hy) in {0,.5,1}, or (9, 9) = rotate."""
        if len(self.sel) != 1 or self.E.lib.obs_sceneitem_locked(self.sel[0]):
            return None
        c = self.E.item_corners(self.sel[0])
        near = self._screen_len(HANDLE_PX)
        hp = self._handle_pts(c)
        order = [(0, 0), (0.5, 0), (1, 0), (1, 0.5), (1, 1), (0.5, 1), (0, 1), (0, 0.5)]
        for (hx, hy), pt in zip(order, hp):
            if _dist(p, pt) <= near:
                return (hx, hy)
        top = hp[1]
        ex = (c[1][0] - c[0][0], c[1][1] - c[0][1])
        ey = (c[3][0] - c[0][0], c[3][1] - c[0][1])
        ln = math.hypot(*ey) or 1
        rp = (top[0] - ey[0] / ln * self._screen_len(ROT_OFFSET), top[1] - ey[1] / ln * self._screen_len(ROT_OFFSET))
        if _dist(p, rp) <= near:
            return (9, 9)
        return None

    def mousePressEvent(self, e) -> None:
        if self.mode != "edit" or not self.scene:
            return
        self.setFocus()
        p = self.to_canvas(e.position())
        if e.button() == Qt.RightButton:
            hit = self._hit_item(p, self._items_top_first())
            if hit and hit not in self.sel:
                self.select([hit])
            self.context_requested.emit(e.globalPosition().toPoint())
            return
        if e.button() != Qt.LeftButton:
            return
        L, E = self.E.lib, self.E
        h = self._handle_at(p)
        if h:
            it = self.sel[0]
            c0 = E.item_corners(it)
            grab = (0.0, 0.0)           # from the mouse to the handle's centre, so the edge does not jump
            if h != (9, 9):
                order = [(0, 0), (0.5, 0), (1, 0), (1, 0.5), (1, 1), (0.5, 1), (0, 1), (0, 0.5)]
                pt = self._handle_pts(c0)[order.index(h)]
                grab = (pt[0] - p[0], pt[1] - p[1])
            self._drag = {"kind": "rotate" if h == (9, 9) else "resize", "h": h, "it": it, "p0": p, "grab": grab,
                          "alt": bool(e.modifiers() & Qt.AltModifier), "x0": E.item_xform(it), "c0": c0,
                          "others": self._other_boxes(), "from": e.position(), "moved": False}
            return
        its = self._items_top_first()
        hit = self._hit_item(p, its)
        try:
            if hit:
                if e.modifiers() & Qt.ControlModifier:
                    ids = [i for i in self.sel] + ([hit] if hit not in self.sel else [])
                    self.select(ids)
                elif hit not in self.sel:
                    self.select([hit])
                if self.sel and all(not L.obs_sceneitem_locked(i) for i in self.sel):
                    self._drag = {"kind": "move", "p0": p, "starts": [(i, E.item_xform(i)) for i in self.sel],
                                  "box": _bounds([c for i in self.sel for c in E.item_corners(i)]),
                                  "others": self._other_boxes(), "from": e.position(), "moved": False}
            else:
                self.select([])
        finally:
            E.release_items(its)

    def mouseMoveEvent(self, e) -> None:
        if self.mode != "edit" or not self.scene:
            return
        p = self.to_canvas(e.position())
        d = self._drag
        if not d:
            h = self._handle_at(p)
            self.setCursor(self._cursor_for(h) if h else Qt.ArrowCursor)
            return
        E = self.E
        if not d["moved"]:
            if (e.position() - d["from"]).manhattanLength() < DRAG_PX:
                return
            d["moved"] = True
        if d["kind"] == "move":
            dx, dy = p[0] - d["p0"][0], p[1] - d["p0"][1]
            if self.snap and not (e.modifiers() & Qt.ControlModifier):      # Ctrl = no snapping, as in OBS
                dx, dy = self._snap_move(d, dx, dy)
            dx, dy = round(dx), round(dy)
            for it, x0 in d["starts"]:
                E.set_item_xform(it, x=x0["x"] + dx, y=x0["y"] + dy)
        elif d["kind"] == "rotate":
            c = d["c0"]
            cx_, cy_ = (c[0][0] + c[2][0]) / 2, (c[0][1] + c[2][1]) / 2
            ang = math.degrees(math.atan2(p[1] - cy_, p[0] - cx_)) + 90
            if e.modifiers() & Qt.ShiftModifier or self.snap:
                for t in range(0, 361, 45):
                    if abs(ang % 360 - t) < 4:
                        ang = t
            w = _dist(c[0], c[1])
            h = _dist(c[0], c[3])
            r = math.radians(ang)
            ex, ey = (math.cos(r), math.sin(r)), (-math.sin(r), math.cos(r))
            E.set_item_xform(d["it"], rot=ang % 360, x=cx_ - ex[0] * w / 2 - ey[0] * h / 2, y=cy_ - ex[1] * w / 2 - ey[1] * h / 2)
        elif d["kind"] == "resize":
            self._resize(d, p, e)
        self.item_changed.emit()

    def mouseReleaseEvent(self, e) -> None:
        d, self._drag = self._drag, None
        if d and d["moved"]:
            self.edited.emit()

    def _other_boxes(self) -> list[tuple[float, float, float, float]]:
        """Boxes of the visible sources not being dragged, read once when the drag starts."""
        its = self._items_top_first()
        boxes = [_bounds(self.E.item_corners(o)) for o in its if o not in self.sel and self.E.lib.obs_sceneitem_visible(o)]
        self.E.release_items(its)
        return boxes

    def _snap_move(self, d, dx, dy):
        left, top, right, bottom = d["box"]          # where the drag started, never where the item is now
        box = (left + dx, top + dy, right + dx, bottom + dy)
        ox, oy = snap_offset(box, self._canvas, d["others"], self._screen_len(SNAP_PX))
        return dx + ox, dy + oy
    def _resize(self, d, p, e) -> None:
        E = self.E
        hx, hy = d["h"]
        c = d["c0"]
        x0 = d["x0"]
        ex_v, ey_v = (c[1][0] - c[0][0], c[1][1] - c[0][1]), (c[3][0] - c[0][0], c[3][1] - c[0][1])
        w, h = math.hypot(*ex_v) or 1, math.hypot(*ey_v) or 1
        ex, ey = (ex_v[0] / w, ex_v[1] / w), (ey_v[0] / h, ey_v[1] / h)
        ax, ay = 1 - hx, 1 - hy                      # anchor in unit coords
        A = (c[0][0] + ex_v[0] * ax + ey_v[0] * ay, c[0][1] + ex_v[1] * ax + ey_v[1] * ay)
        if d["alt"]:
            self._crop(d, p, hx, hy, ex, ey, w, h)
            return
        p = (p[0] + d["grab"][0], p[1] + d["grab"][1])      # where the dragged handle is now
        snapped = [False, False]
        if self.snap and not (e.modifiers() & Qt.ControlModifier) and x0["rot"] % 90 == 0:
            # only the edges being dragged snap: give snap_offset a box with no width at the handle
            other = (A[0] + ex_v[0] * (hx - ax), A[1] + ey_v[1] * (hy - ay))
            box = (min(p[0], A[0]) if hx == 0.5 else p[0], min(p[1], A[1]) if hy == 0.5 else p[1],
                   max(p[0], other[0]) if hx == 0.5 else p[0], max(p[1], other[1]) if hy == 0.5 else p[1])
            ox, oy = snap_offset(box, self._canvas, d["others"], self._screen_len(SNAP_PX))
            ox, oy = (0.0 if hx == 0.5 else ox), (0.0 if hy == 0.5 else oy)
            p, snapped = (p[0] + ox, p[1] + oy), [bool(ox), bool(oy)]
        dvec = (p[0] - A[0], p[1] - A[1])
        lx, ly = dvec[0] * ex[0] + dvec[1] * ex[1], dvec[0] * ey[0] + dvec[1] * ey[1]
        nw = w if hx == 0.5 else (lx if hx == 1 else -lx)
        nh = h if hy == 0.5 else (ly if hy == 1 else -ly)
        corner = hx != 0.5 and hy != 0.5
        if corner and not (e.modifiers() & Qt.ShiftModifier):
            # keep the shape; the side that snapped decides the size, so it stays on the edge
            turned = x0["rot"] % 180 == 90
            sx_, sy_ = snapped[::-1] if turned else snapped
            s = nw / w if sx_ else nh / h if sy_ else max(nw / w, nh / h)
            nw, nh = w * s, h * s
        nw, nh = max(nw, 4.0), max(nh, 4.0)
        if x0["btype"] != O.BOUNDS_NONE:
            E.set_item_xform(d["it"], bw=x0["bw"] * nw / w, bh=x0["bh"] * nh / h)
        else:
            E.set_item_xform(d["it"], sx=x0["sx"] * nw / w, sy=x0["sy"] * nh / h)
        # keep the anchor where it was: new top-left from anchor, new size and the rotation axes
        tlx = A[0] - ex[0] * ax * nw - ey[0] * ay * nh
        tly = A[1] - ex[1] * ax * nw - ey[1] * ay * nh
        E.set_item_xform(d["it"], x=tlx, y=tly)

    def _crop(self, d, p, hx, hy, ex, ey, w, h) -> None:
        E = self.E
        x0 = d["x0"]
        dx, dy = p[0] - d["p0"][0], p[1] - d["p0"][1]
        lx, ly = dx * ex[0] + dx * 0 + dy * ex[1], dx * ey[0] + dy * ey[1]
        sx, sy = (x0["sx"] or 1), (x0["sy"] or 1)
        l, t, r, b = x0["crop"]
        if hx == 0:
            l = max(0, int(l + lx / sx))
        elif hx == 1:
            r = max(0, int(r - lx / sx))
        if hy == 0:
            t = max(0, int(t + ly / sy))
        elif hy == 1:
            b = max(0, int(b - ly / sy))
        E.set_item_xform(d["it"], crop=(l, t, r, b))

    @staticmethod
    def _cursor_for(h):
        if h == (9, 9):
            return Qt.CrossCursor
        return {(0, 0): Qt.SizeFDiagCursor, (1, 1): Qt.SizeFDiagCursor, (1, 0): Qt.SizeBDiagCursor, (0, 1): Qt.SizeBDiagCursor,
                (0.5, 0): Qt.SizeVerCursor, (0.5, 1): Qt.SizeVerCursor, (0, 0.5): Qt.SizeHorCursor, (1, 0.5): Qt.SizeHorCursor}.get(h, Qt.ArrowCursor)

    def keyPressEvent(self, e) -> None:
        if self.mode != "edit" or not self.sel:
            return super().keyPressEvent(e)
        step = 10 if e.modifiers() & Qt.ShiftModifier else 1
        d = {Qt.Key_Left: (-step, 0), Qt.Key_Right: (step, 0), Qt.Key_Up: (0, -step), Qt.Key_Down: (0, step)}.get(e.key())
        if d:
            for it in self.sel:
                if not self.E.lib.obs_sceneitem_locked(it):
                    x = self.E.item_xform(it)
                    self.E.set_item_xform(it, x=x["x"] + d[0], y=x["y"] + d[1])
            self.item_changed.emit()
            self.edited.emit()
            return
        super().keyPressEvent(e)
