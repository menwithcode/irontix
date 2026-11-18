// A street map for a route (Leaflet + OpenStreetMap), loaded only when a map is first shown.
// Every call returns null when the map cannot be used, so the page falls back to the plain route line.
// Recording never depends on this file.

export const TILES = "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png";
export const ATTRIBUTION = "&copy; OpenStreetMap contributors";

let leaflet = null;          // null: not tried yet, false: not available

async function load() {
  if (leaflet !== null) return leaflet;
  try {
    const mod = await import("leaflet");
    leaflet = mod.default && mod.default.map ? mod.default : mod;
    try { await import("leaflet/dist/leaflet.css"); } catch { /* styles are optional in tests */ }
  } catch { leaflet = false; }
  return leaflet;
}

const latlngs = (route) => route.map((p) => [p[0], p[1]]);

// Shows a map inside `el`. `follow`: keep the latest point in view (live recording).
export async function showMap(el, route = [], { follow = false } = {}) {
  const L = await load();
  if (!L || !el) return null;
  let map;
  try {
    map = L.map(el, { zoomControl: true, attributionControl: true });
    L.tileLayer(TILES, { maxZoom: 19, attribution: ATTRIBUTION }).addTo(map);
  } catch { return null; }
  const line = L.polyline([], { color: "#2563eb", weight: 5, opacity: 0.9 }).addTo(map);
  const here = L.circleMarker([0, 0], { radius: 7, color: "#fff", weight: 2, fillColor: "#2563eb", fillOpacity: 1 });
  const startDot = L.circleMarker([0, 0], { radius: 6, color: "#fff", weight: 2, fillColor: "#16a34a", fillOpacity: 1 });
  const endDot = L.circleMarker([0, 0], { radius: 6, color: "#fff", weight: 2, fillColor: "#dc2626", fillOpacity: 1 });
  const ring = L.circle([0, 0], { radius: 1, color: "#2563eb", weight: 1, fillColor: "#2563eb", fillOpacity: 0.12 });
  let placed = false, dead = false;
  map.setView([20, 0], 2);

  const handle = {
    // live: draw the route so far and keep the current point in view
    update(points) {
      if (dead || !points.length) return;
      const ll = latlngs(points), last = ll[ll.length - 1];
      line.setLatLngs(ll);
      if (!map.hasLayer(here)) here.addTo(map);
      here.setLatLng(last);
      if (!placed) { map.setView(last, 17); placed = true; } else if (follow) map.panTo(last);
    },
    // where the phone thinks it is right now, with how far off it might be (shown even when too rough to count)
    locate(lat, lon, accuracy) {
      if (dead || !Number.isFinite(lat) || !Number.isFinite(lon) || accuracy > 1500) return;   // rougher than this is only a city guess
      if (!map.hasLayer(ring)) ring.addTo(map);
      ring.setLatLng([lat, lon]); ring.setRadius(Math.max(5, accuracy || 5));
      if (!map.hasLayer(here)) here.addTo(map);
      here.setLatLng([lat, lon]);
      if (!placed) { map.setView([lat, lon], accuracy > 150 ? 15 : accuracy > 40 ? 16 : 17); placed = true; } else if (follow) map.panTo([lat, lon]);
    },
    // finished: show the whole route with a start and an end dot
    fit(points) {
      if (dead || !points.length) return;
      const ll = latlngs(points);
      line.setLatLngs(ll);
      startDot.setLatLng(ll[0]).addTo(map);
      endDot.setLatLng(ll[ll.length - 1]).addTo(map);
      if (ll.length > 1) map.fitBounds(line.getBounds(), { padding: [24, 24], maxZoom: 18 });
      else map.setView(ll[0], 16);
    },
    resize() { if (!dead) map.invalidateSize(); },
    destroy() { if (!dead) { dead = true; try { map.remove(); } catch { /* already gone */ } } },
    get map() { return map; },
    get line() { return line; },
  };
  if (route.length) handle.fit(route);
  setTimeout(() => handle.resize(), 60);
  return handle;
}
