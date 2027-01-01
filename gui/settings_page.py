"""Preferences and system check."""

from __future__ import annotations

from PySide6.QtWidgets import QComboBox, QFormLayout

from gui.context import AppContext
from gui.widgets import Page, button, card, fill, label, row, table
from scripts.diagnose import CheckResult, Status, collect_results


class SettingsPage(Page):
    """Theme, configuration status and diagnostics."""

    def __init__(self, context: AppContext) -> None:
        super().__init__(context, "Settings", "Keys are stored in .env.local and are never "
                         "shown here. Restart the app after changing that file.")
        frame, layout = card()
        self.theme, self.model = QComboBox(), QComboBox()
        self.theme.addItems(["light", "dark"])
        self.theme.setCurrentText(str(context.preferences.value("theme", "light")))
        self.theme.currentTextChanged.connect(self._set_theme)
        self.model.addItems(["base", "small", "medium"])
        self.model.setCurrentText(str(context.preferences.value("whisper_model", "small")))
        self.model.currentTextChanged.connect(
            lambda name: context.preferences.setValue("whisper_model", name))
        settings = context.settings
        form = QFormLayout()
        form.addRow("Theme", self.theme)
        form.addRow("Default Whisper model (after restart)", self.model)
        for name, value in (
            ("Whisper device", settings.whisper_device),
            ("Supabase", "configured" if settings.has_supabase else "not configured"),
            ("Claude API", f"configured, {settings.claude_model}" if settings.has_claude
             else "not configured"),
            ("Ollama", f"configured, {settings.ollama_model}" if settings.has_ollama
             else "not configured"),
            ("Local data", str(context.root)),
        ):
            form.addRow(name, label(value))
        layout.addLayout(form)
        layout.addLayout(row(button("Open data folder",
                                    lambda: context.open_external(context.root)), None))
        self.body.addWidget(frame)
        self.body.addLayout(row(button("Run system check", self.diagnose), None))
        self.results = table(["Check", "Status", "Details"], 2)
        self.body.addWidget(self.results, 1)

    def _set_theme(self, name: str) -> None:
        self.context.preferences.setValue("theme", name)
        self.context.theme_changed.emit(name)

    def diagnose(self) -> None:
        """Run the same checks as scripts.diagnose."""
        self.context.run(
            "Checking the system", lambda _: collect_results(),
            self._show_results)

    def _show_results(self, results: list[CheckResult]) -> None:
        """Show problems first, because the table is longer than the screen."""
        order = [Status.FAIL, Status.WARN, Status.OK]
        results = sorted(results, key=lambda r: order.index(r.status))
        fill(self.results, [[r.name, r.status.value, r.detail] for r in results])
