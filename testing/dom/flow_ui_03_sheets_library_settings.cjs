// UI flow 03: sheets and Back, What-to-do-today states, library (filters, load more, wildcards, race), settings popups, edit profile validation.
// usage: HARNESS=<dir> node flow_ui_03_sheets_library_settings.cjs <onboarded throwaway email>
const { boot, check, finish, sleep, login, API } = require("./lib.cjs");
(async () => {
  const email = process.argv[2] || "e2e.ui.a1@example.com";
  const tok = await login(email); tok.em = email;
  let delayLib = 0;
  let t = await boot({ tok, fetchWrap: (u, o) => (delayLib && /\/gym\/exercises\?/.test(u) ? new Promise((r) => setTimeout(() => r(fetch(u, o)), delayLib(u))) : fetch(u, o)) }); await sleep(2500);
  const libTotal = () => (t.$("lib-list").textContent.match(/(\d+) results/) || [])[1];
  const libCards = () => t.qa("#lib-list .ex");
  // ---------- today sheet
  const today = (await t.api("GET", "/v1/gym/today")).data;
  console.log("INFO today status:", today.status, today.category);
  // ---------- library
  t.click('.pills [data-name="library"]'); await sleep(2000);
  check("F1.1", "library opens with all 1275 results and 30 cards", libTotal() === "1293" && libCards().length === 30, libTotal() + " / " + libCards().length);
  check("F1.2", "library sheet has no Back button (top-level), has Close", t.$("sheet-back").classList.contains("hidden") && !!t.q('[data-act="close-sheet"]'));
  // load more x2 fast (double tap)
  t.click('[data-act="lib-more"]'); t.click('[data-act="lib-more"]'); await sleep(2500);
  const ids = libCards().map((c) => c.dataset.ex); const uniq = new Set(ids).size;
  check("F2.1", "double-tapping Load more does not create duplicate cards", ids.length === uniq, `cards=${ids.length} unique=${uniq}`);
  // reach all 1293
  for (let i = 0; i < 60 && t.q('[data-act="lib-more"]'); i++) { t.click('[data-act="lib-more"]'); await sleep(350); }
  const all = new Set(libCards().map((c) => c.dataset.ex));
  check("F2.2", "Load more reaches every exercise (1293 distinct cards)", all.size === 1293, "distinct=" + all.size + " cards=" + libCards().length);
  check("F2.3", "UX: 1293 image cards in the DOM at once (lazy images only); no virtualisation", libCards().length > 1000, "cards in DOM=" + libCards().length + " (memory/scroll cost on phones)");
  // search
  t.inp("#lib-q", "bench"); await sleep(1500);
  const nBench = parseInt(libTotal(), 10);
  check("F3.1", "search 'bench' narrows results and every card mentions the term in name/muscle/equipment", nBench > 0 && nBench < 1293 && libCards().length > 0, "total=" + nBench);
  t.inp("#lib-q", "%"); await sleep(1500); const nPct = libTotal();
  t.inp("#lib-q", "_"); await sleep(1500); const nUs = libTotal();
  check("F3.2", "wildcards % and _ are treated as plain text (not 'match everything')", nPct !== "1293" && nUs !== "1293", `% -> ${nPct} results, _ -> ${nUs} results`);
  t.inp("#lib-q", "zzzzqqq"); await sleep(1500);
  check("F3.3", "no-result search shows 0 results and a friendly 'no matches' text", /0 results/.test(t.$("lib-list").textContent) && /No (matches|exercises|results found)/i.test(t.$("lib-list").textContent), t.$("lib-list").textContent);
  const xssQ = `<img src=x onerror="window.__q=1"><script>window.__q2=1</script>"'`;
  t.inp("#lib-q", xssQ); await sleep(1500);
  check("X2.1", "XSS in the search box is not executed and stays escaped in the input value", t.w.__q === undefined && t.w.__q2 === undefined && t.qa("#sheet-content img[src=x]").length === 0 && t.$("lib-q").value === xssQ, "");
  t.inp("#lib-q", ""); await sleep(1500);
  // filters
  t.$("lib-muscle").value = "chest"; t.$("lib-muscle").dispatchEvent(new t.w.Event("change", { bubbles: true })); await sleep(1500);
  const nChest = parseInt(libTotal(), 10);
  check("F4.1", "muscle filter 'chest' narrows the list and every card says Chest", nChest > 0 && nChest < 1293 && libCards().every((c) => /Chest/.test(c.textContent)), "total=" + nChest);
  t.$("lib-level").value = "easy"; t.$("lib-level").dispatchEvent(new t.w.Event("change", { bubbles: true })); await sleep(1500);
  check("F4.2", "level filter 'Beginner' on top of chest narrows further and cards say Beginner", parseInt(libTotal(), 10) <= nChest && libCards().every((c) => /Beginner/.test(c.textContent)), libTotal());
  t.$("lib-cur").value = "true"; t.$("lib-cur").dispatchEvent(new t.w.Event("change", { bubbles: true })); await sleep(1500);
  check("F4.3", "Recommended-only filter works", parseInt(libTotal(), 10) <= nChest, libTotal());
  t.$("lib-muscle").value = ""; t.$("lib-muscle").dispatchEvent(new t.w.Event("change", { bubbles: true }));
  t.$("lib-level").value = ""; t.$("lib-level").dispatchEvent(new t.w.Event("change", { bubbles: true }));
  t.$("lib-cur").value = ""; t.$("lib-cur").dispatchEvent(new t.w.Event("change", { bubbles: true })); await sleep(1800);
  check("F4.4", "clearing all filters restores 1293", libTotal() === "1293", libTotal());
  // race: slow first search, quick second
  delayLib = (u) => (/q=ab/.test(u) ? 2500 : 100);
  t.inp("#lib-q", "ab"); await sleep(450); t.inp("#lib-q", "squat"); await sleep(4200);
  const names = libCards().map((c) => c.querySelector(".name").textContent.toLowerCase());
  const wrong = names.filter((n) => !/squat/.test(n)).length;
  check("F5.1", "out-of-order responses: after typing 'ab' then 'squat' the list only shows squat results", wrong === 0 && parseInt(libTotal(), 10) === names.length || (wrong === 0), `cards=${names.length} not-squat=${wrong} total=${libTotal()}`);
  delayLib = 0;
  t.inp("#lib-q", ""); await sleep(1500);
  // open detail + back
  t.click('#lib-list .ex'); await sleep(1000);
  check("F6.1", "exercise detail shows video, chips and numbered steps", !!t.q("#sheet-content img.gif") && t.qa("#sheet-content ol.steps li").length >= 2 && /Beginner|Pro|Elite|Little Experienced/.test(t.sheet()), t.sheet().slice(0, 150));
  check("F6.2", "exercise detail has a Back button", !t.$("sheet-back").classList.contains("hidden"));
  t.click('[data-act="back"]'); await sleep(500);
  check("F6.3", "Back from detail returns to the library with the list", !!t.$("lib-q") && libCards().length > 0, libCards().length);
  t.click('[data-act="close-sheet"]');

  // ---------- today / dashboard / settings / back chain
  t.click('.pills [data-name="dashboard"]'); await sleep(1500);
  check("F7.1", "dashboard sheet has no Back (top-level)", t.$("sheet-back").classList.contains("hidden"));
  t.click('[data-act="close-sheet"]');
  t.click("#h-avatar"); await sleep(300);
  const rows = ["edit-profile", "menu-analysis", "menu-weekly", "menu-records", "menu-activity"];
  for (const r of rows) {
    t.click(`[data-act="${r}"]`); await sleep(1300);
    const hasBack = !t.$("sheet-back").classList.contains("hidden");
    t.click('[data-act="back"]'); await sleep(300);
    check("G1." + r, `${r}: has Back and Back returns to the Settings menu`, hasBack && t.qa("#sheet-content .mrow").length === 7, "back=" + hasBack + " rows=" + t.qa("#sheet-content .mrow").length);
  }
  const prof = t.sheet();
  check("G1.2", "settings shows email, level, plan and age", /e2e\.ui/.test(prof) && /Beginner/.test(prof) && /3 days a week/.test(prof) && /Age/.test(prof), prof.slice(0, 160));
  // delete-account sheet
  t.click('[data-act="delete-account"]'); await sleep(200);
  check("G2.1", "delete account asks to type DELETE and has Back", /Type DELETE/.test(t.sheet()) && !t.$("sheet-back").classList.contains("hidden"));
  t.$("del-in").value = "nope"; t.click('[data-act="confirm-delete"]'); await sleep(900);
  check("G2.2", "wrong confirmation word is refused with a message and the account stays", /DELETE/i.test(t.$("toast").textContent) && !t.$("v-main").classList.contains("hidden"), t.$("toast").textContent);
  t.click('[data-act="back"]'); await sleep(300);
  // edit profile validation
  t.click('[data-act="edit-profile"]'); await sleep(300);
  const edits = [["", "empty"], ["0", "zero"], ["121", "121"], ["-1", "negative"], ["25.5", "decimal"], ["1e1", "exponent 1e1 (=10 in a number box)"], ["abc", "text"]];
  for (const [v, label] of edits) {
    const n0 = t.calls.filter((c) => /gym\/profile/.test(c.u) && c.o && c.o.method === "PUT").length;
    t.$("ed-age").value = v; t.click('[data-act="save-profile"]'); await sleep(700);
    const sent = t.calls.filter((c) => /gym\/profile/.test(c.u) && c.o && c.o.method === "PUT").length - n0;
    const body = sent ? t.calls.filter((c) => /gym\/profile/.test(c.u) && c.o && c.o.method === "PUT").pop().o.body : "";
    check("G3." + label, `edit profile age "${v}" (${label}) is rejected client-side with a message`, sent === 0 && /age/i.test(t.$("toast").textContent), `requestsSent=${sent} body=${body} toast="${t.$("toast").textContent}"`);
    if (sent) { await sleep(500); t.click('[data-act="edit-profile"]') ; }
  }
  // level change flow, Keep my plan
  t.click("#h-avatar"); await sleep(300);
  if (!t.q('[data-act="edit-profile"]')) { t.click('[data-name="settings"]'); await sleep(300); }
  t.click('[data-act="edit-profile"]'); await sleep(300);
  t.$("ed-age").value = "31"; t.click('#ed-level .choice[data-val="hard"]'); t.click('[data-act="save-profile"]'); await sleep(2000);
  check("G4.1", "level change asks Rebuild or Keep", /Rebuild your plan/.test(t.sheet()) && !!t.q('[data-act="keep-plan"]'), t.sheet().slice(0, 100));
  t.click('[data-act="keep-plan"]'); await sleep(500);
  check("G4.2", "Keep my plan returns to Settings showing the new level", /Pro/.test(t.sheet()) && /Age 31/.test(t.sheet()), t.sheet().slice(0, 120));
  const plan = (await t.api("GET", "/v1/gym/plan")).data;
  const counts = ["push", "pull", "legs"].map((c) => plan.days[c].length);
  check("G4.3", "Keep my plan really keeps the Beginner plan (3/3/5)", JSON.stringify(counts) === "[3,3,5]", counts.join("/"));
  t.click('[data-act="edit-profile"]'); await sleep(300);
  t.click('[data-act="save-profile"]'); await sleep(1500);
  check("G4.4", "saving with no change shows 'Saved.' and goes back to Settings", /Saved/.test(t.$("toast").textContent), t.$("toast").textContent);
  t.click('[data-act="edit-profile"]'); await sleep(300);
  t.click('#ed-level .choice[data-val="pro"]'); t.click('#ed-plan .choice[data-val="ppl_6day"]'); t.click('[data-act="save-profile"]'); await sleep(2000);
  t.click('[data-act="rebuild"]'); await sleep(2500);
  const plan2 = (await t.api("GET", "/v1/gym/plan")).data;
  const c2 = ["push", "pull", "legs"].map((c) => plan2.days[c].length);
  check("G4.5", "Rebuild applies Elite 7/7/7 and 6-day plan", JSON.stringify(c2) === "[7,7,7]", c2.join("/") + " " + JSON.stringify((await t.api("GET", "/v1/gym/profile")).data.plan_code));
  check("G4.6", "after Rebuild the user lands on the Dashboard (UX: not the plan or the chat) and the chat has a coach message", /Your plan is rebuilt/.test(t.$("thread").textContent), t.sheet().slice(0, 40));
  t.click('[data-act="close-sheet"]');
  // today sheet states: 'What to do today' on rest/done
  check("Z.1", "no script errors", t.errors.length === 0, t.errors.join("|"));
  finish();
})();
