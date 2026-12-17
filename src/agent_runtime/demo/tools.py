"""Demo tools referenced from config/tools.yaml."""

from __future__ import annotations


def word_count(text: str) -> int:
    """Count the words in a piece of text."""
    return len(text.split())


def shout(text: str) -> str:
    """Return the text in upper case. Registered with status: proposed, so never loaded."""
    return text.upper()
