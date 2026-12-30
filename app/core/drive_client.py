"""Google Drive API v3 client over an authorized ``requests`` session.

The client takes any object with ``request(method, url, **kwargs)`` so tests can inject
an in-memory fake. All HTTP calls go through :meth:`DriveClient._request`, which provides
retry with exponential backoff, rate-limit handling and error classification.
"""

from __future__ import annotations

import logging
import random
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, Protocol

import requests

from app.core.job_control import JobControl
from app.utils.errors import (
    AuthExpiredError,
    CancelledError,
    DownloadRestrictedError,
    DriveFlowError,
    IntegrityError,
    NetworkError,
    NotFoundError,
    PermissionDeniedError,
    QuotaExceededError,
    RateLimitError,
    ServerError,
    UploadSessionExpired,
)

logger = logging.getLogger(__name__)

API = "https://www.googleapis.com/drive/v3"
UPLOAD_API = "https://www.googleapis.com/upload/drive/v3/files"
FOLDER_MIME = "application/vnd.google-apps.folder"
SHORTCUT_MIME = "application/vnd.google-apps.shortcut"
NATIVE_PREFIX = "application/vnd.google-apps."

FILE_FIELDS = (
    "id,name,mimeType,size,md5Checksum,parents,resourceKey,trashed,ownedByMe,"
    "capabilities(canDownload,canCopy),copyRequiresWriterPermission,"
    "shortcutDetails(targetId,targetMimeType,targetResourceKey)"
)
LIST_FIELDS = f"nextPageToken,files({FILE_FIELDS})"
CHUNK_ALIGN = 256 * 1024

EXPORT_FORMATS = {
    "application/vnd.google-apps.document": (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".docx",
    ),
    "application/vnd.google-apps.spreadsheet": (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".xlsx",
    ),
    "application/vnd.google-apps.presentation": (
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        ".pptx",
    ),
    "application/vnd.google-apps.drawing": ("image/png", ".png"),
}

_RATE_REASONS = {"rateLimitExceeded", "userRateLimitExceeded", "sharingRateLimitExceeded", "backendError"}
_QUOTA_REASONS = {"storageQuotaExceeded", "quotaExceeded", "dailyLimitExceeded"}
_DOWNLOAD_QUOTA = {"downloadQuotaExceeded"}
_RESTRICTED = {"cannotDownloadFile", "cannotCopyFile", "fileNotDownloadable", "cannotDownloadAbusiveFile"}


class Session(Protocol):
    def request(self, method: str, url: str, **kwargs: Any) -> requests.Response: ...


def is_folder(mime: str) -> bool:
    return mime == FOLDER_MIME


def is_native(mime: str) -> bool:
    return mime.startswith(NATIVE_PREFIX) and mime not in (FOLDER_MIME,)


def escape_q(value: str) -> str:
    return value.replace("\\", "\\\\").replace("'", "\\'")


def _error_reason(resp: requests.Response) -> tuple[str, str]:
    try:
        err = resp.json().get("error", {})
        errors = err.get("errors") or [{}]
        return str(errors[0].get("reason", "")), str(err.get("message", ""))
    except (ValueError, AttributeError):
        return "", (getattr(resp, "text", "") or "")[:300]


class DriveClient:
    def __init__(
        self,
        session: Session,
        *,
        max_retries: int = 5,
        backoff_base: float = 1.0,
        control: JobControl | None = None,
        sleep: Callable[[float], None] = time.sleep,
        timeout: tuple[float, float] = (15.0, 90.0),
        chunk_size: int = 8 * 1024 * 1024,
    ) -> None:
        self.session = session
        self.max_retries = max_retries
        self.backoff_base = backoff_base
        self.control = control
        self._sleep = sleep
        self.timeout = timeout
        self.chunk_size = max(CHUNK_ALIGN, (chunk_size // CHUNK_ALIGN) * CHUNK_ALIGN)
        self.resource_keys: dict[str, str] = {}

    # ------------------------------------------------------------------ core request
    def with_control(self, control: JobControl | None) -> DriveClient:
        clone = DriveClient(
            self.session,
            max_retries=self.max_retries,
            backoff_base=self.backoff_base,
            control=control,
            sleep=self._sleep,
            timeout=self.timeout,
            chunk_size=self.chunk_size,
        )
        clone.resource_keys = self.resource_keys
        return clone

    def _wait(self, seconds: float) -> None:
        if self.control is not None:
            self.control.wait(seconds)
        else:
            self._sleep(seconds)

    def _headers(
        self, extra: dict[str, str] | None = None, key_for: str | None = None, key: str | None = None
    ) -> dict[str, str]:
        headers = dict(extra or {})
        keys = dict(self.resource_keys)
        if key_for and key:
            keys[key_for] = key
        if keys:
            headers["X-Goog-Drive-Resource-Keys"] = ",".join(f"{i}/{k}" for i, k in keys.items())
        return headers

    def _request(
        self,
        method: str,
        url: str,
        *,
        ok: tuple[int, ...] = (200,),
        stream: bool = False,
        **kwargs: Any,
    ) -> requests.Response:
        kwargs.setdefault("timeout", self.timeout)
        last: DriveFlowError | None = None
        for attempt in range(self.max_retries + 1):
            if self.control is not None:
                self.control.check()
            try:
                resp = self.session.request(method, url, stream=stream, **kwargs)
            except requests.exceptions.RequestException as exc:
                last = NetworkError(
                    "Network connection problem. Check your internet connection.",
                    detail=f"{type(exc).__name__}: {exc}",
                )
                self._backoff(attempt, None, last)
                continue
            if resp.status_code in ok:
                return resp
            err = self._classify(resp)
            if not err.retryable:
                raise err
            last = err
            retry_after = resp.headers.get("Retry-After") if hasattr(resp, "headers") else None
            self._backoff(attempt, retry_after, err)
        assert last is not None
        raise last

    def _backoff(self, attempt: int, retry_after: str | None, err: DriveFlowError) -> None:
        if attempt >= self.max_retries:
            raise err
        delay = self.backoff_base * (2**attempt) + random.uniform(0, self.backoff_base * 0.25)  # noqa: S311 - retry jitter
        if retry_after:
            try:
                delay = max(delay, float(retry_after))
            except ValueError:
                pass
        delay = min(delay, 60.0)
        logger.warning(
            "Retrying in %.1fs (attempt %d/%d): %s", delay, attempt + 1, self.max_retries, err.message
        )
        self._wait(delay)

    @staticmethod
    def _classify(resp: requests.Response) -> DriveFlowError:
        status = resp.status_code
        reason, message = _error_reason(resp)
        detail = f"HTTP {status} {reason}: {message}".strip()
        if status == 401:
            return AuthExpiredError("Your Google sign-in expired. Reconnect the account.", detail=detail)
        if status == 404:
            return NotFoundError(
                "The file or folder was not found. It may be deleted, private, or the link is wrong.",
                detail=detail,
            )
        if status == 429 or (status == 403 and reason in _RATE_REASONS):
            return RateLimitError("Google is rate limiting requests. Retrying shortly…", detail=detail)
        if status >= 500:
            return ServerError("Google Drive had a temporary problem.", detail=detail)
        if status == 403 or status == 400:
            if reason in _DOWNLOAD_QUOTA:
                return QuotaExceededError(
                    "Google's download quota for this file is exhausted. Try again later (usually 24h).",
                    detail=detail,
                )
            if reason in _QUOTA_REASONS:
                return QuotaExceededError(
                    "Your Google Drive storage is full or a quota was exceeded.", detail=detail
                )
            if reason in _RESTRICTED:
                return DownloadRestrictedError(
                    "The owner has restricted downloading/copying this file. DriveFlow respects that.",
                    detail=detail,
                )
            if status == 403:
                return PermissionDeniedError(
                    "You don't have permission for this item. Ask the owner to share it publicly.",
                    detail=detail,
                )
        return DriveFlowError(f"Google Drive returned an error ({status}).", detail=detail)

    # ------------------------------------------------------------------ metadata
    def about(self) -> dict[str, Any]:
        resp = self._request(
            "GET", f"{API}/about", params={"fields": "user(displayName,emailAddress),storageQuota"}
        )
        return dict(resp.json())

    def get_file(self, file_id: str, resource_key: str | None = None) -> dict[str, Any]:
        if resource_key:
            self.resource_keys[file_id] = resource_key
        resp = self._request(
            "GET",
            f"{API}/files/{file_id}",
            params={"fields": FILE_FIELDS, "supportsAllDrives": "true"},
            headers=self._headers(),
        )
        data: dict[str, Any] = resp.json()
        if data.get("resourceKey"):
            self.resource_keys[file_id] = data["resourceKey"]
        return data

    def list_children(
        self, folder_id: str, *, folders_only: bool = False, resource_key: str | None = None
    ) -> Iterator[dict[str, Any]]:
        """Yield every non-trashed child of a folder (handles paging)."""
        if resource_key:
            self.resource_keys[folder_id] = resource_key
        q = f"'{escape_q(folder_id)}' in parents and trashed=false"
        if folders_only:
            q += f" and mimeType='{FOLDER_MIME}'"
        token: str | None = None
        while True:
            params = {
                "q": q,
                "pageSize": "1000",
                "fields": LIST_FIELDS,
                "supportsAllDrives": "true",
                "includeItemsFromAllDrives": "true",
                "orderBy": "folder,name",
            }
            if token:
                params["pageToken"] = token
            data = self._request("GET", f"{API}/files", params=params, headers=self._headers()).json()
            for f in data.get("files", []):
                if f.get("resourceKey"):
                    self.resource_keys[f["id"]] = f["resourceKey"]
                yield f
            token = data.get("nextPageToken")
            if not token:
                return

    def find_children(self, parent_id: str, name: str) -> list[dict[str, Any]]:
        q = f"'{escape_q(parent_id)}' in parents and name='{escape_q(name)}' and trashed=false"
        params = {
            "q": q,
            "pageSize": "50",
            "fields": LIST_FIELDS,
            "supportsAllDrives": "true",
            "includeItemsFromAllDrives": "true",
        }
        return list(self._request("GET", f"{API}/files", params=params).json().get("files", []))

    def create_folder(self, name: str, parent_id: str) -> dict[str, Any]:
        resp = self._request(
            "POST",
            f"{API}/files",
            params={"fields": FILE_FIELDS, "supportsAllDrives": "true"},
            json={"name": name, "mimeType": FOLDER_MIME, "parents": [parent_id]},
        )
        return dict(resp.json())

    def ensure_folder(self, name: str, parent_id: str) -> dict[str, Any]:
        """Return an existing folder with this name or create it (idempotent for retries)."""
        for f in self.find_children(parent_id, name):
            if f.get("mimeType") == FOLDER_MIME:
                return f
        return self.create_folder(name, parent_id)

    def copy_file(
        self, file_id: str, parent_id: str, name: str, resource_key: str | None = None
    ) -> dict[str, Any]:
        """Genuine server-side copy (data never leaves Google)."""
        resp = self._request(
            "POST",
            f"{API}/files/{file_id}/copy",
            params={"fields": FILE_FIELDS, "supportsAllDrives": "true"},
            json={"name": name, "parents": [parent_id]},
            headers=self._headers(key_for=file_id, key=resource_key),
        )
        return dict(resp.json())

    def delete_file(self, file_id: str) -> None:
        self._request("DELETE", f"{API}/files/{file_id}", params={"supportsAllDrives": "true"}, ok=(200, 204))

    # ------------------------------------------------------------------ download
    def read_range(self, file_id: str, offset: int, length: int, resource_key: str | None = None) -> bytes:
        """Fetch ``length`` bytes starting at ``offset`` (HTTP Range)."""
        resp = self._request(
            "GET",
            f"{API}/files/{file_id}",
            params={"alt": "media", "supportsAllDrives": "true", "acknowledgeAbuse": "false"},
            headers=self._headers(
                {"Range": f"bytes={offset}-{offset + length - 1}"}, key_for=file_id, key=resource_key
            ),
            ok=(200, 206),
        )
        if resp.status_code == 200 and offset > 0:
            raise DriveFlowError("The source does not support ranged reads.")
        return bytes(resp.content)

    def download_file(
        self,
        file_id: str,
        dest: Path,
        *,
        size: int,
        resource_key: str | None = None,
        on_progress: Callable[[int], None] | None = None,
    ) -> None:
        """Download to ``dest`` (a ``.part`` file); resumes from existing length."""
        dest.parent.mkdir(parents=True, exist_ok=True)
        offset = dest.stat().st_size if dest.exists() else 0
        if size and offset > size:
            dest.unlink()
            offset = 0
        if size and offset == size:
            if on_progress:
                on_progress(size)
            return
        headers = {"Range": f"bytes={offset}-"} if offset else {}
        resp = self._request(
            "GET",
            f"{API}/files/{file_id}",
            params={"alt": "media", "supportsAllDrives": "true"},
            headers=self._headers(headers, key_for=file_id, key=resource_key),
            ok=(200, 206),
            stream=True,
        )
        mode = "ab"
        if offset and resp.status_code == 200:  # server ignored Range: restart
            mode, offset = "wb", 0
        written = offset
        try:
            with open(dest, mode) as fh:
                for block in resp.iter_content(chunk_size=1024 * 256):
                    if self.control is not None:
                        self.control.check()
                    if not block:
                        continue
                    fh.write(block)
                    written += len(block)
                    if on_progress:
                        on_progress(written)
        except requests.exceptions.RequestException as exc:
            raise NetworkError(
                "The connection dropped during download.", detail=f"{type(exc).__name__}: {exc}"
            ) from exc
        finally:
            resp.close()
        if size and written != size:
            raise IntegrityError(f"Downloaded {written} of {size} bytes.", detail="size mismatch")

    def export_file(self, file_id: str, mime: str, dest: Path, resource_key: str | None = None) -> int:
        resp = self._request(
            "GET",
            f"{API}/files/{file_id}/export",
            params={"mimeType": mime},
            headers=self._headers(key_for=file_id, key=resource_key),
        )
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(resp.content)
        return len(resp.content)

    # ------------------------------------------------------------------ upload
    def start_upload_session(self, name: str, parent_id: str, size: int, mime: str) -> str:
        resp = self._request(
            "POST",
            UPLOAD_API,
            params={"uploadType": "resumable", "supportsAllDrives": "true", "fields": FILE_FIELDS},
            json={"name": name, "parents": [parent_id]},
            headers={
                "X-Upload-Content-Type": mime or "application/octet-stream",
                "X-Upload-Content-Length": str(size),
            },
        )
        uri = resp.headers.get("Location")
        if not uri:
            raise DriveFlowError("Google did not return an upload session.")
        return str(uri)

    def _query_offset(self, uri: str, size: int) -> tuple[int, dict[str, Any] | None]:
        """Ask Google how many bytes it has. Returns (offset, finished file or None)."""
        try:
            resp = self._request(
                "PUT",
                uri,
                headers={"Content-Range": f"bytes */{size}", "Content-Length": "0"},
                ok=(200, 201, 308),
            )
        except NotFoundError as exc:
            raise UploadSessionExpired("The upload session expired.", detail=exc.detail) from exc
        if resp.status_code in (200, 201):
            return size, dict(resp.json())
        rng = resp.headers.get("Range")
        return (int(rng.split("-")[1]) + 1 if rng else 0), None

    def upload_resumable(
        self,
        *,
        name: str,
        parent_id: str,
        size: int,
        mime: str,
        read: Callable[[int, int], bytes],
        resume_uri: str = "",
        on_session: Callable[[str], None] | None = None,
        on_progress: Callable[[int], None] | None = None,
    ) -> dict[str, Any]:
        """Resumable upload. ``read(offset, length)`` supplies bytes (local file or source range)."""
        uri = resume_uri
        offset = 0
        if uri:
            try:
                offset, done = self._query_offset(uri, size)
                if done is not None:
                    return done
            except UploadSessionExpired:
                uri, offset = "", 0
        if not uri:
            uri = self.start_upload_session(name, parent_id, size, mime)
            if on_session:
                on_session(uri)
        if size == 0:
            resp = self._request("PUT", uri, headers={"Content-Length": "0"}, data=b"", ok=(200, 201))
            return dict(resp.json())
        net_errors = 0
        while offset < size:
            if self.control is not None:
                self.control.check()
            length = min(self.chunk_size, size - offset)
            data = read(offset, length)
            if len(data) != length:
                raise IntegrityError(
                    "Source returned fewer bytes than expected.",
                    detail=f"wanted {length}, got {len(data)} at {offset}",
                )
            headers = {"Content-Range": f"bytes {offset}-{offset + length - 1}/{size}"}
            try:
                resp = self._request("PUT", uri, data=data, headers=headers, ok=(200, 201, 308))
            except NotFoundError as exc:
                raise UploadSessionExpired("The upload session expired.", detail=exc.detail) from exc
            except (NetworkError, ServerError):
                net_errors += 1
                if net_errors > self.max_retries:
                    raise
                offset, done = self._query_offset(uri, size)
                if done is not None:
                    return done
                continue
            if resp.status_code in (200, 201):
                if on_progress:
                    on_progress(size)
                return dict(resp.json())
            rng = resp.headers.get("Range")
            offset = int(rng.split("-")[1]) + 1 if rng else offset + length
            if on_progress:
                on_progress(offset)
        offset, done = self._query_offset(uri, size)
        if done is None:
            raise DriveFlowError("Upload did not complete.")
        return done


def verify_upload(result: dict[str, Any], size: int, md5: str = "") -> None:
    """Check size / checksum of a freshly created file."""
    got = result.get("size")
    if got is not None and size and int(got) != size:
        raise IntegrityError(
            "Uploaded file size does not match the source.", detail=f"expected {size}, got {got}"
        )
    got_md5 = result.get("md5Checksum")
    if md5 and got_md5 and md5.lower() != str(got_md5).lower():
        raise IntegrityError(
            "Uploaded file checksum does not match the source.", detail=f"expected {md5}, got {got_md5}"
        )


__all__ = [
    "DriveClient",
    "FOLDER_MIME",
    "SHORTCUT_MIME",
    "EXPORT_FORMATS",
    "is_folder",
    "is_native",
    "verify_upload",
    "CancelledError",
]
