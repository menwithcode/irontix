// Rest-day credits through the screens. Needs a user made by testing/tools/make_credit_user.py (TOK has extra "missed").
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

(async () => {
  const dom = new JSDOM(html.replace(/<script[^>]*src="[^"]*"[^>]*><\/script>/g, "").replace(/<link[^>]*>/g, ""), { url: "http://localhost:5174/", runScripts: "outside-only", pretendToBeVisual: true });
  const w = dom.window;
  w.fetch = (u, o) => fetch(u, o); w.scrollTo = () => {}; w.confirm = () => true;
  w.localStorage.setItem("at", tok.at); w.localStorage.setItem("rt", tok.rt); w.localStorage.setItem("dev", tok.dev); w.localStorage.setItem("em", "credits@example.com");
  const errors = [];
  w.addEventListener("error", (e) => errors.push(e.message));
  w.addEventListener("unhandledrejection", (e) => errors.push(String(e.reason)));
  w.eval(js.replace(/^import\s.*$/m, "").replace(/export\{[^}]*\};?\s*$/, ""));
  const $ = (id) => w.document.getElementById(id);
  const q = (sel) => w.document.querySelector(sel);
  const qa = (sel) => [...w.document.querySelectorAll(sel)];
  const click = (sel) => { const el = q(sel); if (!el) throw new Error("missing " + sel); el.click(); };
  const sheet = () => $("sheet-content").textContent;
  const thread = () => $("thread").textContent;

  await sleep(3000);
  const before = await get("/v1/gym/rest-credits");
  check("the seeded account has 3 credits and 2 missed days", before.balance === 3 && JSON.stringify(before.missed) === JSON.stringify(tok.missed), JSON.stringify([before.balance, before.missed, tok.missed]));
  check("the home chat has a Rest-day credits chip with the count", /Rest-day credits \(3\)/.test($("chips").textContent), $("chips").textContent);
  check("the chat offers to use credits for the skipped days", /You skipped/.test(thread()) && !!q('#thread [data-act="credits-use"]'), thread().slice(-200));

  click('#thread [data-act="credits-use"]'); await sleep(1500);
  const after = await get("/v1/gym/rest-credits");
  check("using them covers both days and leaves one credit", after.balance === 1 && after.missed.length === 0 && JSON.stringify(after.covered) === JSON.stringify(tok.missed), JSON.stringify([after.balance, after.missed, after.covered]));
  check("the coach confirms and the chip count drops", /Used 2 rest-day credits/.test(thread()) && /Rest-day credits \(1\)/.test($("chips").textContent), thread().slice(-160));

  click('#chips [data-act="credits-open"]'); await sleep(900);
  check("the credits sheet shows the balance, the block and the days that can be booked off", /1\s*rest-day credit saved/.test(sheet()) && /covered days used in this block/.test(sheet()) && qa('#sheet-content [data-act="credits-use"]').length >= 1, sheet().slice(0, 200));
  const firstDay = q('#sheet-content [data-act="credits-use"]').dataset.days;
  click('#sheet-content [data-act="credits-use"]'); await sleep(1500);
  check("booking a day off covers it", (await get("/v1/gym/rest-credits")).covered.includes(firstDay));
  check("the sheet now offers to give it back", !!q('#sheet-content [data-act="credits-release"]'));
  click('#sheet-content [data-act="credits-release"]'); await sleep(1200);
  const back = await get("/v1/gym/rest-credits");
  check("giving it back returns the credit", back.balance === 1 && !back.covered.includes(firstDay));

  check("no script errors", errors.length === 0, errors.join(" | "));
  const failed = results.filter((x) => !x).length;
  console.log(`\n${results.length - failed}/${results.length} checks passed`);
  process.exit(failed ? 1 : 0);
})();
