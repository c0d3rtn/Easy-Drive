"""Thread-safe SQLite repository (one connection per thread, serialized writes)."""

from __future__ import annotations

import sqlite3
import threading
import time
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from .migrations import migrate
from .models import (
    ACTIVE_STATUSES,
    COMPLETED,
    DONE,
    ITEM_FAILED,
    PENDING,
    SKIPPED,
    Account,
    ErrorLogEntry,
    Job,
    JobItem,
    NewItem,
)

_JOB_FIELDS = {
    "mode",
    "title",
    "status",
    "total_files",
    "total_bytes",
    "done_files",
    "done_bytes",
    "failed_files",
    "method",
    "error",
    "archived",
    "started_at",
    "finished_at",
    "active_seconds",
    "dest_folder_id",
    "dest_label",
    "account_id",
    "local_dir",
}
_ITEM_FIELDS = {
    "status",
    "bytes_done",
    "dest_id",
    "resume_uri",
    "method",
    "error",
    "attempts",
    "size",
    "md5",
}


class Repository:
    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        self._local = threading.local()
        self._write_lock = threading.RLock()
        conn = self._conn()
        migrate(conn)

    # ------------------------------------------------------------------ plumbing
    def _conn(self) -> sqlite3.Connection:
        conn: sqlite3.Connection | None = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(self.path, timeout=30, isolation_level=None)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA synchronous=NORMAL")
            self._local.conn = conn
        return conn

    def _write(self, sql: str, params: Sequence[Any] = ()) -> sqlite3.Cursor:
        with self._write_lock:
            return self._conn().execute(sql, params)

    def _read(self, sql: str, params: Sequence[Any] = ()) -> list[sqlite3.Row]:
        return self._conn().execute(sql, params).fetchall()

    def schema_version(self) -> int:
        return int(self._read("PRAGMA user_version")[0][0])

    def close(self) -> None:
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            conn.close()
            self._local.conn = None

    # ------------------------------------------------------------------ settings
    def get_setting(self, key: str, default: str | None = None) -> str | None:
        rows = self._read("SELECT value FROM settings WHERE key=?", (key,))
        return rows[0]["value"] if rows else default

    def set_setting(self, key: str, value: str) -> None:
        self._write(
            "INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )

    # ------------------------------------------------------------------ accounts
    def add_account(self, email: str, display_name: str, token_blob: bytes) -> Account:
        with self._write_lock:
            existing = self._read("SELECT id FROM accounts WHERE email=?", (email,))
            if existing:
                self._write(
                    "UPDATE accounts SET display_name=?, token_blob=? WHERE id=?",
                    (display_name, token_blob, existing[0]["id"]),
                )
                acc_id = existing[0]["id"]
            else:
                first = not self._read("SELECT 1 FROM accounts LIMIT 1")
                cur = self._write(
                    "INSERT INTO accounts(email,display_name,token_blob,is_default,created_at) "
                    "VALUES(?,?,?,?,?)",
                    (email, display_name, token_blob, 1 if first else 0, time.time()),
                )
                acc_id = int(cur.lastrowid or 0)
        account = self.get_account(acc_id)
        assert account is not None
        return account

    def get_account(self, account_id: int) -> Account | None:
        rows = self._read("SELECT * FROM accounts WHERE id=?", (account_id,))
        return Account.from_row(rows[0]) if rows else None

    def list_accounts(self) -> list[Account]:
        return [Account.from_row(r) for r in self._read("SELECT * FROM accounts ORDER BY id")]

    def default_account(self) -> Account | None:
        rows = self._read("SELECT * FROM accounts ORDER BY is_default DESC, id LIMIT 1")
        return Account.from_row(rows[0]) if rows else None

    def set_default_account(self, account_id: int) -> None:
        with self._write_lock:
            self._write("UPDATE accounts SET is_default=0")
            self._write("UPDATE accounts SET is_default=1 WHERE id=?", (account_id,))

    def update_account_token(self, account_id: int, token_blob: bytes) -> None:
        self._write("UPDATE accounts SET token_blob=? WHERE id=?", (token_blob, account_id))

    def remove_account(self, account_id: int) -> None:
        with self._write_lock:
            was_default = self._read("SELECT is_default FROM accounts WHERE id=?", (account_id,))
            self._write("DELETE FROM accounts WHERE id=?", (account_id,))
            if was_default and was_default[0]["is_default"]:
                nxt = self._read("SELECT id FROM accounts ORDER BY id LIMIT 1")
                if nxt:
                    self.set_default_account(nxt[0]["id"])

    # ------------------------------------------------------------------ jobs
    def create_job(self, *, kind: str, title: str, items: Iterable[NewItem] = (), **fields: Any) -> int:
        base = {
            "mode": "auto",
            "source": "",
            "source_id": "",
            "resource_key": "",
            "account_id": None,
            "dest_folder_id": "root",
            "dest_label": "",
            "local_dir": "",
            "delete_local": 0,
        }
        base.update(fields)
        items = list(items)
        files = [i for i in items if not i.is_folder]
        total_bytes = sum(i.size for i in files if i.status == PENDING)
        with self._write_lock:
            conn = self._conn()
            conn.execute("BEGIN")
            try:
                cur = conn.execute(
                    "INSERT INTO jobs(kind,mode,title,source,source_id,resource_key,account_id,"
                    "dest_folder_id,dest_label,local_dir,status,total_files,total_bytes,created_at,delete_local) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        kind,
                        base["mode"],
                        title,
                        base["source"],
                        base["source_id"],
                        base["resource_key"],
                        base["account_id"],
                        base["dest_folder_id"],
                        base["dest_label"],
                        base["local_dir"],
                        "queued",
                        sum(1 for i in files if i.status == PENDING),
                        total_bytes,
                        time.time(),
                        int(bool(base["delete_local"])),
                    ),
                )
                job_id = int(cur.lastrowid or 0)
                conn.executemany(
                    "INSERT INTO job_items(job_id,rel_path,name,is_folder,source_id,resource_key,"
                    "mime,size,md5,local_path,status,error) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    [i.as_params(job_id) for i in items],
                )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
        return job_id

    def get_job(self, job_id: int) -> Job | None:
        rows = self._read("SELECT * FROM jobs WHERE id=?", (job_id,))
        return Job.from_row(rows[0]) if rows else None

    def list_jobs(
        self,
        statuses: Sequence[str] | None = None,
        *,
        include_archived: bool = True,
        limit: int | None = None,
    ) -> list[Job]:
        sql = "SELECT * FROM jobs WHERE 1=1"
        params: list[Any] = []
        if statuses:
            sql += f" AND status IN ({','.join('?' * len(statuses))})"  # noqa: S608 - placeholders/whitelisted columns only
            params += list(statuses)
        if not include_archived:
            sql += " AND archived=0"
        sql += " ORDER BY id DESC"
        if limit:
            sql += " LIMIT ?"
            params.append(limit)
        return [Job.from_row(r) for r in self._read(sql, params)]

    def update_job(self, job_id: int, **fields: Any) -> None:
        bad = set(fields) - _JOB_FIELDS
        if bad:
            raise ValueError(f"Unknown job fields: {bad}")
        if not fields:
            return
        cols = ", ".join(f"{k}=?" for k in fields)
        self._write(f"UPDATE jobs SET {cols} WHERE id=?", (*fields.values(), job_id))  # nosec B608  # noqa: S608 - placeholders/whitelisted columns only

    def delete_job(self, job_id: int) -> None:
        self._write("DELETE FROM jobs WHERE id=?", (job_id,))

    def archive_finished(self) -> int:
        cur = self._write(
            "UPDATE jobs SET archived=1 WHERE archived=0 AND status IN ('completed','cancelled')"
        )
        return cur.rowcount

    def recompute_job_counts(self, job_id: int) -> tuple[int, int, int]:
        """Refresh done/failed counters from items. Returns (done_files, done_bytes, failed)."""
        row = self._read(
            "SELECT "
            "SUM(CASE WHEN status IN ('done','skipped') THEN 1 ELSE 0 END) AS d, "
            "SUM(CASE WHEN status IN ('done','skipped') THEN size ELSE bytes_done END) AS b, "
            "SUM(CASE WHEN status='failed' THEN 1 ELSE 0 END) AS f "
            "FROM job_items WHERE job_id=? AND is_folder=0",
            (job_id,),
        )[0]
        done, nbytes, failed = int(row["d"] or 0), int(row["b"] or 0), int(row["f"] or 0)
        self.update_job(job_id, done_files=done, done_bytes=nbytes, failed_files=failed)
        return done, nbytes, failed

    # ------------------------------------------------------------------ items
    def list_items(
        self,
        job_id: int,
        *,
        statuses: Sequence[str] | None = None,
        folders: bool | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[JobItem]:
        sql = "SELECT * FROM job_items WHERE job_id=?"
        params: list[Any] = [job_id]
        if statuses:
            sql += f" AND status IN ({','.join('?' * len(statuses))})"  # noqa: S608 - placeholders/whitelisted columns only
            params += list(statuses)
        if folders is not None:
            sql += " AND is_folder=?"
            params.append(int(folders))
        sql += " ORDER BY id"
        if limit:
            sql += " LIMIT ? OFFSET ?"
            params += [limit, offset]
        return [JobItem.from_row(r) for r in self._read(sql, params)]

    def count_items(self, job_id: int, status: str | None = None) -> int:
        if status:
            rows = self._read(
                "SELECT COUNT(*) FROM job_items WHERE job_id=? AND is_folder=0 AND status=?",
                (job_id, status),
            )
        else:
            rows = self._read("SELECT COUNT(*) FROM job_items WHERE job_id=? AND is_folder=0", (job_id,))
        return int(rows[0][0])

    def update_item(self, item_id: int, **fields: Any) -> None:
        bad = set(fields) - _ITEM_FIELDS
        if bad:
            raise ValueError(f"Unknown item fields: {bad}")
        cols = ", ".join(f"{k}=?" for k in fields)
        self._write(f"UPDATE job_items SET {cols} WHERE id=?", (*fields.values(), item_id))  # nosec B608  # noqa: S608 - placeholders/whitelisted columns only

    def reset_failed_items(self, job_id: int) -> int:
        cur = self._write(
            "UPDATE job_items SET status='pending', error='', attempts=0 WHERE job_id=? AND status='failed'",
            (job_id,),
        )
        return cur.rowcount

    def reset_running_items(self, job_id: int) -> None:
        self._write("UPDATE job_items SET status='pending' WHERE job_id=? AND status='running'", (job_id,))

    def reset_all_items(self, job_id: int) -> None:
        self._write(
            "UPDATE job_items SET status='pending', bytes_done=0, resume_uri='', error='', "
            "attempts=0 WHERE job_id=? AND status IN ('failed','running')",
            (job_id,),
        )

    # ------------------------------------------------------------------ folder map
    def get_folder_map(self, job_id: int) -> dict[str, str]:
        return {
            r["rel_path"]: r["dest_id"]
            for r in self._read("SELECT rel_path,dest_id FROM folder_map WHERE job_id=?", (job_id,))
        }

    def set_folder_map(self, job_id: int, rel_path: str, dest_id: str) -> None:
        self._write(
            "INSERT OR REPLACE INTO folder_map(job_id,rel_path,dest_id) VALUES(?,?,?)",
            (job_id, rel_path, dest_id),
        )

    # ------------------------------------------------------------------ error log
    def log_error(
        self, message: str, detail: str = "", *, job_id: int | None = None, level: str = "error"
    ) -> None:
        from app.utils.paths import redact

        self._write(
            "INSERT INTO error_log(ts,job_id,level,message,detail) VALUES(?,?,?,?,?)",
            (time.time(), job_id, level, redact(message), redact(detail)),
        )

    def list_errors(self, limit: int = 500) -> list[ErrorLogEntry]:
        return [
            ErrorLogEntry.from_row(r)
            for r in self._read("SELECT * FROM error_log ORDER BY id DESC LIMIT ?", (limit,))
        ]

    # ------------------------------------------------------------------ stats
    def stats(self) -> dict[str, int]:
        placeholders = ",".join("?" * len(ACTIVE_STATUSES))
        active = self._read(
            f"SELECT COUNT(*) FROM jobs WHERE status IN ({placeholders})",  # nosec B608  # noqa: S608 - placeholders/whitelisted columns only
            ACTIVE_STATUSES,
        )[0][0]
        completed = self._read("SELECT COUNT(*) FROM jobs WHERE status=?", (COMPLETED,))[0][0]
        failed = self._read("SELECT COUNT(*) FROM jobs WHERE status='failed'")[0][0]
        nbytes = self._read("SELECT COALESCE(SUM(done_bytes),0) FROM jobs")[0][0]
        files = self._read("SELECT COALESCE(SUM(done_files),0) FROM jobs")[0][0]
        return {
            "active": active,
            "completed": completed,
            "failed": failed,
            "bytes": int(nbytes),
            "files": int(files),
        }

    def search_history(self, text: str = "", status: str | None = None, limit: int = 1000) -> list[Job]:
        sql = "SELECT * FROM jobs WHERE status IN ('completed','failed','cancelled')"
        params: list[Any] = []
        if status:
            sql += " AND status=?"
            params.append(status)
        if text:
            sql += " AND (title LIKE ? OR source LIKE ? OR dest_label LIKE ?)"
            params += [f"%{text}%"] * 3
        sql += " ORDER BY COALESCE(finished_at, created_at) DESC LIMIT ?"
        params.append(limit)
        return [Job.from_row(r) for r in self._read(sql, params)]


__all__ = ["Repository", "DONE", "SKIPPED", "ITEM_FAILED"]
