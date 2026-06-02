"""Route-aware directed multimodal graph (bus + metro + transfers)."""

from __future__ import annotations

import csv
import math
from collections import defaultdict
from pathlib import Path

import networkx as nx

from .geocode import METRO_OVERRIDES
from .stop_registry import StopRegistry
from .utils import clean_name, haversine, parse_float, valid_coord

KOLKATA_BBOX = (22.35, 88.20, 22.78, 88.55)
MAX_BUS_LEG_KM = 2.5
MAX_METRO_LEG_KM = 3.5
MAX_WALK_TRANSFER_KM = 0.45
TRANSFER_PENALTY_MIN = 6.0
BUS_BOARDING_MIN = 4.0
METRO_BOARDING_MIN = 5.0
BUS_BOARDING_COST = 12.0
METRO_BOARDING_COST = 18.0


def _bus_travel_min(dist_km: float) -> float:
    speed = 14.0 if dist_km < 1.5 else 18.0
    return (dist_km / speed) * 60 + 0.5


def _metro_travel_min(dist_km: float) -> float:
    return (dist_km / 32.0) * 60 + 0.5


def _walk_travel_min(dist_km: float) -> float:
    return (dist_km / 4.5) * 60


def _bus_leg_cost(dist_km: float, new_boarding: bool) -> float:
    return (BUS_BOARDING_COST if new_boarding else 0.0) + max(8.0, dist_km * 2.2)


def _metro_leg_cost(dist_km: float, new_boarding: bool) -> float:
    if dist_km < 2:
        base = 10.0
    elif dist_km < 5:
        base = 15.0
    elif dist_km < 10:
        base = 20.0
    else:
        base = 25.0
    return (METRO_BOARDING_COST if new_boarding else 0.0) + base


def _load_metro_canonical_order(data_dir: Path) -> dict[tuple[str, str], list[str]]:
    order_map: dict[tuple[str, str], list[str]] = {}
    routes_file = data_dir / "kolkata_metro_routes.csv"
    if not routes_file.exists():
        return order_map
    with open(routes_file, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row.get("Status") != "Operational":
                continue
            line = str(row.get("Line Name", "")).strip()
            color = str(row.get("Color Code", "")).strip()
            names_raw = row.get("Station Names", "")
            if not names_raw or names_raw == "N/A":
                continue
            names = [clean_name(n.strip()) for n in names_raw.split(",")]
            names = [n for n in names if n]
            if names:
                order_map[(line, color)] = names
    return order_map


def _add_edge(G: nx.MultiDiGraph, u: str, v: str, **attrs) -> None:
    if u == v:
        return
    G.add_edge(u, v, **attrs)


def build_bus_edges(
    G: nx.MultiDiGraph, registry: StopRegistry, path: Path
) -> None:
    routes: dict[str, list[tuple[int, str]]] = defaultdict(list)

    with open(path, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            route = str(row.get("Route_No", "")).strip()
            order = parse_float(row.get("Stop_Order"))
            name = clean_name(row.get("stop_name_clean") or row.get("Stop_Name"))
            if not route or not name:
                continue
            coord = registry.get(name)
            if not coord:
                continue
            routes[route].append((int(order or 0), name))

    for route, stops in routes.items():
        stops.sort(key=lambda x: x[0])
        names = [s[1] for s in stops]
        for i in range(len(names) - 1):
            a, b = names[i], names[i + 1]
            if a == b:
                continue
            c1, c2 = registry.get(a), registry.get(b)
            if not c1 or not c2:
                continue
            dist = haversine(c1[0], c1[1], c2[0], c2[1])
            if dist < 0.03 or dist > MAX_BUS_LEG_KM:
                continue
            for u, v in ((a, b), (b, a)):
                _add_edge(
                    G,
                    u,
                    v,
                    mode="bus",
                    route=route,
                    distance=round(dist, 3),
                    time=round(_bus_travel_min(dist), 2),
                    cost=round(_bus_leg_cost(dist, True), 2),
                    boarding=True,
                )
            for n, c in ((a, c1), (b, c2)):
                G.nodes[n]["latitude"] = c[0]
                G.nodes[n]["longitude"] = c[1]
                G.nodes[n]["display_name"] = registry.display.get(n, n.title())


def build_metro_edges(
    G: nx.MultiDiGraph, registry: StopRegistry, path: Path, data_dir: Path
) -> None:
    canonical = _load_metro_canonical_order(data_dir)
    if not canonical:
        return

    for (line, color), stations in canonical.items():
        stations = [s for s in stations if s and registry.get(s)]

        for i in range(len(stations) - 1):
            a, b = stations[i], stations[i + 1]
            c1, c2 = registry.get(a), registry.get(b)
            if not c1 or not c2:
                continue
            dist = haversine(c1[0], c1[1], c2[0], c2[1])
            if dist < 0.03 or dist > MAX_METRO_LEG_KM:
                continue
            for u, v in ((a, b), (b, a)):
                _add_edge(
                    G,
                    u,
                    v,
                    mode="metro",
                    line=line,
                    color=color,
                    distance=round(dist, 3),
                    time=round(_metro_travel_min(dist), 2),
                    cost=round(_metro_leg_cost(dist, True), 2),
                    boarding=True,
                )
            for n, c in ((a, c1), (b, c2)):
                G.nodes[n]["latitude"] = c[0]
                G.nodes[n]["longitude"] = c[1]
                G.nodes[n]["display_name"] = registry.display.get(n, n.title())
                G.nodes[n]["metro_color"] = color


def add_transfer_edges(G: nx.MultiDiGraph, registry: StopRegistry) -> int:
    """Walking transfers between nearby stops (no dense mesh)."""
    stops = registry.all_stops()
    added = 0
    for i, (n1, lat1, lon1, _) in enumerate(stops):
        for j in range(i + 1, len(stops)):
            n2, lat2, lon2, _ = stops[j]
            if n1 == n2:
                continue
            dist = haversine(lat1, lon1, lat2, lon2)
            if dist > MAX_WALK_TRANSFER_KM:
                continue
            t = _walk_travel_min(dist) + TRANSFER_PENALTY_MIN
            for u, v in ((n1, n2), (n2, n1)):
                _add_edge(
                    G,
                    u,
                    v,
                    mode="walk",
                    distance=round(dist, 3),
                    time=round(t, 2),
                    cost=0.0,
                    boarding=False,
                    transfer=True,
                )
            added += 2
    return added


def collapse_graph(G: nx.MultiDiGraph) -> nx.DiGraph:
    """Keep best edge per (u,v) pair for routing."""
    H = nx.DiGraph()
    for u, v, key, data in G.edges(keys=True, data=True):
        if not H.has_edge(u, v) or data["time"] < H[u][v]["time"]:
            H.add_edge(u, v, **data)
    for n, d in G.nodes(data=True):
        H.add_node(n, **d)
    return H


def build_multimodal_graph(data_dir: Path) -> nx.DiGraph:
    registry = StopRegistry()
    registry.load_from_data_dir(data_dir)

    # Apply metro overrides into registry
    for key, (lat, lon, _) in METRO_OVERRIDES.items():
        if valid_coord(lat, lon):
            registry.coords[key] = (lat, lon)
            registry.sources[key] = "verified"

    multi = nx.MultiDiGraph()
    build_bus_edges(multi, registry, data_dir / "kolkata_bus_routes_filled.csv")
    build_metro_edges(
        multi, registry, data_dir / "kolkata_metro_filled.csv", data_dir
    )
    add_transfer_edges(multi, registry)
    G = collapse_graph(multi)
    G.graph["registry"] = registry
    return G
