"""Build a WhatsApp link. The user attaches the PDF and sends it manually."""

from __future__ import annotations

import re
from urllib.parse import quote


def normalize_phone(text: str) -> str:
    """Return international digits. Pakistani 03xx numbers get the 92 prefix."""
    digits = re.sub(r"[\s()+-]", "", text)
    if digits.startswith("00"):
        digits = digits[2:]
    elif re.fullmatch(r"03\d{9}", digits):
        digits = "92" + digits[1:]
    if not re.fullmatch(r"[1-9]\d{7,14}", digits):
        raise ValueError(f"Invalid phone number: {text}")
    return digits


def whatsapp_link(phone: str) -> str:
    """Create a link whose message contains no meeting content."""
    message = "The approved meeting minutes are in the attached PDF."
    return f"https://wa.me/{normalize_phone(phone)}?text={quote(message)}"
