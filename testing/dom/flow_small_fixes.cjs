// UI flow for the small screen fixes: age box, session ended message, sign out everywhere, swap of a fixed exercise,
// GPS draft discard, Back from a chat chip, and a clear message for a damaged request.
// usage: HARNESS=<dir with jsdom and a dist/ built against the test backend on 5070> node flow_small_fixes.cjs
const { boot, check, finish, sleep, login } = require("./lib.cjs");

const toTok = (x) => ({ at: x.at, rt: x.rt, dev: x.dev, em: x.em });

(async () => {
  // ---- age box: only whole numbers
  const ageEmail = "e2e.sf.age." + Date.now() + "@example.com";
  const fresh = toTok(await login(ageEmail));
  const a = await boot({ tok: fresh });
  await sleep(2500);
  const submit = async (v) => { a.$("ob-age").value = v; const before = a.calls.filter((c) => /onboarding$/.test(c.u)).length; a.submit("onboard-form"); await sleep(400);
    return { err: a.$("onboard-err").textContent, sent: a.calls.filter((c) => /onboarding$/.test(c.u)).length > before }; };
  let bad = true;
  for (const v of ["25.5", "1e1", "-5", "0", "121", "abc", "", "30.9"]) { const r = await submit(v); if (r.sent || !/valid age/.test(r.err)) { bad = false; console.log("  not refused:", v, JSON.stringify(r)); } }
  check("A1", "25.5, 1e1, -5, 0, 121, abc, empty and 30.9 are refused with a message and nothing is sent", bad);
  const ok = await submit("25");
  check("A2", "25 is accepted and the plan is built", ok.sent);
  await sleep(2500);

  // ---- settings: sign out on all devices asks first; the screen goes to sign-in with a message afterwards
  const t = await boot({ tok: fresh });
  await sleep(3000);
  t.click("#h-avatar"); await sleep(400);
  const row = t.q('[data-act="logout-all-ask"]');
  check("S1", "Settings has 'Sign out on all devices'", !!row);
  row.click(); await sleep(300);
  check("S2", "it asks for confirmation first", /Sign out on all devices\?/.test(t.sheet()) && !!t.q('[data-act="logout-all"]'));
  t.click('[data-act="close-sheet"]'); await sleep(200);
  check("S3", "Cancel changes nothing (still signed in)", !t.$("v-main").classList.contains("hidden"));
  t.click("#h-avatar"); await sleep(300); t.click('[data-act="logout-all-ask"]'); await sleep(200);
  const yes = t.q('[data-act="logout-all"]'); yes.click(); yes.click();
  await sleep(1500);
  check("S4", "after signing out everywhere the sign-in screen shows with a message", !t.$("v-auth").classList.contains("hidden") && /signed out on all devices/i.test(t.$("auth-err").textContent), t.$("auth-err").textContent);
  check("S5", "two quick taps sent one request", t.calls.filter((c) => /logout-all$/.test(c.u)).length === 1);
  const dead = await t.api("GET", "/v1/gym/profile");
  check("S6", "the old session is refused by the server", dead.status === 401 || dead.status === 403, String(dead.status));

  // ---- a session that ends while the app is in use: the sign-in screen explains why
  const dead2 = await boot({ tok: { at: "expired-garbage", rt: "garbage-refresh", dev: "dev-sf", em: "x@example.com" } });
  await sleep(3000);
  check("E1", "a refused refresh shows 'Your session ended' on the sign-in screen",
    !dead2.$("v-auth").classList.contains("hidden") && /session ended/i.test(dead2.$("auth-err").textContent), dead2.$("auth-err").textContent);

  // ---- the tour: shown right after sign-up, not on every sign-in
  await sleep(500);
  const tourFirst = !a.$("tour-modal").classList.contains("hidden");
  check("T1", "the feature tour shows right after sign-up", tourFirst);
  await sleep(1500);
  const again2 = toTok(await login(ageEmail));                                       // a new sign-in for the same account
  const again = await boot({ tok: again2 });
  await sleep(3000);
  check("T2", "signing in again later does not show the tour", again.$("tour-modal").classList.contains("hidden") && !again.$("v-main").classList.contains("hidden"));

  // ---- water: two screens add up, and the second screen is told
  const w1 = await boot({ tok: again2 }); const w2 = await boot({ tok: toTok(await login(ageEmail)) });
  await sleep(3000);
  const plus = (x) => x.q('[data-act="water-add"][data-d="1"]');
  plus(w1).click(); await sleep(700); plus(w1).click(); await sleep(900);        // screen one: 2 glasses
  plus(w2).click(); await sleep(1200);                                            // screen two still showed 0
  const total = (await w1.api("GET", "/v1/gym/water")).data.glasses;
  check("W1", "the second screen's tap added to the first one's (3 glasses, not 1)", total === 3, String(total));
  check("W2", "the second screen is told about the glasses logged elsewhere", /already logged 2 glass/.test(w2.$("toast").textContent), w2.$("toast").textContent);

  // ---- coming back to the tab must never open a panel (such as "What to do today") by itself
  w1.click('.pills [data-act="today"]'); await sleep(500);
  if (w1.q('[data-act="train-anyway"]')) { w1.click('[data-act="train-anyway"]'); await sleep(300); }
  w1.click('[data-act="close-sheet"]'); await sleep(300);                         // she opened it and closed it
  const realNow = w1.w.Date.now; w1.w.Date.now = () => realNow() + 60000;          // a minute later, the tab becomes visible again
  Object.defineProperty(w1.w.document, "visibilityState", { value: "visible", configurable: true });
  w1.w.document.dispatchEvent(new w1.w.Event("visibilitychange")); await sleep(1500);
  check("V1", "returning to the tab does not open 'What to do today' by itself", w1.$("sheet").classList.contains("hidden"));

  // ---- "Sign out everywhere" from one device signs the other device out at its next action (not a stream of error toasts)
  await w1.api("POST", "/v1/auth/logout-all", {});                                  // screen one signs out everywhere; screen two still holds a valid-looking token
  plus(w2).click(); await sleep(1500);
  check("R1", "the other device is signed out with the session-ended message", !w2.$("v-auth").classList.contains("hidden") && /session ended/i.test(w2.$("auth-err").textContent), w2.$("auth-err").textContent);
  check("R2", "it did not just show a 'session was ended' error toast", !/session was ended/i.test(w2.$("toast").textContent), w2.$("toast").textContent);

  // ---- closing an edited workout uses the app's own dialog, not the browser box
  check("D1", "the app has its own confirmation dialog (no browser box)", !!a.$("dialog") && a.$("dialog").classList.contains("hidden"));

  check("X1", "no script errors", [a, t, again, w1, w2].every((x) => x.errors.length === 0), [a, t, again, w1, w2].flatMap((x) => x.errors).join(" | "));
  finish();
})().catch((e) => { console.log("CRASH", e.message); process.exit(1); });
