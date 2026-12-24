"""What the command and its two windows tell each other: small files in a folder of their own."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

# The command's: {"seq": n, "left": [area, where the window was then], "right": [...]}, or {"close": true}.
LAYOUT = "layout.json"
# The right window's: what is on its screen, for the left one.
SHARED = "screen.json"
SETTINGS = "settings.json"


def leave(path: Path, value: Any) -> bool:
    """Writes ``value`` in one piece. The one reading it now can be in the way: then the next one goes through."""
    part = path.with_suffix(".part")
    try:
        part.write_text(json.dumps(value), encoding="utf-8")
        os.replace(part, path)
    except OSError:
        return False
    return True


def left_there(path: Path) -> Any | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
