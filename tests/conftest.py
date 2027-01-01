"""Test configuration."""

import os

# Run the interface without opening windows.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
