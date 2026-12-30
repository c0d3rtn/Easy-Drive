"""Builds the global QSS from tokens. Neumorphic surfaces are painted; QSS covers standard widgets."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPalette, QPen, QPixmap

from app.utils.paths import app_data_dir

from .tokens import FONT_FAMILY, FS_BODY, FS_CAPTION, ThemeTokens


def _glyph(path: Path, kind: str, color: str, size: int = 16) -> None:
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor(color), 2.6 if kind != "dot" else 1)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    s = size * 2
    if kind == "check":
        p.drawPolyline(
            [QPointF(s * 0.24, s * 0.52), QPointF(s * 0.43, s * 0.70), QPointF(s * 0.76, s * 0.32)]
        )
    elif kind == "down":
        p.drawPolyline(
            [QPointF(s * 0.28, s * 0.40), QPointF(s * 0.50, s * 0.62), QPointF(s * 0.72, s * 0.40)]
        )
    elif kind == "up":
        p.drawPolyline(
            [QPointF(s * 0.28, s * 0.62), QPointF(s * 0.50, s * 0.40), QPointF(s * 0.72, s * 0.62)]
        )
    elif kind == "dash":
        p.drawLine(QPointF(s * 0.28, s * 0.5), QPointF(s * 0.72, s * 0.5))
    p.end()
    pm.save(str(path))


def _assets(t: ThemeTokens) -> dict[str, str]:
    _asset_dir = app_data_dir() / "cache" / "theme"
    _asset_dir.mkdir(parents=True, exist_ok=True)
    out: dict[str, str] = {}
    spec = {
        "check": ("check", t.on_accent),
        "dash": ("dash", t.on_accent),
        "down": ("down", t.text_secondary),
        "up": ("up", t.text_secondary),
    }
    for name, (kind, color) in spec.items():
        path = _asset_dir / f"{t.name}_{name}.png"
        _glyph(path, kind, color)
        out[name] = path.as_posix()
    return out


def build_font() -> QFont:
    """Application font. Set once, not through a ``*`` rule, which makes every restyle slow."""
    font = QFont()
    font.setFamilies([name.strip() for name in FONT_FAMILY.split(",")])
    font.setPixelSize(FS_BODY)
    font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    return font


def build_palette(t: ThemeTokens) -> QPalette:
    """Default colours. A palette swaps in milliseconds; a ``QWidget`` stylesheet rule does not."""
    pal = QPalette()
    role = QPalette.ColorRole
    for r, color in (
        (role.Window, t.window_background),
        (role.WindowText, t.text_primary),
        (role.Base, t.surface_raised),
        (role.Text, t.text_primary),
        (role.Button, t.surface_raised),
        (role.ButtonText, t.text_primary),
        (role.ToolTipBase, t.surface_raised),
        (role.ToolTipText, t.text_primary),
        (role.PlaceholderText, t.text_secondary),
        (role.Highlight, t.accent_primary),
        (role.HighlightedText, t.on_accent),
    ):
        pal.setColor(r, QColor(color))
    for r in (role.WindowText, role.Text, role.ButtonText):
        pal.setColor(QPalette.ColorGroup.Disabled, r, QColor(t.text_disabled))
    return pal


def build_stylesheet(t: ThemeTokens) -> str:
    a = _assets(t)
    return f"""
QMainWindow, QDialog, QMessageBox {{ background: {t.window_background}; }}
QDialog#NeuDialog {{ background: transparent; }}
QLabel[role="titlebar"] {{ font-size: 19px; font-weight: 700; color: {t.text_primary if t.is_dark else t.accent_primary}; }}
QWidget#Page, QStackedWidget, QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; }}
QLabel {{ background: transparent; }}
QLabel[role="title"] {{ font-size: 28px; font-weight: 700; }}
QLabel[role="h2"] {{ font-size: 15px; font-weight: 600; }}
QLabel[role="subtitle"] {{ font-size: 16px; font-weight: 600; }}
QLabel[role="secondary"] {{ color: {t.text_secondary}; }}
QLabel[role="caption"] {{ color: {t.text_secondary}; font-size: {FS_CAPTION}px; }}
QLabel[role="section"] {{ color: {t.text_secondary}; font-size: {FS_CAPTION}px; font-weight: 600; }}
QLabel[role="stat"] {{ font-size: 22px; font-weight: 600; }}
QLabel[role="error"] {{ color: {t.error}; }}
QToolTip {{
    background: {t.surface_raised}; color: {t.text_primary};
    border: 1px solid {t.border_subtle}; border-radius: 9px; padding: 5px 9px;
}}

QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit, QTextEdit {{
    background: {t.surface_inset if t.is_dark else t.surface_raised}; border: 1px solid {t.border_subtle}; border-radius: 12px;
    padding: 8px 12px; color: {t.text_primary};
    selection-background-color: {t.accent_primary}; selection-color: {t.on_accent};
}}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus,
QPlainTextEdit:focus, QTextEdit:focus {{ border: 1px solid {t.focus_ring}; }}
QLineEdit:disabled, QSpinBox:disabled, QComboBox:disabled {{ color: {t.text_disabled}; }}
QComboBox {{ padding-right: 28px; min-height: 20px; }}
QComboBox::drop-down {{ border: none; width: 28px; }}
QComboBox::down-arrow {{ image: url({a["down"]}); width: 16px; height: 16px; }}
QComboBox QAbstractItemView {{
    background: {t.surface_raised}; border: 1px solid {t.border_subtle}; border-radius: 12px;
    padding: 4px; selection-background-color: {t.surface_inset}; selection-color: {t.text_primary};
    outline: none;
}}
QSpinBox::up-button, QSpinBox::down-button {{ width: 20px; border: none; background: transparent; }}
QSpinBox::up-arrow {{ image: url({a["up"]}); width: 12px; height: 12px; }}
QSpinBox::down-arrow {{ image: url({a["down"]}); width: 12px; height: 12px; }}

QMenu {{
    background: {t.surface_raised}; border: 1px solid {t.border_subtle}; border-radius: 12px;
    padding: 4px;
}}
QMenu::item {{ padding: 7px 16px; border-radius: 4px; margin: 1px 2px; }}
QMenu::item:selected {{ background: {t.surface_inset}; }}
QMenu::separator {{ height: 1px; background: {t.border_subtle}; margin: 6px 8px; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px 1px; }}
QScrollBar::handle:vertical {{ background: {t.text_disabled}; border-radius: 3px; min-height: 36px; margin: 0 2px; }}
QScrollBar::handle:vertical:hover {{ background: {t.text_secondary}; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 1px 2px; }}
QScrollBar::handle:horizontal {{ background: {t.text_disabled}; border-radius: 3px; min-width: 36px; margin: 2px 0; }}
QScrollBar::handle:horizontal:hover {{ background: {t.text_secondary}; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{
    background: none; border: none; height: 0; width: 0; }}

QTreeWidget, QTreeView, QTableWidget, QTableView, QListWidget, QListView {{
    background: {t.surface_raised}; border: 1px solid {t.border_subtle}; border-radius: 18px; padding: 6px;
    alternate-background-color: transparent; gridline-color: transparent;
    selection-background-color: transparent; show-decoration-selected: 0; outline: none;
}}
QTreeView::item, QListView::item, QTableView::item {{ padding: 5px 4px; border-radius: 4px; }}
QTreeView::item:hover, QListView::item:hover, QTableView::item:hover {{
    background: {t.surface_inset}; }}
QTreeView::item:selected, QListView::item:selected, QTableView::item:selected {{
    background: {t.accent_soft}; color: {t.text_primary}; }}
QHeaderView {{ background: transparent; }}
QHeaderView::section {{
    background: transparent; color: {t.text_secondary}; border: none;
    border-bottom: 1px solid {t.border_subtle}; padding: 8px 10px; font-size: {FS_CAPTION}px;
    font-weight: 600;
}}
QTableCornerButton::section {{ background: transparent; border: none; }}

QCheckBox {{ spacing: 10px; background: transparent; }}
QCheckBox::indicator, QTreeView::indicator {{
    width: 16px; height: 16px; border-radius: 4px; background: {t.surface_raised};
    border: 1px solid {t.border_subtle}; }}
QCheckBox::indicator:hover, QTreeView::indicator:hover {{ border: 1px solid {t.accent_primary}; }}
QCheckBox::indicator:checked, QTreeView::indicator:checked {{
    background: {t.accent_primary}; border: 1px solid {t.accent_primary}; image: url({a["check"]}); }}
QCheckBox::indicator:indeterminate, QTreeView::indicator:indeterminate {{
    background: {t.accent_primary}; border: 1px solid {t.accent_primary}; image: url({a["dash"]}); }}
QCheckBox:focus {{ color: {t.text_primary}; }}
QCheckBox::indicator:focus {{ border: 2px solid {t.focus_ring}; }}

QToolButton {{ background: transparent; border: none; }}
QSplitter::handle {{ background: transparent; }}
QProgressBar {{ background: {t.surface_inset}; border: none; border-radius: 4px; height: 8px;
    text-align: center; color: transparent; }}
QProgressBar::chunk {{ background: {t.accent_primary}; border-radius: 4px; }}
"""
