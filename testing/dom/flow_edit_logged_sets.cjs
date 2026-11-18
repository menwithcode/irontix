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
const history = async () => (await (await fetch("http://127.0.0.1:5070/v1/gym/history?days=2", { headers: { Authorization: "Bearer " + tok.at, "X-Device-Id": tok.dev } })).json()).days[0];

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
  const vals = () => qa(".setrow4").map((r) => [r.querySelector(".pl-reps").value, r.querySelector(".pl-w").value]);

  await sleep(2500);
  $("ob-age").value = "27";
  click('#ob-level .choice[data-val="medium"]'); click('#ob-plan .choice[data-val="ppl_3day"]');
  $("onboard-form").dispatchEvent(new w.Event("submit", { cancelable: true, bubbles: true }));
  await sleep(2500);
  await openToday();

  const ws = qa(".setrow4 .pl-w"), rs = qa(".setrow4 .pl-reps");
  inp(rs[0], "8"); inp(rs[1], "8"); inp(rs[2], "8"); inp(ws[0], "45"); inp(ws[1], "40"); inp(ws[2], "35");
  for (let i = 0; i < 3; i++) qa(".setrow4 .check")[i].click();
  check("typed per-set values survive the ticks", JSON.stringify(vals()) === JSON.stringify([["8", "45"], ["8", "40"], ["8", "35"]]), JSON.stringify(vals()));
  click('[data-act="pl-mark"]'); await sleep(2000);
  let day = await history();
  check("saved exactly what was typed", JSON.stringify(day.exercises[0].sets.map((x) => [x.reps, x.weight_kg])) === JSON.stringify([[8, 45], [8, 40], [8, 35]]), JSON.stringify(day.exercises[0].sets));

  click('[data-act="pl-prev"]'); await sleep(200);
  check("reopening a logged exercise shows what was logged, not defaults", JSON.stringify(vals()) === JSON.stringify([["8", "45"], ["8", "40"], ["8", "35"]]) && /Done today/.test($("pl-body").textContent), JSON.stringify(vals()));
  check("a logged exercise is locked: inputs and ticks disabled, Edit button shown", qa(".setrow4 .pl-w").every((i) => i.disabled) && qa(".setrow4 .pl-reps").every((i) => i.disabled) && qa(".setrow4 .check").every((c) => c.disabled) && qa(".setrow4 .check.on").length === 3 && !!q('[data-act="pl-edit"]'));
  qa(".setrow4 .check")[0].click(); await sleep(100);
  check("tapping a locked tick does nothing", qa(".setrow4 .check.on").length === 3);
  check("button says Next exercise while locked", /Next exercise/.test(q('[data-act="pl-mark"]').textContent));

  click('[data-act="pl-edit"]'); await sleep(100);
  check("Edit unticks every set and unlocks the inputs", qa(".setrow4 .check.on").length === 0 && qa(".setrow4 .pl-w").every((i) => !i.disabled) && qa(".setrow4 .check").every((c) => !c.disabled));
  check("Edit mode shows Save changes and Cancel", /Save changes/.test(q('[data-act="pl-mark"]').textContent) && !!q('[data-act="pl-cancel-edit"]'));
  check("values are kept when editing starts", JSON.stringify(vals()) === JSON.stringify([["8", "45"], ["8", "40"], ["8", "35"]]), JSON.stringify(vals()));
  click('[data-act="pl-mark"]'); await sleep(300);
  check("saving with nothing ticked is refused", /Keep at least one set ticked/.test($("toast").textContent));

  inp(qa(".setrow4 .pl-w")[0], "50");
  for (let i = 0; i < 3; i++) qa(".setrow4 .check")[i].click();
  inp(qa(".setrow4 .pl-reps")[2], "10");
  check("ticks work after editing", qa(".setrow4 .check.on").length === 3 && qa(".setrow4 .pl-reps")[2].value === "10");
  click('[data-act="pl-mark"]'); await sleep(2200);
  day = await history();
  check("the edit replaced the logged sets", JSON.stringify(day.exercises[0].sets.map((x) => [x.reps, x.weight_kg])) === JSON.stringify([[8, 50], [8, 40], [10, 35]]), JSON.stringify(day.exercises[0].sets));
  check("back to the locked view with the saved values", qa(".setrow4 .pl-w").every((i) => i.disabled) && JSON.stringify(vals()) === JSON.stringify([["8", "50"], ["8", "40"], ["10", "35"]]) && /Exercise 1 of/.test($("pl-counter").textContent), JSON.stringify(vals()));
  check("coach reports the update", /Updated your/.test($("thread").textContent));

  click('[data-act="pl-edit"]'); await sleep(100);
  inp(qa(".setrow4 .pl-w")[0], "999");
  click('[data-act="pl-cancel-edit"]'); await sleep(100);
  check("Cancel discards the edit and restores the logged ticks", JSON.stringify(vals()) === JSON.stringify([["8", "50"], ["8", "40"], ["10", "35"]]) && qa(".setrow4 .check.on").length === 3);

  click('[data-act="pl-edit"]'); await sleep(100);
  qa(".setrow4 .check")[0].click(); qa(".setrow4 .check")[1].click();
  click('[data-act="pl-mark"]'); await sleep(2200);
  day = await history();
  check("sets left unticked while editing are removed", day.exercises[0].sets.length === 2, JSON.stringify(day.exercises[0].sets));
  check("no script errors", errors.length === 0, errors.join(" | "));
  const failed = results.filter((x) => !x).length;
  console.log(`\n${results.length - failed}/${results.length} checks passed`);
  process.exit(failed ? 1 : 0);
})();
