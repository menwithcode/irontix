// "Take a break" with the monthly protected days. Needs a user from testing/tools/make_credit_user.py (eligible) in TOK;
// set NOT_ELIGIBLE=1 to check the other message with a user made without the "eligible" flag.
const fs = require("fs");
const path = require("path");
const { JSDOM } = require("jsdom");

const tok = JSON.parse(process.env.TOK);
const notEligible = process.env.NOT_ELIGIBLE === "1";
const dist = path.join(__dirname, "dist");
const html = fs.readFileSync(path.join(dist, "index.html"), "utf8");
const jsFile = fs.readdirSync(path.join(dist, "assets")).find((f) => f.startsWith("main-") && f.endsWith(".js"));
const js = fs.readFileSync(path.join(dist, "assets", jsFile), "utf8");
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const results = [];
const check = (name, ok, extra) => { results.push(ok); console.log((ok ? "PASS " : "FAIL ") + name + (extra && !ok ? " :: " + extra : "")); };
const API = "http://127.0.0.1:5070";
const get = async (p) => (await fetch(API + p, { headers: { Authorization: "Bearer " + tok.at, "X-Device-Id": tok.dev } })).json();

(async () => {
  const dom = new JSDOM(html.replace(/<script[^>]*src="[^"]*"[^>]*><\/script>/g, "").replace(/<link[^>]*>/g, ""), { url: "http://localhost:5174/", runScripts: "outside-only", pretendToBeVisual: true });
  const w = dom.window;
  w.fetch = (u, o) => fetch(u, o); w.scrollTo = () => {}; w.confirm = () => true;
  w.localStorage.setItem("at", tok.at); w.localStorage.setItem("rt", tok.rt); w.localStorage.setItem("dev", tok.dev); w.localStorage.setItem("em", "break@example.com");
  const errors = [];
  w.addEventListener("error", (e) => errors.push(e.message));
  w.addEventListener("unhandledrejection", (e) => errors.push(String(e.reason)));
  w.eval(js.replace(/^import\s.*$/m, "").replace(/export\{[^}]*\};?\s*$/, ""));
  const $ = (id) => w.document.getElementById(id);
  const q = (sel) => w.document.querySelector(sel);
  const qa = (sel) => [...w.document.querySelectorAll(sel)];
  const click = (sel) => { const el = q(sel); if (!el) throw new Error("missing " + sel); el.click(); };
  const sheet = () => $("sheet-content").textContent;

  await sleep(3000);
  const st = await get("/v1/gym/break-status");
  check(notEligible ? "the account is not eligible yet" : "the account is eligible with 7 protected days", notEligible ? st.eligible === false : st.eligible === true && st.protected_days_left === 7, JSON.stringify(st));

  click('#chips [data-act="pause-sheet"]'); await sleep(900);
  const notes = qa("#pz-reason .choice").map((c) => c.textContent);
  check("injury and illness say the streak stays safe", /Your streak stays safe/.test(notes[0]) && /Your streak stays safe/.test(notes[1]), notes.join(" | "));
  if (notEligible) check("the other reasons say why the streak is not protected", /not protected/.test(notes[2]) && /full weeks/.test(notes[2]), notes[2]);
  else check("the other reasons show the protected days left", /Streak safe for up to 7 days this month/.test(notes[2]), notes[2]);
  check("the sheet explains the monthly allowance", /7 days a month/.test(sheet()));

  q('#pz-reason .choice[data-val="travelling"]').click();
  click('[data-act="do-pause"]'); await sleep(1500);
  const today = await get("/v1/gym/today");
  check("the break started", today.status === "paused" && today.pause.reason === "travelling");
  check("the coach says what is protected", notEligible ? /not protected|full weeks/.test($("thread").textContent) : /safe for up to \d+ days/.test($("thread").textContent), $("thread").textContent.slice(-220));
  check("the Today state shows the streak line", notEligible ? today.pause.freezes_streak === false : today.pause.freezes_streak === true && today.pause.protected_days_left >= 0);

  click('#chips [data-act="resume"]'); await sleep(1500);
  const after = await get("/v1/gym/break-status");
  check("resuming ends the break and only the days used are counted", (await get("/v1/gym/today")).status !== "paused" && after.used === (notEligible ? 0 : 1), JSON.stringify(after));
  check("no script errors", errors.length === 0, errors.join(" | "));
  const failed = results.filter((x) => !x).length;
  console.log(`\n${results.length - failed}/${results.length} checks passed`);
  process.exit(failed ? 1 : 0);
})();
