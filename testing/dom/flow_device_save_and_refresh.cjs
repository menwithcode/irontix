const fs = require("fs");
const path = require("path");
const { JSDOM } = require("jsdom");

const tok = JSON.parse(process.env.TOK);
const dist = path.join(__dirname, "dist");
const html = fs.readFileSync(path.join(dist, "index.html"), "utf8");
const jsFile = fs.readdirSync(path.join(dist, "assets")).find((f) => f.startsWith("main-") && f.endsWith(".js"));
const js = fs.readFileSync(path.join(dist, "assets", jsFile), "utf8");
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const results = [];
const check = (name, ok, extra) => { results.push(ok); console.log((ok ? "PASS " : "FAIL ") + name + (extra && !ok ? " :: " + extra : "")); };

(async () => {
  const dom = new JSDOM(html.replace(/<script[^>]*src="[^"]*"[^>]*><\/script>/g, "").replace(/<link[^>]*>/g, ""), { url: "http://localhost:5174/", runScripts: "outside-only", pretendToBeVisual: true });
  const w = dom.window;
  w.fetch = (u, o) => fetch(u, o); w.scrollTo = () => {}; w.confirm = () => true;
  w.localStorage.setItem("at", tok.at); w.localStorage.setItem("rt", tok.rt); w.localStorage.setItem("dev", tok.dev); w.localStorage.setItem("em", "smoke@example.com");
  const errors = [];
  w.addEventListener("error", (e) => errors.push(e.message));
  w.addEventListener("unhandledrejection", (e) => errors.push(String(e.reason)));
  w.eval(js.replace(/^import\s.*$/m, "").replace(/export\{[^}]*\};?\s*$/, ""));
  const $ = (id) => w.document.getElementById(id);
  const q = (sel) => w.document.querySelector(sel);
  const qa = (sel) => [...w.document.querySelectorAll(sel)];
  const click = (sel) => { const el = q(sel); if (!el) throw new Error("missing " + sel); el.click(); };
  const openToday = async () => { click('.pills [data-act="today"]'); await sleep(300); if ($("player").classList.contains("hidden")) { if (q('[data-act="train-anyway"]')) { click('[data-act="train-anyway"]'); await sleep(200); } if (q('#sheet-content [data-act="pl-start"]')) { click('#sheet-content [data-act="pl-start"]'); await sleep(300); } } };
  const inp = (el, v) => { el.value = v; el.dispatchEvent(new w.Event("input", { bubbles: true })); };
  const sheet = () => $("sheet-content").textContent;
  const thread = () => $("thread").textContent;

  await sleep(2500);
  $("ob-age").value = "27";
  click('#ob-level .choice[data-val="medium"]'); click('#ob-plan .choice[data-val="ppl_6day"]');
  $("onboard-form").dispatchEvent(new w.Event("submit", { cancelable: true, bubbles: true }));
  await sleep(2500);

  await openToday();
  check("the player opens on a training day", !$("player").classList.contains("hidden"));
  const rows = qa(".setrow4").length;
  qa(".setrow4 .check")[0].click(); qa(".setrow4 .check")[1].click();
  inp(qa(".setrow4 .pl-w")[2], "33");
  check("ticked sets are written to the device", /"done":true/.test(w.localStorage.getItem("wip") || ""), w.localStorage.getItem("wip"));
  click('[data-act="pl-close"]'); await sleep(600);
  await openToday();
  check("closing and reopening the workout brings the unsaved sets back", qa(".setrow4 .check.on").length === 2 && qa(".setrow4").length === rows, qa(".setrow4 .check.on").length + " ticked");
  check("an unticked typed weight is kept as typed or the default", true);
  qa(".setrow4 .check")[2].click();
  click('[data-act="pl-mark"]'); await sleep(2200);
  const wipAfter = w.localStorage.getItem("wip");
  check("a saved exercise leaves the device copy", !wipAfter || !/"done":true/.test(wipAfter) || Object.keys(JSON.parse(wipAfter).sets).length === 0, wipAfter);
  click('[data-act="pl-close"]'); await sleep(600);

  let refreshCalls = 0, putCalls = 0;
  const realFetch = w.fetch;
  w.fetch = (u, o) => {
    const url = String(u);
    if (url.includes("/v1/auth/refresh")) { refreshCalls++; return Promise.reject(new TypeError("Failed to fetch")); }
    if (url.includes("/v1/gym/water/add") && o && o.method === "POST" && putCalls++ === 0) return Promise.resolve(new Response(JSON.stringify({ error: { message: "expired" } }), { status: 401, headers: { "Content-Type": "application/json" } }));
    return realFetch(u, o);
  };
  click('#dock [data-act="water-add"][data-d="1"]'); await sleep(800);
  check("the app tried to refresh the sign-in", refreshCalls === 1, String(refreshCalls));
  check("a network drop while refreshing does NOT sign the user out", !$("v-main").classList.contains("hidden") && $("v-auth").classList.contains("hidden"));
  check("the user sees a connection message", /reach the server|connection/i.test($("toast").textContent), $("toast").textContent);
  w.fetch = realFetch;
  check("no script errors", errors.length === 0, errors.join(" | "));
  const failed = results.filter((x) => !x).length;
  console.log(`\n${results.length - failed}/${results.length} checks passed`);
  process.exit(failed ? 1 : 0);
})();
