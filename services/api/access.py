"""Administrator access: local bearer token or a verified Cloudflare Access login.

Cloudflare Access handles GitHub sign-in and adds a signed JWT to each request.
The signature, issuer, audience and email are checked here, so reaching the
origin some other way or a wrong Access policy is not enough to read data.
"""

import os
import re
import secrets

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPBearer


def build():
    token = os.environ["ADMIN_TOKEN"].encode()
    if len(token) < 32:
        raise RuntimeError("weak token")
    team = os.getenv("ACCESS_TEAM_DOMAIN", "")
    audience = os.getenv("ACCESS_AUD", "")
    emails = {
        e.strip().lower()
        for e in os.getenv("ACCESS_EMAILS", "").split(",")
        if e.strip()
    }
    keys = None
    if team or audience or emails:
        if not (
            re.fullmatch(r"[a-z0-9-]+\.cloudflareaccess\.com", team)
            and audience
            and emails
        ):
            raise RuntimeError("Incomplete Cloudflare Access configuration")
        keys = jwt.PyJWKClient(
            f"https://{team}/cdn-cgi/access/certs", lifespan=3600, timeout=5
        )
    bearer = Depends(HTTPBearer(auto_error=False))

    def check(request: Request, credentials=bearer):
        if credentials:
            if secrets.compare_digest(token, credentials.credentials.encode()):
                return
            raise HTTPException(403, "Access denied")
        assertion = request.headers.get("Cf-Access-Jwt-Assertion")
        if not keys or not assertion:
            raise HTTPException(401, "Sign in required")
        try:
            claims = jwt.decode(
                assertion,
                keys.get_signing_key_from_jwt(assertion).key,
                algorithms=["RS256"],
                audience=audience,
                issuer=f"https://{team}",
                options={"require": ["exp", "iat", "aud", "iss"]},
            )
        except jwt.PyJWKClientConnectionError:
            raise HTTPException(503, "Cannot verify sign-in") from None
        except jwt.PyJWTError:
            raise HTTPException(403, "Access denied") from None
        if str(claims.get("email", "")).lower() not in emails:
            raise HTTPException(403, "Access denied")
        # Access authenticates with a cookie, so other sites could trigger writes.
        # They cannot add this header without a CORS preflight.
        if (
            request.method not in ("GET", "HEAD")
            and request.headers.get("X-Journal") != "1"
        ):
            raise HTTPException(403, "Access denied")

    return Depends(check)
