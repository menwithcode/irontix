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

  await openToday();
  check("the player opens on a training day", !$("player").classList.contains("hidden"));
  const total = parseInt(/of (\d+)/.exec($("pl-counter").textContent)[1], 10);
  qa(".setrow4 .check").forEach(() => {});
  for (let i = 0; i < 3; i++) qa(".setrow4 .check")[i].click();
  click('[data-act="pl-mark"]'); await sleep(2200);
  click('[data-act="pl-close"]'); await sleep(600);
  const today = await (await fetch("http://127.0.0.1:5070/v1/gym/today", { headers: { Authorization: "Bearer " + tok.at, "X-Device-Id": tok.dev } })).json();
  check("one exercise done is not a finished day", today.status === "lift" && today.progress.done === 1 && today.progress.total === total, JSON.stringify(today.progress) + today.status);
  check("the coach does not say the day is over", !/Nice work|in the books|Rest up/.test($("thread").textContent));
  await openToday();
  check("What to do today reopens the workout where you left off", !$("player").classList.contains("hidden") && /Exercise 2 of/.test($("pl-counter").textContent), $("pl-counter").textContent);
  click('[data-act="pl-close"]'); await sleep(400);
  click('#chips [data-act="today"]'); await sleep(500);
  check("the Today's plan chip opens the exercise list, not the player", $("player").classList.contains("hidden") && /Continue workout/.test(sheet()), sheet().slice(0, 100));
  const b = w.document.createElement("button"); b.dataset.act = "panel"; b.dataset.name = "today"; w.document.body.appendChild(b); b.click();
  await sleep(300);
  check("it has a Continue workout button and the progress line", /Continue workout/.test(sheet()) && new RegExp("1 of " + total + " exercises done").test(sheet()), sheet().slice(0, 200));
  click('#sheet-content [data-act="pl-start"]'); await sleep(400);
  for (let ex = 1; ex < total; ex++) {
    qa(".setrow4 .check").forEach((c) => { if (!c.classList.contains("on")) c.click(); });
    for (let i = 0; i < 3; i++) { const cs = qa(".setrow4 .check"); if (cs[i] && !cs[i].classList.contains("on")) cs[i].click(); }
    click('[data-act="pl-mark"]'); await sleep(2000);
    if (!$("sheet").classList.contains("hidden") && q('[data-act="weights-ok"]')) { click('[data-act="weights-ok"]'); await sleep(2000); }
    if (!$("sheet").classList.contains("hidden") && q('[data-act="keep-going"]')) { click('[data-act="keep-going"]'); await sleep(1000); }
  }
  click('[data-act="pl-finish"]'); await sleep(1500);
  const done = await (await fetch("http://127.0.0.1:5070/v1/gym/today", { headers: { Authorization: "Bearer " + tok.at, "X-Device-Id": tok.dev } })).json();
  check("after every exercise the day is done", done.status === "done" && done.progress.done === total, JSON.stringify(done.progress) + done.status);
  click('.pills [data-act="today"]'); await sleep(400);
  check("and then the screen says the day is done, with a Train again button", /Nice work/.test(sheet()) && /Train again/.test(sheet()), sheet().slice(0, 150));
  check("no script errors", errors.length === 0, errors.join(" | "));
  const failed = results.filter((x) => !x).length;
  console.log(`\n${results.length - failed}/${results.length} checks passed`);
  process.exit(failed ? 1 : 0);
})();
