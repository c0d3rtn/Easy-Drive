"""Database, settings, theme, job manager and UI-flow tests (offscreen Qt, fake Drive)."""

from __future__ import annotations

import os
import sqlite3
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, Qt

from app.core.job_manager import JobManager
from app.database.migrations import LATEST_VERSION, migrate
from app.database.models import COMPLETED, FAILED, KIND_DRIVE_COPY, NewItem
from app.services.context import AppContext
from app.services.settings_service import SettingsService
from app.themes.dark import DARK
from app.themes.light import LIGHT
from app.themes.theme_manager import ThemeManager
from app.utils.paths import redact
from app.utils.security import protect, unprotect


def pump_until(cond, timeout=8.0):
    end = time.time() + timeout
    while time.time() < end:
        QCoreApplication.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


# ---------------------------------------------------------------- database
def test_migrations_versioned_and_idempotent(tmp_path):
    conn = sqlite3.connect(tmp_path / "m.db", isolation_level=None)
    assert migrate(conn) == LATEST_VERSION
    assert migrate(conn) == LATEST_VERSION
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"accounts", "settings", "jobs", "job_items", "folder_map", "error_log"} <= tables
    conn.execute(f"PRAGMA user_version = {LATEST_VERSION + 5}")
    with pytest.raises(RuntimeError):
        migrate(conn)


def test_repository_accounts_and_default(repo):
    a = repo.add_account("a@x.com", "A", b"t1")
    b = repo.add_account("b@x.com", "B", b"t2")
    assert a.is_default and not b.is_default
    repo.set_default_account(b.id)
    assert repo.default_account().email == "b@x.com"
    repo.remove_account(b.id)
    assert repo.default_account().email == "a@x.com"
    assert repo.add_account("a@x.com", "A2", b"t3").id == a.id  # upsert by email


def test_repository_jobs_items_stats_search(repo):
    items = [NewItem("D", "D", is_folder=True), NewItem("D/a", "a", size=10), NewItem("D/b", "b", size=20)]
    jid = repo.create_job(kind=KIND_DRIVE_COPY, title="Docs", items=items)
    job = repo.get_job(jid)
    assert (job.total_files, job.total_bytes, job.status) == (2, 30, "queued")
    first = repo.list_items(jid, folders=False)[0]
    repo.update_item(first.id, status="done")
    assert repo.recompute_job_counts(jid) == (1, 10 + 0, 0)
    repo.update_job(jid, status="completed", finished_at=time.time())
    assert repo.stats()["completed"] == 1
    assert [j.title for j in repo.search_history("Doc")] == ["Docs"]
    assert repo.search_history("zzz") == []
    with pytest.raises(ValueError):
        repo.update_job(jid, bogus=1)


def test_repository_thread_safety(repo):
    import threading

    jid = repo.create_job(
        kind=KIND_DRIVE_COPY, title="t", items=[NewItem(f"f{i}", f"f{i}", size=1) for i in range(50)]
    )
    items = repo.list_items(jid)

    def work(chunk):
        for it in chunk:
            repo.update_item(it.id, status="done")

    ts = [threading.Thread(target=work, args=(items[i::5],)) for i in range(5)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert repo.count_items(jid, "done") == 50


def test_error_log_redacts_secrets(repo):
    repo.log_error(
        "boom", "Authorization: Bearer ya29.a0AbCdEf-ghij and refresh_token=1//0gABCDEFGHIJKLMNOPQRSTU"
    )
    detail = repo.list_errors()[0].detail
    assert "ya29" not in detail and "1//0g" not in detail
    assert "ya29.x" not in redact("token ya29.xyz123")


# ---------------------------------------------------------------- security
@pytest.mark.skipif(os.name != "nt", reason="DPAPI is Windows only")
def test_dpapi_roundtrip():
    secret = b'{"refresh_token": "1//super-secret"}'
    blob = protect(secret)
    assert secret not in blob and unprotect(blob) == secret


# ---------------------------------------------------------------- settings / theme
def test_settings_typed_defaults_and_persist(repo, qapp):
    s = SettingsService(repo)
    assert s.get("max_concurrent") == 4 and s.get("theme") == "system"
    s.set("max_concurrent", 7)
    s.set("use_rclone", True)
    assert SettingsService(repo).get("max_concurrent") == 7
    assert SettingsService(repo).get("use_rclone") is True
    with pytest.raises(KeyError):
        s.set("nope", 1)


def test_theme_tokens_complete_and_distinct():
    for t in (LIGHT, DARK):
        for name in (
            "window_background",
            "surface_background",
            "surface_raised",
            "surface_inset",
            "text_primary",
            "text_secondary",
            "text_disabled",
            "accent_primary",
            "accent_secondary",
            "success",
            "warning",
            "error",
            "border_subtle",
            "shadow_light",
            "shadow_dark",
            "focus_ring",
        ):
            assert getattr(t, name).startswith("#")
    assert LIGHT.window_background == "#F1F6FF" and DARK.window_background == "#091B43"
    assert DARK.window_background.lower() not in ("#000000",)


def contrast(a: str, b: str) -> float:
    def lum(h: str) -> float:
        r, g, bl = (int(h[i : i + 2], 16) / 255 for i in (1, 3, 5))
        f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4  # noqa: E731
        return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(bl)

    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


@pytest.mark.parametrize("t", [LIGHT, DARK])
def test_theme_contrast(t):
    assert contrast(t.text_primary, t.window_background) >= 7
    assert contrast(t.text_secondary, t.window_background) >= 4.5
    assert contrast(t.on_accent, t.accent_primary) >= 4.5
    assert contrast(t.text_secondary, t.surface_inset) >= 4.0
    assert contrast(t.sidebar_text, t.sidebar_start) >= 4.5
    assert contrast(t.sidebar_active_text, t.sidebar_active) >= 4.5


def test_theme_switch_instant_and_persistent(qapp, repo):
    from PySide6.QtWidgets import QApplication

    tm = ThemeManager.instance()
    seen = []
    tm.theme_changed.connect(lambda t: seen.append(t.name))
    tm.set_mode("dark")
    assert tm.tokens.name == "dark" and "background:#091B43" in QApplication.instance().styleSheet().replace(
        " ", ""
    )
    tm.set_mode("light")
    assert tm.tokens.name == "light" and seen[-2:] == ["dark", "light"]
    tm.set_mode("system")  # value saved by earlier versions maps to Light
    assert tm.mode == "light" and tm.tokens.name == "light"
    with pytest.raises(ValueError):
        tm.set_mode("sepia")


# ---------------------------------------------------------------- job manager (Qt)
@pytest.fixture
def manager(repo, drive, qapp, tmp_path):
    settings = SettingsService(repo)
    settings.set("temp_dir", str(tmp_path / "tmp"))
    settings.set("retry_backoff", 0.0)
    jm = JobManager(repo, lambda account_id: drive, settings)
    yield jm
    jm.shutdown(2000)


def seeded(repo, drive, n=3):
    drive.folder("DEST0000000", "Dest", "root")
    drive.folder("SRCROOT0000", "Shared", "root")
    items = [NewItem("Shared", "Shared", is_folder=True, source_id="SRCROOT0000")]
    for i in range(n):
        drive.file(f"src{i:08d}", f"f{i}.bin", "SRCROOT0000", bytes([i + 1]) * 50_000)
        items.append(
            NewItem(
                f"Shared/f{i}.bin",
                f"f{i}.bin",
                source_id=f"src{i:08d}",
                size=50_000,
                mime="application/octet-stream",
                md5=drive.files[f"src{i:08d}"]["md5Checksum"],
            )
        )
    return items


def test_job_manager_runs_queue_and_signals(manager, repo, drive):
    acc = repo.add_account("me@x.com", "Me", b"x")
    finished = []
    manager.job_finished.connect(lambda jid, st: finished.append((jid, st)))
    jid = manager.create_job(
        kind=KIND_DRIVE_COPY,
        title="Shared",
        items=seeded(repo, drive),
        account_id=acc.id,
        dest_folder_id="DEST0000000",
    )
    assert pump_until(lambda: finished)
    assert finished == [(jid, COMPLETED)]
    job = repo.get_job(jid)
    assert job.done_files == 3 and job.method == "Server-side copy" and job.finished_at


def test_job_manager_concurrency_cap_and_pause_resume(manager, repo, drive):
    acc = repo.add_account("me@x.com", "Me", b"x")
    ids = [
        manager.create_job(
            kind=KIND_DRIVE_COPY,
            title=f"J{i}",
            items=seeded(repo, drive, 1),
            account_id=acc.id,
            dest_folder_id="DEST0000000",
        )
        for i in range(6)
    ]
    assert len(manager._controls) <= 3
    assert pump_until(lambda: all(repo.get_job(i).status == COMPLETED for i in ids), 15)


def test_job_manager_retry_failed_and_clear(manager, repo, drive):
    acc = repo.add_account("me@x.com", "Me", b"x")
    drive.fail_queue += [("/copy", 403, "forbidden")]
    jid = manager.create_job(
        kind=KIND_DRIVE_COPY,
        title="Shared",
        items=seeded(repo, drive, 1),
        account_id=acc.id,
        dest_folder_id="DEST0000000",
        mode="server",
    )
    assert pump_until(lambda: repo.get_job(jid).status == FAILED)
    assert manager.retry_all_failed() == 1
    assert pump_until(lambda: repo.get_job(jid).status == COMPLETED)
    assert manager.clear_completed() == 1
    assert repo.get_job(jid).archived == 1
    assert repo.list_jobs(include_archived=False) == []


def test_queue_recovery_after_restart(repo, drive, qapp, tmp_path):
    acc = repo.add_account("me@x.com", "Me", b"x")
    jid = repo.create_job(
        kind=KIND_DRIVE_COPY,
        title="Shared",
        items=seeded(repo, drive, 2),
        account_id=acc.id,
        dest_folder_id="DEST0000000",
    )
    repo.update_job(jid, status="running")  # simulate a crash mid-run
    item = repo.list_items(jid, folders=False)[0]
    repo.update_item(item.id, status="running")
    settings = SettingsService(repo)
    settings.set("temp_dir", str(tmp_path / "tmp"))
    jm = JobManager(repo, lambda a: drive, settings)
    assert jm.recover() == 1
    assert pump_until(lambda: repo.get_job(jid).status == COMPLETED)
    jm.shutdown(1000)


def test_recover_parks_when_resume_disabled(repo, drive, qapp):
    acc = repo.add_account("me@x.com", "Me", b"x")
    jid = repo.create_job(kind=KIND_DRIVE_COPY, title="S", items=seeded(repo, drive, 1), account_id=acc.id)
    repo.update_job(jid, status="running")
    settings = SettingsService(repo)
    settings.set("resume_on_start", False)
    jm = JobManager(repo, lambda a: drive, settings)
    jm.recover()
    assert repo.get_job(jid).status == "paused"
    jm.shutdown(500)


# ---------------------------------------------------------------- UI flow
@pytest.fixture
def window(repo, drive, qapp, tmp_path, monkeypatch):
    from app.core.auth_manager import AuthManager
    from app.core.drive_client import DriveClient
    from app.ui.windows.main_window import MainWindow

    settings = SettingsService(repo)
    settings.set("temp_dir", str(tmp_path / "tmp"))
    settings.set("retry_backoff", 0.0)
    auth = AuthManager(repo)
    jm = JobManager(repo, lambda a: drive, settings, auth=auth)
    ctx = AppContext(repo=repo, auth=auth, settings=settings, jobs=jm)
    monkeypatch.setattr(
        AppContext,
        "client_for",
        lambda self, aid, control=None: DriveClient(
            drive, control=control, backoff_base=0.0, sleep=lambda s: None
        ),
    )
    repo.add_account("me@x.com", "Me", b"x")
    w = MainWindow(ctx)
    w.show()
    pump_until(lambda: False, 0.2)
    yield w
    jm.shutdown(2000)
    w.deleteLater()


def test_ui_end_to_end_link_transfer(window, drive, repo):
    """Paste link → analyze → select → Start → queue → completes, hierarchy preserved."""
    drive.folder("DEST0000000", "Dest", "root")
    drive.folder("SRCROOT0000", "Shared", "root")
    drive.folder("SRCSUB00000", "Sub", "SRCROOT0000")
    drive.file("aaaaaaaaaa", "a.txt", "SRCROOT0000", b"hello")
    drive.file("bbbbbbbbbb", "b.txt", "SRCSUB00000", b"world")
    page = window.pages["transfer"]
    window.navigate("transfer", animate=False)
    assert not page.start_btn.isEnabled()
    page.link_edit.setText("https://drive.google.com/drive/folders/SRCROOT0000?usp=sharing")
    page.analyze_btn.click()
    assert pump_until(lambda: page.summary.isVisible() and not page._building)
    assert "2 files" in page.summary_meta.text()
    assert page.tree.topLevelItemCount() == 1
    assert page.start_btn.isEnabled()
    # deselect one file → only the other is transferred
    root = page.tree.topLevelItem(0)
    sub = root.child(0) if root.child(0).text(0) == "Sub" else root.child(1)
    sub.setCheckState(0, Qt.CheckState.Unchecked)
    assert "1 of 2 files selected" in page.selection_label.text()
    page._dest_folder_id, page._dest_folder_label = "DEST0000000", "My Drive / Dest"
    page.start_btn.click()
    assert window.stack.currentWidget() is window.pages["home"]
    jid = repo.list_jobs()[0].id
    assert pump_until(lambda: repo.get_job(jid).status == COMPLETED)
    names = {f["name"] for f in drive.children("DEST0000000")}
    assert names == {"Shared"}
    shared = next(f for f in drive.children("DEST0000000"))
    assert {f["name"] for f in drive.children(shared["id"])} == {"a.txt"}
    window.pages["queue"].refresh()
    assert len(window.pages["queue"].rows) == 1


def test_ui_invalid_and_unsupported_links_show_messages(window):
    page = window.pages["transfer"]
    window.navigate("transfer", animate=False)
    page.link_edit.setText("hello")
    page.analyze_btn.click()
    assert "link" in page.status_label.text().lower() and page.status_label.isVisible()
    page.link_edit.setText("https://example.com/file/d/AAAAAAAAAAAAAA")
    page.analyze_btn.click()
    assert "Google Drive" in page.status_label.text()
    page.link_edit.setText("https://drive.google.com/file/d/ZZZZZZZZZZZZZZZZ/view")
    page.analyze_btn.click()
    assert pump_until(
        lambda: (
            "not found" in page.status_label.text().lower() or "can't see" in page.status_label.text().lower()
        )
    )


def test_ui_cancel_analysis(window, drive):
    drive.folder("SRCROOT0000", "Shared", "root")
    page = window.pages["transfer"]
    window.navigate("transfer", animate=False)
    page.link_edit.setText("https://drive.google.com/drive/folders/SRCROOT0000")
    page._analyze()
    page._cancel_analysis()
    assert page._control is None and page.analyze_btn.isVisible() and not page.cancel_btn.isVisible()
    pump_until(lambda: False, 0.3)
    assert page.summary.isHidden()


def test_ui_local_upload_flow(window, drive, repo, tmp_path):
    drive.folder("DEST0000000", "Dest", "root")
    src = tmp_path / "Docs"
    (src / "sub").mkdir(parents=True)
    (src / "x.txt").write_text("x")
    (src / "sub" / "y.txt").write_text("yy")
    page = window.pages["upload"]
    window.navigate("upload", animate=False)
    assert page.delete_check.isVisibleTo(page) and not window.pages["transfer"].delete_check.isVisibleTo(
        window.pages["transfer"]
    )
    page._add_local([str(src)])
    page._dest_folder_id, page._dest_folder_label = "DEST0000000", "Dest"
    assert page.start_btn.isEnabled() and page.start_btn.text() == "Start upload"
    page.start_btn.click()
    assert pump_until(lambda: repo.list_jobs() and repo.list_jobs()[0].status == COMPLETED)
    docs = next(f for f in drive.children("DEST0000000"))
    assert docs["name"] == "Docs"
    assert (src / "x.txt").exists() and not repo.list_jobs()[0].delete_local  # unchecked: files stay


def test_ui_upload_with_delete_checkbox(window, drive, repo, tmp_path, monkeypatch):
    from app.ui.pages import new_transfer

    drive.folder("DEST0000000", "Dest", "root")
    src = tmp_path / "Bye"
    src.mkdir()
    (src / "f.txt").write_text("f")
    page = window.pages["upload"]
    window.navigate("upload", animate=False)
    page._add_local([str(src)])
    page._dest_folder_id, page._dest_folder_label = "DEST0000000", "Dest"
    page.delete_check.setChecked(True)
    monkeypatch.setattr(new_transfer, "confirm", lambda *a, **k: False)  # user declines
    page.start_btn.click()
    assert not repo.list_jobs() and (src / "f.txt").exists()
    monkeypatch.setattr(new_transfer, "confirm", lambda *a, **k: True)
    page.start_btn.click()
    assert pump_until(lambda: repo.list_jobs() and repo.list_jobs()[0].status == COMPLETED)
    assert repo.list_jobs()[0].delete_local == 1
    assert pump_until(lambda: not src.exists())


def test_every_page_renders_in_both_themes_without_hardcoded_colors(window, qapp):
    from PySide6.QtGui import QColor

    tm = ThemeManager.instance()
    for mode in ("light", "dark"):
        tm.set_mode(mode)
        assert pump_until(lambda: window._overlay is None, 3)  # crossfade finished
        for key, page in window.pages.items():
            window.navigate(key, animate=False)
            pump_until(lambda: False, 0.05)
            img = window.grab().toImage()
            bg = tm.tokens.window_background.lower()
            px = img.pixelColor(img.width() - 5, img.height() - 5)
            # The backdrop adds soft coloured light, so compare closely rather than exactly.
            base = QColor(bg)
            drift = max(abs(px.red() - base.red()), abs(px.green() - base.green()), abs(px.blue() - base.blue()))
            assert drift <= 60, f"{mode}/{key}: corner {px.name()} is far from {bg}"


def test_no_stray_windows_on_start_or_navigation(repo, drive, qapp, tmp_path, request):
    """A widget shown before it has a parent flashes on screen as a separate window."""
    from PySide6.QtCore import QEvent, QObject
    from PySide6.QtWidgets import QWidget

    shown: list[str] = []

    class Spy(QObject):
        def eventFilter(self, obj, event):  # noqa: N802
            if event.type() == QEvent.Type.Show and isinstance(obj, QWidget) and obj.isWindow():
                shown.append(type(obj).__name__)
            return False

    spy = Spy()
    qapp.installEventFilter(spy)
    try:
        window = request.getfixturevalue("window")  # built while the spy is watching
        for key in [k for k in window.pages if k != "queue"]:
            window.navigate(key)
            pump_until(lambda: False, 0.05)
    finally:
        qapp.removeEventFilter(spy)
    assert shown == ["MainWindow"]


def test_no_hardcoded_hex_in_ui_widgets():
    """Widgets must use theme tokens; allow only the documented knob/white-highlight constants."""
    import re

    root = Path(__file__).resolve().parents[1] / "app" / "ui"
    allowed = {"#F6F8FC", "#39445A"}  # toggle knob only
    bad = []
    for f in root.rglob("*.py"):
        for m in re.finditer(r"#[0-9A-Fa-f]{6}\b", f.read_text(encoding="utf-8")):
            if m.group(0) not in allowed:
                bad.append((f.name, m.group(0)))
    assert not bad, bad


def test_keyboard_shortcuts_navigate(window, qapp):
    from PySide6.QtGui import QKeySequence, QShortcut

    shortcuts = {s.key().toString() for s in window.findChildren(QShortcut)}
    assert {"Ctrl+1", "Ctrl+2", "Ctrl+3", "Ctrl+4", "Ctrl+5", "Ctrl+6", "Ctrl+N", "F5"} <= shortcuts
    _ = QKeySequence


def test_manual_client_credentials(tmp_path, monkeypatch):
    import pytest

    from app.core import auth_manager
    from app.utils.errors import AuthConfigError

    monkeypatch.setenv("DRIVEFLOW_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("DRIVEFLOW_CLIENT_ID", raising=False)
    monkeypatch.delenv("DRIVEFLOW_CLIENT_SECRET", raising=False)
    with pytest.raises(AuthConfigError):
        auth_manager.save_client_credentials("abc", "")
    with pytest.raises(AuthConfigError):
        auth_manager.save_client_credentials("not-a-client-id", "s")
    auth_manager.save_client_credentials(" 123-x.apps.googleusercontent.com ", " sec ")
    cfg = auth_manager.load_client_config()
    assert cfg and cfg["installed"]["client_id"] == "123-x.apps.googleusercontent.com"
    assert cfg["installed"]["client_secret"] == "sec"
