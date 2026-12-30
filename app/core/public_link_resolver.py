"""Parse Google Drive links and resolve their metadata/permissions.

Access model (documented honestly): public "anyone with the link" files and folders are read
with the *destination account's* OAuth credentials. The source owner never signs in. A link is
reported as accessible only if the Drive API actually returns it. DriveFlow does not bypass
owner restrictions (disabled download/copy), quotas or access controls.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlparse

from app.core.drive_client import FOLDER_MIME, SHORTCUT_MIME, DriveClient, is_native
from app.utils.errors import (
    DownloadRestrictedError,
    InvalidLinkError,
    NotFoundError,
    PermissionDeniedError,
    UnsupportedLinkError,
)

_ID = r"[A-Za-z0-9_-]{10,}"
_HOSTS = {"drive.google.com", "docs.google.com", "drive.usercontent.google.com"}
_FILE_PATHS = [
    re.compile(rf"/file/d/({_ID})"),
    re.compile(rf"/(?:document|spreadsheets|presentation|forms|drawings)/d/({_ID})"),
]
_FOLDER_PATHS = [
    re.compile(rf"/drive/(?:u/\d+/)?folders/({_ID})"),
    re.compile(rf"/drive/(?:u/\d+/)?mobile/folders/({_ID})"),
    re.compile(rf"/folders/({_ID})"),
]
_PRIVATE_VIEWS = (
    "/drive/my-drive",
    "/drive/shared-with-me",
    "/drive/recent",
    "/drive/starred",
    "/drive/trash",
    "/drive/computers",
    "/drive/shared-drives",
    "/drive/u/",
)
_BARE_ID = re.compile(rf"^{_ID}$")


@dataclass(frozen=True)
class DriveLink:
    id: str
    kind: str  # "file" | "folder" | "unknown"
    resource_key: str = ""
    original: str = ""


def parse_drive_url(text: str) -> DriveLink:
    """Extract id/kind/resource key from a Drive URL or a bare id.

    Raises InvalidLinkError (not a URL/id) or UnsupportedLinkError (a URL we cannot transfer).
    """
    raw = (text or "").strip().strip("<>\"'")
    if not raw:
        raise InvalidLinkError("Paste a Google Drive link to get started.")
    if _BARE_ID.match(raw):
        return DriveLink(raw, "unknown", "", raw)
    if "://" not in raw and raw.split("/")[0] in _HOSTS:
        raw = "https://" + raw
    parsed = urlparse(raw)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise InvalidLinkError("That doesn't look like a link. Paste the full Google Drive URL.")
    host = (parsed.hostname or "").lower()
    if host not in _HOSTS:
        raise UnsupportedLinkError(
            "Only Google Drive links (drive.google.com / docs.google.com) are supported.",
            detail=f"host={host}",
        )
    query = parse_qs(parsed.query)
    key = (query.get("resourcekey") or query.get("resource_key") or [""])[0]
    path = parsed.path

    if "/d/e/" in path:
        raise UnsupportedLinkError(
            "This is a 'published to the web' page link, which has no Drive file behind it. "
            "Open the file in Drive and use Share → Copy link instead."
        )
    for pat in _FOLDER_PATHS:
        m = pat.search(path)
        if m:
            return DriveLink(m.group(1), "folder", key, raw)
    for pat in _FILE_PATHS:
        m = pat.search(path)
        if m:
            return DriveLink(m.group(1), "file", key, raw)
    ident = (query.get("id") or [""])[0]
    if ident and _BARE_ID.match(ident):
        kind = "folder" if "folderview" in path else "unknown"
        return DriveLink(ident, kind, key, raw)
    if any(path.startswith(p) for p in _PRIVATE_VIEWS):
        raise UnsupportedLinkError(
            "This link points to a private Drive view (My Drive, Shared with me…), not a shared "
            "item. Open the file or folder, choose Share → Copy link, and paste that instead."
        )
    raise UnsupportedLinkError(
        "DriveFlow couldn't find a file or folder id in this link.", detail=f"path={path}"
    )


@dataclass
class Resolution:
    link: DriveLink
    meta: dict[str, Any]
    name: str
    is_folder: bool
    mime: str
    size: int | None
    can_download: bool
    can_copy: bool
    warnings: list[str] = field(default_factory=list)

    @property
    def restricted(self) -> bool:
        return not self.is_folder and not (self.can_download or self.can_copy)


def resolve_link(client: DriveClient, link: DriveLink) -> Resolution:
    """Fetch metadata and check that the item is accessible and transferable."""
    try:
        meta = client.get_file(link.id, link.resource_key or None)
    except NotFoundError as exc:
        raise NotFoundError(
            "DriveFlow can't see this link. It may be private, deleted, or need a resource key "
            "(paste the full link including '?resourcekey=…').",
            detail=exc.detail,
        ) from exc
    except PermissionDeniedError as exc:
        raise PermissionDeniedError(
            "This item isn't shared publicly. Ask the owner to set 'Anyone with the link'.", detail=exc.detail
        ) from exc

    if meta.get("mimeType") == SHORTCUT_MIME:
        target = (meta.get("shortcutDetails") or {}).get("targetId")
        if not target:
            raise NotFoundError("This shortcut has no accessible target.")
        meta = client.get_file(target, (meta.get("shortcutDetails") or {}).get("targetResourceKey"))
    if meta.get("trashed"):
        raise NotFoundError("This item is in the owner's trash.")

    mime = meta.get("mimeType", "")
    folder = mime == FOLDER_MIME
    caps = meta.get("capabilities") or {}
    can_dl = bool(caps.get("canDownload", True))
    can_copy = bool(caps.get("canCopy", True)) and not meta.get("copyRequiresWriterPermission", False)
    warnings: list[str] = []
    if not folder and not can_dl and not can_copy:
        raise DownloadRestrictedError(
            "The owner has disabled downloading and copying for this file, so DriveFlow can't transfer it."
        )
    if not folder and is_native(mime) and not can_copy:
        warnings.append("Google-native files can only be copied server-side, which the owner disabled.")
    size = meta.get("size")
    return Resolution(
        link=link,
        meta=meta,
        name=meta.get("name", link.id),
        is_folder=folder,
        mime=mime,
        size=int(size) if size is not None else None,
        can_download=can_dl,
        can_copy=can_copy,
        warnings=warnings,
    )
