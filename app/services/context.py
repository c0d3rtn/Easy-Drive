"""Application context: the services shared by the UI layer."""

from __future__ import annotations

from dataclasses import dataclass

from app.core.auth_manager import AuthManager
from app.core.drive_client import DriveClient
from app.core.job_control import JobControl
from app.core.job_manager import JobManager
from app.core.rclone_manager import RcloneManager
from app.database.repository import Repository
from app.services.settings_service import SettingsService


@dataclass
class AppContext:
    repo: Repository
    auth: AuthManager
    settings: SettingsService
    jobs: JobManager

    def client_for(self, account_id: int, control: JobControl | None = None) -> DriveClient:
        """A DriveClient for UI-side metadata work (analysis, folder browsing, quota)."""
        return DriveClient(
            self.auth.session_for(account_id),
            control=control,
            max_retries=int(self.settings.get("max_retries")),
            backoff_base=float(self.settings.get("retry_backoff")),
        )

    def rclone(self) -> RcloneManager:
        return RcloneManager(str(self.settings.get("rclone_path")))
