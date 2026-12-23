import os
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import uuid4

import httpx
import pytest

from tools.simulator import Synthetic, deliver


def test_clock_and_streams():
    b = next(Synthetic(1, False).batches())
    assert len(b.notifications) == 424
    assert b.timestamp(b.notifications[0]) == b.utc - timedelta(seconds=1)
    assert len({n.characteristic for n in b.notifications}) == 4


def test_retry(monkeypatch):
    b = next(Synthetic(1, False).batches())
    calls = []

    def handler(request):
        calls.append(request.content)
        if len(calls) == 1:
            raise httpx.ReadTimeout("lost ack")
        return httpx.Response(200, json={"batch_id": str(b.batch_id)})

    monkeypatch.setattr("time.sleep", lambda seconds: None)
    with httpx.Client(
        base_url="http://test", transport=httpx.MockTransport(handler)
    ) as client:
        deliver(client, b)
    assert calls == [b.model_dump_json().encode()] * 2


@pytest.mark.skipif("ADMIN_TOKEN" not in os.environ, reason="needs running Compose API")
def test_pipeline():
    a, b = Synthetic(2, False).batches()
    p = a.model_dump(mode="json")
    url = f"/v1/sessions/{a.session_id}"
    auth = lambda name: {"Authorization": "Bearer " + os.environ[name + "_TOKEN"]}
    with httpx.Client(base_url="http://127.0.0.1:8080", trust_env=False) as c:

        def send(data):
            return c.post("/v1/batches", json=data, headers=auth("GATEWAY"))

        assert c.post("/v1/batches", json=p).status_code in (401, 403)
        assert send(dict(p, source="muse_ble")).status_code == 403
        bad = send(dict(p, notifications=[{"payload_hex": "secret"}]))
        assert bad.status_code == 422 and "secret" not in bad.text
        assert send(b.model_dump(mode="json")).status_code == 409
        try:
            with ThreadPoolExecutor(4) as pool:
                results = list(pool.map(send, [p] * 4))
            assert all(r.headers["X-Batch-ID"] == p["batch_id"] for r in results)
            assert sorted(r.json()["duplicate"] for r in results) == [
                False,
                True,
                True,
                True,
            ]
            assert send(dict(p, dropped=1)).status_code == 409
            assert send(dict(p, batch_id=str(uuid4()))).status_code == 409
            b.notifications.pop(0)
            result = send(b.model_dump(mode="json")).json()
            assert result["gaps"][0]["first_missing"] == 256
            assert result["gaps"][0]["count"] == 1
            assert send(p).json()["duplicate"]
            path = url + "/batches/0/0"
            assert c.get(path, headers=auth("GATEWAY")).status_code == 403
            assert c.get(path, headers=auth("ADMIN")).json()["batch"] == p
        finally:
            c.delete(url, headers=auth("ADMIN"))
        assert c.get(url + "/batches/0/0", headers=auth("ADMIN")).status_code == 404


@pytest.mark.skipif("ADMIN_TOKEN" not in os.environ, reason="needs running Compose API")
def test_reconnect():
    a, b = Synthetic(2, False).batches()
    b.segment_id = uuid4()
    b.segment_index = 1
    b.batch_index = 0
    b.notifications = a.notifications
    with httpx.Client(base_url="http://127.0.0.1:8080", trust_env=False) as c:
        try:
            for batch in (a, b):
                r = c.post(
                    "/v1/batches",
                    json=batch.model_dump(mode="json"),
                    headers={"Authorization": "Bearer " + os.environ["GATEWAY_TOKEN"]},
                )
                r.raise_for_status()
            assert r.json()["gaps"] == [{"discontinuity": "new segment"}]
        finally:
            c.delete(
                f"/v1/sessions/{a.session_id}",
                headers={"Authorization": "Bearer " + os.environ["ADMIN_TOKEN"]},
            )
