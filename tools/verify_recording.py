"""Read back the latest real recording locally. Report counts only."""

import os
from collections import Counter

import httpx

from packages.protocols.v1 import Batch
from services.signal_processing.muse import decode

with httpx.Client(
    base_url="http://127.0.0.1:8080",
    headers={"Authorization": "Bearer " + os.environ["ADMIN_TOKEN"]},
    trust_env=False,
) as client:
    sessions = client.get("/v1/sessions").raise_for_status().json()
    session = next((s for s in sessions if s["source"] == "muse_ble"), None)
    if not session:
        raise SystemExit("No hardware recording yet")
    ordinal = idx = batches = gaps = jumps = 0
    counts = Counter()
    samples = Counter()
    previous = {}
    final = False
    while True:
        response = client.get(f"/v1/sessions/{session['id']}/batches/{ordinal}/{idx}")
        if response.status_code == 404:
            if idx == 0:
                break
            ordinal += 1
            idx = 0
            previous.clear()
            continue
        result = response.raise_for_status().json()
        batch = Batch.model_validate(result["batch"])
        if (
            batch.source != "muse_ble"
            or str(batch.session_id) != session["id"]
            or (batch.segment_index, batch.batch_index) != (ordinal, idx)
        ):
            raise ValueError("Wrong provenance")
        gaps += len(result["gaps"])
        for item in batch.notifications:
            decoded = decode(item)
            name = decoded.channel
            counts[name] += 1
            samples[name] += len(decoded.samples)
            if decoded.counter is not None:
                if name in previous and decoded.counter != (previous[name] + 1) % 65536:
                    jumps += 1
                previous[name] = decoded.counter
        idx += 1
        batches += 1
        final = batch.final
        if final:
            break
    print(
        "Closed",
        session["closed"] and final,
        "batches",
        batches,
        "gap events",
        gaps,
        "candidate counter jumps",
        jumps,
    )
    print("Packets", dict(counts))
    print("Decoded frames", dict(samples))
