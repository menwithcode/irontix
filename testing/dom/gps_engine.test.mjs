// Run with: node --test testing/dom/gps_engine.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import {
  createTracker, restore, haversine, simplify, fmtDuration, fmtPace, fmtSpeed, fmtKm, routePath,
} from "../../frontend/src/gps.js";

const T0 = Date.UTC(2026, 10, 15, 6, 0, 0);
const LAT = 12.9, LON = 77.6;
const north = (m) => LAT + m / 110540;                    // metres north of the start
const pt = (m, sec, accuracy = 5) => ({ lat: north(m), lon: LON, accuracy, t: T0 + sec * 1000 });
const near = (a, b, pct) => Math.abs(a - b) <= b * pct;

test("distance between two points", () => {
  assert.equal(haversine(LAT, LON, LAT, LON), 0);
  assert.ok(near(haversine(LAT, LON, LAT + 0.001, LON), 111.2, 0.01));
});

test("a steady 10 minute walk adds up", () => {
  const t = createTracker("walk", T0);
  for (let s = 0; s <= 600; s += 5) t.addPoint(pt(1.4 * s, s));
  const snap = t.snapshot(T0 + 600000);
  assert.ok(near(snap.distance_m, 840, 0.03), String(snap.distance_m));
  assert.equal(snap.duration_s, 600);
  assert.ok(snap.moving_s >= 590, String(snap.moving_s));
  assert.equal(snap.gap_s, 0);
  assert.ok(near(snap.speed_mps, 1.4, 0.1));
});

test("standing still with GPS wobble adds no distance", () => {
  const t = createTracker("run", T0);
  for (let s = 0; s <= 120; s += 2) t.addPoint(pt((s % 3) * 0.8, s));
  assert.equal(t.snapshot(T0 + 120000).distance_m, 0);
});

test("weak signal points are ignored", () => {
  const t = createTracker("run", T0);
  t.addPoint(pt(0, 0));
  assert.equal(t.addPoint(pt(50, 10, 80)).reason, "weak signal");
  assert.equal(t.snapshot(T0 + 10000).distance_m, 0);
});

test("one GPS jump is ignored, three in a row move the starting point without adding distance", () => {
  const t = createTracker("run", T0);
  t.addPoint(pt(0, 0)); t.addPoint(pt(10, 3));
  assert.equal(t.addPoint(pt(5000, 6)).reason, "jump");
  assert.ok(t.snapshot(T0 + 6000).distance_m < 15);
  t.addPoint(pt(5010, 9)); const third = t.addPoint(pt(5020, 12));
  assert.equal(third.reason, "re-anchored");
  assert.ok(t.snapshot(T0 + 12000).distance_m < 15);
  t.addPoint(pt(5032, 15));                                  // normal running again from the new place
  assert.ok(t.snapshot(T0 + 15000).distance_m > 15);
});

test("a short believable gap is joined, a long or impossible one is left out", () => {
  const a = createTracker("walk", T0);
  a.addPoint(pt(0, 0)); a.addPoint(pt(90, 60));              // 1.5 m/s over 60 s with no updates
  const sa = a.snapshot(T0 + 60000);
  assert.ok(near(sa.distance_m, 90, 0.03) && sa.gap_s >= 60);
  const b = createTracker("walk", T0);
  b.addPoint(pt(0, 0)); b.addPoint(pt(900, 700));            // 700 s: too long to guess
  const sb = b.snapshot(T0 + 700000);
  assert.equal(sb.distance_m, 0); assert.ok(sb.gap_s >= 700);
  const c = createTracker("walk", T0);
  c.addPoint(pt(0, 0)); c.addPoint(pt(900, 100));            // 9 m/s on foot: not believable, left out
  assert.equal(c.snapshot(T0 + 100000).distance_m, 0);
});

test("pausing stops the clock and no distance is added across the pause", () => {
  const t = createTracker("run", T0);
  for (let s = 0; s <= 60; s += 3) t.addPoint(pt(3 * s, s));
  t.pause(T0 + 60000);
  assert.equal(t.addPoint(pt(400, 100)).reason, "paused");
  t.resume(T0 + 360000);                                     // five minutes later
  t.addPoint({ lat: north(2000), lon: LON, accuracy: 5, t: T0 + 361000 });   // far away, first point after the pause
  const snap = t.snapshot(T0 + 361000);
  assert.equal(snap.duration_s, 61);
  assert.ok(snap.distance_m < 200, String(snap.distance_m));
});

test("a recording can be saved on the phone and continued", () => {
  const t = createTracker("cycle", T0);
  for (let s = 0; s <= 60; s += 4) t.addPoint(pt(5 * s, s));
  const r = restore(JSON.parse(JSON.stringify(t.serialize())));
  for (let s = 64; s <= 120; s += 4) { t.addPoint(pt(5 * s, s)); r.addPoint(pt(5 * s, s)); }
  assert.equal(r.snapshot(T0 + 120000).distance_m, t.snapshot(T0 + 120000).distance_m);
  const out = r.finish(T0 + 120000);
  assert.equal(out.kind, "cycle");
  assert.ok(out.route.length >= 2 && out.route.length <= 600);
  assert.ok(near(out.distance_m, 600, 0.03));
  assert.ok(Date.parse(out.ended_at) > Date.parse(out.started_at));
});

test("route thinning keeps the shape and the limit", () => {
  const line = Array.from({ length: 1000 }, (_, i) => [north(i), LON, i]);
  assert.equal(simplify(line).length, 2);
  const zig = Array.from({ length: 200 }, (_, i) => [north(i * 5), LON + (i % 2) * 0.0005, i]);
  assert.ok(simplify(zig).length > 150);
  assert.equal(simplify(zig, 2, 50).length, 50);
});

test("numbers read well", () => {
  assert.equal(fmtDuration(3725), "1:02:05");
  assert.equal(fmtDuration(65), "1:05");
  assert.equal(fmtPace(5000, 1500), "5:00");
  assert.equal(fmtPace(0, 0), "--:--");
  assert.equal(fmtSpeed(5), "18.0");
  assert.equal(fmtKm(5020), "5.02");
  const p = routePath([[12.9, 77.6, 0], [12.901, 77.601, 10], [12.902, 77.6, 20]]);
  assert.ok(p.d.startsWith("M") && p.start && p.end);
  assert.equal(routePath([]).d, "");
});
