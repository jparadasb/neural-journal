"""Import the full Apple Health export (ZIP or export.xml) as daily values.

Reads the file locally and sends only daily metrics, sleep and workouts to the
local API. Raw samples, routes, clinical records and personal details stay in
the file. Running it again replaces the previous import.
"""

import argparse
import math
import os
import re
import sys
import time
import zipfile
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from xml.parsers import expat

import httpx

from packages.protocols.health import METRICS, clock, convert, parse, sleep_day

PREFIX = "HKQuantityTypeIdentifier"
TYPES = {
    PREFIX + name: metric
    for name, metric in {
        "StepCount": "steps",
        "ActiveEnergyBurned": "active_energy",
        "DistanceWalkingRunning": "walk_distance",
        "AppleExerciseTime": "exercise",
        "TimeInDaylight": "daylight",
        "HeartRate": "heart_rate",
        "RestingHeartRate": "resting_heart_rate",
        "HeartRateVariabilitySDNN": "hrv",
        "RespiratoryRate": "respiratory_rate",
        "OxygenSaturation": "blood_oxygen",
        "AppleSleepingWristTemperature": "wrist_temperature",
        "BasalEnergyBurned": "basal_energy",
        "AppleStandTime": "stand_time",
        "FlightsClimbed": "flights",
        "DistanceCycling": "cycling",
        "PhysicalEffort": "effort",
        "WalkingHeartRateAverage": "walking_heart_rate",
        "HeartRateRecoveryOneMinute": "recovery",
        "VO2Max": "vo_max",
        "AtrialFibrillationBurden": "afib_burden",
        "BloodPressureSystolic": "systolic",
        "BloodPressureDiastolic": "diastolic",
        "WalkingSpeed": "walking_speed",
        "WalkingStepLength": "step_length",
        "WalkingDoubleSupportPercentage": "double_support",
        "WalkingAsymmetryPercentage": "asymmetry",
        "AppleWalkingSteadiness": "steadiness",
        "StairAscentSpeed": "stairs_up",
        "StairDescentSpeed": "stairs_down",
        "BodyMass": "weight",
        "BodyFatPercentage": "body_fat",
        "EnvironmentalAudioExposure": "noise",
        "HeadphoneAudioExposure": "headphones",
    }.items()
}
SLEEP_TYPE = "HKCategoryTypeIdentifierSleepAnalysis"
STAGES = {
    "InBed": "in_bed",
    "Asleep": "unspecified",
    "AsleepUnspecified": "unspecified",
    "AsleepCore": "core",
    "AsleepDeep": "deep",
    "AsleepREM": "rem",
    "Awake": "awake",
}
CATEGORY = "HKCategoryTypeIdentifier"
STAND = CATEGORY + "AppleStandHour"
STOOD = "HKCategoryValueAppleStandHourStood"
# Events whose only quantity is how long they lasted.
LASTING = {
    CATEGORY + "HandwashingEvent": ("handwashing", 1),
    CATEGORY + "MindfulSession": ("mindful", 60),
}
# Minutes. With this slot the totals match the iPhone exactly.
SLOT = 15
ASLEEP = ("core", "deep", "rem", "unspecified")
ENERGY = "HKQuantityTypeIdentifierActiveEnergyBurned"
RATE = "HKQuantityTypeIdentifierHeartRate"
CONTROL = bytes(set(range(32)) - {9, 10, 13})


class Clean:
    """Drop the DOCTYPE, malformed in some iOS versions, and control characters.

    Without a DOCTYPE the parser also has no entity definitions to expand.
    """

    def __init__(self, stream):
        self.stream = stream

    def chunks(self, size=1 << 20):
        head = b""
        while b"<HealthData" not in head:
            part = self.stream.read(size)
            if not part or len(head) > 16 * size:
                raise SystemExit("This is not an Apple Health export.")
            head += part
        start = head.index(b"<HealthData")
        yield head[start:].translate(None, CONTROL)
        while part := self.stream.read(size):
            yield part.translate(None, CONTROL)


def union(spans):
    """Total hours covered by possibly overlapping intervals."""
    total, limit = timedelta(), None
    for start, end in sorted(spans):
        if limit is None or start > limit:
            total += end - start
            limit = end
        elif end > limit:
            total += end - limit
            limit = end
    return total.total_seconds() / 3600


def main_block(spans):
    """Start and end of the longest stretch without a two-hour break."""
    blocks = []
    for start, end in sorted(spans):
        if blocks and start - blocks[-1][1] < timedelta(hours=2):
            blocks[-1][1] = max(blocks[-1][1], end)
        else:
            blocks.append([start, end])
    return max(blocks, key=lambda b: b[1] - b[0])


class Reader:
    def __init__(self):
        # (metric, day) to source to slot to sum: phone and watch overlap.
        self.sums = defaultdict(lambda: defaultdict(Counter))
        self.means = defaultdict(lambda: [0.0, 0, float("inf"), float("-inf")])
        self.nights = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
        self.workouts, self.workout = [], None
        self.stats = Counter()

    def start(self, tag, a):
        try:
            if tag == "Record":
                self.record(a)
            elif tag == "Workout":
                self.begin_workout(a)
            elif tag == "WorkoutStatistics" and self.workout:
                self.statistic(a)
        except (KeyError, ValueError):
            self.stats["unreadable"] += 1

    def end(self, tag):
        if tag == "Workout" and self.workout:
            self.workouts.append(self.workout)
            self.workout = None

    def record(self, a):
        kind = a["type"]
        if kind == SLEEP_TYPE:
            stage = STAGES.get(a["value"].removeprefix("HKCategoryValueSleepAnalysis"))
            start, end = parse(a["startDate"]), parse(a["endDate"])
            if stage and timedelta() < end - start < timedelta(hours=24):
                night = self.nights[sleep_day(start)][a.get("sourceName", "")]
                night[stage].append((start, end))
                self.stats["used"] += 1
            return
        day, hour = a["startDate"][:10], a["startDate"][11:13]
        slot = hour, int(a["startDate"][14:16]) // SLOT
        name = a.get("sourceName", "")
        source = "Watch" in a.get("device", "") or "Watch" in name, name
        if kind == STAND:
            # An idle hour still marks the day as measured.
            self.sums["stand_hours", day][source][slot] = int(a["value"] == STOOD)
            self.stats["used"] += 1
            return
        if kind in LASTING:
            metric, seconds = LASTING[kind]
            span = (parse(a["endDate"]) - parse(a["startDate"])).total_seconds()
            self.sums[metric, day][source][slot] += span / seconds
            self.stats["used"] += 1
            return
        metric = TYPES.get(kind)
        if not metric:
            self.stats["other"] += 1
            return
        value = float(a["value"])
        if a.get("unit") == "%":
            value *= 100  # Apple writes percentages as fractions here.
        if metric in ("weight", "body_fat") and value <= 0:
            self.stats["unreadable"] += 1
            return
        value = convert(metric, value, a.get("unit"))
        if value is None or not math.isfinite(value):
            self.stats["unknown_unit"] += 1
            return
        self.stats["used"] += 1
        if METRICS[metric][2] == "sum":
            self.sums[metric, day][source][slot] += value
        else:
            m = self.means[metric, day]
            m[0] += value
            m[1] += 1
            m[2], m[3] = min(m[2], value), max(m[3], value)

    def begin_workout(self, a):
        start, end = parse(a["startDate"]), parse(a["endDate"])
        name = a["workoutActivityType"].removeprefix("HKWorkoutActivityType")
        data = {
            "name": re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name),
            "minutes": round((end - start).total_seconds() / 60, 1),
            "km": None,
            "kcal": None,
            "bpm": None,
        }
        # Before iOS 16 the totals were attributes of the workout itself.
        for key, metric, total in (
            ("km", "walk_distance", "totalDistance"),
            ("kcal", "active_energy", "totalEnergyBurned"),
        ):
            if a.get(total) and float(a[total]):
                value = convert(metric, float(a[total]), a.get(total + "Unit"))
                data[key] = None if value is None else round(value, 3)
        self.workout = {"started": start.isoformat(), "data": data}

    def statistic(self, a):
        kind, data = a["type"], self.workout["data"]
        if kind == RATE and a.get("average"):
            data["bpm"] = round(float(a["average"]), 1)
        elif a.get("sum") and (kind == ENERGY or kind.startswith(PREFIX + "Distance")):
            metric = "active_energy" if kind == ENERGY else "walk_distance"
            value = convert(metric, float(a["sum"]), a.get("unit"))
            if value is not None:
                data["kcal" if kind == ENERGY else "km"] = round(value, 3)

    def days(self):
        out = defaultdict(dict)
        for (metric, day), sources in self.sums.items():
            # Counting both devices would double a walk. Like the iPhone, use the
            # watch in each slot and another device only where it has nothing.
            slots = {}
            for (watch, _), values in sources.items():
                for slot, value in values.items():
                    slots[slot] = max(slots.get(slot, (False, 0)), (watch, value))
            out[day][metric] = round(sum(v for _, v in slots.values()), 4)
        for (metric, day), (total, n, low, high) in self.means.items():
            out[day][metric] = round(total / n, 4)
            if metric == "heart_rate":
                out[day]["heart_rate_min"] = round(low, 4)
                out[day]["heart_rate_max"] = round(high, 4)
        for day, sources in self.nights.items():
            # One device per night. Prefer sleep stages, then the longer record.
            def rank(stages):
                spans = [s for k in ASLEEP for s in stages.get(k, [])]
                staged = any(stages.get(k) for k in ("core", "deep", "rem"))
                return staged, union(spans)

            best = max(sources.values(), key=rank)
            spans = [s for k in ASLEEP for s in best.get(k, [])]
            if not spans:
                continue
            row = out[day.isoformat()]
            row["sleep_asleep"] = round(union(spans), 3)
            for stage in ("core", "deep", "rem", "awake"):
                if best.get(stage):
                    row["sleep_" + stage] = round(union(best[stage]), 3)
            beds = [s for source in sources.values() for s in source.get("in_bed", [])]
            if beds:
                row["sleep_in_bed"] = round(union(beds), 3)
            first, last = main_block(spans)
            row["sleep_start"], row["sleep_end"] = clock(first, day), clock(last, day)
        return dict(out)


def read(stream, size=0):
    reader, parser = Reader(), expat.ParserCreate("UTF-8")
    parser.StartElementHandler, parser.EndElementHandler = reader.start, reader.end
    done, shown = 0, time.monotonic()
    for chunk in Clean(stream).chunks():
        parser.Parse(chunk)
        done += len(chunk)
        if size and time.monotonic() - shown > 5:
            shown = time.monotonic()
            print(f"{min(99, 100 * done // size)} %", file=sys.stderr, flush=True)
    parser.Parse(b"", True)
    return reader


def open_export(path):
    """Yield the main XML. Its file name depends on the phone's language."""
    if not zipfile.is_zipfile(path):
        return path.open("rb"), path.stat().st_size
    archive = zipfile.ZipFile(path)
    files = [i for i in archive.infolist() if i.filename.lower().endswith(".xml")]
    for item in sorted(files, key=lambda i: -i.file_size):
        with archive.open(item) as f:
            if b"<HealthData" in f.read(1 << 20):
                return archive.open(item), item.file_size
    raise SystemExit("No Apple Health data in this ZIP.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--dry-run", action="store_true", help="do not store anything")
    args = parser.parse_args()
    stream, size = open_export(args.file)
    with stream:
        reader = read(stream, size)
    days = reader.days()
    if not days:
        raise SystemExit("The export has no supported data. Nothing was changed.")
    # Workouts from two apps can share a start. Keep the last one.
    workouts = list({w["started"]: w for w in reader.workouts}.values())
    print(f"{min(days)} to {max(days)}: {len(days)} days, {len(workouts)} workouts")
    for name, count in Counter(k for d in days.values() for k in d).most_common():
        print(f"  {name}: {count} days")
    print("Records", dict(reader.stats))
    if args.dry_run:
        return
    r = httpx.put(
        "http://127.0.0.1:8080/v1/health/history",
        json={"days": days, "workouts": workouts, "report": dict(reader.stats)},
        headers={"Authorization": "Bearer " + os.environ["ADMIN_TOKEN"]},
        timeout=120,
        trust_env=False,
    )
    r.raise_for_status()
    print("Stored", datetime.now().astimezone().strftime("%H:%M:%S"))


if __name__ == "__main__":
    main()
