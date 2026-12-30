"""Table row painting: hover highlight, hairline separators and status pills (presentation only)."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QModelIndex, QObject, QPersistentModelIndex, QRectF, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem, QTableWidget

from app.ui.widgets.neu import tokens

_STATUS_TOKEN = {"completed": "success", "failed": "error", "cancelled": "text_disabled"}


class RowDelegate(QStyledItemDelegate):
    def __init__(self, table: QTableWidget, status_column: int) -> None:
        super().__init__(table)
        self._table, self._status_column, self._hover_row = table, status_column, -1
        table.setMouseTracking(True)
        table.entered.connect(self._entered)
        table.viewport().installEventFilter(self)
        table.verticalHeader().setDefaultSectionSize(46)

    def _entered(self, index: QModelIndex) -> None:
        self._hover_row = index.row()
        self._table.viewport().update()

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.Leave:
            self._hover_row = -1
            self._table.viewport().update()
        return False

    def paint(
        self, p: QPainter, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex
    ) -> None:
        t = tokens()
        rect = option.rect  # type: ignore[attr-defined]
        selected = bool(option.state & QStyle.StateFlag.State_Selected)  # type: ignore[attr-defined]
        p.save()
        if selected or index.row() == self._hover_row:
            p.fillRect(rect, QColor(t.accent_soft if selected else t.surface_inset))
        p.setPen(QColor(t.border_subtle))
        p.drawLine(rect.bottomLeft(), rect.bottomRight())
        text = str(index.data() or "")
        inner = QRectF(rect).adjusted(10, 0, -10, 0)
        if index.column() == self._status_column:
            tint = QColor(getattr(t, _STATUS_TOKEN.get(text.lower(), "text_secondary")))
            fm = p.fontMetrics()
            pill = QRectF(inner.left(), inner.center().y() - 12, fm.horizontalAdvance(text) + 34, 24)
            fill = QColor(tint)
            fill.setAlphaF(0.18)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(fill)
            p.drawRoundedRect(pill, 12, 12)
            p.setBrush(tint)
            p.drawEllipse(QRectF(pill.left() + 10, pill.center().y() - 3.5, 7, 7))
            p.setPen(QColor(t.text_primary))
            p.drawText(pill.adjusted(23, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, text)
        else:
            align = index.data(Qt.ItemDataRole.TextAlignmentRole) or (
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            )
            p.setPen(QColor(t.text_primary if index.column() == 0 else t.text_secondary))
            shown = p.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, int(inner.width()))
            p.drawText(inner, int(align), shown)
        p.restore()

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex):  # type: ignore[no-untyped-def]
        size = super().sizeHint(option, index)
        size.setWidth(size.width() + (44 if index.column() == self._status_column else 8))
        size.setHeight(46)
        return size
