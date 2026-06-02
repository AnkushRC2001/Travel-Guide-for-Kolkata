const fromInput = document.getElementById("from-input");
const toInput = document.getElementById("to-input");
const fromSuggestions = document.getElementById("from-suggestions");
const toSuggestions = document.getElementById("to-suggestions");
const form = document.getElementById("search-form");
const statusEl = document.getElementById("status");
const resultsPanel = document.getElementById("results-panel");
const routeCard = document.getElementById("route-card");
const legsList = document.getElementById("legs-list");
const searchBtn = document.getElementById("search-btn");

let map;
let routeLayer;
let currentData = { fastest: null, cheapest: null };
let activeTab = "fastest";

function initMap() {
  map = L.map("map", { zoomControl: true }).setView([22.57, 88.36], 12);
  L.tileLayer("https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png", {
    attribution: "&copy; OpenStreetMap &copy; CARTO",
    subdomains: "abcd",
    maxZoom: 19,
  }).addTo(map);
  routeLayer = L.layerGroup().addTo(map);
}

function debounce(fn, ms) {
  let t;
  return (...args) => {
    clearTimeout(t);
    t = setTimeout(() => fn(...args), ms);
  };
}

async function fetchStops(q) {
  const res = await fetch(`/api/stops?q=${encodeURIComponent(q)}`);
  return res.json();
}

function setupAutocomplete(input, listEl) {
  const show = debounce(async () => {
    const q = input.value.trim();
    if (q.length < 2) {
      listEl.classList.add("hidden");
      return;
    }
    const stops = await fetchStops(q);
    listEl.innerHTML = stops
      .map((s) => `<li data-name="${s.name}">${s.name}</li>`)
      .join("");
    listEl.classList.remove("hidden");
    listEl.querySelectorAll("li").forEach((li) => {
      li.addEventListener("mousedown", (e) => {
        e.preventDefault();
        input.value = li.dataset.name;
        listEl.classList.add("hidden");
      });
    });
  }, 250);

  input.addEventListener("input", show);
  input.addEventListener("blur", () =>
    setTimeout(() => listEl.classList.add("hidden"), 180)
  );
}

function formatRoute(route) {
  if (!route.ok) {
    return `<p class="status error">${route.error}</p>`;
  }

  const s = route.summary;
  return `
    <h3>${route.label}</h3>
    <p class="route-endpoints">${route.origin.name} → ${route.destination.name}</p>
    <div class="meta-grid">
      <div class="meta-item"><span>Time</span><strong>${s.total_time_min} min</strong></div>
      <div class="meta-item"><span>Cost</span><strong>₹${s.total_cost_inr}</strong></div>
      <div class="meta-item"><span>Distance</span><strong>${s.total_distance_km} km</strong></div>
      <div class="meta-item"><span>Stops</span><strong>${s.num_stops}</strong></div>
    </div>
  `;
}

function renderLegs(route) {
  if (!route.ok) {
    legsList.innerHTML = "";
    return;
  }
  legsList.innerHTML = route.legs
    .map((leg) => {
      const extra =
        leg.mode === "bus" && leg.route
          ? ` · Route ${leg.route}`
          : leg.mode === "metro" && leg.line
            ? ` · ${leg.line}`
            : "";
      const board = leg.boarding ? " · board" : "";
      return `
        <li>
          <span class="leg-badge ${leg.mode}">${leg.mode}</span>
          <div class="leg-detail">
            <div>${leg.from} → ${leg.to}${extra}</div>
            <small>${leg.distance_km} km · ${leg.time_min} min · ₹${leg.cost_inr}${board}</small>
          </div>
        </li>
      `;
    })
    .join("");
}

function drawRoute(route) {
  routeLayer.clearLayers();
  if (!route.ok || !route.stops.length) return;

  const latlngs = route.stops
    .filter((s) => s.lat != null && s.lng != null)
    .map((s) => [s.lat, s.lng]);

  if (latlngs.length) {
    L.polyline(latlngs, {
      color: "#e3051b",
      weight: 5,
      opacity: 1,
      lineCap: "square",
    }).addTo(routeLayer);
    map.fitBounds(L.latLngBounds(latlngs), { padding: [48, 48] });
  }

  route.stops.forEach((s, i) => {
    if (s.lat == null) return;
    const isStart = i === 0;
    const isEnd = i === route.stops.length - 1;
    L.circleMarker([s.lat, s.lng], {
      radius: isStart || isEnd ? 10 : 5,
      fillColor: isStart ? "#0055a4" : isEnd ? "#e3051b" : "#ffcc00",
      color: "#121212",
      weight: 3,
      fillOpacity: 1,
    })
      .bindPopup(`<strong>${s.name}</strong>`)
      .addTo(routeLayer);
  });
}

function showTab(tab) {
  activeTab = tab;
  document.querySelectorAll(".tab").forEach((t) => {
    t.classList.toggle("active", t.dataset.tab === tab);
  });
  const route = currentData[tab];
  routeCard.innerHTML = formatRoute(route);
  renderLegs(route);
  drawRoute(route);
}

document.querySelectorAll(".tab").forEach((btn) => {
  btn.addEventListener("click", () => showTab(btn.dataset.tab));
});

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  const from = fromInput.value.trim();
  const to = toInput.value.trim();
  if (!from || !to) return;

  searchBtn.disabled = true;
  statusEl.textContent = "Computing fastest and cheapest routes…";
  statusEl.classList.remove("error");
  resultsPanel.classList.add("hidden");

  try {
    const res = await fetch(
      `/api/route?from=${encodeURIComponent(from)}&to=${encodeURIComponent(to)}`
    );
    const data = await res.json();
    currentData.fastest = data.fastest;
    currentData.cheapest = data.cheapest;

    if (!data.fastest?.ok && !data.cheapest?.ok) {
      statusEl.textContent =
        data.fastest?.error || data.cheapest?.error || "No route found";
      statusEl.classList.add("error");
      return;
    }

    statusEl.textContent = "Select Fastest or Cheapest to compare.";
    resultsPanel.classList.remove("hidden");
    showTab(activeTab);
  } catch {
    statusEl.textContent = "Server offline — run: python app.py";
    statusEl.classList.add("error");
  } finally {
    searchBtn.disabled = false;
  }
});

setupAutocomplete(fromInput, fromSuggestions);
setupAutocomplete(toInput, toSuggestions);
initMap();

fetch("/api/health")
  .then((r) => r.json())
  .then((h) => {
    statusEl.textContent = `${h.stops} geocoded stops · ${h.edges} links ready.`;
  })
  .catch(() => {
    statusEl.textContent = "Start server: python app.py";
    statusEl.classList.add("error");
  });
