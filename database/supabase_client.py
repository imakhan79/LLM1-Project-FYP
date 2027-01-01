"""Create the Supabase client used by the desktop application."""

from __future__ import annotations

import base64
import json

from supabase import Client, create_client

from config.settings import Settings


class DatabaseError(RuntimeError):
    """Raised with a message that is safe to show to the user."""


def is_privileged_key(key: str) -> bool:
    """Return True for secret or service role keys, which bypass Row Level Security."""
    if key.startswith("sb_secret_"):
        return True
    parts = key.split(".")
    if len(parts) != 3:
        return False
    try:
        payload = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)))
    except ValueError:
        return False
    return isinstance(payload, dict) and payload.get("role") == "service_role"


def create_supabase(settings: Settings) -> Client:
    """Create a client, refusing keys that must never be in a desktop app."""
    if not settings.has_supabase:
        raise DatabaseError("Set SUPABASE_URL and SUPABASE_PUBLISHABLE_KEY in .env.local.")
    if is_privileged_key(settings.supabase_publishable_key):
        raise DatabaseError("Use the publishable key, never a service role or secret key.")
    return create_client(settings.supabase_url, settings.supabase_publishable_key)
