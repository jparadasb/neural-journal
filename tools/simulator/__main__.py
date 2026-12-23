import os

import httpx

from . import Synthetic, deliver

with httpx.Client(
    base_url=os.getenv("API_URL", "http://127.0.0.1:8080"),
    headers={"Authorization": "Bearer " + os.environ["GATEWAY_TOKEN"]},
    trust_env=False,
) as client:
    for batch in Synthetic(int(os.getenv("SECONDS_TO_RECORD", "10"))).batches():
        deliver(client, batch)
        print("Synthetic batch committed", batch.batch_index, flush=True)
