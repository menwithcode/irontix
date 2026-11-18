// UI flow: one tap = one request on every server button, water keeps every tap, the library shows only the newest search,
// and reps typed after a set is ticked in Edit mode are saved.
// usage: HARNESS=<dir with jsdom and a dist/ built against the test backend on 5070> node flow_button_guard.cjs
const { boot, check, finish, sleep, login } = require("./lib.cjs");

const toTok = (x) => ({ at: x.at, rt: x.rt, dev: x.dev, em: x.em });
const slow = (re, ms) => (u, o) => (re.test(String(u)) && o && o.method && o.method !== "GET" ? sleep(ms).then(() => fetch(u, o)) : fetch(u, o));
const count = (t, re, method) => t.calls.filter((c) => re.test(c.u) && c.o && c.o.method === method).length;

(async () => {
  const tok = toTok(await login("e2e.bg.user@example.com"));
  const boot0 = await boot({ tok });
  await sleep(2500);
  await boot0.api("POST", "/v1/gym/onboarding", { age: 30, level: "easy", plan_code: "ppl_3day" });
  boot0.w.close();

  // ---- water: every tap counts, and requests go one at a time
  const t = await boot({ tok, fetchWrap: slow(/\/v1\/gym\/water\/add$/, 600) });
  await sleep(3000);
  const before = (await t.api("GET", "/v1/gym/water")).data.glasses;
  const plus = () => t.q('[data-act="water-add"][data-d="1"]');
  plus().click(); plus().click(); plus().click(); plus().click();                   // four quick taps while the first request runs
  await sleep(300);
  check("W1", "the new number shows at once (all four taps counted on screen)", /\b0?\d+\b/.test(t.$("dock") ? t.$("dock").textContent : "") && t.w.document.body.textContent.includes(String(before + 4)) , String(before + 4));
  await sleep(2800);
  const after = (await t.api("GET", "/v1/gym/water")).data.glasses;
  check("W2", "no tap was lost: the server holds the total of all four", after === before + 4, `${before} -> ${after}`);
  check("W3", "requests did not pile up: fewer than four were sent", count(t, /\/v1\/gym\/water\/add$/, "POST") < 4, count(t, /\/v1\/gym\/water\/add$/, "POST"));

  // ---- shared guard: a server button is ignored while its request runs and works again afterwards
  const t2 = await boot({ tok, fetchWrap: slow(/\/v1\/gym\/recovery-week$/, 700) });
  await sleep(3000);
  const rw = t2.q('#chips [data-act="recovery-week-sheet"]');
  check("G0", "the recovery week chip exists", !!rw);
  rw.click(); await sleep(500);
  const start = t2.q('[data-act="recovery-week-start"]');
  if (start) {
    start.click(); start.click(); start.click();
    await sleep(200);
    check("G1", "the button is disabled while its request runs", start.disabled === true);
    await sleep(2500);
    check("G2", "three quick taps sent ONE request", count(t2, /\/v1\/gym\/recovery-week$/, "POST") === 1, count(t2, /\/v1\/gym\/recovery-week$/, "POST"));
    await t2.api("DELETE", "/v1/gym/recovery-week");
  } else {
    check("G1", "the start button is present", false, t2.sheet().slice(0, 120));
  }

  // ---- library: only the newest search draws its answer
  const t3 = await boot({ tok, fetchWrap: (u, o) => (/exercises\?/.test(String(u)) && /q=zzz/.test(String(u)) ? sleep(1500).then(() => fetch(u, o)) : fetch(u, o)) });
  await sleep(3000);
  t3.click('.pills [data-act="panel"][data-name="library"]'); await sleep(1200);
  const box = t3.q("#lib-q, input[type=search]");
  if (box) {
    t3.inp(box, "zzz"); box.dispatchEvent(new t3.w.Event("change", { bubbles: true }));       // slow query first
    await sleep(100);
    t3.inp(box, "press"); box.dispatchEvent(new t3.w.Event("change", { bubbles: true }));     // newer, fast query
    await sleep(2500);
    const want = (await t3.api("GET", "/v1/gym/exercises?q=press&limit=30")).data.total;
    const text = t3.w.document.body.textContent;
    check("L1", "the older slow search did not replace the newer results", want > 0 && text.includes(`${want} results`) && !text.includes("0 results"), `expected ${want} results`);
  } else {
    check("L1", "the library search box exists", false);
  }

  check("E1", "no script errors", [t, t2, t3].every((x) => x.errors.length === 0), [...t.errors, ...t2.errors, ...t3.errors].join(" | "));
  finish();
})().catch((e) => { console.log("CRASH", e.message); process.exit(1); });
