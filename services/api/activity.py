"""Phone activity: location and movement, encrypted like recordings."""

import json
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Path
from pydantic import AwareDatetime, Field
from sqlalchemy import text

from packages.protocols.v1 import Record

Millis = Annotated[int, Field(ge=1_600_000_000_000, le=4_102_444_800_000)]


class Activity(Record):
    kind: Literal["walk", "run", "bike", "other"]
    started: AwareDatetime
    ended: AwareDatetime | None = None


class Point(Record):
    t: Millis
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    accuracy: float = Field(ge=0)
    altitude: float | None = None
    speed: float | None = None


class Motion(Record):
    t: Millis
    rms: float = Field(ge=0)


class Chunk(Record):
    points: list[Point] = Field(max_length=2000)
    motion: list[Motion] = Field(max_length=2000)


def build(db, cipher, admin):
    router = APIRouter(prefix="/v1/activities", dependencies=[admin])

    @router.get("")
    def listing():
        with db.connect() as c:
            rows = c.execute(
                text("""SELECT a.id,a.kind,a.started,a.ended,count(k.idx) AS chunks
FROM activities a LEFT JOIN activity_chunks k ON k.activity_id=a.id
GROUP BY a.id ORDER BY a.started DESC LIMIT 200""")
            ).mappings()
            return [dict(r) for r in rows]

    @router.put("/{aid}", status_code=204)
    def save(aid: UUID, a: Activity):
        if a.ended and a.ended < a.started:
            raise HTTPException(422, "Invalid request")
        with db.begin() as c:
            row = c.execute(
                text("""INSERT INTO activities(id,kind,started,ended)
VALUES(:id,:kind,:started,:ended) ON CONFLICT(id) DO UPDATE
SET ended=coalesce(activities.ended,excluded.ended) RETURNING kind,started"""),
                {"id": aid, **a.model_dump()},
            ).one()
            if (row.kind, row.started) != (a.kind, a.started):
                raise HTTPException(409, "Conflicting activity")

    @router.put("/{aid}/chunks/{idx}", status_code=204)
    def store(aid: UUID, idx: Annotated[int, Path(ge=0, lt=2**31)], chunk: Chunk):
        body = chunk.model_dump_json().encode()
        with db.begin() as c:
            if not c.execute(
                text("SELECT 1 FROM activities WHERE id=:id FOR UPDATE"), {"id": aid}
            ).first():
                raise HTTPException(404)
            prior = c.execute(
                text(
                    "SELECT body FROM activity_chunks WHERE activity_id=:id AND idx=:i"
                ),
                {"id": aid, "i": idx},
            ).first()
            if prior:
                if cipher.decrypt(prior.body) != body:
                    raise HTTPException(409, "Conflicting activity")
                return
            c.execute(
                text(
                    "INSERT INTO activity_chunks(activity_id,idx,body) VALUES(:id,:i,:b)"
                ),
                {"id": aid, "i": idx, "b": cipher.encrypt(body)},
            )

    @router.get("/{aid}")
    def read(aid: UUID):
        with db.connect() as c:
            a = (
                c.execute(
                    text("SELECT id,kind,started,ended FROM activities WHERE id=:id"),
                    {"id": aid},
                )
                .mappings()
                .first()
            )
            if not a:
                raise HTTPException(404)
            result = {**a, "points": [], "motion": []}
            for row in c.execute(
                text(
                    "SELECT body FROM activity_chunks WHERE activity_id=:id ORDER BY idx"
                ),
                {"id": aid},
            ):
                chunk = json.loads(cipher.decrypt(row.body))
                result["points"] += chunk["points"]
                result["motion"] += chunk["motion"]
            return result

    @router.delete("/{aid}", status_code=204)
    def delete(aid: UUID):
        with db.begin() as c:
            if not c.execute(
                text("DELETE FROM activities WHERE id=:id"), {"id": aid}
            ).rowcount:
                raise HTTPException(404)

    return router
