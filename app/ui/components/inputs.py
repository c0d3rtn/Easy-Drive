"""Text inputs with built-in Fluent icons: SearchInput and LinkInput."""

from __future__ import annotations

from PySide6.QtGui import QAction, QGuiApplication
from PySide6.QtWidgets import QLineEdit, QWidget

from app.themes.theme_manager import ThemeManager
from app.ui.icons import icon


class _IconLineEdit(QLineEdit):
    """QLineEdit with themed leading/trailing icon actions that re-tint on theme change."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._actions: list[tuple[QAction, str]] = []
        ThemeManager.instance().theme_changed.connect(self._retint)

    def _add(self, name: str, position: QLineEdit.ActionPosition, tooltip: str = "") -> QAction:
        act = QAction(self)
        if tooltip:
            act.setToolTip(tooltip)
        self.addAction(act, position)
        self._actions.append((act, name))
        self._retint()
        return act

    def _retint(self, *_: object) -> None:
        color = ThemeManager.instance().tokens.text_secondary
        for act, name in self._actions:
            act.setIcon(icon(name, color, 16))


class SearchInput(_IconLineEdit):
    def __init__(self, placeholder: str = "Search", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setPlaceholderText(placeholder)
        self.setAccessibleName(placeholder)
        self.setClearButtonEnabled(True)
        self._add("search", QLineEdit.ActionPosition.LeadingPosition)


class LinkInput(_IconLineEdit):
    """Link field with a Paste action that reads the clipboard."""

    def __init__(self, placeholder: str = "Paste a Google Drive link", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setPlaceholderText(placeholder)
        self.setAccessibleName("Google Drive link")
        self.setMinimumHeight(44)
        self.setClearButtonEnabled(True)
        self._add("link", QLineEdit.ActionPosition.LeadingPosition)
        paste = self._add("paste", QLineEdit.ActionPosition.TrailingPosition, "Paste from clipboard")
        paste.triggered.connect(self.paste_from_clipboard)

    def paste_from_clipboard(self) -> None:
        text = QGuiApplication.clipboard().text().strip()
        if text:
            self.setText(text)
            self.setFocus()
