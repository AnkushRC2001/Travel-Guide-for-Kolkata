# Kolkata Multimodal Route Planner

A Python-based multimodal route planning system for Kolkata that integrates Bus and Metro networks to find the fastest commute options.

##  Features

- **Multimodal Routing**: Seamlessly combines Bus and Metro networks.
- **Smart Transfers**: Automatically identifies walking connections between bus stops and metro stations using spatial indexing (`BallTree`).
- **Graph-Based Pathfinding**: Uses `NetworkX` to calculate the shortest path based on travel time.
- **Data Cleaning & Interpolation**: Includes scripts to clean raw route data and fill missing geospatial coordinates.
- **Interactive Route Guide**: Provides a step-by-step itinerary with distance and time estimates.

## 🛠️ Dependencies

The project requires the following Python libraries:

- `pandas`
- `numpy`
- `networkx`
- `scikit-learn`
- `sentence-transformers` (for advanced text matching, if enabled)

Install them via pip:

```bash
pip install pandas numpy networkx scikit-learn sentence-transformers
```

##  Project Structure

- **`Untitled.ipynb`**: The main application notebook containing the routing logic, graph construction, and query interface.
- **`Creating-Cleaned-CSV-File.ipynb`**: Data preprocessing notebook used to clean route data and interpolate missing GPS coordinates.
- **`kolkata_bus_routes_filled.csv`**: Processed bus network data.
- **`kolkata_metro_filled.csv`**: Processed metro network data.
- **`Pseudo-Code.txt`**: High-level logic outline for the routing algorithm.

##  Web App (Fastest vs Cheapest)

A browser-based route finder compares **fastest** (minimum time) and **cheapest** (minimum fare) routes between any two stops.

### Accurate geocoding (run first)

Stops are geocoded with the **Photon API** (OpenStreetMap), constrained to Greater Kolkata, plus verified coordinates for all metro stations.

```bash
# Full geocode (~15–25 min for all bus stops) + rebuild CSVs
python scripts/rebuild_coordinates.py

# Metro only (fast, uses verified station coords)
python scripts/rebuild_coordinates.py --metro-only

# Rebuild route files from existing cache without API calls
python scripts/rebuild_coordinates.py --skip-geocode
```

Outputs: `data/geocode_cache.json`, updated `kolkata_*_filled.csv` files.

**Repair bad bus hops** (removes legs >2.5 km from bad geocodes):

```bash
python -c "from planner.route_repair import repair_bus_filled; from pathlib import Path; repair_bus_filled(Path('kolkata_bus_routes_filled.csv'))"
```

### Routing model (v2)

- **Directed** bus/metro edges — you can only move along actual route corridors (no random shortcuts).
- **Canonical stop positions** — median of verified geocodes per stop name.
- **Transfer walks only** — no dense 350 m walk mesh that created fake paths.
- **Boarding fares** — bus ₹12 + distance; metro token-style slabs + ₹18 boarding.
- **Path validation** — rejects unrealistic detours.

### Run the website

```bash
pip install -r requirements.txt
python app.py
```

Open **http://127.0.0.1:5000** in your browser. Enter Point A and Point B (e.g. `Esplanade` → `Salt Lake Sector V`), then switch between the **Fastest** and **Cheapest** tabs.

### API

```
GET /api/route?from=Esplanade&to=Saltlake Sector V
```

Returns both `fastest` and `cheapest` itineraries with step-by-step legs, time, cost, and map coordinates.

## 🚦 Notebook Usage

1. **Data Preparation**:
   Ensure `kolkata_bus_routes_filled.csv` and `kolkata_metro_filled.csv` are present. If not, run `Creating-Cleaned-CSV-File.ipynb` to generate them.

2. **Run the Planner**:
   Open `Untitled.ipynb` and run all cells, or use the web app above.

##  How It Works

1. **Graph Construction**: Builds separate graphs for Bus and Metro networks.
2. **Integration**: Merges them into a single multimodal graph.
3. **Walking Edges**: Adds walking connections between nearby stops (default < 300m) and transfers (default < 500m).
4. **Pathfinding**: Uses Dijkstra's algorithm (via NetworkX) to find the route with the minimum total travel time.
