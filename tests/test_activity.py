import os
from uuid import uuid4

import httpx
import pytest

pytestmark = pytest.mark.skipif(
    "ADMIN_TOKEN" not in os.environ, reason="needs running Compose API"
)


def client(name="ADMIN"):
    return httpx.Client(
        base_url="http://127.0.0.1:8080",
        trust_env=False,
        headers={"Authorization": "Bearer " + os.environ[name + "_TOKEN"]},
    )


def test_activity_roundtrip():
    url = f"/v1/activities/{uuid4()}"
    row = {"kind": "walk", "started": "2026-01-01T10:00:00.123Z", "ended": None}
    point = {"t": 1767261600123, "lat": 10.5, "lon": -20.6, "accuracy": 5}
    chunk = {"points": [point], "motion": [{"t": 1767261600123, "rms": 1.5}]}
    with client() as c, client("GATEWAY") as other:
        assert other.get("/v1/activities").status_code == 403
        assert c.put(url + "/chunks/0", json=chunk).status_code == 404
        try:
            assert c.put(url, json=row).status_code == 204
            for _ in range(2):
                assert c.put(url + "/chunks/0", json=chunk).status_code == 204
            changed = {**chunk, "motion": []}
            assert c.put(url + "/chunks/0", json=changed).status_code == 409
            bad = {**chunk, "points": [{**point, "lat": 91}]}
            assert c.put(url + "/chunks/1", json=bad).status_code == 422
            done = {**row, "ended": "2026-01-01T10:10:00Z"}
            assert c.put(url, json=done).status_code == 204
            assert c.put(url, json=row).status_code == 204
            saved = c.get(url).json()
            assert saved["ended"] and saved["points"][0]["lat"] == 10.5
            assert len(saved["motion"]) == 1
        finally:
            c.delete(url)
        assert c.get(url).status_code == 404


def test_control_and_static_files():
    with client() as c, client("GATEWAY") as gateway:
        name = "simulator"
        order = {"gateway": name, "action": "start"}
        assert gateway.post("/v1/control", json=order).status_code == 403
        assert c.post("/v1/control", json=order | {"action": "rm"}).status_code == 422

        def poll(state="ready=1;streaming=0"):
            r = gateway.get("/v1/gateway", headers={"X-Gateway-State": state})
            assert r.status_code == 200
            return r.headers.get("X-Command")

        poll()
        assert poll() is None
        assert c.post("/v1/control", json=order).status_code == 202
        assert poll("not a state!") is None
        assert [poll(), poll()] == ["start", None]
        row = next(r for r in c.get("/v1/status").json() if r["id"] == name)
        assert row["state"] == {"ready": 1, "streaming": 0} and row["age"] < 5
        assert c.get("/sw.js").headers["content-type"].startswith("text/javascript")
        assert c.get("/app.webmanifest").json()["display"] == "standalone"
        assert c.get("/../main.py").status_code == 404
