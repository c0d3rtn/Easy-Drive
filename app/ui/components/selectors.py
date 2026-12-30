"""Destination pickers shared by Home and the transfer pages."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QWidget

from app.database.models import Account
from app.ui.components.buttons import IconButton
from app.ui.widgets.neu import NeuButton, make_label


class AccountSelector(QComboBox):
    """Combo of connected Google accounts (default account preselected)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAccessibleName("Destination Google account")
        self.setMinimumWidth(240)

    def reload(self, accounts: list[Account], preferred_id: int | None = None) -> None:
        current = preferred_id if preferred_id is not None else self.account_id()
        self.blockSignals(True)
        self.clear()
        if not accounts:
            self.addItem("No account connected", None)
        for a in accounts:
            self.addItem(f"{a.display_name or a.email}  ·  {a.email}" if a.display_name else a.email, a.id)
        for i in range(self.count()):
            if self.itemData(i) == current:
                self.setCurrentIndex(i)
                break
        else:
            default = next((i for i, a in enumerate(accounts) if a.is_default), 0)
            self.setCurrentIndex(default)
        self.blockSignals(False)
        self.currentIndexChanged.emit(self.currentIndex())

    def account_id(self) -> int | None:
        data = self.currentData()
        return int(data) if data is not None else None


class FolderSelector(QWidget):
    """Shows a folder path with a Browse button; emits ``browse_requested``."""

    browse_requested = Signal()

    def __init__(self, path: str = "My Drive", button_text: str = "Browse…", parent: QWidget | None = None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        self.path_label = make_label(path, "secondary")
        self.path_label.setMinimumWidth(60)
        self.button = NeuButton(button_text, "folder-open", compact=True)
        self.button.clicked.connect(self.browse_requested)
        lay.addWidget(self.path_label, 1)
        lay.addWidget(self.button)

    def set_path(self, text: str) -> None:
        self.path_label.setText(text)
        self.path_label.setToolTip(text)


__all__ = ["AccountSelector", "FolderSelector", "IconButton"]
