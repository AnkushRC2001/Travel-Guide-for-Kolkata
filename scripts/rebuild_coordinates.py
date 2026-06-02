"""
Rebuild geocoded CSV files and filled route datasets with accurate coordinates.

Usage:
  python scripts/rebuild_coordinates.py           # geocode missing + rebuild
  python scripts/rebuild_coordinates.py --metro-only
  python scripts/rebuild_coordinates.py --skip-geocode  # rebuild from cache only
"""

from __future__ import annotations

import argparse
import csv
import math
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from planner.geocode import (  # noqa: E402
    METRO_OVERRIDES,
    _normalize,
    geocode_stop,
    load_cache,
    save_cache,
)

CACHE_FILE = ROOT / "data" / "geocode_cache.json"
METRO_GEO = ROOT / "kolkata_metro_stations_geocoded.csv"
BUS_GEO = ROOT / "kolkata_bus_stops_geocoded_resumable.csv"
METRO_ROUTES = ROOT / "kolkata_metro_routes.csv"
METRO_FILLED = ROOT / "kolkata_metro_filled.csv"
BUS_ROUTES = ROOT / "kolkata_bus_routes_cleaned.csv"
BUS_FILLED = ROOT / "kolkata_bus_routes_filled.csv"

AVG_GAP_METRO_KM = 1.0
AVG_GAP_BUS_KM = 0.7


def haversine(lat1, lon1, lat2, lon2):
    r = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = math.sin(dlat / 2) ** 2 + math.cos(math.radians(lat1)) * math.cos(
        math.radians(lat2)
    ) * math.sin(dlon / 2) ** 2
    return 2 * r * math.asin(math.sqrt(min(1.0, a)))


def collect_bus_stop_names() -> list[str]:
    names = set()
    if BUS_FILLED.exists():
        with open(BUS_FILLED, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                n = row.get("stop_name_clean") or row.get("Stop_Name")
                if n:
                    names.add(str(n).strip())
    if BUS_ROUTES.exists():
        with open(BUS_ROUTES, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                for part in (row.get("Start"), row.get("End"), row.get("Via")):
                    if not part:
                        continue
                    for piece in str(part).replace(".", ",").split(","):
                        piece = piece.strip()
                        if piece:
                            names.add(piece)
    return sorted(names, key=str.lower)


def collect_metro_station_names() -> list[str]:
    names = set()
    with open(METRO_ROUTES, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if "operational" not in str(row.get("Status", "")).lower():
                continue
            raw = row.get("Station Names", "")
            for s in str(raw).split(","):
                s = s.strip()
                if s and s != "N/A":
                    names.add(s)
    return sorted(names)


def geocode_all_stops(cache: dict, *, metro_only: bool = False, bus_only: bool = False):
    if not metro_only:
        bus_names = collect_bus_stop_names()
        print(f"Bus stops to geocode: {len(bus_names)}")
        done = 0
        for i, name in enumerate(bus_names):
            key = _normalize(name)
            if cache.get(key, {}).get("lat"):
                continue
            lat, lon, addr, src = geocode_stop(name, kind="bus", cache=cache)
            done += 1
            if (i + 1) % 25 == 0:
                save_cache(CACHE_FILE, cache)
                print(f"  Bus progress {i+1}/{len(bus_names)} (new: {done})", flush=True)
        save_cache(CACHE_FILE, cache)

    if not bus_only:
        metro_names = collect_metro_station_names()
        print(f"Metro stations to geocode: {len(metro_names)}")
        for name in metro_names:
            geocode_stop(name, kind="metro", cache=cache)
        save_cache(CACHE_FILE, cache)


def write_metro_geocoded(cache: dict):
    rows = []
    for name in collect_metro_station_names():
        key = _normalize(name)
        c = cache.get(key, {})
        if not c.get("lat") and key in METRO_OVERRIDES:
            lat, lon, addr = METRO_OVERRIDES[key][:3]
            c = {"lat": lat, "lon": lon, "address": addr, "source": "override"}
        rows.append(
            {
                "station_name": name,
                "latitude": c.get("lat", ""),
                "longitude": c.get("lon", ""),
                "address_found": c.get("address") or ("Not found" if not c.get("lat") else ""),
            }
        )
    with open(METRO_GEO, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(
            f, fieldnames=["station_name", "latitude", "longitude", "address_found"]
        )
        w.writeheader()
        w.writerows(rows)
    found = sum(1 for r in rows if r["latitude"])
    print(f"Wrote {METRO_GEO.name}: {found}/{len(rows)} geocoded")


def write_bus_geocoded(cache: dict):
    rows = []
    for name in collect_bus_stop_names():
        key = _normalize(name)
        c = cache.get(key, {})
        rows.append(
            {
                "Stop": name,
                "Latitude": c.get("lat", ""),
                "Longitude": c.get("lon", ""),
                "Address": c.get("address") or ("Not found" if not c.get("lat") else ""),
            }
        )
    with open(BUS_GEO, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["Stop", "Latitude", "Longitude", "Address"])
        w.writeheader()
        w.writerows(rows)
    found = sum(1 for r in rows if r["Latitude"])
    print(f"Wrote {BUS_GEO.name}: {found}/{len(rows)} geocoded")


def interpolate_line(stops: list[dict], avg_gap_km: float) -> list[dict]:
    """Fill missing lat/lon along ordered stops."""
    n = len(stops)
    for i in range(n):
        if stops[i].get("latitude") is not None:
            continue
        prev_i = next((j for j in range(i - 1, -1, -1) if stops[j].get("latitude") is not None), None)
        next_i = next((j for j in range(i + 1, n) if stops[j].get("latitude") is not None), None)
        if prev_i is not None and next_i is not None:
            t = (i - prev_i) / (next_i - prev_i)
            lat1, lon1 = stops[prev_i]["latitude"], stops[prev_i]["longitude"]
            lat2, lon2 = stops[next_i]["latitude"], stops[next_i]["longitude"]
            stops[i]["latitude"] = lat1 + t * (lat2 - lat1)
            stops[i]["longitude"] = lon1 + t * (lon2 - lon1)
            stops[i]["filled_by"] = "Interpolated between neighbors"
        elif prev_i is not None:
            lat, lon = stops[prev_i]["latitude"], stops[prev_i]["longitude"]
            stops[i]["latitude"] = lat - 0.006 * avg_gap_km
            stops[i]["longitude"] = lon + 0.006 * avg_gap_km
            stops[i]["filled_by"] = "Extrapolated from previous"
        elif next_i is not None:
            lat, lon = stops[next_i]["latitude"], stops[next_i]["longitude"]
            stops[i]["latitude"] = lat + 0.006 * avg_gap_km
            stops[i]["longitude"] = lon - 0.006 * avg_gap_km
            stops[i]["filled_by"] = "Extrapolated from next"
        else:
            stops[i]["filled_by"] = "Unknown"
    return stops


def rebuild_metro_filled(cache: dict):
    rows_out = []
    with open(METRO_ROUTES, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if "operational" not in str(row.get("Status", "")).lower():
                continue
            line = row["Line Name"]
            color = row["Color Code"]
            route = row["Route"]
            stations = [s.strip() for s in row["Station Names"].split(",") if s.strip()]
            stops = []
            for order, station in enumerate(stations, 1):
                key = _normalize(station)
                if key in METRO_OVERRIDES:
                    lat, lon = METRO_OVERRIDES[key][0], METRO_OVERRIDES[key][1]
                    filled = "Original"
                else:
                    c = cache.get(key, {})
                    lat, lon = c.get("lat"), c.get("lon")
                    filled = "Original" if lat is not None else "Missing"
                stops.append(
                    {
                        "line_name": line,
                        "color_code": color,
                        "route": route,
                        "stop_order": order,
                        "station_name": station,
                        "latitude": lat,
                        "longitude": lon,
                        "filled_by": filled,
                    }
                )
            stops = interpolate_line(stops, AVG_GAP_METRO_KM)
            rows_out.extend(stops)

    with open(METRO_FILLED, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(
            f,
            fieldnames=[
                "Line_Name",
                "Color_Code",
                "Route",
                "Stop_Order",
                "Station_Name",
                "Latitude",
                "Longitude",
                "Filled_By",
            ],
        )
        w.writeheader()
        for r in rows_out:
            w.writerow(
                {
                    "Line_Name": r["line_name"],
                    "Color_Code": r["color_code"],
                    "Route": r["route"],
                    "Stop_Order": r["stop_order"],
                    "Station_Name": r["station_name"],
                    "Latitude": r["latitude"],
                    "Longitude": r["longitude"],
                    "Filled_By": r["filled_by"],
                }
            )
    print(f"Wrote {METRO_FILLED.name}: {len(rows_out)} rows")


def parse_via(via: str) -> list[str]:
    if not via:
        return []
    via = via.lstrip(": ").strip()
    return [p.strip() for p in via.split(",") if p.strip()]


def rebuild_bus_filled(cache: dict):
    rows_out = []
    with open(BUS_ROUTES, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            route_no = row["Route_No"]
            chain = [row["Start"]] + parse_via(row.get("Via", "")) + [row["End"]]
            stops = []
            for order, name in enumerate(chain, 1):
                key = _normalize(name)
                c = cache.get(key, {})
                lat, lon = c.get("lat"), c.get("lon")
                filled = "Original" if lat is not None else "Missing"
                stops.append(
                    {
                        "route_no": route_no,
                        "stop_order": order,
                        "stop_name": name,
                        "stop_name_clean": key,
                        "latitude": lat,
                        "longitude": lon,
                        "filled_by": filled,
                    }
                )
            stops = interpolate_line(stops, AVG_GAP_BUS_KM)
            rows_out.extend(stops)

    with open(BUS_FILLED, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(
            f,
            fieldnames=[
                "Route_No",
                "Stop_Order",
                "Stop_Name",
                "stop_name_clean",
                "latitude",
                "longitude",
                "Filled_By",
            ],
        )
        w.writeheader()
        for r in rows_out:
            w.writerow(
                {
                    "Route_No": r["route_no"],
                    "Stop_Order": r["stop_order"],
                    "Stop_Name": r["stop_name"],
                    "stop_name_clean": r["stop_name_clean"],
                    "latitude": r["latitude"],
                    "longitude": r["longitude"],
                    "Filled_By": r["filled_by"],
                }
            )
    orig = sum(1 for r in rows_out if r["filled_by"] == "Original")
    print(f"Wrote {BUS_FILLED.name}: {len(rows_out)} rows ({orig} with real geocodes)")


def seed_cache_from_existing(cache: dict):
    if METRO_GEO.exists():
        with open(METRO_GEO, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                name = row.get("station_name")
                lat, lon = row.get("latitude"), row.get("longitude")
                if name and lat and lon:
                    key = _normalize(name)
                    cache[key] = {
                        "lat": float(lat),
                        "lon": float(lon),
                        "address": row.get("address_found", ""),
                        "source": "existing",
                    }
    if BUS_GEO.exists():
        with open(BUS_GEO, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                name = row.get("Stop")
                lat, lon = row.get("Latitude"), row.get("Longitude")
                if name and lat and lon:
                    key = _normalize(name)
                    if key not in cache or not cache[key].get("lat"):
                        cache[key] = {
                            "lat": float(lat),
                            "lon": float(lon),
                            "address": row.get("Address", ""),
                            "source": "existing",
                        }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--skip-geocode", action="store_true")
    parser.add_argument("--metro-only", action="store_true")
    parser.add_argument("--bus-only", action="store_true")
    args = parser.parse_args()

    CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    cache = load_cache(CACHE_FILE)
    seed_cache_from_existing(cache)

    if not args.skip_geocode:
        geocode_all_stops(
            cache,
            metro_only=args.metro_only,
            bus_only=args.bus_only,
        )

    if not args.bus_only:
        write_metro_geocoded(cache)
        rebuild_metro_filled(cache)
    if not args.metro_only:
        write_bus_geocoded(cache)
        rebuild_bus_filled(cache)

    save_cache(CACHE_FILE, cache)

    from planner.route_repair import repair_bus_filled

    if BUS_FILLED.exists() and not args.metro_only:
        fixed, dropped = repair_bus_filled(BUS_FILLED)
        print(f"Repaired bus coords: {fixed} fixed, {dropped} bad hops removed")

    print("Done.")


if __name__ == "__main__":
    main()
