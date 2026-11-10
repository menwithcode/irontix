// UI flow 01: login screen, session handling, onboarding validation, brand-new-account empty states.
// usage: HARNESS=<harness dir> node flow_ui_01_auth_onboarding.cjs [email]
const { boot, check, finish, sleep, login, API } = require("./lib.cjs");
(async () => {
  const email = process.argv[2] || "e2e.ui.a1@example.com";
  // ---- login screen, no token
  let t = await boot({ dev: "e2e-ui-anon-1" }); await sleep(6500);
  check("A1.1", "login screen visible with no token", !t.$("v-auth").classList.contains("hidden") && t.$("v-main").classList.contains("hidden") && t.$("v-onboard").classList.contains("hidden"));
  check("A1.2", "one Google button container, no password/email form", !!t.$("g-btn") && t.qa("#v-auth input, #v-auth form, #v-auth [type=password]").length === 0, t.qa("#v-auth input").length);
  check("A1.3", "login shows a friendly message when Google is unavailable (GSI not loadable in harness)", !t.$("g-unavailable").classList.contains("hidden") || t.$("g-btn").children.length > 0, t.$("g-unavailable").className);
  for (const p of ["/v1/auth/login", "/v1/auth/signup", "/v1/auth/password-reset/request", "/v1/auth/password-reset/confirm"]) {
    const r = await fetch(API + p, { method: "POST", headers: { "Content-Type": "application/json", "X-Device-Id": "e2e-ui-anon-1" }, body: "{}" });
    check("A1.4", "old route " + p + " returns 404", r.status === 404, r.status);
  }
  // ---- bad stored tokens
  t = await boot({ tok: { at: "garbage.token.value", rt: "garbage-refresh", dev: "e2e-ui-bad-1" } }); await sleep(1500);
  check("A2.1", "garbage tokens: lands on login with a clear message", !t.$("v-auth").classList.contains("hidden") && /session ended/i.test(t.$("auth-err").textContent), t.$("auth-err").textContent);
  check("A2.2", "garbage tokens are removed from storage", !t.w.localStorage.getItem("at") && !t.w.localStorage.getItem("rt"));
  // ---- fresh account
  const tok = await login(email);
  tok.em = email;
  t = await boot({ tok }); await sleep(2500);
  check("A3.1", "new account goes to onboarding", !t.$("v-onboard").classList.contains("hidden") && /Set up your plan/.test(t.$("v-onboard").textContent), t.errors.join("|"));
  const lv = t.qa("#ob-level .choice").map((c) => c.querySelector("b").textContent);
  check("A3.2", "four level names Beginner, Little Experienced, Pro, Elite", JSON.stringify(lv) === JSON.stringify(["Beginner", "Little Experienced", "Pro", "Elite"]), lv.join("|"));
  const pl = t.qa("#ob-plan .choice").map((c) => c.textContent);
  check("A3.3", "two plans offered (3 days Mon/Wed/Fri, 6 days Mon to Sat)", pl.length === 2 && /Mon, Wed, Fri/.test(pl[0]) && /Mon to Sat/.test(pl[1]), pl.join("|"));
  check("A3.4", "default selection is the first level and first plan", t.q("#ob-level .choice.on").dataset.val === "easy" && t.q("#ob-plan .choice.on").dataset.val === "ppl_3day");
  check("A3.5", "each level shows the exercises per session", /push .* pull .* legs per session/.test(t.q("#ob-level").textContent), t.q("#ob-level .choice").textContent);
  check("A3.6", "A11Y: level/plan choices expose role/aria-pressed/aria-checked", !!t.q("#ob-level .choice[aria-pressed], #ob-level .choice[aria-checked], #ob-level [role=radiogroup]"), "no role=radio / aria-pressed; selected state is colour only");
  const bad = [["", "empty"], ["0", "zero"], ["121", "121"], ["-3", "negative"], ["abc", "text"], ["25.5", "decimal"], ["1e1", "exponent"], ["   ", "spaces"], ["200", "200"]];
  const posts = () => t.calls.filter((c) => /\/gym\/onboarding/.test(c.u) && c.o && c.o.method === "POST").length;
  let accepted = false;
  for (const [v, label] of bad) {
    t.$("onboard-err").classList.add("hidden");
    const n0 = posts();
    t.$("ob-age").value = v; t.submit("onboard-form"); await sleep(600);
    const shown = !t.$("onboard-err").classList.contains("hidden"); const msg = t.$("onboard-err").textContent;
    const sent = posts() - n0;
    check("B1." + label, `age "${v}" (${label}) rejected with a clear message and nothing sent`, shown && /age/i.test(msg) && sent === 0, `shown=${shown} msg="${msg}" requestsSent=${sent} inputValue="${t.$("ob-age").value}"`);
    if (sent === 1) { accepted = true; break; }
  }
  if (!accepted && !t.$("v-onboard").classList.contains("hidden")) {
    t.$("ob-age").value = "120"; t.click('#ob-level .choice[data-val="easy"]');
    const n0 = posts();
    t.submit("onboard-form"); t.submit("onboard-form"); await sleep(3000);
    check("B2.1", "double submit sends only one onboarding request", posts() - n0 === 1, "requests sent=" + (posts() - n0));
    check("B2.2", "double submit ends on the chat page", !t.$("v-main").classList.contains("hidden"), t.$("onboard-err").textContent);
  } else await sleep(2500);
  const prof = await t.api("GET", "/v1/gym/profile");
  check("B2.3", "age boundary accepted and stored", prof.data.onboarded === true, JSON.stringify(prof.data).slice(0, 200));
  // ---- empty states
  const th = t.$("thread").textContent;
  check("C1.1", "coach greeting: weekday, today's muscle day or rest day, streak", /Hey there!/.test(th) && /It's (Mon|Tue|Wed|Thu|Fri|Sat|Sun)/.test(th) && /(Push|Pull|Legs) day|rest day/.test(th) && /Streak: 0/.test(th), th);
  check("C1.2", "chips: streak, Today's plan, Take a break, Manage plans", /0 week/.test(t.$("chips").textContent) && /Today's plan/.test(t.$("chips").textContent) && /Take a break/.test(t.$("chips").textContent) && /Manage plans/.test(t.$("chips").textContent), t.$("chips").textContent);
  check("C1.3", "header: three pills, people icon, avatar with initial", t.qa(".pills button").map((b) => b.textContent).join("|") === "Dashboard|What to do today|Library" && !!t.q('[aria-label="Manage plans"]') && t.$("h-avatar").textContent === email[0].toUpperCase(), t.qa(".pills button").map((b) => b.textContent).join("|") + " avatar=" + t.$("h-avatar").textContent);
  t.click('.pills [data-name="dashboard"]'); await sleep(1500);
  let s = t.sheet();
  check("E0.1", "empty dashboard: streak 0, record empty message, water 0 and minus disabled", /Current streak/.test(s) && /Log a workout to set your first record/.test(s) && t.q('[data-act="water-add"][data-d="-1"]').disabled, s.slice(0, 200));
  check("E0.2", "empty dashboard heat map has >=140 cells and none coloured", t.qa("#dash .hm:not(.pad)").length >= 140 && t.qa("#dash .heat .hm.l1,#dash .heat .hm.l2,#dash .heat .hm.l3,#dash .heat .hm.l4").length === 0, t.qa("#dash .hm:not(.pad)").length);
  check("E0.3", "dashboard does not show the workout plan", !/Push day|Pull day|Legs day|Start workout/.test(s));
  t.click('[data-act="close-sheet"]');
  t.click("#h-avatar"); await sleep(300);
  t.click('[data-act="menu-analysis"]'); await sleep(2000);
  check("G0.1", "empty analysis explains what to do; exercises are Getting started", /Log a few workouts/.test(t.sheet()) && t.qa("#analysis .arow").length >= 1 && /New/.test(t.q("#analysis .arow .tr").textContent), t.sheet().slice(0, 200));
  t.click('[data-act="back"]'); await sleep(200);
  t.click('[data-act="menu-records"]'); await sleep(1200);
  check("G0.2", "empty records message", /Log a workout to set your first record/.test(t.sheet()), t.sheet());
  t.click('[data-act="back"]'); t.click('[data-act="menu-activity"]'); await sleep(1200);
  check("G0.3", "empty activity log message", /No workouts logged in this period yet/.test(t.sheet()), t.sheet().slice(0, 120));
  t.click('[data-act="back"]'); t.click('[data-act="menu-weekly"]'); await sleep(1200);
  check("G0.4", "empty weekly upgrades message", /No weekly upgrade yet/.test(t.sheet()), t.sheet().slice(0, 200));
  t.click('[data-act="close-sheet"]');
  t.click('[data-name="people"]'); await sleep(900);
  check("H0.1", "manage plans empty state: has invite button and says something when empty", /Manage plans/.test(t.sheet()) && !!t.q('[data-act="invite"]') && t.$("people").textContent.length > 0, "list text='" + t.$("people").textContent + "'");
  t.click('[data-act="close-sheet"]');
  // ---- reload keeps the session
  const stored = { at: t.w.localStorage.getItem("at"), rt: t.w.localStorage.getItem("rt"), dev: t.w.localStorage.getItem("dev"), em: email };
  const t2 = await boot({ tok: stored }); await sleep(2500);
  check("A4.1", "reload keeps the session and returns to the chat", !t2.$("v-main").classList.contains("hidden"), t2.errors.join("|"));
  const t3 = await boot({ tok: { at: "expired.bad.token", rt: stored.rt, dev: stored.dev, em: email } }); await sleep(2500);
  check("A4.2", "expired access token is refreshed silently and the page loads", !t3.$("v-main").classList.contains("hidden") && t3.w.localStorage.getItem("at") !== "expired.bad.token", "at changed=" + (t3.w.localStorage.getItem("at") !== "expired.bad.token"));
  const rtNew = t3.w.localStorage.getItem("rt");
  check("A4.3", "refresh token rotates on refresh", !!rtNew && rtNew !== stored.rt, "rt rotated=" + (rtNew !== stored.rt));
  const t4 = await boot({ tok: { at: "x.y.z", rt: stored.rt, dev: stored.dev, em: email } }); await sleep(2000);
  check("A4.4", "re-using a just-rotated refresh token inside the grace window still works (multi-tab design)", !t4.$("v-main").classList.contains("hidden"), "main visible=" + !t4.$("v-main").classList.contains("hidden"));
  check("Z.1", "no script errors", t.errors.length + t2.errors.length + t3.errors.length === 0, t.errors.concat(t2.errors, t3.errors).join("|"));
  finish();
})();
