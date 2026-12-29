"""Assistant identity is independent of the model and saved wake phrase."""

import re

_ADDRESS = re.compile(r"^(?:hey[, ]+)?(?:athena|jarvis)[, ]+", re.IGNORECASE)


def without_address(text):
    """Strip a direct address for command matching only, never from saved text."""
    return _ADDRESS.sub("", text)
