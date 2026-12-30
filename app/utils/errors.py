"""Typed application errors with a human message and optional technical detail."""

from __future__ import annotations


class DriveFlowError(Exception):
    """Base error. ``message`` is user-facing; ``detail`` is for debugging."""

    retryable = False

    def __init__(self, message: str, *, detail: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.detail = detail

    def __str__(self) -> str:
        return self.message


class InvalidLinkError(DriveFlowError):
    """The text is not a usable URL or Drive identifier."""


class UnsupportedLinkError(DriveFlowError):
    """A valid URL that DriveFlow cannot transfer (private view, published page...)."""


class NotFoundError(DriveFlowError):
    """File missing, deleted, or not visible to the signed-in account."""


class PermissionDeniedError(DriveFlowError):
    """The account lacks permission for the operation."""


class DownloadRestrictedError(PermissionDeniedError):
    """The owner disabled download/copy for this item. DriveFlow does not bypass this."""


class RateLimitError(DriveFlowError):
    retryable = True


class QuotaExceededError(DriveFlowError):
    """Storage or download quota exhausted."""


class AuthExpiredError(DriveFlowError):
    """OAuth token expired or revoked; the account must be reconnected."""


class AuthConfigError(DriveFlowError):
    """OAuth client credentials are not configured."""


class NetworkError(DriveFlowError):
    retryable = True


class ServerError(DriveFlowError):
    retryable = True


class DiskSpaceError(DriveFlowError):
    """Not enough free disk space."""


class UploadSessionExpired(DriveFlowError):
    """Resumable upload session is gone; restart the upload."""


class UploadError(DriveFlowError):
    pass


class IntegrityError(DriveFlowError):
    """Size/checksum mismatch after a transfer."""

    retryable = True


class RcloneMissingError(DriveFlowError):
    pass


class CancelledError(DriveFlowError):
    """Cooperative cancellation (control flow, not a failure)."""


class PausedError(DriveFlowError):
    """Cooperative pause (control flow, not a failure)."""
