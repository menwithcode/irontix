// UI flow: a second tap on "Build my plan" or "Pause my plan" is ignored until the first request has finished.
// usage: HARNESS=<dir with jsdom and a dist/ built against the test backend on 5070> node flow_double_tap.cjs
const { boot, check, finish, sleep, login } = require("./lib.cjs");

const toTok = (x) => ({ at: x.at, rt: x.rt, dev: x.dev, em: x.em });      // login() from lib.cjs already returns these keys
// every POST to these routes takes 700 ms, so the second tap really lands while the first request is still running
const slow = (u, o) => (/\/v1\/gym\/(pause|onboarding)$/.test(String(u)) && o && o.method === "POST"
  ? sleep(700).then(() => fetch(u, o)) : fetch(u, o));
const posts = (t, re) => t.calls.filter((c) => re.test(c.u) && c.o && c.o.method === "POST").length;

(async () => {
  // ---- onboarding: double submit
  const a = toTok(await login("e2e.dt.onboard@example.com"));
  const t = await boot({ tok: a, fetchWrap: slow });
  await sleep(2500);
  t.$("ob-age").value = "27";
  t.submit("onboard-form"); t.submit("onboard-form"); t.submit("onboard-form");        // three quick taps
  await sleep(300);
  check("D1", "the build-my-plan button is disabled while the first request runs", t.q('#onboard-form button[type="submit"]').disabled === true);
  await sleep(3500);
  check("D2", "three quick taps send ONE onboarding request", posts(t, /\/v1\/gym\/onboarding$/) === 1, posts(t, /\/v1\/gym\/onboarding$/));
  const prof = await t.api("GET", "/v1/gym/profile");
  check("D3", "the person is onboarded exactly once and sees the app", prof.data.onboarded === true && !!t.q("#chips, .pills"));

  // ---- pause: double tap on the sheet's button (an already-onboarded person, as in flow_break)
  const b = toTok(await login("e2e.dt.pause@example.com"));
  const plain = await boot({ tok: b });
  await sleep(2500);
  await plain.api("POST", "/v1/gym/onboarding", { age: 30, level: "easy", plan_code: "ppl_3day" });
  plain.w.close();
  const t2 = await boot({ tok: b, fetchWrap: slow });
  await sleep(2500);
  t2.click('#chips [data-act="pause-sheet"]'); await sleep(900);
  t2.q('#pz-reason .choice[data-val="travelling"]').click();
  const go = t2.q('[data-act="do-pause"]');
  go.click(); go.click(); go.click();                                                    // three quick taps
  await sleep(300);
  check("D4", "the pause button is disabled while the first request runs", go.disabled === true);
  await sleep(3500);
  check("D5", "three quick taps send ONE pause request", posts(t2, /\/v1\/gym\/pause$/) === 1, posts(t2, /\/v1\/gym\/pause$/));
  const today = await t2.api("GET", "/v1/gym/today");
  check("D6", "the plan is paused once and a single Resume ends it", !!(today.data.pause || today.data.status === "paused"), JSON.stringify(Object.keys(today.data)));
  const resume = await t2.api("POST", "/v1/gym/resume");
  const after = await t2.api("GET", "/v1/gym/today");
  check("D7", "after one resume the plan is no longer paused", resume.status === 200 && !(after.data.pause), JSON.stringify(after.data.pause));
  check("D8", "no script errors", t.errors.length === 0 && t2.errors.length === 0, [...t.errors, ...t2.errors].join(" | "));
  finish();
})().catch((e) => { console.log("CRASH", e.message); process.exit(1); });
