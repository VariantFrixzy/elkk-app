# Elkk Studio (beta)

Elkk Studio is a free, open-source streaming and recording app for Windows 10/11 (64-bit). It has what you expect from OBS Studio (scenes, sources, a live preview you can drag and resize, transitions, filters, an audio mixer, streaming, recording, a replay buffer, a virtual camera and Studio Mode) in the clean look of ELKK Tweaks, with the **ELKK instant-replay clipper** built in. Colour themes, backgrounds, layout, animations and sounds are under Customize. It was called Elkk App in version 1.0.0; settings and clips carry over.

It is not a rebranded copy of OBS. The user interface is written from scratch in Python with Qt for Python (PySide6). The video and audio engine is **libobs**, the same library OBS Studio itself is built on, which Elkk Studio drives through ctypes. The Windows capture, NVENC/x264 encoders, RTMP/SRT outputs and filters are therefore the real, battle-tested OBS code.

Elkk Studio is not affiliated with or endorsed by the OBS Project.

## Features

| Area | What is there |
| --- | --- |
| Scenes and sources | Display, window and game capture; video capture device; audio input and output; application audio capture; image; slideshow; media file; text; colour; nested scenes; groups |
| Preview | Drag, resize, rotate and crop items on the canvas, edge snapping, safe areas, a screen border, undo/redo and copy/paste with OBS shortcuts, transform dialog, fit/stretch/centre, Studio Mode with a separate program view |
| Transitions | Cut, Fade, Swipe, Slide, Stinger, Fade to colour, Luma wipe, with a duration |
| Filters | Colour correction, chroma key, colour key, crop/pad, scroll, sharpen, LUT, noise suppression, gain, compressor, noise gate, limiter and more (every filter libobs offers) |
| Audio | Mixer with meters, faders, mute, monitoring, advanced audio properties (balance, sync offset, tracks) |
| Output | Twitch, YouTube, Kick, TikTok and custom RTMP, SRT, recording to MKV/MP4/MOV, replay buffer, virtual camera; NVENC (H.264/HEVC/AV1), Intel QSV, x264 |
| Settings | Separate Recording and Streaming output (simple and advanced), audio, video, global hotkeys, profiles, scene collections (import/export), stream key stored encrypted with Windows DPAPI; Connect Twitch / Connect YouTube sign in and fill in the key for you |
| Import | Settings and scenes from OBS Studio and Streamlabs; looks and sounds from ELKK Tweaks (installed or a shared .zip) |
| Stats | CPU, memory, disk space, FPS, render time, missed and dropped frames, bitrate |
| Clipper | Instant replay (always recording the last 10-120 seconds), one-key clip save, game auto-detection and per-game folders, clip recording, screenshots, mic gate/denoise, hotbar overlay, toast notifications, clip library with thumbnails, trim/GIF/WebM/TikTok/MP3 export, and a clip editor (cuts, speed, colour, titles, fades, aspect ratio, render) |
| Updates | With automatic checks on, a new version found when the app starts is installed from GitHub (checksum verified); otherwise it asks first. Help, Check for updates. |
| Privacy | No telemetry, no accounts, no network access except what you start (streaming, the Twitch or YouTube sign-in, the optional FFmpeg download for export tools) and a version check on GitHub at start and once a day, which you can turn off in Settings. See [PRIVACY.md](PRIVACY.md). |

### Known gaps

These are the things that are missing or reduced compared with OBS Studio and with ELKK Tweaks. They are listed here so nobody is surprised.

- **Browser source is not included.** It needs the 400 MB Chromium Embedded Framework runtime, which would make the installer many times larger.
- **Excluding apps from game sound while clipping** (ELKK Tweaks `audio_exclude`) is not possible with libobs. Use an *Application Audio Capture* source for the game instead.
- **Virtual camera** needs a one-time registration with administrator rights (Tools, Install virtual camera). Its name is "OBS Virtual Camera" because that is the name the bundled driver module registers.
- The ELKK Tweaks multi-clip video editor is a single-clip editor in Elkk Studio (timeline cuts, speed, colour, titles, fades, aspect ratio, render).
- The replay buffer is held in RAM (up to about 150 MB for 30 seconds at the default quality), not in disk segments as in ELKK Tweaks.
- VLC video source, NDI, Decklink, AJA, websockets and scripting are not bundled.

## Code signing policy

Releases are **not signed yet**. An application to the SignPath Foundation's free program for open-source projects is being prepared. Once it is accepted: free code signing provided by [SignPath.io](https://about.signpath.io), certificate by [SignPath Foundation](https://signpath.org).

- Committers, reviewers and approvers: [VariantFrixzy](https://github.com/VariantFrixzy)
- Privacy policy: [PRIVACY.md](PRIVACY.md)
- Signed files are built from this repository by [GitHub Actions](.github/workflows/build.yml), and each signing request is approved by hand.

## Run it

Portable zip: extract `Elkk-Studio-<version>-portable.zip` and run `Elkk.exe`.
Installer: run `Elkk-Studio-Setup.exe` (per-user by default, no administrator rights needed).

From source (Windows, Python 3.11 or newer, an NVIDIA/AMD/Intel GPU for hardware encoding):

```powershell
git clone https://github.com/VariantFrixzy/elkk-app.git
cd elkk-app
py -m venv .venv
.venv\Scripts\python -m pip install PySide6-Essentials PySide6-Addons pyinstaller pytest
.venv\Scripts\python tools\make_runtime.py "C:\Program Files\obs-studio"   # copies libobs + plugins out of an OBS Studio install
.venv\Scripts\python tools\make_runtime.py --dev                         # dev only: helper exes next to python.exe (undo with --undev)
.venv\Scripts\python -m elkapp.main
```

`make_runtime.py` needs an installed OBS Studio 33.x (it copies `obs.dll`, its dependencies and a chosen set of plugins into `runtime\`, about 60 MB). It leaves out the browser, VLC and the Qt-based front-end.

## Build the installer

```powershell
.venv\Scripts\python tools\make_icon.py
powershell -File tools\build.ps1 -Version 1.2.7
```

This runs PyInstaller (onedir), copies `runtime\` and libobs' helper programs next to `Elkk.exe`, makes the portable zip and then runs Inno Setup 6 on `installer\elkk.iss` to produce `dist\Elkk-Studio-Setup.exe`.

### Microsoft Store (MSIX)

The onedir folder `dist\Elkk` can be packaged as MSIX with the Windows SDK `MakeAppx.exe` and signed with the publisher certificate that Partner Center issues. A package needs an `AppxManifest.xml` with the `runFullTrust` capability (Elkk Studio needs full trust for capture and hotkeys). Store submission itself needs a Microsoft developer account, so it is not done here.

## Tests

```powershell
.venv\Scripts\python -m pytest -q tests                # unit tests for the helpers
.venv\Scripts\python tools\smoke.py out                # headless: display capture, NVENC recording, replay buffer, stream output
.venv\Scripts\python tools\uitest.py out               # end-to-end through the real window
.venv\Scripts\python tools\dialogtest.py out           # opens every dialog and panel
.venv\Scripts\python tools\checksigs.py                # every libobs function the code uses exists in obs.dll
```

## Why Python and Qt

OBS Studio's own front-end is C++ and Qt. Elkk Studio uses Qt as well (through PySide6) and, like OBS, renders the preview with a native window that libobs draws into. All heavy work (capture, scaling, encoding, muxing) happens inside libobs on its own threads; Python only handles the user interface and about ten timer ticks a second, so the cost of using Python is small (see the measurements in `BUILD_REPORT.md`). The ELKK Tweaks clipper was already written in Python, which made it possible to port it one-to-one.

## License and source

Elkk Studio is free software, licensed under the **GNU General Public License, version 2 or (at your option) any later version**; see `LICENSE`. It uses libobs from OBS Studio (GPL-2.0-or-later). The source code of the bundled libobs is OBS Studio 33.0.3: <https://github.com/obsproject/obs-studio> (tag `33.0.3`). The source of Elkk Studio is <https://github.com/VariantFrixzy/elkk-app>; every release also has a source zip. See `THIRD_PARTY.md` for the other components and their licenses.

OBS and OBS Studio are the work of the OBS Project and its contributors. Please consider supporting them: <https://obsproject.com/contribute>.
