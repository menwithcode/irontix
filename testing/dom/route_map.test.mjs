// Smoke test for the street map wrapper, using a fake page. Needs HARNESS (a folder with node_modules/jsdom).
// Run with: HARNESS=<folder> node --test testing/dom/route_map.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import path from "node:path";

const HARNESS = process.env.HARNESS || path.join(process.cwd(), "..", "scratchpad", "dom");
const { JSDOM } = createRequire(path.join(HARNESS, "package.json"))("jsdom");
const dom = new JSDOM("<!doctype html><div id='m'></div><div id='n'></div>", { pretendToBeVisual: true });
for (const k of ["window", "document", "navigator", "HTMLElement", "Element", "Node"]) {
  Object.defineProperty(globalThis, k, { value: dom.window[k] ?? dom.window, configurable: true, writable: true });
}
globalThis.window = dom.window;
dom.window.SVGSVGElement.prototype.createSVGRect = () => ({});   // jsdom has no SVG drawing; real browsers do
const { showMap, TILES, ATTRIBUTION } = await import("../../frontend/src/routeMap.js");

const route = [[12.9, 77.6, 0], [12.901, 77.601, 30], [12.902, 77.602, 60]];

test("the tile source and the credit line are the OpenStreetMap ones", () => {
  assert.match(TILES, /tile\.openstreetmap\.org/);
  assert.match(ATTRIBUTION, /OpenStreetMap contributors/);
});

test("no element means no map", async () => {
  assert.equal(await showMap(null, route), null);
});

test("a live map draws the route and follows the latest point", async () => {
  const h = await showMap(dom.window.document.getElementById("m"), [], { follow: true });
  assert.ok(h, "the map should load");
  h.update(route.slice(0, 2));
  assert.equal(h.line.getLatLngs().length, 2);
  h.update(route);
  assert.equal(h.line.getLatLngs().length, 3);
  const c = h.map.getCenter();
  assert.ok(Math.abs(c.lat - 12.902) < 0.01 && Math.abs(c.lng - 77.602) < 0.01, JSON.stringify(c));
  assert.equal(h.map.getZoom(), 17);
  h.destroy();
  assert.doesNotThrow(() => h.update(route));          // safe after it is gone
});

test("a finished route is fitted with a start and an end dot", async () => {
  const h = await showMap(dom.window.document.getElementById("n"), route);
  assert.ok(h);
  assert.equal(h.line.getLatLngs().length, 3);
  let dots = 0;
  h.map.eachLayer((l) => { if (l.options && l.options.fillColor) dots += 1; });
  assert.equal(dots, 2);
  h.destroy();
});

test("a rough position is still shown, with a circle for how far off it might be", async () => {
  const h = await showMap(dom.window.document.getElementById("m"), [], { follow: true });
  assert.ok(h);
  h.locate(12.9, 77.6, 111);
  const c = h.map.getCenter();
  assert.ok(Math.abs(c.lat - 12.9) < 0.01 && Math.abs(c.lng - 77.6) < 0.01, JSON.stringify(c));
  assert.equal(h.map.getZoom(), 16);                    // a 111 m guess is shown at street level, not at world level
  let rings = 0;
  h.map.eachLayer((l) => { if (l.getRadius && l.getRadius() === 111) rings += 1; });
  assert.equal(rings, 1);
  h.locate(NaN, 77.6, 5);                               // a bad value is ignored
  h.locate(28.6, 77.2, 20000);                          // a city-level guess is never shown
  const c2 = h.map.getCenter();
  assert.ok(Math.abs(c2.lat - 12.9) < 0.01, JSON.stringify(c2));
  h.destroy();
});
