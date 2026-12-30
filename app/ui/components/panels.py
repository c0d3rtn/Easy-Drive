"""SettingsPanel: a titled card whose rows are 'label + hint on the left, control on the right'."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from app.themes.tokens import RADIUS_SURFACE
from app.ui.widgets.neu import NeuSurface, make_label


def setting_row(title: str, hint: str, control: QWidget) -> QWidget:
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 6, 0, 6)
    lay.setSpacing(18)
    col = QVBoxLayout()
    col.setSpacing(2)
    col.addWidget(make_label(title))
    if hint:
        col.addWidget(make_label(hint, "caption", wrap=True))
    lay.addLayout(col, 1)
    lay.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight)
    return w


class SettingsPanel(NeuSurface):
    def __init__(self, title: str, parent: QWidget | None = None) -> None:
        super().__init__("raised", radius=RADIUS_SURFACE, margin=6, padding=16, parent=parent)
        self.box = QVBoxLayout(self)
        self.box.setSpacing(4)
        self.title_label = make_label(title, "subtitle")
        self.box.addWidget(self.title_label)

    def add_row(self, title: str, hint: str, control: QWidget) -> QWidget:
        row = setting_row(title, hint, control)
        self.box.addWidget(row)
        return row

    def add_widget(self, w: QWidget) -> None:
        self.box.addWidget(w)
