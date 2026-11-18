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
  const sheet = () => $("sheet-content").textContent;

  await sleep(3000);
  check("opens straight into the chat for an onboarded user", !$("v-main").classList.contains("hidden"), errors.join("|"));
  const thread = $("thread").textContent;
  check("coach announces the weekly upgrade", /Weekly upgrade done/.test(thread) && /moved up/.test(thread), thread.slice(0, 300));
  click('[data-act="menu-weekly"]'); await sleep(1200);
  check("weekly upgrades popup lists weeks with reasons", /Weekly upgrades/.test(sheet()) && qa("#wk-list .card").length >= 2 && qa("#wk-list .arow").length >= 2 && /Moved up/.test(sheet()) && /sessions/.test(sheet()), sheet().slice(0, 200));
  check("each row shows what changed", /reps/.test(sheet()) && /&rarr;|→/.test(sheet()), sheet().slice(0, 300));
  click('[data-act="close-sheet"]');

  click("#h-avatar"); await sleep(300);
  check("settings menu has Weekly upgrades", /Weekly upgrades/.test(sheet()) && qa("#sheet-content .mrow").length === 8, String(qa("#sheet-content .mrow").length));
  click('[data-act="menu-weekly"]'); await sleep(1000);
  check("settings opens the weekly list and Back returns", qa("#wk-list .card").length >= 2);
  click('[data-act="back"]'); await sleep(200);
  check("back to the settings menu", qa("#sheet-content .mrow").length === 8);
  click('[data-act="close-sheet"]');

  await openToday();
  check("player opens", !$("player").classList.contains("hidden"));
  check("player shows this week's progress", /This week:/.test($("pl-body").textContent) && /of 1 session/.test($("pl-body").textContent), $("pl-body").textContent.slice(0, 300));
  click('[data-act="lock-toggle"]'); await sleep(800);
  check("keep fixed locks the exercise", /Fixed/.test($("pl-body").textContent));
  click('[data-act="lock-toggle"]'); await sleep(800);
  check("tapping again lets it adapt", /Keep fixed/.test(q(".pl-tools").textContent));
  click('[data-act="pl-close"]'); await sleep(200);

  check("chips offer Take a break", /Take a break/.test($("chips").textContent));
  click('#chips [data-act="pause-sheet"]'); await sleep(200);
  check("break sheet asks why and has a safety note", /Take a break/.test(sheet()) && qa("#pz-reason .choice").length === 5 && /doctor or physio/.test(sheet()));
  click('#pz-reason .choice[data-val="sick"]');
  click('[data-act="do-pause"]'); await sleep(1800);
  check("coach confirms the pause", /paused/.test($("thread").textContent) && /streak is safe/.test($("thread").textContent));
  check("chips now offer Resume", /Resume training/.test($("chips").textContent) && !/Take a break/.test($("chips").textContent));
  await openToday();
  check("today shows the paused screen instead of the player", $("player").classList.contains("hidden") && /Plan paused/.test(sheet()) && /sick/.test(sheet()));
  click('#sheet-content [data-act="resume"]'); await sleep(1800);
  check("resume brings the plan back", /Welcome back/.test($("thread").textContent) && /Take a break/.test($("chips").textContent));
  await openToday();
  check("the player opens again after resuming", !$("player").classList.contains("hidden"));
  check("no script errors", errors.length === 0, errors.join(" | "));
  const failed = results.filter((x) => !x).length;
  console.log(`\n${results.length - failed}/${results.length} checks passed`);
  process.exit(failed ? 1 : 0);
})();
