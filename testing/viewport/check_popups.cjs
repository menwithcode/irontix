// Layout check in a REAL browser engine (Chrome): every pop-up must keep its Close (x) and Back buttons on screen and tappable,
// at many phone sizes, also after the content is scrolled to the bottom, and the pop-up must never stick out above the screen.
//
//   HARNESS=<folder with node_modules/playwright-core>  DIST=<built frontend folder>  API=http://127.0.0.1:5070  node check_popups.cjs
//
// Needs: the backend running at API (the frontend must have been built with VITE_API_URL=API), Chrome installed (CHROME_PATH to override).
// It makes one throwaway account (e2e.vp.*@example.com) through testing/tools/e2e_login.py: delete it afterwards.
const fs = require("fs");
const http = require("http");
const path = require("path");
const { execFileSync } = require("child_process");
const { createRequire } = require("module");

const HARNESS = process.env.HARNESS;
if (!HARNESS) { console.log("set HARNESS to a folder that has node_modules/playwright-core"); process.exit(2); }
const { chromium } = createRequire(path.join(HARNESS, "package.json"))("playwright-core");
const DIST = path.resolve(process.env.DIST || path.join(HARNESS, "dist"));
const API = process.env.API || "http://127.0.0.1:5070";
const CHROME = process.env.CHROME_PATH || [
  "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe", "C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe",
  "/usr/bin/google-chrome", "/usr/bin/google-chrome-stable", "/usr/bin/chromium", "/usr/bin/chromium-browser"].find((p) => fs.existsSync(p));
const ONLY = (process.env.ONLY || "").split(",").filter(Boolean);          // optional: only these device names (part of the name)

// width x height in CSS pixels, and the notch / home-bar insets of that phone (what env(safe-area-inset-*) reports)
const DEVICES = [
  { name: "tiny 320x568", w: 320, h: 568, top: 20, bottom: 0, mobile: true },
  { name: "Android small 360x640", w: 360, h: 640, top: 24, bottom: 0, mobile: true },
  { name: "iPhone SE 375x667", w: 375, h: 667, top: 20, bottom: 0, mobile: true },
  { name: "iPhone 14 390x844", w: 390, h: 844, top: 47, bottom: 34, mobile: true },
  { name: "iPhone 15 393x852", w: 393, h: 852, top: 59, bottom: 34, mobile: true },
  { name: "Pixel 412x915", w: 412, h: 915, top: 24, bottom: 16, mobile: true },
  { name: "iPhone Pro Max 430x932", w: 430, h: 932, top: 59, bottom: 34, mobile: true },
  { name: "iPhone 15 landscape 852x393", w: 852, h: 393, top: 0, bottom: 21, mobile: true },
  { name: "iPad mini 768x1024", w: 768, h: 1024, top: 24, bottom: 20, mobile: true },
  { name: "desktop 1280x800", w: 1280, h: 800, top: 0, bottom: 0, mobile: false },
];

// ---- a tiny static server for the built frontend
const MIME = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png", ".json": "application/json", ".woff2": "font/woff2" };
const server = http.createServer((req, res) => {
  let p = decodeURIComponent(new URL(req.url, "http://x").pathname);
  let f = path.join(DIST, p === "/" ? "index.html" : p);
  if (!f.startsWith(DIST) || !fs.existsSync(f) || fs.statSync(f).isDirectory()) f = path.join(DIST, "index.html");
  res.writeHead(200, { "Content-Type": MIME[path.extname(f)] || "application/octet-stream" });
  fs.createReadStream(f).pipe(res);
});

const results = [];
const check = (ok, name, detail) => { results.push({ ok, name }); if (!ok) console.log("FAIL " + name + (detail ? " :: " + detail : "")); };

async function mint() {
  const email = `e2e.vp.${Date.now().toString(36)}@example.com`;
  const out = execFileSync("python", [path.join(__dirname, "..", "tools", "e2e_login.py"), email], { encoding: "utf8" });
  const t = JSON.parse(out.trim().split("\n").pop());
  const r = await fetch(API + "/v1/gym/onboarding", { method: "POST", headers: { "Content-Type": "application/json", "X-Device-Id": t.device_id, Authorization: "Bearer " + t.access_token },
    body: JSON.stringify({ age: 30, level: "medium", plan_code: "ppl_6day" }) });
  if (![200, 201].includes(r.status)) throw new Error("onboarding failed " + r.status);
  return { at: t.access_token, rt: t.refresh_token, dev: t.device_id, em: email };
}

// ---- measurements inside the page
const measure = () => {
  const vw = window.innerWidth, vh = window.innerHeight;
  const rect = (el) => { if (!el) return null; const r = el.getBoundingClientRect(); return { x: r.x, y: r.y, w: r.width, h: r.height }; };
  const close = document.querySelector("#sheet .sheet-close"), back = document.getElementById("sheet-back");
  const body = document.querySelector("#sheet .sheet-body");
  const hitOk = (el) => { if (!el) return null; const r = el.getBoundingClientRect(); const e = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2); return !!e && (e === el || el.contains(e)); };
  const backShown = back && !back.classList.contains("hidden");
  return { vw, vh, close: rect(close), closeHit: hitOk(close), back: backShown ? rect(back) : null, backHit: backShown ? hitOk(back) : null, body: rect(body),
           scrollW: document.documentElement.scrollWidth };
};
const scrollBottom = () => {
  for (const el of [document.getElementById("sheet-content"), document.querySelector("#sheet .sheet-body")]) if (el) el.scrollTop = el.scrollHeight;
  return new Promise((r) => setTimeout(r, 150));
};
const inView = (b, vw, vh, top) => b && b.x >= -0.5 && b.y >= top - 0.5 && b.x + b.w <= vw + 0.5 && b.y + b.h <= vh + 0.5;

async function auditSheet(page, dev, label) {
  const tag = `${dev.name} | ${label}`;
  for (const when of ["top", "scrolled to the bottom"]) {
    if (when !== "top") await page.evaluate(scrollBottom);
    const m = await page.evaluate(measure);
    check(inView(m.close, m.vw, m.vh, dev.top), `${tag} | x button is on screen (${when})`, JSON.stringify(m.close));
    check(m.closeHit === true, `${tag} | x button can be tapped (${when})`);
    if (m.back) {
      check(inView(m.back, m.vw, m.vh, dev.top), `${tag} | Back is on screen (${when})`, JSON.stringify(m.back));
      check(m.backHit === true, `${tag} | Back can be tapped (${when})`);
    }
    check(m.body && m.body.y >= dev.top - 0.5, `${tag} | pop-up does not start above the safe area (${when})`, m.body && `top=${m.body.y} safe=${dev.top}`);
    check(m.body && m.body.y + m.body.h <= m.vh + 0.5, `${tag} | pop-up does not run below the screen (${when})`, m.body && `bottom=${m.body.y + m.body.h} vh=${m.vh}`);
  }
  // a real tap on the x closes it
  const m = await page.evaluate(measure);
  if (m.close) {
    await page.mouse.click(m.close.x + m.close.w / 2, m.close.y + m.close.h / 2);
    await page.waitForTimeout(250);
    const hidden = await page.evaluate(() => document.getElementById("sheet").classList.contains("hidden"));
    check(hidden, `${tag} | tapping the x closes the pop-up`);
    if (!hidden) await page.evaluate(() => document.querySelector('[data-act="close-sheet"]').click());
  }
}

async function click(page, sel, ms = 1200) {
  const el = await page.$(sel);
  if (!el) return false;
  await el.click({ timeout: 4000 }).catch(() => el.evaluate((n) => n.click()));
  await page.waitForTimeout(ms);
  return true;
}

async function runDevice(browser, dev, tok, base) {
  const ctx = await browser.newContext({ viewport: { width: dev.w, height: dev.h }, deviceScaleFactor: 2, isMobile: dev.mobile, hasTouch: dev.mobile });
  await ctx.addInitScript((t) => { try { localStorage.setItem("at", t.at); localStorage.setItem("rt", t.rt); localStorage.setItem("dev", t.dev); localStorage.setItem("em", t.em); } catch (e) { /* ignore */ } }, tok);
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  const consoleLog = [];
  page.on("console", (m) => { if (m.type() === "error") consoleLog.push(m.text().slice(0, 140)); });
  page.on("requestfailed", (r) => consoleLog.push("request failed: " + r.url().slice(0, 80)));
  page.on("response", (r) => { if (r.status() >= 400) consoleLog.push(r.status() + " " + r.url().slice(0, 80)); });
  try {
    const cdp = await ctx.newCDPSession(page);
    await cdp.send("Emulation.setSafeAreaInsetsOverride", { insets: { top: dev.top, bottom: dev.bottom, left: 0, right: 0 } });
  } catch (e) { /* older Chrome: the insets are then 0, the other checks still run */ }
  await page.goto(base, { waitUntil: "domcontentloaded" });
  try { await page.waitForSelector("#chips button", { timeout: 15000 }); }
  catch (e) {
    const text = await page.evaluate(() => document.body.innerText.replace(/\s+/g, " ").slice(0, 140));
    const stored = await page.evaluate(() => ({ at: (localStorage.getItem("at") || "").length, rt: (localStorage.getItem("rt") || "").length }));
    throw new Error(`the home screen did not load. Page says: "${text}". Stored token lengths: ${JSON.stringify(stored)}. Console: ${consoleLog.slice(0, 3).join(" | ")}`);
  }
  await page.waitForTimeout(800);
  const home = await page.evaluate(measure);
  check(home.scrollW <= home.vw + 1, `${dev.name} | home screen has no sideways scrolling`, `scrollWidth=${home.scrollW} width=${home.vw}`);

  const cases = [
    ["Library list", async () => click(page, '.pills [data-name="library"]', 2500)],
    ["Library exercise detail (with Back)", async () => { await click(page, '.pills [data-name="library"]', 2500); return click(page, '#lib-list .ex[data-act="open-lib"]', 1800); }],
    ["What to do today", async () => click(page, '.pills [data-act="today"]', 1500)],
    ["Add exercise", async () => { await click(page, '.pills [data-act="today"]', 1500); return click(page, '[data-act="add-day"], [data-act="add-ex"]', 2200); }],
    ["Dashboard", async () => click(page, '.pills [data-name="dashboard"]', 1800)],
    ["Settings menu", async () => click(page, "#h-avatar", 900)],
    ["Weekly upgrades (with Back)", async () => { await click(page, "#h-avatar", 700); return click(page, '[data-act="menu-weekly"]', 1500); }],
    ["Progress analysis (with Back)", async () => { await click(page, "#h-avatar", 700); return click(page, '[data-act="menu-analysis"]', 1500); }],
    ["Activity log (with Back)", async () => { await click(page, "#h-avatar", 700); return click(page, '[data-act="menu-activity"]', 1500); }],
    ["Take a break", async () => click(page, '#chips [data-act="pause-sheet"]', 1200)],
    ["Manage plans", async () => click(page, '#chips [data-act="panel"][data-name="people"]', 1500)],
    ["Invite someone (with Back)", async () => { await click(page, '#chips [data-act="panel"][data-name="people"]', 1200); return click(page, '[data-act="invite"]', 800); }],
    ["Recovery day", async () => click(page, '#chips [data-act="recovery"]', 1500)],
  ];
  for (const [label, open] of cases) {
    const opened = await open();
    const shown = await page.evaluate(() => !document.getElementById("sheet").classList.contains("hidden"));
    if (!opened || !shown) { if (label !== "Recovery day") check(false, `${dev.name} | ${label} | could not be opened`); await page.evaluate(() => document.querySelector('[data-act="close-sheet"]')?.click()); continue; }
    await auditSheet(page, dev, label);
    await page.evaluate(() => { const s = document.getElementById("sheet"); if (!s.classList.contains("hidden")) document.querySelector('[data-act="close-sheet"]').click(); });
    await page.waitForTimeout(150);
  }
  check(errors.length === 0, `${dev.name} | no script errors`, errors.join(" | "));
  await ctx.close();
}

(async () => {
  if (!CHROME) { console.log("Chrome not found: set CHROME_PATH"); process.exit(2); }
  // the backend only accepts the app's own addresses (CORS): serve on localhost:5173, which .env.dev and the CI job allow
  const port = parseInt(process.env.PORT || "5173", 10);
  await new Promise((r, j) => { server.once("error", j); server.listen(port, "127.0.0.1", r); });
  const base = `http://localhost:${port}/`;
  const tok = await mint();
  const browser = await chromium.launch({ executablePath: CHROME, headless: true, args: process.env.CI ? ["--no-sandbox"] : [] });
  for (const dev of DEVICES) {
    if (ONLY.length && !ONLY.some((o) => dev.name.includes(o))) continue;
    try { await runDevice(browser, dev, tok, base); } catch (e) { check(false, `${dev.name} | run crashed`, String(e).slice(0, 700)); }
  }
  await browser.close(); server.close();
  const fails = results.filter((r) => !r.ok).length;
  console.log(`\nSUMMARY ${results.length - fails}/${results.length} passed, ${fails} failed`);
  process.exit(fails ? 1 : 0);
})().catch((e) => { console.log("CRASH", e.message); process.exit(1); });
