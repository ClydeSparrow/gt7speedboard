"""Speaks through the voice of macOS, on the sound output that is selected there."""

from __future__ import annotations

import logging
import shutil
import subprocess

SAY = "say"
WORDS_PER_MINUTE = 210

logger = logging.getLogger(__name__)


class SystemVoice:
    """Does not wait for the sentence to end"""

    def __init__(self, command: str) -> None:
        self._command = command
        self._process: subprocess.Popen | None = None

    @classmethod
    def find(cls) -> SystemVoice | None:
        command = shutil.which(SAY)
        return cls(command) if command else None

    @property
    def is_speaking(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def speak(self, text: str) -> None:
        self.stop()
        try:
            self._process = subprocess.Popen(
                [self._command, "-r", str(WORDS_PER_MINUTE), text],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            logger.exception("Cannot speak")

    def stop(self) -> None:
        if self.is_speaking:
            self._process.terminate()
            self._process.wait()
