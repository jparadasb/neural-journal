"""Local viewer: live batches after commit, stored windows and CSV export."""

import csv
import io
import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import psycopg
from fastapi import APIRouter, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy import text

from packages.protocols.v1 import Batch
from services.signal_processing.timeline import Timeline

WEB = Path(__file__).parent / "web"
# Only these files are served. Everything else needs authentication.
FILES = {
    "": ("portal.html", "text/html"),
    **{
        name: (name, kind)
        for name, kind in {
            "i18n.js": "text/javascript",
            "portal.js": "text/javascript",
            "waves.js": "text/javascript",
            "activity.js": "text/javascript",
            "health.js": "text/javascript",
            "sw.js": "text/javascript",
            "app.webmanifest": "application/manifest+json",
            "icon-192.png": "image/png",
            "icon-512.png": "image/png",
            "icon-maskable-512.png": "image/png",
            "apple-touch-icon.png": "image/png",
        }.items()
    },
}
HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; "
    "style-src 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; "
    "manifest-src 'self'; worker-src 'self'; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
}
ROWS = """SELECT sessions.id AS session, sessions.source, ordinal, idx, body, gaps, received
FROM batches JOIN segments ON segments.id=segment_id
JOIN sessions ON sessions.id=session_id WHERE """
MAX_VIEWERS = 8


def render(row, cipher, timeline):
    batch = Batch.model_validate_json(cipher.decrypt(row.body))
    packets, skipped = timeline.add(batch)
    channels = {}
    for p in packets:
        times = [round(t / 1000, 2) for t in p.times()]
        for name, values in p.channels.items():
            c = channels.setdefault(name, {"unit": p.unit, "t": [], "v": []})
            c["t"] += times
            c["v"] += [round(v, 4) for v in values]
    return {
        "session": str(row.session),
        "source": row.source,
        "segment": row.ordinal,
        "index": row.idx,
        "utc": batch.utc.timestamp() * 1000,
        "received": row.received.timestamp() * 1000,
        "gaps": row.gaps,
        "final": batch.final,
        "skipped": skipped,
        "channels": channels,
    }


def build(db, cipher, admin):
    router = APIRouter()
    dsn = db.url.set(drivername="postgresql").render_as_string(hide_password=False)
    viewers = set()

    def fetch(where, **params):
        with db.connect() as c:
            return c.execute(text(ROWS + where), params).all()

    def known(sid):
        with db.connect() as c:
            if not c.execute(
                text("SELECT 1 FROM sessions WHERE id=:id"), {"id": sid}
            ).first():
                raise HTTPException(404)

    def serve(name, kind):
        return lambda: FileResponse(WEB / name, headers=HEADERS, media_type=kind)

    for path, (name, kind) in FILES.items():
        router.add_api_route("/" + path, serve(name, kind), include_in_schema=False)

    @router.get("/v1/overview", dependencies=[admin])
    def overview():
        with db.connect() as c:
            rows = c.execute(
                text("""SELECT s.id, s.source, s.device, s.closed, s.created,
 count(b.id) AS batches, max(b.received) AS last_received,
 count(b.id) FILTER (WHERE b.gaps <> '[]') AS batches_with_gaps
FROM sessions s LEFT JOIN segments g ON g.session_id=s.id
LEFT JOIN batches b ON b.segment_id=g.id
GROUP BY s.id ORDER BY s.created DESC LIMIT 200""")
            ).mappings()
            return [dict(r) for r in rows]

    @router.get("/v1/live", dependencies=[admin])
    async def live():
        if len(viewers) >= MAX_VIEWERS:
            raise HTTPException(429, "Too many live viewers")

        async def events():
            me = object()
            viewers.add(me)
            timeline = Timeline()
            try:
                async with await psycopg.AsyncConnection.connect(
                    dsn, autocommit=True
                ) as c:
                    await c.execute("LISTEN batches")
                    yield ": listening\n\n"
                    while True:
                        async for n in c.notifies(timeout=5):
                            rows = await run_in_threadpool(
                                fetch, "batches.id=:id", id=UUID(n.payload)
                            )
                            for row in rows:
                                data = await run_in_threadpool(
                                    render, row, cipher, timeline
                                )
                                yield f"data: {json.dumps(data)}\n\n"
                        yield ": alive\n\n"
            finally:
                viewers.discard(me)

        return StreamingResponse(
            events(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store"},
        )

    @router.get("/v1/sessions/{sid}/signals", dependencies=[admin])
    def signals(
        sid: UUID,
        offset: int = Query(0, ge=0),
        limit: int = Query(75, ge=1, le=150),
    ):
        known(sid)
        timeline = Timeline()
        return [
            render(r, cipher, timeline)
            for r in fetch(
                "session_id=:sid ORDER BY ordinal, idx LIMIT :limit OFFSET :offset",
                sid=sid,
                limit=limit,
                offset=offset,
            )
        ]

    @router.get("/v1/sessions/{sid}/export.csv", dependencies=[admin])
    def export(sid: UUID):
        known(sid)

        def iso(us):
            return datetime.fromtimestamp(us / 1e6, UTC).isoformat(
                timespec="microseconds"
            )

        def lines():
            buffer = io.StringIO()
            out = csv.writer(buffer, lineterminator="\n")
            out.writerow(
                [
                    "utc_estimated",
                    "utc_arrival",
                    "source",
                    "segment",
                    "channel",
                    "sequence",
                    "native_counter",
                    "sample",
                    "value",
                    "unit",
                ]
            )
            timeline, segment, index = Timeline(), 0, -1
            while rows := fetch(
                "session_id=:sid AND (ordinal, idx) > (:segment, :index) "
                "ORDER BY ordinal, idx LIMIT 50",
                sid=sid,
                segment=segment,
                index=index,
            ):
                for row in rows:
                    segment, index = row.ordinal, row.idx
                    batch = Batch.model_validate_json(cipher.decrypt(row.body))
                    for p in timeline.add(batch)[0]:
                        arrival, times = iso(p.arrival_us), [iso(t) for t in p.times()]
                        for name, values in p.channels.items():
                            for i, (t, v) in enumerate(zip(times, values)):
                                out.writerow(
                                    (t, arrival, row.source, segment, name)
                                    + (p.sequence, p.counter, i, v, p.unit)
                                )
                yield buffer.getvalue()
                buffer.seek(0)
                buffer.truncate()

        return StreamingResponse(
            lines(),
            media_type="text/csv",
            headers={
                "Content-Disposition": f'attachment; filename="{sid}.csv"',
                "Cache-Control": "no-store",
            },
        )

    return router
