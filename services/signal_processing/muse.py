"""Read-only Muse 2 packet interpretation. Never overwrite raw notifications."""

from dataclasses import dataclass
from struct import unpack
from uuid import UUID

from packages.protocols.v1 import Notification

CHANNELS = {
    3: "TP9",
    4: "AF7",
    5: "AF8",
    6: "TP10",
    9: "gyro",
    10: "accel",
    11: "telemetry",
    15: "PPG1",
    16: "PPG2",
    17: "PPG3",
}
CHARACTERISTICS = {
    UUID(f"273e{i:04x}-4c4d-454d-96be-f03bac821358"): name
    for i, name in CHANNELS.items()
}


@dataclass(frozen=True)
class Decoded:
    channel: str
    counter: int | None
    unit: str
    samples: tuple


def decode(notification: Notification) -> Decoded:
    name = CHARACTERISTICS.get(notification.characteristic)
    data = bytes.fromhex(notification.payload_hex)
    if not name or len(data) != 20:
        raise ValueError("Unsupported characteristic or packet length")
    counter = int.from_bytes(data[:2], "big")
    if notification.native_counter not in (None, counter):
        raise ValueError("Native counter mismatch")
    if name == "telemetry":
        return Decoded(
            name, None, "battery_percent", (int.from_bytes(data[2:4], "big") / 512,)
        )
    if name in ("gyro", "accel"):
        samples = tuple(unpack(">hhh", data[i : i + 6]) for i in range(2, 20, 6))
        return Decoded(name, counter, "xyz_counts", samples)
    if name.startswith("PPG"):
        samples = tuple(int.from_bytes(data[i : i + 3], "big") for i in range(2, 20, 3))
        return Decoded(name, counter, "counts", samples)
    packed = int.from_bytes(data[2:], "big")
    return Decoded(
        name,
        counter,
        "uV",
        tuple(
            (((packed >> shift) & 4095) - 2048) * 0.48828125
            for shift in range(132, -1, -12)
        ),
    )
