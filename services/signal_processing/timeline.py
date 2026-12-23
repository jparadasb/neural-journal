"""Decode committed batches and estimate sample times. Originals stay untouched.

BLE delivers packets in bursts, so arrival times are not sample times. Samples
are spaced at an assumed rate using the native counter, then anchored to the
earliest recent arrival. The result still includes the minimum BLE latency and
the gateway clock error.
"""

from dataclasses import dataclass
from struct import error as StructError
from struct import unpack

from packages.protocols.v1 import Batch, Notification
from services.signal_processing.muse import decode

# The Muse motion rate is measured by regression on a 12 s recording. The often
# quoted 52 Hz made motion run 5 % too fast. EEG and PPG matched their nominals.
RATES = {"eeg": 256, "ppg": 64, "motion": 49.6}
SYNTHETIC_RATES = {"eeg": 256, "ppg": 64, "motion": 52}
SYNTHETIC = {
    1: ("eeg", ("TP9", "AF7", "AF8", "TP10")),
    2: ("ppg", ("PPG1", "PPG2", "PPG3")),
    3: ("motion", ("accel_x", "accel_y", "accel_z")),
    4: ("motion", ("gyro_x", "gyro_y", "gyro_z")),
}
# Lets the anchor follow a device clock up to 0.2 % slower than assumed.
DRIFT = 2e-3
RESYNC_US = 2_000_000


@dataclass
class Packet:
    stream: str
    sequence: int
    counter: int | None
    unit: str
    arrival_us: float
    period_us: float
    channels: dict[str, tuple]
    end_us: float = 0

    def times(self):
        """Estimated UTC of each sample in microseconds since the epoch."""
        count = len(next(iter(self.channels.values())))
        return [self.end_us - (count - 1 - i) * self.period_us for i in range(count)]


def interpret(source: str, n: Notification, arrival_us: float) -> Packet:
    rates = RATES
    if source == "synthetic":
        rates = SYNTHETIC_RATES
        kind, names = SYNTHETIC[n.characteristic.int]
        values = unpack("<" + "f" * len(names), bytes.fromhex(n.payload_hex))
        channels = {name: (value,) for name, value in zip(names, values)}
        stream, counter, unit = names[0], None, "synthetic"
    else:
        d = decode(n)
        stream, counter, unit = d.channel, d.counter, d.unit
        if stream in ("gyro", "accel"):
            kind = "motion"
            channels = {f"{stream}_{a}": v for a, v in zip("xyz", zip(*d.samples))}
        else:
            kind = "ppg" if stream.startswith("PPG") else "eeg"
            channels = {stream: d.samples}
    return Packet(
        stream, n.sequence, counter, unit, arrival_us, 1e6 / rates[kind], channels
    )


class Timeline:
    """Feed batches in order. Keeps one clock per segment and stream."""

    def __init__(self):
        self.clocks = {}

    def add(self, batch: Batch) -> tuple[list[Packet], int]:
        packets, skipped, streams = [], 0, {}
        anchor = batch.utc.timestamp() * 1e6 - batch.monotonic_us
        for n in batch.notifications:
            try:
                p = interpret(batch.source, n, anchor + n.monotonic_us)
            except (ValueError, KeyError, StructError):
                skipped += 1
                continue
            packets.append(p)
            streams.setdefault(p.stream, []).append(p)
        for name, items in streams.items():
            if name == "telemetry":
                for p in items:
                    p.end_us = p.arrival_us
                continue
            self._place((batch.segment_id, name), items)
        return packets, skipped

    def _place(self, key, items):
        last, position, offset = self.clocks.get(key, (items[0], 0.0, None))
        placed = []
        for p in items:
            span = len(next(iter(p.channels.values()))) * p.period_us
            elapsed = p.arrival_us - last.arrival_us
            if p is not last:
                if p.counter is None:
                    steps = p.sequence - last.sequence
                else:
                    steps = (p.counter - last.counter) % 65536
                # A restarted counter must not throw the clock minutes away.
                if abs(steps * span - elapsed) > RESYNC_US:
                    steps = max(1, round(elapsed / span))
                position += steps * span
            placed.append(position)
            last = p
        lowest = min(p.arrival_us - at for p, at in zip(items, placed))
        if offset is not None:
            grown = offset + DRIFT * (last.arrival_us - self.clocks[key][0].arrival_us)
            if lowest - grown < RESYNC_US:
                lowest = min(lowest, grown)
        for p, at in zip(items, placed):
            p.end_us = lowest + at
        self.clocks[key] = (last, position, lowest)
