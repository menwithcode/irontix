// UI flow 04: workout player (extreme inputs, double-click, pause, rest timer, prev/next, swap, fixed, summary, timers, reload, two tabs, expiry).
// usage: HARNESS=<dir> node flow_ui_04_player.cjs <fresh throwaway email>
const { boot, check, finish, sleep, login, API } = require("./lib.cjs");
(async () => {
  const email = process.argv[2] || "e2e.ui.p1@example.com";
  const tok = await login(email); tok.em = email;
  const setup = await boot({ tok, fetchWrap: (u, o) => fetch(u, o) });
  await setup.api("POST", "/v1/gym/onboarding", { age: 30, level: "medium", plan_code: "ppl_3day" });
  const timers = { set: 0, clr: 0, active: new Set() };
  let confirmCalls = 0, confirmAnswer = true;
  const pre = (w) => {
    const si = w.setInterval.bind(w), ci = w.clearInterval.bind(w);
    w.setInterval = (f, ms) => { const id = si(f, ms); timers.set++; timers.active.add(id); return id; };
    w.clearInterval = (id) => { timers.clr++; timers.active.delete(id); return ci(id); };
  };
  const mk = () => boot({ tok, pre, confirm: () => { confirmCalls++; return confirmAnswer; } });
  let t = await mk(); await sleep(2500);
  const hist = async () => (await t.api("GET", "/v1/gym/history?days=2")).data.days[0];
  const rows = () => t.qa(".setrow4");
  const setVals = (i, reps, w) => { const r = rows()[i]; if (reps !== null) t.inp(r.querySelector(".pl-reps"), reps); if (w !== null) t.inp(r.querySelector(".pl-w"), w); };
  const toast = () => t.$("toast").textContent;
  const body = () => t.$("pl-body").textContent;
  const today = (await t.api("GET", "/v1/gym/today")).data;
  console.log("INFO today:", today.status, today.category, today.exercises.map((e) => e.exercise.name + "[" + e.exercise.movement_type + "," + e.sets + "x" + e.target_reps + "@" + e.working_weight_kg + "]").join("; "));
  if (today.status !== "lift") { t.click('.pills [data-act="today"]'); await sleep(300); t.click('[data-act="train-anyway"]'); await sleep(200); t.click('#sheet-content [data-act="pl-start"]'); }
  else { t.click('.pills [data-act="today"]'); }
  await sleep(500);
  // ---- D2 static content
  check("D2.1", "player opens directly on a training day (no sheet in between)", t.playerOpen() && !t.sheetOpen());
  check("D2.2", "counter, clock and progress bar", /Exercise 1 of \d+/.test(t.$("pl-counter").textContent) && /^\d+:\d\d$/.test(t.$("pl-clock").textContent) && t.$("pl-bar").style.width === "0%", t.$("pl-counter").textContent);
  check("D2.3", "video, name, target '3 x 8 at N kg' style, this-week progress, how-to details, sets table", !!t.q("#pl-body img.gif") && /Target:\s*\d+ × \d+/.test(body()) && /This week:\s*\d+ of \d+ session/.test(body()) && !!t.q("#pl-body details.how summary") && t.qa(".setrow4").length >= 2 && /Set.*Reps.*kg.*Done/.test(t.q(".setrow.head").textContent), body().slice(0, 200));
  check("D2.4", "How to do it has numbered steps and no broken characters", t.qa("#pl-body details.how li").length >= 2 && !/�|Ã|â€/.test(body()), t.qa("#pl-body details.how li").length + " steps");
  check("D2.5", "Previous disabled on exercise 1, Next enabled; pause/swap/close buttons exist", t.q('[data-act="pl-prev"]').disabled && !t.q('[data-act="pl-next"]').disabled && !!t.q('[data-act="pl-pause"]') && !!t.q('[data-act="pl-swap"]') && !!t.q('[data-act="pl-close"]'));
  check("D2.6", "A11Y: player is role=dialog aria-modal, but focus is not moved into it and background is not inert", t.$("player").contains(t.w.document.activeElement), "activeElement=" + t.w.document.activeElement.tagName);
  t.click('[data-act="pl-pause"]'); const pLabel = t.$("pl-pause").getAttribute("aria-label"); t.click('[data-act="pl-pause"]');
  check("D2.7", "A11Y: Pause button's accessible name changes while paused", pLabel !== "Pause", "aria-label while paused='" + pLabel + "'");
  check("D2.8", "A11Y: reps and kg inputs have an accessible name (aria-label/label)", !!t.q(".pl-reps[aria-label], .pl-w[aria-label]"), "inputs rely on the column header only");
  check("D2.9", "A11Y: set tick buttons expose state (aria-pressed)", !!t.q(".check[aria-pressed]"), "aria-label only; done state is colour + glyph");
  // ---- D10 heavy / odd input on exercise 1 (Mark Done attempts)
  const n0 = () => t.calls.filter((c) => /\/log$/.test(c.u) && c.o && c.o.method === "POST").length;
  const tickAll = (x) => { x = x || t; const n = x.qa(".setrow4").length; for (let i = 0; i < n; i++) { const c = x.qa(".setrow4 .check")[i]; if (!c.classList.contains("on")) c.click(); } };
  const untickAll = (x) => { x = x || t; const n = x.qa(".setrow4").length; for (let i = 0; i < n; i++) { const c = x.qa(".setrow4 .check")[i]; if (c.classList.contains("on")) c.click(); } };
  async function attempt(label, prep) {
    // fresh view of exercise 1 (not saved)
    prep(); tickAll(); const before = n0(); t.click('[data-act="pl-mark"]'); await sleep(1500);
    const saved = (await hist());
    const sentBody = t.calls.filter((c) => /\/log$/.test(c.u) && c.o && c.o.method === "POST").slice(-1)[0];
    return { sent: n0() - before, toast: toast(), counter: t.$("pl-counter").textContent, saved: saved ? saved.exercises.length : 0, body: sentBody && n0() > before ? sentBody.o.body : "" };
  }
  let a = await attempt("neg", () => { setVals(0, "8", "-5"); });
  check("D10.1", "negative weight (-5) is refused with a clear message and nothing is saved", a.sent === 1 && a.saved === 0 && /weight|kg|0/i.test(a.toast) && /Exercise 1 of/.test(a.counter), JSON.stringify(a));
  untickAll();
  a = await attempt("reps101", () => { setVals(0, "101", "40"); });
  check("D10.2", "101 reps is refused with a clear message", a.saved === 0 && /reps|100/i.test(a.toast) && /Exercise 1 of/.test(a.counter), JSON.stringify(a));
  untickAll();
  a = await attempt("w1001", () => { setVals(0, "8", "1001"); });
  check("D10.3", "1001 kg is refused with a clear message", a.saved === 0 && /kg|weight|1000/i.test(a.toast) && /Exercise 1 of/.test(a.counter), JSON.stringify(a));
  untickAll();
  // 21 sets
  for (let i = rows().length; i < 21; i++) t.click('[data-act="pl-extra"]');
  check("D10.4", "extra set button can add rows up to 21 and beyond (no client limit)", rows().length === 21, "rows=" + rows().length);
  a = await attempt("21sets", () => { setVals(0, "8", "40"); });
  check("D10.5", "21 sets in one exercise is refused with a clear message (spec: 20 max)", a.saved === 0 && /20|sets|too many/i.test(a.toast), JSON.stringify(a).slice(0, 250));
  untickAll();
  // trim to 20 by editing? no remove-set control: record
  check("D10.6", "UX: there is no way to remove an extra set (no delete-row control)", !t.q('[data-act="pl-remove"], [data-act="pl-del"]'), "after adding 18 extras by mistake the only way out is to leave the exercise or untick");
  // Re-open exercise cleanly: go next then prev drops? values kept by syncSets. Use a fresh player.
  t.click('[data-act="pl-close"]'); await sleep(300);
  t.click('.pills [data-act="today"]'); await sleep(400);
  check("D10.7", "extra rows are gone after closing and re-opening the player", rows().length === (today.exercises[0].sets), "rows=" + rows().length);
  // valid extremes
  setVals(0, "100", "1000"); setVals(1, "8", "0"); setVals(2, "8", "12.25");
  const accepted = await attempt("extreme", () => { });
  const h = await hist();
  const sets1 = h && h.exercises[0] && h.exercises[0].sets;
  check("D10.8", "valid extremes (100 reps x 1000 kg, 0 kg, 12.25 kg) are saved exactly as typed", !!sets1 && sets1.length === 3 && sets1[0].reps === 100 && sets1[0].weight_kg === 1000 && sets1[1].weight_kg === 0 && sets1[2].weight_kg === 12.25, JSON.stringify(sets1) + " " + JSON.stringify(accepted));
  check("D10.9", "after saving, the player moved to exercise 2 and the coach posted a message", /Exercise 2 of/.test(t.$("pl-counter").textContent) && /Logged .*3 sets/.test(t.$("thread").textContent), t.$("pl-counter").textContent);
  // ---- Mark Done with nothing ticked
  const before = n0(); t.click('[data-act="pl-mark"]'); await sleep(300);
  check("D5.1", "Mark Done with nothing ticked is refused client-side with a message", n0() === before && /Tick the sets/i.test(toast()), toast());
  // ---- ticking keeps typed values, rest timer lengths
  const ex2 = today.exercises[1];
  const rest2 = ex2.exercise.movement_type === "compound" ? 120 : 75;
  setVals(0, "9", "47.5"); t.click(rows()[0].querySelector(".check"));
  check("D4.1", "ticking keeps typed reps and kg", rows()[0].querySelector(".pl-reps").value === "9" && rows()[0].querySelector(".pl-w").value === "47.5");
  const shown = t.$("pl-rest-counter") && t.$("pl-rest-counter").textContent;
  check("D4.2", `rest timer starts at ${rest2}s for a ${ex2.exercise.movement_type} lift`, !t.$("pl-rest").classList.contains("hidden") && (shown === (rest2 === 120 ? "2:00" : "1:15") || shown === (rest2 === 120 ? "1:59" : "1:14")), "shown=" + shown + " movement=" + ex2.exercise.movement_type);
  t.click('[data-act="rest-add"]'); await sleep(300);
  check("D4.3", "+15s adds 15 seconds", /^(2:1[3-5]|1:2[89]|1:30)$/.test(t.$("pl-rest-counter").textContent), t.$("pl-rest-counter").textContent);
  // pause stops clock and rest
  t.click('[data-act="pl-pause"]'); await sleep(500);
  const c1 = t.$("pl-clock").textContent, r1 = t.$("pl-rest-counter").textContent; await sleep(2300);
  const c2 = t.$("pl-clock").textContent, r2 = t.$("pl-rest-counter").textContent;
  check("D4.4", "pause freezes both the workout clock and the rest timer", c1 === c2 && r1 === r2, `${c1}->${c2}  ${r1}->${r2}`);
  setVals(1, "10", "44");
  t.click('[data-act="pl-pause"]'); await sleep(2200);
  check("D4.5", "resume restarts both; typed values kept through pause", t.$("pl-clock").textContent !== c2 && rows()[1].querySelector(".pl-w").value === "44" && rows()[0].querySelector(".pl-w").value === "47.5", t.$("pl-clock").textContent);
  // prev/next keeps typed values and hides rest
  t.click('[data-act="pl-next"]'); await sleep(200);
  check("D4.6", "moving to the next exercise hides the rest timer and shows Exercise 3", /Exercise 3 of/.test(t.$("pl-counter").textContent) && t.$("pl-rest").classList.contains("hidden"));
  t.click('[data-act="pl-prev"]'); await sleep(200);
  check("D3.1", "typed values and ticks survive Next then Previous", rows()[0].querySelector(".pl-w").value === "47.5" && rows()[1].querySelector(".pl-w").value === "44" && rows()[0].querySelector(".check").classList.contains("on"), rows().map((r) => r.querySelector(".pl-w").value + "/" + r.querySelector(".check").classList.contains("on")).join(","));
  t.click('[data-act="pl-extra"]');
  check("D3.2", "extra set copies the previous set's reps and kg", rows().length === ex2.sets + 1 && rows()[rows().length - 1].querySelector(".pl-w").value === rows()[rows().length - 2].querySelector(".pl-w").value, rows().length + "");
  // rest after last set tick: tick all
  tickAll(); await sleep(100);
  check("D4.7", "ticking the last set does not start a rest timer", t.$("pl-rest").classList.contains("hidden"));
  // ---- double click Mark Done
  const nb = n0();
  const mark = t.q('[data-act="pl-mark"]'); mark.click(); mark.click(); await sleep(2500);
  const h2 = await hist();
  const ex2sets = h2.exercises.find((e) => e.name === ex2.exercise.name);
  check("D5.2", "double-clicking Mark Done sends one save", n0() - nb === 1, "log requests=" + (n0() - nb));
  check("D5.3", "double-click Mark Done does not skip an exercise (player shows Exercise 3 of N, not 4)", /Exercise 3 of/.test(t.$("pl-counter").textContent), t.$("pl-counter").textContent);
  check("D5.4", "double-click does not duplicate the saved sets", !!ex2sets && ex2sets.sets.length === ex2.sets + 1, "saved sets=" + (ex2sets && ex2sets.sets.length) + " expected=" + (ex2.sets + 1));
  console.log("INFO coach log lines:", (t.$("thread").textContent.match(/Logged/g) || []).length);
  // ---- swap
  t.click('[data-act="pl-swap"]'); await sleep(1500);
  check("D7.1", "swap sheet opens over the player with Back", t.sheetOpen() && !t.$("sheet-back").classList.contains("hidden") && /Swap/.test(t.sheet()));
  const ent3 = today.exercises.find((e) => body().includes(e.exercise.name)) || today.exercises[2];
  const alt = (await t.api("GET", `/v1/gym/plan/${ent3.entry_id}/alternatives?limit=30`)).data;
  check("D7.2", "all swap options are the same muscle group as the exercise", alt.items.length > 0 && alt.items.every((x) => x.muscle_group === ent3.exercise.muscle_group || !x.muscle_group), alt.muscle_group + " items=" + alt.items.length);
  t.click('[data-act="back"]'); await sleep(300);
  check("D7.3", "Back from swap returns to the player (sheet closed, player open)", t.playerOpen() && !t.sheetOpen());
  t.click('[data-act="pl-swap"]'); await sleep(1500);
  t.$("sw-q").value = "zzzzqq"; t.click('[data-act="swap-search"]'); await sleep(1200);
  check("D7.4", "swap search with no match says No matches", /No matches/.test(t.sheet()), t.sheet().slice(-60));
  t.$("sw-q").value = ""; t.click('[data-act="swap-search"]'); await sleep(1200);
  setVals(0, "11", "99");
  const pick = alt.items.find((x) => x.start_weight_kg !== null && x.start_weight_kg !== undefined) || alt.items[0];
  const btn = t.q(`[data-act="do-swap"][data-ex="${pick.exercise_id}"]`) || t.q('[data-act="do-swap"]');
  const pickId = btn.dataset.ex; btn.click(); await sleep(2500);
  const plan = (await t.api("GET", "/v1/gym/plan")).data;
  const e3 = [].concat(plan.days.push, plan.days.pull, plan.days.legs).find((e) => e.entry_id === ent3.entry_id);
  const altPicked = alt.items.find((x) => x.exercise_id === pickId);
  check("D7.5", "after swap the player is back, shows the new exercise name, and Swapped message is in chat", t.playerOpen() && !t.sheetOpen() && /Swapped/.test(t.$("thread").textContent) && body().includes(e3.exercise.name), e3.exercise.name);
  check("D7.6", "swap resets weight and target to the new exercise's start values (typed 99 kg is gone)", rows()[0].querySelector(".pl-w").value !== "99" && (altPicked.start_weight_kg === null || Number(rows()[0].querySelector(".pl-w").value) === e3.working_weight_kg), `box=${rows()[0].querySelector(".pl-w").value} plan weight=${e3.working_weight_kg} start=${altPicked.start_weight_kg}`);
  // ---- keep fixed
  t.click('[data-act="lock-toggle"]'); await sleep(800);
  check("D8.1", "Keep fixed toggles to Fixed", /Fixed/.test(t.q(".pl-tools").textContent));
  // ---- close with unsaved ticks asks confirm
  rows()[0].querySelector(".check").click();
  confirmAnswer = false; confirmCalls = 0;
  t.click('[data-act="pl-close"]'); await sleep(200);
  check("D11.1", "closing with ticked-but-unsaved sets asks for confirmation; No keeps the player open", confirmCalls === 1 && t.playerOpen(), "confirm calls=" + confirmCalls);
  confirmAnswer = true;
  // ---- finish workout through summary
  t.click('[data-act="pl-next"]'); await sleep(200);
  for (let i = 0; i < 8 && !/Workout complete/.test(t.$("pl-counter").textContent); i++) {
    tickAll(); t.click('[data-act="pl-mark"]'); await sleep(1800);
    if (t.sheetOpen() && /Milestone/.test(t.sheet())) { t.click('[data-act="keep-going"]'); await sleep(900); }
  }
  check("D9.1", "last exercise leads to the summary screen with exercises, sets, volume and time", /Workout complete/.test(t.$("pl-counter").textContent) && /Exercises/.test(body()) && /Sets/.test(body()) && /Volume/.test(body()) && /Time/.test(body()), body().slice(0, 140));
  const hh = await hist(); const apiSets = hh.exercises.reduce((n, e) => n + e.sets.length, 0); const apiVol = hh.exercises.reduce((n, e) => n + e.sets.reduce((m, s) => m + s.reps * (s.weight_kg || 0), 0), 0);
  const cards = t.qa("#pl-body .stats .big").map((x) => x.textContent);
  check("D9.2", "summary numbers match what was saved (exercises, sets, volume)", Number(cards[0]) === hh.exercises.length && Number(cards[1]) === apiSets && Math.abs(Number(cards[2]) - Math.round(apiVol)) <= 1, `summary=${cards.join("/")} api=${hh.exercises.length}/${apiSets}/${Math.round(apiVol)}`);
  check("D9.3", "UX: Swap button is still active on the summary screen (swaps an exercise that is not on screen)", !t.q('[data-act="pl-swap"]').disabled, "swap/pause enabled on summary");
  t.click('[data-act="pl-finish"]'); await sleep(1500);
  check("D9.4", "Finish closes the player and the coach posts the workout summary", !t.playerOpen() && /Workout done!/.test(t.$("thread").textContent), t.$("thread").textContent.slice(-160));
  // ---- today sheet after finishing
  t.click('.pills [data-act="today"]'); await sleep(500);
  check("D1.1", "after training, What to do today shows the 'Nice work' sheet, not the player", !t.playerOpen() && /Nice work/.test(t.sheet()), t.sheet().slice(0, 80));
  check("D8.2", "cards show the 'fixed' chip for the fixed exercise and 'N sets' for logged ones", /fixed/.test(t.sheet()) && /✓ \d+ sets/.test(t.sheet()));
  t.click('[data-act="pl-start"]'); await sleep(400);
  check("D1.3", "'Train again' opens a player where the sets can be edited without pressing Edit", !t.q(".setrow4 .pl-w").disabled, "inputs disabled=" + t.q(".setrow4 .pl-w").disabled);
  // timers: how many intervals alive
  t.click('[data-act="pl-close"]'); await sleep(300);
  for (let i = 0; i < 5; i++) { t.click('.pills [data-act="today"]'); await sleep(150); if (t.q('[data-act="pl-start"]')) { t.click('#sheet-content [data-act="pl-start"]'); } await sleep(150); if (t.playerOpen()) t.click('[data-act="pl-close"]'); await sleep(150); t.click('[data-act="close-sheet"]'); }
  check("T1.1", "open/close the player 6 times leaves no running interval", timers.active.size === 0, `created=${timers.set} cleared=${timers.clr} active=${timers.active.size}`);
  // ---- reload mid workout (fresh account state: use plan of tomorrow? use same: all saved) -> test reload with unsaved ticks via a 2nd tab on exercise
  // ---- two tabs: edit same exercise in both
  const A = t; const B = await mk(); await sleep(2500);
  for (const x of [A, B]) { x.click('.pills [data-act="today"]'); await sleep(500); if (x.q('[data-act="pl-start"]') && !x.playerOpen()) { x.click('#sheet-content [data-act="pl-start"]'); await sleep(300); } }
  for (const x of [A, B]) { x.click('[data-act="pl-edit"]'); }
  const nameA = A.q("#pl-body h1").textContent;
  const nRows = A.qa(".setrow4").length;
  A.inp(A.qa(".setrow4")[0].querySelector(".pl-w"), "20"); tickAll(A);
  B.inp(B.qa(".setrow4")[0].querySelector(".pl-w"), "30"); tickAll(B);
  A.click('[data-act="pl-mark"]'); B.click('[data-act="pl-mark"]'); await sleep(2500);
  const h3 = (await t.api("GET", "/v1/gym/history?days=2")).data.days[0];
  const first = h3.exercises.find((e) => e.name === nameA);
  check("TT1", "two tabs saving the same exercise leaves one coherent set list (no duplicates)", !!first && first.sets.length === nRows, `ex=${nameA} sets=${first && first.sets.length} expected=${nRows} weights=${first && first.sets.map((s) => s.weight_kg).join(",")}`);
  check("TT2", "two tabs: the tab that saved second is told that the data changed under it", /changed|another|conflict|newer/i.test(B.$("toast").textContent), "toast in 2nd tab='" + B.$("toast").textContent + "' weights now=" + (first && first.sets.map((s) => s.weight_kg).join(",")));
  // ---- close while editing with changes
  A.click('[data-act="pl-edit"]'); A.inp(A.qa(".setrow4")[0].querySelector(".pl-w"), "55"); A.qa(".setrow4")[0].querySelector(".check").click(); confirmCalls = 0;
  A.click('[data-act="pl-close"]'); await sleep(200);
  check("D6.1", "closing the player while editing with unsaved changes asks for confirmation", confirmCalls === 1, "confirm calls=" + confirmCalls + " (edits silently discarded)");
  // ---- reload mid workout: new tab opens player at first unsaved exercise
  const C = await mk(); await sleep(2500);
  C.click('.pills [data-act="today"]'); await sleep(500);
  check("D12.1", "reload: a reloaded page keeps what was saved (Done today) and shows the player or sheet for the day", !!(C.playerOpen() || C.sheetOpen()), C.sheet().slice(0, 40));
  check("D12.3", "browser Back is handled while the player/sheet is open (a history entry is pushed)", A.w.history.length > 1, "history.length=" + A.w.history.length + " (no pushState/popstate in main.js, so the phone Back button leaves the page)");
  check("Z.1", "no script errors", A.errors.length + B.errors.length + C.errors.length === 0, A.errors.concat(B.errors, C.errors).join("|"));
  finish();
})();
