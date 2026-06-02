"""Repair bus route coordinates: interpolate only between verified anchors."""

from __future__ import annotations

import csv
from collections import defaultdict
from pathlib import Path

from .graph_builder import MAX_BUS_LEG_KM
from .utils import haversine, parse_float, valid_coord


def repair_bus_filled(path: Path) -> tuple[int, int]:
    """Re-interpolate between Original anchors; drop hops > MAX_BUS_LEG_KM."""
    routes: dict[str, list[dict]] = defaultdict(list)

    with open(path, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        fieldnames = reader.fieldnames
        for row in reader:
            routes[row["Route_No"]].append(dict(row))

    fixed = 0
    dropped = 0
    all_rows = []

    for route_no, rows in routes.items():
        rows.sort(key=lambda r: int(float(r.get("Stop_Order", 0))))
        anchors = [
            (i, parse_float(r["latitude"]), parse_float(r["longitude"]))
            for i, r in enumerate(rows)
            if r.get("Filled_By") == "Original"
            and valid_coord(parse_float(r["latitude"]), parse_float(r["longitude"]))
        ]

        for i, r in enumerate(rows):
            if r.get("Filled_By") == "Original":
                continue
            prev_a = next(((j, la, lo) for j, la, lo in anchors if j < i), None)
            next_a = next(((j, la, lo) for j, la, lo in anchors if j > i), None)
            if prev_a and next_a:
                pi, plat, plon = prev_a
                ni, nlat, nlon = next_a
                frac = (i - pi) / (ni - pi) if ni != pi else 0.5
                r["latitude"] = plat + frac * (nlat - plat)
                r["longitude"] = plon + frac * (nlon - plon)
                r["Filled_By"] = "Interpolated between neighbors"
                fixed += 1
            elif prev_a:
                r["latitude"] = prev_a[1]
                r["longitude"] = prev_a[2]
                r["Filled_By"] = "Extrapolated from previous"
                fixed += 1
            elif next_a:
                r["latitude"] = next_a[1]
                r["longitude"] = next_a[2]
                r["Filled_By"] = "Extrapolated from next"
                fixed += 1

        cleaned = []
        for r in rows:
            lat = parse_float(r.get("latitude"))
            lon = parse_float(r.get("longitude"))
            if not valid_coord(lat, lon):
                dropped += 1
                continue
            if cleaned:
                pl = parse_float(cleaned[-1]["latitude"])
                plo = parse_float(cleaned[-1]["longitude"])
                if haversine(pl, plo, lat, lon) > MAX_BUS_LEG_KM:
                    dropped += 1
                    continue
            cleaned.append(r)

        for j, r in enumerate(cleaned, 1):
            r["Stop_Order"] = j
        all_rows.extend(cleaned)

    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(all_rows)

    return fixed, dropped
