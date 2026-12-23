import time
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI
from fastapi.testclient import TestClient

from services.api import access

TOKEN = "t" * 40
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def configure(monkeypatch, **values):
    monkeypatch.setenv("ADMIN_TOKEN", TOKEN)
    for name in ("ACCESS_TEAM_DOMAIN", "ACCESS_AUD", "ACCESS_EMAILS"):
        monkeypatch.setenv(name, values.get(name, ""))
    monkeypatch.setattr(
        jwt.PyJWKClient,
        "get_signing_key_from_jwt",
        lambda self, token: SimpleNamespace(key=KEY.public_key()),
    )
    app = FastAPI()
    admin = access.build()
    app.add_api_route("/x", lambda: 1, methods=["GET", "POST"], dependencies=[admin])
    return TestClient(app)


FULL = {
    "ACCESS_TEAM_DOMAIN": "team.cloudflareaccess.com",
    "ACCESS_AUD": "app",
    "ACCESS_EMAILS": "Me@example.com",
}


def signed(key=KEY, algorithm="RS256", **changes):
    now = int(time.time())
    claims = {
        "iss": "https://team.cloudflareaccess.com",
        "aud": ["app"],
        "email": "me@example.com",
        "iat": now,
        "exp": now + 60,
    } | changes
    return {"Cf-Access-Jwt-Assertion": jwt.encode(claims, key, algorithm=algorithm)}


def test_verified_login_and_write_protection(monkeypatch):
    c = configure(monkeypatch, **FULL)
    assert c.get("/x", headers=signed()).status_code == 200
    assert c.post("/x", headers=signed()).status_code == 403
    assert c.post("/x", headers=signed() | {"X-Journal": "1"}).status_code == 200
    assert c.get("/x").status_code == 401
    assert c.get("/x", headers={"Authorization": "Bearer " + TOKEN}).status_code == 200
    assert c.get("/x", headers={"Authorization": "Bearer no"}).status_code == 403


@pytest.mark.parametrize(
    "headers",
    [
        signed(key=OTHER),
        signed(aud=["another"]),
        signed(iss="https://evil.cloudflareaccess.com"),
        signed(email="you@example.com"),
        signed(email=None),
        signed(exp=int(time.time()) - 60),
        signed(key="s" * 40, algorithm="HS256"),
        {"Cf-Access-Jwt-Assertion": "junk"},
    ],
)
def test_rejected_logins(monkeypatch, headers):
    assert configure(monkeypatch, **FULL).get("/x", headers=headers).status_code == 403


def test_disabled_or_incomplete(monkeypatch):
    assert configure(monkeypatch).get("/x", headers=signed()).status_code == 401
    with pytest.raises(RuntimeError):
        configure(monkeypatch, **(FULL | {"ACCESS_EMAILS": ""}))
