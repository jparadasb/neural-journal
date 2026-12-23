import csv
import json
import os

import httpx
import pytest

from tools.simulator import Synthetic

pytestmark = pytest.mark.skipif(
    "ADMIN_TOKEN" not in os.environ, reason="needs running Compose API"
)


def auth(name):
    return {"Authorization": "Bearer " + os.environ[name + "_TOKEN"]}


def test_live_history_and_export():
    first, second = Synthetic(2, False).batches()
    url = f"/v1/sessions/{first.session_id}"
    with httpx.Client(
        base_url="http://127.0.0.1:8080", trust_env=False, timeout=15
    ) as c:
        for path in ("/v1/live", "/v1/overview", url + "/signals", url + "/export.csv"):
            assert c.get(path).status_code in (401, 403)
            assert c.get(path, headers=auth("GATEWAY")).status_code == 403
        assert c.get(url + "/signals", headers=auth("ADMIN")).status_code == 404

        def send(batch):
            r = c.post(
                "/v1/batches",
                json=batch.model_dump(mode="json"),
                headers=auth("GATEWAY"),
            )
            r.raise_for_status()

        try:
            with c.stream("GET", "/v1/live", headers=auth("ADMIN")) as live:
                lines = live.iter_lines()
                assert next(lines) == ": listening"
                # A repeated upload is stored and announced once.
                for batch in (first, first, second):
                    send(batch)
                seen = []
                while len(seen) < 2:
                    line = next(lines)
                    if line.startswith("data: "):
                        item = json.loads(line[6:])
                        if item["session"] == str(first.session_id):
                            seen.append(item)
            assert [b["index"] for b in seen] == [0, 1]
            assert len(seen[0]["channels"]["TP9"]["v"]) == 256
            stored = c.get(url + "/signals", headers=auth("ADMIN")).json()
            assert [b["channels"] for b in stored] == [b["channels"] for b in seen]
            page = c.get(url + "/signals?offset=1&limit=1", headers=auth("ADMIN"))
            assert [b["index"] for b in page.json()] == [1]
            text = c.get(url + "/export.csv", headers=auth("ADMIN")).text
            rows = list(csv.DictReader(text.splitlines()))
            assert len(rows) == 2 * (256 * 4 + 64 * 3 + 52 * 6)
            assert {r["source"] for r in rows} == {"synthetic"}
            mine = next(
                s
                for s in c.get("/v1/overview", headers=auth("ADMIN")).json()
                if s["id"] == str(first.session_id)
            )
            assert (mine["batches"], mine["closed"]) == (2, True)
        finally:
            c.delete(url, headers=auth("ADMIN"))
