"""Theme selection (light / dark), persistence and global stylesheet application."""

from __future__ import annotations

from typing import ClassVar

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication, QWidget
from shiboken6 import isValid

from .dark import DARK
from .light import LIGHT
from .stylesheet import build_font, build_palette, build_stylesheet
from .tokens import ThemeTokens

MODES = ("light", "dark")


class ThemeManager(QObject):
    """Singleton holding the active tokens. Widgets connect to :attr:`theme_changed`."""

    theme_changed = Signal(object)  # ThemeTokens
    mode_changed = Signal(str)
    about_to_change = Signal()

    _instance: ClassVar[ThemeManager | None] = None

    @classmethod
    def instance(cls) -> ThemeManager:
        if cls._instance is None:
            cls._instance = ThemeManager()
        return cls._instance

    def __init__(self) -> None:
        super().__init__()
        self._mode = "light"
        self._tokens: ThemeTokens = LIGHT
        self._target: QWidget | None = None

    @property
    def tokens(self) -> ThemeTokens:
        return self._tokens

    @property
    def mode(self) -> str:
        return self._mode

    def set_target(self, widget: QWidget) -> None:
        """Scope the stylesheet to the main window: restyling it is several times faster than
        restyling the whole application. Child widgets and dialogs inherit it."""
        self._target = widget
        app = QApplication.instance()
        if isinstance(app, QApplication):
            app.setStyleSheet("")
        widget.setStyleSheet(build_stylesheet(self._tokens))

    def _resolve(self, mode: str) -> ThemeTokens:
        return DARK if mode == "dark" else LIGHT

    def set_mode(self, mode: str, *, apply: bool = True) -> None:
        if mode == "system":  # value saved by earlier versions; there is no system theme any more
            mode = "light"
        if mode not in MODES:
            raise ValueError(f"Unknown theme mode: {mode}")
        if apply:
            self.about_to_change.emit()
        self._mode = mode
        self.mode_changed.emit(mode)
        if apply:
            self.apply()

    def apply(self) -> None:
        """Resolve the mode, rebuild the stylesheet and notify widgets (instant, no restart)."""
        self._tokens = self._resolve(self._mode)
        app = QApplication.instance()
        if isinstance(app, QApplication):
            font = build_font()
            if app.font() != font:
                app.setFont(font)
            app.setPalette(build_palette(self._tokens))
            sheet = build_stylesheet(self._tokens)
            if self._target is not None and isValid(self._target):
                self._target.setStyleSheet(sheet)
            else:
                app.setStyleSheet(sheet)
        self.theme_changed.emit(self._tokens)
