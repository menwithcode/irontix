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

(async () => {
  const dom = new JSDOM(html.replace(/<script[^>]*src="[^"]*"[^>]*><\/script>/g, "").replace(/<link[^>]*>/g, ""), { url: "http://localhost:5174/", runScripts: "outside-only", pretendToBeVisual: true });
  const w = dom.window;
  w.fetch = (u, o) => fetch(u, o); w.scrollTo = () => {}; w.confirm = () => true;
  w.localStorage.setItem("at", tok.at); w.localStorage.setItem("rt", tok.rt); w.localStorage.setItem("dev", tok.dev); w.localStorage.setItem("em", "smoke@example.com");
  const errors = [];
  w.addEventListener("error", (e) => errors.push(e.message));
  w.addEventListener("unhandledrejection", (e) => errors.push(String(e.reason)));
  w.eval(js.replace(/^import\s.*$/m, "").replace(/export\{[^}]*\};?\s*$/, ""));
  const $ = (id) => w.document.getElementById(id);
  const q = (sel) => w.document.querySelector(sel);
  const qa = (sel) => [...w.document.querySelectorAll(sel)];
  const click = (sel) => { const el = q(sel); if (!el) throw new Error("missing " + sel); el.click(); };
  const openToday = async () => { click('.pills [data-act="today"]'); await sleep(300); if ($("player").classList.contains("hidden")) { if (q('[data-act="train-anyway"]')) { click('[data-act="train-anyway"]'); await sleep(200); } if (q('#sheet-content [data-act="pl-start"]')) { click('#sheet-content [data-act="pl-start"]'); await sleep(300); } } };
  const inp = (el, v) => { el.value = v; el.dispatchEvent(new w.Event("input", { bubbles: true })); };
  const sheet = () => $("sheet-content").textContent;
  const thread = () => $("thread").textContent;

  await sleep(2500);
  $("ob-age").value = "27";
  click('#ob-level .choice[data-val="medium"]'); click('#ob-plan .choice[data-val="ppl_6day"]');
  $("onboard-form").dispatchEvent(new w.Event("submit", { cancelable: true, bubbles: true }));
  await sleep(2500);

  check("chips offer Take a break and Recovery week", /Take a break/.test($("chips").textContent) && /Recovery week/.test($("chips").textContent));
  click('#chips [data-act="pause-sheet"]'); await sleep(200);
  check("break reasons say what they do to the streak", qa("#pz-reason .choice").length === 5 && /Holiday or trip/.test(sheet()) && /streak will reset/.test(sheet()) && /streak stays safe/.test(sheet()));
  click('#pz-reason .choice[data-val="travelling"]'); click('[data-act="do-pause"]'); await sleep(1800);
  check("a holiday pause warns that the streak will reset", /streak will reset/.test(thread()) && !/streak is safe/.test(thread()), thread().slice(-200));
  await openToday();
  check("the paused screen tells the truth about the streak", /Plan paused/.test(sheet()) && /streak resets/.test(sheet()), sheet().slice(0, 200));
  click('#sheet-content [data-act="resume"]'); await sleep(1800);

  click('#chips [data-act="recovery-week-sheet"]'); await sleep(200);
  check("recovery week sheet explains itself", /Recovery week/.test(sheet()) && /Nothing is judged/.test(sheet()) && /always your choice/.test(sheet()));
  click('[data-act="recovery-week-start"]'); await sleep(1800);
  check("starting a recovery week is confirmed and shown", /Recovery week started/.test(thread()) && /Recovery week on/.test($("chips").textContent));
  await openToday();
  inp(q(".setrow4 .pl-w"), "4");
  click(".setrow4 .check"); await sleep(100);
  click('[data-act="pl-mark"]'); await sleep(2200);
  check("in a recovery week a very light weight asks nothing", !/Are you sure/.test(sheet()) && /Recovery week: nice and easy/.test(thread()), sheet().slice(0, 100) + " | " + thread().slice(-150));
  click('[data-act="pl-close"]'); await sleep(300);
  click('#chips [data-act="recovery-week-sheet"]'); await sleep(200);
  click('[data-act="recovery-week-end"]'); await sleep(1800);
  check("the recovery week can be ended", /Recovery week ended/.test(thread()) && !/Recovery week on/.test($("chips").textContent));

  await openToday();
  const h = async () => (await (await fetch("http://127.0.0.1:5070/v1/gym/history?days=2", { headers: { Authorization: "Bearer " + tok.at, "X-Device-Id": tok.dev } })).json()).days;
  const before = (await h())[0].exercises.length;
  for (let i = 0; i < 4 && /Done today/.test($("pl-body").textContent); i++) { click('[data-act="pl-next"]'); await sleep(150); }
  // a light day outside a recovery week: asks, then counts as the week's recovery day
  inp(q(".setrow4 .pl-w"), "4");
  click(".setrow4 .check"); await sleep(100);
  click('[data-act="pl-mark"]'); await sleep(400);
  check("a very light weight asks first", /Are you sure/.test(sheet()) && /much lighter/.test(sheet()), "SHEET[" + sheet().slice(0, 120) + "] THREAD[" + thread().slice(-220) + "] PLAYER[" + $("pl-body").textContent.slice(0, 120) + "]");
  click('[data-act="weights-ok"]'); await sleep(2200);
  check("a confirmed light day counts as this week's recovery day", /recovery day this week/.test(thread()), thread().slice(-250));
  check("and the coach does not claim any progress change", !/moves up|next time use/.test(thread().slice(-250)));
  inp(q(".setrow4 .pl-w"), "4");
  click(".setrow4 .check"); await sleep(100);
  click('[data-act="pl-mark"]'); await sleep(400);
  if (/Are you sure/.test(sheet())) { click('[data-act="weights-ok"]'); await sleep(2200); }
  check("a second light day offers a recovery week", /already used/.test(thread()) && /Make this a recovery week/.test(thread()), thread().slice(-300));
  click('#thread [data-act="recovery-week-start"]'); await sleep(1800);
  check("the offer button starts the recovery week", /Recovery week started/.test(thread()) && /Recovery week on/.test($("chips").textContent));
  check("no script errors", errors.length === 0, errors.join(" | "));
  const failed = results.filter((x) => !x).length;
  console.log(`\n${results.length - failed}/${results.length} checks passed`);
  process.exit(failed ? 1 : 0);
})();
