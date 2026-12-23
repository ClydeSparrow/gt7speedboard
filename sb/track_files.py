"""Where the track files are. Their names are the track names, some with settings after a '!'."""

from __future__ import annotations

import platform
import sys
import unicodedata
from pathlib import Path

TRACK_SUFFIX = ".gt7track"


def track_folder() -> Path | None:
    folder = Path("./tracks")
    if folder.is_dir():
        return folder
    if platform.system() == "Darwin":
        return Path(sys.argv[0]).parent / "../Resources/tracks"
    return None


def find_track_file(name: str) -> Path | None:
    folder = track_folder()
    if folder is None:
        return None
    wanted = unicodedata.normalize("NFC", name)
    return next((path for path in folder.glob(f"*{TRACK_SUFFIX}") if _track_name(path) == wanted), None)


def _track_name(path: Path) -> str:
    return unicodedata.normalize("NFC", path.name.removesuffix(TRACK_SUFFIX).split("!")[0])
