"""In-memory fake of the Drive v3 REST API used by tests (no network)."""

from __future__ import annotations

import hashlib
import json
import re
import threading
import uuid
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

import requests

FOLDER = "application/vnd.google-apps.folder"


class FakeResponse(requests.Response):
    def __init__(
        self,
        status: int = 200,
        body: Any = None,
        headers: dict[str, str] | None = None,
        raw: bytes | None = None,
    ) -> None:
        super().__init__()
        self.status_code = status
        if raw is not None:
            self._content = raw
        else:
            self._content = json.dumps(body if body is not None else {}).encode()
        self.headers.update(headers or {})
        self._content_consumed = True

    def iter_content(self, chunk_size: int = 1, decode_unicode: bool = False):  # type: ignore[override]
        data = self._content or b""
        for i in range(0, len(data), chunk_size):
            yield data[i : i + chunk_size]

    def close(self) -> None:
        pass


def err(status: int, reason: str = "", message: str = "error") -> FakeResponse:
    return FakeResponse(
        status, {"error": {"code": status, "message": message, "errors": [{"reason": reason}]}}
    )


class FakeDrive:
    def __init__(self) -> None:
        self.files: dict[str, dict[str, Any]] = {}
        self.data: dict[str, bytes] = {}
        self.sessions: dict[str, dict[str, Any]] = {}
        self.calls: list[tuple[str, str]] = []
        self.forbid_copy: set[str] = set()
        self.fail_queue: list[tuple[str, int, str]] = []  # (substring, status, reason)
        self.storage_full = False
        self.require_key: dict[str, str] = {}
        self._lock = threading.RLock()
        self.add("root", "My Drive", FOLDER, parents=[])

    # ---- building the world ----------------------------------------------------
    def add(
        self,
        fid: str,
        name: str,
        mime: str = "text/plain",
        *,
        parents: list[str] | None = None,
        data: bytes | None = None,
        **extra: Any,
    ) -> dict[str, Any]:
        meta: dict[str, Any] = {
            "id": fid,
            "name": name,
            "mimeType": mime,
            "parents": parents if parents is not None else ["root"],
            "trashed": False,
            "capabilities": {"canDownload": True, "canCopy": True},
        }
        if data is not None:
            meta["size"] = str(len(data))
            meta["md5Checksum"] = hashlib.md5(data).hexdigest()
            self.data[fid] = data
        meta.update(extra)
        self.files[fid] = meta
        return meta

    def folder(self, fid: str, name: str, parent: str = "root", **extra: Any) -> dict[str, Any]:
        return self.add(fid, name, FOLDER, parents=[parent], **extra)

    def file(self, fid: str, name: str, parent: str, data: bytes, **extra: Any) -> dict[str, Any]:
        return self.add(fid, name, "application/octet-stream", parents=[parent], data=data, **extra)

    def children(self, parent: str) -> list[dict[str, Any]]:
        return [f for f in list(self.files.values()) if parent in f["parents"] and not f["trashed"]]

    # ---- HTTP surface ----------------------------------------------------------
    def request(self, method: str, url: str, **kw: Any) -> FakeResponse:
        with self._lock:
            return self._request(method, url, **kw)

    def _request(self, method: str, url: str, **kw: Any) -> FakeResponse:
        self.calls.append((method, url))
        for i, (needle, status, reason) in enumerate(self.fail_queue):
            if needle in url or needle == method:
                self.fail_queue.pop(i)
                return err(status, reason)
        parsed = urlparse(url)
        params = {k: v[0] for k, v in parse_qs(parsed.query).items()}
        params.update({k: str(v) for k, v in (kw.get("params") or {}).items()})
        path = parsed.path
        headers = kw.get("headers") or {}
        if path.startswith("/upload/drive/v3/files") and method == "POST":
            return self._init_upload(kw, headers)
        if path.startswith("/fake-upload/"):
            return self._upload_put(path.rsplit("/", 1)[1], kw, headers)
        m = re.match(r"/drive/v3/files/([^/]+)(/copy|/export)?$", path)
        if path == "/drive/v3/about":
            return FakeResponse(
                200,
                {
                    "user": {"emailAddress": "me@example.com"},
                    "storageQuota": {"limit": "1000", "usage": "10"},
                },
            )
        if path == "/drive/v3/files" and method == "GET":
            return self._list(params)
        if path == "/drive/v3/files" and method == "POST":
            body = kw["json"]
            fid = "n" + uuid.uuid4().hex[:10]
            return FakeResponse(
                200, self.add(fid, body["name"], body.get("mimeType", FOLDER), parents=body["parents"])
            )
        if m:
            fid, suffix = m.group(1), m.group(2)
            return self._file_route(method, fid, suffix, params, kw, headers)
        return err(404, "notFound")

    def _visible(self, fid: str, headers: dict[str, str]) -> bool:
        need = self.require_key.get(fid)
        if not need:
            return True
        return f"{fid}/{need}" in headers.get("X-Goog-Drive-Resource-Keys", "")

    def _file_route(
        self,
        method: str,
        fid: str,
        suffix: str | None,
        params: dict[str, str],
        kw: dict[str, Any],
        headers: dict[str, str],
    ) -> FakeResponse:
        f = self.files.get(fid)
        if f is None or not self._visible(fid, headers):
            return err(404, "notFound")
        if method == "DELETE":
            del self.files[fid]
            return FakeResponse(204, {})
        if suffix == "/copy":
            if fid in self.forbid_copy:
                return err(403, "cannotCopyFile")
            if self.storage_full:
                return err(403, "storageQuotaExceeded")
            body = kw["json"]
            nid = "c" + uuid.uuid4().hex[:10]
            new = {**f, "id": nid, "name": body["name"], "parents": body["parents"]}
            self.files[nid] = new
            if fid in self.data:
                self.data[nid] = self.data[fid]
            return FakeResponse(200, new)
        if suffix == "/export":
            return FakeResponse(200, raw=b"exported-" + fid.encode())
        if params.get("alt") == "media":
            if not f["capabilities"].get("canDownload", True):
                return err(403, "cannotDownloadFile")
            data = self.data.get(fid, b"")
            rng = (kw.get("headers") or {}).get("Range")
            if rng:
                a, _, b = rng.removeprefix("bytes=").partition("-")
                start = int(a)
                end = int(b) if b else len(data) - 1
                return FakeResponse(206, raw=data[start : end + 1])
            return FakeResponse(200, raw=data)
        return FakeResponse(200, f)

    def _list(self, params: dict[str, str]) -> FakeResponse:
        q = unquote(params.get("q", ""))
        pm = re.search(r"'([^']+)' in parents", q)
        out = self.children(pm.group(1)) if pm else list(self.files.values())
        nm = re.search(r"name='((?:[^'\\]|\\.)*)'", q)
        if nm:
            want = nm.group(1).replace("\\'", "'").replace("\\\\", "\\")
            out = [f for f in out if f["name"] == want]
        if f"mimeType='{FOLDER}'" in q:
            out = [f for f in out if f["mimeType"] == FOLDER]
        page = int(params.get("pageToken") or 0)
        size = int(params.get("pageSize", 1000))
        chunk = out[page * size : (page + 1) * size]
        body: dict[str, Any] = {"files": chunk}
        if (page + 1) * size < len(out):
            body["nextPageToken"] = str(page + 1)
        return FakeResponse(200, body)

    # ---- resumable uploads -----------------------------------------------------
    def _init_upload(self, kw: dict[str, Any], headers: dict[str, str]) -> FakeResponse:
        if self.storage_full:
            return err(403, "storageQuotaExceeded")
        sid = uuid.uuid4().hex
        body = kw["json"]
        self.sessions[sid] = {
            "meta": body,
            "data": b"",
            "size": int(headers["X-Upload-Content-Length"]),
            "mime": headers.get("X-Upload-Content-Type", ""),
        }
        return FakeResponse(200, {}, {"Location": f"https://www.googleapis.com/fake-upload/{sid}"})

    def _upload_put(self, sid: str, kw: dict[str, Any], headers: dict[str, str]) -> FakeResponse:
        s = self.sessions.get(sid)
        if s is None:
            return err(404, "notFound")
        cr = headers.get("Content-Range", "")
        data = kw.get("data") or b""
        if cr.startswith("bytes */"):
            if len(s["data"]) >= s["size"] and s["size"] > 0:
                return self._complete(sid)
            hdr = {"Range": f"bytes=0-{len(s['data']) - 1}"} if s["data"] else {}
            return FakeResponse(308, {}, hdr)
        if s["size"] == 0 and not cr:
            return self._complete(sid)
        m = re.match(r"bytes (\d+)-(\d+)/(\d+)", cr)
        assert m, cr
        start = int(m.group(1))
        assert start == len(s["data"]), f"out of order chunk {start} != {len(s['data'])}"
        s["data"] += data
        if len(s["data"]) >= s["size"]:
            return self._complete(sid)
        return FakeResponse(308, {}, {"Range": f"bytes=0-{len(s['data']) - 1}"})

    def _complete(self, sid: str) -> FakeResponse:
        s = self.sessions.pop(sid)
        fid = "u" + uuid.uuid4().hex[:10]
        meta = self.add(
            fid,
            s["meta"]["name"],
            s["mime"] or "application/octet-stream",
            parents=s["meta"]["parents"],
            data=s["data"],
        )
        return FakeResponse(200, meta)
