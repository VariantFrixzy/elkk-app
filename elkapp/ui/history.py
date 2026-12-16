"""Undo / redo and copy / paste for the items of a scene.

A scene is remembered as a list of (item id, source name, transform, visible, locked), bottom to top.
Removed sources are kept as their saved data, so they can be created again."""
from __future__ import annotations

import json

from .. import obs as O

LIMIT = 100


class History:
    def __init__(self, engine) -> None:
        self.E = engine
        self.clip: list = []                # copied items: (source name, transform, visible)
        self.data: dict[str, bytes] = {}    # source name -> saved data of a source that was removed or copied
        self.key = None                     # scene collection the history belongs to
        self.clear()

    def clear(self) -> None:
        self.done, self.undone = [], []     # (scene name, before, after)
        self.last: dict[str, list] = {}
        self.alias: dict = {}               # (scene, old item id) -> the id it has after being created again

    # ---------------------------------------------------------------- reading the scene
    def _scene(self, name: str):
        src = self.E.get_source(name)
        if not src:
            return None, None
        return src, self.E.scene_of(src)

    def snapshot(self, name: str) -> list | None:
        E, L = self.E, self.E.lib
        src, scene = self._scene(name)
        if not scene:
            E.release(src)
            return None
        items = E.items(scene)
        out = [(L.obs_sceneitem_get_id(i), E.name_of(E.item_source(i)), E.item_xform(i),
                bool(L.obs_sceneitem_visible(i)), bool(L.obs_sceneitem_locked(i))) for i in items]
        E.release_items(items)
        E.release(src)
        return out

    @staticmethod
    def _shape(snap: list) -> list:
        round_ = lambda v: round(v, 2) if isinstance(v, float) else v  # noqa: E731
        return [(i, {k: round_(v) for k, v in x.items()}, vis, lock) for i, _n, x, vis, lock in snap]

    def checkpoint(self, name: str, key=None) -> None:
        if key != self.key:
            self.key = key
            self.clear()
        snap = self.snapshot(name)
        if snap is None:
            return
        old = self.last.get(name)
        self.last[name] = snap
        if old is not None and self._shape(old) != self._shape(snap):
            self.done.append((name, old, snap))
            del self.done[:-LIMIT]
            self.undone.clear()

    # ---------------------------------------------------------------- undo / redo
    def step(self, redo: bool = False) -> str | None:
        """Undo (or redo) one change. Returns the scene it happened in, None when there is nothing left."""
        src_list, dst = (self.undone, self.done) if redo else (self.done, self.undone)
        while src_list:
            name, before, after = src_list.pop()
            if self._restore(name, after if redo else before):
                dst.append((name, before, after))
                self.last[name] = self.snapshot(name)
                return name
        return None

    def _now(self, name: str, iid: int) -> int:
        while (name, iid) in self.alias:
            iid = self.alias[(name, iid)]
        return iid

    def remember(self, source) -> None:
        d = self.E.lib.obs_save_source(source)
        if d:
            self.data[self.E.name_of(source)] = self.E.lib.obs_data_get_json(d)
            self.E.release_data(d)

    def _source(self, name: str, rename: str = ""):
        """A new reference to the source: the live one, or created again from its saved data."""
        L = self.E.lib
        if not rename:
            src = self.E.get_source(name)
            if src:
                return src
        data = self.data.get(name)
        if not data:
            return None
        if rename:
            saved = json.loads(data)
            saved["name"] = rename
            saved.pop("uuid", None)
            data = json.dumps(saved).encode("utf-8")
        d = L.obs_data_create_from_json(data)
        src = L.obs_load_source(d) or None
        self.E.release_data(d)
        return src

    def _restore(self, name: str, want: list) -> bool:
        E, L = self.E, self.E.lib
        src, scene = self._scene(name)
        if not scene:
            E.release(src)
            return False
        items = E.items(scene)
        now = {L.obs_sceneitem_get_id(i): i for i in items}
        keep = {self._now(name, w[0]) for w in want}
        for iid, item in now.items():
            if iid not in keep:
                self.remember(E.item_source(item))
                L.obs_sceneitem_remove(item)
        ordered, extra = [], []
        for iid, sname, xform, visible, locked in want:
            real = self._now(name, iid)
            item = now.get(real)
            if not item:
                s = self._source(sname)
                if not s:
                    continue
                item = E.add_item(scene, s)
                E.release(s)
                L.obs_sceneitem_addref(item)
                extra.append(item)
                self.alias[(name, real)] = L.obs_sceneitem_get_id(item)
            E.set_item_xform(item, **xform)
            L.obs_sceneitem_set_visible(item, visible)
            L.obs_sceneitem_set_locked(item, locked)
            ordered.append(item)
        for pos, item in enumerate(ordered):
            L.obs_sceneitem_set_order_position(item, pos)
        E.release_items(items + extra)
        E.release(src)
        return True

    # ---------------------------------------------------------------- copy / paste
    def copy(self, items: list) -> None:
        E, L = self.E, self.E.lib
        self.clip = []
        for item in items:
            s = E.item_source(item)
            self.remember(s)
            self.clip.append((E.name_of(s), E.item_xform(item), bool(L.obs_sceneitem_visible(item))))

    def paste(self, name: str, duplicate: bool = False) -> list:
        """Returns the new items (with a reference each, for the caller to release)."""
        E, L = self.E, self.E.lib
        src, scene = self._scene(name)
        made = []
        for sname, xform, visible in self.clip if scene else []:
            if sname == name:               # a scene cannot contain itself
                continue
            s = self._source(sname, E.unique_name(sname) if duplicate else "")
            if not s:
                continue
            item = E.add_item(scene, s)
            E.release(s)
            if not item:
                continue
            L.obs_sceneitem_addref(item)
            E.set_item_xform(item, **xform)
            L.obs_sceneitem_set_visible(item, visible)
            made.append(item)
        E.release(src)
        return made
