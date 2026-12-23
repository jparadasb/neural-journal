import io
import json
import os
import zipfile

import httpx
import pytest

from services.api.health import Unusable, read_payload
from tools.import_health import STOOD, open_export, read

SOURCE = "HKQuantityTypeIdentifier"
XML = (
    """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE HealthData [
<!ELEMENT HealthData (broken in some iOS versions
<!ATTLIST Record type CDATA #REQUIRED>
]>
<HealthData locale="en_US"><ExportDate value="2026-01-03 09:00:00 -0500"/>
<Me HKCharacteristicTypeIdentifierDateOfBirth="1990-01-01"/>"""
    + "".join(
        f'<Record type="{SOURCE}{t}" sourceName="{s}" device="a\x0bb" unit="{u}" '
        f'startDate="2026-01-02 {h}:00:00 -0500" endDate="2026-01-02 {h}:10:00 -0500" '
        f'value="{v}"/>'
        for t, s, u, h, v in [
            ("StepCount", "Watch", "count", "10", 500),
            ("StepCount", "Watch", "count", "10", 300),
            ("StepCount", "iPhone", "count", "10", 700),
            ("StepCount", "iPhone", "count", "15", 200),
            ("HeartRate", "Watch", "count/min", "10", 60),
            ("HeartRate", "Watch", "count/min", "11", 80),
            ("OxygenSaturation", "Watch", "%", "03", 0.96),
            ("DistanceWalkingRunning", "Watch", "mi", "10", 1),
            ("ActiveEnergyBurned", "Watch", "parsec", "10", 1),
            ("DietaryCaffeine", "App", "mg", "10", 1),
            ("WalkingAsymmetryPercentage", "iPhone", "%", "10", 0.02),
            ("WalkingSpeed", "iPhone", "km/hr", "10", 4.5),
            ("BodyMass", "Scale", "kg", "10", 0),
        ]
    )
    + "".join(
        f'<Record type="HKCategoryTypeIdentifierSleepAnalysis" sourceName="{s}" '
        f'startDate="{a} -0500" endDate="{b} -0500" '
        f'value="HKCategoryValueSleepAnalysis{v}"/>'
        for s, a, b, v in [
            ("Watch", "2026-01-01 23:00:00", "2026-01-02 02:00:00", "AsleepCore"),
            ("Watch", "2026-01-02 02:00:00", "2026-01-02 03:00:00", "AsleepDeep"),
            ("Watch", "2026-01-02 03:00:00", "2026-01-02 03:30:00", "Awake"),
            ("Watch", "2026-01-02 03:30:00", "2026-01-02 06:00:00", "AsleepREM"),
            ("App", "2026-01-01 22:00:00", "2026-01-02 08:00:00", "AsleepUnspecified"),
            ("iPhone", "2026-01-01 22:30:00", "2026-01-02 06:30:00", "InBed"),
        ]
    )
    + "".join(
        f'<Record type="HKCategoryTypeIdentifier{t}" sourceName="Watch" '
        f'startDate="2026-01-02 {a} -0500" endDate="2026-01-02 {b} -0500" value="{v}"/>'
        for t, a, b, v in [
            ("AppleStandHour", "10:00:00", "11:00:00", STOOD),
            ("AppleStandHour", "11:00:00", "12:00:00", STOOD.replace("Stood", "Idle")),
            (
                "HandwashingEvent",
                "10:00:00",
                "10:00:20",
                "HKCategoryValueNotApplicable",
            ),
            ("MindfulSession", "10:00:00", "10:10:00", "HKCategoryValueNotApplicable"),
        ]
    )
    + """<Workout workoutActivityType="HKWorkoutActivityTypeTraditionalStrengthTraining"
 startDate="2026-01-02 17:00:00 -0500" endDate="2026-01-02 17:30:00 -0500">
<WorkoutStatistics type="HKQuantityTypeIdentifierActiveEnergyBurned" sum="418.4" unit="kJ"/>
</Workout></HealthData>"""
)


def test_export_parsing(tmp_path):
    path = tmp_path / "export.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("apple_health_export/export_cda.xml", "<ClinicalDocument/>" * 9000)
        z.writestr("apple_health_export/exportación.xml", XML)
    stream, _ = open_export(path)
    reader = read(stream)
    days = reader.days()
    assert list(days) == ["2026-01-02"]
    day = days["2026-01-02"]
    # 10:00 has 800 on the watch and 700 on the phone; 15:00 only the phone.
    assert day["steps"] == 1000
    assert (day["heart_rate"], day["heart_rate_min"], day["heart_rate_max"]) == (
        70,
        60,
        80,
    )
    assert day["blood_oxygen"] == 96
    assert day["walk_distance"] == pytest.approx(1.6093)
    assert "active_energy" not in day and reader.stats["unknown_unit"] == 1
    # The staged watch record wins over the longer one without stages.
    assert (day["sleep_asleep"], day["sleep_core"], day["sleep_deep"]) == (6.5, 3, 1)
    assert (day["sleep_start"], day["sleep_end"], day["sleep_in_bed"]) == (-1, 6, 8)
    assert (day["asymmetry"], day["walking_speed"]) == (2, 4.5)
    assert (day["stand_hours"], day["handwashing"], day["mindful"]) == (1, 20, 10)
    assert "weight" not in day
    (workout,) = reader.workouts
    assert workout["data"]["name"] == "Traditional Strength Training"
    assert (workout["data"]["minutes"], workout["data"]["kcal"]) == (30, 100)


def test_rejects_other_files():
    with pytest.raises(SystemExit):
        read(io.BytesIO(b"<html></html>"))


def metric(name, units, *points):
    return {"name": name, "units": units, "data": list(points)}


def payload(steps=4000):
    at = "2026-01-05 00:00:00 -0500"
    return {
        "data": {
            "metrics": [
                metric("step_count", "count", {"qty": steps, "date": at}),
                metric(
                    "heart_rate",
                    "count/min",
                    {"Min": 50, "Avg": 70.5, "Max": 140, "date": at},
                ),
                metric("mystery_metric", "x", {"qty": 1, "date": at}),
                metric(
                    "sleep_analysis",
                    "hr",
                    {
                        "date": at,
                        "totalSleep": 7.5,
                        "asleep": 0,
                        "core": 4,
                        "deep": 1.5,
                        "rem": 2,
                        "awake": 0.2,
                        "sleepStart": "2026-01-04 23:30:00 -0500",
                        "sleepEnd": "2026-01-05 07:15:00 -0500",
                    },
                ),
            ],
            "workouts": [
                {
                    "id": "1",
                    "name": "Outdoor Run",
                    "start": "2026-01-05 10:00:00 -0500",
                    "end": "2026-01-05 10:30:00 -0500",
                    "distance": {"qty": 5, "units": "km"},
                    "route": [{"latitude": 10.123, "longitude": -20.123}],
                }
            ],
            "stateOfMind": [
                {
                    "id": "2",
                    "start": "2026-01-05T15:00:00Z",
                    "kind": "daily_mood",
                    "valence": 0.4,
                    "labels": ["calm"],
                }
            ],
        }
    }


def test_phone_payload():
    days, events, ignored = read_payload(payload())
    (day,) = days.values()
    assert (day["steps"], day["heart_rate"], day["heart_rate_max"]) == (4000, 70.5, 140)
    assert (day["sleep_asleep"], day["sleep_start"], day["sleep_end"]) == (
        7.5,
        -0.5,
        7.25,
    )
    assert ignored == ["mystery_metric"]
    assert [e[0] for e in events] == ["workout", "mood"]
    assert "10.123" not in json.dumps([e[2] for e in events])


def test_events_are_combined():
    at = "2026-01-05 0{}:00:00 -0500"
    items = [
        metric(
            "handwashing", "s", *({"qty": 20, "date": at.format(h)} for h in (1, 2))
        ),
        metric(
            "blood_pressure",
            "mmHg",
            {"systolic": 120, "diastolic": 80, "date": at.format(1)},
            {"systolic": 110, "diastolic": 70, "date": at.format(2)},
        ),
        metric("walking_speed", "furlong", {"qty": 1, "date": at.format(1)}),
    ]
    days, _, ignored = read_payload({"data": {"metrics": items}})
    (day,) = days.values()
    assert day == {"handwashing": 40, "systolic": 115, "diastolic": 75}
    assert ignored == ["walking_speed (furlong)"]


def test_wrong_settings_are_refused():
    hourly = metric(
        "step_count",
        "count",
        {"qty": 1, "date": "2026-01-05 01:00:00 -0500"},
        {"qty": 1, "date": "2026-01-05 02:00:00 -0500"},
    )
    segment = metric("sleep_analysis", "hr", {"value": "Core", "startDate": "x"})
    for item in (hourly, segment):
        with pytest.raises(Unusable):
            read_payload({"data": {"metrics": [item]}})


@pytest.mark.skipif(
    "HEALTH_TOKEN" not in os.environ, reason="needs running Compose API"
)
def test_live_permissions():
    # Read-only on purpose: a write here could replace the user's own values.
    def auth(name):
        return {"Authorization": "Bearer " + os.environ[name]}

    with httpx.Client(base_url="http://127.0.0.1:8080", trust_env=False) as c:
        phone = auth("HEALTH_TOKEN")
        assert c.get("/v1/health").status_code == 401
        assert c.get("/v1/health", headers=auth("ADMIN_TOKEN")).status_code == 200
        for path in (
            "/v1/health",
            "/v1/health/setup",
            "/v1/overview",
            "/v1/activities",
            "/v1/status",
        ):
            assert c.get(path, headers=phone).status_code == 403
        assert c.delete("/v1/health", headers=phone).status_code == 403
        assert c.put("/v1/health/history", headers=phone, json={}).status_code == 403
        for name in ("GATEWAY_TOKEN", "ADMIN_TOKEN"):
            r = c.post("/v1/health/sync", headers=auth(name), json={"data": {}})
            assert r.status_code == 403
