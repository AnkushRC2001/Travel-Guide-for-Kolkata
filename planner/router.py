"""Route planning with directed graph and realistic fares."""

from __future__ import annotations

import math
from difflib import get_close_matches
from pathlib import Path

import networkx as nx

from .graph_builder import (
    BUS_BOARDING_COST,
    METRO_BOARDING_COST,
    build_multimodal_graph,
)
from .utils import clean_name, haversine
from .stop_registry import StopRegistry


class RoutePlanner:
    def __init__(self, data_dir: Path | None = None):
        self.data_dir = data_dir or Path(__file__).resolve().parent.parent
        self.graph: nx.DiGraph | None = None
        self.registry: StopRegistry | None = None
        self._stop_list: list[str] = []

    def load(self) -> None:
        self.graph = build_multimodal_graph(self.data_dir)
        self.registry = self.graph.graph.get("registry")
        self._stop_list = sorted(self.graph.nodes())

    @property
    def stops(self) -> list[dict]:
        if self.registry:
            return [
                {"id": n, "name": d, "lat": lat, "lng": lon}
                for n, lat, lon, d in self.registry.all_stops()
            ]
        if not self.graph:
            return []
        return [
            {
                "id": n,
                "name": d.get("display_name", n.title()),
                "lat": d.get("latitude"),
                "lng": d.get("longitude"),
            }
            for n, d in self.graph.nodes(data=True)
        ]

    def _score_match(self, query: str, candidate: str) -> float:
        q, c = query, candidate
        if q == c:
            return 1.0
        if q in c or c in q:
            return 0.85
        matches = get_close_matches(q, [c], n=1, cutoff=0.5)
        return 0.7 if matches else 0.0

    def resolve_stop(self, query: str) -> tuple[str | None, str | None]:
        if not self.graph:
            self.load()
        q = clean_name(query)
        if not q:
            return None, "Empty stop name"

        scored = [
            (self._score_match(q, n), n)
            for n in self._stop_list
            if self._score_match(q, n) > 0
        ]
        scored.sort(reverse=True)
        if scored and scored[0][0] >= 0.7:
            best = scored[0][1]
            disp = self.graph.nodes[best].get("display_name", best.title())
            return best, disp

        return None, f"No stop found matching '{query}'. Try Esplanade, Howrah, Sealdah, or Gariahat."

    def search_stops(self, query: str, limit: int = 12) -> list[dict]:
        if not self.graph:
            self.load()
        q = clean_name(query)
        if not q:
            return self.stops[:limit]

        scored = [
            (self._score_match(q, n), n)
            for n in self._stop_list
            if self._score_match(q, n) > 0.4
        ]
        scored.sort(reverse=True)
        results = []
        for _, n in scored[:limit]:
            d = self.graph.nodes[n]
            results.append(
                {
                    "id": n,
                    "name": d.get("display_name", n.title()),
                    "lat": d.get("latitude"),
                    "lng": d.get("longitude"),
                }
            )
        return results

    def _compute_leg_costs(self, path: list[str]) -> tuple[list[dict], dict]:
        G = self.graph
        legs = []
        total_time = 0.0
        total_cost = 0.0
        total_distance = 0.0
        transfers = 0

        active_bus_route = None
        active_metro_line = None
        prev_mode = None

        for i in range(len(path) - 1):
            u, v = path[i], path[i + 1]
            e = G[u][v]
            mode = e.get("mode", "walk")
            dist = e.get("distance", 0)
            time_min = e.get("time", 0)
            route = e.get("route")
            line = e.get("line")

            leg_cost = 0.0
            boarding = False

            if mode == "walk":
                if prev_mode and prev_mode != "walk":
                    transfers += 1
                leg_cost = 0.0
            elif mode == "bus":
                new_route = route != active_bus_route
                if new_route or prev_mode != "bus":
                    boarding = True
                    leg_cost = BUS_BOARDING_COST + max(8.0, dist * 2.2)
                    if prev_mode and prev_mode != "bus":
                        transfers += 1
                    active_bus_route = route
                else:
                    leg_cost = max(0.0, dist * 2.2)
                active_metro_line = None
            elif mode == "metro":
                new_line = line != active_metro_line
                if new_line or prev_mode != "metro":
                    boarding = True
                    if dist < 2:
                        base = 10.0
                    elif dist < 5:
                        base = 15.0
                    elif dist < 10:
                        base = 20.0
                    else:
                        base = 25.0
                    leg_cost = METRO_BOARDING_COST + base
                    if prev_mode and prev_mode != "metro":
                        transfers += 1
                    active_metro_line = line
                else:
                    leg_cost = 5.0
                active_bus_route = None

            leg = {
                "from": G.nodes[u].get("display_name", u.title()),
                "to": G.nodes[v].get("display_name", v.title()),
                "from_id": u,
                "to_id": v,
                "mode": mode,
                "distance_km": round(dist, 2),
                "time_min": round(time_min, 1),
                "cost_inr": round(leg_cost, 2),
                "route": route,
                "line": line,
                "metro_color": e.get("color"),
                "boarding": boarding,
            }
            legs.append(leg)
            total_time += time_min
            total_cost += leg_cost
            total_distance += dist
            prev_mode = mode

        return legs, {
            "total_time_min": round(total_time, 1),
            "total_cost_inr": round(total_cost, 2),
            "total_distance_km": round(total_distance, 2),
            "num_stops": len(path),
            "transfers": transfers,
        }

    def _validate_path(self, src: str, tgt: str, path: list[str], summary: dict) -> str | None:
        """Reject clearly unrealistic routes."""
        c1 = self.registry.get(src) if self.registry else None
        c2 = self.registry.get(tgt) if self.registry else None
        if not c1 or not c2:
            return None
        direct = haversine(c1[0], c1[1], c2[0], c2[1])
        traveled = summary["total_distance_km"]
        if direct < 0.5 and traveled > 8:
            return "Route looks unrealistic for this short trip — try different stop names."
        if traveled > direct * 4.5 + 6:
            return "Route is too indirect — data may be missing for this corridor."
        if summary["total_time_min"] < 2 and direct > 3:
            return "Travel time too low for distance — try again."
        return None

    def find_route(self, origin: str, destination: str, objective: str) -> dict:
        if not self.graph:
            self.load()

        src, src_msg = self.resolve_stop(origin)
        tgt, tgt_msg = self.resolve_stop(destination)

        if not src:
            return {"ok": False, "error": src_msg}
        if not tgt:
            return {"ok": False, "error": tgt_msg}
        if src == tgt:
            return {"ok": False, "error": "Origin and destination are the same stop"}

        weight = "time" if objective == "fastest" else "cost"
        label = "Fastest route" if objective == "fastest" else "Cheapest route"

        try:
            path = nx.shortest_path(self.graph, src, tgt, weight=weight)
        except nx.NetworkXNoPath:
            return {
                "ok": False,
                "error": (
                    f"No route found between {src_msg} and {tgt_msg}. "
                    "Try major hubs: Esplanade, Howrah, Sealdah, Shyambazar, Saltlake Sector V."
                ),
            }

        legs, summary = self._compute_leg_costs(path)
        warn = self._validate_path(src, tgt, path, summary)
        if warn:
            return {"ok": False, "error": warn}

        return {
            "ok": True,
            "objective": objective,
            "label": label,
            "origin": {"id": src, "name": src_msg},
            "destination": {"id": tgt, "name": tgt_msg},
            "weight": weight,
            "stops": [
                {
                    "id": n,
                    "name": self.graph.nodes[n].get("display_name", n.title()),
                    "lat": self.graph.nodes[n].get("latitude"),
                    "lng": self.graph.nodes[n].get("longitude"),
                }
                for n in path
            ],
            "legs": legs,
            "summary": summary,
        }

    def compare_routes(self, origin: str, destination: str) -> dict:
        return {
            "origin_query": origin,
            "destination_query": destination,
            "fastest": self.find_route(origin, destination, "fastest"),
            "cheapest": self.find_route(origin, destination, "cheapest"),
        }
