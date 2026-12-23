"""Daily health metrics shared by the Apple export importer and the phone sync."""

from datetime import date, datetime, timedelta

# name: (canonical unit, {accepted unit: factor}, combination of a day's samples)
MINUTES = {"min": 1, "hr": 60, "h": 60, "s": 1 / 60}
RATE = {"count/min": 1, "bpm": 1, "breaths/min": 1}
COUNT = {"count": 1, "steps": 1}
ENERGY = {"kcal": 1, "Cal": 1, "kJ": 1 / 4.184, "cal": 0.001}
DISTANCE = {"km": 1, "mi": 1.609344, "m": 0.001}
PERCENT = {"%": 1}
SOUND = {"dBASPL": 1, "dB": 1}
PACE = {"m/s": 1, "km/hr": 1 / 3.6, "km/h": 1 / 3.6, "mi/hr": 0.44704, "ft/s": 0.3048}
MASS = {"kg": 1, "lb": 0.45359237, "g": 0.001}
METRICS = {
    "steps": ("count", COUNT, "sum"),
    "active_energy": (
        "kcal",
        ENERGY,
        "sum",
    ),
    "walk_distance": ("km", DISTANCE, "sum"),
    "exercise": ("min", MINUTES, "sum"),
    "daylight": ("min", MINUTES, "sum"),
    "heart_rate": ("bpm", RATE, "mean"),
    "resting_heart_rate": ("bpm", RATE, "mean"),
    "hrv": ("ms", {"ms": 1, "s": 1000}, "mean"),
    "respiratory_rate": ("rpm", RATE, "mean"),
    "blood_oxygen": ("%", PERCENT, "mean"),
    "basal_energy": ("kcal", ENERGY, "sum"),
    "stand_hours": ("count", COUNT, "sum"),
    "stand_time": ("min", MINUTES, "sum"),
    "flights": ("count", COUNT, "sum"),
    "cycling": ("km", DISTANCE, "sum"),
    "effort": ("MET", {"kcal/hr·kg": 1, "MET": 1}, "mean"),
    "walking_heart_rate": ("bpm", RATE, "mean"),
    "recovery": ("bpm", RATE, "mean"),
    "vo_max": (
        "mL/min·kg",
        {"mL/min·kg": 1, "ml/(kg·min)": 1, "mL/(kg·min)": 1},
        "mean",
    ),
    "afib_burden": ("%", PERCENT, "mean"),
    "systolic": ("mmHg", {"mmHg": 1}, "mean"),
    "diastolic": ("mmHg", {"mmHg": 1}, "mean"),
    "walking_speed": (
        "km/h",
        {unit: factor * 3.6 for unit, factor in PACE.items()},
        "mean",
    ),
    "step_length": ("cm", {"cm": 1, "m": 100, "in": 2.54}, "mean"),
    "double_support": ("%", PERCENT, "mean"),
    "asymmetry": ("%", PERCENT, "mean"),
    "steadiness": ("%", PERCENT, "mean"),
    "stairs_up": ("m/s", PACE, "mean"),
    "stairs_down": ("m/s", PACE, "mean"),
    "weight": ("kg", MASS, "mean"),
    "body_fat": ("%", PERCENT, "mean"),
    "noise": ("dB", SOUND, "mean"),
    "headphones": ("dB", SOUND, "mean"),
    "handwashing": ("s", {"s": 1, "min": 60}, "sum"),
    "mindful": ("min", MINUTES, "sum"),
    "wrist_temperature": ("°C", {"degC": 1, "°C": 1, "degF": None, "°F": None}, "mean"),
}


def convert(metric, value, unit):
    """Return the value in the canonical unit, or None for an unknown unit."""
    factors = METRICS[metric][1]
    if unit not in factors:
        return None
    if factors[unit] is None:
        return (value - 32) / 1.8
    # Oxygen can arrive as a fraction labelled as a percentage.
    if metric == "blood_oxygen" and value <= 1:
        return value * 100
    return value * factors[unit]


def parse(stamp: str) -> datetime:
    """yyyy-MM-dd HH:mm:ss Z, or ISO 8601 for State of Mind."""
    value = datetime.fromisoformat(stamp.strip().replace(" +", "+").replace(" -", "-"))
    if value.tzinfo is None:
        raise ValueError("missing time zone")
    return value


def sleep_day(start: datetime) -> date:
    """Sleep that begins after 18:00 belongs to the day of waking up."""
    return (start + timedelta(hours=6)).date()


def clock(moment: datetime, day: date) -> float:
    """Hours from the midnight that starts the given day. 23:00 before is -1."""
    midnight = datetime(day.year, day.month, day.day, tzinfo=moment.tzinfo)
    return round((moment - midnight).total_seconds() / 3600, 3)
