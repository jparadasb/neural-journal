"""Apple Health: phone sync from Health Auto Export and the history importer.

Only daily metrics, sleep, workouts and moods are kept. Unknown names are
reported by name and never stored. Routes and raw samples are discarded.
"""

import json
import math
import os
import secrets
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.security import HTTPBearer
from pydantic import AwareDatetime, Field
from sqlalchemy import text

from packages.protocols.health import METRICS, clock, convert, parse, sleep_day
from packages.protocols.v1 import Record

LIMIT = 20 * 1024 * 1024
NAMES = {
    "step_count": "steps",
    "active_energy": "active_energy",
    "active_energy_burned": "active_energy",
    "walking_running_distance": "walk_distance",
    "apple_exercise_time": "exercise",
    "time_in_daylight": "daylight",
    "heart_rate": "heart_rate",
    "resting_heart_rate": "resting_heart_rate",
    "heart_rate_variability": "hrv",
    "heart_rate_variability_sdnn": "hrv",
    "respiratory_rate": "respiratory_rate",
    "blood_oxygen_saturation": "blood_oxygen",
    "apple_sleeping_wrist_temperature": "wrist_temperature",
    "basal_energy_burned": "basal_energy",
    "apple_stand_hour": "stand_hours",
    "apple_stand_time": "stand_time",
    "flights_climbed": "flights",
    "cycling_distance": "cycling",
    "physical_effort": "effort",
    "walking_heart_rate_average": "walking_heart_rate",
    "cardio_recovery": "recovery",
    "heart_rate_recovery_one_minute": "recovery",
    "vo2_max": "vo_max",
    "atrial_fibrillation_burden": "afib_burden",
    "walking_speed": "walking_speed",
    "walking_step_length": "step_length",
    "walking_double_support_percentage": "double_support",
    "walking_asymmetry_percentage": "asymmetry",
    "stair_speed_up": "stairs_up",
    "stair_speed_down": "stairs_down",
    "weight_body_mass": "weight",
    "body_fat_percentage": "body_fat",
    "environmental_audio_exposure": "noise",
    "headphone_audio_exposure": "headphones",
    "handwashing": "handwashing",
    "mindful_minutes": "mindful",
}
# The app can list these as single events even when grouping by day.
EVENTS = {"stand_hours", "weight", "body_fat", "handwashing", "mindful"}
Value = Annotated[float, Field(allow_inf_nan=False)]


class Event(Record):
    started: AwareDatetime
    data: dict[str, str | Value | list[str] | None]


class History(Record):
    days: dict[date, dict[Annotated[str, Field(pattern=r"^[a-z_]{1,40}$")], Value]]
    workouts: list[Event] = Field(max_length=100_000)
    report: dict[str, int] = Field(default_factory=dict)


class Unusable(ValueError):
    """The payload uses app settings that would give wrong daily values."""


def number(value):
    if isinstance(value, dict):
        value = value.get("qty")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def quantity(value, factors):
    """Convert {qty, units}. Return None when the unit is not known."""
    amount = number(value)
    factor = factors.get(value.get("units")) if isinstance(value, dict) else None
    return None if amount is None or factor is None else round(amount * factor, 3)


def read_points(name, metric, item, days, ignored, field="qty"):
    """Combine a day's separate events with the metric's own rule."""
    found = {}
    for p in item.get("data") or []:
        value = number(p.get(field))
        if value is None:
            continue
        value = convert(metric, value, item.get("units"))
        if value is None:
            ignored.add(f"{name} ({str(item.get('units'))[:20]})")
            return
        found.setdefault(parse(p["date"]).date(), []).append(value)
    for day, values in found.items():
        total = sum(values)
        mean = METRICS[metric][2] == "mean"
        days.setdefault(day, {})[metric] = round(
            total / len(values) if mean else total, 4
        )


def read_metric(item, days, ignored):
    name, points = item["name"], item.get("data") or []
    if name == "sleep_analysis":
        for p in points:
            if "value" in p or "startDate" in p:
                raise Unusable("Turn on Summarize Data for sleep")
            start, end = parse(p["sleepStart"]), parse(p["sleepEnd"])
            day = sleep_day(start)
            values = {k: number(p.get(k)) for k in ("core", "deep", "rem", "awake")}
            values["asleep"] = number(p.get("totalSleep")) or number(p.get("asleep"))
            values["in_bed"] = number(p.get("inBed"))
            values["start"], values["end"] = clock(start, day), clock(end, day)
            if not values["asleep"]:
                continue
            row = days.setdefault(day, {})
            if "sleep_asleep" in row and row["sleep_asleep"] > values["asleep"]:
                continue
            row.update({f"sleep_{k}": v for k, v in values.items() if v is not None})
        return
    if name == "blood_pressure":
        for key in ("systolic", "diastolic"):
            read_points(name, key, item, days, ignored, key)
        return
    metric = NAMES.get(name)
    if not metric:
        ignored.add(str(name)[:60])
        return
    if metric in EVENTS:
        read_points(name, metric, item, days, ignored)
        return
    seen = set()
    for p in points:
        day = parse(p["date"]).date()
        if day in seen:
            raise Unusable("Set Time Grouping to Day")
        seen.add(day)
        raw = {metric: p.get("Avg", p.get("qty"))}
        if metric == "heart_rate":
            raw |= {"heart_rate_min": p.get("Min"), "heart_rate_max": p.get("Max")}
        for key, value in raw.items():
            value = number(value)
            if value is None:
                continue
            value = convert(metric, value, item.get("units"))
            if value is None:
                ignored.add(f"{name} ({str(item.get('units'))[:20]})")
                break
            days.setdefault(day, {})[key] = round(value, 4)


def read_payload(payload):
    """Return daily values, events and unrecognised names."""
    data = payload["data"]
    days, events, ignored = {}, [], set()
    for item in data.get("metrics") or []:
        read_metric(item, days, ignored)
    for w in data.get("workouts") or []:
        rate = w.get("avgHeartRate") or (w.get("heartRate") or {}).get("avg")
        start, end = parse(w["start"]), parse(w["end"])
        events.append(
            (
                "workout",
                start,
                {
                    "name": str(w.get("name", ""))[:80],
                    "minutes": round((end - start).total_seconds() / 60, 1),
                    "km": quantity(w.get("distance"), METRICS["walk_distance"][1]),
                    "kcal": quantity(
                        w.get("activeEnergyBurned"), METRICS["active_energy"][1]
                    ),
                    "bpm": number(rate),
                },
            )
        )
    for m in data.get("stateOfMind") or []:
        valence = number(m.get("valence"))
        if valence is None or not -1 <= valence <= 1:
            continue
        events.append(
            (
                "mood",
                parse(m["start"]),
                {
                    "scope": str(m.get("kind", ""))[:40],
                    "valence": valence,
                    "labels": [str(x)[:40] for x in (m.get("labels") or [])[:40]],
                    "about": [str(x)[:40] for x in (m.get("associations") or [])[:40]],
                },
            )
        )
    known = {"metrics", "workouts", "stateOfMind"}
    ignored |= {str(k)[:60] for k, v in data.items() if v and k not in known}
    return days, events, sorted(ignored)[:50]


def build(db, cipher, admin):
    router = APIRouter(prefix="/v1/health")

    def seal(value):
        return cipher.encrypt(json.dumps(value).encode())

    def unseal(body):
        return json.loads(cipher.decrypt(body))

    def write_events(c, events, origin):
        if events:
            c.execute(
                text("""INSERT INTO health_events(kind,started,origin,body)
VALUES(:kind,:started,:origin,:body)
ON CONFLICT(kind,started,origin) DO UPDATE SET body=excluded.body"""),
                [
                    {"kind": k, "started": s, "origin": origin, "body": seal(b)}
                    for k, s, b in events
                ],
            )

    def note(c, origin, report):
        c.execute(
            text("""INSERT INTO health_syncs VALUES(:o,now(),CAST(:r AS jsonb))
ON CONFLICT(origin) DO UPDATE SET received=now(), report=excluded.report"""),
            {"o": origin, "r": json.dumps(report)},
        )

    def store_sync(raw):
        try:
            days, events, ignored = read_payload(json.loads(raw))
        except Unusable as error:
            with db.begin() as c:
                note(c, "sync", {"error": str(error)})
            raise HTTPException(422, str(error)) from None
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
            with db.begin() as c:
                note(c, "sync", {"error": "Unreadable payload"})
            raise HTTPException(422, "Unreadable payload") from None
        with db.begin() as c:
            # Requests can overlap. Take one at a time so merges are not lost.
            c.execute(text("SELECT pg_advisory_xact_lock(7201)"))
            for day, values in sorted(days.items()):
                old = c.execute(
                    text("SELECT body FROM health_days WHERE day=:d AND origin='sync'"),
                    {"d": day},
                ).scalar()
                merged = (unseal(old) if old else {}) | values
                c.execute(
                    text("""INSERT INTO health_days(day,origin,body) VALUES(:d,'sync',:b)
ON CONFLICT(day,origin) DO UPDATE SET body=excluded.body, updated=now()"""),
                    {"d": day, "b": seal(merged)},
                )
            write_events(c, events, "sync")
            report = {"days": len(days), "events": len(events), "ignored": ignored}
            note(c, "sync", report)
        return report

    token = os.getenv("HEALTH_TOKEN", "")
    if token:
        if len(token) < 32 or token in (
            os.environ["ADMIN_TOKEN"],
            os.environ["GATEWAY_TOKEN"],
        ):
            raise RuntimeError("Separate strong health token required")

        def phone(credentials=Depends(HTTPBearer())):  # noqa: B008
            if not secrets.compare_digest(
                token.encode(), credentials.credentials.encode()
            ):
                raise HTTPException(403, "Access denied")

        @router.post("/sync", dependencies=[Depends(phone)])
        async def receive(request: Request):
            raw = bytearray()
            async for part in request.stream():
                raw += part
                if len(raw) > LIMIT:
                    raise HTTPException(413, "Turn on Batch Requests")
            return await run_in_threadpool(store_sync, bytes(raw))

    @router.get("/setup", dependencies=[admin])
    def setup(response: Response):
        """Values the owner copies into the phone app. They only allow sending."""
        response.headers["Cache-Control"] = "no-store"
        return {
            "CF-Access-Client-Id": os.getenv("HEALTH_CF_ID", ""),
            "CF-Access-Client-Secret": os.getenv("HEALTH_CF_SECRET", ""),
            "Authorization": f"Bearer {token}" if token else "",
        }

    @router.put("/history", dependencies=[admin])
    def replace_history(h: History):
        """A full export replaces the previous one. Phone syncs are kept."""
        with db.begin() as c:
            c.execute(text("DELETE FROM health_days WHERE origin='export'"))
            c.execute(text("DELETE FROM health_events WHERE origin='export'"))
            if h.days:
                c.execute(
                    text(
                        "INSERT INTO health_days(day,origin,body) VALUES(:d,'export',:b)"
                    ),
                    [{"d": d, "b": seal(v)} for d, v in h.days.items()],
                )
            write_events(
                c, [("workout", w.started, w.data) for w in h.workouts], "export"
            )
            report = {"days": len(h.days), "events": len(h.workouts)} | h.report
            note(c, "export", report)
        return report

    @router.get("", dependencies=[admin])
    def read(since: date = date(1970, 1, 1)):
        days, events = {}, {}
        with db.connect() as c:
            # Apple already merges watch and phone in synced values, so they win.
            for r in c.execute(
                text("""SELECT day,body FROM health_days WHERE day>=:s
ORDER BY day, origin='sync'"""),
                {"s": since},
            ):
                days.setdefault(r.day.isoformat(), {}).update(unseal(r.body))
            for r in c.execute(
                text("""SELECT kind,started,body FROM health_events WHERE started>=:s
ORDER BY started, origin='sync'"""),
                {"s": since},
            ):
                key = (r.kind, r.started.replace(microsecond=0))
                events[key] = {**unseal(r.body), "kind": r.kind, "started": r.started}
            syncs = [
                dict(r)
                for r in c.execute(text("SELECT * FROM health_syncs")).mappings()
            ]
        return {"days": days, "events": list(events.values()), "syncs": syncs}

    @router.delete("", dependencies=[admin], status_code=204)
    def erase():
        with db.begin() as c:
            for table in ("health_days", "health_events", "health_syncs"):
                c.execute(text(f"DELETE FROM {table}"))

    return router
