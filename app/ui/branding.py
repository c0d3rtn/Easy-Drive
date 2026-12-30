"""Presentation-only product name. Internal identifiers, paths and keys keep their original names."""

from __future__ import annotations

import re

DISPLAY_NAME = "EasyDrive"
TAGLINE = "Your files, moving effortlessly."
_OLD = re.compile(r"\bDriveFlow\b")


def brand(text: str) -> str:
    """Show the current product name in messages that originate in the (unchanged) core modules."""
    return _OLD.sub(DISPLAY_NAME, text or "")
