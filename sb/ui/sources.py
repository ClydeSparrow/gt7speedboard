"""Where the telemetry comes from: a console in the network, or a recorded file."""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Protocol

from sb.gt7telemetryreceiver import GT7TelemetryReceiver
from sb.packets import CorruptTelemetryError, iterPackets
from sb.race.config import RaceConfig

# A longer pause between two calls, for example a blocked window, is not caught up
MAX_REPLAY_STEP_S = 0.1
JOIN_TIMEOUT_S = 0.1

logger = logging.getLogger(__name__)
type Packet = tuple[bytes, bytes]  # decrypted, as received


class PacketSource(Protocol):
    is_recording: bool
    is_live: bool
    name: str

    def take(self) -> Iterator[Packet]:
        """Everything that has arrived since the last call"""

    def start_recording(self, directory: Path) -> None: ...
    def stop_recording(self) -> None: ...
    def close(self) -> None: ...


class LiveSource:
    is_live = True

    def __init__(self, ip: str) -> None:
        self.name = ip
        self.is_recording = False
        self._queue: queue.SimpleQueue[Packet] = queue.SimpleQueue()
        self._receiver = GT7TelemetryReceiver(ip)
        self._receiver.setQueue(self._queue)
        self._thread = threading.Thread(target=self._receiver.runTelemetryReceiver, name="receiver")
        self._thread.start()

    def take(self) -> Iterator[Packet]:
        while not self._queue.empty():
            yield self._queue.get()

    def start_recording(self, directory: Path) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        self._receiver.startRecording(f"{directory}/")
        self.is_recording = True

    def stop_recording(self) -> None:
        self._receiver.stopRecording()
        self.is_recording = False

    def close(self) -> None:
        while self._thread.is_alive():
            self._receiver.running = False  # again, because the thread sets it when it starts
            self._thread.join(JOIN_TIMEOUT_S)
        if self._receiver.record is not None:
            self._receiver.record.close()


class ReplaySource:
    is_live = False
    is_recording = False

    def __init__(self, path: Path, speed: float = 1, clock: Callable[[], float] = time.monotonic) -> None:
        self.name = path.name
        self._packets = iterPackets(path.read_bytes())
        self._packets_per_second = speed * RaceConfig.psFPS
        self._clock = clock
        self._last_call: float | None = None
        self._due = 0.0

    def take(self) -> Iterator[Packet]:
        now = self._clock()
        elapsed = min(now - self._last_call, MAX_REPLAY_STEP_S) if self._last_call is not None else 0
        self._last_call = now
        self._due += elapsed * self._packets_per_second
        while self._due >= 1:
            self._due -= 1
            try:
                raw, plain = next(self._packets)
            except StopIteration:
                return
            except CorruptTelemetryError as error:
                logger.warning("The replay of %s ends early: %s", self.name, error)
                return
            yield plain, raw

    def start_recording(self, directory: Path) -> None: ...
    def stop_recording(self) -> None: ...
    def close(self) -> None: ...
