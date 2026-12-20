"""Isolated example of a browser handoff. No extension or network access."""


def complete(received, expected, verified):
    """Complete only for a positive expected count, all files and a verified receipt."""
    return expected > 0 and received == expected and verified is True
