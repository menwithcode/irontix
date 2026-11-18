// UI flow 06: recovery day, break mode, rest/done/paused screens (stubbed where the calendar cannot be changed), expiry/sign-out while the player is open, reload mid-workout.
// usage: HARNESS=<dir> node flow_ui_06_recovery_break_states.cjs <email1> <email2> <email3>
const { boot, check, finish, sleep, login, API } = require("./lib.cjs");
const jres = (o) => new Response(JSON.stringify(o), { status: 200, headers: { "Content-Type": "application/json" } });
(async () => {
  const [e1, e2, e3] = [process.argv[2] || "e2e.ui.r1@example.com", process.argv[3] || "e2e.ui.r2@example.com", process.argv[4] || "e2e.ui.r3@example.com"];
  const mkUser = async (em) => { const tok = await login(em); tok.em = em; const s = await boot({ tok }); await s.api("POST", "/v1/gym/onboarding", { age: 28, level: "medium", plan_code: "ppl_6day" }); return tok; };
  const tok1 = await mkUser(e1), tok2 = await mkUser(e2), tok3 = await mkUser(e3);
  const openUnsaved = async (x) => { x.click('.pills [data-act="today"]'); await sleep(500); if (!x.playerOpen()) { const card = x.qa('#sheet-content .ex').find((c) => !/sets/.test(c.textContent)); x.click(card); await sleep(300); } for (let i = 0; i < 6 && /Done today/.test(x.$("pl-body").textContent); i++) { x.click('[data-act="pl-next"]'); await sleep(100); } };
  // ===== recovery (user 1)
  let t = await boot({ tok: tok1 }); await sleep(2500);
  check("I1.1", "Recovery day chip shows on a fresh day", /Recovery day/.test(t.$("chips").textContent), t.$("chips").textContent);
  t.click('#chips [data-act="recovery"]'); await sleep(900);
  const items = t.qa(".rc").length;
  check("I1.2", "recovery sheet lists optional stretches (text only, no picture boxes) and Back", items >= 6 && !t.$("sheet-back").classList.contains("hidden") && t.qa("#sheet-content label.ex img, #sheet-content label.ex .thumb").length === 0, "items=" + items + " pictures=" + t.qa("#sheet-content label.ex img, #sheet-content label.ex .thumb").length);
  console.log("INFO recovery list is one flat list of", items, "stretches (no grouping or search)");
  check("I1.3", "A11Y: recovery checkboxes are inside labels (name is the exercise name) but checkbox is a 12px-padded default control", t.qa("#sheet-content label.ex input.rc").length === items);
  t.qa(".rc").slice(0, 6).forEach((c) => { c.checked = true; });
  t.click('[data-act="log-recovery"]'); await sleep(700);
  check("I1.4", "choosing 6 stretches is refused with 'Pick at most 5.'", /at most 5/i.test(t.$("toast").textContent), t.$("toast").textContent);
  t.qa(".rc").forEach((c, i) => { c.checked = i < 2; });
  const nr = t.calls.filter((c) => /gym\/recovery$/.test(c.u) && c.o && c.o.method === "POST").length;
  const lg = t.q('[data-act="log-recovery"]'); lg.click(); lg.click(); await sleep(1800);
  console.log("INFO toast after double tap on Log recovery:", t.$("toast").textContent);
  check("I1.5", "double-tapping Log recovery day sends one request and shows no error", /Only one recovery/.test(t.$("toast").textContent) === false && t.calls.filter((c) => /gym\/recovery$/.test(c.u) && c.o && c.o.method === "POST").length - nr === 1, "requests=" + (t.calls.filter((c) => /gym\/recovery$/.test(c.u) && c.o && c.o.method === "POST").length - nr));
  check("I1.6", "recovery logged: coach confirms, sheet closed, Recovery chip gone (one per week)", /Recovery day logged/.test(t.$("thread").textContent) && !t.sheetOpen() && !/Recovery day/.test(t.$("chips").textContent), t.$("chips").textContent);
  const rec2 = await t.api("POST", "/v1/gym/recovery", { exercise_ids: [] });
  check("I1.7", "a second recovery day in the same week is refused by the API with a clear message", rec2.status >= 400 && /week|already|once/i.test(JSON.stringify(rec2.data)), rec2.status + " " + JSON.stringify(rec2.data));
  t.click('.pills [data-act="today"]'); await sleep(500);
  console.log("INFO after recovery, today panel:", t.sheetOpen() ? t.sheet().slice(0, 140) : "player open=" + t.playerOpen());
  check("I1.8", "after a recovery day, the user can still open today's workout (player or sheet) without an error", t.playerOpen() || t.sheetOpen(), "");
  t.click('[data-act="close-sheet"]');
  const d = (await t.api("GET", "/v1/gym/dashboard")).data;
  check("I1.9", "dashboard heat map marks today as a recovery day (green)", d.heatmap.some((c) => c.recovery), "recovery cells=" + d.heatmap.filter((c) => c.recovery).length);
  // ===== recovery refused after lifting (user 2)
  t = await boot({ tok: tok2 }); await sleep(2500);
  const today2 = (await t.api("GET", "/v1/gym/today")).data;
  await t.api("POST", `/v1/gym/plan/${today2.exercises[0].entry_id}/log`, { sets: [{ reps: 8, weight_kg: today2.exercises[0].working_weight_kg }] });
  const t2 = await boot({ tok: tok2 }); await sleep(2500);
  check("I2.1", "after lifting today the Recovery chip is hidden", !/Recovery day/.test(t2.$("chips").textContent), t2.$("chips").textContent);
  const rec = await t2.api("POST", "/v1/gym/recovery", { exercise_ids: [] });
  check("I2.2", "API refuses a recovery day after lifting, with a message", rec.status >= 400, rec.status + " " + JSON.stringify(rec.data));
  // ===== break mode (user 3)
  t = await boot({ tok: tok3 }); await sleep(2500);
  t.click('#chips [data-act="pause-sheet"]'); await sleep(200);
  check("J1.1", "break sheet: five reasons, 'I'm injured' preselected, doctor/physio note", t.qa("#pz-reason .choice").length === 5 && t.q("#pz-reason .choice.on").dataset.val === "injured" && /doctor or physio/.test(t.sheet()));
  t.click('#pz-reason .choice[data-val="travelling"]');
  const np = t.calls.filter((c) => /gym\/pause$/.test(c.u)).length;
  const pb = t.q('[data-act="do-pause"]'); pb.click(); pb.click(); await sleep(2000);
  check("J1.2", "double-tapping Pause my plan sends one request and shows no error toast", t.calls.filter((c) => /gym\/pause$/.test(c.u)).length - np === 1 && !/wrong|already/i.test(t.$("toast").textContent), "requests=" + (t.calls.filter((c) => /gym\/pause$/.test(c.u)).length - np) + " toast=" + t.$("toast").textContent);
  check("J1.3", "chips switch to Resume training; streak chip stays", /Resume training/.test(t.$("chips").textContent) && !/Take a break/.test(t.$("chips").textContent) && /streak/.test(t.$("chips").textContent));
  check("J1.4", "Recovery chip is not offered during a break", !/Recovery day/.test(t.$("chips").textContent), t.$("chips").textContent);
  t.click('.pills [data-act="today"]'); await sleep(500);
  check("J1.5", "today during a break shows the paused screen with reason and 'streak is safe'", !t.playerOpen() && /Plan paused/.test(t.sheet()) && /travelling/.test(t.sheet()) && /streak is safe/i.test(t.sheet()) && /Day \d+ of your break/.test(t.sheet()), t.sheet().slice(0, 160));
  t.click('[data-act="close-sheet"]');
  // greeting button during break
  const rl = await boot({ tok: tok3 }); await sleep(2500);
  check("J1.6", "reload during a break: greeting says plan is paused and streak is safe", /paused/.test(rl.$("thread").textContent) && /streak is safe/i.test(rl.$("thread").textContent), rl.$("thread").textContent.slice(0, 160));
  check("J1.7", "UX: greeting during a break still offers a 'Start today's workout' button", /Start today's workout/.test(rl.$("dock").textContent), "button present while paused=" + /Start today's workout/.test(rl.$("thread").textContent));
  rl.click('#dock [data-act="today"]'); await sleep(500);
  check("J1.8", "tapping that button during a break shows the paused screen (no crash)", /Plan paused/.test(rl.sheet()));
  const wlog = await rl.api("POST", `/v1/gym/plan/${(await rl.api("GET", "/v1/gym/plan")).data.days.push[0].entry_id}/log`, { sets: [{ reps: 8, weight_kg: 20 }] });
  console.log("INFO logging while paused via API ->", wlog.status, JSON.stringify(wlog.data).slice(0, 120));
  rl.click('#sheet-content [data-act="resume"]'); await sleep(1800);
  check("J2.1", "Resume: coach says welcome back and plan unchanged for a short break; chips switch back", /Welcome back/.test(rl.$("thread").textContent) && /Take a break/.test(rl.$("chips").textContent) && !rl.sheetOpen(), rl.$("thread").textContent.slice(-160));
  const nr2 = rl.calls.filter((c) => /gym\/resume$/.test(c.u)).length;
  rl.click('#chips [data-act="pause-sheet"]'); await sleep(200); rl.click('[data-act="do-pause"]'); await sleep(1500);
  console.log("INFO pause after logging today ->", rl.$("toast").textContent, "| chips:", rl.$("chips").textContent);
  if (!rl.q('#chips [data-act="resume"]')) { const rr = await boot({ tok: tok1 }); await sleep(2000); rr.click('#chips [data-act="pause-sheet"]'); await sleep(200); rr.click('[data-act="do-pause"]'); await sleep(1500); rl.w = rr.w; Object.assign(rl, rr); }
  const rb = rl.q('#chips [data-act="resume"]'); rb.click(); rb.click(); await sleep(1800);
  check("J2.2", "double-tapping Resume sends one request and shows no error", rl.calls.filter((c) => /gym\/resume$/.test(c.u)).length - nr2 === 1 && !/wrong|not paused/i.test(rl.$("toast").textContent), "requests=" + (rl.calls.filter((c) => /gym\/resume$/.test(c.u)).length - nr2) + " toast=" + rl.$("toast").textContent);
  // ===== rest / done / recovery_done / paused stubbed screens
  const stubToday = (status, extra) => (u, o) => (/\/v1\/gym\/today$/.test(u) ? fetch(u, o).then((r) => r.json()).then((j) => jres(Object.assign({}, j, { status, exercises: status === "lift" ? j.exercises : j.exercises }, extra))) : fetch(u, o));
  const rest = await boot({ tok: tok2, fetchWrap: stubToday("rest", { category: null, next_category: "pull", recovery_available: true }) }); await sleep(2500);
  check("D1.R1", "[stubbed rest day] greeting says rest day and next muscle day", /rest day/.test(rest.$("thread").textContent) && /Pull day/.test(rest.$("thread").textContent), rest.$("thread").textContent.slice(0, 120));
  rest.click('.pills [data-act="today"]'); await sleep(500);
  check("D1.R2", "[stubbed rest day] today shows the small sheet (not the player) with 'Train pull anyway' and a recovery button", !rest.playerOpen() && /Rest day/.test(rest.sheet()) && !!rest.q('[data-act="train-anyway"]') && !!rest.q('[data-act="recovery"]'), rest.sheet().slice(0, 140));
  rest.click('[data-act="train-anyway"]'); await sleep(300);
  check("D1.R3", "[stubbed rest day] 'Train anyway' reveals Start workout and the list", !!rest.q('#sheet-content [data-act="pl-start"]') && rest.qa("#sheet-content .ex").length >= 1);
  const done = await boot({ tok: tok2, fetchWrap: stubToday("done", {}) }); await sleep(2500);
  done.click('.pills [data-act="today"]'); await sleep(500);
  check("D1.D1", "[stubbed finished day] shows 'Nice work' sheet, not the player", !done.playerOpen() && /Nice work/.test(done.sheet()));
  const rd = await boot({ tok: tok2, fetchWrap: stubToday("recovery_done", { category: null, next_category: "legs" }) }); await sleep(2500);
  check("D1.RD1", "[stubbed recovery done] greeting says Recovery day logged and the next day", /Recovery day logged/.test(rd.$("thread").textContent) && /Legs day/.test(rd.$("thread").textContent), rd.$("thread").textContent.slice(0, 120));
  const part = await boot({ tok: tok2 }); await sleep(2500);
  const ptd = (await part.api("GET", "/v1/gym/today")).data; const nlogged = ptd.exercises.filter((e) => (e.logged_today || []).length).length;
  part.click('.pills [data-act="today"]'); await sleep(500);
  check("D1.P1", "after logging only some exercises (" + nlogged + " of " + ptd.exercises.length + ") the day is not announced as finished", ptd.status !== "done" && !/Nice work/.test(part.sheet()) , `API status='${ptd.status}' sheet='${part.sheet().slice(0, 90)}' greeting='${part.$("thread").textContent.slice(0, 120)}'`);
  part.click('[data-act="close-sheet"]');
  // ===== slow Mark Done (in-flight feedback)
  const tok4 = tok2; let slow = false;
  const sp = await boot({ tok: tok4, fetchWrap: (u, o) => (slow && /\/log$/.test(u) ? new Promise((r) => setTimeout(() => r(fetch(u, o)), 1500)) : fetch(u, o)) }); await sleep(2500);
  await openUnsaved(sp);
  sp.qa(".setrow4 .check")[0] && sp.qa(".setrow4 .check")[0].click(); slow = true;
  sp.click('[data-act="pl-mark"]'); await sleep(200);
  check("R7.1", "while a save is in flight the Mark Done button shows progress or is disabled", sp.q('[data-act="pl-mark"]').disabled || /Saving/.test(sp.q('[data-act="pl-mark"]').textContent), "button text='" + sp.q('[data-act="pl-mark"]').textContent + "' disabled=" + sp.q('[data-act="pl-mark"]').disabled);
  await sleep(2500); slow = false;
  // ===== expiry mid-workout: access token stops working but refresh works
  let expireAT = false; const origAT = tok2.at;
  const ex = await boot({ tok: tok2, fetchWrap: (u, o) => { const h = (o && o.headers) || {}; if (expireAT && h.Authorization && h.Authorization === "Bearer " + exAT()) return Promise.resolve(new Response(JSON.stringify({ error: { message: "Token expired" } }), { status: 401 })); return fetch(u, o); } }); await sleep(2500);
  function exAT() { return origCurrent; }
  let origCurrent = ex.w.localStorage.getItem("at");
  await openUnsaved(ex);
  const counterBefore = ex.$("pl-counter").textContent;
  ex.qa(".setrow4 .check")[0].click(); expireAT = true;
  ex.click('[data-act="pl-mark"]'); await sleep(2500);
  check("R8.1", "access token expires during a workout: Mark Done still saves after a silent refresh", ex.playerOpen() && ex.$("pl-counter").textContent !== counterBefore && ex.w.localStorage.getItem("at") !== origCurrent, `counter ${counterBefore} -> ${ex.$("pl-counter").textContent}; token replaced=${ex.w.localStorage.getItem("at") !== origCurrent}; toast=${ex.$("toast").textContent}`);
  // ===== session revoked while player is open (refresh refused)
  const timers = new Set();
  const rv = await boot({ tok: tok2, pre: (w) => { const si = w.setInterval.bind(w), ci = w.clearInterval.bind(w); w.setInterval = (f, ms) => { const id = si(f, ms); timers.add(id); return id; }; w.clearInterval = (id) => { timers.delete(id); return ci(id); }; }, fetchWrap: (u, o) => { if (killed && !/\/gym\/meta$/.test(u)) return Promise.resolve(new Response(JSON.stringify({ error: { message: "Unauthorized" } }), { status: 401 })); return fetch(u, o); } }); let killed = false; await sleep(2500);
  await openUnsaved(rv);
  rv.qa(".setrow4 .check")[0].click(); killed = true;
  rv.click('[data-act="pl-mark"]'); await sleep(1500);
  check("R9.1", "session revoked during a workout: the player is closed and the login screen is usable", !rv.playerOpen() && !rv.$("v-auth").classList.contains("hidden"), `player open=${rv.playerOpen()} auth visible=${!rv.$("v-auth").classList.contains("hidden")} (a full-screen player (z-index 40) is left on top of the login screen)`);
  check("R9.2", "session revoked during a workout: the player clock interval is stopped", timers.size === 0, "running intervals=" + timers.size);
  check("R9.3", "session revoked during a workout: user is told their session ended (and what happened to the unsaved sets)", /session|sign/i.test(rv.$("auth-err").textContent), "auth-err='" + rv.$("auth-err").textContent + "'");
  // reload mid-workout (unsaved ticks) — fresh page opens player at the first unsaved exercise with defaults
  killed = false;
  const rm = await boot({ tok: tok2 }); await sleep(2500);
  await openUnsaved(rm);
  rm.inp(rm.q(".setrow4 .pl-w"), "61"); rm.qa(".setrow4 .check")[0].click();
  const rm2 = await boot({ tok: tok2 }); await sleep(2500);
  await openUnsaved(rm2);
  check("D12.2", "reload mid-workout: unsaved ticks and typed weights are lost (no draft); player reopens at the first unsaved exercise", rm2.q(".setrow4 .pl-w").value !== "61" && rm2.qa(".setrow4 .check.on").length === 0, "weight box after reload=" + rm2.q(".setrow4 .pl-w").value + " (no beforeunload warning, no draft)");
  check("Z.1", "no script errors", [t, t2, rl, rest, done, rd, sp, ex, rv, rm, rm2].every((x) => x.errors.length === 0), [t, rl, rv].map((x) => x.errors.join("|")).join("|"));
  finish();
})();
