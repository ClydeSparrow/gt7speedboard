import queue
from pathlib import Path

import pytest

from sb import gt7telemetryreceiver
from sb.gt7telemetryreceiver import GT7TelemetryReceiver

CONSOLE_IP = "192.0.2.1"
PACKET = (Path(__file__).parent / "fixtures" / "tilde_corner.gt7lap").read_bytes()[:344]


class ConsoleComingOnline:
    """Socket to a console that cannot be reached at first and then sends one packet"""

    def __init__(self, receiver: GT7TelemetryReceiver, failing_heartbeats: int) -> None:
        self.receiver = receiver
        self.failing_heartbeats = failing_heartbeats

    def bind(self, address: tuple[str, int]) -> None: ...
    def settimeout(self, seconds: float) -> None: ...
    def close(self) -> None: ...

    def sendto(self, data: bytes, address: tuple[str, int]) -> None:
        if self.failing_heartbeats > 0:
            self.failing_heartbeats -= 1
            raise OSError(65, "No route to host")

    def recvfrom(self, size: int) -> tuple[bytes, tuple[str, int]]:
        if self.failing_heartbeats > 0:
            raise TimeoutError("timed out")
        self.receiver.running = False
        return PACKET, (CONSOLE_IP, 33739)


@pytest.mark.parametrize("failing_heartbeats", [
    pytest.param(1, id="unreachable at start"),
    pytest.param(3, id="unreachable while waiting"),
])
def test_should_receive_again_after_the_console_was_unreachable(
    monkeypatch: pytest.MonkeyPatch, failing_heartbeats: int,
) -> None:
    receiver = GT7TelemetryReceiver(CONSOLE_IP)
    received: queue.Queue = queue.Queue()
    receiver.setQueue(received)
    monkeypatch.setattr(gt7telemetryreceiver.socket, "socket",
                        lambda *args: ConsoleComingOnline(receiver, failing_heartbeats))

    receiver.runTelemetryReceiver()

    assert received.get_nowait()[1] == PACKET
