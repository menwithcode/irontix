// UI flow: the feature tour has no Skip, every page has Next (the last says "Start my workout"), and it shows ONCE per person:
// not again after a refresh, and not on another phone / browser / chat-app browser (the server remembers it).
// usage: HARNESS=<dir> node flow_tour_once.cjs   (test backend on 5070)
const { boot, check, finish, sleep, login, API } = require("./lib.cjs");

const call = async (method, p, body, t, dev) => {
  const r = await fetch(API + p, { method, headers: { "Content-Type": "application/json", "X-Device-Id": dev || t.dev, ...(t && t.at ? { Authorization: "Bearer " + t.at } : {}) }, body: body === undefined ? undefined : JSON.stringify(body) });
  return { status: r.status, data: await r.json().catch(() => ({})) };
};
const tourOpen = (b) => !b.$("tour-modal").classList.contains("hidden");
const pending = (w) => w.localStorage.setItem("tour_pending", "1");

(async () => {
  const email = "e2e.tour.once." + Date.now() + "@example.com";
  const u = await login(email);
  await call("POST", "/v1/gym/onboarding", { age: 30, level: "easy", plan_code: "ppl_3day" }, u);

  // ---- right after sign-up: the tour opens, with no way to skip it
  const a = await boot({ tok: u, pre: pending }); await sleep(3000);
  check("O1", "the tour opens for a person who has not seen it", tourOpen(a));
  check("O2", "there is no Skip button anywhere in the tour", !a.q(".tour-skip") && !a.q('[data-act="tour-close"]') && !/skip/i.test(a.$("tour-modal").textContent), a.$("tour-modal").textContent.replace(/\s+/g, " ").slice(0, 80));
  a.click(".tour-backdrop"); await sleep(200);
  check("O3", "tapping outside the tour does not close it", tourOpen(a));
  // every page has Next, the last one says "Start my workout"
  const labels = []; let steps = 0;
  for (let i = 0; i < 8 && tourOpen(a); i++) {
    const n = a.$("tour-next"); labels.push(n.textContent.replace(/\s+/g, " ").trim()); steps++;
    a.click("#tour-next"); await sleep(150);
  }
  check("O4", "five pages, each with a Next button, the last one 'Start my workout'", steps === 5 && labels.slice(0, 4).every((l) => /^Next/.test(l)) && labels[4] === "Start my workout", JSON.stringify(labels));
  check("O5", "the last button closes the tour and the chat points to Today's plan", !tourOpen(a) && /Today's plan/.test(a.$("thread").textContent));

  // ---- the server remembers it: another browser / phone / refresh never shows it again
  const prof = (await call("GET", "/v1/gym/profile", undefined, u)).data;
  check("O6", "the server says this person has seen the tour", prof.tour_seen === true, JSON.stringify(prof.tour_seen));
  const other = await boot({ tok: u, pre: pending }); await sleep(3000);      // a new browser: it does not remember, but the server does
  check("O7", "in a new browser (even right after opening a link) the tour does not show again", !tourOpen(other) && !other.$("v-main").classList.contains("hidden"));

  // ---- refresh half way through: it does not come back
  const u2 = await login("e2e.tour.half." + Date.now() + "@example.com");
  await call("POST", "/v1/gym/onboarding", { age: 30, level: "easy", plan_code: "ppl_3day" }, u2);
  const h1 = await boot({ tok: u2, pre: pending }); await sleep(3000);
  check("H1", "the tour opens for a second new person", tourOpen(h1));
  h1.click("#tour-next"); await sleep(150);                                      // on page 2 ... and the page is refreshed
  const h2 = await boot({ tok: u2, pre: pending }); await sleep(3000);
  check("H2", "after a refresh half way, the tour does not open again", !tourOpen(h2));

  // ---- an invite link: the first open shows the tour, opening the same link again somewhere else does not
  const mgr = await login("e2e.tour.mgr." + Date.now() + "@example.com");
  await call("POST", "/v1/gym/onboarding", { age: 30, level: "easy", plan_code: "ppl_3day" }, mgr);
  const rel = (await call("POST", "/v1/relationships", { relation_type: "coach", name: "Ravi", age: 20, level: "easy", plan_code: "ppl_3day" }, mgr)).data;
  const link = `http://localhost:5174/?invite=${rel.invite_token}`;
  const i1 = await boot({ url: link, dev: "tour-ravi-1" }); await sleep(3500);
  check("I1", "opening an invite link for the first time shows the tour", tourOpen(i1));
  const i2 = await boot({ url: link, dev: "tour-ravi-2" }); await sleep(3500);   // the same link in another browser
  check("I2", "the same link in another browser or phone does not show the tour again", !tourOpen(i2) && !i2.$("v-main").classList.contains("hidden"));
  const i3 = await boot({ url: link, dev: "tour-ravi-3" }); await sleep(3500);
  check("I3", "and not the third time either", !tourOpen(i3));

  // ---- the Settings > Feature tour row still lets a person look at it again, with the same rules
  a.click("#h-avatar"); await sleep(400); a.click('[data-act="menu-tour"]'); await sleep(400);
  check("R1", "Settings > Feature tour still opens it on purpose", tourOpen(a) && !a.q(".tour-skip"));
  finish();
})().catch((e) => { console.log("CRASH", e); process.exit(1); });
