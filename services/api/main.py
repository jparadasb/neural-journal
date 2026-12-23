import json
import os
import secrets
import time
from uuid import UUID

from cryptography.fernet import Fernet
from fastapi import Depends, FastAPI, Header, HTTPException, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPBearer
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from packages.protocols.v1 import Batch
from services.api import control, portal

app = FastAPI(title="Neural Journal", version="1", docs_url=None, redoc_url=None)
db = create_engine(os.environ["DATABASE_URL"], hide_parameters=True, pool_pre_ping=True)
cipher = Fernet(os.environ["DATA_KEY"])
gateway = os.getenv("GATEWAY_ID", "simulator")
source = os.getenv("SOURCE", "synthetic")


def authorize(name):
    token = os.environ[name].encode()
    if len(token) < 32:
        raise RuntimeError("weak token")

    bearer = Depends(HTTPBearer())

    def check(credentials=bearer):
        if not secrets.compare_digest(token, credentials.credentials.encode()):
            raise HTTPException(403, "Access denied")

    return Depends(check)


ingest_only = os.getenv("INGEST_ONLY") == "1"
upload = authorize("GATEWAY_TOKEN")
if not ingest_only and os.environ["GATEWAY_TOKEN"] == os.environ["ADMIN_TOKEN"]:
    raise RuntimeError("Separate credentials required")


@app.exception_handler(RequestValidationError)
async def invalid(request, error):
    return JSONResponse({"detail": "Invalid request"}, 422)


@app.exception_handler(SQLAlchemyError)
async def unavailable(request, error):
    return JSONResponse({"detail": "Storage unavailable"}, 503)


@app.get("/health")
def health():
    with db.connect() as c:
        c.execute(text("SELECT 1 FROM batches LIMIT 0"))
    return {"ok": True}


def require(condition):
    if not condition:
        raise HTTPException(409, "Identity, ordering or continuity conflict")


def advance(b, state):
    gaps = []
    require(b.batch_index == state.get("next", 0))
    require(b.dropped >= state.get("drops", 0))
    if b.dropped > state.get("drops", 0):
        gaps.append({"queue_drops": b.dropped - state.get("drops", 0)})
    if b.segment_index and not b.batch_index:
        gaps.append({"discontinuity": "new segment"})
    streams = state.setdefault("streams", {})
    for n in b.notifications:
        key = str(n.characteristic)
        expected, last = streams.get(key, [0, -1])
        require(n.sequence >= expected and n.monotonic_us >= last)
        if n.sequence > expected:
            gaps.append(
                {
                    "stream": key,
                    "first_missing": expected,
                    "count": n.sequence - expected,
                }
            )
        streams[key] = [n.sequence + 1, n.monotonic_us]
    state.update(next=b.batch_index + 1, drops=b.dropped)
    return gaps


@app.post("/v1/batches", dependencies=[upload])
def ingest(b: Batch, response: Response, x_gateway_state: str | None = Header(None)):
    if (b.gateway_id, b.source) != (gateway, source):
        raise HTTPException(403)
    body = b.model_dump_json().encode()
    params = {
        "id": b.session_id,
        "g": gateway,
        "d": b.device_id,
        "s": source,
        "seg": b.segment_id,
        "i": b.segment_index,
        "bid": b.batch_id,
    }
    try:
        with db.begin() as c:

            def query(sql, **extra):
                return c.execute(text(sql), {**params, **extra})

            query(
                "INSERT INTO sessions(id,gateway,device,source) VALUES(:id,:g,:d,:s) ON CONFLICT DO NOTHING"
            )
            session = query(
                "SELECT gateway,device,source,closed FROM sessions WHERE id=:id FOR UPDATE"
            ).one()
            require(session[:3] == (gateway, b.device_id, source))
            prior = query("SELECT body,gaps FROM batches WHERE id=:bid").first()
            if prior:
                require(cipher.decrypt(prior.body) == body)
                gaps = prior.gaps
            else:
                require(not session.closed)
                last = query(
                    "SELECT id,ordinal,state FROM segments WHERE session_id=:id ORDER BY ordinal DESC LIMIT 1"
                ).first()
                if not last or last.id != b.segment_id:
                    require(b.segment_index == (last.ordinal + 1 if last else 0))
                    query("INSERT INTO segments VALUES(:seg,:id,:i,'{}')")
                    state = {}
                else:
                    require(last.ordinal == b.segment_index)
                    state = last.state
                gaps = advance(b, state)
                query(
                    "UPDATE segments SET state=CAST(:state AS jsonb) WHERE id=:seg",
                    state=json.dumps(state),
                )
                query(
                    "INSERT INTO batches(id,segment_id,idx,body,gaps) VALUES(:bid,:seg,:idx,:body,CAST(:gaps AS jsonb))",
                    idx=b.batch_index,
                    body=cipher.encrypt(body),
                    gaps=json.dumps(gaps),
                )
                if b.final:
                    query("UPDATE sessions SET closed=true WHERE id=:id")
                # Delivered to live viewers by PostgreSQL only after the commit.
                query("SELECT pg_notify('batches', :bid)", bid=str(b.batch_id))
            command = control.exchange(c, gateway, x_gateway_state)
    except IntegrityError:
        raise HTTPException(409, "Conflicting identifiers") from None
    response.headers["X-Batch-ID"] = str(b.batch_id)
    if command:
        response.headers["X-Command"] = command
    return {"batch_id": b.batch_id, "duplicate": prior is not None, "gaps": gaps}


@app.get("/v1/gateway", dependencies=[upload])
def poll(response: Response, x_gateway_state: str | None = Header(None)):
    """Idle check-in. Batches carry the same exchange while recording."""
    with db.begin() as c:
        command = control.exchange(c, gateway, x_gateway_state)
    if command:
        response.headers["X-Command"] = command
    # The board has no clock battery. It takes the time from here after a reset.
    response.headers["X-Time"] = str(time.time_ns() // 1000)
    return {"ok": True}


if not ingest_only:
    from services.api import access, activity, health

    admin = access.build()
    app.include_router(portal.build(db, cipher, admin))
    app.include_router(control.build(db, admin))
    app.include_router(activity.build(db, cipher, admin))
    app.include_router(health.build(db, cipher, admin))

    @app.get("/v1/sessions", dependencies=[admin])
    def sessions():
        with db.connect() as c:
            return [
                dict(r)
                for r in c.execute(
                    text("SELECT * FROM sessions ORDER BY created DESC")
                ).mappings()
            ]

    @app.get("/v1/sessions/{sid}/batches/{segment}/{index}", dependencies=[admin])
    def read(sid: UUID, segment: int, index: int):
        with db.connect() as c:
            r = c.execute(
                text(
                    "SELECT body,gaps,received FROM batches JOIN segments ON segments.id=segment_id WHERE session_id=:sid AND ordinal=:seg AND idx=:idx"
                ),
                {"sid": sid, "seg": segment, "idx": index},
            ).first()
            if not r:
                raise HTTPException(404)
            return {
                "batch": json.loads(cipher.decrypt(r.body)),
                "gaps": r.gaps,
                "received": r.received,
            }

    @app.delete("/v1/sessions/{sid}", dependencies=[admin], status_code=204)
    def delete(sid: UUID):
        with db.begin() as c:
            if not c.execute(
                text("DELETE FROM sessions WHERE id=:id"), {"id": sid}
            ).rowcount:
                raise HTTPException(404)
