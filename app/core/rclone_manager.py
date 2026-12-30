"""Locate and run rclone safely (list arguments only, no shell, secrets via temp config)."""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from app.core.job_control import JobControl
from app.utils.errors import DriveFlowError, RcloneMissingError
from app.utils.paths import app_data_dir, install_dir, resource_path, temp_dir

logger = logging.getLogger(__name__)
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class RcloneManager:
    def __init__(self, configured_path: str = "") -> None:
        self.configured_path = configured_path

    def locate(self) -> Path | None:
        candidates: list[Path] = []
        if self.configured_path:
            candidates.append(Path(self.configured_path))
        exe = "rclone.exe" if os.name == "nt" else "rclone"
        app_dir = install_dir()
        candidates += [
            app_dir / exe,  # next to DriveFlow.exe (simplest: just drop rclone.exe here)
            app_dir / "rclone" / exe,
            resource_path(f"assets/rclone/{exe}"),
            app_data_dir() / "rclone" / exe,
        ]
        for c in candidates:
            if c.is_file():
                return c
        found = shutil.which("rclone")
        return Path(found) if found else None

    def require(self) -> Path:
        path = self.locate()
        if path is None:
            raise RcloneMissingError(
                "Rclone wasn't found. Put rclone.exe next to DriveFlow.exe, or choose it in "
                "Settings → Rclone (or place it in the DriveFlow app folder)."
            )
        return path

    def version(self) -> str:
        path = self.require()
        try:
            out = subprocess.run(  # noqa: S603 - list args, shell disabled
                [str(path), "version"],
                capture_output=True,
                text=True,
                timeout=15,
                creationflags=_NO_WINDOW,
                check=True,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise DriveFlowError("Rclone couldn't be started.", detail=str(exc)) from exc
        return out.stdout.splitlines()[0] if out.stdout else "rclone"

    @staticmethod
    def build_config(client_id: str, client_secret: str, token_json: str) -> str:
        """rclone.conf text for a Drive remote named ``df`` using an existing token."""
        token = json.loads(token_json)
        rtoken = {
            "access_token": token.get("token", ""),
            "token_type": "Bearer",
            "refresh_token": token.get("refresh_token", ""),
            "expiry": token.get("expiry", ""),
        }
        return (
            "[df]\ntype = drive\n"
            f"client_id = {client_id}\nclient_secret = {client_secret}\n"
            "scope = drive\n"
            f"token = {json.dumps(rtoken)}\n"
        )

    @staticmethod
    def copy_args(src: str, dst: str, config: Path, *, transfers: int, dry_run: bool = False) -> list[str]:
        args = [
            "copy",
            src,
            dst,
            "--config",
            str(config),
            f"--transfers={transfers}",
            "--use-json-log",
            "--stats=1s",
            "--stats-log-level=NOTICE",
            "--log-level=NOTICE",
            "--drive-chunk-size=64M",
            "--retries=5",
            "--low-level-retries=10",
            "--checksum",
        ]
        if dry_run:
            args.append("--dry-run")
        return args

    @staticmethod
    def parse_stats(line: str) -> tuple[int, int, float] | None:
        """Parse an rclone JSON stats line → (bytes, total_bytes, speed)."""
        try:
            data = json.loads(line)
        except ValueError:
            return None
        stats = data.get("stats")
        if not isinstance(stats, dict):
            return None
        return int(stats.get("bytes", 0)), int(stats.get("totalBytes", 0)), float(stats.get("speed", 0))

    @contextmanager
    def temp_config(self, text: str) -> Iterator[Path]:
        """Write a private config for the duration of a run, then delete it."""
        fd, name = tempfile.mkstemp(prefix="df_rclone_", suffix=".conf", dir=temp_dir())
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(text)
            yield Path(name)
        finally:
            Path(name).unlink(missing_ok=True)

    def run_copy(
        self, args: list[str], control: JobControl, on_stats: Callable[[int, int, float], None]
    ) -> int:
        """Run rclone, stream stats, honour cancel/pause by terminating the process."""
        exe = self.require()
        proc = subprocess.Popen(  # noqa: S603 - list args, shell disabled
            [str(exe), *args],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            creationflags=_NO_WINDOW,
        )
        assert proc.stderr is not None
        try:
            for line in proc.stderr:
                if control.stopped:
                    proc.terminate()
                    control.check()
                parsed = self.parse_stats(line)
                if parsed:
                    on_stats(*parsed)
        finally:
            if proc.poll() is None:
                proc.terminate()
            proc.wait(timeout=30)
        return proc.returncode
