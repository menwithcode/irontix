// Shared helper for the UI flow tests. Needs env HARNESS (folder with node_modules/jsdom and dist/) and TOK (JSON {at,rt,dev}) unless noTok.
const fs = require("fs");
const path = require("path");
const { createRequire } = require("module");
const HARNESS = process.env.HARNESS || path.join(__dirname, "..", "..", "..", "scratchpad", "dom");
const { JSDOM } = createRequire(path.join(HARNESS, "package.json"))("jsdom");
const API = "http://127.0.0.1:5070";
const dist = path.join(HARNESS, "dist");
const html = fs.readFileSync(path.join(dist, "index.html"), "utf8");
const jsFile = fs.readdirSync(path.join(dist, "assets")).find((f) => f.startsWith("main-") && f.endsWith(".js"));
const js = fs.readFileSync(path.join(dist, "assets", jsFile), "utf8");
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const results = [];
function check(id, name, ok, extra) {
  results.push({ id, name, ok });
  console.log(`${ok ? "PASS" : "FAIL"} ${id} ${name}${extra !== undefined ? " :: " + String(extra).slice(0, 300).replace(/\s+/g, " ") : ""}`);
}
function finish() {
  const f = results.filter((r) => !r.ok).length;
  console.log(`\nSUMMARY ${results.length - f}/${results.length} passed, ${f} failed`);
  process.exit(0);
}
// opts: tok {at,rt,dev,em}, url, confirm (fn), fetchLog (array), fetchWrap (fn)
async function boot(opts = {}) {
  const tok = opts.tok || null;
  const dom = new JSDOM(html.replace(/<script[^>]*src="[^"]*"[^>]*><\/script>/g, "").replace(/<link[^>]*>/g, ""), { url: opts.url || "http://localhost:5174/", runScripts: "outside-only", pretendToBeVisual: true });
  const w = dom.window;
  const calls = [];
  w.fetch = (u, o) => { calls.push({ u: String(u), o }); if (opts.fetchWrap) return opts.fetchWrap(u, o); return fetch(u, o); };
  w.scrollTo = () => {}; w.confirm = opts.confirm || (() => true);
  Object.defineProperty(w.navigator, "clipboard", { value: { writeText: async () => {} } });
  if (tok) { if (tok.at) w.localStorage.setItem("at", tok.at); if (tok.rt) w.localStorage.setItem("rt", tok.rt); if (tok.dev) w.localStorage.setItem("dev", tok.dev); w.localStorage.setItem("em", tok.em || "e2e@example.com"); }
  else if (opts.dev) w.localStorage.setItem("dev", opts.dev);
  const errors = [];
  if (opts.pre) opts.pre(w);
  w.addEventListener("error", (e) => errors.push(e.message));
  w.addEventListener("unhandledrejection", (e) => errors.push(String(e.reason)));
  w.eval(js.replace(/^import\s.*$/m, "").replace(/export\{[^}]*\};?\s*$/, ""));
  const $ = (id) => w.document.getElementById(id);
  const q = (sel) => w.document.querySelector(sel);
  const qa = (sel) => [...w.document.querySelectorAll(sel)];
  const click = (sel) => { const el = typeof sel === "string" ? q(sel) : sel; if (!el) throw new Error("missing " + sel); el.click(); };
  const inp = (el, v) => { if (typeof el === "string") el = q(el); el.value = v; el.dispatchEvent(new w.Event("input", { bubbles: true })); };
  const submit = (id) => $(id).dispatchEvent(new w.Event("submit", { cancelable: true, bubbles: true }));
  const sheet = () => $("sheet-content").textContent;
  const sheetOpen = () => !$("sheet").classList.contains("hidden");
  const playerOpen = () => !$("player").classList.contains("hidden");
  const hdr = (t) => ({ Authorization: "Bearer " + (t || tok).at, "X-Device-Id": (t || tok).dev, "Content-Type": "application/json" });
  const api = async (method, p, body, t) => { const r = await fetch(API + p, { method, headers: hdr(t), body: body === undefined ? undefined : JSON.stringify(body) }); return { status: r.status, data: await r.json().catch(() => ({})) }; };
  return { w, dom, $, q, qa, click, inp, submit, sheet, sheetOpen, playerOpen, errors, calls, api, tok };
}
const login = async (email) => { const { execFileSync } = require("child_process"); const out = execFileSync("python", [path.join(__dirname, "..", "tools", "e2e_login.py"), email], { encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] }); const j = JSON.parse(out.trim().split("\n").pop()); return { at: j.access_token, rt: j.refresh_token, dev: j.device_id, em: j.email, new: j.is_new_user, user_id: j.user_id }; };
module.exports = { boot, check, finish, sleep, login, API, HARNESS, results };
