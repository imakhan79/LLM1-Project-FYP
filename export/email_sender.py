"""Prepare an email draft. This module never sends anything."""

from __future__ import annotations

import re
from email.message import EmailMessage
from email.policy import SMTP
from pathlib import Path
from typing import Sequence

_ADDRESS = re.compile(r"[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+")


def is_email(text: str) -> bool:
    """Return True if the text looks like one email address."""
    return bool(_ADDRESS.fullmatch(text))


def prepare_email(title: str, recipients: Sequence[str], pdf: Path, destination: Path) -> Path:
    """Write an unsent .eml draft with the PDF attached, for the user to send."""
    if not recipients or not all(is_email(recipient) for recipient in recipients):
        raise ValueError("Enter at least one valid email address.")
    message = EmailMessage(policy=SMTP)
    message["To"] = ", ".join(recipients)
    message["Subject"] = f"Meeting minutes: {' '.join(title.split())}"
    message["X-Unsent"] = "1"  # Outlook opens the file as an editable draft.
    message.set_content("Please find the approved meeting minutes attached.\n")
    message.add_attachment(
        pdf.read_bytes(), maintype="application", subtype="pdf", filename="meeting_minutes.pdf"
    )
    destination.write_bytes(message.as_bytes())
    return destination
