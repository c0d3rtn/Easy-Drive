"""Google OAuth 2.0 (installed-app flow with PKCE) and DPAPI-protected token storage.

DriveFlow never sees a Google password. The OAuth client id/secret are supplied by the user
(environment, ``.env`` or ``client_secret.json`` in the app data folder) and are never bundled.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import threading
from pathlib import Path
from typing import Any

import requests
from google.auth.exceptions import RefreshError, TransportError
from google.auth.transport.requests import AuthorizedSession, Request
from google.oauth2.credentials import Credentials

from app.database.models import Account
from app.database.repository import Repository
from app.utils.errors import AuthConfigError, AuthExpiredError, DriveFlowError, NetworkError
from app.utils.paths import app_data_dir
from app.utils.security import protect, unprotect

logger = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/drive",
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
]
AUTH_URI = "https://accounts.google.com/o/oauth2/auth"
TOKEN_URI = "https://oauth2.googleapis.com/token"  # noqa: S105 - public endpoint URL
USERINFO = "https://openidconnect.googleapis.com/v1/userinfo"


def client_secret_path() -> Path:
    return app_data_dir() / "client_secret.json"


def load_client_config() -> dict[str, Any] | None:
    """OAuth client config from env vars or client_secret.json; None when not configured."""
    cid, secret = os.environ.get("DRIVEFLOW_CLIENT_ID"), os.environ.get("DRIVEFLOW_CLIENT_SECRET")
    if cid and secret:
        return {
            "installed": {
                "client_id": cid,
                "client_secret": secret,
                "auth_uri": AUTH_URI,
                "token_uri": TOKEN_URI,
                "redirect_uris": ["http://localhost"],
            }
        }
    path = client_secret_path()
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if "installed" in data and data["installed"].get("client_id"):
                return dict(data)
        except (OSError, ValueError):
            logger.warning("client_secret.json is unreadable")
    return None


def import_client_secret(src: str | Path) -> None:
    """Validate and copy a downloaded OAuth 'Desktop app' client file into the app data folder."""
    try:
        data = json.loads(Path(src).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise AuthConfigError("That file isn't valid JSON.", detail=str(exc)) from exc
    inst = data.get("installed")
    if not inst or not inst.get("client_id") or not inst.get("client_secret"):
        raise AuthConfigError(
            "This isn't a Desktop-app OAuth client file. In Google Cloud Console create an "
            "'OAuth client ID' of type 'Desktop app' and download its JSON."
        )
    shutil.copyfile(src, client_secret_path())


def save_client_credentials(client_id: str, client_secret: str) -> None:
    """Store a manually entered OAuth client ID/secret (no JSON file needed)."""
    cid, secret = client_id.strip(), client_secret.strip()
    if not cid or not secret:
        raise AuthConfigError("Enter both the Client ID and the Client secret.")
    if not cid.endswith(".apps.googleusercontent.com"):
        raise AuthConfigError(
            "That doesn't look like a Google Client ID. It ends with .apps.googleusercontent.com."
        )
    data = {
        "installed": {
            "client_id": cid,
            "client_secret": secret,
            "auth_uri": AUTH_URI,
            "token_uri": TOKEN_URI,
            "redirect_uris": ["http://localhost"],
        }
    }
    client_secret_path().write_text(json.dumps(data), encoding="utf-8")


class AuthManager:
    def __init__(self, repo: Repository) -> None:
        self.repo = repo
        self._sessions: dict[int, AuthorizedSession] = {}
        self._lock = threading.Lock()

    # ---- configuration ---------------------------------------------------------
    def is_configured(self) -> bool:
        return load_client_config() is not None

    # ---- sign in ---------------------------------------------------------------
    def add_account(self, *, timeout: int = 240, open_browser: bool = True) -> Account:
        """Run the browser consent flow (blocking: call from a worker thread)."""
        config = load_client_config()
        if config is None:
            raise AuthConfigError(
                "Google sign-in isn't configured yet. Add your OAuth client file in Accounts."
            )
        from google_auth_oauthlib.flow import InstalledAppFlow

        flow = InstalledAppFlow.from_client_config(config, SCOPES)
        try:
            creds = flow.run_local_server(
                host="localhost",
                port=0,
                open_browser=open_browser,
                timeout_seconds=timeout,
                authorization_prompt_message="",
                success_message=("DriveFlow is connected. You can close this tab and return to the app."),
            )
        except Exception as exc:  # oauthlib raises a variety of types (timeouts, access_denied)
            raise DriveFlowError("Sign-in was cancelled or timed out.", detail=str(exc)) from exc
        info = self._userinfo(creds)
        email = info.get("email")
        if not email:
            raise DriveFlowError("Google did not return an email address for this account.")
        blob = protect(creds.to_json().encode("utf-8"))
        account = self.repo.add_account(email, info.get("name", ""), blob)
        with self._lock:
            self._sessions.pop(account.id, None)
        return account

    @staticmethod
    def _userinfo(creds: Credentials) -> dict[str, Any]:
        try:
            resp = AuthorizedSession(creds).get(USERINFO, timeout=20)
            resp.raise_for_status()
            return dict(resp.json())
        except requests.RequestException as exc:
            raise NetworkError("Couldn't reach Google to finish sign-in.", detail=str(exc)) from exc

    # ---- credentials -----------------------------------------------------------
    def credentials_for(self, account_id: int) -> Credentials:
        account = self.repo.get_account(account_id)
        if account is None:
            raise AuthExpiredError("This account was removed. Choose another account.")
        try:
            info = json.loads(unprotect(account.token_blob).decode("utf-8"))
        except (OSError, ValueError, RuntimeError) as exc:
            raise AuthExpiredError(
                "Stored credentials can't be read. Reconnect this account.", detail=type(exc).__name__
            ) from exc
        creds = Credentials.from_authorized_user_info(info, SCOPES)
        return creds

    def session_for(self, account_id: int) -> AuthorizedSession:
        with self._lock:
            existing = self._sessions.get(account_id)
            if existing is not None:
                return existing
            session = AuthorizedSession(self.credentials_for(account_id))
            self._sessions[account_id] = session
            return session

    def refresh(self, account_id: int) -> None:
        """Force a token refresh; persist the result. Raises AuthExpiredError if revoked."""
        creds = self.credentials_for(account_id)
        try:
            creds.refresh(Request())
        except RefreshError as exc:
            raise AuthExpiredError(
                "Google no longer accepts this sign-in. Reconnect the account.", detail=str(exc)
            ) from exc
        except TransportError as exc:
            raise NetworkError("Couldn't reach Google to refresh sign-in.", detail=str(exc)) from exc
        self.repo.update_account_token(account_id, protect(creds.to_json().encode("utf-8")))
        with self._lock:
            self._sessions[account_id] = AuthorizedSession(creds)

    def remove_account(self, account_id: int) -> None:
        """Revoke the refresh token at Google (best effort) and forget the account."""
        try:
            creds = self.credentials_for(account_id)
            token = creds.refresh_token or creds.token
            if token:
                requests.post("https://oauth2.googleapis.com/revoke", params={"token": token}, timeout=10)
        except (DriveFlowError, requests.RequestException):
            logger.info("Token revocation skipped for account %s", account_id)
        with self._lock:
            self._sessions.pop(account_id, None)
        self.repo.remove_account(account_id)
