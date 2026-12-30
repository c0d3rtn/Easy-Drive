"""Generate assets/driveflow.ico (multi-size) from the in-app logo. Run once; the .ico is committed."""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter  # noqa: E402

from app.themes.light import LIGHT  # noqa: E402
from app.ui.icons import icon_pixmap  # noqa: E402
from app.ui.widgets.painting import accent_gradient  # noqa: E402


def render(size: int) -> QImage:
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    body = QRectF(size * 0.06, size * 0.06, size * 0.88, size * 0.88)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(accent_gradient(body, LIGHT))
    p.drawRoundedRect(body, size * 0.24, size * 0.24)
    glyph = int(size * 0.52)
    pm = icon_pixmap("cloud", glyph, LIGHT.on_accent, 1.0, filled=True)
    p.drawPixmap(int((size - glyph) / 2), int((size - glyph) / 2), pm)
    arrow = int(size * 0.26)  # EasyDrive mark: files moving up into the cloud
    up = icon_pixmap("upload", arrow, LIGHT.accent_primary, 1.0, filled=True)
    p.drawPixmap(int((size - arrow) / 2), int(size * 0.43), up)
    p.end()
    return img


def main() -> None:
    _app = QGuiApplication([])
    out = ROOT / "assets"
    out.mkdir(exist_ok=True)
    big = render(256)
    big.save(str(out / "driveflow.png"))
    # Qt's ICO writer stores the single image; PNG-in-ICO at 256 px scales fine on Windows.
    if not big.save(str(out / "driveflow.ico"), "ICO"):
        raise SystemExit("Could not write .ico (Qt ICO plugin unavailable)")
    print("wrote", out / "driveflow.ico", QColor(LIGHT.accent_primary).name())


if __name__ == "__main__":
    main()
