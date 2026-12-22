from collections.abc import Iterator

from sb.crypt import MAGIC, PACKET_SIZE_A, PACKET_SIZE_TILDE, salsa20_dec

PACKET_SIZES = (PACKET_SIZE_A, PACKET_SIZE_TILDE)
PLAIN_MAGIC = MAGIC.to_bytes(4, 'little')


class CorruptTelemetryError(ValueError):
    pass


def iterPackets(data: bytes) -> Iterator[tuple[bytes, bytes]]:
    """Yield (stored packet, decrypted packet) for data that may mix packet sizes and unencrypted packets."""
    start = 0
    size = PACKET_SIZE_A
    while start < len(data):
        raw, plain = _readPacket(data, start, size)
        yield raw, plain
        size = len(raw)
        start += size


def _readPacket(data: bytes, start: int, likelySize: int) -> tuple[bytes, bytes]:
    isPlain = data.startswith(PLAIN_MAGIC, start)
    for size in sorted(PACKET_SIZES, key=lambda s: s != likelySize):
        raw = data[start:start + size]
        if len(raw) < size:
            continue
        if isPlain:
            if _isPacketBoundary(data, start + size):
                return raw, raw
        elif plain := salsa20_dec(raw):
            return raw, plain
    raise CorruptTelemetryError(f"Corrupt or truncated telemetry packet at byte {start} of {len(data)}")


def _isPacketBoundary(data: bytes, position: int) -> bool:
    """Unencrypted packets don't reveal their size, so check that the file ends or a packet starts here."""
    if position == len(data) or data.startswith(PLAIN_MAGIC, position):
        return True
    return any(salsa20_dec(data[position:position + size]) for size in PACKET_SIZES)
