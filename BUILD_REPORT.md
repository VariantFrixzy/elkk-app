# Elkk App 1.0.0 build report

Built and tested on the development PC (Windows 11, Ryzen 7 5700X3D, RTX 5060 Ti, 1920x1080 display).

## What was produced

| Item | Where |
| --- | --- |
| Installer (55.4 MB) | `C:\Users\USER\Desktop\ElkApp\dist\Elkk-App-Setup.exe` |
| Portable zip (78.7 MB) | `C:\Users\USER\Desktop\ElkApp\dist\Elkk-App-1.0.0-portable.zip` |
| Source zip (GPL source offer) | `C:\Users\USER\Desktop\ElkApp\dist\Elkk-App-1.0.0-source.zip` |
| Live download | https://elkktweaks.com/download/elkk-app (portable: `/download/elkk-app/portable`, source: `/downloads/elkk-app/Elkk-App-1.0.0-source.zip`) |
| Website section | https://elkktweaks.com/#elkk-app |
| Installer SHA-256 | `58bd6bc1f6db7383f6e5384ba6b442bdf415119b06b79efd1b5a8de68970142a` (58,108,169 bytes) |

Run from source: `.venv\Scripts\python -m elkapp.main` in `C:\Users\USER\Desktop\ElkApp`.

## Stack and why

Python 3.15 + PySide6 (Qt) for the user interface, libobs 33.0.3 (the OBS Studio engine) driven through ctypes for capture, encoding and output. There is no C++ compiler on the build PC and no administrator rights, and the ELKK Tweaks clipper was already Python. OBS Studio itself is Qt plus a native preview window, which is exactly how Elkk App is built. Heavy work stays inside libobs threads.

## Tests that were run (all passed on the final code unless noted)

- `tests/` unit tests: 10 passed (bitrate, unique paths, executable-name cleaning, scaled sizes, hotkey parsing, DPAPI round trip, stream key stored encrypted, filename patterns, editor filter graph).
- `tools/smoke.py` (headless libobs): display capture, 15 s NVENC recording (1920x1080, H.264 + AAC, 0 dropped frames), replay buffer save (valid 8 s MP4), stream output builds.
- `tools/uitest.py` (the real main window, 15 checks): scene exists, display capture has a size, colour source added, sources tree filled, mouse drag moves the item in the preview, Studio Mode on, transition takes the other scene, instant replay starts, a clip is saved (2.7 MB MP4), replay stops, 10 s recording (1.8 MB MKV), stream output builds (the connection to a closed local port fails cleanly), CPU meter reads a value.
- `tools/dialogtest.py`: opens Settings, Add Source for every source type, Properties for every source type, Filters, Transform, Advanced Audio, the hotbar, a toast, the clip editor, the menus and timers: 40 checks, 0 Python exceptions.
- `tools/exporttest.py`: trim/convert to MP4, TikTok 9:16, WebM, GIF, MP3, and a clip-editor render (cuts, speed, 9:16, title): all passed.
- `tools/checksigs.py`: every libobs function the code calls exists in the bundled `obs.dll`.
- Installer: silent install to a temp folder, `Elkk.exe --selftest` from the installed copy (NVENC recording + replay save) passed, the window launched, silent uninstall removed it.
- Packaged `dist\Elkk\Elkk.exe --selftest` passed with the final build; three launch-and-quit runs exited with code 0.

Bugs found and fixed while testing: missing libobs binding `obs_source_properties` (every Properties dialog failed), capture method (Automatic used DXGI duplication, which fails on this PC; it now uses Windows Graphics Capture), CPU/memory counters, dock layout, re-exporting an already trimmed MP4, and a rare access violation when the process exits while a capture thread is still alive (the app now ends the process directly after saving everything).

## Performance (measured with `tools/perf.py`, 1080p60, NVENC instant replay of 30 s running)

| State | CPU (share of all 16 logical cores, whole process) | Memory (working set) |
| --- | --- | --- |
| Window open, preview on | 0.44 % | 326 MB |
| Minimised (preview paused) | 0.57 % | 330 MB |
| Hidden in the tray | 0.58 % | 333 MB |

Render time per frame 0.11 ms, 3 late frames out of 3507. Memory includes the 30-second replay buffer held in RAM. What was done for speed: hardware encoder with a light preset for the replay buffer, no Python in any video or audio path, preview display paused when the window is minimised or hidden, one statistics tick per second, a 100 ms event tick, optional below-normal process priority. I did not profile start-up time or run long soak tests (hours) and did not compare against OBS Studio side by side.

## Feature checklist

Done = built and exercised in the tests above. Built = built and opens without errors, but I did not run it against real hardware or a real service. Partial / Not done are explained.

| Feature | Status |
| --- | --- |
| Scenes, scene collections, scene reordering, duplicate, rename | Done |
| Display capture | Done |
| Window capture, game capture, video capture device, application audio capture | Built (not run against a real window/game/camera) |
| Audio input/output capture, mixer, meters, mute, volume | Done (meters and device capture initialise) |
| Image, slideshow, media, text, colour sources, nested scenes, groups | Built; colour source Done |
| Browser source | Not done (needs the 400 MB CEF runtime) |
| Preview: drag, resize, rotate, crop, snap, safe areas, transform dialog | Done (drag tested; others built) |
| Studio Mode and transitions (cut, fade, swipe, slide, stinger, ...) | Done (Fade tested; the rest Built) |
| Filters (colour correction, chroma/colour key, crop/pad, scroll, sharpen, LUT, noise suppression, gain, compressor, noise gate, limiter) | Built (filter dialog opens and lists them; effect on picture not checked) |
| Audio monitoring, advanced audio, sync offset, balance | Built |
| Recording MKV/MP4/MOV, NVENC | Done |
| Replay buffer | Done |
| Streaming (Twitch, YouTube, Kick, TikTok, custom RTMP, SRT) | Partial: the output builds and fails cleanly on a closed port; never connected to a real service (no stream key) |
| Virtual camera | Built, needs a one-time administrator step (Tools menu); not run |
| Profiles, simple/advanced settings, hotkeys, encrypted stream key | Done (key encryption tested; hotkeys register; pressing them globally was not tested) |
| Stats dock and status bar | Done |
| Dark theme, tray icon, single instance, start with Windows (installer option) | Done / Built (autostart not tested) |
| Clipper: instant replay, one-key save, auto game detection, record, screenshot, mic mute, hotbar overlay, toasts, library, export (MP4/TikTok/WebM/GIF/MP3), editor | Done (instant replay save, export and editor render tested; game detection, hotbar and screenshot built) |
| Clipper: exclude apps from game sound (`audio_exclude`) | Not done: libobs cannot do it; use an Application Audio Capture source |
| Clipper: multi-clip Video Editor page of ELKK Tweaks | Partial: single-clip editor with cuts, speed, colour, titles, fades, aspect, render |
| Clipper: replay held on disk | Partial: held in RAM |
| Installer, portable zip | Done |
| Microsoft Store (MSIX) | Not done; notes are in the README |
| Code signing | Not done: Windows SmartScreen will warn on first run |

## Not published / needs you

- **GitHub repository: not created.** The GitHub CLI (`gh`) is not installed on this PC and nothing is logged in to GitHub. To publish: install `gh`, run `gh auth login`, then in `C:\Users\USER\Desktop\ElkApp` run `gh repo create elkk-app --public --source . --push`, and attach the files in `dist` to a release. The local git history (4 commits, author "Elkk App <elkk-app@users.noreply.github.com>") is ready. Until then the source is offered as a zip on the website, which satisfies the GPL source offer.
- The installer is hosted on the ELKK Tweaks Cloudflare site, stored in 20 MiB parts (the Pages limit is 25 MiB per file) and joined by the site's worker on download. The ELKK Tweaks installers and app were not touched. `_worker.js` and `index.html` of the website were changed (new routes `/download/elkk-app` and `/download/elkk-app/portable`, new section on the home page); the existing routes were re-checked after the deploy (`/download` still returns 200).
- Game Capture: libobs expects its hook DLLs in `%ProgramData%\obs-studio-hook`. Elkk App copies them there if it can. On this PC that folder was created by an administrator (OBS Studio's installer) and is read-only for normal users, so the older hook files already there are used; on a PC without OBS the folder is created normally. Display and window capture use Windows Graphics Capture and do not need the hooks.
- The helper programs libobs needs (`obs-ffmpeg-mux.exe`, `obs-nvenc-test.exe`, ...) were copied next to `python.exe` for development. They are removed again at the end of this run (`tools/make_runtime.py --undev`). The packaged app has its own copies next to `Elkk.exe`.

## Licence

Elkk App is GPL-2.0-or-later. It credits OBS Studio in the About dialog, README and `THIRD_PARTY.md`, and offers the OBS Studio 33.0.3 source link. It is not affiliated with the OBS Project.
