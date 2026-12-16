# Third-party components

| Component | Version | License | Where |
| --- | --- | --- | --- |
| libobs and the OBS plugins listed below | OBS Studio 33.0.3 | GPL-2.0-or-later | `runtime\` (source: https://github.com/obsproject/obs-studio, tag 33.0.3) |
| FFmpeg libraries (avcodec, avformat, ...) used by libobs | as shipped with OBS Studio 33.0.3 | LGPL-2.1-or-later / GPL (see OBS) | `runtime\bin` |
| x264 | as shipped with OBS Studio 33.0.3 | GPL-2.0-or-later | `runtime\bin` |
| FreeType, libcurl, mbedTLS, jansson, zlib, SRT, librist, Opus, speexdsp, RNNoise and others | as shipped with OBS Studio 33.0.3 | permissive / LGPL, see the OBS Studio repository | `runtime\bin` |
| Qt for Python (PySide6) and Qt 6 | 6.x | LGPL-3.0 | `_internal\PySide6` |
| Python | 3.x | PSF License | `_internal` |
| Poppins font | 4.x | SIL Open Font License 1.1 | `fonts\` (licence text: `fonts\OFL.txt`) |
| PyInstaller bootloader | 6.x | GPL-2.0 with the bootloader exception | `Elkk.exe` |
| FFmpeg (optional download, LGPL build by BtbN) | latest | LGPL-2.1-or-later | downloaded on request to `%APPDATA%\Elkk App\ffmpeg` |

OBS plugins bundled: win-capture, win-wasapi, win-dshow, obs-ffmpeg, obs-nvenc, obs-x264, obs-outputs, rtmp-services, obs-filters, obs-transitions, text-freetype2, image-source, obs-text, obs-qsv11, obs-webrtc.

Elkk Studio itself is GPL-2.0-or-later (`LICENSE`). Because it links libobs, you have the right to the corresponding source of the whole combined work: it is the Elkk Studio repository (https://github.com/VariantFrixzy/elkk-app) plus the OBS Studio source at the tag above. If you cannot reach those, ask for a copy at the contact address of the project page where you downloaded Elkk Studio.
