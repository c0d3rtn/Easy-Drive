"""Render every page in light and dark mode to PNGs (offscreen) for visual review.

Usage:  python scripts/screenshots.py [output_dir]
Uses a throw-away data directory and seeded demo rows; it never touches real user data.
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["DRIVEFLOW_DATA_DIR"] = tempfile.mkdtemp(prefix="df_shots_")

from PySide6.QtCore import QCoreApplication  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.database.models import NewItem  # noqa: E402
from app.themes.theme_manager import ThemeManager  # noqa: E402
from app.ui.pages import accounts as accounts_mod  # noqa: E402
from app.utils.security import protect  # noqa: E402


def pump(ms: int = 400) -> None:
    end = time.time() + ms / 1000
    while time.time() < end:
        QCoreApplication.processEvents()
        time.sleep(0.01)


def seed(ctx) -> None:  # type: ignore[no-untyped-def]
    a = ctx.repo.add_account("alex.morgan@gmail.com", "Alex Morgan", protect(b"{}"))
    ctx.repo.add_account("studio.archive@gmail.com", "Studio Archive", protect(b"{}"))
    files = [NewItem(f"Wedding 2024/IMG_{i:04d}.jpg", f"IMG_{i:04d}.jpg", size=4_200_000) for i in range(6)]
    folders = [NewItem("Wedding 2024", "Wedding 2024", is_folder=True)]
    j1 = ctx.repo.create_job(
        kind="drive_copy",
        title="Wedding 2024",
        items=folders + files,
        account_id=a.id,
        source="https://drive.google.com/drive/folders/1AbC…",
        dest_label="alex.morgan@gmail.com · My Drive / Photos",
        mode="auto",
    )
    ctx.repo.update_job(
        j1, status="running", done_bytes=14_700_000, method="Server-side copy", started_at=time.time()
    )
    j2 = ctx.repo.create_job(
        kind="local_to_drive",
        title="Project Files +2 more",
        items=folders + files[:3],
        account_id=a.id,
        source="Computer",
        dest_label="alex.morgan@gmail.com · My Drive",
    )
    ctx.repo.update_job(j2, status="paused", done_bytes=3_000_000, method="Local upload")
    j3 = ctx.repo.create_job(
        kind="drive_copy",
        title="Design Assets.zip",
        items=files[:1],
        account_id=a.id,
        dest_label="studio.archive@gmail.com · My Drive",
    )
    ctx.repo.update_job(
        j3,
        status="completed",
        done_bytes=4_200_000,
        done_files=1,
        finished_at=time.time(),
        method="Server-side copy",
        active_seconds=12,
    )
    j4 = ctx.repo.create_job(
        kind="drive_to_local",
        title="Podcast Episodes",
        items=files[:2],
        account_id=a.id,
        local_dir=r"D:\Media\Podcasts",
    )
    ctx.repo.update_job(
        j4,
        status="failed",
        error="2 file(s) failed. Open details, then retry.",
        failed_files=2,
        finished_at=time.time() - 3600,
        method="Local download",
    )
    ctx.repo.update_job(
        ctx.repo.create_job(kind="drive_copy", title="Queued thing", items=files[:2], account_id=a.id),
        status="queued",
    )


def main() -> None:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "build" / "screenshots"
    out.mkdir(parents=True, exist_ok=True)
    import main as app_main  # noqa: E402

    app = QApplication([])
    app.setStyle("Fusion")
    accounts_mod.AccountCard.load_storage = lambda self: (  # type: ignore[method-assign]
        self.storage_bar.set_value(0.42),
        self.storage_label.setText("6.3 GB of 15 GB used"),
    )
    ctx = app_main.build_context()
    seed(ctx)
    from app.core.transfer_engine import JobSnapshot
    from app.ui.windows.main_window import MainWindow

    window = MainWindow(ctx)
    window.resize(1200, 780)
    window.show()
    ctx.jobs.live[1] = JobSnapshot(1, 14_700_000, 25_200_000, 8_400_000, 3, 6, 0, "IMG_0003.jpg")
    for mode in ("light", "dark"):
        ThemeManager.instance().set_mode(mode)
        pump(450)
        for key in [k for k in window.pages if k != "queue"]:
            window.navigate(key, animate=False)
            pump(300)
            window.grab().save(str(out / f"{mode}_{key}.png"))
        window.navigate("settings", animate=False)
        pump(100)
        window.pages["settings"].findChildren(object)  # keep references alive
    print("saved to", out)
    ctx.jobs.shutdown(500)


if __name__ == "__main__":
    main()
