"""User registration, login, logout and password reset."""

from __future__ import annotations

import httpx
from supabase import AuthError, Client

from database.supabase_client import DatabaseError


class AuthenticationService:
    """Wrap Supabase Auth. Passwords are never stored or logged."""

    def __init__(self, client: Client) -> None:
        self._client = client

    def register(self, email: str, password: str, full_name: str = "") -> bool:
        """Create an account. Return True if email confirmation is still needed."""
        credentials = {
            "email": email.strip(),
            "password": password,
            "options": {"data": {"full_name": full_name.strip()}},
        }
        response = self._call("Registration failed", self._client.auth.sign_up, credentials)
        return response.session is None

    def login(self, email: str, password: str) -> str:
        """Start a session and return the user id."""
        credentials = {"email": email.strip(), "password": password}
        response = self._call(
            "Login failed", self._client.auth.sign_in_with_password, credentials
        )
        return response.user.id

    def logout(self) -> None:
        """End the session on this computer."""
        self._call("Logout failed", self._client.auth.sign_out, {"scope": "local"})

    def request_password_reset(self, email: str) -> None:
        """Email a password reset message."""
        self._call(
            "Password reset failed", self._client.auth.reset_password_for_email, email.strip()
        )

    @staticmethod
    def _call(message, function, *args):
        try:
            return function(*args)
        except AuthError as error:
            raise DatabaseError(f"{message}: {error.message}") from error
        except httpx.HTTPError as error:
            raise DatabaseError(f"{message}: cannot reach Supabase.") from error
