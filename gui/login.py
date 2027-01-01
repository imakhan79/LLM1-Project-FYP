"""Login and registration screen."""

from __future__ import annotations

from PySide6.QtWidgets import QFormLayout, QLineEdit

from database.authentication import AuthenticationService
from gui.context import AppContext
from gui.widgets import Page, button, card, label, row


class LoginPage(Page):
    """Supabase account access. The app also works without an account."""

    def __init__(self, context: AppContext) -> None:
        super().__init__(context, "Account", "Sign in to save meetings to Supabase. "
                         "Everything else works without an account.")
        frame, layout = card()
        frame.setMaximumWidth(560)
        self.status = label("", "heading")
        self.name, self.email, self.password = QLineEdit(), QLineEdit(), QLineEdit()
        self.name.setPlaceholderText("Only needed to register")
        self.password.setEchoMode(QLineEdit.Password)
        self.password.returnPressed.connect(self.login)
        form = QFormLayout()
        form.addRow("Full name", self.name)
        form.addRow("Email", self.email)
        form.addRow("Password", self.password)
        self.login_button = button("Log in", self.login)
        self.register_button = button("Register", self.register)
        self.reset_button = button("Email password reset", self.reset)
        self.logout_button = button("Log out", self.logout)
        layout.addWidget(self.status)
        layout.addLayout(form)
        layout.addLayout(row(self.login_button, self.register_button, self.reset_button,
                             self.logout_button, None))
        self.body.addWidget(frame)
        self.body.addStretch()
        context.account_changed.connect(self.refresh)

    def refresh(self) -> None:
        """Show the actions that apply to the current state."""
        user = self.context.user_email
        configured = self.context.settings.has_supabase
        self.status.setText(
            f"Signed in as {user}" if user else
            "Not signed in" if configured else "Supabase is not set up in .env.local"
        )
        for widget in (self.login_button, self.register_button, self.reset_button,
                       self.name, self.email, self.password):
            widget.setEnabled(configured and not user)
        self.logout_button.setEnabled(bool(user))

    def _inputs(self, need_password: bool = True) -> tuple[str, str] | None:
        email, password = self.email.text().strip(), self.password.text()
        if not email or (need_password and not password):
            self.context.notify("Enter your email" + (" and password." if need_password else "."),
                                True)
            return None
        return email, password

    def login(self) -> None:
        """Sign in."""
        if inputs := self._inputs():
            self.context.run(
                "Signing in",
                lambda _: AuthenticationService(self.context.client()).login(*inputs),
                lambda _: self._signed_in(inputs[0]),
            )

    def _signed_in(self, email: str) -> None:
        self.password.clear()
        self.context.set_user(email)
        self.context.notify("Signed in.")

    def register(self) -> None:
        """Create an account."""
        if inputs := self._inputs():
            name = self.name.text()

            def done(pending: bool) -> None:
                if pending:
                    self.password.clear()
                    self.context.notify("Check your email to confirm the account, then log in.")
                else:
                    self._signed_in(inputs[0])

            self.context.run(
                "Registering",
                lambda _: AuthenticationService(self.context.client()).register(*inputs, name),
                done,
            )

    def reset(self) -> None:
        """Request a password reset email."""
        if inputs := self._inputs(need_password=False):
            self.context.run(
                "Requesting password reset",
                lambda _: AuthenticationService(self.context.client())
                .request_password_reset(inputs[0]),
                lambda _: self.context.notify(
                    "If the account exists, a reset email has been requested."),
            )

    def logout(self) -> None:
        """Sign out."""
        self.context.run(
            "Signing out", lambda _: AuthenticationService(self.context.client()).logout(),
            lambda _: self.context.set_user(""),
        )
