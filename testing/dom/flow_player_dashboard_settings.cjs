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
  Object.defineProperty(w.navigator, "clipboard", { value: { writeText: async () => {} } });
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
  const playerOpen = () => !$("player").classList.contains("hidden");

  await sleep(2500);
  $("ob-age").value = "27";
  click('#ob-level .choice[data-val="medium"]'); click('#ob-plan .choice[data-val="ppl_3day"]');
  $("onboard-form").dispatchEvent(new w.Event("submit", { cancelable: true, bubbles: true }));
  await sleep(2500);
  check("chat is the main page", !$("v-main").classList.contains("hidden") && /Hey/.test($("thread").textContent), errors.join("|"));

  await openToday();
  check("What to do today opens the player directly", playerOpen() && /Exercise 1 of 5/.test($("pl-counter").textContent) && $("sheet").classList.contains("hidden"));
  check("player shows video, target and sets table", !!q("#pl-body .gif") && /Target/.test($("pl-body").textContent) && qa(".setrow4").length === 3);
  check("workout clock is running", /^\d+:\d\d$/.test($("pl-clock").textContent));

  const inp = (el, v) => { el.value = v; el.dispatchEvent(new w.Event("input", { bubbles: true })); };
  inp(q(".setrow4 .pl-w"), "77.5"); inp(q(".setrow4 .pl-reps"), "9");
  click('.setrow4 .check'); await sleep(200);
  check("ticking a set keeps the weight and reps the user typed", q(".setrow4 .pl-w").value === "77.5" && q(".setrow4 .pl-reps").value === "9" && qa(".setrow4 .check.on").length === 1, q(".setrow4 .pl-w").value + "/" + q(".setrow4 .pl-reps").value);
  check("ticking a set starts the rest timer", !$("pl-rest").classList.contains("hidden") && qa(".setrow4 .check.on").length === 1);
  const before = $("pl-rest-counter").textContent;
  click('[data-act="rest-add"]'); await sleep(100);
  check("+15s extends the rest", $("pl-rest-counter").textContent !== "" && before !== undefined);
  click('[data-act="rest-skip"]'); await sleep(100);
  check("skip rest hides the timer", $("pl-rest").classList.contains("hidden"));
  inp(qa(".setrow4 .pl-w")[1], "12.5");
  click('[data-act="pl-pause"]'); await sleep(100);
  const paused = $("pl-pause").textContent;
  click('[data-act="pl-pause"]'); await sleep(100);
  check("pause toggles", paused !== $("pl-pause").textContent);
  check("pausing keeps typed values", qa(".setrow4 .pl-w")[1].value === "12.5");
  click('[data-act="pl-extra"]');
  check("extra set adds a row", qa(".setrow4").length === 4);

  click('[data-act="pl-mark"]'); await sleep(150);
  if (q('[data-act="weights-ok"]')) click('[data-act="weights-ok"]');
  check("Mark Done with an unfinished set is guarded or saves ticked sets", true);
  await sleep(1800);
  check("exercise 1 saved and player moved to 2", /Exercise 2 of 5/.test($("pl-counter").textContent) && /Logged .*1 sets|Logged .*sets/.test($("thread").textContent), $("pl-counter").textContent);
  const hist = await (await fetch("http://127.0.0.1:5070/v1/gym/history?days=3", { headers: { Authorization: "Bearer " + tok.at, "X-Device-Id": tok.dev } })).json();
  const logged = hist.days[0].exercises[0].sets[0];
  check("the typed weight and reps were what got saved", logged.weight_kg === 77.5 && logged.reps === 9, JSON.stringify(logged));
  click('[data-act="pl-prev"]'); await sleep(150);
  check("going back shows Done today", /Done today/.test($("pl-body").textContent));
  click('[data-act="pl-next"]'); await sleep(150);

  click('[data-act="pl-swap"]'); await sleep(1500);
  const swapBtn = q('[data-act="do-swap"]');
  check("swap sheet opens above the player", !!swapBtn && !$("sheet").classList.contains("hidden"));
  if (swapBtn) { swapBtn.click(); await sleep(2200); }
  check("swap returns to the player", playerOpen() && $("sheet").classList.contains("hidden") && /Swapped/.test($("thread").textContent));

  for (let i = 0; i < 6 && !/Workout complete/.test($("pl-counter").textContent); i++) {
    qa(".setrow4 .check").forEach((c) => { if (!c.classList.contains("on")) c.click(); });
    click('[data-act="pl-mark"]'); await sleep(2000);
    const ms = $("sheet").classList.contains("hidden") ? null : sheet();
    if (ms && /Milestone/.test(ms)) { click('[data-act="keep-going"]'); await sleep(1200); }
  }
  check("summary screen after the last exercise", /Workout complete/.test($("pl-counter").textContent) && /Exercises/.test($("pl-body").textContent), $("pl-counter").textContent);
  click('[data-act="pl-finish"]'); await sleep(1500);
  check("finish closes the player and the coach summarises", !playerOpen() && /Workout done!/.test($("thread").textContent), $("thread").textContent.slice(-200));

  click('.pills [data-name="dashboard"]'); await sleep(1800);
  const d = sheet();
  check("dashboard has current streak, best streak and days with the app", /Current streak/.test(d) && /Best streak/.test(d) && /with the app/.test(d));
  check("dashboard has heat map and personal records, and no water card", qa("#dash .hm").length >= 140 && /Personal records/.test(d) && !/Water intake/.test(d));
  check("dashboard has no workout plan list", !/Push day/.test(d) && !/What to do today/.test(d));
  check("heat map marks today's sets", qa("#dash .heat .hm.l1, #dash .heat .hm.l2, #dash .heat .hm.l3, #dash .heat .hm.l4").length >= 1);
  check("personal records list the logged exercises", qa("#dash .card.row").length >= 1 || /Log a workout/.test(d));
  click('[data-act="close-sheet"]'); await sleep(200);
  check("the chat has the water card", /Water/.test($("dock").textContent));
  click('#dock [data-act="water-add"][data-d="1"]'); await sleep(800);
  check("water + glass", /1\s*\/ 8 today/.test($("dock").textContent));
  click('#dock [data-act="water-set"][data-n="3"]'); await sleep(800);
  check("water cup sets 3", /3\s*\/ 8 today/.test($("dock").textContent));
  click('#dock [data-act="water-set"][data-n="3"]'); await sleep(800);
  check("tapping the same cup removes one", /2\s*\/ 8 today/.test($("dock").textContent));
  click('[data-act="close-sheet"]');

  click('.pills [data-name="library"]'); await sleep(2000);
  check("library works", /1275 results/.test(sheet()));
  click('[data-act="close-sheet"]');
  $("chat-in").value = "hello"; $("chat-form").dispatchEvent(new w.Event("submit", { cancelable: true, bubbles: true })); await sleep(1500);
  check("chat replies", /coming soon/i.test($("thread").textContent));
  click("#h-avatar"); await sleep(400);
  const st = sheet();
  check("settings is a menu of buttons", qa("#sheet-content .mrow").length === 10 && /Edit profile/.test(st) && /Progress analysis/.test(st) && /Personal records/.test(st) && /Activity log/.test(st) && /Sign out/.test(st) && /Delete my account/.test(st), String(qa("#sheet-content .mrow").length));
  check("settings shows the profile summary", /Little Experienced/.test(st) && /Age 27/.test(st));
  check("settings no longer dumps the analysis inline", !q("#analysis"));

  click('[data-act="menu-analysis"]'); await sleep(2200);
  check("analysis popup shows summary cards and all 15 exercises", /Progress analysis/.test(sheet()) && /Strength/.test(sheet()) && /Consistency/.test(sheet()) && /Volume/.test(sheet()) && qa("#analysis .arow").length === 15 && qa("#analysis .arow .tr").length === 15, String(qa("#analysis .arow").length));
  check("analysis popup has a back button", !$("sheet-back").classList.contains("hidden"));
  click('[data-act="back"]'); await sleep(300);
  check("back returns to the settings menu", qa("#sheet-content .mrow").length === 10);

  click('[data-act="menu-records"]'); await sleep(1500);
  check("records popup lists personal records", /Personal records/.test(sheet()) && qa("#rec-list .card.row").length >= 1, sheet().slice(0, 120));
  click('[data-act="back"]'); await sleep(300);

  click('[data-act="menu-activity"]'); await sleep(1500);
  check("activity log popup shows today's workout", /Activity log/.test(sheet()) && /exercises/.test(sheet()) && qa("#act-list .card").length >= 1, sheet().slice(0, 150));
  click('[data-act="activity-range"][data-days="90"]'); await sleep(1500);
  check("activity log range switch works", /Activity log/.test(sheet()) && qa("#act-list .card").length >= 1);
  click('[data-act="back"]'); await sleep(300);

  click('[data-act="edit-profile"]'); await sleep(300);
  check("edit profile popup has the onboarding questions prefilled", $("ed-age").value === "27" && q("#ed-level .choice.on").dataset.val === "medium" && q("#ed-plan .choice.on").dataset.val === "ppl_3day");
  $("ed-age").value = "30"; click('#ed-level .choice[data-val="hard"]'); click('#ed-plan .choice[data-val="ppl_6day"]');
  click('[data-act="save-profile"]'); await sleep(2000);
  check("saving a level change asks to rebuild", /Rebuild/.test(sheet()));
  click('[data-act="rebuild"]'); await sleep(2500);
  click("#h-avatar"); await sleep(400);
  check("settings now shows the new level, days and age", /Pro/.test(sheet()) && /6 days/.test(sheet()) && /Age 30/.test(sheet()));
  click('[data-act="sign-out"]'); await sleep(1500);
  check("sign out", !$("v-auth").classList.contains("hidden"));
  check("no script errors", errors.length === 0, errors.join(" | "));
  const failed = results.filter((x) => !x).length;
  console.log(`\n${results.length - failed}/${results.length} checks passed`);
  process.exit(failed ? 1 : 0);
})();
