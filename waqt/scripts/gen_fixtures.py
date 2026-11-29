#!/usr/bin/env python3
"""Generate testdata/fixtures/prayer_times.json from the adhanpy reference.

Usage (from waqt/):
    python3 -m venv /tmp/waqt-oracle && /tmp/waqt-oracle/bin/pip install adhanpy
    /tmp/waqt-oracle/bin/python scripts/gen_fixtures.py > testdata/fixtures/prayer_times.json

Output is deterministic: sorted keys, 2-space indent, trailing newline.
Methods adhanpy does not implement (tehran, gulf) are intentionally absent.
"""
import json
import sys
from datetime import datetime, timezone
from importlib.metadata import version
from zoneinfo import ZoneInfo

from adhanpy.PrayerTimes import PrayerTimes
from adhanpy.calculation.CalculationMethod import CalculationMethod as CM
from adhanpy.calculation.CalculationParameters import CalculationParameters
from adhanpy.calculation.HighLatitudeRule import HighLatitudeRule as HL
from adhanpy.calculation.Madhab import Madhab

CITIES = {
    "Mecca": (21.4225, 39.8262, "Asia/Riyadh"),
    "Toronto": (43.6532, -79.3832, "America/Toronto"),
    "London": (51.5074, -0.1278, "Europe/London"),
    "Jakarta": (-6.2088, 106.8456, "Asia/Jakarta"),
    "Oslo": (59.9139, 10.7522, "Europe/Oslo"),
    "Chicago": (41.8781, -87.6298, "America/Chicago"),
}

DATES = [
    "2026-03-20", "2026-06-21", "2026-09-23", "2026-12-21",
    "2026-03-08", "2026-03-29", "2026-10-25", "2026-11-01", "2028-02-29",
]

METHODS = {
    "mwl": CM.MUSLIM_WORLD_LEAGUE,
    "isna": CM.NORTH_AMERICA,
    "egypt": CM.EGYPTIAN,
    "umm_al_qura": CM.UMM_AL_QURA,
    "karachi": CM.KARACHI,
    "dubai": CM.DUBAI,
    "moonsighting": CM.MOON_SIGHTING_COMMITTEE,
}
HIGH_LAT = {
    "middle_of_night": HL.MIDDLE_OF_THE_NIGHT,
    "one_seventh": HL.SEVENTH_OF_THE_NIGHT,
    "angle_based": HL.TWILIGHT_ANGLE,
}
ALL_METHODS = list(METHODS)
MID = ["middle_of_night"]
STD = ["standard"]


def plan():
    """Yield (city, method, asr, high_lat) combinations."""
    for m in ALL_METHODS:
        for city in ("Mecca", "London"):
            yield city, m, "standard", "middle_of_night"
    # Angle-based high latitude, including Umm al-Qura (minute Isha, angle Fajr).
    for city, m in (("Mecca", "umm_al_qura"), ("Mecca", "mwl"), ("London", "umm_al_qura"),
                    ("London", "mwl"), ("London", "isna"), ("Toronto", "mwl"), ("Toronto", "umm_al_qura")):
        yield city, m, "standard", "angle_based"
    for city in ("Toronto", "Chicago"):
        for m in ("isna", "mwl"):
            for asr in ("standard", "hanafi"):
                yield city, m, asr, "middle_of_night"
    for m in ("mwl", "karachi"):
        yield "Jakarta", m, "standard", "middle_of_night"
    yield "Jakarta", "egypt", "hanafi", "middle_of_night"
    for hl in HIGH_LAT:
        for m in ("mwl", "umm_al_qura"):
            yield "Oslo", m, "standard", hl
    yield "Oslo", "moonsighting", "standard", "middle_of_night"
    yield "Oslo", "isna", "hanafi", "one_seventh"


def main():
    cases = []
    for city, m, asr, hl in plan():
        lat, lng, tzname = CITIES[city]
        tz = ZoneInfo(tzname)
        for ds in DATES:
            y, mo, d = (int(x) for x in ds.split("-"))
            params = CalculationParameters(method=METHODS[m])
            params.madhab = Madhab.HANAFI if asr == "hanafi" else Madhab.SHAFI
            params.high_latitude_rule = HIGH_LAT[hl]
            pt = PrayerTimes((lat, lng), datetime(y, mo, d, tzinfo=timezone.utc),
                             calculation_parameters=params, time_zone=tz)
            times = {k: getattr(pt, k).astimezone(tz).isoformat()
                     for k in ("fajr", "sunrise", "dhuhr", "asr", "maghrib", "isha")}
            cases.append({"city": city, "lat": lat, "lng": lng, "tz": tzname, "date": ds,
                          "method": m, "asr": asr, "high_lat": hl, "times": times})
    doc = {"oracle": "adhanpy " + version("adhanpy"), "elevation": 0, "cases": cases}
    sys.stdout.write(json.dumps(doc, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
