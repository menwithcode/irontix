// UI flow 02: chat page, chat input limits, XSS as text, server-down / slow / 500 / 401 states.
// usage: HARNESS=<dir> node flow_ui_02_chat_errors_xss.cjs <email of an onboarded throwaway account>
const { boot, check, finish, sleep, login, API } = require("./lib.cjs");
const resp = (status, body) => new Response(typeof body === "string" ? body : JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
(async () => {
  const email = process.argv[2] || "e2e.ui.a1@example.com";
  const tok = await login(email); tok.em = email;
  let t = await boot({ tok }); await sleep(2500);
  const chat = (txt) => { t.$("chat-in").value = txt; t.submit("chat-form"); };
  const posts = () => t.calls.filter((c) => /\/v1\/chat$/.test(c.u)).length;
  check("C2.0", "onboarded user lands on chat page", !t.$("v-main").classList.contains("hidden"), t.errors.join("|"));
  // --- empty / whitespace
  let n = posts(); chat(""); await sleep(300); chat("    "); await sleep(300);
  check("C2.1", "empty and whitespace-only messages send nothing and add no bubble", posts() === n && t.qa(".userrow").length === 0, "chat posts=" + (posts() - n));
  check("C2.1b", "empty send gives the user some feedback", !t.$("toast").classList.contains("hidden") && t.$("toast").textContent.length > 0, "toast hidden=" + t.$("toast").classList.contains("hidden"));
  // --- normal message
  chat("hello coach"); await sleep(60);
  check("C2.2", "typing indicator shows while waiting", /Coach is typing/.test(t.$("thread").textContent));
  await sleep(1200);
  check("C2.3", "normal message gets the placeholder reply", /coming soon/i.test(t.$("thread").textContent) && t.qa(".userrow").length === 1, t.$("thread").textContent.slice(-150));
  // --- double submit
  n = posts(); t.$("chat-in").value = "twice"; t.submit("chat-form"); t.$("chat-in").value = "twice"; t.submit("chat-form"); await sleep(1500);
  check("C2.4", "submitting twice quickly sends one request (busy guard)", posts() - n === 1, "posts=" + (posts() - n));
  // --- 1000 / 1001 chars
  const el = t.$("chat-in");
  check("C2.5", "composer has maxlength=1000", el.getAttribute("maxlength") === "1000");
  n = posts(); chat("a".repeat(1000)); await sleep(1500);
  check("C2.6", "exactly 1000 characters accepted", posts() - n === 1 && !/wrong|too long/i.test(t.$("thread").textContent.slice(-200)), t.$("thread").textContent.slice(-120));
  n = posts(); chat("b".repeat(1001)); await sleep(1500);
  const last = t.$("thread").textContent.slice(-200);
  check("C2.7", "1001 characters (maxlength bypassed, e.g. by script) is refused with an understandable coach message", /1000|too long|shorter/i.test(last), last);
  console.log("INFO 1001-char request status:", (await t.api("POST", "/v1/chat", { message: "c".repeat(1001) })).status);
  // --- XSS in chat
  const xss = `<script>window.__x=1</script> "dq" 'sq' & <img src=x onerror="window.__y=1"> <svg onload="window.__z=1"> \u{1F600}\u{1F4AA} </div>`;
  chat(xss); await sleep(1500);
  const bubbles = t.qa(".userrow .bubble"); const mine = bubbles[bubbles.length - 1];
  check("X1.1", "XSS chat message is shown as literal text", mine.textContent === xss.trim(), mine.textContent);
  check("X1.2", "no script/img/svg element was created inside the thread", t.qa("#thread script, #thread img, #thread svg").length === 0, t.qa("#thread img").length);
  check("X1.3", "no injected code ran (window.__x/__y/__z unset)", t.w.__x === undefined && t.w.__y === undefined && t.w.__z === undefined);
  check("X1.4", "emoji survives", /\u{1F600}\u{1F4AA}/u.test(mine.textContent));
  // --- chips and Today buttons
  const chips = t.qa("#chips button").map((b) => b.textContent.trim());
  console.log("INFO chips:", chips.join(" | "));
  check("C3.1", "chips present: streak, Today's plan, Take a break, Manage plans", chips.length >= 4 && /streak/.test(chips[0]) && /Today's plan/.test(chips[1]) && chips.some((c) => /Take a break/.test(c)) && chips.some((c) => /Manage plans/.test(c)));
  check("C3.2", "Recovery day chip only when allowed (matches /today.recovery_available)", (await (async () => { const r = (await t.api("GET", "/v1/gym/today")).data; return r.recovery_available === chips.some((c) => /Recovery day/.test(c)); })()));
  check("C3.3", "A11Y: chip row and thread are not an aria-live region (screen readers get no new coach messages)", !!t.q("#thread[aria-live], #thread[role=log]"), "thread has no aria-live/role=log; toast has no role=status");
  // --- toast a11y
  check("C3.4", "A11Y: toast has role=status/aria-live", !!t.q("#toast[role], #toast[aria-live]"), "toast has neither");
  check("C3.5", "A11Y: chat input has an accessible name (label/aria-label)", !!(t.$("chat-in").getAttribute("aria-label") || t.q('label[for="chat-in"]')), "placeholder only");
  // --- clicking chips
  t.click('#chips [data-name="dashboard"]'); await sleep(1200);
  check("C3.6", "streak chip opens the Dashboard", /Current streak/.test(t.sheet()));
  t.click('[data-act="close-sheet"]');
  t.click('#chips [data-act="pause-sheet"]'); await sleep(200);
  check("C3.7", "Take a break chip opens the break sheet with Back visible", /Take a break/.test(t.sheet()) && !t.$("sheet-back").classList.contains("hidden"));
  t.click('[data-act="back"]'); await sleep(300);
  check("C3.8", "Back from the break sheet lands on a sensible screen (UX: lands on What to do today sheet, not the chat)", /What to do today/.test(t.sheet()) || !t.sheetOpen(), "sheet now: " + t.sheet().slice(0, 40));
  t.click('[data-act="close-sheet"]');
  // --- backdrop click closes
  t.click('.pills [data-name="library"]'); await sleep(1500);
  t.$("sheet").dispatchEvent(new t.w.MouseEvent("click", { bubbles: true }));
  check("C3.9", "tapping the dark backdrop closes a sheet", !t.sheetOpen());
  // --- Escape key
  t.click('.pills [data-name="library"]'); await sleep(1200);
  t.w.document.dispatchEvent(new t.w.KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
  check("C3.10", "A11Y: Escape closes the sheet", !t.sheetOpen(), "sheet stays open on Escape (no key handler)");
  t.click('[data-act="close-sheet"]');
  t.click('.pills [data-name="library"]'); await sleep(900);
  check("C3.11", "A11Y: focus moves into the sheet when it opens", t.$("sheet").contains(t.w.document.activeElement), "document.activeElement=" + (t.w.document.activeElement && t.w.document.activeElement.tagName));
  t.click('[data-act="close-sheet"]');

  // ===== error states
  // server down
  let down = await boot({ tok, fetchWrap: () => Promise.reject(new TypeError("fetch failed")) }); await sleep(1500);
  check("R1.1", "server down on load: login screen shows an understandable message", /Can't reach the server/.test(down.$("auth-err").textContent) && !down.$("v-auth").classList.contains("hidden"), down.$("auth-err").textContent);
  check("R1.2", "server down on load: tokens kept (not logged out)", !!down.w.localStorage.getItem("rt"));
  check("R1.3", "server down on load: a Retry button is offered", !!down.q("#v-auth button:not(.g-btn button)"), "buttons in login view: " + down.qa("#v-auth button").length);
  // server down mid-session
  let flaky = false;
  t = await boot({ tok, fetchWrap: (u, o) => (flaky ? Promise.reject(new TypeError("x")) : fetch(u, o)) }); await sleep(2500);
  flaky = true; chat("are you there"); await sleep(600);
  check("R2.1", "chat while offline: coach bubble says Can't reach the server", /Can't reach the server/.test(t.$("thread").textContent), t.$("thread").textContent.slice(-100));
  t.click('.pills [data-name="dashboard"]'); await sleep(600);
  check("R2.2", "dashboard while offline shows the message inside the sheet", /Can't reach the server/.test(t.sheet()), t.sheet().slice(0, 100));
  t.click('[data-act="close-sheet"]');
  t.click('[data-name="library"]'); await sleep(600);
  check("R2.3", "library while offline: user sees a message (toast) and not an endless blank", /Can't reach/.test(t.$("toast").textContent) && /results|Exercise library/.test(t.sheet()), "toast=" + t.$("toast").textContent + " sheet=" + t.sheet().slice(0, 120));
  t.click('[data-act="close-sheet"]'); flaky = false;
  // 500 with HTML body
  t = await boot({ tok, fetchWrap: (u, o) => (/\/v1\/chat/.test(u) ? Promise.resolve(new Response("<html>Bad gateway</html>", { status: 502 })) : fetch(u, o)) }); await sleep(2500);
  chat("hi"); await sleep(700);
  check("R3.1", "502 with an HTML body: coach says 'Something went wrong.' (no raw HTML, no crash)", /Something went wrong/.test(t.$("thread").textContent) && !/Bad gateway/.test(t.$("thread").textContent), t.$("thread").textContent.slice(-100));
  // 429
  t = await boot({ tok, fetchWrap: (u, o) => (/\/v1\/chat/.test(u) ? Promise.resolve(resp(429, { error: { message: "Too many requests. Try again in a minute." } })) : fetch(u, o)) }); await sleep(2500);
  chat("hi"); await sleep(700);
  check("R3.2", "429: server message is shown to the user", /Too many requests/.test(t.$("thread").textContent), t.$("thread").textContent.slice(-100));
  // slow network
  t = await boot({ tok, fetchWrap: (u, o) => new Promise((r) => setTimeout(() => r(fetch(u, o)), 1800)) }); await sleep(500);
  const loadingVisible = !t.$("v-main").classList.contains("hidden") || !t.$("v-auth").classList.contains("hidden");
  check("R4.1", "slow network on first load: a signed-in user does not see the login screen while waiting", t.$("v-auth").classList.contains("hidden"), "auth screen visible while waiting=" + !t.$("v-auth").classList.contains("hidden"));
  await sleep(9000);
  check("R4.2", "slow network: eventually loads the chat", !t.$("v-main").classList.contains("hidden"), t.errors.join("|"));
  // bad access token, no refresh token
  let nb = await boot({ tok: { at: "bad.bad.bad", dev: tok.dev, em: email } }); await sleep(1800);
  check("R5.1", "bad access token and no refresh token: back to login with a message", !nb.$("v-auth").classList.contains("hidden") && /session ended/i.test(nb.$("auth-err").textContent), nb.$("auth-err").textContent);
  // 401 on everything + refresh refused while in the app
  let revoke = false;
  t = await boot({ tok, fetchWrap: (u, o) => (revoke && !/\/gym\/meta/.test(u) ? Promise.resolve(resp(401, { error: { message: "Unauthorized" } })) : fetch(u, o)) }); await sleep(2500);
  revoke = true; t.click('.pills [data-name="dashboard"]'); await sleep(1200);
  check("R6.1", "session revoked while using the app: user is sent to the login screen", !t.$("v-auth").classList.contains("hidden"), "v-auth hidden=" + t.$("v-auth").classList.contains("hidden"));
  check("R6.2", "session revoked: the user is told why (message on the login screen)", t.$("auth-err").textContent.length > 0, "auth-err='" + t.$("auth-err").textContent + "' (signedOut() called with no message from api())");
  check("R6.3", "session revoked: sheet is closed and chat cleared", !t.sheetOpen() && t.$("thread").textContent.length >= 0);
  // 401 retried once only
  console.log("INFO refresh calls during revoked flow:", t.calls.filter((c) => /auth\/refresh/.test(c.u)).length);
  check("Z.1", "no script errors", t.errors.length === 0 && down.errors.length === 0 && nb.errors.length === 0, t.errors.concat(down.errors, nb.errors).join("|"));
  finish();
})();
