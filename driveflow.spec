# PyInstaller spec for DriveFlow (single-file exe, windowed). Build: pyinstaller driveflow.spec --noconfirm
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

root = Path(SPECPATH)
datas = [
    (str(root / "assets" / "driveflow.ico"), "assets"),
    (str(root / "assets" / "driveflow.png"), "assets"),
    (str(root / "assets" / "icons"), "assets/icons"),  # Fluent icons + their MIT licence, offline
    (str(root / "THIRD_PARTY_NOTICES.md"), "assets"),
]
rclone = root / "assets" / "rclone" / "rclone.exe"
if rclone.exists():
    datas.append((str(rclone), "assets/rclone"))

hidden = (
    collect_submodules("google.auth")
    + collect_submodules("google.oauth2")
    + collect_submodules("google_auth_oauthlib")
    + collect_submodules("requests_oauthlib")
)

a = Analysis(
    ["main.py"],
    pathex=[str(root)],
    datas=datas,
    hiddenimports=hidden,
    excludes=["tkinter", "pytest", "mypy", "ruff", "PySide6.QtWebEngineCore", "PySide6.QtQuick",
              "PySide6.Qt3DCore", "PySide6.QtMultimedia"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [], name="EasyDrive", console=False,
    runtime_tmpdir=".",  # unpack beside where it is launched (exe folder), never into C:\\Temp
    strip=False, upx=False,
    icon=str(root / "assets" / "driveflow.ico"), disable_windowed_traceback=False,
)
