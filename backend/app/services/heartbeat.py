from __future__ import annotations

import sys
import tempfile
import time
from pathlib import Path

LOOPS = ("cards", "reminders", "polling")
FOLDER = Path(tempfile.gettempdir()) / "events-bot"
# a long delivery beats between two messages, silence this long is a stuck loop
SILENCE_SECONDS = 600


def beat(loop: str) -> None:
    FOLDER.mkdir(exist_ok=True)
    (FOLDER / loop).touch()


def is_alive(now: float) -> bool:
    try:
        beats = [(FOLDER / loop).stat().st_mtime for loop in LOOPS]
    except FileNotFoundError:
        return False
    return now - min(beats) < SILENCE_SECONDS


if __name__ == "__main__":
    sys.exit(0 if is_alive(time.time()) else 1)
