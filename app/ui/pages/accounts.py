"""Accounts: connect multiple Google accounts via OAuth, set default, refresh, remove."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from app.database.models import Account
from app.services.workers import run_async
from app.ui.dialogs.dialogs import ErrorDialog, OAuthSetupDialog, confirm
from app.ui.pages.base import Page
from app.ui.widgets.neu import (
    EmptyState,
    NeuButton,
    NeuProgressBar,
    NeuSurface,
    Spinner,
    make_label,
    tokens,
)
from app.utils.errors import DriveFlowError
from app.utils.format import fmt_size


class Avatar(QWidget):
    def __init__(self, text: str) -> None:
        super().__init__()
        self._text = (text[:1] or "?").upper()
        self.setFixedSize(44, 44)

    def paintEvent(self, _e) -> None:  # type: ignore[no-untyped-def]
        from app.ui.widgets.painting import accent_gradient

        t = tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(accent_gradient(r, t))
        p.drawEllipse(r)
        f = QFont(self.font())
        f.setPixelSize(18)
        f.setWeight(QFont.Weight.DemiBold)
        p.setFont(f)
        p.setPen(QColor(t.on_accent))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, self._text)


class AccountCard(NeuSurface):
    def __init__(self, page: AccountsPage, account: Account) -> None:
        super().__init__("raised", radius=18, margin=6, padding=12)
        self.page, self.account = page, account
        lay = QHBoxLayout(self)
        lay.setSpacing(14)
        lay.addWidget(Avatar(account.display_name or account.email))
        col = QVBoxLayout()
        col.setSpacing(3)
        top = QHBoxLayout()
        top.setSpacing(10)
        self.email = make_label(account.email, "h2")
        top.addWidget(self.email)
        self.default_tag = make_label("Default", "caption")
        top.addWidget(self.default_tag)
        top.addStretch(1)
        col.addLayout(top)
        self.name = make_label(account.display_name or "Google account", "secondary")
        col.addWidget(self.name)
        self.storage_bar = NeuProgressBar(height=6)
        self.storage_bar.setMaximumWidth(280)
        self.storage_label = make_label("Checking storage…", "caption")
        col.addWidget(self.storage_bar)
        col.addWidget(self.storage_label)
        lay.addLayout(col, 1)
        self.spinner = Spinner(16)
        self.spinner.hide()
        lay.addWidget(self.spinner)
        self.b_default = NeuButton("Set default", "star", compact=True)
        self.b_refresh = NeuButton("", "refresh", "ghost", compact=True)
        self.b_refresh.setToolTip("Refresh sign-in and storage")
        self.b_refresh.setAccessibleName("Refresh sign-in")
        self.b_remove = NeuButton("", "trash", "ghost", compact=True)
        self.b_remove.setToolTip("Remove account")
        self.b_remove.setAccessibleName("Remove account")
        for b in (self.b_default, self.b_refresh, self.b_remove):
            lay.addWidget(b)
        self.b_default.clicked.connect(lambda: page.set_default(account.id))
        self.b_refresh.clicked.connect(lambda: self.reauth())
        self.b_remove.clicked.connect(lambda: page.remove(account))
        # Only once parented: showing a parentless widget opens a window of its own.
        self.default_tag.setVisible(bool(account.is_default))
        self.b_default.setVisible(not account.is_default)
        self.load_storage()

    def load_storage(self) -> None:
        self.spinner.start()
        account_id = self.account.id

        def work() -> dict:  # type: ignore[type-arg]
            return self.page.ctx.client_for(account_id).about()

        def done(info: dict) -> None:  # type: ignore[type-arg]
            self.spinner.stop()
            q = info.get("storageQuota", {})
            usage, limit = int(q.get("usage", 0)), q.get("limit")
            if limit:
                self.storage_bar.set_value(usage / int(limit))
                self.storage_label.setText(f"{fmt_size(usage)} of {fmt_size(int(limit))} used")
            else:
                self.storage_bar.set_value(0.0)
                self.storage_label.setText(f"{fmt_size(usage)} used · unlimited storage")

        def fail(err: DriveFlowError) -> None:
            self.spinner.stop()
            self.storage_label.setText(err.message)

        run_async(work, done, fail)

    def reauth(self) -> None:
        self.spinner.start()
        account_id = self.account.id

        def work() -> None:
            self.page.ctx.auth.refresh(account_id)

        def done(_: object) -> None:
            self.spinner.stop()
            self.page.notify.emit("success", "Sign-in refreshed.", "")
            self.load_storage()

        def fail(err: DriveFlowError) -> None:
            self.spinner.stop()
            self.storage_label.setText(err.message)
            self.page.notify.emit("error", err.message + " Use “Add account” to sign in again.", err.detail)

        run_async(work, done, fail)


class AccountsPage(Page):
    key = "accounts"
    title = "Google accounts"
    subtitle = "Accounts EasyDrive can copy into."

    def __init__(self, ctx, parent=None, embedded: bool = False) -> None:  # type: ignore[no-untyped-def]
        super().__init__(ctx, parent, embedded=embedded)
        self.add_btn = NeuButton("Add account", "account-add", "primary", compact=True)
        self.add_btn.clicked.connect(self.add_account)
        self.header_actions.addWidget(self.add_btn)
        self.note = make_label(
            "Sign-in happens in your browser with Google OAuth. EasyDrive never sees your password, "
            "and tokens are encrypted for your Windows user.",
            "caption",
            wrap=True,
        )
        self.body.addWidget(self.note)
        self.list = QVBoxLayout()
        self.list.setSpacing(2)
        holder = QWidget()
        self.list.setContentsMargins(0, 0, 0, 0)
        holder.setLayout(self.list)
        self.body.addWidget(holder)
        add2 = NeuButton("Connect a Google account", "plus", "primary")
        add2.clicked.connect(self.add_account)
        self.empty = EmptyState(
            "account",
            "No accounts connected",
            "Connect the Google account you want files copied into. "
            "You can add several and choose one per transfer.",
            add2,
        )
        self.empty.setMinimumHeight(190)
        self.body.addWidget(self.empty)
        self.body.addStretch(1)
        self._adding = False

    def refresh(self) -> None:
        while self.list.count():
            taken = self.list.takeAt(0)
            w = taken.widget() if taken is not None else None
            if w is not None:
                w.deleteLater()
        accounts = self.ctx.repo.list_accounts()
        for a in accounts:
            self.list.addWidget(AccountCard(self, a))
        self.empty.setVisible(not accounts)

    def set_default(self, account_id: int) -> None:
        self.ctx.repo.set_default_account(account_id)
        self.ctx.settings.set("default_account_id", account_id)
        self.refresh()

    def remove(self, account: Account) -> None:
        active = [
            j for j in self.ctx.repo.list_jobs(["queued", "running", "paused"]) if j.account_id == account.id
        ]
        extra = f"\n\n{len(active)} unfinished transfer(s) use this account and will fail." if active else ""
        if confirm(
            self.window(),
            "Remove account?",
            f"{account.email} will be signed out of EasyDrive and its access revoked at Google." + extra,
            "Remove",
            danger=True,
        ):

            def removed(_: object) -> None:
                self.refresh()
                self.notify.emit("info", "Account removed.", "")

            def failed(err: DriveFlowError) -> None:
                ErrorDialog(err.message, err.detail, self.window()).exec()

            run_async(lambda: self.ctx.auth.remove_account(account.id), removed, failed)

    def add_account(self) -> None:
        if self._adding:
            return
        if not self.ctx.auth.is_configured() and not OAuthSetupDialog(self.window()).exec():
            return
        self._adding = True
        self.add_btn.setEnabled(False)
        self.notify.emit("info", "Finish signing in in your browser window…", "")

        def work() -> Account:
            return self.ctx.auth.add_account()

        def done(account: Account) -> None:
            self._adding = False
            self.add_btn.setEnabled(True)
            if not int(self.ctx.settings.get("default_account_id")):
                self.ctx.settings.set("default_account_id", account.id)
            self.notify.emit("success", f"Connected {account.email}.", "")
            self.refresh()

        def fail(err: DriveFlowError) -> None:
            self._adding = False
            self.add_btn.setEnabled(True)
            self.notify.emit("error", err.message, err.detail)

        run_async(work, done, fail)
