"""Versioned schema migrations using ``PRAGMA user_version``."""

from __future__ import annotations

import logging
import sqlite3

logger = logging.getLogger(__name__)

_V1 = """
CREATE TABLE accounts(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT UNIQUE NOT NULL,
    display_name TEXT NOT NULL DEFAULT '',
    token_blob BLOB NOT NULL,
    is_default INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE jobs(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    mode TEXT NOT NULL DEFAULT 'auto',
    title TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT '',
    source_id TEXT NOT NULL DEFAULT '',
    resource_key TEXT NOT NULL DEFAULT '',
    account_id INTEGER REFERENCES accounts(id) ON DELETE SET NULL,
    dest_folder_id TEXT NOT NULL DEFAULT 'root',
    dest_label TEXT NOT NULL DEFAULT '',
    local_dir TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    total_files INTEGER NOT NULL DEFAULT 0,
    total_bytes INTEGER NOT NULL DEFAULT 0,
    done_files INTEGER NOT NULL DEFAULT 0,
    done_bytes INTEGER NOT NULL DEFAULT 0,
    failed_files INTEGER NOT NULL DEFAULT 0,
    method TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '',
    archived INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    started_at REAL,
    finished_at REAL,
    active_seconds REAL NOT NULL DEFAULT 0
);
CREATE INDEX idx_jobs_status ON jobs(status);
CREATE TABLE job_items(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    rel_path TEXT NOT NULL,
    name TEXT NOT NULL,
    is_folder INTEGER NOT NULL DEFAULT 0,
    source_id TEXT NOT NULL DEFAULT '',
    resource_key TEXT NOT NULL DEFAULT '',
    mime TEXT NOT NULL DEFAULT '',
    size INTEGER NOT NULL DEFAULT 0,
    md5 TEXT NOT NULL DEFAULT '',
    local_path TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    bytes_done INTEGER NOT NULL DEFAULT 0,
    dest_id TEXT NOT NULL DEFAULT '',
    resume_uri TEXT NOT NULL DEFAULT '',
    method TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '',
    attempts INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX idx_items_job ON job_items(job_id, status);
CREATE TABLE folder_map(
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    rel_path TEXT NOT NULL,
    dest_id TEXT NOT NULL,
    PRIMARY KEY(job_id, rel_path)
);
CREATE TABLE error_log(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    job_id INTEGER,
    level TEXT NOT NULL,
    message TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT ''
);
"""

# v2: uploads can delete the local source files once Drive has verified them.
_V2 = "ALTER TABLE jobs ADD COLUMN delete_local INTEGER NOT NULL DEFAULT 0"

# Each entry upgrades from version (index) to version (index + 1).
MIGRATIONS: list[str] = [_V1, _V2]
LATEST_VERSION = len(MIGRATIONS)


def migrate(conn: sqlite3.Connection) -> int:
    """Apply pending migrations atomically. Returns the resulting schema version."""
    current = conn.execute("PRAGMA user_version").fetchone()[0]
    if current > LATEST_VERSION:
        raise RuntimeError(f"Database schema v{current} is newer than this app supports (v{LATEST_VERSION}).")
    for version in range(current, LATEST_VERSION):
        logger.info("Migrating database v%d -> v%d", version, version + 1)
        try:
            conn.execute("BEGIN")
            for statement in _split(MIGRATIONS[version]):
                conn.execute(statement)
            conn.execute(f"PRAGMA user_version = {version + 1}")
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
    return LATEST_VERSION


def _split(script: str) -> list[str]:
    return [s.strip() for s in script.split(";") if s.strip()]
