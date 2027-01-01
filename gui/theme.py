"""Colors, style sheet and icons."""

from __future__ import annotations

from string import Template

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtWidgets import QApplication

THEMES = {
    "light": dict(window="#f1f5f9", card="#ffffff", text="#0f172a", muted="#64748b",
                  border="#cbd5e1", accent="#4f46e5", hover="#4338ca", side="#1e1b4b",
                  selected="#e0e7ff", mark="#fde68a", error="#b91c1c"),
    "dark": dict(window="#0f172a", card="#1e293b", text="#f1f5f9", muted="#94a3b8",
                 border="#475569", accent="#6366f1", hover="#818cf8", side="#020617",
                 selected="#3730a3", mark="#854d0e", error="#dc2626"),
}

_STYLE = Template("""
* { font-family: "Segoe UI"; font-size: 10pt; }
QWidget { color: $text; }
QMainWindow, QDialog, QMessageBox, #page { background: $window; }
#title { font-size: 18pt; font-weight: 600; }
#heading { font-size: 12pt; font-weight: 600; }
#muted { color: $muted; }
#number { font-size: 20pt; font-weight: 700; color: $accent; }
#card { background: $card; border: 1px solid $border; border-radius: 12px; }
#sidebar { background: $side; border: none; outline: 0; padding: 8px; }
#sidebar::item { color: #e2e8f0; padding: 9px; border-radius: 8px; }
#sidebar::item:selected { background: $accent; color: white; }
#brand { background: $side; color: white; font-size: 15pt; font-weight: 700; padding: 16px; }
#notice { background: $accent; color: white; padding: 8px; border-radius: 8px; }
#notice[error="true"] { background: $error; }
QPushButton { background: $accent; color: white; border: none; border-radius: 8px;
  padding: 8px 14px; }
QPushButton:hover { background: $hover; }
QPushButton:disabled { background: $border; color: $muted; }
QLineEdit, QPlainTextEdit, QTextBrowser, QTableWidget,
QTreeWidget, QTabWidget::pane { background: $card; border: 1px solid $border;
  border-radius: 8px; padding: 4px; selection-background-color: $selected;
  selection-color: $text; }
QComboBox QAbstractItemView { background: $card; color: $text; }
QHeaderView::section { background: $window; border: none; padding: 6px; font-weight: 600; }
QTableCornerButton::section { background: $window; border: none; }
QTabBar::tab { padding: 7px 12px; background: $window; }
QTabBar::tab:selected { color: $accent; font-weight: 600; }
QProgressBar { border: 1px solid $border; border-radius: 6px; text-align: center;
  background: $card; max-height: 16px; }
QProgressBar::chunk { background: $accent; border-radius: 5px; }
QScrollArea { border: none; background: transparent; }
""")


def apply_theme(app: QApplication, name: str) -> dict[str, str]:
    """Apply a theme and return its colors."""
    theme = THEMES.get(name, THEMES["light"])
    app.setStyle("Fusion")
    palette = QPalette()
    for role, color in (
        (QPalette.Window, "window"), (QPalette.Base, "card"), (QPalette.Button, "card"),
        (QPalette.Text, "text"), (QPalette.WindowText, "text"), (QPalette.ButtonText, "text"),
        (QPalette.PlaceholderText, "muted"), (QPalette.Highlight, "accent"),
        (QPalette.Link, "accent"), (QPalette.AlternateBase, "window"),
    ):
        palette.setColor(role, QColor(theme[color]))
    app.setPalette(palette)
    app.setStyleSheet(_STYLE.substitute(theme))
    return theme


def icon(code: int, color: str = "#e2e8f0") -> QIcon:
    """Draw an icon from the font that ships with Windows 10 and 11."""
    pixmap = QPixmap(32, 32)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    font = QFont("Segoe MDL2 Assets")
    font.setPixelSize(24)
    painter.setFont(font)
    painter.setPen(QColor(color))
    painter.drawText(QRect(0, 0, 32, 32), Qt.AlignCenter, chr(code))
    painter.end()
    return QIcon(pixmap)
