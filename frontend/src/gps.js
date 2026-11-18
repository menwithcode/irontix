// Pure helpers for recording a run, walk or cycle. No page code here, so it can be tested in Node.
// Times are in milliseconds, distances in metres, speeds in metres per second.

export const KINDS = ["run", "walk", "cycle"];
export const KIND_LABEL = { run: "Run", walk: "Walk", cycle: "Cycle" };

// maxSpeed: faster than this between two points is a GPS jump, not movement.
// minMove: a point closer than this to the last kept point is standing still (GPS wobble).
export const LIMITS = {
  walk: { maxSpeed: 5, minMove: 3 },
  run: { maxSpeed: 12, minMove: 3 },
  cycle: { maxSpeed: 25, minMove: 4 },
};
export const MAX_ACCURACY_M = 30;     // points less accurate than this are ignored
export const MOVING_MPS = 0.5;        // slower than this does not count as moving time
export const GAP_AFTER_S = 30;        // no location for this long while recording is a gap
export const BRIDGE_MAX_S = 600;      // a gap up to this long may be joined with a straight line
export const JUMPS_BEFORE_REANCHOR = 3;
export const ROUTE_POINTS = 600;

const R = 6371000;
const rad = (d) => (d * Math.PI) / 180;

export function haversine(lat1, lon1, lat2, lon2) {
  const dLat = rad(lat2 - lat1), dLon = rad(lon2 - lon1);
  const a = Math.sin(dLat / 2) ** 2 + Math.cos(rad(lat1)) * Math.cos(rad(lat2)) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.asin(Math.min(1, Math.sqrt(a)));
}

// ---------------------------------------------------------------- route thinning
function perpendicular(p, a, b) {
  // distance in metres from p to the segment a-b, on a small local flat map
  const k = Math.cos(rad(a[0]));
  const px = (p[1] - a[1]) * k * 111320, py = (p[0] - a[0]) * 110540;
  const bx = (b[1] - a[1]) * k * 111320, by = (b[0] - a[0]) * 110540;
  const len2 = bx * bx + by * by;
  if (!len2) return Math.hypot(px, py);
  const t = Math.max(0, Math.min(1, (px * bx + py * by) / len2));
  return Math.hypot(px - t * bx, py - t * by);
}

export function simplify(points, tolerance = 2, maxPoints = ROUTE_POINTS) {
  if (points.length <= 2) return points.slice();
  const keep = new Uint8Array(points.length);
  keep[0] = keep[points.length - 1] = 1;
  const stack = [[0, points.length - 1]];
  while (stack.length) {
    const [s, e] = stack.pop();
    let worst = 0, at = -1;
    for (let i = s + 1; i < e; i++) {
      const d = perpendicular(points[i], points[s], points[e]);
      if (d > worst) { worst = d; at = i; }
    }
    if (at >= 0 && worst > tolerance) { keep[at] = 1; stack.push([s, at], [at, e]); }
  }
  let out = points.filter((_, i) => keep[i]);
  if (out.length > maxPoints) {
    const step = (out.length - 1) / (maxPoints - 1);
    out = Array.from({ length: maxPoints }, (_, i) => out[Math.round(i * step)]);
  }
  return out;
}

// ---------------------------------------------------------------- the tracker
export function createTracker(kind, startMs) {
  if (!LIMITS[kind]) throw new Error("kind must be run, walk or cycle");
  return restore({
    kind, startMs, state: "recording", pausedMs: 0, pauseStart: null, last: null, distance: 0, moving: 0, gap: 0,
    jumps: 0, rejected: 0, route: [], recent: [],
  });
}

export function restore(saved) {
  const T = JSON.parse(JSON.stringify(saved));
  const lim = LIMITS[T.kind];

  const elapsedMs = (now) => Math.max(0, now - T.startMs - T.pausedMs - (T.state === "paused" ? now - T.pauseStart : 0));

  function addPoint(p) {
    // p: { lat, lon, accuracy, t }. Returns { kept, reason }.
    if (T.state !== "recording") return { kept: false, reason: "paused" };
    if (!(p.accuracy <= MAX_ACCURACY_M)) { T.rejected += 1; return { kept: false, reason: "weak signal" }; }
    const secs = Math.max(0, Math.round((p.t - T.startMs - T.pausedMs) / 1000));
    if (!T.last) {
      T.last = { lat: p.lat, lon: p.lon, t: p.t };
      T.route.push([p.lat, p.lon, secs]);
      return { kept: true, reason: "first point" };
    }
    const dt = (p.t - T.last.t) / 1000;
    if (dt <= 0) return { kept: false, reason: "old point" };
    const d = haversine(T.last.lat, T.last.lon, p.lat, p.lon);
    if (d < lim.minMove) return { kept: false, reason: "standing still" };
    const speed = d / dt;
    if (speed > lim.maxSpeed) {
      T.jumps += 1;
      if (T.jumps < JUMPS_BEFORE_REANCHOR) { T.rejected += 1; return { kept: false, reason: "jump" }; }
      // several far-away points in a row: the old position was wrong, start again from here without adding distance
      T.jumps = 0;
      T.gap += Math.round(dt);
      T.last = { lat: p.lat, lon: p.lon, t: p.t };
      T.route.push([p.lat, p.lon, secs]);
      return { kept: true, reason: "re-anchored" };
    }
    T.jumps = 0;
    if (dt > GAP_AFTER_S) {
      T.gap += Math.round(dt);
      if (dt > BRIDGE_MAX_S || speed > lim.maxSpeed * 0.9) {
        // too long or not believable: keep the time, leave the distance out
        T.last = { lat: p.lat, lon: p.lon, t: p.t };
        T.route.push([p.lat, p.lon, secs]);
        return { kept: true, reason: "gap left out" };
      }
    }
    T.distance += d;
    if (speed >= MOVING_MPS) T.moving += dt;
    T.last = { lat: p.lat, lon: p.lon, t: p.t };
    T.route.push([p.lat, p.lon, secs]);
    T.recent.push([p.t, T.distance]);
    while (T.recent.length > 1 && p.t - T.recent[0][0] > 30000) T.recent.shift();
    return { kept: true, reason: "ok" };
  }

  return {
    addPoint,
    pause(now) { if (T.state === "recording") { T.state = "paused"; T.pauseStart = now; } },
    resume(now) {
      if (T.state !== "paused") return;
      T.pausedMs += now - T.pauseStart; T.pauseStart = null; T.state = "recording";
      T.last = null;                       // the first point after a pause starts a new stretch: no distance across the pause
    },
    get state() { return T.state; },
    get kind() { return T.kind; },
    snapshot(now) {
      const win = T.recent.length > 1 ? T.recent[T.recent.length - 1][1] - T.recent[0][1] : 0;
      const winS = T.recent.length > 1 ? (T.recent[T.recent.length - 1][0] - T.recent[0][0]) / 1000 : 0;
      const duration = Math.round(elapsedMs(now) / 1000);
      return {
        state: T.state, kind: T.kind, distance_m: Math.round(T.distance), duration_s: duration,
        moving_s: Math.min(duration, Math.round(T.moving)), gap_s: Math.min(duration, T.gap),
        speed_mps: winS >= 5 ? win / winS : 0,
        signal: T.last && now - T.last.t < 15000 ? "good" : "weak",
        points: T.route.length, route: T.route,
      };
    },
    finish(now) {
      const out = this.result(now);
      if (T.state === "paused") this.resume(now);
      return out;
    },
    result(now) {                          // the activity as it stands, without changing the tracker
      const snap = this.snapshot(now);
      return {
        kind: T.kind, started_at: new Date(T.startMs).toISOString(), ended_at: new Date(now).toISOString(),
        duration_s: snap.duration_s, moving_s: snap.moving_s, gap_s: snap.gap_s, distance_m: snap.distance_m,
        route: simplify(T.route),
      };
    },
    serialize() { return JSON.parse(JSON.stringify(T)); },
  };
}

// ---------------------------------------------------------------- formatting and drawing
export function fmtDuration(s) {
  s = Math.max(0, Math.round(s));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
  const two = (n) => String(n).padStart(2, "0");
  return h ? `${h}:${two(m)}:${two(sec)}` : `${m}:${two(sec)}`;
}

export const fmtKm = (m) => (m / 1000).toFixed(m >= 100000 ? 1 : 2);

export function fmtPace(distanceM, seconds) {              // minutes per kilometre
  if (distanceM < 20 || seconds <= 0) return "--:--";
  const per = seconds / (distanceM / 1000);
  if (per > 5999) return "--:--";
  const total = Math.round(per);
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
}

export const fmtSpeed = (mps) => (mps * 3.6).toFixed(1);   // km per hour

export function routePath(route, w = 300, h = 200, pad = 12) {
  if (!route || route.length < 2) return { d: "", start: null, end: null };
  const lats = route.map((p) => p[0]), lons = route.map((p) => p[1]);
  const minLat = Math.min(...lats), maxLat = Math.max(...lats), minLon = Math.min(...lons), maxLon = Math.max(...lons);
  const k = Math.cos(rad((minLat + maxLat) / 2));
  const spanX = Math.max((maxLon - minLon) * k, 1e-6), spanY = Math.max(maxLat - minLat, 1e-6);
  const scale = Math.min((w - 2 * pad) / spanX, (h - 2 * pad) / spanY);
  const offX = (w - spanX * scale) / 2, offY = (h - spanY * scale) / 2;
  const pt = (p) => [offX + (p[1] - minLon) * k * scale, offY + (maxLat - p[0]) * scale];
  const pts = route.map(pt);
  return {
    d: pts.map((q, i) => `${i ? "L" : "M"}${q[0].toFixed(1)} ${q[1].toFixed(1)}`).join(" "),
    start: pts[0], end: pts[pts.length - 1],
  };
}
