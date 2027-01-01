"""Keyword dictionary manager."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QComboBox, QDoubleSpinBox, QFileDialog

from database.keywords import KeywordRepository
from dictionary.matcher import (
    CATEGORIES, DictionaryError, Keyword, load_dictionary, parse_dictionary, save_dictionary,
)
from dictionary.normalizer import normalize_text
from gui.context import AppContext
from gui.widgets import Page, button, cell, label, row, table
from services.meeting_service import parse_names


class DictionaryPage(Page):
    """Edit, import, export and synchronize keywords."""

    def __init__(self, context: AppContext) -> None:
        super().__init__(context, "Keyword dictionary", "Separate spellings with commas. A match "
                         "shows that a word was spoken. It does not prove a decision.")
        self.table = table(["Keyword", "Standard name", "Spellings", "Category"], 2)
        self.table.itemChanged.connect(lambda _: self._set_dirty(True))
        self.threshold = QDoubleSpinBox(minimum=60, maximum=100, suffix=" %")
        self.threshold.setValue(context.threshold)
        self.threshold.valueChanged.connect(
            lambda value: context.preferences.setValue("threshold", value))
        self.state = label("", "muted", wrap=False)
        self.body.addLayout(row(label("Fuzzy match threshold", wrap=False), self.threshold,
                                None, self.state))
        self.body.addWidget(self.table)
        self.body.addLayout(row(
            button("Add", self.add), button("Remove", self.remove),
            button("Save", self.save), button("Discard changes", self.reload), None))
        self.body.addLayout(row(
            button("Import JSON", self.import_file), button("Export JSON", self.export_file),
            button("Upload to Supabase", self.upload),
            button("Download from Supabase", self.download), None))
        self.dirty = False
        context.dictionary_changed.connect(self.reload)
        self.reload()

    def _set_dirty(self, dirty: bool) -> None:
        self.dirty = dirty
        self.state.setText("Unsaved changes" if dirty else f"{self.table.rowCount()} keywords")

    def _show(self, keywords: list[Keyword]) -> None:
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        for keyword in keywords:
            self._append(keyword)
        self.table.blockSignals(False)

    def _append(self, keyword: Keyword) -> None:
        index = self.table.rowCount()
        self.table.insertRow(index)
        spellings = ", ".join(a for a in keyword.aliases if a != keyword.key)
        for column, value in enumerate((keyword.key, keyword.canonical, spellings)):
            self.table.setItem(index, column, cell(value, editable=True))
        category = QComboBox()
        category.addItems(sorted(CATEGORIES))
        category.setCurrentText(keyword.category)
        category.currentTextChanged.connect(lambda _: self._set_dirty(True))
        self.table.setCellWidget(index, 3, category)

    def reload(self) -> None:
        """Show the saved dictionary."""
        self._show(self.context.keywords)
        self._set_dirty(False)

    def collect(self) -> list[Keyword]:
        """Validate the table."""
        data: dict[str, dict] = {}
        for index in range(self.table.rowCount()):
            key, canonical, aliases = (
                self.table.item(index, column).text().strip() for column in range(3))
            if not normalize_text(key):
                raise DictionaryError(f"Row {index + 1} needs a keyword.")
            if key in data:
                raise DictionaryError(f"'{key}' is listed twice.")
            data[key] = {"canonical": canonical or key, "aliases": parse_names(aliases),
                         "category": self.table.cellWidget(index, 3).currentText()}
        return parse_dictionary(data)

    def add(self) -> None:
        """Add an empty row."""
        self._append(Keyword("", "", (), "general"))
        self._set_dirty(True)
        self.table.scrollToBottom()
        self.table.editItem(self.table.item(self.table.rowCount() - 1, 0))

    def remove(self) -> None:
        """Remove the selected row. Nothing is final until Save."""
        if self.table.currentRow() < 0:
            self.context.notify("Select a keyword first.", True)
            return
        self.table.removeRow(self.table.currentRow())
        self._set_dirty(True)

    def save(self) -> bool:
        """Save the table for future transcripts and summaries."""
        if not self.context.idle():
            return False
        saved = self.context.attempt(lambda: self.context.set_keywords(self.collect()))
        if saved:
            self.context.notify("Dictionary saved.")
        return saved

    def import_file(self) -> None:
        """Load a JSON file into the table for review."""
        name, _ = QFileDialog.getOpenFileName(self, "Import", "", "JSON (*.json)")
        if name:
            self.context.attempt(lambda: self._review(load_dictionary(Path(name))))

    def _review(self, keywords: list[Keyword]) -> None:
        self._show(keywords)
        self._set_dirty(True)
        self.context.notify("Review the keywords, then click Save to replace your dictionary.")

    def export_file(self) -> None:
        """Save the table to a JSON file."""
        name, _ = QFileDialog.getSaveFileName(self, "Export", "keywords.json", "JSON (*.json)")
        if name and self.context.attempt(lambda: save_dictionary(self.collect(), Path(name))):
            self.context.notify("Dictionary exported.")

    def upload(self) -> None:
        """Replace the Supabase dictionary with the saved one."""
        if not self.context.require_user():
            return
        if self.dirty:
            self.context.notify("Save or discard your changes first.", True)
        elif self.context.confirm(self, "Upload", "Replace your dictionary in Supabase?"):
            keywords = list(self.context.keywords)
            self.context.run(
                "Uploading dictionary",
                lambda _: KeywordRepository(self.context.client()).upload(keywords),
                lambda _: self.context.notify("Dictionary uploaded."))

    def download(self) -> None:
        """Load the Supabase dictionary into the table for review."""
        if self.context.require_user():
            def done(keywords: list[Keyword]) -> None:
                if keywords:
                    self._review(keywords)
                else:
                    self.context.notify("Your Supabase dictionary is empty.", True)
            self.context.run("Downloading dictionary",
                             lambda _: KeywordRepository(self.context.client()).download(), done)
