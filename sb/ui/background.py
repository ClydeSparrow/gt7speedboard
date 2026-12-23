"""One worker thread for reading and writing laps. Results come back in the thread that calls deliver()."""

from __future__ import annotations

import gc
import logging
from collections import deque
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor

logger = logging.getLogger(__name__)


def skip_in_garbage_collection() -> None:
    """Laps are never garbage while they are listed. Looking through them stops the app for up to 2 s."""
    gc.freeze()


class Background:
    """Runs the work in the order it was submitted"""

    def __init__(self) -> None:
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="laps")
        self._pending: deque[tuple[Future, Callable | None]] = deque()

    def submit[Result](self, work: Callable[[], Result], on_done: Callable[[Result], None] | None = None) -> None:
        self._pending.append((self._executor.submit(work), on_done))

    def deliver(self) -> None:
        while self._pending and self._pending[0][0].done():
            future, on_done = self._pending.popleft()
            error = future.exception()
            if error is not None:
                logger.error("Work in the background failed", exc_info=error)
            elif on_done is not None:
                on_done(future.result())

    def close(self) -> None:
        """Waits for everything that was submitted, so that no lap is lost"""
        self._executor.shutdown(wait=True)
