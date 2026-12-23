"""SpeedBoard for GT7, the new app. Run `uv run python speedboard.py`."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from PyQt6.QtWidgets import QApplication
from wakepy import keep

from sb.helpers import loadCarIds
from sb.ui.app import Folders, MainWindow
from sb.ui.settings import APPLICATION, ORGANISATION, open_settings
from sb.ui.sources import ReplaySource
from sb.ui.voice import SystemVoice


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Dashboard for Gran Turismo 7")
    parser.add_argument("--replay", type=Path, metavar="FILE",
                        help="play a .gt7, .gt7lap or .gt7laps file instead of connecting; its laps are not saved")
    parser.add_argument("--speed", type=float, default=1, metavar="N", help="speed of the replay")
    parser.add_argument("--data", type=Path, metavar="FOLDER",
                        help="keep settings, laps and recordings in this folder instead of the usual places")
    arguments = parser.parse_args()
    if arguments.replay is not None and not arguments.replay.is_file():
        parser.error(f"file not found: {arguments.replay}")
    return arguments


def main() -> int:
    logging.basicConfig(level=logging.INFO)
    arguments = parse_arguments()
    # Without a hook, PyQt ends the program at the first error. A race should go on.
    sys.excepthook = lambda *error: logging.getLogger("speedboard").critical("Unexpected error", exc_info=error)

    app = QApplication(sys.argv[:1])
    app.setOrganizationName(ORGANISATION)
    app.setOrganizationDomain(ORGANISATION)
    app.setApplicationName(APPLICATION)
    loadCarIds()

    replay = ReplaySource(arguments.replay, arguments.speed) if arguments.replay else None
    window = MainWindow(open_settings(arguments.data), Folders.below(arguments.data), replay, voice=SystemVoice.find())
    window.show()
    with keep.presenting():
        return app.exec()


if __name__ == "__main__":
    sys.exit(main())
