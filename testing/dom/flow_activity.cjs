// GPS activity flow with a fake location feed. Needs the backend running with GPS_ENABLED=true.
const fs = require("fs");
const path = require("path");
const { JSDOM } = require("jsdom");

const tok = JSON.parse(process.env.TOK);
const dist = path.join(__dirname, "dist");
const html = fs.readFileSync(path.join(dist, "index.html"), "utf8");
const jsFile = fs.readdirSync(path.join(dist, "assets")).find((f) => f.startsWith("main-") && f.endsWith(".js"));
const js = fs.readFileSync(path.join(dist, "assets", jsFile), "utf8");
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const results = [];
const check = (name, ok, extra) => { results.push(ok); console.log((ok ? "PASS " : "FAIL ") + name + (extra && !ok ? " :: " + extra : "")); };
const API = "http://127.0.0.1:5070";
const get = async (p) => (await fetch(API + p, { headers: { Authorization: "Bearer " + tok.at, "X-Device-Id": tok.dev } })).json();
const LAT = 12.9, LON = 77.6;

function boot(storage) {
  const dom = new JSDOM(html.replace(/<script[^>]*src="[^"]*"[^>]*><\/script>/g, "").replace(/<link[^>]*>/g, ""), { url: "http://localhost:5174/", runScripts: "outside-only", pretendToBeVisual: true });
  const w = dom.window;
  w.fetch = (u, o) => fetch(u, o); w.scrollTo = () => {}; w.confirm = () => true;
  for (const [k, v] of Object.entries(storage)) w.localStorage.setItem(k, v);
  const errors = [];
  w.addEventListener("error", (e) => errors.push(e.message));
  w.addEventListener("unhandledrejection", (e) => errors.push(String(e.reason)));
  // a controllable clock that starts 15 minutes ago, so a 10 minute activity ends in the past
  const phone = { clock: Date.now() - 15 * 60 * 1000, ok: null, err: null, watching: 0, cleared: 0 };
  w.Date.now = () => phone.clock;
  Object.defineProperty(w.navigator, "geolocation", {
    configurable: true,
    value: { watchPosition(ok, err) { phone.ok = ok; phone.err = err; phone.watching += 1; return phone.watching; }, clearWatch() { phone.cleared += 1; phone.ok = null; } },
  });
  w.eval(js.replace(/^import\s.*$/m, "").replace(/export\{[^}]*\};?\s*$/, ""));
  const $ = (id) => w.document.getElementById(id);
  const q = (sel) => w.document.querySelector(sel);
  const qa = (sel) => [...w.document.querySelectorAll(sel)];
  const click = (sel) => { const el = q(sel); if (!el) throw new Error("missing " + sel); el.click(); };
  const act = (name, data = {}) => { const b = w.document.createElement("button"); b.dataset.act = name; Object.assign(b.dataset, data); w.document.body.appendChild(b); b.click(); b.remove(); };
  // walk `steps` points, `metres` apart, `secs` seconds apart; north from `from` metres
  let at = 0;
  const walk = async (steps, metres, secs) => {
    for (let i = 0; i < steps; i++) {
      phone.clock += secs * 1000; at += metres;
      phone.ok({ coords: { latitude: LAT + at / 110540, longitude: LON, accuracy: 5 }, timestamp: phone.clock });
    }
    await sleep(20);
  };
  return { dom, w, $, q, qa, click, act, phone, errors, walk, sheet: () => $("sheet-content").textContent, thread: () => $("thread").textContent };
}

(async () => {
  const base = { at: tok.at, rt: tok.rt, dev: tok.dev, em: "gps@example.com" };
  let a = boot(base);
  await sleep(2500);
  a.$("ob-age").value = "27";
  a.click('#ob-level .choice[data-val="medium"]'); a.click('#ob-plan .choice[data-val="ppl_6day"]');
  a.$("onboard-form").dispatchEvent(new a.w.Event("submit", { cancelable: true, bubbles: true }));
  await sleep(2500);

  check("the chat has a Run, walk, cycle chip", !!a.q('#chips [data-act="gps-open"]') && /Run, walk, cycle/.test(a.$("chips").textContent));
  check("a running-person button is in the top bar", !a.$("h-gps").classList.contains("hidden") && a.$("h-gps-dot").classList.contains("hidden"));
  a.click('#h-gps'); await sleep(300);
  check("the start screen offers run, walk and cycle and explains the limits", a.qa("#gps-kinds .choice").length === 3 && /Keep this page open/.test(a.sheet()) && /never the route/.test(a.sheet()));
  a.click('#sheet-content [data-act="gps-start"]'); await sleep(300);
  check("the top-bar button shows a dot while recording", !a.$("h-gps-dot").classList.contains("hidden"));
  check("starting opens the recorder and asks the phone for location", !a.$("gps").classList.contains("hidden") && a.phone.watching === 1 && !!a.phone.ok);

  a.phone.clock += 12000; await sleep(1300);
  check("with no location at all it says GPS is not working or off", /GPS is not working or is switched off, and no location was received/.test(a.$("gps-warn").textContent), a.$("gps-warn").textContent);
  a.phone.ok({ coords: { latitude: LAT, longitude: LON, accuracy: 20000 }, timestamp: a.phone.clock }); await sleep(1300);
  check("a city-level position (internet address) is refused and explained", /only knows your city/.test(a.$("gps-warn").textContent) && !/Location from/.test(a.$("gps-signal").textContent), a.$("gps-warn").textContent);
  a.phone.ok({ coords: { latitude: LAT, longitude: LON, accuracy: 400 }, timestamp: a.phone.clock }); await sleep(1300);
  check("a rough position says it comes from the mobile network, with the accuracy", /comes from the mobile network \(about 400 m off\)/.test(a.$("gps-warn").textContent) && /Location from the mobile network/.test(a.$("gps-signal").textContent), a.$("gps-warn").textContent);
  a.phone.ok({ coords: { latitude: LAT, longitude: LON, accuracy: 110 }, timestamp: a.phone.clock }); await sleep(1300);
  check("a Wi-Fi sized position says Wi-Fi and asks for GPS", /comes from Wi-Fi \(about 110 m off\)/.test(a.$("gps-warn").textContent) && /turn on GPS/.test(a.$("gps-warn").textContent), a.$("gps-warn").textContent);
  await a.walk(60, 15, 5);                                              // 5 minutes at 3 m/s
  check("distance and time follow the location feed", /^0\.8[5-9]$/.test(a.$("gps-dist").textContent) && a.$("gps-clock").textContent === "5:12", a.$("gps-dist").textContent + " " + a.$("gps-clock").textContent);
  check("pace is shown for a run", /^\d+:\d\d$/.test(a.$("gps-p1").textContent) && a.$("gps-p1").textContent !== "--", a.$("gps-p1").textContent);
  check("the route is drawn and the signal is good", !!a.q("#gps-map svg path") && /GPS good/.test(a.$("gps-signal").textContent));
  check("progress is kept on the phone", !!a.w.localStorage.getItem("gps_draft"));

  a.click('[data-act="gps-pause"]'); await sleep(100);
  const before = a.$("gps-dist").textContent;
  check("pausing shows Paused and offers Resume", /Paused/.test(a.$("gps-signal").textContent) && !!a.q('#gps-foot [data-act="gps-continue"]'));
  a.phone.clock += 60000;
  a.phone.ok({ coords: { latitude: LAT + 0.01, longitude: LON, accuracy: 5 }, timestamp: a.phone.clock });
  await sleep(50);
  check("points during a pause add nothing", a.$("gps-dist").textContent === before);
  a.click('[data-act="gps-continue"]'); await sleep(100);
  await a.walk(1, 15, 5); await a.walk(20, 15, 5);
  const d2 = parseFloat(a.$("gps-dist").textContent);
  check("after resuming it carries on from where it was (no jump across the pause)", d2 > 1.1 && d2 < 1.3, String(d2));

  a.click('[data-act="gps-stop"]'); await sleep(200);
  check("stopping shows a summary with Save, Keep going and Discard", /finished/.test(a.$("gps-title").textContent) && !!a.q('[data-act="gps-save"]') && !!a.q('[data-act="gps-keep"]') && !!a.q('[data-act="gps-discard-ask"]') && !!a.q("#gps-body svg path"));
  a.click('[data-act="gps-keep"]'); await sleep(200);
  check("Keep going returns to the recorder", !!a.$("gps-clock") && a.phone.watching >= 2);
  await a.walk(5, 15, 5);
  a.click('[data-act="gps-stop"]'); await sleep(200);
  a.click('[data-act="gps-save"]'); await sleep(1800);
  check("saving closes the recorder and the coach says so", a.$("gps").classList.contains("hidden") && /Saved your/.test(a.thread()), a.thread().slice(-120));
  check("the unfinished copy on the phone is gone", a.w.localStorage.getItem("gps_draft") === null);

  const list = await get("/v1/activity?days=30");
  check("the server has the activity with a route", list.totals.count === 1 && list.totals.distance_m > 1200 && list.activities[0].kind === "run", JSON.stringify(list.totals));
  const detail = await get("/v1/activity/" + list.activities[0].id);
  check("the saved route is thinned", detail.route.length >= 2 && detail.route.length <= 600);

  a.act("gps-list"); await sleep(600);
  check("the list shows it with a total", /1 activity/.test(a.sheet()) && a.qa('#gps-list [data-act="gps-detail"]').length === 1, a.sheet().slice(0, 120));
  a.click('#gps-list [data-act="gps-detail"]'); await sleep(500);
  check("the detail shows the route and a delete button", !!a.q("#sheet-content svg path") && !!a.q('[data-act="gps-delete-ask"]'));
  a.click('[data-act="gps-delete-ask"]'); await sleep(200);
  a.click('#sheet-content [data-act="gps-delete"]'); await sleep(1200);
  check("deleting removes it", (await get("/v1/activity?days=30")).totals.count === 0 && /Nothing recorded yet/.test(a.sheet()));

  // an unfinished recording survives a reload
  a.act("gps-open"); await sleep(200);
  a.click('#sheet-content [data-act="gps-start"]'); await sleep(200);
  await a.walk(40, 15, 5);
  const km = a.$("gps-dist").textContent;
  a.w.dispatchEvent(new a.w.Event("pagehide"));
  const saved = a.w.localStorage.getItem("gps_draft");
  check("a recording is saved when the page is closed", !!saved);
  check("signing out mid-recording is blocked with a clear choice", (a.act("sign-out"), await sleep(200), /Activity in progress/.test(a.sheet()) && !!a.q('[data-act="gps-leave"]')));
  a.dom.window.close();

  const b = boot({ ...base, gps_draft: saved });
  await sleep(2500);
  check("after a reload the coach offers to continue, finish or discard", /unfinished run/.test(b.thread()) && !!b.q('#thread [data-act="gps-resume"]') && !!b.q('#thread [data-act="gps-finish-draft"]'), b.thread().slice(-150));
  b.click('#thread [data-act="gps-draft-discard"]'); await sleep(300);
  check("Discard on an unfinished recording asks first and keeps it", /Discard this activity\?/.test(b.sheet()) && b.w.localStorage.getItem("gps_draft") !== null);
  b.click('[data-act="close-sheet"]'); await sleep(200);
  check("Keep it leaves the unfinished recording stored", b.w.localStorage.getItem("gps_draft") !== null);
  const c = boot({ ...base, gps_draft: saved });                                  // a second tab with the same unfinished recording
  await sleep(2500);
  c.click('#thread [data-act="gps-draft-discard"]'); await sleep(300);
  c.click('[data-act="gps-draft-discard-yes"]'); await sleep(300);
  check("after discarding, the chat message changes and the buttons are gone", /discarded/.test(c.thread()) && !c.q('#thread [data-act="gps-draft-discard"]') && c.w.localStorage.getItem("gps_draft") === null, c.thread().slice(-120));
  c.dom.window.close();
  b.click('#thread [data-act="gps-resume"]'); await sleep(300);
  check("continuing brings back the distance and restarts location", b.$("gps-dist").textContent === km && b.phone.watching === 1, b.$("gps-dist").textContent + " vs " + km);
  b.phone.err({ code: 1, message: "denied" }); await sleep(100);
  check("blocked location is explained and can be retried", /blocked/.test(b.$("gps-warn").textContent) && !!b.q('#gps-foot [data-act="gps-retry"]'), b.$("gps-warn").textContent);
  b.act("gps-retry"); await sleep(100);
  check("trying again restarts the location feed", b.phone.watching === 2 && !!b.q('#gps-foot [data-act="gps-pause"]'));
  b.click('[data-act="gps-stop"]'); await sleep(100);
  b.act("gps-discard"); await sleep(200);
  check("discarding clears everything", b.$("gps").classList.contains("hidden") && b.w.localStorage.getItem("gps_draft") === null);

  // GPS measured nothing (a treadmill, indoors): the person types the distance
  b.act("gps-open"); await sleep(200);
  b.click('#sheet-content [data-act="gps-start"]'); await sleep(200);
  b.phone.clock += 600000; await sleep(1200);
  b.click('[data-act="gps-stop"]'); await sleep(200);
  check("with no distance the summary asks for one", /No distance was recorded/.test(b.$("gps-body").textContent) && !!b.$("gps-manual-km"));
  b.click('[data-act="gps-save"]'); await sleep(300);
  check("saving without a distance is refused", !b.$("gps").classList.contains("hidden") && (await get("/v1/activity?days=30")).totals.count === 0);
  b.$("gps-manual-km").value = "3,5";
  b.click('[data-act="gps-save"]'); await sleep(1800);
  const hand = (await get("/v1/activity?days=30")).activities;
  check("a typed distance saves as entered by hand", hand.length === 1 && hand[0].source === "manual" && hand[0].distance_m === 3500, JSON.stringify(hand.map((x) => [x.source, x.distance_m])));
  b.act("gps-list"); await sleep(600);
  check("the list says it was entered by hand", /entered by hand/.test(b.sheet()));
  b.q('#sheet-content [data-act="gps-detail"]').click(); await sleep(500);
  b.q('[data-act="gps-delete-ask"]').click(); await sleep(200);
  b.q('#sheet-content [data-act="gps-delete"]').click(); await sleep(1000);
  check("no script errors", a.errors.length === 0 && b.errors.length === 0, a.errors.concat(b.errors).join(" | "));
  const failed = results.filter((x) => !x).length;
  console.log(`\n${results.length - failed}/${results.length} checks passed`);
  process.exit(failed ? 1 : 0);
})();
