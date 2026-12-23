import itertools
from datetime import UTC, datetime
from uuid import uuid4

from packages.protocols.v1 import Batch
from services.signal_processing.timeline import Timeline
from tools.simulator import Synthetic


def muse(segment, packets, index=0):
    """packets: (counter, arrival in microseconds) for one EEG channel."""
    return Batch(
        schema_version=1,
        source="muse_ble",
        gateway_id="esp32-s3",
        device_id="muse-local",
        session_id=uuid4(),
        segment_id=segment,
        segment_index=0,
        batch_id=uuid4(),
        batch_index=index,
        monotonic_us=packets[-1][1],
        utc=datetime(2026, 1, 1, tzinfo=UTC),
        dropped=0,
        notifications=[
            {
                "characteristic": "273e0003-4c4d-454d-96be-f03bac821358",
                "sequence": i,
                "monotonic_us": at,
                "payload_hex": f"{counter:04x}" + "800801" * 6,
            }
            for i, (counter, at) in enumerate(packets)
        ],
    )


def ends(packets):
    return [p.end_us for p in packets]


def test_bursts_become_even_samples_across_wrap():
    # Two packets arrive together, as in one BLE connection event.
    period = 12e6 / 256
    arrivals = [(65534, 100_000), (65535, 190_000), (0, 193_750), (1, 240_625)]
    packets, skipped = Timeline().add(muse(uuid4(), arrivals))
    assert skipped == 0
    steps = [b - a for a, b in zip(ends(packets), ends(packets)[1:])]
    assert all(abs(s - period) < 1 for s in steps)
    assert all(p.end_us <= p.arrival_us + 1 for p in packets)
    times = [t for p in packets for t in p.times()]
    assert all(abs(b - a - 1e6 / 256) < 1 for a, b in itertools.pairwise(times))


def test_lost_packets_leave_a_hole_and_reset_does_not_jump():
    segment, clock = uuid4(), Timeline()
    first, _ = clock.add(muse(segment, [(10, 1_000_000), (14, 1_187_500)]))
    assert abs(first[1].end_us - first[0].end_us - 187_500) < 1
    # The counter restarts. The estimate stays near the arrival time.
    fresh, _ = clock.add(muse(segment, [(14, 1_187_500), (3, 1_234_375)], 1))
    assert abs(fresh[1].end_us - fresh[1].arrival_us) < 100_000


def test_unknown_packets_are_counted_not_fatal():
    batch = muse(uuid4(), [(1, 50_000)])
    batch.notifications[0].payload_hex = "00"
    assert Timeline().add(batch) == ([], 1)


def test_synthetic_streams():
    packets, skipped = Timeline().add(next(Synthetic(1, False).batches()))
    assert skipped == 0
    names = {name for p in packets for name in p.channels}
    assert len(names) == 13 and "gyro_z" in names
