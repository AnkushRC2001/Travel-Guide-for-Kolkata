"""Accurate geocoding for Kolkata bus stops and metro stations."""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

# Greater Kolkata bounding box (lat_min, lon_min, lat_max, lon_max)
KOLKATA_BBOX = (22.35, 88.20, 22.78, 88.55)

# Verified / corrected metro station coordinates (Kolkata Metro operational)
METRO_OVERRIDES: dict[str, tuple[float, float, str]] = {
    "dakshineswar": (22.6548, 88.3576, "Dakshineswar Metro Station, Kolkata"),
    "baranagar": (22.6524, 88.3723, "Baranagar Metro Station, Kolkata"),
    "noapara": (22.6552, 88.3849, "Noapara Metro Station, Kolkata"),
    "dum dum": (22.6211, 88.3978, "Dum Dum Metro Station, Kolkata"),
    "belgachhia": (22.6068, 88.3852, "Belgachia Metro Station, Kolkata"),
    "shyambazar": (22.6013, 88.3725, "Shyambazar Metro Station, Kolkata"),
    "shobabazar sutanuti": (22.5960, 88.3653, "Shobabazar Metro Station, Kolkata"),
    "girish park": (22.5871, 88.3629, "Girish Park Metro Station, Kolkata"),
    "mg road": (22.5805, 88.3590, "MG Road Metro Station, Kolkata"),
    "central": (22.5725, 88.3587, "Central Metro Station, Kolkata"),
    "chandni chowk": (22.5670, 88.3542, "Chandni Chowk Metro Station, Kolkata"),
    "esplanade": (22.5649, 88.3511, "Esplanade Metro Station, Kolkata"),
    "park street": (22.5552, 88.3501, "Park Street Metro Station, Kolkata"),
    "maidan": (22.5503, 88.3457, "Maidan Metro Station, Kolkata"),
    "rabindra sadan": (22.5419, 88.3447, "Rabindra Sadan Metro Station, Kolkata"),
    "netaji bhavan": (22.5375, 88.3510, "Netaji Bhavan Metro Station, Kolkata"),
    "jatin das park": (22.5242, 88.3465, "Jatin Das Park Metro Station, Kolkata"),
    "kalighat": (22.5191, 88.3461, "Kalighat Metro Station, Kolkata"),
    "rabindra sarobar": (22.5057, 88.3451, "Rabindra Sarobar Metro Station, Kolkata"),
    "mahanayak uttam kumar": (22.4966, 88.3453, "Mahanayak Uttam Kumar Metro, Kolkata"),
    "netaji": (22.4810, 88.3460, "Netaji Metro Station, Kolkata"),
    "masterda surya sen": (22.4736, 88.3607, "Masterda Surya Sen Metro, Kolkata"),
    "gitanjali": (22.4695, 88.3700, "Gitanjali Metro Station, Kolkata"),
    "kavi nazrul": (22.4641, 88.3805, "Kavi Nazrul Metro Station, Kolkata"),
    "shahid khudiram": (22.4660, 88.3916, "Shahid Khudiram Metro, Kolkata"),
    "kavi subhash": (22.4721, 88.3980, "Kavi Subhash Metro Station, Kolkata"),
    "howrah maidan": (22.5851, 88.3470, "Howrah Maidan Metro Station, Howrah"),
    "howrah": (22.5851, 88.3470, "Howrah Metro Station, Howrah"),
    "mahakaran": (22.5715, 88.3504, "Mahakaran Metro Station, Kolkata"),
    "sealdah": (22.5669, 88.3699, "Sealdah Metro Station, Kolkata"),
    "phoolbagan": (22.5722, 88.3894, "Phoolbagan Metro Station, Kolkata"),
    "salt lake stadium": (22.5731, 88.4031, "Salt Lake Stadium Metro, Kolkata"),
    "bengal chemical": (22.5801, 88.4013, "Bengal Chemical Metro, Kolkata"),
    "city centre": (22.5804, 88.4011, "City Centre Metro Station, Salt Lake, Kolkata"),
    "central park": (22.5870, 88.4145, "Central Park Metro Station, Salt Lake, Kolkata"),
    "karunamoyee": (22.5805, 88.4130, "Karunamoyee Metro Station, Salt Lake, Kolkata"),
    "salt lake sector v": (22.5780, 88.4349, "Salt Lake Sector V Metro, Kolkata"),
    "joka": (22.4991, 88.3174, "Joka Metro Station, Kolkata"),
    "thakurpukur": (22.4644, 88.3075, "Thakurpukur Metro Station, Kolkata"),
    "sakherbazar": (22.4749, 88.3099, "Sakherbazar Metro Station, Kolkata"),
    "behala chowrasta": (22.4874, 88.3134, "Behala Chowrasta Metro, Kolkata"),
    "behala bazar": (22.4988, 88.3174, "Behala Bazar Metro Station, Kolkata"),
    "taratala": (22.5077, 88.3204, "Taratala Metro Station, Kolkata"),
    "majerhat": (22.5191, 88.3237, "Majerhat Metro Station, Kolkata"),
    "dum dum cantt.": (22.6185, 88.3910, "Dum Dum Cantonment Metro, Kolkata"),
    "dum dum cantt": (22.6185, 88.3910, "Dum Dum Cantonment Metro, Kolkata"),
    "jessore road": (22.6081, 88.3942, "Jessore Road Metro Station, Kolkata"),
    "biman bandar": (22.6522, 88.4410, "Biman Bandar Metro Station, Kolkata Airport"),
    "satyajit ray": (22.4847, 88.3926, "Satyajit Ray Metro Station, Kolkata"),
    "jyotirindra nath nandy": (22.4940, 88.3960, "Jyotirindra Nath Nandy Metro, Kolkata"),
    "kavi sukanta": (22.5053, 88.4010, "Kavi Sukanta Metro Station, Kolkata"),
    "hemanta mukherjee": (22.5151, 88.4014, "Hemanta Mukherjee Metro, Kolkata"),
}


def _normalize(name: str) -> str:
    return re.sub(r"\s+", " ", str(name).strip().lower())


def _in_bbox(lat: float, lon: float) -> bool:
    lat_min, lon_min, lat_max, lon_max = KOLKATA_BBOX
    return lat_min <= lat <= lat_max and lon_min <= lon <= lon_max


def photon_geocode(
    query: str,
    *,
    bbox: tuple[float, float, float, float] = KOLKATA_BBOX,
    retries: int = 3,
) -> tuple[float, float, str] | None:
    """Geocode via Photon (Komoot) constrained to Kolkata bbox."""
    lat_min, lon_min, lat_max, lon_max = bbox
    bbox_param = f"{lon_min},{lat_min},{lon_max},{lat_max}"
    url = (
        "https://photon.komoot.io/api/?"
        + urllib.parse.urlencode(
            {"q": query, "limit": 1, "bbox": bbox_param, "lang": "en"}
        )
    )

    for attempt in range(retries):
        try:
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "KolkataRouteGuide/1.0 (educational)"},
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode())
            features = data.get("features") or []
            if not features:
                return None
            props = features[0].get("properties") or {}
            coords = features[0].get("geometry", {}).get("coordinates") or []
            if len(coords) < 2:
                return None
            lon, lat = float(coords[0]), float(coords[1])
            if not _in_bbox(lat, lon):
                return None
            name = props.get("name") or query
            city = props.get("city") or props.get("state") or "Kolkata"
            addr = f"{name}, {city}, India"
            return lat, lon, addr
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
            time.sleep(1.5 * (attempt + 1))
    return None


def geocode_stop(
    name: str,
    *,
    kind: str = "bus",
    cache: dict | None = None,
) -> tuple[float, float, str, str]:
    """
    Returns (lat, lon, address, source).
    source: override | cache | photon | failed
    """
    key = _normalize(name)

    if kind == "metro" and key in METRO_OVERRIDES:
        lat, lon, addr = METRO_OVERRIDES[key]
        if cache is not None:
            cache[key] = {"lat": lat, "lon": lon, "address": addr, "source": "override"}
        return lat, lon, addr, "override"

    if kind == "metro":
        for mk, val in METRO_OVERRIDES.items():
            if mk == key or mk in key or key in mk:
                lat, lon, addr = val
                if cache is not None:
                    cache[key] = {"lat": lat, "lon": lon, "address": addr, "source": "override"}
                return lat, lon, addr, "override"

    if cache is not None and key in cache and cache[key].get("lat"):
        c = cache[key]
        return c["lat"], c["lon"], c.get("address", ""), "cache"

    if kind == "metro":
        query = f"{name} Metro Station, Kolkata, West Bengal, India"
    else:
        query = f"{name} bus stop, Kolkata, West Bengal, India"

    result = photon_geocode(query)
    if result:
        lat, lon, addr = result
        if cache is not None:
            cache[key] = {"lat": lat, "lon": lon, "address": addr, "source": "photon"}
        time.sleep(0.35)
        return lat, lon, addr, "photon"

    # Broader query without bus stop
    if kind == "bus":
        result = photon_geocode(f"{name}, Kolkata, India")
        if result:
            lat, lon, addr = result
            if cache is not None:
                cache[key] = {"lat": lat, "lon": lon, "address": addr, "source": "photon"}
            time.sleep(0.35)
            return lat, lon, addr, "photon"

    if cache is not None:
        cache[key] = {"lat": None, "lon": None, "address": "", "source": "failed"}
    return None, None, "", "failed"


def load_cache(path: Path) -> dict:
    if path.exists():
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_cache(path: Path, cache: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cache, f, indent=2)
