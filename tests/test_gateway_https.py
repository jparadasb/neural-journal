import os
import ssl
from pathlib import Path

import httpx
import pytest

from tools.simulator import Synthetic


@pytest.mark.skipif(
    "INGEST_IP" not in os.environ, reason="requires the gateway TLS service"
)
def test_tls_boundary():
    # Deliberately never send a synthetic sample marked as real.
    url = "https://" + os.environ["INGEST_IP"] + ":8443"
    with httpx.Client(
        base_url=url,
        trust_env=False,
        verify=ssl.create_default_context(cafile=".private/tls/ca.pem"),
    ) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/v1/sessions").status_code == 404
        routes = client.get("/openapi.json").json()["paths"]
        assert set(routes) == {"/health", "/v1/batches", "/v1/gateway"}
        batch = next(Synthetic(1, False).batches()).model_dump(mode="json")
        assert client.post("/v1/batches", json=batch).status_code in (401, 403)
        real = Path(".private/tls/gateway.env").read_text().strip().split("=", 1)[1]
        for key in (real, os.environ["GATEWAY_TOKEN"]):
            r = client.post(
                "/v1/batches", json=batch, headers={"Authorization": "Bearer " + key}
            )
            assert r.status_code == 403
