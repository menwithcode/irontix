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
  click('#ob-level .choice[data-val="medium"]'); click('#ob-plan .choice[data-val="ppl_3day"]');
  $("onboard-form").dispatchEvent(new w.Event("submit", { cancelable: true, bubbles: true }));
  await sleep(2500);

  check("the 3-day plan has a recovery WEEK chip but no recovery DAY chip", /Recovery week/.test($("chips").textContent) && !/Recovery day/.test($("chips").textContent) && !/Cover yesterday/.test($("chips").textContent), $("chips").textContent);
  await openToday();
  inp(q(".setrow4 .pl-w"), "4");
  click(".setrow4 .check"); await sleep(100);
  click('[data-act="pl-mark"]'); await sleep(400);
  check("a very light weight asks first (25% rule)", /Are you sure/.test(sheet()) && /much lighter/.test(sheet()));
  click('[data-act="weights-ok"]'); await sleep(2200);
  check("a confirmed light day is saved as a light day, not a recovery day", /light day/.test(thread()) && !/recovery day this week/.test(thread()), thread().slice(-250));
  check("and it offers a recovery week", /Make this a recovery week/.test(thread()));
  click('#thread [data-act="recovery-week-start"]'); await sleep(1800);
  check("the offer starts a recovery week", /Recovery week started/.test(thread()) && /Recovery week on/.test($("chips").textContent));
  const r = await fetch("http://127.0.0.1:5070/v1/gym/recovery", { method: "POST", headers: { Authorization: "Bearer " + tok.at, "X-Device-Id": tok.dev, "Content-Type": "application/json" }, body: "{}" });
  check("the server refuses a recovery day on the 3-day plan", r.status === 422);
  check("no script errors", errors.length === 0, errors.join(" | "));
  const failed = results.filter((x) => !x).length;
  console.log(`\n${results.length - failed}/${results.length} checks passed`);
  process.exit(failed ? 1 : 0);
})();
