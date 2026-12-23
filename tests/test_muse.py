import pytest

from packages.protocols.v1 import Notification
from services.signal_processing.muse import decode


def make(channel, body):
    return Notification(
        characteristic=f"273e{channel:04x}-4c4d-454d-96be-f03bac821358",
        monotonic_us=42,
        sequence=0,
        payload_hex="fffe" + body,
    )


def test_eeg_packing_and_counter():
    raw = make(3, "800801" * 6)
    result = decode(raw)
    assert result.counter == 65534
    assert result.channel == "TP9"
    assert result.samples == (0, 0.48828125) * 6
    assert raw.payload_hex == "fffe" + "800801" * 6
    assert decode(make(6, "000fff" * 6)).samples == (-1000, 999.51171875) * 6


def test_motion_and_optical():
    for i in (9, 10):
        assert decode(make(i, "800000007fff" * 3)).samples == ((-32768, 0, 32767),) * 3
    for i in (15, 16, 17):
        assert decode(make(i, "010203" * 6)).samples == (66051,) * 6
    assert decode(make(11, "6400" + "00" * 16)).samples == (50,)


def test_bad_notification():
    for n in [
        make(3, "00"),
        make(12, "00" * 18),
        make(3, "00" * 18).model_copy(update={"native_counter": 1}),
    ]:
        with pytest.raises(ValueError):
            decode(n)
