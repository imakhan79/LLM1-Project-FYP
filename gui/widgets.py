"""Small reusable widgets."""

from __future__ import annotations

import unicodedata
from typing import Callable, Sequence

import numpy as np
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView, QFrame, QHBoxLayout, QHeaderView, QLabel, QPushButton, QStyledItemDelegate,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from gui.context import AppContext


def label(text: str = "", name: str = "", wrap: bool = True) -> QLabel:
    """Create a plain-text label, so meeting content is never treated as HTML."""
    widget = QLabel(text)
    widget.setTextFormat(Qt.PlainText)
    widget.setObjectName(name)
    widget.setWordWrap(wrap)
    return widget


def button(text: str, action: Callable[[], object]) -> QPushButton:
    """Create a button that calls action without arguments."""
    widget = QPushButton(text)
    widget.setCursor(Qt.PointingHandCursor)
    widget.clicked.connect(lambda _checked=False: action())
    return widget


def row(*widgets: QWidget | None) -> QHBoxLayout:
    """Lay out widgets horizontally. None adds flexible space."""
    layout = QHBoxLayout()
    for widget in widgets:
        layout.addStretch() if widget is None else layout.addWidget(widget)
    return layout


def card() -> tuple[QFrame, QVBoxLayout]:
    """Create a rounded panel."""
    frame = QFrame(objectName="card")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(16, 14, 16, 14)
    return frame, layout


def is_rtl(text: str) -> bool:
    """Return True if the first letter belongs to a right-to-left script."""
    for character in text:
        kind = unicodedata.bidirectional(character)
        if kind in {"R", "AL"}:
            return True
        if kind == "L":
            return False
    return False


class BidiDelegate(QStyledItemDelegate):
    """Lay out text that starts in Urdu script from right to left.

    Without this, mixed Urdu-English sentences appear in the wrong word order.
    """

    def initStyleOption(self, option, index) -> None:
        """Choose the direction for each cell."""
        super().initStyleOption(option, index)
        if is_rtl(option.text):
            option.direction = Qt.RightToLeft
            option.displayAlignment = Qt.AlignRight | Qt.AlignAbsolute | Qt.AlignVCenter


def cell(text: object, editable: bool = False) -> QTableWidgetItem:
    """Create a table cell."""
    item = QTableWidgetItem(str(text))
    if not editable:
        item.setFlags(item.flags() & ~Qt.ItemIsEditable)
    return item


def table(headers: Sequence[str], stretch: int) -> QTableWidget:
    """Create a table that selects whole rows and stretches one column."""
    widget = QTableWidget(0, len(headers))
    widget.setHorizontalHeaderLabels(headers)
    widget.verticalHeader().hide()
    widget.setShowGrid(False)
    widget.setItemDelegate(BidiDelegate(widget))
    widget.setWordWrap(True)
    widget.setSelectionBehavior(QAbstractItemView.SelectRows)
    widget.setSelectionMode(QAbstractItemView.SingleSelection)
    widget.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
    widget.horizontalHeader().setSectionResizeMode(stretch, QHeaderView.Stretch)
    widget.verticalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
    return widget


def fill(widget: QTableWidget, rows: Sequence[Sequence[object]]) -> None:
    """Replace all rows with read-only text."""
    widget.setRowCount(len(rows))
    for r, values in enumerate(rows):
        for c, value in enumerate(values):
            widget.setItem(r, c, cell(value))


class Page(QWidget):
    """Base screen with a title and a main layout."""

    def __init__(self, context: AppContext, title: str, subtitle: str = "") -> None:
        super().__init__(objectName="page")
        self.setAttribute(Qt.WA_StyledBackground)
        self.context = context
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(24, 20, 24, 20)
        self.body.setSpacing(12)
        self.body.addWidget(label(title, "title"))
        if subtitle:
            self.body.addWidget(label(subtitle, "muted"))

    def refresh(self) -> None:
        """Update from the context. Called when shown and when data changes."""


class Waveform(QWidget):
    """Draw recent samples as minimum and maximum lines."""

    def __init__(self) -> None:
        super().__init__()
        self.setMinimumHeight(140)
        self._samples = np.zeros(0)

    def set_samples(self, samples: np.ndarray) -> None:
        """Show new samples."""
        self._samples = samples
        self.update()

    def paintEvent(self, event) -> None:
        """Draw one vertical line for each pixel column."""
        painter = QPainter(self)
        middle = self.height() / 2
        painter.setPen(QPen(self.palette().highlight().color(), 1))
        painter.drawLine(QPointF(0, middle), QPointF(self.width(), middle))
        if self._samples.size < self.width():
            return
        for x, part in enumerate(np.array_split(self._samples, self.width())):
            painter.drawLine(QPointF(x, middle * (1 - min(1.0, part.max()))),
                             QPointF(x, middle * (1 - max(-1.0, part.min()))))
