import subprocess
from pathlib import Path

import pytest

from packages.protocols.v1 import Batch


def test_firmware_envelope(tmp_path):
    binary = tmp_path / "encoder"
    subprocess.run(
        [
            "cc",
            "-std=gnu11",
            "-Wall",
            "-Werror",
            str(Path(__file__).with_name("encoder.c")),
            "-o",
            str(binary),
        ],
        check=True,
    )
    data, stop = map(
        Batch.model_validate_json, subprocess.check_output([binary]).splitlines()
    )
    assert len(data.notifications) == 64
    assert data.notifications[0].native_counter == 65534
    assert data.notifications[0].payload_hex == "fffe" + "00" * 18
    assert data.timestamp(data.notifications[0]).microsecond == 123456
    assert data.notifications[-1].sequence == 63
    assert data.session_id == stop.session_id and data.batch_id != stop.batch_id
    assert stop.final and stop.notifications == [] and stop.batch_index == 1


@pytest.mark.parametrize("name", ["portal", "continuity"])
def test_firmware_helpers(tmp_path, name):
    binary = tmp_path / name
    subprocess.run(
        [
            "cc",
            "-std=c11",
            "-Wall",
            "-Werror",
            str(Path(__file__).with_name(name + ".c")),
            "-o",
            str(binary),
        ],
        check=True,
    )
    subprocess.run([binary], check=True)
