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
  w.localStorage.setItem("at", tok.at); w.localStorage.setItem("rt", tok.rt); w.localStorage.setItem("dev", tok.dev); w.localStorage.setItem("em", "smoke@example.com");
  const errors = [];
  w.addEventListener("error", (e) => errors.push(e.message));
  w.addEventListener("unhandledrejection", (e) => errors.push(String(e.reason)));
  w.eval(js.replace(/^import\s.*$/m, "").replace(/export\{[^}]*\};?\s*$/, ""));
  const $ = (id) => w.document.getElementById(id);
  const q = (sel) => w.document.querySelector(sel);
  const qa = (sel) => [...w.document.querySelectorAll(sel)];
  const click = (sel) => { const el = q(sel); if (!el) throw new Error("missing " + sel); el.click(); };
  const sheet = () => $("sheet-content").textContent;
  const lv = async (grp, v) => { click(`#${grp}-lv [data-lv="${v}"]`); await sleep(900); };
  const on = (grp) => qa(`#${grp}-lv .chip.accent`).map((c) => c.textContent);
  const change = (id, v) => { const el = $(id); el.value = v; el.dispatchEvent(new w.Event("change", { bubbles: true })); };

  await sleep(2500);
  $("ob-age").value = "27";
  click('#ob-level .choice[data-val="medium"]'); click('#ob-plan .choice[data-val="ppl_6day"]');
  $("onboard-form").dispatchEvent(new w.Event("submit", { cancelable: true, bubbles: true }));
  await sleep(2500);

  const before = await get("/v1/gym/today");
  const total = before.exercises.length;
  check("the swap icon is gone and both text buttons exist", !q('.icon-btn[data-act="pl-swap"]') && /Swap exercise/.test(q('.pl-tools [data-act="pl-swap"]').textContent) && /Add exercise/.test(q('.pl-tools [data-act="pl-add"]').textContent));

  click('.pills [data-act="today"]'); await sleep(500);
  if (q('[data-act="train-anyway"]')) {                                                            // on a rest day
    click('[data-act="train-anyway"]'); await sleep(400);
    check("on a rest day the list offers a way back to the rest day", !!q('#sheet-content [data-act="rest-again"]'));
    click('#sheet-content [data-act="rest-again"]'); await sleep(400);
    check("going back to the rest day hides the exercises again", qa("#sheet-content .ex").length === 0 && !!q('[data-act="train-anyway"]'));
    click('[data-act="train-anyway"]'); await sleep(400);
  }
  check("What to do today lists the exercises and has an Add exercise button", $("player").classList.contains("hidden") && qa("#sheet-content .ex").length === total && !!q('#sheet-content [data-act="add-ex"]'), sheet().slice(0, 120));

  check("every exercise card has its own Swap button inside the card, and there is a single + Add", qa("#sheet-content .ex").length === total && qa('#sheet-content .ex [data-act="card-swap"]').length === total && !q('[data-act="card-add"]') && qa('#sheet-content [data-act="add-ex"]').length === 1);
  const firstName = q("#sheet-content .ex .name").textContent;
  q('#sheet-content .ex [data-act="card-swap"]').click(); await sleep(1200);
  check("Swap on a card opens the swap sheet for that exercise", /^Swap /.test(q("#sheet-content h1").textContent) && /Best for you/.test(sheet()), q("#sheet-content h1").textContent);
  q('#sheet-content [data-act="do-swap"]').click(); await sleep(1500);
  check("after swapping from the list, the list shows the new exercise", qa("#sheet-content .ex").length === total && q("#sheet-content .ex .name").textContent !== firstName, q("#sheet-content .ex .name").textContent);
  q('#sheet-content .ex .name').click(); await sleep(400);
  check("tapping the card itself still starts the workout on that exercise", !$("player").classList.contains("hidden"));
  click('[data-act="pl-close"]'); await sleep(500);
  if (q('[data-act="train-anyway"]')) { click('[data-act="train-anyway"]'); await sleep(300); }
  click('.pills [data-act="today"]'); await sleep(500);
  if (q('[data-act="train-anyway"]')) { click('[data-act="train-anyway"]'); await sleep(300); }
  check("closing the player returns to the list", qa("#sheet-content .ex").length === total);
  click('#sheet-content [data-act="add-ex"]'); await sleep(1200);
  const sugRows = qa("#add-sug .addrow");
  check("the add sheet shows 'Best for you' with 1 to 5 suggestions and a reason each", /Best for you/.test($("add-sug").textContent) && sugRows.length >= 1 && sugRows.length <= 5 && sugRows.every((r) => r.querySelector(".why")), $("add-sug").textContent.slice(0, 120));
  check("the level chips start on the lifter's own level only", on("add").join() === "Little Experienced", on("add").join());
  check("it lists many exercises, none already in the plan", qa("#add-list .addrow").length > 5 && /All matching exercises \((\d+)\)/.test($("add-list").textContent));

  await lv("add", "hard");
  let chips = [...new Set(qa("#add-list .addrow .chip.lv").map((c) => c.textContent))].sort();
  check("picking a second level merges both levels (and only those)", on("add").join() === "Little Experienced,Pro" && chips.join() === "Little Experienced,Pro", on("add").join() + " | " + chips.join());
  check("exercises above the lifter's level say 'Higher level, you can also do it'", qa("#add-list .addrow .tag").length > 0 && /Higher level, you can also do it/.test($("add-list").textContent));
  check("'Best for you' never goes above the lifter's own level", qa("#add-sug .addrow .tag").length === 0 && qa("#add-sug .addrow").length > 0);
  await lv("add", "medium");
  chips = [...new Set(qa("#add-list .addrow .chip.lv").map((c) => c.textContent))];
  check("tapping a chosen level again removes it", on("add").join() === "Pro" && chips.join() === "Pro", on("add").join() + " | " + chips.join());
  await lv("add", "");
  chips = [...new Set(qa("#add-list .addrow .chip.lv").map((c) => c.textContent))];
  check("All levels clears the choice and lists every level", on("add").join() === "All levels" && chips.length >= 3, chips.join());
  await lv("add", "easy");
  chips = [...new Set(qa("#add-list .addrow .chip.lv").map((c) => c.textContent))];
  check("a single level shows only that level", on("add").join() === "Beginner" && chips.join() === "Beginner", chips.join());
  await lv("add", "easy"); await lv("add", "medium");
  const name = sugRows[0].querySelector(".name").firstChild.textContent.trim();
  const pick = q("#add-sug .addrow [data-act=\"do-add\"]");
  const exId = pick.dataset.ex;
  pick.click(); await sleep(1500);
  const plan = await get("/v1/gym/plan");
  const allIds = Object.values(plan.days).flat().map((e) => e.exercise.exercise_id);
  check("adding puts the exercise in the plan", allIds.includes(exId));
  check("the coach says what was added", $("thread").textContent.includes(name));
  check("the Today list shows the new exercise", $("sheet").classList.contains("hidden") ? false : qa("#sheet-content .ex").length === total + 1 && sheet().includes(name), sheet().slice(0, 100));

  click('#sheet-content [data-act="pl-start"]'); await sleep(500);
  check("the workout now has one more exercise", new RegExp("of " + (total + 1)).test($("pl-counter").textContent), $("pl-counter").textContent);
  for (let i = 0; i < total; i++) { click('[data-act="pl-next"]'); await sleep(150); }
  check("the new exercise is last in the workout", $("pl-body").textContent.includes(name));
  check("Swap, Add, Keep fixed and Remove are all in the top toolbar", ["pl-swap", "pl-add", "lock-toggle", "remove-ex"].every((a) => !!q('.pl-tools [data-act="' + a + '"]')) && !q('#pl-body [data-act="lock-toggle"]') && !q('#pl-body [data-act="remove-ex"]'));
  const cur = await get("/v1/gym/plan");
  const curEx = Object.values(cur.days).flat().find((e) => e.exercise.name === $("pl-body").querySelector("h1").textContent).exercise;
  click('.pl-tools [data-act="pl-swap"]'); await sleep(1200);
  const swRows = qa("#sheet-content .addrow");
  const bestBlock = q("#sheet-content .addsec");
  check("swap shows 'Best for you' picks for the same muscle and level, each with a reason", /Best for you/.test(sheet()) && qa("#sheet-content .why").length >= 1 && new RegExp("Same " + curEx.muscle_group).test(sheet()), sheet().slice(0, 160));
  check("the swap list starts on the exercise's own level and shows other exercises of that muscle", on("sw").length === 1 && /Other .* exercises \(\d+\)/.test(sheet()));
  await lv("sw", "");
  check("changing the level redraws only the list, so the sheet does not jump back to the top", q("#sheet-content .addsec") === bestBlock && /Best for you/.test(sheet()));
  const swChips = [...new Set(qa("#sw-list .addrow .chip.lv").map((c) => c.textContent))];
  check("'All levels' in swap lists several levels, each row showing its level", swChips.length >= 2, swChips.join(","));
  await lv("sw", curEx.level);
  const swapTo = q('#sheet-content [data-act="do-swap"]').dataset.ex;
  click('#sheet-content [data-act="do-swap"]'); await sleep(1500);
  const afterSwap = await get("/v1/gym/plan");
  check("using a suggestion swaps the exercise", Object.values(afterSwap.days).flat().some((e) => e.exercise.exercise_id === swapTo) && !Object.values(afterSwap.days).flat().some((e) => e.exercise.exercise_id === curEx.exercise_id));
  click('.pl-tools [data-act="lock-toggle"]'); await sleep(900);
  check("Keep fixed turns into Fixed", /Fixed/.test($("pl-lock").textContent) && !/Keep/.test($("pl-lock").textContent), $("pl-lock").textContent);
  click('.pl-tools [data-act="lock-toggle"]'); await sleep(900);
  check("tapping again goes back to Keep fixed", /Keep fixed/.test($("pl-lock").textContent), $("pl-lock").textContent);
  click('.pl-tools [data-act="remove-ex"]'); await sleep(300);
  check("removing asks first", /Remove .*\?/.test(sheet()) && !!q('[data-act="do-remove"]'));
  click('[data-act="do-remove"]'); await sleep(1500);
  const plan2 = await get("/v1/gym/plan");
  check("removing takes it out of the plan", !Object.values(plan2.days).flat().some((e) => e.exercise.exercise_id === exId));
  check("the workout is back to the original number of exercises", new RegExp("of " + total + "$").test($("pl-counter").textContent.trim()), $("pl-counter").textContent);
  check("no script errors", errors.length === 0, errors.join(" | "));
  const failed = results.filter((x) => !x).length;
  console.log(`\n${results.length - failed}/${results.length} checks passed`);
  process.exit(failed ? 1 : 0);
})();
