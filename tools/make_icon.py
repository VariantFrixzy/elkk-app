"""Renders the app icon (the same one the window and tray use) to assets/elkk.ico and assets/elkk.png."""
import struct
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from PySide6.QtCore import QBuffer, QIODevice  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from elkapp.ui.mainwindow import app_icon  # noqa: E402

app = QApplication(sys.argv)
out = root / "assets"
out.mkdir(exist_ok=True)
icon = app_icon()
sizes = [16, 24, 32, 48, 64, 128, 256]
png = {}
for s in sizes:
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    icon.pixmap(s, s).save(buf, "PNG")
    png[s] = bytes(buf.data())
icon.pixmap(256, 256).save(str(out / "elkk.png"), "PNG")
# PNG-compressed ICO (Vista+)
head = struct.pack("<HHH", 0, 1, len(sizes))
offset = 6 + 16 * len(sizes)
entries, blobs = b"", b""
for s in sizes:
    d = png[s]
    entries += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(d), offset)
    blobs += d
    offset += len(d)
(out / "elkk.ico").write_bytes(head + entries + blobs)
print("wrote", out / "elkk.ico")
