from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fake_drive import FakeDrive  # noqa: E402

from app.core.drive_client import DriveClient  # noqa: E402
from app.core.job_control import JobControl, Limiter  # noqa: E402
from app.core.transfer_engine import EngineContext, EngineSettings  # noqa: E402
from app.database.repository import Repository  # noqa: E402


@pytest.fixture
def repo(tmp_path: Path) -> Repository:
    return Repository(tmp_path / "test.db")


@pytest.fixture
def drive() -> FakeDrive:
    return FakeDrive()


@pytest.fixture
def client(drive: FakeDrive) -> DriveClient:
    return DriveClient(drive, backoff_base=0.0, sleep=lambda s: None, chunk_size=256 * 1024)


@pytest.fixture
def ctx(repo: Repository, drive: FakeDrive, tmp_path: Path):
    def factory(account_id, control: JobControl) -> DriveClient:
        return DriveClient(
            drive, backoff_base=0.0, sleep=lambda s: None, control=control, chunk_size=256 * 1024
        )

    settings = EngineSettings(max_retries=2, backoff_base=0.0, temp_dir=tmp_path / "tmp")
    return EngineContext(repo=repo, client_factory=factory, limiter=Limiter(3), settings=settings)


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app
