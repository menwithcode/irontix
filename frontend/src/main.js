import "./style.css";
import * as GPS from "./gps.js";

const API_BASE = import.meta.env.VITE_API_URL || "";
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const cap = (s) => (s ? s[0].toUpperCase() + s.slice(1) : "");
const fmt = (n) => (n === null || n === undefined ? "" : String(Number(n)));
const ASSET_BASE = import.meta.env.VITE_ASSET_URL || API_BASE;
const asset = (p) => (p ? (p.startsWith("http") ? p : ASSET_BASE + p) : "");

const store = {
  get(k) { try { return localStorage.getItem(k); } catch { return null; } },
  set(k, v) { try { localStorage.setItem(k, v); } catch { /* storage unavailable */ } },
  del(k) { try { localStorage.removeItem(k); } catch { /* storage unavailable */ } },
  clear() { try { localStorage.clear(); } catch { /* storage unavailable */ } },
};

let sheetMap = null;
let AT = store.get("at");
let RT = store.get("rt");
let DEVICE = store.get("dev");
if (!DEVICE) { DEVICE = (crypto.randomUUID && crypto.randomUUID()) || String(Date.now()) + Math.random().toString(16).slice(2); store.set("dev", DEVICE); }

const LEVEL_NAME = { easy: "Beginner", medium: "Little Experienced", hard: "Pro", pro: "Elite" };
const LEVEL_TAG = { easy: "Learning the movements", medium: "Pushing past the basics", hard: "Training with purpose", pro: "Mastering the craft" };
const levelName = (l) => (S.meta && (S.meta.levels.find((x) => x.level === l) || {}).label) || LEVEL_NAME[l] || cap(l);
const PLAN_LABEL = { ppl_3day: "3 days a week (Mon, Wed, Fri)", ppl_6day: "6 days a week (Mon to Sat)" };

const S = { meta: null, profile: null, plan: null, today: null, streak: null, panel: null, back: null, entries: {}, showExtra: false, chat: [], busy: false, lib: { q: "", muscle: "", level: "", curated: "", items: [], total: 0, offset: 0 }, recovery: null };

function setTokens(d, email) {
  AT = d.access_token; RT = d.refresh_token;
  store.set("at", AT); store.set("rt", RT);
  if (email) store.set("em", email);
}

// Another tab of this browser may have refreshed the tokens already (it saves them in localStorage, which all tabs share, but this
// tab keeps its own copy in memory). Take the newer pair, but only for the same person, so this tab never sends a retired refresh
// token (the server treats that as theft and signs the person out everywhere).
function tokenOwner(jwt) {
  try { return JSON.parse(atob(String(jwt).split(".")[1].replace(/-/g, "+").replace(/_/g, "/"))).sub || null; } catch { return null; }
}
function adoptStoredTokens() {
  const rt = store.get("rt"), at = store.get("at");
  if (!rt || !at || rt === RT) return false;
  const mine = tokenOwner(AT);
  if (mine && tokenOwner(at) !== mine) return false;            // a different account signed in in another tab: do not switch
  AT = at; RT = rt;
  return true;
}
window.addEventListener("storage", (ev) => { if (ev.key === "rt" || ev.key === "at") adoptStoredTokens(); });

let refreshing = null;
async function refreshTokens() {
  if (adoptStoredTokens()) return;                              // another tab already got a new pair: use it, no server call
  if (!RT) throw Object.assign(new Error("Please sign in again."), { status: 401 });
  if (!refreshing) {
    refreshing = (async () => {
      let r;
      try {
        r = await fetch(API_BASE + "/v1/auth/refresh", {
          method: "POST", headers: { "Content-Type": "application/json", "X-Device-Id": DEVICE }, body: JSON.stringify({ refresh_token: RT }),
        });
      } catch {
        throw Object.assign(new Error("Can't reach the server. Check your connection and try again."), { status: 0 });
      }
      if (r.status === 400 || r.status === 401 || r.status === 403) throw Object.assign(new Error("Please sign in again."), { status: 401 });
      if (!r.ok) throw Object.assign(new Error("The server is busy. Try again in a moment."), { status: r.status });
      setTokens(await r.json());
    })().finally(() => { refreshing = null; });
  }
  return refreshing;
}

async function api(method, path, body, retried) {
  const headers = { "X-Device-Id": DEVICE };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (AT) headers["Authorization"] = "Bearer " + AT;
  let res;
  try {
    res = await fetch(API_BASE + path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  } catch {
    throw Object.assign(new Error("Can't reach the server. Check your connection and try again."), { status: 0 });
  }
  if (res.status === 401 && !retried && RT && !path.startsWith("/v1/auth/")) {
    try { await refreshTokens(); } catch (e) { if (e.status === 401) signedOut("Your session ended. Please sign in again."); throw e; }
    return api(method, path, body, true);
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const code = data.error && data.error.code;
    if (res.status === 403 && code === "revoked") {            // this device was signed out from another one ("Sign out everywhere")
      signedOut("Your session ended. Please sign in again.");
      throw Object.assign(new Error("Your session ended. Please sign in again."), { status: 401, code });
    }
    const what =path.includes("/plan/generate") ? " Your plan was not changed." : path.endsWith("/pause") ? " Your break did not start." : path.endsWith("/recovery") ? " No recovery day was logged." : "";
    if (code === "bad_request_body") throw Object.assign(new Error("Your request didn't arrive properly. This is usually a weak connection." + what + " Please try again."), { status: res.status, code });
    if (res.status >= 500) throw Object.assign(new Error("Something went wrong on our side." + what + " Please try again in a moment."), { status: res.status, code });
    if (res.status === 403 && code === "service_paused") {                       // the person who manages this link paused the service
      const msg = (data.error && data.error.message) || "Access paused. Ask your link manager.";
      if (AT && !path.startsWith("/v1/relationships/open")) showPaused(msg);
      throw Object.assign(new Error(msg), { status: 403, code });
    }
    if (code === "level_choice_required") setTimeout(() => refreshCore().catch(() => {}), 0);   // a choice is waiting: show it
    throw Object.assign(new Error((data.error && data.error.message) || "Something went wrong."), { status: res.status, code });
  }
  return data;
}

function showPaused(msg) {
  $("paused-body").innerHTML = `<h1 class="panel-title">Access paused</h1><p>${esc(msg)}</p>
    <p class="muted small">Anything you typed but did not save stays on this phone.</p><button class="btn" data-act="paused-check">Check again</button>`;
  $("paused").classList.remove("hidden");
}
async function checkPausedAgain() {
  try {
    await api("GET", "/v1/gym/profile");                                   // works again once the service is started
    $("paused").classList.add("hidden"); $("paused-body").innerHTML = "";
    await refreshCore().catch(() => {});
    toast("Welcome back.");
  } catch (e) { toast(e.code === "service_paused" ? "Still paused. Ask your link manager." : e.message, true); }
}

function toast(msg, bad) {
  const t = $("toast");
  t.textContent = msg; t.className = "toast" + (bad ? " bad" : "");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => t.classList.add("hidden"), 3500);
}

function openSheet(html, back) {
  destroySheetMap();
  $("sheet-content").innerHTML = html;
  $("sheet").classList.remove("hidden");
  $("sheet-back").classList.toggle("hidden", !back);
  $("sheet-content").scrollTop = 0;                          // the header stays put; only this area scrolls
  S.back = back || null;
}
function closeSheet() { destroySheetMap(); $("sheet").classList.add("hidden"); $("sheet-content").innerHTML = ""; S.back = null; }

function view(name) {
  for (const v of ["auth", "onboard", "main"]) $("v-" + v).classList.toggle("hidden", v !== name);
}

function addPendingRevoke(rt) {
  let list = []; try { list = JSON.parse(store.get("revoke_pending") || "[]"); } catch { list = []; }
  store.set("revoke_pending", JSON.stringify(list.concat(rt).slice(-5)));
}

async function flushPendingRevokes() {
  let list = []; try { list = JSON.parse(store.get("revoke_pending") || "[]"); } catch { list = []; }
  if (!list.length) return;
  const keep = [];
  for (const rt of list) {
    try {
      const headers = { "Content-Type": "application/json", "X-Device-Id": DEVICE };
      const r = await fetch(API_BASE + "/v1/auth/refresh", { method: "POST", headers, body: JSON.stringify({ refresh_token: rt }) });
      if (r.ok) {                                                // the token still worked: use the new pair to end it for good
        const d = await r.json();
        await fetch(API_BASE + "/v1/auth/logout", { method: "POST", headers: { ...headers, Authorization: "Bearer " + d.access_token }, body: JSON.stringify({ refresh_token: d.refresh_token }) });
      } else if (r.status >= 500) keep.push(rt);                 // the server is busy: try again later (a 4xx means it is already dead)
    } catch { keep.push(rt); }
  }
  if (keep.length) store.set("revoke_pending", JSON.stringify(keep)); else store.del("revoke_pending");
}

function signedOut(message) {
  const keepDraft = message ? store.get("gps_draft") : null;          // a session that ended by itself must not lose a recording
  const keepRevoke = store.get("revoke_pending");
  store.clear(); AT = RT = null; store.set("dev", DEVICE);
  if (keepDraft) store.set("gps_draft", keepDraft);
  if (keepRevoke) store.set("revoke_pending", keepRevoke);
  Object.assign(S, { profile: null, plan: null, today: null, streak: null, entries: {}, chat: [], panel: null });
  closeSheet(); hideLevelGate(); view("auth");
  if (message) showAuthError(message);
}

function showAuthError(msg) { const e = $("auth-err"); e.textContent = msg; e.classList.remove("hidden"); }

async function initGoogle() {
  const unavailable = () => $("g-unavailable").classList.remove("hidden");
  let clientId = "";
  try { clientId = (await fetch(API_BASE + "/v1/app/config").then((r) => r.json())).google_client_id || ""; } catch { return unavailable(); }
  if (!clientId) return unavailable();
  for (let i = 0; i < 50 && !(window.google && window.google.accounts && window.google.accounts.id); i++) await new Promise((r) => setTimeout(r, 100));
  if (!(window.google && window.google.accounts && window.google.accounts.id)) return unavailable();
  window.google.accounts.id.initialize({ client_id: clientId, callback: onGoogle, auto_select: false, ux_mode: "popup" });
  window.google.accounts.id.renderButton($("g-btn"), { theme: "filled_black", size: "large", text: "continue_with", shape: "pill", width: 300 });
}

async function onGoogle(resp) {
  try {
    const d = await api("POST", "/v1/auth/google", { credential: resp.credential });
    setTokens(d, d.email);
    $("auth-err").classList.add("hidden");
    await route();
  } catch (e) { showAuthError(e.message || "Google sign-in failed. Please try again."); }
}

async function loadMeta() { if (!S.meta) S.meta = await api("GET", "/v1/gym/meta"); return S.meta; }

async function route() {
  flushPendingRevokes();
  await loadMeta();
  S.profile = await api("GET", "/v1/gym/profile");
  if (!S.profile.onboarded) { renderOnboarding(); view("onboard"); return; }
  view("main");
  try { S.gps = (await fetch(API_BASE + "/v1/app/config").then((r) => r.json())).gps_enabled === true; } catch { S.gps = false; }
  await refreshCore();
  S.chat = [];
  try { S.water = await api("GET", "/v1/gym/water"); waterQ.known = S.water.glasses; } catch { S.water = null; }
  renderDock();
  greet();
  gpsOfferDraft();
  if (store.get("tour_pending")) {                       // right after sign-up, or when an invite link was just opened
    store.del("tour_pending");
    if (!S.profile.tour_seen && !tourShown) {            // the server remembers it per person: another phone, browser or chat app never shows it again
      tourShown = true;
      S.profile.tour_seen = true;
      api("POST", "/v1/gym/tour-seen").catch(() => {});  // marked when it OPENS, so a refresh half way does not bring it back
      openTour(0);
    }
  }
}

async function refreshCore() {
  const [plan, today, streak, profile] = await Promise.all([
    api("GET", "/v1/gym/plan"), api("GET", "/v1/gym/today"), api("GET", "/v1/gym/streak"), api("GET", "/v1/gym/profile")]);
  Object.assign(S, { plan, today, streak, profile });
  S.entries = {};
  for (const c of Object.keys(plan.days)) for (const e of plan.days[c]) S.entries[e.entry_id] = e;
  for (const e of today.exercises) S.entries[e.entry_id] = { ...S.entries[e.entry_id], ...e };
  renderChrome();
  checkLevelGate();
}

function renderChrome() {
  const em = store.get("em") || "";
  $("h-avatar").textContent = (em[0] || "G").toUpperCase();
  const s = S.streak, t = S.today;
  const unit = s.unit === "days" ? "day" : "week";
  let chips = `<button data-act="panel" data-name="dashboard">&#128293; ${s.current} ${unit}${s.current === 1 ? "" : "s"} streak</button><button data-act="today">&#9889; Today's plan</button>`;
  if (t.recovery_cover) chips += `<button data-act="recovery-cover" data-cat="${t.recovery_cover.category}">&#129496; Cover yesterday</button>`;
  if (t.recovery_available) chips += `<button data-act="recovery">&#129496; Recovery day</button>`;
  chips += t.status === "paused" ? `<button data-act="resume">&#9654; Resume training</button>` : `<button data-act="pause-sheet">&#9208; Take a break</button>`;
  if (t.status !== "paused") chips += `<button data-act="recovery-week-sheet">&#129496; ${t.recovery_week && t.recovery_week.active ? "Recovery week on" : "Recovery week"}</button>`;
  if (t.rest_credits && t.rest_credits.balance > 0) chips += `<button data-act="credits-open">&#127903; Rest-day credits (${t.rest_credits.balance})</button>`;
  if (S.gps) chips += `<button data-act="gps-open">&#127939; ${G.tracker ? "Activity in progress" : "Run, walk, cycle"}</button>`;
  if (!S.profile.is_managed) chips += `<button data-act="panel" data-name="people">&#128101; Manage plans</button>`;
  $("chips").innerHTML = chips;
  $("h-gps").classList.toggle("hidden", !S.gps);
  $("h-gps-dot").classList.toggle("hidden", !G.tracker);
  renderDock();
}

function bubbleBot(html) { return `<div class="botrow"><div class="bot-av">G</div><div class="bubble">${html}</div></div>`; }

const glassIcon = (on) => `<svg viewBox="0 0 24 28" width="18" height="21" aria-hidden="true"><path d="M5 3h14l-1.8 21a2 2 0 0 1-2 1.8H8.8a2 2 0 0 1-2-1.8z" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/>${on ? `<path d="M6.2 11h11.6l-1 12.4a1.2 1.2 0 0 1-1.2 1.1H8.4a1.2 1.2 0 0 1-1.2-1.1z" fill="#60a5fa"/>` : ""}</svg>`;

function waterCard() {
  const w = S.water;
  return `<div class="water dock-card"><div class="row"><div class="grow"><b>Water</b> <span class="big">${w.glasses}</span> <span class="muted small">/ ${w.target} today</span></div>
      <button class="btn secondary small" data-act="water-add" data-d="-1" ${w.glasses <= 0 ? "disabled" : ""}>&minus;</button><button class="btn small" data-act="water-add" data-d="1">+ Glass</button></div>
    <div class="cups">${Array.from({ length: w.target }, (_, i) => `<button class="cup${i < w.glasses ? " on" : ""}" data-act="water-set" data-n="${i + 1}" aria-label="${i + 1} glasses">${glassIcon(i < w.glasses)}</button>`).join("")}</div></div>`;
}

function renderDock() {
  const box = $("dock"); if (!box || !S.today) return;
  const t = S.today, resume = t.progress && t.progress.done && t.status === "lift";
  box.innerHTML = `<button class="btn" data-act="today">${resume ? "Continue today's workout" : "Start today's workout"}</button>${S.water ? waterCard() : ""}`;
}

function renderThread(keepScroll) {
  const th = $("thread"), top = th.scrollTop;
  th.innerHTML = S.chat.map((m) => (m.who === "me" ? `<div class="userrow"><div class="bubble">${esc(m.text)}</div></div>` : bubbleBot(m.html))).join("")
    + (S.busy ? bubbleBot(`<span class="typing">Coach is typing...</span>`) : "");
  th.scrollTop = keepScroll ? top : th.scrollHeight;
}


function coachSay(html) { S.chat.push({ who: "bot", html }); renderThread(); }

function greet() {
  const t = S.today, s = S.streak;
  const unit = s.unit === "days" ? "day" : "week";
  let line;
  if (t.status === "lift") line = `Today is <b>${esc(cap(t.category))} day</b> with ${t.exercises.length} exercises${t.progress && t.progress.done ? ` (${t.progress.done} done, ${t.exercises.length - t.progress.done} to go)` : ""}.`;
  else if (t.status === "done") line = `You've already trained today. Nice work!`;
  else if (t.status === "rest_credit") line = `Today is a <b>day off</b> (rest-day credit used). Your streak is safe.`;
  else if (t.status === "paused") line = `Your plan is <b>paused</b> (${esc(t.pause.reason)}). ${breakStreakLine(t.pause)} Tap <b>Resume training</b> whenever you're ready.`;
  else if (t.status === "recovery_done") line = `Recovery day logged. Next up: <b>${esc(cap(t.next_category))} day</b>.`;
  else line = `It's a rest day. Next up: <b>${esc(cap(t.next_category))} day</b>.`;
  coachSay(`<b>Hey${S.profile.is_managed ? "" : " there"}!</b> It's ${esc(t.weekday)}.<br>${line}<br><span class="muted">Streak: ${s.current} ${unit}${s.current === 1 ? "" : "s"}. Ask me anything, or use the buttons below.</span>`);
  greetExtras();
}

const weekKey = (d) => { const x = new Date(d + "T00:00:00"); x.setDate(x.getDate() - ((x.getDay() + 6) % 7)); return x.toISOString().slice(0, 10); };

function openRecoveryWeek() {
  const rw = S.today.recovery_week || {};
  openSheet(`<h1 class="panel-title">Recovery week</h1>
    <p class="muted">An easy week on purpose. Lift as light as you like, stretch, rest. While it's on:</p>
    <ul class="muted small" style="line-height:1.7"><li>Nothing is judged and your plan does not change.</li><li>Your streak is safe.</li><li>No "are you sure?" questions about light weights.</li></ul>
    <p class="muted small">Every 4 weeks or so a recovery week helps your body catch up. It's always your choice.</p>
    ${rw.active ? `<button class="btn secondary" data-act="recovery-week-end">End recovery week</button>` : `<button class="btn" data-act="recovery-week-start">Start recovery week</button>`}`, "panel");
}

async function startRecoveryWeek() {
  try {
    await api("POST", "/v1/gym/recovery-week");
    await refreshCore(); closeSheet();
    coachSay("&#129496; <b>Recovery week started.</b> Take it easy: lift light, stretch, rest. Nothing is judged and your streak is safe.");
  } catch (e) { toast(e.message, true); }
}

async function endRecoveryWeek() {
  try { await api("DELETE", "/v1/gym/recovery-week"); await refreshCore(); closeSheet(); coachSay("Recovery week ended. Back to your normal plan."); }
  catch (e) { toast(e.message, true); }
}

function greetExtras() {
  const wk = S.today.weekly;
  if (wk && store.get("wk_seen") !== wk.week_start) {
    store.set("wk_seen", wk.week_start);
    coachSay(`&#128260; <b>Weekly upgrade done.</b> ${wk.progress} moved up, ${wk.hold} held, ${wk.ease_back} eased back${wk.paused ? `, ${wk.paused} paused` : ""}.
      <br><button class="btn small" data-act="menu-weekly">See what changed</button>`);
  }
  const rw = S.today.recovery_week;
  if (rw && rw.suggested && store.get("rw_skip") !== weekKey(S.today.date)) {
    coachSay(`You've been training for a few weeks. Want an easy <b>recovery week</b>? Lift as light as you like, nothing is judged and your streak is safe. Only if you want it.
      <br><button class="btn small" data-act="recovery-week-start">Start recovery week</button> <button class="btn secondary small" data-act="recovery-week-skip">Not now</button>`);
  }
  const rc = S.today.rest_credits;
  if (rc && S.today.status !== "paused" && rc.suggestion && rc.suggestion.cover.length) {
    const sg = rc.suggestion;
    coachSay(`&#127903; You skipped <b>${esc(dayList(rc.missed))}</b>. You have ${plural(rc.balance, "rest-day credit", "rest-day credits")}.
      ${sg.left.length ? `A credit covers the oldest day (${esc(dayList(sg.cover))}); ${esc(dayList(sg.left))} will count as missed.` : "Use them to keep your streak and your weekly plan unchanged?"}
      <br><button class="btn small" data-act="credits-use" data-days="${sg.cover.join(",")}">Use ${plural(sg.cover.length, "credit", "credits")}</button> <button class="btn secondary small" data-act="credits-open">See details</button>`);
  } else if (rc && S.today.status !== "paused" && rc.locked && rc.missed.length) {
    coachSay(`&#127903; You skipped ${esc(dayList(rc.missed))}. Your credits are locked after ${rc.block.cap} covered days: ${rc.block.weeks_trained} of ${rc.block.weeks_needed} full training weeks done.`);
  }
  const cv = S.today.recovery_cover;
  if (cv) coachSay(`You missed yesterday's <b>${esc(cv.category)}</b> day. One recovery day a week keeps your streak alive.
      <br><button class="btn small" data-act="recovery-cover" data-cat="${cv.category}">Cover yesterday</button>`);
  const waiting = S.plan ? ["push", "pull", "legs"].flatMap((c) => S.plan.days[c]).filter((e) => e.ceiling.awaiting_choice) : [];
  waiting.slice(0, 2).forEach((e) => coachSay(`&#127942; <b>${esc(e.exercise.name)}</b> is ready to level up. Choose a harder exercise or keep it.
      <br><button class="btn small" data-act="milestone" data-id="${e.entry_id}">Choose</button>`));
  const noted = S.plan ? ["push", "pull", "legs"].flatMap((c) => S.plan.days[c]).filter((e) => e.adjust_note) : [];
  noted.forEach((e) => {
    coachSay(`&#128260; <b>${esc(e.exercise.name)}:</b> ${esc(e.adjust_note)}`);
    api("POST", `/v1/gym/plan/${e.entry_id}/ack`).catch(() => {});
    e.adjust_note = null;
  });
}

async function sendChat(ev) {
  ev.preventDefault();
  const input = $("chat-in"); const text = input.value.trim();
  if (!text || S.busy) return;
  input.value = "";
  S.chat.push({ who: "me", text }); S.busy = true; renderThread();
  try { const r = await api("POST", "/v1/chat", { message: text }); S.busy = false; coachSay(esc(r.reply)); }
  catch (e) { S.busy = false; coachSay(esc(e.message)); }
}

function levelChoices(id, sel) {
  return `<div class="choices" id="${id}">${S.meta.levels.map((l) => `<button type="button" class="choice${l.level === sel ? " on" : ""}" data-act="pick" data-val="${l.level}"><b>${esc(levelName(l.level))}</b><span class="muted small">${esc(LEVEL_TAG[l.level] || "")}</span><span class="muted small" style="display:block;opacity:.7">${l.exercises_per_day.push} push &middot; ${l.exercises_per_day.pull} pull &middot; ${l.exercises_per_day.legs} legs per session</span></button>`).join("")}</div>`;
}

function planChoices(id, sel) {
  return `<div class="choices" id="${id}">${S.meta.plan_codes.map((c) => `<button type="button" class="choice${c === sel ? " on" : ""}" data-act="pick" data-val="${c}"><b>${esc(PLAN_LABEL[c] || c)}</b></button>`).join("")}</div>`;
}

function renderOnboarding() {
  $("onboard-form").innerHTML = `
    <label for="ob-age">Your age</label>
    <input id="ob-age" type="number" min="1" max="120" inputmode="numeric" placeholder="e.g. 25">
    <label>How long have you been lifting?</label>
    ${levelChoices("ob-level", S.meta.levels[0].level)}
    <label>Training days</label>
    ${planChoices("ob-plan", S.meta.plan_codes[0])}
    <p class="muted small" style="margin-top:14px">Not medical advice. Stop if you feel pain, and check with a doctor if you're unsure. <a href="/terms.html" target="_blank" rel="noopener" style="color:inherit">Read more</a></p>
    <div style="height:10px"></div>
    <button class="btn" type="submit">Build my plan</button>`;
}

const AGE_MSG = "Enter a valid age (a whole number from 1 to 120).";
// Only whole numbers: checked on the typed text, so 25.5, 1e1, -5 or a pasted "abc" are refused, never cut or changed.
function parseAge(text) {
  const t = String(text ?? "").trim();
  if (!/^\d{1,3}$/.test(t)) return null;
  const n = Number(t);
  return n >= 1 && n <= 120 ? n : null;
}
document.addEventListener("keydown", (ev) => {
  if ((ev.target.id === "ob-age" || ev.target.id === "ed-age") && ["e", "E", ".", ",", "+", "-"].includes(ev.key)) ev.preventDefault();
});

function picked(id) { const el = document.querySelector(`#${id} .choice.on`); return el ? el.dataset.val : null; }

async function submitOnboarding(ev) {
  ev.preventDefault();
  const err = $("onboard-err"); err.classList.add("hidden");
  const age = parseAge($("ob-age").value);
  if (age === null) { err.textContent = AGE_MSG; err.classList.remove("hidden"); return; }
  if (inflight.onboard) return;
  inflight.onboard = true;
  const btn = document.querySelector('#onboard-form button[type="submit"]');
  if (btn) btn.disabled = true;
  try {
    await api("POST", "/v1/gym/onboarding", { age, level: picked("ob-level"), plan_code: picked("ob-plan") });
    store.set("tour_pending", "1");
    await route();
  } catch (e) { err.textContent = e.message; err.classList.remove("hidden"); }
  finally { inflight.onboard = false; if (btn) btn.disabled = false; }
}

function setPanel(title, html, back) { openSheet(`<h1 class="panel-title">${title}</h1>${html}`, back); }

function showPanel(name) {
  S.panel = name;
  ({ dashboard: renderDashboard, today: renderToday, library: renderLibrary, settings: renderSettings, people: renderPeople }[name] || renderToday)();
}

function openToday() { showPanel("today"); }

function streakChip() {
  const s = S.streak; if (!s) return "";
  const unit = s.unit === "days" ? "day" : "week";
  return `<span class="chip accent">&#128293; ${s.current} ${unit}${s.current === 1 ? "" : "s"}</span>`;
}

// One target per set. Plans from the per-set weekly update carry `set_targets` (reps and kg for each set); older
// entries only have the single `target_reps` and `working_weight_kg`, which every set then shares.
function setTargets(e) {
  const t = Array.isArray(e.set_targets) && e.set_targets.length ? e.set_targets : null;
  return Array.from({ length: e.sets }, (_, i) => {
    const s = t ? (t[i] || t[t.length - 1]) : null;
    return s ? { reps: s.target_reps, weight: s.target_weight_kg } : { reps: e.target_reps, weight: e.working_weight_kg };
  });
}

function targetText(e) {
  const t = setTargets(e);
  const ex = e.exercise;
  if (!t.every((x) => x.reps === t[0].reps && x.weight === t[0].weight)) {          // the sets differ: show each one
    return t.map((x) => `${x.reps}&times;${x.weight === null || x.weight === undefined ? "-" : fmt(x.weight)}`).join(" / ") + " kg";
  }
  const w = t[0].weight;
  let load = "";
  if (ex.is_assisted) load = w === null ? "" : ` &middot; ${fmt(w)} kg assistance`;
  else if (w !== null && w !== undefined) load = w > 0 ? ` &middot; ${fmt(w)} kg` : " &middot; bodyweight";
  return `${e.sets} &times; ${t[0].reps}${load}`;
}

function exerciseCard(e, i) {
  const ex = e.exercise;
  const done = (e.logged_today || []).length;
  const full = done >= e.sets;
  return `<div class="ex${full ? " finished" : ""}" data-act="pl-start" data-idx="${i}" role="button" tabindex="0">
    ${ex.gif_url ? `<img src="${esc(asset(ex.gif_url))}" alt="" loading="lazy">` : `<div class="thumb"></div>`}
    <div class="grow"><div class="name">${esc(ex.name)}</div>
    <div class="muted small">${esc(cap(ex.muscle_group))} &middot; ${esc(ex.equipment)}</div>
    <div class="small" style="margin-top:4px">${targetText(e)} ${done ? `<span class="chip ok">&#10003; ${done < e.sets ? `${done} of ${e.sets} sets` : `${done} sets`}</span>` : ""}${e.week ? ` <span class="chip">${e.week.expected === 0 ? "excused this week" : `${e.week.sessions_done}/${e.week.expected} this week`}</span>` : ""}${e.locked ? ` <span class="chip">&#128274; fixed</span>` : ""}</div></div>
    ${full ? `<span class="exdone" aria-label="Done">&#10003;</span>` : `<button class="btn secondary small exswap" data-act="card-swap" data-id="${e.entry_id}">&#8644; Swap</button>`}</div>`;
}

function renderToday() {
  const t = S.today;
  const d = new Date(t.date + "T00:00:00");
  const head = `<div class="top"><div class="muted small">${esc(t.weekday)}, ${d.toLocaleDateString(undefined, { day: "numeric", month: "long" })} &middot; ${esc(levelName(S.profile.level))} level</div>${streakChip()}</div>`;
  let body = "";
  const list = () => t.exercises.map((e, i) => exerciseCard(e, i)).join("");
  if (t.status === "lift") {
    body = `<div class="hero"><h1>${esc(cap(t.category))} day</h1><div class="muted">${t.progress && t.progress.done ? `${t.progress.done} of ${t.exercises.length} exercises done. Pick up where you left off.` : `${t.exercises.length} exercises, guided one at a time.`}</div></div><button class="btn" data-act="pl-start">${t.progress && t.progress.done ? "Continue workout" : "Start workout"}</button><div style="height:12px"></div>${list()}`;
    if (t.recovery_available) body += `<button class="btn secondary" data-act="recovery">Take a recovery day instead</button>`;
  } else if (t.status === "paused") {
    body = `<div class="hero"><h1>Plan paused</h1><div class="muted">Reason: ${esc(t.pause.reason)}. Day ${t.pause.days} of your break. ${breakStreakLine(t.pause)} Nothing is counted against you in your weekly plan.</div></div>
      <button class="btn" data-act="break-train">End break and start workout</button><div style="height:8px"></div><button class="btn secondary" data-act="resume">Resume training</button><p class="muted small" style="margin-top:10px">When you come back, your weights ease back a little if you were away for 2 weeks or more.</p>`;
  } else if (t.status === "rest_credit") {
    body = `<div class="hero"><h1>Day off</h1><div class="muted">A rest-day credit covers today. Your streak is safe and today does not affect your weekly plan.</div></div>
      <button class="btn secondary" data-act="credits-today-release">&#8617; Cancel and train instead</button>`;
  } else if (t.status === "done") {
    body = `<div class="hero"><h1>Nice work</h1><div class="muted">${esc(cap(t.category))} day is in the books. Rest up.</div></div><button class="btn" data-act="pl-start">Train again</button><div style="height:12px"></div>${list()}`;
  } else {
    const msg = t.status === "recovery_done" ? "Recovery day logged." : "Rest day.";
    body = `<div class="hero"><h1>${msg}</h1><div class="muted">Your next workout: <b>${esc(cap(t.next_category))} day</b>.</div></div>`;
    if (S.showExtra) body += `<button class="btn" data-act="pl-start">Start workout</button><div style="height:8px"></div><button class="btn secondary" data-act="rest-again">&#8617; Never mind, it's a rest day</button><div style="height:12px"></div>` + list();
    else body += `<button class="btn secondary" data-act="train-anyway">Train ${esc(t.next_category)} anyway</button>`;
    if (t.recovery_available) body += `<div style="height:10px"></div><button class="btn secondary" data-act="recovery">Log a recovery day</button>`;
  }
  if (t.status !== "paused" && t.rest_credits && t.rest_credits.balance > 0) body += `<div style="height:12px"></div><button class="btn secondary" data-act="credits-open">&#127903; Take a day off (${plural(t.rest_credits.balance, "credit", "credits")})</button>`;
  if (t.status !== "paused") body += `<div style="height:12px"></div><button class="btn secondary" data-act="add-ex">+ Add exercise</button>`;
  if (S.gps && t.status !== "paused") body += `<div style="height:8px"></div><button class="btn secondary" data-act="gps-open">&#127939; Run, walk or cycle</button>`;
  setPanel("What to do today", head + body);
}

const prText = (p) => (p.is_assisted ? `${fmt(p.weight_kg)} kg assist &times; ${p.reps}` : p.weight_kg > 0 ? `${fmt(p.weight_kg)} kg &times; ${p.reps}` : `Bodyweight &times; ${p.reps}`);

function heatLevel(sets) { return sets === 0 ? 0 : sets <= 6 ? 1 : sets <= 12 ? 2 : sets <= 18 ? 3 : 4; }

function drawDashboard() {
  const d = S.dash, box = $("dash"); if (!box) return;
  const unit = d.streak.unit === "days" ? "day" : "week";
  const plural = (n) => (n === 1 ? "" : "s");
  const cols = Math.ceil(d.heatmap.length / 7);               // the first block is the sign-up day, then one block per day
  const cells = d.heatmap.map((c) => c.future
    ? `<span class="hm fut${c.credit ? " cr" : ""}" title="${esc(c.date)}: ${c.credit ? "day off (rest-day credit)" : "still to come"}"></span>`
    : `<span class="hm l${heatLevel(c.sets)}${c.credit && !c.sets ? " cr" : c.recovery || (c.activity && !c.sets) ? " rec" : ""}" title="${esc(c.date)}: ${c.sets} sets${c.recovery ? " (recovery day)" : ""}${c.activity ? " (run, walk or cycle)" : ""}"></span>`).join("");
  box.innerHTML = `
    <div class="stats3">
      <div class="card"><div class="big">${d.streak.current}</div><div class="muted small">Current streak (${unit}${plural(d.streak.current)})</div></div>
      <div class="card"><div class="big">${d.streak.best}</div><div class="muted small">Best streak (${unit}${plural(d.streak.best)})</div></div>
      <div class="card"><div class="big">${d.days_using_app}</div><div class="muted small">Day${plural(d.days_using_app)} with the app</div></div>
    </div>
    <h2>Activity</h2>
    <div class="card"><div class="heat" style="grid-template-columns:repeat(${cols},1fr)">${cells}</div>
      <div class="legend muted small">Less <span class="hm l0"></span><span class="hm l1"></span><span class="hm l2"></span><span class="hm l3"></span><span class="hm l4"></span> More <span class="hm rec"></span> Recovery or run, walk, cycle <span class="hm cr"></span> Day off (credit)</div></div>
    ${S.gps ? `<button class="btn secondary" data-act="gps-list" style="margin:12px 0">&#127939; Runs, walks and cycles</button>` : ""}
    <h2>Personal records</h2>
    ${d.personal_records.length ? d.personal_records.map((p) => `<div class="card row"><div class="grow"><div class="name">${esc(p.name)}</div><div class="muted small">${esc(p.date)} &middot; ${esc(cap(p.muscle_group))}</div></div><b>${prText(p)}</b></div>`).join("") : `<div class="card muted small">Log a workout to set your first record.</div>`}`;
}

async function renderDashboard() {
  setPanel("Dashboard", `<div id="dash" class="muted small">Loading...</div>`);
  try { S.dash = await api("GET", "/v1/gym/dashboard"); drawDashboard(); }
  catch (e) { const b = $("dash"); if (b) b.textContent = e.message; }
}

// Water: the new number shows at once and the taps are sent one request at a time. The + and - buttons send "add one" /
// "take one away", so two screens add up instead of one overwriting the other; the server answers with the real total.
const waterQ = { abs: null, delta: 0, running: false, known: null };
function addWater(d) {
  S.water = { ...S.water, glasses: Math.max(0, Math.min(30, S.water.glasses + d)) }; renderDock();
  waterQ.delta += d; kickWater();
}
function setWater(n) {                                       // tapping a cup: "I have had this many"
  n = Math.max(0, Math.min(30, n));
  S.water = { ...S.water, glasses: n }; renderDock();
  waterQ.abs = n; waterQ.delta = 0; kickWater();
}
async function kickWater() {
  if (waterQ.running) return;
  waterQ.running = true;
  try {
    while (waterQ.abs !== null || waterQ.delta !== 0) {
      let r;
      if (waterQ.abs !== null) {
        const v = waterQ.abs; waterQ.abs = null;
        r = await api("PUT", "/v1/gym/water", { glasses: v });
      } else {
        const d = waterQ.delta; waterQ.delta = 0;
        r = await api("POST", "/v1/gym/water/add", { delta: d });
        if (waterQ.known !== null && r.before !== waterQ.known)      // another screen had added glasses meanwhile
          toast(`You had already logged ${r.before} glass${r.before === 1 ? "" : "es"} on another screen. Now ${r.glasses}.`);
      }
      waterQ.known = r.glasses;
      if (waterQ.abs === null && waterQ.delta === 0) { S.water = r; renderDock(); }
    }
  } catch (e) {
    waterQ.abs = null; waterQ.delta = 0;
    toast(e.message, true);
    try { S.water = await api("GET", "/v1/gym/water"); waterQ.known = S.water.glasses; renderDock(); } catch { /* the next load corrects it */ }
  } finally { waterQ.running = false; }
}

function exerciseDetail(ex) {
  return `${ex.gif_url ? `<img class="gif" src="${esc(asset(ex.gif_url))}" alt="${esc(ex.name)}">` : ""}
    <div class="row wrap" style="margin-bottom:6px"><span class="chip">${esc(cap(ex.muscle_group))}</span><span class="chip">${esc(ex.equipment)}</span><span class="chip">${esc(levelName(ex.level))}</span>${ex.is_curated ? `<span class="chip accent">Recommended</span>` : ""}</div>
    ${ex.steps.length ? `<ol class="steps">${ex.steps.map((x) => `<li>${esc(x)}</li>`).join("")}</ol>` : ""}`;
}

function openMilestone(m, id) {
  const sug = m.suggestions.map((x) => `<div class="ex"><img src="${esc(asset(x.gif_url))}" alt="" loading="lazy"><div class="grow"><div class="name">${esc(x.name)}</div><div class="muted small">${esc(levelName(x.level))} &middot; ${esc(x.equipment)}</div></div><button class="btn small" data-act="do-swap" data-id="${id}" data-ex="${x.exercise_id}">Swap</button></div>`).join("");
  coachSay(`&#127942; <b>Milestone!</b> ${esc(m.message)}`);
  openSheet(`<div class="hero"><h1>&#127942; Milestone!</h1><div>${esc(m.message)}</div></div>
    ${m.suggestions.length ? `<h3 style="margin-bottom:10px">Move to a harder exercise</h3>${sug}` : ""}
    ${m.next_level ? `<button class="btn" data-act="level-up" data-level="${m.next_level}">Unlock ${esc(levelName(m.next_level))} level</button><div style="height:8px"></div>` : ""}
    <button class="btn secondary" data-act="keep-going" data-id="${id}">Keep this exercise</button>`);
}

const LEVEL_ORDER = ["easy", "medium", "hard", "pro"];
const levelHigher = (l) => LEVEL_ORDER.indexOf(l) > LEVEL_ORDER.indexOf(S.profile.level);
const levelBadges = (x) => `<span class="chip lv">${esc(levelName(x.level))}</span>`;
const higherNote = (x) => (levelHigher(x.level) ? `<div class="tag">Higher level, you can also do it</div>` : "");
const levelChips = (id, selected) => `<div class="addf" id="${id}"><button class="chip${selected.length ? "" : " accent"}" data-act="lv-pick" data-grp="${id.slice(0, -3)}" data-lv="">All levels</button>${S.meta.levels.map((l) => `<button class="chip${selected.includes(l.level) ? " accent" : ""}" data-act="lv-pick" data-grp="${id.slice(0, -3)}" data-lv="${l.level}">${esc(levelName(l.level))}</button>`).join("")}</div>`;

function swapRow(id, x, why) {
  return `<div class="ex addrow"><img src="${esc(asset(x.gif_url))}" alt="" loading="lazy"><div class="grow"><div class="name">${esc(x.name)} ${levelBadges(x)}</div>
    <div class="muted small">${esc(x.equipment)} ${x.start_weight_kg !== null && x.start_weight_kg !== undefined ? "&middot; start " + fmt(x.start_weight_kg) + " kg" : ""}</div>
    ${why ? `<div class="why">&#9733; ${esc(why)}</div>` : x.is_curated ? `<div class="why">&#9733; Recommended</div>` : ""}${higherNote(x)}</div>
    <button class="btn small" data-act="do-swap" data-id="${id}" data-ex="${x.exercise_id}">Use</button></div>`;
}

async function openSwap(id, back = null) {
  const e = S.entries[id];
  let sg;
  try { sg = await api("GET", `/v1/gym/plan/${id}/swap-suggestions`); } catch (er) { toast(er.message, true); return; }
  S.sw = { id, q: "", curated: "", levels: [e.exercise.level], items: [], total: 0, offset: 0, token: 0, muscle: sg.muscle_group };
  const best = sg.keep_current
    ? `<div class="addsec">Best for you</div><div class="ex addrow finished"><img src="${esc(asset(sg.current.gif_url))}" alt="" loading="lazy"><div class="grow"><div class="name">${esc(sg.current.name)} ${levelBadges(sg.current)}</div>
        <div class="muted small">${esc(sg.current.equipment)}</div><div class="why">&#9733; ${esc(sg.current.reason)}</div></div>
        <button class="btn small secondary" data-act="close-sheet">Keep it</button></div>`
    : `<div class="addsec">Best for you</div><div class="muted small">Same ${esc(sg.muscle_group)} muscle, same ${esc(levelName(sg.level))} level.</div>${sg.suggested.map((x) => swapRow(id, x, x.reason)).join("")}`;
  openSheet(`<h1 class="panel-title">Swap ${esc(e.exercise.name)}</h1>
    <div class="muted small">It trains ${esc(sg.muscle_group)}, ${esc(levelName(e.exercise.level))} level. Pick a replacement that hits the same muscle.</div>
    ${best}
    <div class="addsec" id="sw-head">Other ${esc(sg.muscle_group)} exercises</div>
    <div class="row" style="margin:8px 0"><input id="sw-q" placeholder="Search..."><button class="btn small" data-act="swap-search">Search</button></div>
    ${levelChips("sw-lv", S.sw.levels)}
    <label style="margin-top:8px"><input type="checkbox" id="sw-staples" style="width:auto"> Recommended exercises only</label>
    <div id="sw-list" style="margin-top:8px"></div>`, back || (P.open ? "pl" : "panel"));
  swapList(true);
}

async function swapList(reset) {
  const W = S.sw, token = (W.token += 1);
  if (reset) { W.items = []; W.offset = 0; }
  const qs = new URLSearchParams({ limit: "30", offset: String(W.offset) });
  if (W.q) qs.set("q", W.q); if (W.curated) qs.set("curated", W.curated); if (W.levels.length) qs.set("levels", W.levels.join(","));
  try {
    const r = await api("GET", `/v1/gym/plan/${W.id}/alternatives?${qs}`);
    if (token !== W.token || !$("sw-list")) return;
    W.total = r.total; W.items = W.items.concat(r.items); W.offset = W.items.length;
    $("sw-head").textContent = `Other ${W.muscle} exercises (${W.total})`;
    $("sw-list").innerHTML = (W.items.map((x) => swapRow(W.id, x)).join("") || `<p class="muted">No other exercises match these filters.</p>`) +
      (W.items.length < W.total ? `<button class="btn secondary" data-act="sw-more">Load more</button>` : "");
  } catch (er) { toast(er.message, true); }
}

const EQUIPMENT = ["barbell", "body weight", "cable", "dumbbell", "ez bar", "kettlebell", "machine", "resistance band", "smith machine", "trap bar", "other"];
const equipLabel = (q) => (q === "ez bar" ? "EZ bar" : cap(q));

function addRow(x, why) {
  return `<div class="ex addrow"><img src="${esc(asset(x.gif_url))}" alt="" loading="lazy"><div class="grow"><div class="name">${esc(x.name)} ${levelBadges(x)}</div>
    <div class="muted small">${esc(cap(x.muscle_group))} &middot; ${esc(x.equipment)}${x.start_weight_kg !== null && x.start_weight_kg !== undefined ? " &middot; start " + fmt(x.start_weight_kg) + " kg" : ""}</div>
    ${why ? `<div class="why">&#9733; ${esc(why)}</div>` : x.is_curated ? `<div class="why">&#9733; Recommended</div>` : ""}${higherNote(x)}</div>
    <button class="btn small" data-act="do-add" data-ex="${x.exercise_id}">+ Add</button></div>`;
}

function drawAddSheet() {
  const A = S.add, muscles = S.meta.muscle_groups[A.cat] || [];
  openSheet(`<h1 class="panel-title">Add exercise</h1>
    <div class="muted small">Pick any exercise from the full library. It joins your ${esc(A.cat)} day and starts at 3 sets of ${S.meta.rep_range[0]} reps.</div>
    <div class="addf" id="add-day">${["push", "pull", "legs"].map((c) => `<button class="chip${A.cat === c ? " accent" : ""}" data-act="add-day" data-cat="${c}">${cap(c)}</button>`).join("")}</div>
    <div class="row"><select id="add-muscle"><option value="">All ${esc(A.cat)} muscles</option>${muscles.map((m) => `<option value="${m}" ${A.muscle === m ? "selected" : ""}>${cap(m)}</option>`).join("")}</select>
    </div>${levelChips("add-lv", A.levels)}
    <select id="add-equip" style="margin-top:8px"><option value="">All equipment</option>${EQUIPMENT.map((q) => `<option value="${q}" ${A.equip === q ? "selected" : ""}>${equipLabel(q)}</option>`).join("")}</select>
    <input id="add-q" placeholder="Search by name" value="${esc(A.q)}" style="margin-top:8px">
    <div id="add-sug"></div><div id="add-list"></div>`, P.open ? "pl" : "panel");
}

function drawAddResults() {
  const A = S.add, sug = $("add-sug"), box = $("add-list"); if (!sug || !box) return;
  sug.innerHTML = A.sug.length ? `<div class="addsec">Best for you</div>${A.sug.map((x) => addRow(x, x.reason)).join("")}` : "";
  box.innerHTML = `<div class="addsec">All matching exercises (${A.total})</div>` + (A.items.map((x) => addRow(x)).join("") || `<p class="muted">No exercises match these filters.</p>`) +
    (A.items.length < A.total ? `<button class="btn secondary" data-act="add-more">Load more</button>` : "");
}

async function addSearch(reset) {
  const A = S.add, token = (A.token = (A.token || 0) + 1);
  if (reset) { A.items = []; A.offset = 0; }
  const base = new URLSearchParams(); base.set("category", A.cat);
  if (A.muscle) base.set("muscle_group", A.muscle);
  if (A.equip) base.set("equipment", A.equip);
  const sugQs = new URLSearchParams(base); if (A.levels.length) sugQs.set("levels", A.levels.join(","));
  if (A.levels.length) base.set("levels", A.levels.join(","));
  const qs = new URLSearchParams(base); qs.set("limit", "30"); qs.set("offset", String(A.offset)); qs.set("not_in_plan", "true"); if (A.q) qs.set("q", A.q);
  try {
    const [r, sg] = await Promise.all([api("GET", `/v1/gym/exercises?${qs}`), reset ? api("GET", `/v1/gym/exercises/suggested?${sugQs}`) : Promise.resolve(null)]);
    if (token !== A.token) return;
    A.total = r.total; A.items = A.items.concat(r.items); A.offset = A.items.length;
    if (sg) A.sug = A.q ? [] : sg.suggested;
    drawAddResults();
  } catch (e) { toast(e.message, true); }
}

function openAdd(cat, muscle) {
  const t = S.today || {};
  S.add = { cat: cat || t.category || t.next_category || "push", muscle: muscle || "", levels: [S.profile.level], equip: "", q: "", items: [], total: 0, offset: 0, sug: [], token: 0 };
  drawAddSheet(); addSearch(true);
}

async function renderLibrary() {
  const L = S.lib;
  setPanel("Exercise library", `<div class="muted small" style="margin-bottom:12px">All 1,275 exercises with video.</div>
    <input id="lib-q" placeholder="Search by name, muscle or equipment" value="${esc(L.q)}">
    <div class="row" style="margin-top:8px"><select id="lib-muscle"><option value="">All muscles</option>${Object.values(S.meta.muscle_groups).flat().map((m) => `<option value="${m}" ${L.muscle === m ? "selected" : ""}>${cap(m)}</option>`).join("")}</select>
    <select id="lib-level"><option value="">All levels</option>${S.meta.levels.map((l) => `<option value="${l.level}" ${L.level === l.level ? "selected" : ""}>${esc(levelName(l.level))}</option>`).join("")}</select></div>
    <select id="lib-cur" style="margin-top:8px"><option value="">Recommended and all others</option><option value="true" ${L.curated === "true" ? "selected" : ""}>Recommended only</option><option value="false" ${L.curated === "false" ? "selected" : ""}>Others only</option></select>
    <div id="lib-list" style="margin-top:14px"></div>`);
  if (!L.items.length) await libSearch(true); else drawLibrary();
}

function drawLibrary() {
  const L = S.lib, box = $("lib-list"); if (!box) return;
  if (L.total === 0) { box.innerHTML = `<div class="muted small" style="margin-bottom:8px">0 results</div><p class="muted">No matches. Try a different name, muscle or equipment.</p>`; return; }
  box.innerHTML = `<div class="muted small" style="margin-bottom:8px">${L.total} results</div>` + L.items.map((ex) => `<button class="ex" data-act="open-lib" data-ex="${ex.exercise_id}"><img src="${esc(asset(ex.gif_url))}" alt="" loading="lazy"><div class="grow"><div class="name">${esc(ex.name)}</div><div class="muted small">${esc(cap(ex.muscle_group))} &middot; ${esc(ex.equipment)} &middot; ${esc(levelName(ex.level))}</div></div></button>`).join("") +
    (L.items.length < L.total ? `<button class="btn secondary" data-act="lib-more">Load more</button>` : "");
}

let libSeq = 0;
async function libSearch(reset) {
  const L = S.lib;
  const mine = ++libSeq;                                       // only the newest search may draw its answer
  if (reset) { L.items = []; L.offset = 0; }
  const qs = new URLSearchParams({ limit: "30", offset: String(L.offset) });
  if (L.q) qs.set("q", L.q); if (L.muscle) qs.set("muscle_group", L.muscle); if (L.level) qs.set("level", L.level); if (L.curated) qs.set("curated", L.curated);
  try {
    const r = await api("GET", `/v1/gym/exercises?${qs}`);
    if (mine !== libSeq) return;
    L.total = r.total; L.items = L.items.concat(r.items); L.offset = L.items.length;
    drawLibrary();
  } catch (e) { toast(e.message, true); }
}

const TREND = { growth: ["\u25B2", "Growth"], decline: ["\u25BC", "Decline"], normal: ["\u25AC", "Normal"], new: ["\u25CF", "Getting started"] };
const pct = (v) => (v === null || v === undefined ? "" : `${v > 0 ? "+" : ""}${v}%`);
const trendBadge = (status, change) => `<span class="tr ${status}">${TREND[status][0]} ${status === "new" ? "New" : TREND[status][1]}${change === null || change === undefined ? "" : " " + pct(change)}</span>`;

// ---------------------------------------------------------------- Feature Tour (What We Give)
const TOUR_PAGES = [
  {
    tag: "Personalized Plan",
    badge: "Step 1 of 5",
    title: "Tailored to Your Level",
    subtitle: "Everything you need for a focused session.",
    items: [
      {
        icon: "&#127919;",
        title: "Your Starting Level",
        desc: "Exercises matched to your exact experience from day one."
      },
      {
        icon: "&#128260;",
        title: "1-Tap Exercise Swap",
        desc: "Equipment taken? Swap to the same muscle group instantly."
      },
      {
        icon: "&#127941;",
        title: "Automatic Records",
        desc: "Automatically saves your heaviest weights and top reps."
      },
      {
        icon: "&#128167;",
        title: "Quick Water Counter",
        desc: "Log your hydration with one tap between sets."
      }
    ]
  },
  {
    tag: "Dynamic Progress",
    badge: "Step 2 of 5",
    title: "Smart Adaptive Targets",
    subtitle: "No notebooks or guesswork—powered by your real lifting.",
    items: [
      {
        icon: "&#129504;",
        title: "Never Forget a Weight",
        desc: "Remembers every set, weight, and rep you have ever logged."
      },
      {
        icon: "&#128200;",
        title: "Dynamic Weekly Targets",
        desc: "Automatically adjusts up or eases back based on real growth."
      },
      {
        icon: "&#9889;",
        title: "Pure Performance Data",
        desc: "Zero guessing; calculated directly from your workouts."
      }
    ]
  },
  {
    tag: "Instant Sharing",
    badge: "Step 3 of 5",
    title: "Share with Anyone",
    subtitle: "No accounts, passwords, or downloads required for them.",
    items: [
      {
        icon: "&#128279;",
        title: "1-Click Private Link",
        desc: "Share via text or WhatsApp; opens immediately."
      },
      {
        icon: "&#128203;",
        title: "Coaches & Students",
        desc: "Send customized routines straight to your students."
      },
      {
        icon: "&#128106;",
        title: "Parents & Children",
        desc: "Help family build safe, healthy habits early."
      },
      {
        icon: "&#129309;",
        title: "Gym Partners",
        desc: "Train together and stay accountable every week."
      }
    ]
  },
  {
    tag: "Life & Balance",
    badge: "Step 4 of 5",
    title: "Training Built for Real Life",
    subtitle: "Stay consistent, protect your streak, and lift safely.",
    items: [
      {
        icon: "&#128172;",
        title: "Clear Explanations",
        desc: "Simple reasons why weights went up or eased back."
      },
      {
        icon: "&#127903;",
        title: "Earn Rest Credits",
        desc: "Workout on off-days to protect busy days later."
      },
      {
        icon: "&#127796;",
        title: "Guilt-Free Breaks",
        desc: "Sick or on holiday? Pause with zero streak penalty."
      },
      {
        icon: "&#129496;",
        title: "Joint Recovery",
        desc: "Built-in recovery days and mobility deload weeks."
      },
      {
        icon: "&#128692;",
        title: "GPS Outdoor Tracking",
        desc: "Track outdoor runs, walks, and cycle rides."
      },
      {
        icon: "&#127909;",
        title: "1,275+ Video Demos",
        desc: "Fast, clear form videos for every exercise."
      }
    ]
  },
  {
    tag: "Coming Soon",
    badge: "Step 5 of 5",
    title: "Exciting New Features",
    subtitle: "Advanced tools arriving soon to level up your training.",
    items: [
      {
        icon: "&#128229;",
        title: "Custom Plan Import",
        desc: "Import plans from your coach, Excel, or AI."
      },
      {
        icon: "&#128202;",
        title: "Excel Data Export",
        desc: "Download your full history to analyze anytime."
      },
      {
        icon: "&#129302;",
        title: "In-App AI Chatbot",
        desc: "Update exercises and plans with a single text prompt."
      },
      {
        icon: "&#127793;",
        title: "Daily Habit Builder",
        desc: "Tools to quit smoking, drinking, and fix sleep."
      }
    ]
  }
];

let tourStep = 0;
let tourShown = false;               // the tour already opened in this page load

function openTour(step = 0) {
  tourStep = Math.max(0, Math.min(step, TOUR_PAGES.length - 1));
  renderTour();
  const m = $("tour-modal");
  if (m) m.classList.remove("hidden");
}

function closeTour() {
  const m = $("tour-modal");
  if (m) m.classList.add("hidden");
}

function renderTour() {
  const p = TOUR_PAGES[tourStep];
  const pills = $("tour-pills");
  if (pills) {
    pills.innerHTML = TOUR_PAGES.map((_, i) => `<span class="tour-pill${i === tourStep ? " on" : i < tourStep ? " done" : ""}"></span>`).join("");
  }
  const badge = $("tour-badge");
  if (badge) badge.textContent = p.badge;

  const prevBtn = $("tour-prev");
  if (prevBtn) prevBtn.classList.toggle("hidden", tourStep === 0);

  const nextBtn = $("tour-next");
  if (nextBtn) {
    const isLast = tourStep === TOUR_PAGES.length - 1;
    nextBtn.innerHTML = isLast ? "Start my workout" : "Next &rsaquo;";
    nextBtn.classList.toggle("finish", isLast);
  }

  const body = $("tour-body");
  if (body) {
    body.innerHTML = `
      <div class="tour-slide-anim">
        <div class="tour-hero">
          <span class="tour-hero-tag">${esc(p.tag)}</span>
          <h2 class="tour-title">${esc(p.title)}</h2>
          <p class="tour-subtitle">${esc(p.subtitle)}</p>
        </div>
        <div class="tour-list">
          ${p.items.map((it) => `
            <div class="tour-item">
              <div class="tour-item-icon">${it.icon}</div>
              <div class="tour-item-content">
                <div class="tour-item-title">${esc(it.title)}</div>
                <div class="tour-item-desc">${esc(it.desc)}</div>
              </div>
            </div>`).join("")}
        </div>
      </div>`;
    body.scrollTop = 0;
  }
}

function nextTour() {
  if (tourStep < TOUR_PAGES.length - 1) {
    tourStep++;
    renderTour();
  } else {
    closeTour();
    coachSay("&#127881; Tour finished. When you are ready, tap <b>Today's plan</b> to see your workout and start it.");
  }
}

function prevTour() {
  if (tourStep > 0) {
    tourStep--;
    renderTour();
  }
}

const menuRow = (act, icon, title, sub, extra = "") => `<button class="mrow${extra}" data-act="${act}"><span class="mi">${icon}</span><span class="grow"><b>${title}</b><span class="muted small" style="display:block">${sub}</span></span><span class="muted">&rsaquo;</span></button>`;

function renderSettings() {
  const p = S.profile;
  setPanel("Settings", `<div class="profile-card"><div class="p-av">${esc(((store.get("em") || "G")[0] || "G").toUpperCase())}</div>
      <div class="grow"><b class="p-mail">${esc(store.get("em") || "Your account")}</b>
      <div class="row wrap" style="margin-top:6px"><span class="chip accent">${esc(levelName(p.level))}</span><span class="chip">${esc(PLAN_LABEL[p.plan_code])}</span>${p.age ? `<span class="chip">Age ${p.age}</span>` : ""}</div></div></div>
    <div class="menu">
      ${menuRow("menu-tour", "&#127915;", "Feature tour", "Explore everything the app can do for you")}
      ${menuRow("edit-profile", "&#9998;&#65039;", "Edit profile", "Age, level and training days")}
      ${menuRow("menu-analysis", "&#128200;", "Progress analysis", "Growth, decline and normal for every exercise")}
      ${menuRow("menu-weekly", "&#128260;", "Weekly upgrades", "What moved up, held or eased back each week")}
      ${menuRow("menu-records", "&#127941;", "Personal records", "Your best set on every exercise")}
      ${menuRow("menu-activity", "&#128467;&#65039;", "Activity log", "Every workout you have logged")}
      <a class="mrow" href="/privacy.html" target="_blank" rel="noopener"><span class="mi">&#128196;</span><span class="grow"><b>Privacy, terms and health notice</b><span class="muted small" style="display:block">How we use your data and the rules</span></span><span class="muted">&rsaquo;</span></a>
      ${menuRow("sign-out", "&#128682;", "Sign out", "Log out of this device")}
      ${p.is_managed ? "" : menuRow("logout-all-ask", "&#128274;", "Sign out on all devices", "End every session, including lost phones")}
      ${p.is_managed ? "" : menuRow("delete-account", "&#128465;&#65039;", "Delete my account", "Permanently remove your data", " danger")}
    </div>`);
}

const DEC = {
  progress: ["&#9650;", "Moved up", "growth"], hold: ["&#9644;", "Held", "normal"], ease_back: ["&#9660;", "Eased back", "decline"],
  empty_hold: ["&#9644;", "No sessions", "normal"], empty_ease: ["&#9660;", "Eased back", "decline"],
  excused: ["&#127903;", "Excused (credit)", "new"], paused: ["&#9208;", "Paused", "new"], locked: ["&#128274;", "Kept fixed", "new"], recovery_week: ["&#129496;", "Recovery week", "new"],
};

function changeText(it) {
  const parts = [];
  if (it.old_target_reps !== it.new_target_reps) parts.push(`${it.old_target_reps} &rarr; ${it.new_target_reps} reps`);
  if (it.new_weight_kg !== null && it.old_weight_kg !== it.new_weight_kg) parts.push(`${fmt(it.old_weight_kg)} &rarr; ${fmt(it.new_weight_kg)} kg`);
  return parts.join(" &middot; ") || "No change";
}

async function openWeekly() {
  openSheet(`<h1 class="panel-title">Weekly upgrades</h1><p class="muted small">Once a week your plan checks every exercise against what you did. Hit every rep on every planned session and it moves up. Miss a lot and it eases back. Pauses and fixed exercises never change.</p><div id="wk-list" class="muted small">Loading...</div>`, "panel");
  try {
    const r = await api("GET", "/v1/gym/weekly");
    const box = $("wk-list"); if (!box) return;
    box.className = "";
    box.innerHTML = r.weeks.length ? r.weeks.map((w) => {
      const sm = w.summary;
      const when = new Date(w.week_start + "T00:00:00").toLocaleDateString(undefined, { day: "numeric", month: "short" });
      return `<div class="card"><div class="row wrap"><b class="grow">Week of ${esc(when)}</b>
        <span class="tr growth">&#9650; ${sm.progress}</span><span class="tr normal">&#9644; ${sm.hold + sm.empty}</span><span class="tr decline">&#9660; ${sm.ease_back}</span>${sm.paused ? `<span class="tr new">&#9208; ${sm.paused}</span>` : ""}${sm.locked ? `<span class="tr new">&#128274; ${sm.locked}</span>` : ""}${sm.recovery_week ? `<span class="tr new">&#129496; ${sm.recovery_week}</span>` : ""}</div>
        ${w.items.map((it) => { const d = DEC[it.decision] || DEC.hold; return `<div class="arow"><div class="grow"><div class="name">${esc(it.name)}</div>
          <div class="muted small">${changeText(it)} &middot; ${it.sessions_done}/${it.sessions_expected} sessions &middot; ${Math.round(it.adherence_pct)}%</div>
          <div class="muted small">${esc(it.reason)}</div></div><span class="tr ${d[2]}">${d[0]} ${d[1]}</span></div>`; }).join("")}</div>`;
    }).join("") : `<div class="card muted small">No weekly upgrade yet. Your first one runs when your first full week is over.</div>`;
  } catch (e) { const box = $("wk-list"); if (box) box.textContent = e.message; }
}

function breakStreakLine(p) {
  if (["injured", "sick"].includes(p.reason)) return "Your streak is safe.";
  if (p.freezes_streak) return p.protected_days_left > 0 ? `Your streak is safe for ${plural(p.protected_days_left, "more day", "more days")} this month.` : "Today is your last protected day. After that your streak resets if you miss training days.";
  return "Your streak is no longer protected: it resets if you miss training days. Resume training any time.";
}

function personalBreakNote(st) {
  if (!st) return "Progress paused. Your streak is not protected";
  if (st.protected_days_left > 0) return `Streak safe for up to ${plural(st.protected_days_left, "day", "days")} this month`;
  return st.reason || "Progress paused. Your streak is not protected";
}

async function openPause() {
  let st = null;
  try { st = await api("GET", "/v1/gym/break-status"); } catch { /* the sheet still works without the live line */ }
  const personal = personalBreakNote(st);
  openSheet(`<h1 class="panel-title">Take a break</h1><p class="muted small">Pause your plan for any reason. Your weekly progress is paused and nothing counts against you. An injury or illness always keeps your streak safe, for as long as you need. A holiday, a busy spell or something else keeps it safe for up to 7 days a month if you trained 2 full weeks in the last 4. When you come back, your weights ease back if you were away 2 weeks or more.</p>
    ${st && st.used ? `<div class="muted small" style="margin:6px 0">You have used ${plural(st.used, "protected break day", "protected break days")} in the last 30 days.</div>` : ""}
    <label>What's going on?</label>
    <div class="choices" id="pz-reason">${[["injured", "I'm injured", "Your streak stays safe"], ["sick", "I'm sick", "Your streak stays safe"], ["travelling", "Holiday or trip", personal], ["busy", "Life is busy", personal], ["other", "Something else", personal]].map(([v, l, n], i) => `<button type="button" class="choice${i === 0 ? " on" : ""}" data-act="pick" data-val="${v}"><b>${l}</b><span class="muted small">${esc(n)}</span></button>`).join("")}</div>
    <p class="muted small" style="margin-top:12px">If you're injured, check with a doctor or physio before returning to heavy lifting. This only pauses and eases your plan.</p>
    <div style="height:12px"></div><button class="btn" data-act="do-pause">Pause my plan</button>`, "panel");
}

// ---- level-up and "add more" choices: a pop-up with no close button. It returns on every load until it is answered.
const LG = { prompt: null, mode: "main", pick: null, picks: new Set(), loading: false };

async function checkLevelGate() {
  if (!S.today || !S.today.level_prompts) { hideLevelGate(); return; }
  if (LG.loading) return;
  LG.loading = true;
  try {
    const r = await api("GET", "/v1/gym/level-prompts");
    const p = r.prompts[0];
    if (!p) { hideLevelGate(); return; }
    if (!LG.prompt || LG.prompt.id !== p.id) Object.assign(LG, { mode: "main", pick: null, picks: new Set() });
    LG.prompt = p;
    renderLevelGate();
  } catch { /* it is shown again on the next load */ }
  finally { LG.loading = false; }
}

function hideLevelGate() {
  LG.prompt = null;
  const g = document.getElementById("levelgate");
  if (g) { g.classList.add("hidden"); document.getElementById("levelgate-body").innerHTML = ""; }
}

const gymOption = (o, on, act) => `<button class="choice${on ? " on" : ""}" data-act="${act}" data-id="${esc(o.exercise_id)}" aria-pressed="${on ? "true" : "false"}"><b>${esc(o.name)}</b>
  <span class="muted small">${esc(levelName(o.level))} &middot; ${esc(o.equipment || "")}${o.start_weight_kg ? ` &middot; starts at ${fmt(o.start_weight_kg)} kg` : ""}</span></button>`;

function renderLevelGate() {
  const p = LG.prompt, box = $("levelgate-body");
  if (!p) return;
  const need = p.needed || 0;
  if (p.kind === "level_up" && LG.mode === "main") {
    box.innerHTML = `<h1 class="panel-title" id="lg-title">Level up!</h1>
      <p>You reached the top weight on <b>${esc(p.exercise.name)}</b> at ${esc(levelName(p.from_level))}. Choose what comes next. You need to answer before you carry on.</p>
      <div class="card"><b>Keep ${esc(p.exercise.name)}</b>
        <div class="muted small" style="margin:4px 0 10px">Same exercise. ${p.new_ceiling_kg ? `Its weight limits move up to ${fmt(p.new_ceiling_kg)} kg.` : "It has no upper weight limit at this level."}</div>
        <button class="btn" data-act="lg-keep">Keep this exercise</button></div>
      <div class="card"><b>Replace it</b>
        <div class="muted small" style="margin:4px 0 10px">Pick a ${esc(p.to_level_label)} ${esc(p.exercise.muscle_group)} exercise. It starts at its own starting weight.</div>
        <button class="btn secondary" data-act="lg-replace-open">Choose a replacement</button></div>`;
  } else if (p.kind === "level_up") {
    box.innerHTML = `<h1 class="panel-title" id="lg-title">Replace ${esc(p.exercise.name)}</h1>
      <p class="muted small">Pick one ${esc(p.exercise.muscle_group)} exercise at ${esc(p.to_level_label)} or higher.</p>
      <div class="lg-list">${p.options.map((o) => gymOption(o, LG.pick === o.exercise_id, "lg-pick")).join("")}</div>
      <button class="btn" data-act="lg-replace" ${LG.pick ? "" : "disabled"}>Replace with the one I picked</button>
      <button class="btn secondary" data-act="lg-back">Back</button>`;
  } else {
    const day = cap(p.day_category);
    box.innerHTML = `<h1 class="panel-title" id="lg-title">Add ${need} more ${esc(day)} exercise${need === 1 ? "" : "s"}</h1>
      <p>At ${esc(p.to_level_label)}, a ${esc(day)} day has ${p.usual_count} exercises. You have ${p.current_count}. Pick exactly ${need}. You need to do this before you carry on.</p>
      <div class="lg-list">${p.options.map((o) => gymOption(o, LG.picks.has(o.exercise_id), "lg-add-pick")).join("")}</div>
      <div class="muted small" id="lg-count">Picked ${LG.picks.size} of ${need}</div>
      <button class="btn" data-act="lg-add" style="margin-top:10px" ${LG.picks.size === need ? "" : "disabled"}>Add to my ${esc(day)} day</button>`;
  }
  $("levelgate").classList.remove("hidden");
}

async function answerLevel(body) {
  if (inflight.level || !LG.prompt) return;                  // a second tap is ignored until the first request has finished
  inflight.level = true;
  document.querySelectorAll("#levelgate-body button").forEach((b) => { b.disabled = true; });
  try {
    await api("POST", `/v1/gym/level-prompts/${LG.prompt.id}/resolve`, body);
    hideLevelGate();
    toast(body.action === "keep" ? "Kept. Your limits moved up." : body.action === "replace" ? "Replaced." : "Added to your plan.");
    await refreshCore();                                     // shows the next choice, if there is one
  } catch (e) {
    toast(e.message, true);
    renderLevelGate();
    if (e.status === 409 || e.status === 404) refreshCore().catch(() => {});
  } finally { inflight.level = false; }
}

const gymAct = {
  "lg-keep": () => answerLevel({ action: "keep" }),
  "lg-replace-open": () => { LG.mode = "replace"; renderLevelGate(); },
  "lg-back": () => { LG.mode = "main"; LG.pick = null; renderLevelGate(); },
  "lg-pick": (d) => { LG.pick = d.id; renderLevelGate(); },
  "lg-replace": () => { if (LG.pick) answerLevel({ action: "replace", exercise_id: LG.pick }); },
  "lg-add-pick": (d) => {
    const need = (LG.prompt && LG.prompt.needed) || 0;
    if (LG.picks.has(d.id)) LG.picks.delete(d.id); else if (LG.picks.size < need) LG.picks.add(d.id);
    renderLevelGate();
  },
  "lg-add": () => { const need = (LG.prompt && LG.prompt.needed) || 0; if (LG.picks.size === need) answerLevel({ action: "add", exercise_ids: [...LG.picks] }); },
};

function lockedSwapSheet(d, from) {
  openSheet(`<h1 class="panel-title">Swap a fixed exercise?</h1>
    <p>Your previous exercise, <b>${esc(from)}</b>, was kept fixed. The new exercise will update automatically every week.</p>
    <p class="muted small">If you want to keep the new one fixed, tap the lock button on its exercise page in the workout player after the swap.</p>
    <button class="btn" data-act="do-swap" data-id="${esc(d.id)}" data-ex="${esc(d.ex)}" data-confirm="1">Swap</button><div style="height:8px"></div>
    <button class="btn secondary" data-act="close-sheet">Cancel</button>`);
}

// A confirmation in the app's own look (instead of the browser's plain box). Resolves true for the main button.
const dlg = { done: null };
function askConfirm(title, message, okLabel = "OK", cancelLabel = "Cancel") {
  if (dlg.done) dlg.done(false);
  return new Promise((resolve) => {
    $("dialog-body").innerHTML = `<h1 class="panel-title">${esc(title)}</h1><p>${esc(message)}</p>
      <button class="btn danger" data-act="dlg-ok">${esc(okLabel)}</button><div style="height:8px"></div><button class="btn secondary" data-act="dlg-cancel">${esc(cancelLabel)}</button>`;
    $("dialog").classList.remove("hidden");
    dlg.done = (v) => { dlg.done = null; $("dialog").classList.add("hidden"); $("dialog-body").innerHTML = ""; resolve(v); };
  });
}
document.addEventListener("keydown", (ev) => { if (ev.key === "Escape" && dlg.done) dlg.done(false); });

const inflight = {};                                   // an action that is already running ignores further taps until it has finished

async function doPause() {
  if (inflight.pause) return;
  inflight.pause = true;
  const btn = document.querySelector('[data-act="do-pause"]');
  if (btn) btn.disabled = true;
  try {
    const reason = picked("pz-reason");
    const r = await api("POST", "/v1/gym/pause", { reason });
    await refreshCore(); closeSheet();
    coachSay(["injured", "sick"].includes(reason)
      ? "Your plan is paused. Your streak is safe. Take the time you need, and tap <b>Resume training</b> when you're ready. I'll ease your weights back in."
      : `Your weekly progress is paused and nothing counts against you. ${esc((r.protection && r.protection.note) || "")} Tap <b>Resume training</b> when you're back. If you train, the break ends and your unused protected days stay for later.`);
  } catch (e) { toast(e.message, true); }
  finally { inflight.pause = false; if (btn) btn.disabled = false; }
}

async function breakTrain() {
  if (!(await askConfirm("End your break?", "Your break ends and today's workout opens.", "End break and train", "Stay on break"))) return;
  try {
    const r = await api("POST", "/v1/gym/resume");
    await refreshCore(); closeSheet();
    coachSay(`Welcome back! ${r.eased_exercises ? `After ${r.days_paused} days away I eased ${r.eased_exercises} exercises by ${r.ease_pct}% so you can build back up safely.` : "Your plan is unchanged."}`);
    if (S.today && S.today.status === "lift") startPlayer(); else openToday();
  } catch (e) { toast(e.message, true); }
}

async function doResume() {
  try {
    const r = await api("POST", "/v1/gym/resume");
    await refreshCore(); closeSheet();
    coachSay(`Welcome back! ${r.eased_exercises ? `After ${r.days_paused} days away I eased ${r.eased_exercises} exercises by ${r.ease_pct}% so you can build back up safely.` : "Your plan is unchanged."}`);
    greetExtras();
  } catch (e) { toast(e.message, true); }
}

async function openMilestoneFor(id) {
  try { openMilestone(await api("GET", `/v1/gym/plan/${id}/milestone`), id); } catch (e) { toast(e.message, true); }
}

async function toggleLock() {
  const id = P.items[P.idx], e = entryOf(id);
  try {
    const r = await api("PUT", `/v1/gym/plan/${id}/lock`, { locked: !e.locked });
    S.entries[id] = { ...e, locked: r.locked };
    toast(r.locked ? "This exercise is fixed. The weekly check won't change it." : "This exercise will adapt again.");
    renderPlayer();
  } catch (er) { toast(er.message, true); }
}

function openAnalysis() {
  openSheet(`<h1 class="panel-title">Progress analysis</h1><div id="analysis" class="muted small" style="margin-top:10px">Analysing your workouts...</div>`, "panel");
  loadAnalysis();
}

async function openRecords() {
  openSheet(`<h1 class="panel-title">Personal records</h1><div id="rec-list" class="muted small" style="margin-top:10px">Loading...</div>`, "panel");
  try {
    const r = (await api("GET", "/v1/gym/records")).records;
    const box = $("rec-list"); if (!box) return;
    box.className = "";
    box.innerHTML = r.length ? `<div class="muted small" style="margin-bottom:10px">${r.length} exercise${r.length === 1 ? "" : "s"} with a record</div>` + r.map((x) => `<div class="card row"><div class="grow"><div class="name">${esc(x.name)}</div><div class="muted small">${esc(x.date)} &middot; ${esc(cap(x.muscle_group))}</div></div><b>${prText(x)}</b></div>`).join("")
      : `<div class="card muted small">Log a workout to set your first record.</div>`;
  } catch (e) { const box = $("rec-list"); if (box) box.textContent = e.message; }
}

async function openActivity(days = 30) {
  openSheet(`<h1 class="panel-title">Activity log</h1>
    <div class="row wrap" style="margin:10px 0"><button class="chip${days === 30 ? " accent" : ""}" data-act="activity-range" data-days="30">30 days</button><button class="chip${days === 90 ? " accent" : ""}" data-act="activity-range" data-days="90">90 days</button><button class="chip${days === 365 ? " accent" : ""}" data-act="activity-range" data-days="365">1 year</button></div>
    <div id="act-list" class="muted small">Loading...</div>`, "panel");
  try {
    const h = await api("GET", `/v1/gym/history?days=${days}`);
    const box = $("act-list"); if (!box) return;
    box.className = "";
    box.innerHTML = h.days.length ? h.days.map((d) => {
      const when = new Date(d.date + "T00:00:00").toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short", year: "numeric" });
      const sets = d.exercises.reduce((n, e) => n + e.sets.length, 0);
      return `<div class="card"><div class="row"><div class="grow"><b>${esc(when)}</b></div>${d.kind === "recovery" ? `<span class="chip ok">Recovery day</span>` : d.kind === "activity" ? `<span class="chip ok">Run, walk or cycle</span>` : `<span class="chip">${d.exercises.length} exercises &middot; ${sets} sets</span>`}</div>
        ${(d.activities || []).map((a) => `<div class="small" style="margin-top:6px"><b>${KIND_ICON[a.kind]} ${esc(kindLabel(a.kind))}</b> ${GPS.fmtKm(a.distance_m)} km &middot; ${GPS.fmtDuration(a.duration_s)}</div>`).join("")}
        ${d.exercises.map((e) => `<div class="small" style="margin-top:6px"><b>${esc(e.name)}</b><div class="muted">${e.sets.map((x) => `${x.reps}&times;${x.weight_kg ? fmt(x.weight_kg) + "kg" : "BW"}`).join(" &middot; ")}</div></div>`).join("")}</div>`;
    }).join("") : `<div class="card muted small">No workouts logged in this period yet.</div>`;
  } catch (e) { const box = $("act-list"); if (box) box.textContent = e.message; }
}

async function loadAnalysis() {
  let a;
  try { a = await api("GET", "/v1/gym/analysis"); } catch (e) { const b = $("analysis"); if (b) b.textContent = e.message; return; }
  const box = $("analysis"); if (!box) return;
  const c = a.overall.counts;
  const periodText = (x, unit) => (x.status === "new" ? "No data yet" : `${unit === "kg" ? Math.round(x.recent).toLocaleString() + " kg" : x.recent + " workouts"} <span class="muted">(before: ${unit === "kg" ? Math.round(x.previous).toLocaleString() + " kg" : x.previous})</span>`);
  const groups = ["push", "pull", "legs"].map((cat) => {
    const rows = a.exercises.filter((x) => x.day_category === cat);
    return `<h3 style="margin:16px 0 8px">${cap(cat)} day</h3>` + rows.map((x) => `<div class="arow"><div class="grow"><div class="name">${esc(x.name)}</div>
      <div class="muted small">${x.last ? `Last: ${x.last.weight_kg ? fmt(x.last.weight_kg) + " kg" : "bodyweight"} &times; ${x.last.reps} &middot; ` : "Not logged yet &middot; "}${x.sessions} session${x.sessions === 1 ? "" : "s"}</div></div>${trendBadge(x.status, x.change_pct)}</div>`).join("");
  }).join("");
  box.className = "";
  box.innerHTML = `${a.has_data ? "" : `<div class="card muted small">Log a few workouts and your trends will show up here. Each exercise needs at least two sessions.</div>`}
    <div class="sum3">
      <div class="card"><div class="muted small">Strength</div>${trendBadge(a.overall.status, a.overall.change_pct)}<div class="muted small" style="margin-top:6px">Average across your exercises</div></div>
      <div class="card"><div class="muted small">Consistency</div>${trendBadge(a.consistency.status, a.consistency.change_pct)}<div class="small" style="margin-top:6px">${periodText(a.consistency, "workouts")}</div><div class="muted small">last 28 days</div></div>
      <div class="card"><div class="muted small">Volume</div>${trendBadge(a.volume.status, a.volume.change_pct)}<div class="small" style="margin-top:6px">${periodText(a.volume, "kg")}</div><div class="muted small">last 28 days</div></div>
    </div>
    <div class="card small">&#9650; <b>${c.growth}</b> growing &middot; &#9644; <b>${c.normal}</b> steady &middot; &#9660; <b>${c.decline}</b> declining &middot; &#9679; <b>${c.new}</b> getting started
      ${a.most_improved ? `<div style="margin-top:8px">&#127942; Most improved: <b>${esc(a.most_improved)}</b></div>` : ""}
      ${a.needs_attention ? `<div style="margin-top:4px">&#9888;&#65039; Needs attention: <b>${esc(a.needs_attention)}</b></div>` : ""}</div>
    <h3 style="margin:18px 0 0">All active exercises</h3>${groups}`;
}

function openEditProfile() {
  const p = S.profile;
  openSheet(`<h1 class="panel-title">Edit your plan</h1><p class="muted small">The same questions as when you joined.</p>
    <label for="ed-age">Your age</label><input id="ed-age" type="number" min="1" max="120" inputmode="numeric" value="${p.age || ""}">
    <label>How long have you been lifting?</label>${levelChoices("ed-level", p.level)}
    <label>Training days</label>${planChoices("ed-plan", p.plan_code)}
    <div style="height:16px"></div><button class="btn" data-act="save-profile">Save changes</button>`, "panel");
}

async function saveProfile() {
  const age = parseAge($("ed-age").value);
  if (age === null) { toast(AGE_MSG, true); return; }
  const level = picked("ed-level"), plan_code = picked("ed-plan");
  const changed = level !== S.profile.level || plan_code !== S.profile.plan_code;
  try {
    await api("PUT", "/v1/gym/profile", { age, level, plan_code });
    await refreshCore();
    if (changed) {
      openSheet(`<h1 class="panel-title">Rebuild your plan?</h1><p class="muted">Your level or schedule changed. Rebuilding replaces your exercises and weights with the new level's defaults. Or keep your current exercises and only use the new level when you swap.</p>
        <button class="btn" data-act="rebuild">Rebuild my plan</button><div style="height:8px"></div><button class="btn secondary" data-act="keep-plan">Keep my plan</button>`);
    } else { toast("Saved."); showPanel("settings"); }
  } catch (e) { toast(e.message, true); }
}

function renderPeople() {
  if (S.profile.is_managed) { setPanel("Manage plans", `<p class="muted">Your plan is managed by someone else.</p>`); return; }
  setPanel("Manage plans", `<p class="muted small">Create plans for people you coach. They open a link and land in their own plan.</p><div id="people"></div><button class="btn secondary" data-act="invite">Invite someone</button>`);
  loadPeople();
}

async function loadPeople() {
  try {
    const r = await api("GET", "/v1/relationships");
    const box = $("people"); if (!box) return;
    if (!r.relationships.length) { box.innerHTML = `<p class="muted">No one yet. Tap Invite someone.</p>`; return; }
    box.innerHTML = r.relationships.map((x) => `<div class="card"><div class="row" style="flex-wrap:wrap;gap:6px"><div class="grow${x.name.length > 20 ? " wide" : ""}"><b>${esc(x.name)}</b><div class="muted small">${esc(cap(x.relation_type))} &middot; ${esc(x.status)}</div></div>
      ${x.status === "active" ? `<button class="btn secondary small" data-act="view-person" data-id="${x.id}">View</button><button class="btn secondary small" data-act="pause-service" data-id="${x.id}">Pause service</button>` : ""}
      ${x.status === "paused" ? `<button class="btn small" data-act="start-service" data-id="${x.id}">Start service</button>` : ""}
      ${x.status === "pending" ? `<button class="btn secondary small" data-act="copy-invite" data-token="${esc(x.invite_token)}">Copy link</button>` : ""}
      <button class="btn danger small" data-act="revoke" data-id="${x.id}" data-status="${esc(x.status)}">${x.status === "revoked" ? "Remove" : "Delete service"}</button></div></div>`).join("");
  } catch { /* list stays empty */ }
}

function openInvite() {
  const m = S.meta;
  openSheet(`<h1 class="panel-title">Invite someone</h1><p class="muted small">They open the link and land in their own plan. No sign-up needed.</p>
    <label for="iv-name">Name</label><input id="iv-name" maxlength="100">
    <label for="iv-rel">You are their</label><select id="iv-rel"><option value="coach">Coach</option><option value="parent">Parent</option><option value="friend">Friend</option><option value="other">Other</option></select>
    <label for="iv-age">Their age</label><input id="iv-age" type="number" min="1" max="120" value="18">
    <label for="iv-level">Their level</label><select id="iv-level">${m.levels.map((l) => `<option value="${l.level}">${esc(levelName(l.level))}</option>`).join("")}</select>
    <label for="iv-plan">Training days</label><select id="iv-plan">${m.plan_codes.map((c) => `<option value="${c}">${esc(PLAN_LABEL[c])}</option>`).join("")}</select>
    <div style="height:14px"></div><button class="btn" data-act="create-invite">Create invite link</button>`, "panel");
}

async function createInvite() {
  const name = $("iv-name").value.trim(), age = parseAge($("iv-age").value);
  if (!name) { toast("Enter their name.", true); return; }
  if (age === null) { toast(AGE_MSG, true); return; }               // nothing is created until the whole form is right
  try {
    const rel = await api("POST", "/v1/relationships", { relation_type: $("iv-rel").value, name, age, level: $("iv-level").value, plan_code: $("iv-plan").value });
    const link = `${location.origin}/?invite=${rel.invite_token}`;
    openSheet(`<h1 class="panel-title">Invite ready</h1><p class="muted small">Send this link to ${esc(rel.name)}:</p><input id="iv-link" readonly value="${esc(link)}"><div style="height:12px"></div><button class="btn" data-act="copy-text" data-text="${esc(link)}">Copy link</button>`, "panel");
  } catch (e) { toast(e.message, true); }
}

async function viewPerson(id) {
  try {
    const v = await api("GET", `/v1/relationships/${id}/activity`);
    openSheet(`<h1 class="panel-title">${esc(v.name)}</h1><div class="muted small">${esc(cap(v.relation_type))} &middot; ${esc(levelName(v.profile.level))} level &middot; ${esc(PLAN_LABEL[v.profile.plan_code])}</div>
      <div class="card" style="margin-top:12px">Streak: <b>${v.streak.current}</b> ${v.streak.unit} (best ${v.streak.best})<br>Today: <b>${esc(v.today.status)}</b>${v.today.category ? " - " + esc(v.today.category) : ""}</div>
      <h3>Last 30 days</h3>${v.recent_activity.days.map((d) => `<div class="day"><b>${esc(d.date)}</b> ${d.kind === "recovery" ? "Recovery" : d.exercises.map((e) => esc(e.name)).join(", ")}</div>`).join("") || `<p class="muted">Nothing logged yet.</p>`}`, "panel");
  } catch (e) { toast(e.message, true); }
}

async function openRecovery(category, cover) {
  category = category || S.today.category || S.today.next_category;
  S.recoveryCache = S.recoveryCache || {};
  if (!S.recoveryCache[category]) S.recoveryCache[category] = (await api("GET", `/v1/gym/recovery?category=${category}`)).items;
  S.recoveryCtx = { cover: cover || null };
  const muscles = S.meta.muscle_groups[category].map(cap).join(", ");
  openSheet(`<h1 class="panel-title">Recovery day</h1>
    <p class="muted small">${cover ? `Yesterday was a ${esc(category)} day you missed. ` : ""}Light stretching and mobility for your ${esc(category)} muscles (${esc(muscles)}). One recovery day a week counts for your streak and doesn't change your lifts. Pick up to 5 (optional).</p>
    ${S.recoveryCache[category].map((r) => `<label class="ex" style="margin:0 0 8px"><input type="checkbox" class="rc" value="${r.exercise_id}" style="width:auto"><div class="grow"><div class="name">${esc(r.name)}</div><div class="muted small">${esc(cap(r.target_muscle_group.replace("_", " ")))} &middot; ${esc(r.recovery_type.replace("_", " "))}</div></div></label>`).join("")}
    <div style="height:10px"></div><button class="btn" data-act="log-recovery">${cover ? "Cover yesterday" : "Log recovery day"}</button>`, "panel");
}

async function logRecovery() {
  const ids = [...document.querySelectorAll(".rc:checked")].map((c) => c.value);
  if (ids.length > 5) { toast("Pick at most 5 exercises.", true); return; }
  const cover = S.recoveryCtx && S.recoveryCtx.cover;
  try {
    await api("POST", "/v1/gym/recovery", { exercise_ids: ids, ...(cover ? { cover } : {}) });
    await refreshCore(); closeSheet();
    coachSay(cover ? "Yesterday is covered with your recovery day, so your streak is safe. Nice work looking after yourself." : "Recovery day logged. It keeps your streak going. Rest up!");
    toast(cover ? "Yesterday covered." : "Recovery day logged.");
  } catch (e) { toast(e.message, true); }
}

async function openInviteLink(token) {
  try {
    const d = await api("POST", "/v1/relationships/open", { invite_token: token });
    setTokens(d);
    store.del("em");                                       // the stored email belonged to whoever was signed in before
    store.set("tour_pending", "1");                        // whether the tour really shows is decided by the server (once per person)
    history.replaceState({}, "", location.pathname);
    await route();
  } catch (e) {
    history.replaceState({}, "", location.pathname);
    view("auth"); showAuthError(e.message);
  }
}

const P = { open: false, items: [], idx: 0, sets: {}, saved: {}, base: {}, editing: {}, weightsOk: {}, saving: false, start: 0, paused: false, pausedAt: 0, pausedMs: 0, rest: null, tick: null, summary: false, stats: null };

const entryOf = (id) => S.entries[id];
const restSeconds = (e) => (e.exercise.movement_type === "compound" ? 120 : 75);
const clockText = (ms) => { const s = Math.max(0, Math.floor(ms / 1000)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };
const elapsedMs = () => (P.paused ? P.pausedAt : Date.now()) - P.start - P.pausedMs;

function ensureSets(id) {
  if (P.sets[id]) return P.sets[id];
  const e = entryOf(id), logged = e.logged_today || [], T = setTargets(e);
  const planned = (i) => ({ reps: String(T[i].reps), weight: T[i].weight === null || T[i].weight === undefined ? "" : fmt(T[i].weight), done: false });
  if (logged.length) {
    P.base[id] = logged.map((x) => ({ reps: x.reps, weight_kg: x.weight_kg === undefined ? null : x.weight_kg }));   // what the server held when this screen loaded it
    P.sets[id] = logged.map((x) => ({ reps: String(x.reps), weight: x.weight_kg === null || x.weight_kg === undefined ? "" : fmt(x.weight_kg), done: true }));
    for (let i = logged.length; i < e.sets; i++) P.sets[id].push(planned(i));
    P.saved[id] = true;
  } else {
    P.sets[id] = Array.from({ length: e.sets }, (_, i) => planned(i));
  }
  return P.sets[id];
}

function wipLoad() {
  try {
    const w = JSON.parse(store.get("wip") || "null");
    return w && w.em === store.get("em") && w.date === S.today.date ? w : null;
  } catch { return null; }
}

function wipSave() {
  if (!P.open || P.summary || !S.today) return;
  const sets = {};
  P.items.forEach((id) => { if (!P.saved[id] && P.sets[id] && P.sets[id].some((x) => x.done)) sets[id] = P.sets[id]; });
  if (Object.keys(sets).length) store.set("wip", JSON.stringify({ em: store.get("em"), date: S.today.date, sets }));
  else store.del("wip");
}

function startPlayer(idx) {
  const t = S.today;
  if (!t.exercises.length) { toast("Nothing is planned for today.", true); return; }
  P.items = t.exercises.map((e) => e.entry_id);
  P.sets = {}; P.saved = {}; P.editing = {}; P.items.forEach(ensureSets);
  const wip = wipLoad();
  let restored = 0;
  if (wip) P.items.forEach((id) => { if (!P.saved[id] && wip.sets[id]) { P.sets[id] = wip.sets[id]; restored += 1; } });
  const firstOpen = P.items.findIndex((id) => !P.saved[id]);
  P.idx = Number.isInteger(idx) ? idx : Math.max(0, firstOpen);
  P.start = Date.now(); P.paused = false; P.pausedMs = 0; P.rest = null; P.summary = false;
  P.stats = { exercises: 0, sets: 0, volume: 0, records: [] };
  P.open = true;
  closeSheet();
  $("player").classList.remove("hidden");
  clearInterval(P.tick); P.tick = setInterval(playerTick, 250);
  renderPlayer();
  if (restored) toast("Your unsaved sets are back.");
}

function playerTick() {
  const c = $("pl-clock"); if (c) c.textContent = clockText(elapsedMs());
  if (!P.rest || P.paused) return;
  const left = Math.ceil((P.rest.end - Date.now()) / 1000);
  if (left <= 0) {
    P.rest = null; renderRest();
    try { navigator.vibrate && navigator.vibrate(200); } catch { /* not supported */ }
    toast("Rest over. Next set!");
    return;
  }
  const el = $("pl-rest-counter"); if (el) el.textContent = clockText(left * 1000);
  const fill = $("pl-rest-fill"); if (fill) fill.style.width = `${Math.max(0, 100 - (left / P.rest.total) * 100)}%`;
}

function renderRest() {
  const box = $("pl-rest");
  if (!P.rest) { box.classList.add("hidden"); box.innerHTML = ""; return; }
  box.classList.remove("hidden");
  box.innerHTML = `<div class="pl-rest-bar"><div id="pl-rest-fill"></div></div><div class="row"><div class="grow"><span class="muted small">Rest</span> <b id="pl-rest-counter">${clockText(Math.max(0, P.rest.end - Date.now()))}</b></div>
    <button class="btn secondary small" data-act="rest-add">+15s</button><button class="btn small" data-act="rest-skip">Skip rest</button></div>`;
}

function renderPlayer() {
  if (!P.open) return;
  const n = P.items.length;
  $("pl-pause").textContent = P.paused ? "▶" : "❚❚";
  document.querySelector(".pl-tools").classList.toggle("hidden", !!P.summary);
  if (P.summary) { renderSummary(); return; }
  const id = P.items[P.idx], e = entryOf(id), ex = e.exercise, sets = ensureSets(id);
  $("pl-lock").innerHTML = e.locked ? "&#128274; Fixed" : "Keep fixed";
  $("pl-lock").title = e.locked ? "Tap to let this exercise adapt again" : "Keep this exercise fixed so the weekly check never changes it";
  const doneCount = P.items.filter((x) => P.saved[x]).length;
  $("pl-bar").style.width = `${(doneCount / n) * 100}%`;
  $("pl-counter").textContent = `Exercise ${P.idx + 1} of ${n}`;
  const last = P.idx === n - 1, saved = !!P.saved[id];
  $("pl-body").innerHTML = `
    ${ex.gif_url ? `<img class="gif" src="${esc(asset(ex.gif_url))}" alt="${esc(ex.name)}">` : ""}
    <div class="row" style="align-items:flex-start"><div class="grow"><h1 class="panel-title" style="padding:0">${esc(ex.name)}</h1>
      <div class="muted small">${esc(cap(ex.muscle_group))} &middot; ${esc(ex.equipment)} &middot; ${esc(levelName(ex.level))}</div></div>
      ${saved ? `<span class="chip ok">&#10003; Done today</span>` : ""}</div>
    ${saved ? (P.editing[id]
      ? `<div class="card" style="margin-top:10px"><div class="small">Editing. Every set is unticked: change anything you need, then tick each set you want to keep and tap <b>Save changes</b>.</div><button class="btn secondary small" data-act="pl-cancel-edit" style="margin-top:8px">Cancel</button></div>`
      : `<div class="row" style="margin-top:10px"><div class="muted small grow">${(e.logged_today || []).length < e.sets ? `Logged <b>${(e.logged_today || []).length} of ${e.sets} sets</b> today. Tap Edit to change it.` : "Logged today. Tap Edit to change it."}</div><button class="btn secondary edit-btn" data-act="pl-edit">&#9998; Edit</button></div>`) : ""}
    <div class="card" style="margin-top:12px"><b>Target:</b> ${targetText(e)}
      <div class="muted small">${Array.isArray(e.set_targets) && e.set_targets.length ? "Aim for the target shown for each set. When your 7-day week closes, each set's target is updated from what you actually did." : `Hit ${e.target_reps} reps on every set of every planned session this week. When the week closes your target moves up (reps climb to 13, then the weight goes up).`}${ex.is_assisted ? " Assisted machine: less assistance is harder, so log the assistance you used." : ""}</div>
      ${e.week ? `<div class="small" style="margin-top:8px"><b>This week:</b> ${e.week.expected === 0 ? "excused with a rest-day credit" : `${e.week.sessions_done} of ${e.week.expected} session${e.week.expected === 1 ? "" : "s"} done`}</div>` : ""}
      ${e.adjust_note ? `<div class="small" style="margin-top:8px">&#128260; ${esc(e.adjust_note)}</div>` : ""}</div>
    <details class="how"><summary>How to do it</summary><ol class="steps">${ex.steps.map((x) => `<li>${esc(x)}</li>`).join("")}</ol></details>
    <div class="setrow head"><div class="n">Set</div><div class="n">Reps</div><div class="n">kg</div><div class="n">Done</div></div>
    ${sets.map((s, i) => `<div class="setrow4${s.done ? " done" : ""}"><div class="n">${i + 1}</div>
      <input class="pl-reps" data-i="${i}" type="number" min="1" max="100" inputmode="numeric" value="${esc(s.reps)}" ${(saved ? !P.editing[id] : s.done) ? "disabled" : ""}>
      <input class="pl-w" data-i="${i}" type="number" min="0" max="1000" step="0.5" inputmode="decimal" value="${esc(s.weight)}" ${(saved ? !P.editing[id] : s.done) ? "disabled" : ""}>
      <button class="check${s.done ? " on" : ""}" data-act="pl-toggle" data-i="${i}" aria-label="Mark set ${i + 1} done" ${saved && !P.editing[id] ? "disabled" : ""}>${s.done ? "&#10003;" : ""}</button></div>`).join("")}
    ${!saved || P.editing[id] ? `<button class="btn secondary small" data-act="pl-extra" style="margin-top:6px">+ Extra set</button>` : ""}
    <div style="height:10px"></div>`;
  $("pl-foot").innerHTML = `<button class="icon-btn" data-act="pl-prev" aria-label="Previous" ${P.idx === 0 ? "disabled" : ""}>&lsaquo;</button>
    <button class="btn" data-act="pl-mark">${saved ? (P.editing[id] ? "Save changes" : (last ? "Finish workout" : "Next exercise")) : (last ? "Finish exercise" : "Mark Done")}</button>
    <button class="icon-btn" data-act="pl-next" aria-label="Next" ${last ? "disabled" : ""}>&rsaquo;</button>`;
  renderRest();
  wipSave();
}

function renderSummary() {
  const st = P.stats;
  $("pl-bar").style.width = "100%"; $("pl-counter").textContent = "Workout complete";
  $("pl-body").innerHTML = `<div class="hero" style="text-align:center"><h1>&#127881; Workout complete</h1><div class="muted">Great job today.</div></div>
    <div class="stats" style="grid-template-columns:repeat(3,1fr)"><div class="card"><div class="big">${st.exercises}</div><div class="muted small">Exercises</div></div>
      <div class="card"><div class="big">${st.sets}</div><div class="muted small">Sets</div></div>
      <div class="card"><div class="big">${clockText(elapsedMs())}</div><div class="muted small">Time</div></div></div>
    ${st.records.length ? `<h3 style="margin:10px 0">&#127941; New personal records</h3>${st.records.map((r) => `<div class="card">${esc(r.exercise)}: <b>${fmt(r.weight_kg)} kg &times; ${r.reps}</b></div>`).join("")}` : ""}`;
  $("pl-foot").innerHTML = `<button class="btn" data-act="pl-finish">Finish</button>`;
  $("pl-rest").classList.add("hidden");
}

function plEdit() {
  const id = P.items[P.idx];
  ensureSets(id).forEach((x) => { x.done = false; });
  P.editing[id] = true; P.rest = null;
  renderPlayer();
}

function plCancelEdit() {
  const id = P.items[P.idx];
  P.editing[id] = false; delete P.sets[id]; ensureSets(id);
  renderPlayer();
}

function syncSets() {
  if (!P.open || P.summary) return;
  const id = P.items[P.idx];
  if (id === undefined) return;
  const sets = ensureSets(id);
  document.querySelectorAll("#pl-body .setrow4").forEach((row, i) => {
    if (!sets[i] || (sets[i].done && !P.editing[id])) return;      // a ticked set is locked, except while editing a saved workout
    const r = row.querySelector(".pl-reps"), w = row.querySelector(".pl-w");
    if (r) sets[i].reps = r.value;
    if (w) sets[i].weight = w.value;
  });
}

function plGo(delta) {
  const cur = P.items[P.idx];
  if (P.editing[cur]) { P.editing[cur] = false; delete P.sets[cur]; ensureSets(cur); } else syncSets();
  const i = P.idx + delta;
  if (i < 0 || i >= P.items.length) return;
  P.idx = i; P.rest = null; renderPlayer(); $("pl-body").scrollTop = 0;
}

function plToggle(i) {
  if (P.saved[P.items[P.idx]] && !P.editing[P.items[P.idx]]) return;
  syncSets();
  const id = P.items[P.idx], s = ensureSets(id)[i];
  if (!s.done) {
    const reps = parseInt(s.reps, 10);
    if (!Number.isInteger(reps) || reps < 1) { toast("Enter the reps first.", true); return; }
    s.done = true;
    const lastSet = P.sets[id].every((x) => x.done);
    P.rest = lastSet || P.saved[id] ? null : { end: Date.now() + restSeconds(entryOf(id)) * 1000, total: restSeconds(entryOf(id)) };
  } else { s.done = false; P.rest = null; }
  renderPlayer();
}

function plExtra() {
  if (P.saved[P.items[P.idx]] && !P.editing[P.items[P.idx]]) return;
  syncSets();
  const id = P.items[P.idx], sets = ensureSets(id), prev = sets[sets.length - 1];
  sets.push({ reps: prev ? prev.reps : "8", weight: prev ? prev.weight : "", done: false });
  renderPlayer();
}

function confirmWeights(id, r, doneIdx, resume) {
  const e = entryOf(id);
  P.resume = resume;
  P.oddSets = r.outliers.map((o) => doneIdx[o.set - 1]).filter((i) => i !== undefined);
  const heavy = r.outliers.some((o) => o.kind === "heavy"), light = r.outliers.some((o) => o.kind === "light");
  openSheet(`<h1 class="panel-title">Are you sure?</h1>
    <p class="muted">Your usual weight on <b>${esc(e.exercise.name)}</b> is about <b>${fmt(r.average_kg)} kg</b>.</p>
    ${r.outliers.map((o) => `<div class="card"><div class="row"><div class="grow"><b>Set ${o.set}</b> <span class="muted small">(${o.kind === "heavy" ? "much heavier than usual" : "much lighter than usual"})</span></div>
      <input class="cw-in" type="number" min="0" max="1000" step="0.5" inputmode="decimal" value="${fmt(o.weight_kg)}" data-orig="${fmt(o.weight_kg)}" style="width:96px" aria-label="Weight for set ${o.set}"><span class="muted">kg</span></div></div>`).join("")}
    <p class="muted small">Typed it wrong? Change the weight right here.</p>
    ${heavy ? `<p class="muted small">If it's right, great! We save it, and if it beats your best it's a new personal record. It won't change your weekly plan.</p>` : ""}
    ${light ? `<p class="muted small">If it's right, we save it as a light day. It won't change your weekly plan.</p>` : ""}
    <button class="btn hidden" id="cw-new" data-act="weights-edit">Save with the new weight</button>
    <button class="btn" id="cw-yes" data-act="weights-ok">Yes, that's right</button>
    <div style="height:8px"></div><button class="btn secondary" data-act="weights-fix">Go back and fix it</button>`);
}

async function plMark() {
  if (P.saving) return;
  P.saving = true;
  const b = document.querySelector('[data-act="pl-mark"]');
  if (b) b.disabled = true;
  try { await plMarkInner(); }
  finally {
    P.saving = false;
    const b2 = document.querySelector('[data-act="pl-mark"]');
    if (b2) b2.disabled = false;
  }
}

async function plMarkInner() {
  syncSets();
  const id = P.items[P.idx], e = entryOf(id), last = P.idx === P.items.length - 1;
  if (P.saved[id] && P.editing[id]) { await saveEdits(id); return; }
  if (P.saved[id]) { if (last) { finishWorkout(); } else plGo(1); return; }
  const done = ensureSets(id).filter((s) => s.done);
  if (!done.length) { toast("Tick the sets you completed first.", true); return; }
  const sets = done.map((s) => ({ reps: parseInt(s.reps, 10), weight_kg: s.weight === "" ? null : Number(s.weight) }));
  const doneIdx = ensureSets(id).map((s, i) => (s.done ? i : -1)).filter((i) => i >= 0);
  try {
    const r = await api("POST", `/v1/gym/plan/${id}/log`, { sets, confirmed: !!P.weightsOk[id] });
    P.weightsOk[id] = false;
    if (r.status === "confirm_weights") { confirmWeights(id, r, doneIdx, () => plMark()); return; }
    P.saved[id] = true; P.rest = null;
    P.stats.exercises += 1; P.stats.sets += sets.length;
    P.stats.volume += sets.reduce((a, x) => a + x.reps * (x.weight_kg || 0), 0);
    if (r.new_record) P.stats.records.push(r.new_record);
    await refreshCore();
    coachSay(`Logged <b>${sets.length} sets</b> of ${esc(e.exercise.name)}. ${esc(r.progression.message || "")}${r.new_record ? ` &#127941; <b>New personal record: ${fmt(r.new_record.weight_kg)} kg &times; ${r.new_record.reps}!</b>` : ""}`);
    creditEarned(r.rest_credit);
    if (r.resumed) coachSay("Your break ended because you trained. Welcome back.");
    if (r.recovery_week_offer) coachSay(`That's another light day this week, and you've already used your recovery day. Is this a recovery week?
      <br><button class="btn small" data-act="recovery-week-start">Make this a recovery week</button>`);
    if (r.milestone) openMilestone(r.milestone, id);
    else if (r.new_record) toast("New personal record!");
    else if (r.progression.message) toast(r.progression.message);
    else toast("Saved.");
    if (last) finishWorkout(); else { P.idx += 1; renderPlayer(); $("pl-body").scrollTop = 0; }
  } catch (er) { toast(er.message, true); }
}

async function saveEdits(id) {
  const e = entryOf(id);
  const done = ensureSets(id).filter((x) => x.done);
  if (!done.length) { toast("Keep at least one set ticked.", true); return; }
  const sets = done.map((x) => ({ reps: parseInt(x.reps, 10), weight_kg: x.weight === "" ? null : Number(x.weight) }));
  if (sets.some((x) => !Number.isInteger(x.reps) || x.reps < 1)) { toast("Enter the reps for every ticked set.", true); return; }
  const doneIdx = ensureSets(id).map((s, i) => (s.done ? i : -1)).filter((i) => i >= 0);
  try {
    const r = await api("PUT", `/v1/gym/plan/${id}/log`, { sets, confirmed: !!P.weightsOk[id], ...(P.base[id] ? { base: P.base[id] } : {}) });
    P.weightsOk[id] = false;
    if (r.status === "confirm_weights") { confirmWeights(id, r, doneIdx, () => plMark()); return; }
    P.editing[id] = false; delete P.sets[id];
    await refreshCore();
    ensureSets(id);
    coachSay(`Updated your <b>${esc(e.exercise.name)}</b> sets: ${sets.map((x) => `${x.reps}&times;${x.weight_kg === null ? "BW" : fmt(x.weight_kg) + "kg"}`).join(", ")}.${r.new_record ? ` &#127941; <b>New personal record!</b>` : ""}`);
    if (r.milestone) openMilestone(r.milestone, id);
    toast("Changes saved.");
    renderPlayer();
  } catch (er) {
    toast(er.message, true);
    if (er.code === "workout_changed") {                       // another screen changed this workout: show the latest, she redoes her edit
      P.editing[id] = false; delete P.sets[id];
      try { await refreshCore(); ensureSets(id); renderPlayer(); } catch { /* the next load corrects it */ }
    }
  }
}

function finishWorkout() { P.summary = true; P.rest = null; store.del("wip"); renderPlayer(); }

async function closePlayer(finished) {
  const unsaved = P.items.some((id) => !P.saved[id] && (P.sets[id] || []).some((s) => s.done));
  const editChanged = (id) => P.editing[id] && (P.sets[id] || []).some((s, i) => s.done || (P.base[id] && P.base[id][i] && (
    String(s.reps) !== String(P.base[id][i].reps) || String(s.weight) !== (P.base[id][i].weight_kg == null ? "" : fmt(P.base[id][i].weight_kg)))));
  const editing = P.items.some(editChanged);
  if (!finished && !P.summary && (unsaved || editing)) {
    const ok = unsaved
      ? await askConfirm("Close the workout?", "You have sets that are not saved yet. They stay on this phone and come back when you reopen the workout.", "Close for now", "Keep going")
      : await askConfirm("Close without saving?", "You have changes that are not saved. If you close now they will be lost.", "Close anyway", "Keep editing");
    if (!ok) return;
  }
  clearInterval(P.tick); P.open = false; P.rest = null;
  $("player").classList.add("hidden");
  const st = P.stats;
  if (st && st.exercises > 0) coachSay(`&#127881; <b>Workout done!</b> ${st.exercises} exercises and ${st.sets} sets in ${clockText(elapsedMs())}.${st.records.length ? ` &#127941; ${st.records.length} new personal record${st.records.length > 1 ? "s" : ""}!` : ""}`);
  try { await refreshCore(); } catch { /* chrome stays as it was */ }
}

function plPause() {
  syncSets();
  if (P.paused) { P.pausedMs += Date.now() - P.pausedAt; if (P.rest) P.rest.end += Date.now() - P.pausedAt; P.paused = false; }
  else { P.paused = true; P.pausedAt = Date.now(); }
  renderPlayer();
}

function afterChange() { if (P.open) { closeSheet(); renderPlayer(); } else showPanel(S.panel || "today"); }

// ---------------------------------------------------------------- GPS activities (run, walk, cycle)
const G = { tracker: null, kind: "run", clientId: "", watch: null, tick: null, wake: null, summary: null, stopAt: 0, saving: false, err: "", lastSave: 0, footKey: "", acc: null, fixAt: 0, beganAt: 0, perm: "", map: null, mapPts: 0, mapToken: 0, manualKm: "", pos: null };
const KIND_ICON = { run: "&#127939;", walk: "&#128694;", cycle: "&#128692;" };
const newId = () => (window.crypto && crypto.randomUUID ? crypto.randomUUID().replace(/-/g, "") : Date.now().toString(16) + Math.random().toString(16).slice(2));
const kindLabel = (k) => GPS.KIND_LABEL[k] || cap(k);
const whenText = (iso) => new Date(iso).toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });

async function mapFor(el, route, opts) {
  try { const m = await import("./routeMap.js"); return await m.showMap(el, route, opts); } catch { return null; }
}
function destroySheetMap() { if (sheetMap) { sheetMap.destroy(); sheetMap = null; } }
function destroyRecMap() { G.mapToken += 1; if (G.map) { G.map.destroy(); G.map = null; } }

function gpsDraft() {
  try { const d = JSON.parse(store.get("gps_draft") || "null"); return d && d.em === (store.get("em") || "") ? d : null; } catch { return null; }
}
function gpsSaveDraft(force) {
  if (!G.tracker) return;
  const now = Date.now();
  if (!force && now - G.lastSave < 4000) return;
  G.lastSave = now;
  store.set("gps_draft", JSON.stringify({ em: store.get("em") || "", clientId: G.clientId, kind: G.kind, savedAt: now, stopAt: G.stopAt || 0, summary: !!G.summary, tracker: G.tracker.serialize() }));
}

async function gpsAcquire() {
  try {
    if ("wakeLock" in navigator && document.visibilityState === "visible" && !G.wake) {
      G.wake = await navigator.wakeLock.request("screen");
      G.wake.addEventListener("release", () => { G.wake = null; });
    }
  } catch { G.wake = null; }
}
function gpsRelease() { try { if (G.wake) G.wake.release(); } catch { /* ignore */ } G.wake = null; }

function gpsWatch() {
  if (!navigator.geolocation) { G.err = "This phone or browser cannot share its location."; return false; }
  if (G.watch !== null) navigator.geolocation.clearWatch(G.watch);
  G.watch = navigator.geolocation.watchPosition(gpsOnPos, gpsOnErr, { enableHighAccuracy: true, maximumAge: 2000, timeout: 30000 });
  return true;
}
function gpsOnPos(pos) {
  if (!G.tracker || G.summary) return;
  G.err = ""; G.acc = pos.coords.accuracy; G.fixAt = Date.now();
  G.pos = [pos.coords.latitude, pos.coords.longitude, pos.coords.accuracy];
  if (G.map && G.pos[2] <= CITY_LEVEL_M) G.map.locate(G.pos[0], G.pos[1], G.pos[2]);
  G.tracker.addPoint({ lat: pos.coords.latitude, lon: pos.coords.longitude, accuracy: pos.coords.accuracy, t: pos.timestamp || Date.now() });
  gpsSaveDraft(); gpsUpdate();
}
function gpsOnErr(err) {
  if (err && err.code === 1) {
    G.err = "Location is blocked for this site. Allow location in your browser settings, then tap Try again.";
    if (G.tracker && G.tracker.state === "recording") G.tracker.pause(Date.now());
    gpsSaveDraft(true);
  } else G.err = "Looking for a GPS signal. Stay outside if you can.";
  G.footKey = ""; gpsUpdate();
}
function gpsStopHardware() {
  clearInterval(G.tick); G.tick = null;
  if (G.watch !== null && navigator.geolocation) navigator.geolocation.clearWatch(G.watch);
  G.watch = null; gpsRelease();
}
// The chat message "You have an unfinished run" must not stay behind once it has been answered.
function retireDraftOffer(text) {
  let changed = false;
  S.chat = S.chat.flatMap((m) => {
    if (m.who !== "bot" || !String(m.html).includes('data-act="gps-draft-discard"')) return [m];
    changed = true;
    return text ? [{ who: "bot", html: text }] : [];
  });
  if (changed) renderThread();
}

function gpsClear() {
  retireDraftOffer();
  gpsStopHardware(); destroyRecMap(); G.tracker = null; G.summary = null; G.err = ""; G.footKey = ""; G.stopAt = 0; G.manualKm = "";
  store.del("gps_draft"); $("gps").classList.add("hidden");
  if (S.today) renderChrome();
}

function gpsMapSvg(route) {
  const p = GPS.routePath(route, 300, 180);
  return `<svg class="gpsmap" viewBox="0 0 300 180" role="img" aria-label="Route"><path d="${p.d}" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>${p.start ? `<circle cx="${p.start[0]}" cy="${p.start[1]}" r="5" fill="#4ade80"/><circle cx="${p.end[0]}" cy="${p.end[1]}" r="5" fill="#f87171"/>` : ""}</svg>`;
}
const gapNote = (s) => (s >= 30 ? `Location was missing for ${GPS.fmtDuration(s)} (screen off, app switched or weak signal).` : "");
function gpsStats(distance, moving, kind) {
  return kind === "cycle"
    ? [[GPS.fmtKm(distance), "km"], [moving ? GPS.fmtSpeed(distance / moving) : "0.0", "avg km/h"]]
    : [[GPS.fmtKm(distance), "km"], [GPS.fmtPace(distance, moving), "avg min/km"]];
}

const CITY_LEVEL_M = 1500;                 // a position this rough only knows the city (internet address): never used or shown
// The browser does not say where a position came from, so it is worked out from how rough it is.
function gpsSourceName(acc) {
  const net = navigator.connection && navigator.connection.type;
  if (acc > 300) return "the mobile network";
  return net === "wifi" ? "Wi-Fi" : net === "cellular" ? "mobile internet" : "Wi-Fi";
}

function gpsHint(s) {
  if (G.err) return G.err;
  if (s.state === "paused") return "";
  const waited = (Date.now() - G.beganAt) / 1000;
  if (!G.fixAt) {
    if (G.perm === "prompt" && waited < 90) return "Waiting for you to allow location. Tap Allow when your browser asks.";
    return waited > 8 ? "GPS is not working or is switched off, and no location was received. Turn on Location (GPS) on your device and allow it for this site. A computer has no GPS chip, so for real distances use a phone outdoors." : "";
  }
  if (G.acc > CITY_LEVEL_M && s.signal !== "good") return "GPS is not working or is switched off. Your device only knows your city from its internet connection, so no location is shown or counted. Turn on GPS (high-accuracy location) and go outside with a clear view of the sky.";
  if (G.acc > GPS.MAX_ACCURACY_M && s.signal !== "good") return `GPS is not working or is switched off, so your location comes from ${gpsSourceName(G.acc)} (about ${Math.round(G.acc)} m off). That is too rough to measure distance. For an accurate result turn on GPS (high-accuracy location) and go outside with a clear view of the sky.`;
  return "";
}

async function gpsInitMap() {
  const box = $("gps-mapbox"); if (!box) return;
  const token = (G.mapToken += 1);
  box.classList.remove("hidden");
  const h = await mapFor(box, [], { follow: true });
  if (!h || token !== G.mapToken || $("gps-mapbox") !== box) { if (h) h.destroy(); if ($("gps-mapbox") === box) box.classList.add("hidden"); return; }
  G.map = h; G.mapPts = 0; $("gps-map").classList.add("hidden");
  if (G.pos && G.pos[2] <= CITY_LEVEL_M) h.locate(G.pos[0], G.pos[1], G.pos[2]);
  gpsUpdate();
}

function gpsBuild() {
  destroyRecMap();
  const kind = G.tracker.kind;
  $("gps-title").innerHTML = `${KIND_ICON[kind]} ${esc(kindLabel(kind))}`;
  $("gps-body").innerHTML = `<div class="gps-clock" id="gps-clock">0:00</div>
    <div class="gps-grid">
      <div class="card"><div class="big" id="gps-dist">0.00</div><div class="muted small">km</div></div>
      <div class="card"><div class="big" id="gps-p1">--</div><div class="muted small">${kind === "cycle" ? "avg km/h" : "avg min/km"}</div></div>
      <div class="card"><div class="big" id="gps-p2">--</div><div class="muted small">${kind === "cycle" ? "now km/h" : "now min/km"}</div></div>
    </div>
    <div id="gps-mapbox" class="gpsmapbox hidden"></div>
    <div id="gps-map"></div>
    <div id="gps-warn" class="gps-warn"></div>
    <p class="muted small" style="margin-top:10px">Keep this page open. Keeping the screen on gives the best result.</p>`;
  gpsInitMap();
}

function gpsUpdate() {
  if (!G.tracker || G.summary || !$("gps-clock")) return;
  const s = G.tracker.snapshot(Date.now()), paused = s.state === "paused", cycle = s.kind === "cycle";
  $("gps-clock").textContent = GPS.fmtDuration(s.duration_s);
  $("gps-dist").textContent = GPS.fmtKm(s.distance_m);
  $("gps-p1").textContent = cycle ? (s.moving_s ? GPS.fmtSpeed(s.distance_m / s.moving_s) : "0.0") : GPS.fmtPace(s.distance_m, s.moving_s);
  $("gps-p2").textContent = cycle ? GPS.fmtSpeed(s.speed_mps) : (s.speed_mps > 0.3 ? GPS.fmtPace(1000, 1000 / s.speed_mps) : "--:--");
  $("gps-signal").innerHTML = paused ? `<span class="chip">Paused</span>` : s.signal === "good" ? `<span class="chip ok">GPS good</span>` : G.fixAt && G.acc <= CITY_LEVEL_M ? `<span class="chip">Location from ${esc(gpsSourceName(G.acc))}</span>` : `<span class="chip">Looking for GPS...</span>`;
  if (G.map) { if (s.route.length !== G.mapPts) { G.mapPts = s.route.length; G.map.update(s.route); } }
  else $("gps-map").innerHTML = s.route.length > 1 ? gpsMapSvg(s.route) : `<div class="card muted small" style="text-align:center">Your route appears here once you start moving.</div>`;
  $("gps-warn").textContent = gpsHint(s) || gapNote(s.gap_s);
  const key = paused + "|" + !!G.err;
  if (key !== G.footKey) {
    G.footKey = key;
    $("gps-foot").innerHTML = `${G.err && /blocked/.test(G.err) ? `<button class="btn" data-act="gps-retry">Try again</button>` : paused ? `<button class="btn" data-act="gps-continue">Resume</button>` : `<button class="btn secondary" data-act="gps-pause">Pause</button>`}
      <button class="btn danger" data-act="gps-stop">Stop</button>`;
  }
}

function gpsOpenRecorder() {
  closeSheet();
  $("gps").classList.remove("hidden");
  if (G.summary) { gpsSummary(); return; }
  gpsBuild(); G.footKey = ""; gpsUpdate();
  clearInterval(G.tick); G.tick = setInterval(gpsUpdate, 1000);
}

function gpsStart(kind) {
  if (!navigator.geolocation) { toast("This phone or browser cannot share its location.", true); return; }
  G.kind = kind; G.clientId = newId(); G.err = ""; G.summary = null; G.stopAt = 0; G.acc = null; G.fixAt = 0; G.pos = null; G.beganAt = Date.now(); G.perm = "";
  try { navigator.permissions.query({ name: "geolocation" }).then((r) => { G.perm = r.state; r.onchange = () => { G.perm = r.state; }; }).catch(() => {}); } catch { /* not supported */ }
  G.tracker = GPS.createTracker(kind, Date.now());
  gpsWatch(); gpsAcquire(); gpsSaveDraft(true); gpsOpenRecorder();
  if (S.today) renderChrome();
}

function gpsPause() { G.tracker.pause(Date.now()); G.footKey = ""; gpsSaveDraft(true); gpsUpdate(); }
function gpsContinue() { G.tracker.resume(Date.now()); G.err = ""; G.beganAt = Date.now(); G.footKey = ""; gpsWatch(); gpsAcquire(); gpsSaveDraft(true); gpsUpdate(); }
function gpsRetry() { if (G.tracker.state === "paused") G.tracker.resume(Date.now()); G.err = ""; G.beganAt = Date.now(); G.footKey = ""; gpsWatch(); gpsAcquire(); gpsUpdate(); }

function gpsStop() {
  G.stopAt = Date.now();
  if (G.tracker.state === "recording") G.tracker.pause(G.stopAt);
  G.summary = G.tracker.result(G.stopAt);
  gpsStopHardware(); gpsSaveDraft(true); gpsSummary();
}

function gpsSummary() {
  destroyRecMap();
  const r = G.summary, [d, p] = gpsStats(r.distance_m, r.moving_s, r.kind);
  const noDistance = r.distance_m < 50, tooShort = r.duration_s < 60;
  $("gps-title").innerHTML = `${KIND_ICON[r.kind]} ${esc(kindLabel(r.kind))} finished`;
  $("gps-signal").textContent = "";
  $("gps-body").innerHTML = `<div class="gps-clock">${GPS.fmtDuration(r.duration_s)}</div>
    <div class="gps-grid">
      <div class="card"><div class="big">${d[0]}</div><div class="muted small">${d[1]}</div></div>
      <div class="card"><div class="big">${p[0]}</div><div class="muted small">${p[1]}</div></div>
      <div class="card"><div class="big">${GPS.fmtDuration(r.moving_s)}</div><div class="muted small">moving time</div></div>
    </div>
    ${tooShort ? `<div class="card"><b>Too short to save</b><div class="muted small">An activity needs at least one minute. Keep going, or discard it.</div></div>`
      : noDistance ? `<div class="card"><b>No distance was recorded</b><div class="muted small">GPS did not measure any distance (indoors, a treadmill, or no signal). Enter the distance to save this ${esc(r.kind)}, or discard it.</div>
        <input id="gps-manual-km" inputmode="decimal" placeholder="Distance in km, for example 3.5" value="${esc(G.manualKm)}" style="margin-top:8px"></div>` : ""}
    ${r.route.length > 1 ? `<div id="gps-mapbox" class="gpsmapbox hidden"></div><div id="gps-sum-fallback">${gpsMapSvg(r.route)}</div>` : ""}
    ${gapNote(r.gap_s) ? `<div class="gps-warn">${esc(gapNote(r.gap_s))}</div>` : ""}
    <p class="muted small" style="margin-top:10px">Saving counts today toward your streak. It does not change your gym plan or weights.</p>`;
  $("gps-foot").innerHTML = `${tooShort ? "" : `<button class="btn" data-act="gps-save" ${G.saving ? "disabled" : ""}>Save</button>`}
    <button class="btn secondary" data-act="gps-keep">Keep going</button>
    <button class="btn danger" data-act="gps-discard-ask">Discard</button>`;
  const box = $("gps-mapbox");
  if (box) {
    box.classList.remove("hidden");
    mapFor(box, r.route).then((h) => {
      if (!h || $("gps-mapbox") !== box) { if (h) h.destroy(); if ($("gps-mapbox") === box) box.classList.add("hidden"); return; }
      G.map = h; const f = $("gps-sum-fallback"); if (f) f.classList.add("hidden");
    });
  }
}

async function gpsSave() {
  if (G.saving || !G.summary) return;
  let body = { ...G.summary, client_id: G.clientId };
  if (G.summary.distance_m < 50) {                       // GPS measured nothing: the person types the distance
    const km = parseFloat(String(($("gps-manual-km") || {}).value || "").replace(",", "."));
    if (!(km > 0)) { toast("Enter the distance in kilometres, or discard.", true); return; }
    G.manualKm = String(km);
    body = { ...body, source: "manual", distance_m: Math.round(km * 1000), moving_s: G.summary.duration_s, gap_s: 0, route: [] };
  }
  G.saving = true; gpsSummary();
  try {
    const out = await api("POST", "/v1/activity", body);
    const done = body;
    gpsClear(); G.saving = false;
    try { await refreshCore(); } catch { /* the chips refresh next time */ }
    creditEarned(out && out.rest_credit);
    coachSay(`${KIND_ICON[done.kind]} Saved your <b>${GPS.fmtKm(done.distance_m)} km</b> ${esc(done.kind)} in ${GPS.fmtDuration(done.duration_s)}. It counts toward your streak.`);
    if (S.panel === "dashboard") showPanel("dashboard");
    toast("Activity saved.");
    return out;
  } catch (e) {
    G.saving = false; gpsSummary();
    toast(e.status ? e.message : "Couldn't save. Your activity is kept on this phone. Try again.", true);
  }
}

function gpsKeepGoing() {
  G.summary = null; G.stopAt = 0; G.beganAt = Date.now();
  G.tracker.resume(Date.now());
  G.footKey = ""; gpsBuild(); gpsWatch(); gpsAcquire(); gpsSaveDraft(true);
  clearInterval(G.tick); G.tick = setInterval(gpsUpdate, 1000); gpsUpdate();
}

function gpsResumeDraft(finishOnly) {
  const d = gpsDraft(); if (!d) return;
  G.tracker = GPS.restore(d.tracker); G.clientId = d.clientId; G.kind = d.kind; G.err = ""; G.summary = null; G.stopAt = 0; G.footKey = ""; G.beganAt = Date.now(); G.fixAt = 0; G.acc = null;
  if (finishOnly || d.summary) {
    if (G.tracker.state === "recording") G.tracker.pause(d.stopAt || d.savedAt);
    G.stopAt = d.stopAt || d.savedAt; G.summary = G.tracker.result(G.stopAt); gpsOpenRecorder(); return;
  }
  if (G.tracker.state === "recording") { G.tracker.pause(d.savedAt); G.tracker.resume(Date.now()); }   // the time the page was closed is not counted
  gpsOpenRecorder();
  if (G.tracker.state === "recording") { gpsWatch(); gpsAcquire(); }
  gpsSaveDraft(true);
  if (S.today) renderChrome();
}

function gpsOfferDraft() {
  const d = S.gps && !G.tracker ? gpsDraft() : null; if (!d) return;
  const km = GPS.fmtKm(Math.round(GPS.restore(d.tracker).snapshot(d.savedAt).distance_m));
  coachSay(`You have an unfinished ${esc(d.kind)} (${km} km).<br><button class="btn small" data-act="gps-resume">Continue</button> <button class="btn secondary small" data-act="gps-finish-draft">Finish and save</button> <button class="btn danger small" data-act="gps-draft-discard">Discard</button>`);
}

function openGpsStart() {
  if (G.tracker) { gpsOpenRecorder(); return; }
  const d = gpsDraft();
  const note = `<p class="muted small" style="margin-top:12px">Keep this page open while you move. On some phones, turning the screen off or switching apps pauses location; adding this site to your home screen helps. Your location is used only while you record. It is saved on your account, deleted with your account, and a coach only sees your totals, never the route. Stay aware of your surroundings and never use it while driving.</p>`;
  openSheet(`<h1 class="panel-title">Run, walk or cycle</h1>
    <p class="muted small">Record it with your phone's GPS. It counts toward your streak. It never changes your gym plan or weights.</p>
    ${d ? `<div class="card"><b>You have an unfinished ${esc(d.kind)}.</b><div style="height:8px"></div><button class="btn" data-act="gps-resume">Continue</button><div style="height:8px"></div><button class="btn secondary" data-act="gps-finish-draft">Finish and save</button><div style="height:8px"></div><button class="btn danger" data-act="gps-draft-discard">Discard</button></div>`
      : `<div class="choices" id="gps-kinds">${GPS.KINDS.map((k) => `<button type="button" class="choice${k === G.kind ? " on" : ""}" data-act="pick" data-val="${k}"><b>${KIND_ICON[k]} ${esc(kindLabel(k))}</b></button>`).join("")}</div>
      <div style="height:12px"></div><button class="btn" data-act="gps-start">Start</button>`}
    <div style="height:8px"></div><button class="btn secondary" data-act="gps-list">My runs, walks and cycles</button>${note}`);
}

async function renderActivities() {
  openSheet(`<h1 class="panel-title">Runs, walks and cycles</h1><div id="gps-list" class="muted small" style="margin-top:10px">Loading...</div>`, "panel");
  try {
    const r = await api("GET", "/v1/activity?days=90");
    const box = $("gps-list"); if (!box) return;
    box.className = "";
    box.innerHTML = `<div class="card"><b>Last 90 days</b><div class="muted small">${r.totals.count} ${r.totals.count === 1 ? "activity" : "activities"} &middot; ${GPS.fmtKm(r.totals.distance_m)} km &middot; ${GPS.fmtDuration(r.totals.duration_s)}</div></div>` +
      (r.activities.map((a) => {
        const stat = a.kind === "cycle" ? `${GPS.fmtSpeed(a.avg_speed_mps)} km/h` : `${GPS.fmtPace(a.distance_m, a.moving_s)} /km`;
        return `<button class="ex" data-act="gps-detail" data-id="${a.id}"><div class="thumb" style="display:grid;place-items:center;font-size:28px">${KIND_ICON[a.kind]}</div><div class="grow"><div class="name">${esc(kindLabel(a.kind))} &middot; ${GPS.fmtKm(a.distance_m)} km</div><div class="muted small">${esc(whenText(a.started_at))} &middot; ${GPS.fmtDuration(a.duration_s)} &middot; ${stat}${a.source === "manual" ? " &middot; entered by hand" : ""}</div></div><span class="muted">&rsaquo;</span></button>`;
      }).join("") || `<div class="card muted small">Nothing recorded yet.</div>`) +
      `<div style="height:8px"></div><button class="btn" data-act="gps-open">Record a new one</button>`;
  } catch (e) { const box = $("gps-list"); if (box) box.textContent = e.message; }
}

async function openGpsDetail(id) {
  let a;
  try { a = await api("GET", `/v1/activity/${id}`); } catch (e) { toast(e.message, true); return; }
  const [d, p] = gpsStats(a.distance_m, a.moving_s, a.kind);
  openSheet(`<h1 class="panel-title">${KIND_ICON[a.kind]} ${esc(kindLabel(a.kind))}</h1><div class="muted small">${esc(whenText(a.started_at))}${a.source === "manual" ? " &middot; Entered by hand" : ""}</div>
    <div class="gps-grid" style="margin-top:12px">
      <div class="card"><div class="big">${d[0]}</div><div class="muted small">${d[1]}</div></div>
      <div class="card"><div class="big">${p[0]}</div><div class="muted small">${p[1]}</div></div>
      <div class="card"><div class="big">${GPS.fmtDuration(a.duration_s)}</div><div class="muted small">time</div></div>
    </div>
    ${a.route && a.route.length > 1 ? `<div id="gps-detail-map" class="gpsmapbox hidden"></div><div id="gps-detail-fallback">${gpsMapSvg(a.route)}</div>` : ""}
    ${gapNote(a.gap_s) ? `<div class="gps-warn">${esc(gapNote(a.gap_s))}</div>` : ""}
    <div style="height:14px"></div><button class="btn danger" data-act="gps-delete-ask" data-id="${a.id}">Delete this activity</button>`, "gps");
  const box = $("gps-detail-map");
  if (box) {
    box.classList.remove("hidden");
    mapFor(box, a.route).then((h) => {
      if (!h || $("gps-detail-map") !== box) { if (h) h.destroy(); if ($("gps-detail-map") === box) box.classList.add("hidden"); return; }
      sheetMap = h; const f = $("gps-detail-fallback"); if (f) f.classList.add("hidden");
    });
  }
}

// ---------------------------------------------------------------- rest-day credits
const fmtDay = (iso) => new Date(iso + "T00:00:00").toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });
const dayList = (arr) => arr.map(fmtDay).join(", ");
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;

function drawCredits(c) {
  const box = $("cr-box"); if (!box) return;
  box.className = "";
  const b = c.block;
  let html = `<div class="card"><div class="big">${c.balance}</div><div class="muted small">${plural(c.balance, "rest-day credit", "rest-day credits")} saved. Train on a rest day (lifting, a run or a cycle) to earn one. A credit covers a day you skip: your streak stays safe and your weekly plan is not affected.</div></div>`;
  if (c.limited_by_break) {
    html += `<div class="card"><b>A recent break limits your credits</b><div class="muted small">A break and credits share one monthly allowance. For the next 30 days you can use at most ${plural(c.small_use_days, "credit day", "credit days")}.</div></div>`;
  }
  if (c.locked) {
    html += `<div class="card"><b>Credits are locked for now</b><div class="muted small">You have used ${b.used} of ${b.cap} covered days. The next ones unlock after ${b.weeks_needed} full weeks of training (${b.weeks_trained} of ${b.weeks_needed} done).</div></div>`;
  } else if (c.balance) {
    html += `<div class="muted small" style="margin:6px 0">You can use ${c.usable} now (${b.used} of ${b.cap} covered days used in this block).</div>`;
  }
  if (c.missed.length) {
    html += `<h2>Days you skipped</h2><div class="card"><div class="small">${esc(dayList(c.missed))}</div>`;
    if (c.suggestion) {
      html += `<div class="muted small" style="margin:6px 0">${c.suggestion.left.length
        ? `You can cover ${esc(dayList(c.suggestion.cover))}. ${esc(dayList(c.suggestion.left))} will count as missed.`
        : "Use credits to keep your streak and your weekly plan."}</div>
        <button class="btn" data-act="credits-use" data-days="${c.suggestion.cover.join(",")}">Use ${plural(c.suggestion.cover.length, "credit", "credits")}</button>`;
    } else {
      html += `<div class="muted small" style="margin-top:6px">${c.balance ? "Your credits are locked right now." : "You have no credits, so these days count as missed."}</div>`;
    }
    html += `</div>`;
  }
  html += `<h2>Take a day off</h2><div class="card">${c.ahead.map((d) => `<div class="crrow"><div class="grow"><b>${esc(fmtDay(d.date))}</b></div>${
    d.can_release ? `<button class="btn secondary small" data-act="credits-release" data-day="${d.date}">Give back</button>`
      : d.can_use ? `<button class="btn small" data-act="credits-use" data-days="${d.date}">Use credit</button>`
        : `<span class="muted small">${c.balance ? "locked" : "no credit"}</span>`}</div>`).join("") || `<div class="muted small">No training days in the next week.</div>`}</div>`;
  box.innerHTML = html;
}

async function openCredits() {
  openSheet(`<h1 class="panel-title">Rest-day credits</h1><div id="cr-box" class="muted small" style="margin-top:10px">Loading...</div>`, "panel");
  try { drawCredits(await api("GET", "/v1/gym/rest-credits")); }
  catch (e) { const b = $("cr-box"); if (b) b.textContent = e.message; }
}

async function useCredits(days) {
  try {
    const r = await api("POST", "/v1/gym/rest-credits/use", { days });
    await refreshCore();
    toast(`Used ${plural(r.covered.length, "credit", "credits")} for ${dayList(r.covered)}.`);
    if (r.left_over.length) coachSay(`Used ${plural(r.covered.length, "credit", "credits")}. ${esc(dayList(r.left_over))} count as missed because you have no more credits to use right now.`);
    else coachSay(`&#127903; Used ${plural(r.covered.length, "rest-day credit", "rest-day credits")} for <b>${esc(dayList(r.covered))}</b>. Your streak is safe and those days will not affect your weekly plan.`);
    drawCredits(r.status);
    if (!$("cr-box")) showPanel(S.panel || "today");
  } catch (e) { toast(e.message, true); }
}

function creditEarned(rc) {
  if (!rc) return;
  if (rc.returned) coachSay(`&#127903; You trained on a day you had booked off, so your credit was given back. You have <b>${rc.balance}</b>.`);
  else if (rc.note && !rc.earned) toast(rc.note);
  else if (rc.earned) { coachSay(`&#127903; <b>Rest-day credit earned!</b> Training on a rest day saved a credit. You now have <b>${rc.balance}</b>. Use it any time to skip a day without losing your streak.`); toast("Rest-day credit earned!"); }
}

const actions = {
  panel: (d) => showPanel(d.name),
  today: openToday,
  back: () => { if (S.back === "pl") closeSheet(); else if (S.back === "gps") renderActivities(); else if (S.originChat) closeSheet(); else showPanel(S.panel || "today"); },
  "close-sheet": closeSheet,
  pick: (d, el) => { el.parentElement.querySelectorAll(".choice").forEach((c) => c.classList.remove("on")); el.classList.add("on"); },
  "pl-start": (d) => startPlayer(d.idx === undefined ? undefined : parseInt(d.idx, 10)),
  "pl-toggle": (d) => plToggle(parseInt(d.i, 10)),
  "pl-extra": plExtra,
  "weights-ok": () => { const id = P.items[P.idx]; P.weightsOk[id] = true; closeSheet(); if (P.resume) P.resume(); },
  "weights-edit": () => {
    const id = P.items[P.idx], sets = ensureSets(id), inputs = [...document.querySelectorAll(".cw-in")];
    if (inputs.some((i) => i.value === "" || Number(i.value) < 0 || Number.isNaN(Number(i.value)))) { toast("Enter a weight for every set.", true); return; }
    inputs.forEach((inp, k) => { const row = sets[P.oddSets[k]]; if (row) row.weight = String(Number(inp.value)); });
    closeSheet(); P.weightsOk[id] = false;
    if (P.resume) P.resume();
  },
  "weights-fix": () => { const id = P.items[P.idx]; (P.oddSets || []).forEach((i) => { const s = ensureSets(id)[i]; if (s) s.done = false; }); closeSheet(); renderPlayer(); },
  "pl-edit": plEdit,
  "pl-cancel-edit": plCancelEdit,
  "pl-mark": plMark,
  "pl-prev": () => plGo(-1),
  "pl-next": () => plGo(1),
  "pl-pause": plPause,
  "pl-close": () => closePlayer(false),
  "pl-finish": () => closePlayer(true),
  "gps-open": openGpsStart,
  "gps-start": () => gpsStart(picked("gps-kinds") || "run"),
  "gps-pause": gpsPause,
  "gps-continue": gpsContinue,
  "gps-retry": gpsRetry,
  "gps-stop": gpsStop,
  "gps-save": gpsSave,
  "gps-keep": gpsKeepGoing,
  "gps-discard-ask": () => openSheet(`<h1 class="panel-title">Discard this activity?</h1><p class="muted">It will not be saved and cannot be brought back.</p>
    <button class="btn danger" data-act="gps-discard">Discard it</button><div style="height:8px"></div><button class="btn secondary" data-act="close-sheet">Keep it</button>`),
  "gps-discard": () => { closeSheet(); gpsClear(); toast("Activity discarded."); },
  "gps-resume": () => { retireDraftOffer("&#9654;&#65039; Continuing your unfinished activity."); closeSheet(); gpsResumeDraft(false); },
  "gps-finish-draft": () => { retireDraftOffer("&#9989; Finishing your unfinished activity."); closeSheet(); gpsResumeDraft(true); },
  "gps-draft-discard": () => openSheet(`<h1 class="panel-title">Discard this activity?</h1><p class="muted">It will not be saved and cannot be brought back.</p>
    <button class="btn danger" data-act="gps-draft-discard-yes">Discard it</button><div style="height:8px"></div><button class="btn secondary" data-act="close-sheet">Keep it</button>`),
  "gps-draft-discard-yes": () => { store.del("gps_draft"); retireDraftOffer("&#128465;&#65039; Your unfinished activity was discarded."); closeSheet(); toast("Activity discarded."); },
  "gps-list": renderActivities,
  "gps-detail": (d) => openGpsDetail(d.id),
  "gps-delete-ask": (d) => openSheet(`<h1 class="panel-title">Delete this activity?</h1><p class="muted">It is removed from your history and your streak is worked out again without it.</p>
    <button class="btn danger" data-act="gps-delete" data-id="${d.id}">Delete</button><div style="height:8px"></div><button class="btn secondary" data-act="close-sheet">Keep it</button>`),
  "gps-delete": async (d) => {
    try { await api("DELETE", `/v1/activity/${d.id}`); await refreshCore(); renderActivities(); toast("Activity deleted."); }
    catch (e) { toast(e.message, true); }
  },
  "gps-leave": () => { gpsClear(); store.del("gps_draft"); closeSheet(); actions["sign-out"](); },
  "credits-open": openCredits,
  "credits-use": (d) => useCredits(d.days.split(",")),
  "credits-release": async (d) => {
    try { const r = await api("POST", "/v1/gym/rest-credits/release", { day: d.day }); await refreshCore(); drawCredits(r.status); toast("Credit given back."); }
    catch (e) { toast(e.message, true); }
  },
  "credits-today-release": async () => {
    try { await api("POST", "/v1/gym/rest-credits/release", { day: S.today.date }); await refreshCore(); renderToday(); toast("Credit given back. You can train today."); }
    catch (e) { toast(e.message, true); }
  },
  "pl-swap": () => openSwap(P.items[P.idx]),
  "pl-add": () => openAdd(),
  "card-swap": (d) => openSwap(parseInt(d.id, 10)),
  "add-ex": () => openAdd(),
  "add-day": (d) => { S.add.cat = d.cat; S.add.muscle = ""; drawAddSheet(); addSearch(true); },
  "add-more": () => addSearch(false),
  "do-add": async (d) => {
    try {
      const r = await api("POST", "/v1/gym/plan", { exercise_id: d.ex });
      await refreshCore();
      if (P.open && !P.items.includes(r.entry_id) && (S.today.exercises || []).some((e) => e.entry_id === r.entry_id)) { P.items.push(r.entry_id); ensureSets(r.entry_id); }
      coachSay(`Added <b>${esc(r.exercise.name)}</b> to your ${esc(r.day_category)} day.`);
      afterChange(); toast(`Added to your ${r.day_category} day.`);
    } catch (e) { toast(e.message, true); }
  },
  "remove-ex": () => {
    const id = P.items[P.idx], e = entryOf(id); if (!e) return;
    openSheet(`<h1 class="panel-title">Remove ${esc(e.exercise.name)}?</h1><p class="muted">It leaves your ${esc(e.day_category)} day. Your past sets and records are kept.</p>
      <button class="btn danger" data-act="do-remove" data-id="${id}">Remove from plan</button><div style="height:8px"></div><button class="btn secondary" data-act="close-sheet">Keep it</button>`, "pl");
  },
  "do-remove": async (d) => {
    const id = parseInt(d.id, 10);
    try {
      await api("DELETE", `/v1/gym/plan/${id}`);
      const at = P.items.indexOf(id);
      if (at >= 0) { P.items.splice(at, 1); delete P.sets[id]; delete P.saved[id]; P.idx = Math.max(0, Math.min(P.idx, P.items.length - 1)); }
      await refreshCore(); closeSheet();
      if (P.open && !P.items.length) { await closePlayer(false); return; }
      afterChange(); toast("Removed from your plan.");
    } catch (e) { toast(e.message, true); }
  },
  "rest-add": () => { if (P.rest) { P.rest.end += 15000; P.rest.total += 15; renderRest(); } },
  "rest-skip": () => { P.rest = null; renderRest(); },
  "water-add": (d) => { addWater(parseInt(d.d, 10)); },
  "water-set": (d) => { const n = parseInt(d.n, 10); setWater(n === S.water.glasses ? n - 1 : n); },
  "swap-search": () => { S.sw.q = $("sw-q").value.trim(); S.sw.curated = $("sw-staples").checked ? "true" : ""; swapList(true); },
  "sw-more": () => swapList(false),
  "lv-pick": (d) => {
    const st = d.grp === "add" ? S.add : S.sw;
    if (!d.lv) st.levels = [];
    else st.levels = st.levels.includes(d.lv) ? st.levels.filter((x) => x !== d.lv) : st.levels.concat(d.lv);
    $(d.grp + "-lv").outerHTML = levelChips(d.grp + "-lv", st.levels);
    if (d.grp === "add") addSearch(true); else swapList(true);
  },
  "do-swap": async (d) => {
    const from = S.entries[d.id] ? S.entries[d.id].exercise.name : "the exercise";
    if (S.entries[d.id] && S.entries[d.id].locked && !d.confirm) { lockedSwapSheet(d, from); return; }     // tell her before the lock is removed
    try {
      const r = await api("POST", `/v1/gym/plan/${d.id}/swap`, { exercise_id: d.ex, ...(d.confirm ? { confirm_unlock: true } : {}) });
      delete P.sets[d.id]; delete P.saved[d.id];
      await refreshCore(); coachSay(`Swapped <b>${esc(from)}</b> for <b>${esc(r.exercise.name)}</b>.`);
      afterChange(); toast("Exercise swapped.");
    } catch (e) { if (e.code === "exercise_locked") lockedSwapSheet(d, from); else toast(e.message, true); }
  },
  "keep-going": async (d) => {
    try { await api("POST", `/v1/gym/plan/${d.id}/continue`); await refreshCore(); closeSheet(); renderPlayer(); coachSay("Great, you're keeping that exercise. Progression continues."); }
    catch (e) { toast(e.message, true); }
  },
  "level-up": async (d) => {
    try { await api("PUT", "/v1/gym/profile", { level: d.level }); await refreshCore(); closeSheet(); renderPlayer(); coachSay(`<b>${esc(levelName(d.level))}</b> level unlocked. Swap in harder exercises any time.`); }
    catch (e) { toast(e.message, true); }
  },
  "train-anyway": () => { S.showExtra = true; renderToday(); },
  "rest-again": () => { S.showExtra = false; renderToday(); toast("Back to your rest day."); },
  recovery: () => openRecovery(),
  "recovery-cover": (d) => openRecovery(d.cat, "yesterday"),
  "log-recovery": logRecovery,
  "open-lib": async (d) => {
    try { const ex = await api("GET", `/v1/gym/exercises/${d.ex}`); openSheet(`<h1 class="panel-title">${esc(ex.name)}</h1>${exerciseDetail(ex)}`, "panel"); }
    catch (e) { toast(e.message, true); }
  },
  "lib-more": () => libSearch(false),
  "edit-profile": openEditProfile,
  "menu-analysis": openAnalysis,
  "menu-weekly": openWeekly,
  "pause-sheet": openPause,
  "recovery-week-sheet": openRecoveryWeek,
  "recovery-week-start": startRecoveryWeek,
  "recovery-week-end": endRecoveryWeek,
  "recovery-week-skip": () => { store.set("rw_skip", weekKey(S.today.date)); toast("OK, maybe later."); },
  "dlg-ok": () => { if (dlg.done) dlg.done(true); },
  "dlg-cancel": () => { if (dlg.done) dlg.done(false); },
  "do-pause": doPause,
  ...gymAct,
  resume: doResume,
  milestone: (d) => openMilestoneFor(d.id),
  "lock-toggle": toggleLock,
  "menu-records": openRecords,
  "menu-activity": () => openActivity(30),
  "activity-range": (d) => openActivity(parseInt(d.days, 10)),
  "save-profile": saveProfile,
  rebuild: async () => {
    try { await api("POST", "/v1/gym/plan/generate", {}); await refreshCore(); coachSay("Your plan is rebuilt for your new level."); showPanel("dashboard"); }
    catch (e) { toast(e.message, true); }
  },
  "keep-plan": () => showPanel("settings"),
  invite: openInvite,
  "create-invite": createInvite,
  "copy-invite": (d) => actions["copy-text"]({ text: `${location.origin}/?invite=${d.token}` }),
  "copy-text": async (d) => { try { await navigator.clipboard.writeText(d.text); toast("Link copied."); } catch { toast("Copy the link from the box.", true); } },
  "view-person": (d) => viewPerson(d.id),
  revoke: async (d) => {
    const gone = d.status === "revoked";
    if (!(await askConfirm(gone ? "Remove from your list?" : "Delete service?",
      gone ? "This person's link is already deleted. Remove them from your list?" : "This ends this person's access through their link for good. It cannot be turned back on. To stop it for a while, use Pause service instead.",
      gone ? "Remove" : "Delete service", "Cancel"))) return;
    try { await api("DELETE", `/v1/relationships/${d.id}`); await loadPeople(); } catch (e) { toast(e.message, true); }
  },
  "pause-service": async (d) => {
    if (!(await askConfirm("Pause service?", "This person's link stops working until you press Start service. Their plan and history are kept.", "Pause service", "Cancel"))) return;
    try { await api("POST", `/v1/relationships/${d.id}/pause`); await loadPeople(); toast("Service paused."); } catch (e) { toast(e.message, true); }
  },
  "start-service": async (d) => {
    try { await api("POST", `/v1/relationships/${d.id}/start`); await loadPeople(); toast("Service started."); } catch (e) { toast(e.message, true); }
  },
  "paused-check": checkPausedAgain,
  "break-train": breakTrain,
  "sign-out": async () => {
    if (G.tracker) {
      openSheet(`<h1 class="panel-title">Activity in progress</h1><p class="muted">You are recording a ${esc(G.tracker.kind)}. Signing out now would lose it. Go back to save it first, or discard it and sign out.</p>
        <button class="btn" data-act="gps-open">Back to my activity</button><div style="height:8px"></div><button class="btn danger" data-act="gps-leave">Discard it and sign out</button>`);
      return;
    }
    try { window.google?.accounts?.id?.disableAutoSelect(); } catch { /* ignore */ }
    const rt = RT;
    try { await api("POST", "/v1/auth/logout", { refresh_token: rt }); }
    catch (e) { if (rt && (!e.status || e.status >= 500)) addPendingRevoke(rt); }       // no signal: the server still has this token, so end it next time
    signedOut();
  },
  "logout-all-ask": () => openSheet(`<h1 class="panel-title">Sign out on all devices?</h1><p class="muted">This signs you out everywhere, including this phone. Your plan and history are kept. Sign in again with Google any time.</p>
    <button class="btn danger" data-act="logout-all">Sign out everywhere</button><div style="height:8px"></div><button class="btn secondary" data-act="close-sheet">Cancel</button>`, "panel"),
  "logout-all": async () => {
    if (G.tracker) { actions["sign-out"](); return; }                                     // an activity is recording: the usual warning
    try { await api("POST", "/v1/auth/logout-all"); }
    catch (e) { toast(e.message, true); return; }
    signedOut("You were signed out on all devices. Sign in again to continue.");
  },
  "delete-account": () => openSheet(`<h1 class="panel-title">Delete your account?</h1><p class="muted">This permanently deletes your plan and history. Type DELETE to confirm.</p><input id="del-in" placeholder="DELETE" autocomplete="off"><div style="height:12px"></div><button class="btn danger" data-act="confirm-delete">Delete forever</button>`, "panel"),
  "confirm-delete": async () => {
    try { await api("DELETE", "/v1/account", { confirm: $("del-in").value }); signedOut(); toast("Account deleted."); }
    catch (e) { toast(e.message, true); }
  },
  "tour-next": nextTour,
  "tour-prev": prevTour,
  "menu-tour": () => { closeSheet(); openTour(0); },
};

document.addEventListener("click", (ev) => {
  const el = ev.target.closest("[data-act]");
  if (!el) { if (ev.target === $("sheet")) closeSheet(); return; }
  const fn = actions[el.dataset.act];
  if (!fn) return;
  // Where did this sheet come from? A chip or button in the chat (not a panel) means Back returns to the chat.
  if (!el.closest("#sheet") && !el.closest("#player")) S.originChat = !["panel", "today"].includes(el.dataset.act) && !!el.closest("#chips, #thread");
  if (el.dataset.busy === "1") return;                 // this button's action is still running: ignore extra taps
  const result = fn(el.dataset, el);
  if (result && typeof result.then === "function") {   // an action that talks to the server: one tap = one request
    el.dataset.busy = "1"; el.setAttribute("aria-busy", "true");
    const lock = "disabled" in el && !el.disabled;
    if (lock) el.disabled = true;
    const done = () => { delete el.dataset.busy; el.removeAttribute("aria-busy"); if (lock && el.isConnected) el.disabled = false; };
    result.then(done, done);
  }
});

// Coming back to the app (another tab or device may have changed things): load the latest, unless a workout is open.
let lastSeenRefresh = Date.now();
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState !== "visible" || !S.profile || P.open || Date.now() - lastSeenRefresh < 15000) return;
  if (!$("sheet").classList.contains("hidden") || !$("levelgate").classList.contains("hidden")) return;       // do not disturb an open sheet
  lastSeenRefresh = Date.now();
  api("GET", "/v1/gym/water").then((w) => { S.water = w; waterQ.known = w.glasses; renderDock(); }).catch(() => {});
  refreshCore().catch(() => {});                          // refresh the data behind the screen only: never open a panel by itself
});

document.addEventListener("submit", (ev) => {
  if (ev.target.id === "onboard-form") submitOnboarding(ev);
  else if (ev.target.id === "chat-form") sendChat(ev);
});

document.addEventListener("change", (ev) => {
  const id = ev.target.id;
  if (id === "sw-staples") { S.sw.curated = ev.target.checked ? "true" : ""; swapList(true); return; }
  if (id === "add-muscle") { S.add.muscle = ev.target.value; addSearch(true); return; }
  if (id === "add-equip") { S.add.equip = ev.target.value; addSearch(true); return; }
  if (id === "lib-muscle") { S.lib.muscle = ev.target.value; libSearch(true); }
  else if (id === "lib-level") { S.lib.level = ev.target.value; libSearch(true); }
  else if (id === "lib-cur") { S.lib.curated = ev.target.value; libSearch(true); }
});

document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible" && G.tracker && !G.summary) {
    gpsAcquire();
    if (G.tracker.state === "recording") gpsWatch();                 // restart the location feed: some phones stop it while the page is hidden
    gpsUpdate();
  }
});
window.addEventListener("pagehide", () => gpsSaveDraft(true));

let libTimer;
document.addEventListener("input", (ev) => {
  if (ev.target.classList && (ev.target.classList.contains("pl-reps") || ev.target.classList.contains("pl-w"))) { syncSets(); wipSave(); return; }
  if (ev.target.classList && ev.target.classList.contains("cw-in")) {
    const changed = [...document.querySelectorAll(".cw-in")].some((i) => i.value !== i.dataset.orig);
    $("cw-new").classList.toggle("hidden", !changed);
    $("cw-yes").classList.toggle("secondary", changed);
    return;
  }
  const cl = ev.target.classList;
  if (P.open && !P.summary && cl && (cl.contains("pl-reps") || cl.contains("pl-w"))) {
    const row = P.sets[P.items[P.idx]];
    const i = parseInt(ev.target.dataset.i, 10);
    if (row && row[i] && (!row[i].done || P.editing[P.items[P.idx]])) row[i][cl.contains("pl-reps") ? "reps" : "weight"] = ev.target.value;
    return;
  }
  if (ev.target.id === "sw-q") { clearTimeout(libTimer); libTimer = setTimeout(() => { S.sw.q = ev.target.value.trim(); swapList(true); }, 300); return; }
  if (ev.target.id === "add-q") { clearTimeout(libTimer); libTimer = setTimeout(() => { S.add.q = ev.target.value.trim(); addSearch(true); }, 300); return; }
  if (ev.target.id === "lib-q") { clearTimeout(libTimer); libTimer = setTimeout(() => { S.lib.q = ev.target.value.trim(); libSearch(true); }, 300); }
});

(async () => {
  const invite = new URLSearchParams(location.search).get("invite");
  initGoogle();
  if (invite) {
    let own = false;                                                       // someone is already signed in here with their own account
    if (AT) { try { own = !(await api("GET", "/v1/gym/profile")).is_managed; } catch { own = false; } }
    if (!own) { await openInviteLink(invite); return; }
    history.replaceState({}, "", location.pathname);                       // keep the signed-in account; the link is not opened here
    try { await route(); } catch { /* the normal start-up below handles a broken session */ }
    coachSay("&#128274; You are signed in with your own account, so this invite link was not opened here. Open it in a private window or another browser.");
    toast("Invite link not opened: you are signed in.", true);
    return;
  }
  if (!AT) { view("auth"); return; }
  try { await route(); }
  catch (e) {
    if (e && e.code === "service_paused") { /* the pause screen is already showing */ }
    else if (e && (e.status === 401 || e.status === 403)) signedOut("Your session ended. Please sign in again.");
    else { view("auth"); showAuthError(e.message || "Couldn't reach the server."); }
  }
})();
