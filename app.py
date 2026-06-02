"""Kolkata Route Guide — Flask API for fastest & cheapest routes."""

from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory

from planner import RoutePlanner

app = Flask(__name__, static_folder="static", static_url_path="")
DATA_DIR = Path(__file__).parent
planner = RoutePlanner(DATA_DIR)


@app.before_request
def ensure_graph():
    if planner.graph is None:
        planner.load()


@app.route("/")
def index():
    return send_from_directory("static", "index.html")


@app.route("/api/health")
def health():
    g = planner.graph
    cache_path = DATA_DIR / "data" / "geocode_cache.json"
    geocoded = 0
    if cache_path.exists():
        import json

        with open(cache_path, encoding="utf-8") as f:
            cache = json.load(f)
        geocoded = sum(1 for v in cache.values() if v.get("lat"))
    return jsonify(
        {
            "status": "ok",
            "stops": len(g.nodes()) if g else 0,
            "edges": len(g.edges()) if g else 0,
            "geocoded_points": geocoded,
        }
    )


@app.route("/api/reload")
def reload_graph():
    planner.graph = None
    planner.load()
    g = planner.graph
    return jsonify({"ok": True, "stops": len(g.nodes()), "edges": len(g.edges())})


@app.route("/api/stops")
def stops():
    q = request.args.get("q", "").strip()
    if q:
        return jsonify(planner.search_stops(q))
    return jsonify(planner.stops[:200])


@app.route("/api/route")
def route():
    origin = request.args.get("from", "").strip()
    destination = request.args.get("to", "").strip()
    objective = request.args.get("objective", "both").strip().lower()

    if not origin or not destination:
        return jsonify({"ok": False, "error": "Provide 'from' and 'to' parameters"}), 400

    if objective in ("fastest", "time"):
        return jsonify(planner.find_route(origin, destination, "fastest"))
    if objective in ("cheapest", "cost"):
        return jsonify(planner.find_route(origin, destination, "cheapest"))
    return jsonify(planner.compare_routes(origin, destination))


if __name__ == "__main__":
    print("Loading Kolkata transport graph...")
    planner.load()
    print(f"Ready: {len(planner.graph.nodes)} stops, {len(planner.graph.edges)} connections")
    app.run(host="127.0.0.1", port=5000, debug=True)
