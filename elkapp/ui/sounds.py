"""Interface sounds, shortcut sounds and background music. Built-in styles are synthesised here (no audio files).

Everything is off until turned on: the app records desktop audio, so its own noises would end up in clips."""
from __future__ import annotations

import logging
import math
import os
import random
import shutil
import struct
import wave
import zipfile
from pathlib import Path

from PySide6.QtCore import QObject, QUrl

from .looks import look

log = logging.getLogger("elkk")
RATE = 44100
STYLES = [("soft", "Soft"), ("clicky", "Clicky"), ("retro", "Retro"), ("bubble", "Bubble")]
SLOTS = [("hover", "Hovering"), ("click", "Clicks"), ("on", "Switch on"), ("off", "Switch off"), ("apply", "Start recording / replay"),
         ("nav", "Changing pages"), ("notify", "Notifications"), ("error", "Errors")]
AUDIO_EXT = (".wav", ".mp3", ".ogg", ".m4a", ".aac", ".flac", ".mp4")
MAX_SOUND = 5 * 1024 * 1024

# style -> slot -> notes: (start, seconds, hertz or 0 for noise, volume, shape, pitch slide)
_S, _Q, _T, _N = "sine", "square", "tri", "noise"
RECIPES = {
    "soft": {
        "hover": [(0, .035, 1800, .06, _S, 1)], "click": [(0, .06, 620, .22, _S, .7), (0, .02, 0, .05, _N, 1)],
        "on": [(0, .09, 660, .22, _S, 1), (.06, .12, 990, .2, _S, 1)], "off": [(0, .08, 880, .18, _S, 1), (.06, .12, 587, .16, _S, 1)],
        "apply": [(i * .06, .35, f, .18, _T, 1) for i, f in enumerate((523, 659, 784, 1047))],
        "nav": [(0, .12, 0, .08, _N, 1)], "notify": [(0, .5, 1318, .12, _S, 1), (.02, .6, 1976, .05, _S, 1)],
        "error": [(0, .16, 220, .2, _T, 1), (.12, .22, 196, .2, _T, 1)],
    },
    "clicky": {
        "hover": [(0, .012, 0, .06, _N, 1)], "click": [(0, .018, 0, .35, _N, 1), (.035, .02, 0, .18, _N, 1)],
        "on": [(0, .02, 0, .35, _N, 1), (.01, .05, 1200, .08, _Q, 1)], "off": [(0, .02, 0, .3, _N, 1), (.01, .05, 700, .07, _Q, 1)],
        "apply": [(i * .05, .02, 0, .3, _N, 1) for i in range(4)], "nav": [(0, .03, 0, .2, _N, 1)],
        "notify": [(0, .02, 0, .25, _N, 1), (.02, .12, 1600, .07, _Q, 1)],
        "error": [(0, .06, 180, .14, _Q, 1), (.08, .06, 180, .14, _Q, 1)],
    },
    "retro": {
        "hover": [(0, .03, 1400, .03, _Q, 1)], "click": [(0, .05, 880, .08, _Q, 1.5)],
        "on": [(0, .06, 523, .08, _Q, 1), (.05, .06, 784, .08, _Q, 1)], "off": [(0, .06, 784, .07, _Q, 1), (.05, .06, 523, .07, _Q, 1)],
        "apply": [(i * .06, .08, f, .08, _Q, 1) for i, f in enumerate((523, 659, 784, 1047, 1319))],
        "nav": [(0, .08, 330, .06, _Q, 2)], "notify": [(0, .07, 988, .08, _Q, 1), (.08, .2, 1319, .08, _Q, 1)],
        "error": [(0, .2, 220, .09, _Q, .5)],
    },
    "bubble": {
        "hover": [(0, .03, 900, .06, _S, 1.6)], "click": [(0, .08, 400, .25, _S, 2.2)],
        "on": [(0, .09, 420, .22, _S, 2), (.07, .09, 640, .2, _S, 2)], "off": [(0, .09, 900, .2, _S, .5), (.07, .09, 620, .18, _S, .5)],
        "apply": [(i * .07, .12, 360 + i * 130, .2, _S, 2) for i in range(4)], "nav": [(0, .1, 300, .12, _S, 2.6)],
        "notify": [(0, .12, 700, .18, _S, 1.8), (.13, .16, 1000, .15, _S, 1.5)], "error": [(0, .2, 420, .24, _S, .4)],
    },
}


def synth(style: str, slot: str, path: Path) -> None:
    notes = RECIPES[style][slot]
    n = int(RATE * (max(s + d for s, d, *_ in notes) + .02))
    buf = [0.0] * n
    rnd = random.Random(f"{style}:{slot}")
    for start, dur, hz, vol, shape, slide in notes:
        first, count, phase = int(start * RATE), int(dur * RATE), 0.0
        for i in range(count):
            t = i / count
            env = min(1.0, i / (RATE * .004)) * (0.001 ** t)
            if shape == _N:
                v = rnd.uniform(-1, 1) * (1 - t)
            else:
                phase += hz * (slide ** t) / RATE
                f = phase % 1
                v = math.sin(f * math.tau) if shape == _S else (1.0 if f < .5 else -1.0) if shape == _Q else 4 * abs(f - .5) - 1
            if first + i < n:
                buf[first + i] += v * vol * env
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(struct.pack(f"<{n}h", *(int(max(-1.0, min(1.0, x)) * 32767) for x in buf)))


class Sounds(QObject):
    def __init__(self) -> None:
        super().__init__()
        self._players: dict[str, tuple] = {}
        self._music = None

    # ---------------------------------------------------------------- choosing
    def library(self) -> dict[str, list[Path]]:
        """Category -> sound files the user added."""
        root = look.files / "library"
        if not root.is_dir():
            return {}
        out = {d.name: sorted(p for p in d.iterdir() if p.suffix.lower() in AUDIO_EXT) for d in sorted(root.iterdir()) if d.is_dir()}
        return {k: v for k, v in out.items() if v}

    def choices(self) -> list[tuple[str, str]]:
        """(value, label) for a sound picker."""
        out = [(f"{p}:{slot}", f"{pn}: {sn}") for p, pn in STYLES for slot, sn in SLOTS]
        out += [(f"lib:{cat}/{p.name}", f"{cat}: {p.stem}") for cat, files in self.library().items() for p in files]
        return out

    def file_for(self, choice: str) -> Path | None:
        if choice.startswith("file:"):
            p = look.files / os.path.basename(choice[5:])
        elif choice.startswith("lib:"):
            cat, _, name = choice[4:].partition("/")
            p = look.files / "library" / os.path.basename(cat) / os.path.basename(name)
        else:
            style, _, slot = choice.partition(":")
            if style not in RECIPES or slot not in RECIPES[style]:
                return None
            p = look.files / "synth" / f"{style}-{slot}.wav"
            if not p.exists():
                p.parent.mkdir(parents=True, exist_ok=True)
                synth(style, slot, p)
        return p if p.is_file() else None

    def choice_for(self, slot: str) -> str:
        own = look["sound_own"].get(slot)
        return f"file:{own}" if own else look["sound_map"].get(slot) or f"{look['sound_pack']}:{slot}"

    # ---------------------------------------------------------------- playing
    def play(self, slot: str, force: bool = False) -> None:
        if not force and (not look["sounds"] or look["performance_mode"] or (look["sound_quiet_rec"] and look.busy)):
            return
        self.play_choice(self.choice_for(slot))

    def shortcut(self, action: str) -> None:
        """Sound picked for one keyboard shortcut (plays even when interface sounds are off: it is feedback in games)."""
        choice = look["hotkey_sounds"].get(action)
        if choice and choice != "off" and not look["performance_mode"]:
            self.play_choice(choice)

    def play_choice(self, choice: str) -> bool:
        path = self.file_for(choice)
        if not path:
            return False
        try:
            from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QSoundEffect
            key = str(path)
            vol = max(0.0, min(1.0, float(look["sound_volume"])))
            if key not in self._players:
                if path.suffix.lower() == ".wav":
                    fx = QSoundEffect(self)
                    fx.setSource(QUrl.fromLocalFile(key))
                    self._players[key] = (fx, fx)
                else:
                    pl, ao = QMediaPlayer(self), QAudioOutput(self)
                    pl.setAudioOutput(ao)
                    pl.setSource(QUrl.fromLocalFile(key))
                    self._players[key] = (pl, ao)
            player, out = self._players[key]
            out.setVolume(vol)
            player.stop()
            player.play()
            return True
        except Exception:  # noqa: BLE001  (no audio device, codec missing)
            log.exception("could not play %s", path)
            return False

    def music(self, visible: bool) -> None:
        """Background music on repeat, silent when the window is away or a recording runs."""
        name = look["music_file"]
        want = bool(look["bg_music"] and name and visible and not look["performance_mode"]
                    and not (look["sound_quiet_rec"] and look.busy)
                    and (look.files / name).is_file())
        if not want and not self._music:
            return
        from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
        if not self._music:
            pl, ao = QMediaPlayer(self), QAudioOutput(self)
            pl.setAudioOutput(ao)
            pl.setLoops(QMediaPlayer.Loops.Infinite)
            self._music = (pl, ao, [""])
        pl, ao, cur = self._music
        ao.setVolume(float(look["music_volume"]))
        if want:
            if cur[0] != name:
                cur[0] = name
                pl.setSource(QUrl.fromLocalFile(str(look.files / name)))
            if pl.playbackState() != QMediaPlayer.PlaybackState.PlayingState:
                pl.play()
        elif pl.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            pl.pause()

    def release(self, name: str) -> None:
        """Forget players holding a file that is about to be replaced or deleted."""
        for key in [k for k in self._players if name in k]:
            self._players.pop(key)[0].stop()
        if self._music and self._music[2][0] == name:
            self._music[0].stop()
            self._music[0].setSource(QUrl())
            self._music[2][0] = ""

    # ---------------------------------------------------------------- your library
    def add(self, paths: list[str]) -> tuple[int, int]:
        """Copy sound files (or the sounds inside zips) into the library. Returns (added, skipped)."""
        added = skipped = 0
        root = look.files / "library"
        for src in map(Path, paths):
            if src.suffix.lower() == ".zip":
                try:
                    with zipfile.ZipFile(src) as z:
                        for info in z.infolist()[:500]:
                            name = Path(info.filename.replace("\\", "/"))
                            if info.is_dir() or name.suffix.lower() not in AUDIO_EXT or info.file_size > MAX_SOUND:
                                skipped += not info.is_dir()
                                continue
                            cat = name.parent.name if name.parent.name not in ("", ".", "..") else src.stem
                            dst = root / cat[:40] / name.name        # .name only: nothing can escape the folder
                            dst.parent.mkdir(parents=True, exist_ok=True)
                            dst.write_bytes(z.read(info))
                            added += 1
                except (OSError, zipfile.BadZipFile, RuntimeError):
                    skipped += 1
            elif src.suffix.lower() in AUDIO_EXT and src.is_file() and src.stat().st_size <= MAX_SOUND:
                dst = root / "My sounds" / src.name
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
                added += 1
            else:
                skipped += 1
        return added, skipped

    def remove_category(self, name: str) -> None:
        self._players.clear()
        shutil.rmtree(look.files / "library" / os.path.basename(name), ignore_errors=True)


sounds = Sounds()
