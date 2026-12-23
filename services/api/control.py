"""Gateway state and one-shot recording commands, exchanged by polling.

The board opens every connection. It reports its state with each request and
receives at most one pending command in the X-Command response header.
"""

import json
import re
from typing import Literal

from fastapi import APIRouter, HTTPException
from sqlalchemy import text

from packages.protocols.v1 import Name, Record

STATE = re.compile(r"[a-z]{1,12}=\d{1,10}(;[a-z]{1,12}=\d{1,10}){0,9}")


class Command(Record):
    gateway: Name
    action: Literal["start", "stop"]


def exchange(c, gateway, header):
    """Store the reported state and take the command, unless it has expired."""
    if not header or not STATE.fullmatch(header):
        return None
    state = {k: int(v) for k, v in (p.split("=") for p in header.split(";"))}
    params = {"g": gateway, "state": json.dumps(state)}
    c.execute(
        text("INSERT INTO gateways(id) VALUES(:g) ON CONFLICT DO NOTHING"), params
    )
    return c.execute(
        text("""UPDATE gateways g SET seen=now(), state=CAST(:state AS jsonb), command=NULL
FROM (SELECT id,command,command_at FROM gateways WHERE id=:g FOR UPDATE) o
WHERE g.id=o.id
RETURNING CASE WHEN o.command_at > now()-interval '15 seconds' THEN o.command END"""),
        params,
    ).scalar()


def build(db, admin):
    router = APIRouter(prefix="/v1", dependencies=[admin])

    @router.get("/status")
    def status():
        with db.connect() as c:
            return [
                dict(r)
                for r in c.execute(
                    text("""SELECT id,state,command,
extract(epoch FROM now()-seen)::float AS age FROM gateways ORDER BY seen DESC""")
                ).mappings()
            ]

    @router.post("/control", status_code=202)
    def control(command: Command):
        with db.begin() as c:
            if not c.execute(
                text("""UPDATE gateways SET command=:action, command_at=now()
WHERE id=:gateway AND seen > now()-interval '15 seconds'"""),
                command.model_dump(),
            ).rowcount:
                raise HTTPException(409, "Gateway offline")
        return {"queued": True}

    return router
