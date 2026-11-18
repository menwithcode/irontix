// UI flow: Pause service / Start service / Delete service, the all-or-nothing invite form, an invite link that never replaces a
// signed-in manager, "No one yet", Library "No matches", the end-of-tour message, and "End break and start workout".
// usage: HARNESS=<dir> node flow_service_pause.cjs   (test backend on 5070)
const { boot, check, finish, sleep, login, API } = require("./lib.cjs");

const call = async (method, p, body, t, dev) => {
  const r = await fetch(API + p, { method, headers: { "Content-Type": "application/json", "X-Device-Id": dev || t.dev, ...(t && t.at ? { Authorization: "Bearer " + t.at } : {}) }, body: body === undefined ? undefined : JSON.stringify(body) });
  return { status: r.status, data: await r.json().catch(() => ({})) };
};
const posts = (t, re) => t.calls.filter((c) => re.test(c.u) && c.o && c.o.method === "POST").length;
const puts = (t, re) => t.calls.filter((c) => re.test(c.u) && c.o && c.o.method === "PUT").length;

(async () => {
  const mgr = await login("e2e.sp.manager@example.com");
  await call("POST", "/v1/gym/onboarding", { age: 30, level: "easy", plan_code: "ppl_3day" }, mgr);
  const m = await boot({ tok: mgr }); await sleep(2500);

  // ---- Manage plans: empty list text; the form is checked before anything is created
  m.click('#chips [data-act="panel"][data-name="people"]'); await sleep(900);
  check("P1", "an empty Manage plans list says 'No one yet. Tap Invite someone.'", /No one yet\. Tap Invite someone\./.test(m.$("people").textContent), m.$("people").textContent);
  m.click('[data-act="invite"]'); await sleep(300);
  m.inp("#iv-name", "Ravi"); m.inp("#iv-age", "0");
  m.click('[data-act="create-invite"]'); await sleep(600);
  check("P2", "a wrong age sends nothing and says why", posts(m, /\/v1\/relationships$/) === 0 && /valid age/i.test(m.$("toast").textContent), m.$("toast").textContent);
  m.inp("#iv-age", "25.5"); m.click('[data-act="create-invite"]'); await sleep(400);
  check("P3", "a decimal age is refused too, nothing sent", posts(m, /\/v1\/relationships$/) === 0);
  m.inp("#iv-name", "   "); m.inp("#iv-age", "27"); m.click('[data-act="create-invite"]'); await sleep(400);
  check("P4", "an empty name sends nothing", posts(m, /\/v1\/relationships$/) === 0 && /name/i.test(m.$("toast").textContent), m.$("toast").textContent);
  m.inp("#iv-name", "Ravi"); m.click('[data-act="create-invite"]'); await sleep(1500);
  check("P5", "a good form makes ONE request that creates the person with the plan choices", posts(m, /\/v1\/relationships$/) === 1 && puts(m, /pending-profile/) === 0 && !!m.$("iv-link"));
  const token = new URL(m.$("iv-link").value).searchParams.get("invite");
  const list0 = (await call("GET", "/v1/relationships", undefined, mgr)).data.relationships;
  check("P6", "exactly one person exists, with the age saved", list0.length === 1 && list0[0].pending_age === 27, JSON.stringify(list0.map((x) => x.pending_age)));

  // ---- the person opens the link (on their own phone)
  const ravi = (await call("POST", "/v1/relationships/open", { invite_token: token }, null, "sp-ravi")).data;
  const raviTok = { at: ravi.access_token, rt: ravi.refresh_token, dev: "sp-ravi", em: "ravi@example.com" };
  m.click('[data-act="close-sheet"]'); await sleep(300);
  m.click('#chips [data-act="panel"][data-name="people"]'); await sleep(900);
  const label = (act) => { const b = m.q(`[data-act="${act}"]`); return b ? b.textContent.trim() : null; };
  check("S1", "an active person has Pause service and Delete service", label("pause-service") === "Pause service" && label("revoke") === "Delete service", label("pause-service") + " / " + label("revoke"));

  // ---- Pause service
  m.click('[data-act="pause-service"]'); await sleep(300);
  check("S2", "Pause service asks first", /Pause service\?/.test(m.$("dialog-body").textContent));
  m.click('[data-act="dlg-ok"]'); await sleep(1500);
  check("S3", "the button turns into Start service and the status says paused", label("start-service") === "Start service" && !label("pause-service") && /paused/.test(m.$("people").textContent), m.$("people").textContent.slice(0, 120));

  // ---- the paused person: a pause screen, nobody is signed out, the link says the same
  const r = await boot({ tok: raviTok }); await sleep(3000);
  check("S4", "the person sees 'Access paused. Ask your link manager.'", !r.$("paused").classList.contains("hidden") && /Access paused\. Ask your link manager\./.test(r.$("paused-body").textContent), r.$("paused-body").textContent);
  check("S5", "they are not signed out (tokens kept)", !!r.w.localStorage.getItem("rt") && !!r.w.localStorage.getItem("at"));
  const link = await call("POST", "/v1/relationships/open", { invite_token: token }, null, "elsewhere");
  check("S6", "the link says the same while paused", link.status === 403 && link.data.error.code === "service_paused" && link.data.error.message === "Access paused. Ask your link manager.");
  r.click('[data-act="paused-check"]'); await sleep(1200);
  check("S7", "Check again while still paused keeps the pause screen", !r.$("paused").classList.contains("hidden"), r.$("toast").textContent);

  // ---- Start service: same session works again
  m.click('[data-act="start-service"]'); await sleep(1500);
  check("S8", "the manager sees Pause service again", label("pause-service") === "Pause service" && !label("start-service"));
  r.click('[data-act="paused-check"]'); await sleep(1800);
  check("S9", "Check again lets the person back in with the same session", r.$("paused").classList.contains("hidden"));

  // ---- Delete service
  m.click('[data-act="revoke"]'); await sleep(300);
  check("S10", "Delete service asks first and says it cannot be turned back on", /Delete service\?/.test(m.$("dialog-body").textContent) && /cannot be turned back on/.test(m.$("dialog-body").textContent));
  m.click('[data-act="dlg-ok"]'); await sleep(1500);
  const gone = await call("POST", "/v1/relationships/open", { invite_token: token }, null, "elsewhere2");
  check("S11", "the link no longer works and the row offers Remove", gone.status === 403 && label("revoke") === "Remove" && !label("pause-service"), label("revoke"));

  // ---- an invite link never replaces a signed-in manager
  const inv = (await call("POST", "/v1/relationships", { relation_type: "friend", name: "Asha", age: 30, level: "easy", plan_code: "ppl_3day" }, mgr)).data;
  const own = await boot({ tok: mgr, url: `http://localhost:5174/?invite=${inv.invite_token}` }); await sleep(3500);
  check("L1", "the manager's own browser does not open the link", posts(own, /relationships\/open$/) === 0 && !own.$("v-main").classList.contains("hidden"));
  check("L2", "the manager is told why and stays signed in", /signed in with your own account/.test(own.$("thread").textContent) && !!own.w.localStorage.getItem("rt"), own.$("thread").textContent.slice(-120));
  const fresh = await boot({ url: `http://localhost:5174/?invite=${inv.invite_token}` }); await sleep(4000);
  check("L3", "a browser with nobody signed in still opens the link normally", posts(fresh, /relationships\/open$/) === 1 && !fresh.$("v-main").classList.contains("hidden"));

  // ---- Library with nothing found
  m.click("#h-avatar"); await sleep(100); m.click('[data-act="close-sheet"]'); await sleep(200);
  m.click('.pills [data-name="library"]'); await sleep(2000);
  m.inp("#lib-q", "zzzzqqq"); await sleep(1500);
  check("B1", "a Library search with no match says 'No matches'", /No matches/.test(m.$("lib-list").textContent), m.$("lib-list").textContent.slice(0, 120));
  m.click('[data-act="close-sheet"]'); await sleep(200);

  // ---- the last tour button
  const tourUser = await login("e2e.sp.tour@example.com");
  await call("POST", "/v1/gym/onboarding", { age: 30, level: "easy", plan_code: "ppl_3day" }, tourUser);
  const tt = await boot({ tok: tourUser, pre: (w) => w.localStorage.setItem("tour_pending", "1") }); await sleep(3000);
  check("T0", "the tour opens after sign-up", !tt.$("tour-modal").classList.contains("hidden"));
  for (let i = 0; i < 8 && !tt.$("tour-modal").classList.contains("hidden"); i++) { tt.click("#tour-next"); await sleep(150); }
  check("T1", "finishing the tour closes it", tt.$("tour-modal").classList.contains("hidden"));
  check("T2", "the chat says the tour is finished and points to Today's plan", /Tour finished/.test(tt.$("thread").textContent) && /Today's plan/.test(tt.$("thread").textContent), tt.$("thread").textContent.slice(-140));
  check("T3", "Today's plan still opens normally afterwards", (() => { tt.click('.pills [data-act="today"]'); return true; })());
  await sleep(600);
  check("T4", "the What to do today sheet shows", !tt.$("sheet").classList.contains("hidden") && /What to do today/.test(tt.sheet()));

  // ---- a break: End break and start workout
  const b = await login("e2e.sp.break@example.com");
  await call("POST", "/v1/gym/onboarding", { age: 30, level: "easy", plan_code: "ppl_6day" }, b);
  await call("POST", "/v1/gym/pause", { reason: "busy" }, b);
  const bt = await boot({ tok: b }); await sleep(3000);
  bt.click('.pills [data-act="today"]'); await sleep(600);
  check("K1", "the paused screen offers 'End break and start workout'", !!bt.q('[data-act="break-train"]') && /End break and start workout/.test(bt.sheet()));
  bt.click('[data-act="break-train"]'); await sleep(300);
  check("K2", "it asks before ending the break", /End your break\?/.test(bt.$("dialog-body").textContent));
  bt.click('[data-act="dlg-ok"]'); await sleep(2200);
  const today = (await call("GET", "/v1/gym/today", undefined, b)).data;
  check("K3", "the break is over", today.status !== "paused", today.status);
  check("K4", "the workout opens (or Today's sheet on a rest day)", bt.playerOpen() || bt.sheetOpen(), "player=" + bt.playerOpen() + " sheet=" + bt.sheetOpen());

  check("X1", "no script errors", [m, r, own, fresh, tt, bt].every((x) => x.errors.length === 0), [m, r, own, fresh, tt, bt].flatMap((x) => x.errors).join(" | "));
  finish();
})().catch((e) => { console.log("CRASH", e.message); process.exit(1); });
