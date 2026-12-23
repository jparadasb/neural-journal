import struct
import time
from datetime import UTC, datetime, timedelta
from math import sin, tau
from uuid import UUID, uuid4

import httpx

from packages.protocols.v1 import Batch, Notification, Source


class Synthetic(Source):
    def __init__(self, seconds=10, realtime=True):
        self.seconds = seconds
        self.realtime = realtime

    def batches(self):
        session, segment = uuid4(), uuid4()
        start = datetime.now(UTC)
        origin = time.monotonic()
        for second in range(self.seconds):
            items = []
            for group, (rate, channels, freq) in enumerate(
                [(256, 4, 10), (64, 3, 1.2), (52, 3, 0.5), (52, 3, 0.25)], 1
            ):
                for i in range(rate):
                    seq = second * rate + i
                    values = [
                        sin(tau * freq * seq / rate + j * 0.3) for j in range(channels)
                    ]
                    items.append(
                        Notification(
                            characteristic=UUID(int=group),
                            sequence=seq,
                            monotonic_us=seq * 1000000 // rate,
                            payload_hex=struct.pack(
                                "<" + "f" * channels, *values
                            ).hex(),
                        )
                    )
            if self.realtime:
                time.sleep(max(0, origin + second + 1 - time.monotonic()))
            yield Batch(
                schema_version=1,
                source="synthetic",
                gateway_id="simulator",
                device_id="synthetic-1",
                session_id=session,
                segment_id=segment,
                segment_index=0,
                batch_id=uuid4(),
                batch_index=second,
                monotonic_us=(second + 1) * 1000000,
                utc=start + timedelta(seconds=second + 1),
                dropped=0,
                final=second + 1 == self.seconds,
                notifications=sorted(items, key=lambda n: n.monotonic_us),
            )


def deliver(client, batch):
    delay = 1
    while True:
        try:
            response = client.post(
                "/v1/batches",
                content=batch.model_dump_json(),
                headers={"Content-Type": "application/json"},
            )
            if response.status_code < 500 and response.status_code != 429:
                response.raise_for_status()
                if response.json()["batch_id"] != str(batch.batch_id):
                    raise RuntimeError("Unexpected acknowledgment")
                return
        except httpx.TransportError:
            pass
        time.sleep(delay)
        delay = min(30, delay * 2)
