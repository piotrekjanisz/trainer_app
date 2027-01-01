"""The Bluetooth Heart Rate Service: what a heart-rate strap sends."""

HEART_RATE_SERVICE = "0000180d-0000-1000-8000-00805f9b34fb"
HEART_RATE_MEASUREMENT = "00002a37-0000-1000-8000-00805f9b34fb"


def parse_heart_rate(data: bytes) -> int | None:
    """Beats per minute, or None while a strap able to sense skin contact has none."""
    flags = data[0]
    if flags & 0b110 == 0b100:
        return None
    size = 2 if flags & 1 else 1
    return int.from_bytes(data[1 : 1 + size], "little")
