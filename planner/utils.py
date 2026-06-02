"""Shared helpers for planner modules."""

from __future__ import annotations

import math

KOLKATA_BBOX = (22.35, 88.20, 22.78, 88.55)
EARTH_RADIUS_KM = 6371.0


def haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(math.radians(lat1))
        * math.cos(math.radians(lat2))
        * math.sin(dlon / 2) ** 2
    )
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(min(1.0, a)))


def clean_name(name: str | None) -> str | None:
    if name is None:
        return None
    s = str(name).strip().lower().replace("\n", "")
    if not s or s in ("none", "null", "nan"):
        return None
    aliases = {
        "mahanayak uttam kumar": "tollygunge",
        "uttam kumar": "tollygunge",
        "kavi subhash (new garia)": "kavi subhash",
        "howrah maidan": "howrah",
        "esplanade metro": "esplanade",
        "maidan metro": "maidan",
        "belgachia metro": "belgachia",
        "mg road metro": "mg road",
        "sealdah station": "sealdah",
        "howrah station": "howrah",
        "saltlake sector v": "salt lake sector v",
    }
    return aliases.get(s, s)


def parse_float(val) -> float | None:
    if val is None:
        return None
    try:
        return float(str(val).strip().replace("\n", ""))
    except (TypeError, ValueError):
        return None


def valid_coord(lat: float | None, lon: float | None) -> bool:
    if lat is None or lon is None:
        return False
    lat_min, lon_min, lat_max, lon_max = KOLKATA_BBOX
    return lat_min <= lat <= lat_max and lon_min <= lon <= lon_max
