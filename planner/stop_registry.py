"""Canonical stop coordinates from verified geocodes."""

from __future__ import annotations

import csv
import math
import statistics
from pathlib import Path

from .utils import clean_name, haversine, parse_float, valid_coord


def _cluster_coords(coords: list[tuple[float, float]]) -> tuple[float, float]:
    """Median position; drop outliers >2km from median."""
    if len(coords) == 1:
        return coords[0]
    lat_med = statistics.median(c[0] for c in coords)
    lon_med = statistics.median(c[1] for c in coords)
    kept = [
        c
        for c in coords
        if haversine(lat_med, lon_med, c[0], c[1]) <= 2.0
    ]
    if not kept:
        kept = coords
    return (
        statistics.median(c[0] for c in kept),
        statistics.median(c[1] for c in kept),
    )


class StopRegistry:
    """Maps stop name -> canonical lat/lon and display label."""

    def __init__(self):
        self.coords: dict[str, tuple[float, float]] = {}
        self.display: dict[str, str] = {}
        self.sources: dict[str, str] = {}

    def load_from_data_dir(self, data_dir: Path) -> None:
        originals: dict[str, list[tuple[float, float]]] = {}
        fallback: dict[str, list[tuple[float, float]]] = {}

        bus_file = data_dir / "kolkata_bus_routes_filled.csv"
        if bus_file.exists():
            with open(bus_file, encoding="utf-8") as f:
                for row in csv.DictReader(f):
                    name = clean_name(row.get("stop_name_clean") or row.get("Stop_Name"))
                    lat = parse_float(row.get("latitude"))
                    lon = parse_float(row.get("longitude"))
                    if not name or not valid_coord(lat, lon):
                        continue
                    filled = row.get("Filled_By", "")
                    bucket = originals if filled == "Original" else fallback
                    bucket.setdefault(name, []).append((lat, lon))
                    self.display.setdefault(name, str(row.get("Stop_Name", name)).strip().title())

        metro_file = data_dir / "kolkata_metro_filled.csv"
        if metro_file.exists():
            with open(metro_file, encoding="utf-8") as f:
                for row in csv.DictReader(f):
                    name = clean_name(row.get("Station_Name"))
                    lat = parse_float(row.get("Latitude"))
                    lon = parse_float(row.get("Longitude"))
                    if not name or not valid_coord(lat, lon):
                        continue
                    filled = row.get("Filled_By", "")
                    bucket = originals if filled == "Original" else fallback
                    bucket.setdefault(name, []).append((lat, lon))
                    self.display.setdefault(name, str(row.get("Station_Name", name)).strip())

        from .geocode import METRO_OVERRIDES

        for key, (lat, lon, _) in METRO_OVERRIDES.items():
            if valid_coord(lat, lon):
                originals[key] = [(lat, lon)]
                self.display.setdefault(key, key.title())

        for name, pts in originals.items():
            self.coords[name] = _cluster_coords(pts)
            self.sources[name] = "verified"

        for name, pts in fallback.items():
            if name not in self.coords:
                self.coords[name] = _cluster_coords(pts)
                self.sources[name] = "estimated"

    def get(self, name: str) -> tuple[float, float] | None:
        return self.coords.get(clean_name(name))

    def all_stops(self) -> list[tuple[str, float, float, str]]:
        return [
            (n, c[0], c[1], self.display.get(n, n.title()))
            for n, c in sorted(self.coords.items())
        ]
