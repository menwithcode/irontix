// UI flow: two tabs of one browser share localStorage but each keeps its own copy of the tokens in memory.
// When tab 1 refreshed the tokens, tab 2 must use the new pair and NOT send the retired refresh token (the server treats that as
// theft after the grace period and signs the person out everywhere).
// Start the test backend with REFRESH_GRACE_SECONDS=1 so "after the grace period" takes 2 seconds:
//   REFRESH_GRACE_SECONDS=1 .\run.ps1 -Port 5070
// usage: HARNESS=<dir> node flow_two_tabs.cjs
const { boot, check, finish, sleep, login, API } = require("./lib.cjs");

const toTok = (x) => ({ at: x.at, rt: x.rt, dev: x.dev, em: x.em });
const post = async (p, body, hdr) => { const r = await fetch(API + p, { method: "POST", headers: { "Content-Type": "application/json", ...hdr }, body: JSON.stringify(body) }); return { status: r.status, data: await r.json().catch(() => ({})) }; };
const rotate = async (t) => (await post("/v1/auth/refresh", { refresh_token: t.rt }, { "X-Device-Id": t.dev })).data;

(async () => {
  // ---- control: what an old tab used to do. A retired refresh token presented after the grace period = theft = all sessions revoked.
  const c = toTok(await login("e2e.tt.control@example.com"));
  const c2 = await rotate(c); await sleep(2200);
  const reuse = await post("/v1/auth/refresh", { refresh_token: c.rt }, { "X-Device-Id": c.dev });
  const afterTheft = await post("/v1/auth/refresh", { refresh_token: c2.refresh_token }, { "X-Device-Id": c.dev });
  check("K0", "control: reusing a retired refresh token after the grace period is refused and kills the newer one too", reuse.status === 401 && afterTheft.status === 401, `${reuse.status}/${afterTheft.status}`);

  // ---- tab 2 starts with the old pair; "tab 1" refreshes and saves the new pair in the shared storage
  const a = toTok(await login("e2e.tt.main@example.com"));
  await post("/v1/gym/onboarding", { age: 30, level: "easy", plan_code: "ppl_3day" }, { Authorization: "Bearer " + a.at, "X-Device-Id": a.dev });
  let expireNext = false;
  const wrap = (u, o) => {                                          // make the next normal request look like an expired access token
    if (expireNext && !/\/v1\/auth\//.test(String(u)) && o && o.headers && o.headers.Authorization) {
      expireNext = false; o = { ...o, headers: { ...o.headers, Authorization: "Bearer expired.expired.expired" } };
    }
    return fetch(u, o);
  };
  const tab2 = await boot({ tok: a, fetchWrap: wrap }); await sleep(2500);
  const fresh = await rotate(a);                                    // tab 1's refresh (retires a.rt)
  await sleep(2200);                                                // longer than the grace period
  tab2.w.localStorage.setItem("at", fresh.access_token); tab2.w.localStorage.setItem("rt", fresh.refresh_token);   // what tab 1 saved

  // ---- the old access token fails in tab 2; it must adopt the stored pair instead of sending the retired refresh token
  expireNext = true;
  const before = tab2.calls.length;
  tab2.click('[data-act="water-add"][data-d="1"]'); await sleep(1800);
  const refreshCalls = tab2.calls.slice(before).filter((x) => /\/v1\/auth\/refresh/.test(x.u));
  check("T1", "tab 2 did not send the retired refresh token to the server", refreshCalls.length === 0, refreshCalls.length + " refresh calls");
  check("T2", "tab 2 is still signed in and the tap worked", tab2.$("v-auth").classList.contains("hidden") && !tab2.$("v-main").classList.contains("hidden"));
  const retry = tab2.calls.slice(before).filter((x) => /\/gym\/water\/add$/.test(x.u)).pop();
  check("T3", "the retried request carried the new access token", !!retry && retry.o.headers.Authorization === "Bearer " + fresh.access_token);

  // ---- the storage event (tab 1 saves while tab 2 is idle): tab 2 picks the pair up at once
  const next = await rotate({ rt: fresh.refresh_token, dev: a.dev });
  tab2.w.localStorage.setItem("at", next.access_token); tab2.w.localStorage.setItem("rt", next.refresh_token);
  tab2.w.dispatchEvent(new tab2.w.StorageEvent("storage", { key: "rt", newValue: next.refresh_token }));
  const b4 = tab2.calls.length;
  tab2.click('[data-act="water-add"][data-d="1"]'); await sleep(1200);
  const sent = tab2.calls.slice(b4).filter((x) => /\/gym\/water\/add$/.test(x.u)).pop();
  check("T4", "after the storage event the next request uses the newest access token", !!sent && sent.o.headers.Authorization === "Bearer " + next.access_token);

  // ---- another account signing in in a different tab must not switch this tab to that account
  const other = toTok(await login("e2e.tt.other@example.com"));
  tab2.w.localStorage.setItem("at", other.at); tab2.w.localStorage.setItem("rt", other.rt);
  tab2.w.dispatchEvent(new tab2.w.StorageEvent("storage", { key: "rt", newValue: other.rt }));
  const b5 = tab2.calls.length;
  tab2.click('[data-act="water-add"][data-d="1"]'); await sleep(1200);
  const kept = tab2.calls.slice(b5).filter((x) => /\/gym\/water\/add$/.test(x.u)).pop();
  check("T5", "a different account's tokens in storage are ignored (still sends this person's token)", !!kept && kept.o.headers.Authorization === "Bearer " + next.access_token);
  check("T6", "no script errors", tab2.errors.length === 0, tab2.errors.join(" | "));
  finish();
})().catch((e) => { console.log("CRASH", e.message); process.exit(1); });
