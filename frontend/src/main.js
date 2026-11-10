import "./style.css";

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

let refreshing = null;
async function refreshTokens() {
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
    try { await refreshTokens(); } catch (e) { if (e.status === 401) signedOut(); throw e; }
    return api(method, path, body, true);
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw Object.assign(new Error((data.error && data.error.message) || "Something went wrong."), { status: res.status });
  return data;
}

function toast(msg, bad) {
  const t = $("toast");
  t.textContent = msg; t.className = "toast" + (bad ? " bad" : "");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => t.classList.add("hidden"), 3500);
}

function openSheet(html, back) {
  $("sheet-content").innerHTML = html;
  $("sheet").classList.remove("hidden");
  $("sheet-back").classList.toggle("hidden", !back);
  document.querySelector(".sheet-body").classList.toggle("has-back", !!back);
  document.querySelector(".sheet-body").scrollTop = 0;
  S.back = back || null;
}
function closeSheet() { $("sheet").classList.add("hidden"); $("sheet-content").innerHTML = ""; S.back = null; }

function view(name) {
  for (const v of ["auth", "onboard", "main"]) $("v-" + v).classList.toggle("hidden", v !== name);
}

function signedOut(message) {
  store.clear(); AT = RT = null; store.set("dev", DEVICE);
  Object.assign(S, { profile: null, plan: null, today: null, streak: null, entries: {}, chat: [], panel: null });
  closeSheet(); view("auth");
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
  await loadMeta();
  S.profile = await api("GET", "/v1/gym/profile");
  if (!S.profile.onboarded) { renderOnboarding(); view("onboard"); return; }
  view("main");
  await refreshCore();
  S.chat = [];
  try { S.water = await api("GET", "/v1/gym/water"); } catch { S.water = null; }
  renderDock();
  greet();
}

async function refreshCore() {
  const [plan, today, streak, profile] = await Promise.all([
    api("GET", "/v1/gym/plan"), api("GET", "/v1/gym/today"), api("GET", "/v1/gym/streak"), api("GET", "/v1/gym/profile")]);
  Object.assign(S, { plan, today, streak, profile });
  S.entries = {};
  for (const c of Object.keys(plan.days)) for (const e of plan.days[c]) S.entries[e.entry_id] = e;
  for (const e of today.exercises) S.entries[e.entry_id] = { ...S.entries[e.entry_id], ...e };
  renderChrome();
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
  if (!S.profile.is_managed) chips += `<button data-act="panel" data-name="people">&#128101; Manage plans</button>`;
  $("chips").innerHTML = chips;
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
  else if (t.status === "paused") line = `Your plan is <b>paused</b> (${esc(t.pause.reason)}). ${t.pause.freezes_streak ? "Your streak is safe." : "Your streak resets if you miss training days."} Tap <b>Resume training</b> whenever you're ready.`;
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
  const cv = S.today.recovery_cover;
  if (cv) coachSay(`You missed yesterday's <b>${esc(cv.category)}</b> day. One recovery day a week keeps your streak alive.
      <br><button class="btn small" data-act="recovery-cover" data-cat="${cv.category}">Cover yesterday</button>`);
  const waiting = S.plan ? ["push", "pull", "legs"].flatMap((c) => S.plan.days[c]).filter((e) => e.ceiling.awaiting_choice) : [];
  waiting.slice(0, 2).forEach((e) => coachSay(`&#127942; <b>Milestone waiting:</b> you reached the ceiling on <b>${esc(e.exercise.name)}</b>. Choose a harder exercise or keep it.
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

function picked(id) { const el = document.querySelector(`#${id} .choice.on`); return el ? el.dataset.val : null; }

async function submitOnboarding(ev) {
  ev.preventDefault();
  const err = $("onboard-err"); err.classList.add("hidden");
  const age = parseInt($("ob-age").value, 10);
  if (!Number.isInteger(age) || age < 1 || age > 120) { err.textContent = "Enter your age (1 to 120)."; err.classList.remove("hidden"); return; }
  try {
    await api("POST", "/v1/gym/onboarding", { age, level: picked("ob-level"), plan_code: picked("ob-plan") });
    await route();
  } catch (e) { err.textContent = e.message; err.classList.remove("hidden"); }
}

function setPanel(title, html, back) { openSheet(`<h1 class="panel-title">${title}</h1>${html}`, back); }

function showPanel(name) {
  S.panel = name;
  ({ dashboard: renderDashboard, today: renderToday, library: renderLibrary, settings: renderSettings, people: renderPeople }[name] || renderToday)();
}

function openToday() {
  if (S.today.status === "lift" && S.today.exercises.length) startPlayer();
  else showPanel("today");
}

function streakChip() {
  const s = S.streak; if (!s) return "";
  const unit = s.unit === "days" ? "day" : "week";
  return `<span class="chip accent">&#128293; ${s.current} ${unit}${s.current === 1 ? "" : "s"}</span>`;
}

function targetText(e) {
  const w = e.working_weight_kg;
  const ex = e.exercise;
  let load = "";
  if (ex.is_assisted) load = w === null ? "" : ` &middot; ${fmt(w)} kg assistance`;
  else if (w !== null && w !== undefined) load = w > 0 ? ` &middot; ${fmt(w)} kg` : " &middot; bodyweight";
  return `${e.sets} &times; ${e.target_reps}${load}`;
}

function exerciseCard(e, i) {
  const ex = e.exercise;
  const done = (e.logged_today || []).length;
  return `<button class="ex" data-act="pl-start" data-idx="${i}">
    ${ex.gif_url ? `<img src="${esc(asset(ex.gif_url))}" alt="" loading="lazy">` : `<div class="thumb"></div>`}
    <div class="grow"><div class="name">${esc(ex.name)}</div>
    <div class="muted small">${esc(cap(ex.muscle_group))} &middot; ${esc(ex.equipment)}</div>
    <div class="small" style="margin-top:4px">${targetText(e)} ${done ? `<span class="chip ok">&#10003; ${done < e.sets ? `${done} of ${e.sets} sets` : `${done} sets`}</span>` : ""}${e.week ? ` <span class="chip">${e.week.sessions_done}/${e.week.expected} this week</span>` : ""}${e.locked ? ` <span class="chip">&#128274; fixed</span>` : ""}</div></div>
    <span class="muted">&rsaquo;</span></button>`;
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
    body = `<div class="hero"><h1>Plan paused</h1><div class="muted">Reason: ${esc(t.pause.reason)}. Day ${t.pause.days} of your break. ${t.pause.freezes_streak ? "Your streak is safe and nothing is counted against you." : "Your weekly progress is paused. Your streak resets if you miss training days."}</div></div>
      <button class="btn" data-act="resume">Resume training</button><p class="muted small" style="margin-top:10px">When you come back, your weights ease back a little if you were away for 2 weeks or more.</p>`;
  } else if (t.status === "done") {
    body = `<div class="hero"><h1>Nice work</h1><div class="muted">${esc(cap(t.category))} day is in the books. Rest up.</div></div><button class="btn" data-act="pl-start">Train again</button><div style="height:12px"></div>${list()}`;
  } else {
    const msg = t.status === "recovery_done" ? "Recovery day logged." : "Rest day.";
    body = `<div class="hero"><h1>${msg}</h1><div class="muted">Your next workout: <b>${esc(cap(t.next_category))} day</b>.</div></div>`;
    if (S.showExtra) body += `<button class="btn" data-act="pl-start">Start workout</button><div style="height:12px"></div>` + list();
    else body += `<button class="btn secondary" data-act="train-anyway">Train ${esc(t.next_category)} anyway</button>`;
    if (t.recovery_available) body += `<div style="height:10px"></div><button class="btn secondary" data-act="recovery">Log a recovery day</button>`;
  }
  setPanel("What to do today", head + body);
}

const prText = (p) => (p.is_assisted ? `${fmt(p.weight_kg)} kg assist &times; ${p.reps}` : p.weight_kg > 0 ? `${fmt(p.weight_kg)} kg &times; ${p.reps}` : `Bodyweight &times; ${p.reps}`);

function heatLevel(sets) { return sets === 0 ? 0 : sets <= 6 ? 1 : sets <= 12 ? 2 : sets <= 18 ? 3 : 4; }

function drawDashboard() {
  const d = S.dash, box = $("dash"); if (!box) return;
  const unit = d.streak.unit === "days" ? "day" : "week";
  const plural = (n) => (n === 1 ? "" : "s");
  const first = new Date(d.heatmap[0].date + "T00:00:00");
  const offset = (first.getDay() + 6) % 7;
  const cols = Math.ceil((offset + d.heatmap.length) / 7);
  const cells = Array(offset).fill(`<span class="hm pad"></span>`).join("") + d.heatmap.map((c) => `<span class="hm l${heatLevel(c.sets)}${c.recovery ? " rec" : ""}" title="${esc(c.date)}: ${c.sets} sets${c.recovery ? " (recovery day)" : ""}"></span>`).join("");
  box.innerHTML = `
    <div class="stats3">
      <div class="card"><div class="big">${d.streak.current}</div><div class="muted small">Current streak (${unit}${plural(d.streak.current)})</div></div>
      <div class="card"><div class="big">${d.streak.best}</div><div class="muted small">Best streak (${unit}${plural(d.streak.best)})</div></div>
      <div class="card"><div class="big">${d.days_using_app}</div><div class="muted small">Day${plural(d.days_using_app)} with the app</div></div>
    </div>
    <h2>Activity</h2>
    <div class="card"><div class="heat" style="grid-template-columns:repeat(${cols},1fr)">${cells}</div>
      <div class="legend muted small">Less <span class="hm l0"></span><span class="hm l1"></span><span class="hm l2"></span><span class="hm l3"></span><span class="hm l4"></span> More <span class="hm rec"></span> Recovery</div></div>
    <h2>Personal records</h2>
    ${d.personal_records.length ? d.personal_records.map((p) => `<div class="card row"><div class="grow"><div class="name">${esc(p.name)}</div><div class="muted small">${esc(p.date)} &middot; ${esc(cap(p.muscle_group))}</div></div><b>${prText(p)}</b></div>`).join("") : `<div class="card muted small">Log a workout to set your first record.</div>`}`;
}

async function renderDashboard() {
  setPanel("Dashboard", `<div id="dash" class="muted small">Loading...</div>`);
  try { S.dash = await api("GET", "/v1/gym/dashboard"); drawDashboard(); }
  catch (e) { const b = $("dash"); if (b) b.textContent = e.message; }
}

async function setWater(n) {
  try { S.water = await api("PUT", "/v1/gym/water", { glasses: Math.max(0, n) }); renderDock(); }
  catch (e) { toast(e.message, true); }
}

function exerciseDetail(ex) {
  return `${ex.gif_url ? `<img class="gif" src="${esc(asset(ex.gif_url))}" alt="${esc(ex.name)}">` : ""}
    <div class="row wrap" style="margin-bottom:6px"><span class="chip">${esc(cap(ex.muscle_group))}</span><span class="chip">${esc(ex.equipment)}</span><span class="chip">${esc(levelName(ex.level))}</span>${ex.is_curated ? `<span class="chip accent">Staple</span>` : ""}</div>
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

async function openSwap(id, q = "", curated = "", back = null) {
  const e = S.entries[id];
  const qs = new URLSearchParams({ limit: "30" }); if (q) qs.set("q", q); if (curated) qs.set("curated", curated);
  let res;
  try { res = await api("GET", `/v1/gym/plan/${id}/alternatives?${qs}`); } catch (er) { toast(er.message, true); return; }
  openSheet(`<h1 class="panel-title">Swap ${esc(e.exercise.name)}</h1>
    <div class="muted small">Any ${esc(res.muscle_group)} exercise from the full library (${res.total} options).</div>
    <div class="row" style="margin:12px 0"><input id="sw-q" placeholder="Search..." value="${esc(q)}"><button class="btn small" data-act="swap-search" data-id="${id}">Search</button></div>
    <label style="margin-top:0"><input type="checkbox" id="sw-staples" style="width:auto" ${curated === "true" ? "checked" : ""}> Staples only</label>
    ${res.items.map((x) => `<div class="ex"><img src="${esc(asset(x.gif_url))}" alt="" loading="lazy"><div class="grow"><div class="name">${esc(x.name)}</div><div class="muted small">${esc(levelName(x.level))} &middot; ${esc(x.equipment)} ${x.start_weight_kg !== null ? "&middot; start " + fmt(x.start_weight_kg) + " kg" : ""}</div></div><button class="btn small" data-act="do-swap" data-id="${id}" data-ex="${x.exercise_id}">Use</button></div>`).join("") || `<p class="muted">No matches.</p>`}`, back || (P.open ? "pl" : "panel"));
}

async function renderLibrary() {
  const L = S.lib;
  setPanel("Exercise library", `<div class="muted small" style="margin-bottom:12px">All 1,293 exercises with video.</div>
    <input id="lib-q" placeholder="Search by name, muscle or equipment" value="${esc(L.q)}">
    <div class="row" style="margin-top:8px"><select id="lib-muscle"><option value="">All muscles</option>${Object.values(S.meta.muscle_groups).flat().map((m) => `<option value="${m}" ${L.muscle === m ? "selected" : ""}>${cap(m)}</option>`).join("")}</select>
    <select id="lib-level"><option value="">All levels</option>${S.meta.levels.map((l) => `<option value="${l.level}" ${L.level === l.level ? "selected" : ""}>${esc(levelName(l.level))}</option>`).join("")}</select></div>
    <select id="lib-cur" style="margin-top:8px"><option value="">Staples and all others</option><option value="true" ${L.curated === "true" ? "selected" : ""}>Staples only</option><option value="false" ${L.curated === "false" ? "selected" : ""}>Non-staples only</option></select>
    <div id="lib-list" style="margin-top:14px"></div>`);
  if (!L.items.length) await libSearch(true); else drawLibrary();
}

function drawLibrary() {
  const L = S.lib, box = $("lib-list"); if (!box) return;
  box.innerHTML = `<div class="muted small" style="margin-bottom:8px">${L.total} results</div>` + L.items.map((ex) => `<button class="ex" data-act="open-lib" data-ex="${ex.exercise_id}"><img src="${esc(asset(ex.gif_url))}" alt="" loading="lazy"><div class="grow"><div class="name">${esc(ex.name)}</div><div class="muted small">${esc(cap(ex.muscle_group))} &middot; ${esc(ex.equipment)} &middot; ${esc(levelName(ex.level))}</div></div></button>`).join("") +
    (L.items.length < L.total ? `<button class="btn secondary" data-act="lib-more">Load more</button>` : "");
}

async function libSearch(reset) {
  const L = S.lib;
  if (reset) { L.items = []; L.offset = 0; }
  const qs = new URLSearchParams({ limit: "30", offset: String(L.offset) });
  if (L.q) qs.set("q", L.q); if (L.muscle) qs.set("muscle_group", L.muscle); if (L.level) qs.set("level", L.level); if (L.curated) qs.set("curated", L.curated);
  try {
    const r = await api("GET", `/v1/gym/exercises?${qs}`);
    L.total = r.total; L.items = L.items.concat(r.items); L.offset = L.items.length;
    drawLibrary();
  } catch (e) { toast(e.message, true); }
}

const TREND = { growth: ["\u25B2", "Growth"], decline: ["\u25BC", "Decline"], normal: ["\u25AC", "Normal"], new: ["\u25CF", "Getting started"] };
const pct = (v) => (v === null || v === undefined ? "" : `${v > 0 ? "+" : ""}${v}%`);
const trendBadge = (status, change) => `<span class="tr ${status}">${TREND[status][0]} ${status === "new" ? "New" : TREND[status][1]}${change === null || change === undefined ? "" : " " + pct(change)}</span>`;

const menuRow = (act, icon, title, sub, extra = "") => `<button class="mrow${extra}" data-act="${act}"><span class="mi">${icon}</span><span class="grow"><b>${title}</b><span class="muted small" style="display:block">${sub}</span></span><span class="muted">&rsaquo;</span></button>`;

function renderSettings() {
  const p = S.profile;
  setPanel("Settings", `<div class="profile-card"><div class="p-av">${esc(((store.get("em") || "G")[0] || "G").toUpperCase())}</div>
      <div class="grow"><b class="p-mail">${esc(store.get("em") || "Your account")}</b>
      <div class="row wrap" style="margin-top:6px"><span class="chip accent">${esc(levelName(p.level))}</span><span class="chip">${esc(PLAN_LABEL[p.plan_code])}</span>${p.age ? `<span class="chip">Age ${p.age}</span>` : ""}</div></div></div>
    <div class="menu">
      ${menuRow("edit-profile", "&#9998;&#65039;", "Edit profile", "Age, level and training days")}
      ${menuRow("menu-analysis", "&#128200;", "Progress analysis", "Growth, decline and normal for every exercise")}
      ${menuRow("menu-weekly", "&#128260;", "Weekly upgrades", "What moved up, held or eased back each week")}
      ${menuRow("menu-records", "&#127941;", "Personal records", "Your best set on every exercise")}
      ${menuRow("menu-activity", "&#128467;&#65039;", "Activity log", "Every workout you have logged")}
      <a class="mrow" href="/privacy.html" target="_blank" rel="noopener"><span class="mi">&#128196;</span><span class="grow"><b>Privacy, terms and health notice</b><span class="muted small" style="display:block">How we use your data and the rules</span></span><span class="muted">&rsaquo;</span></a>
      ${menuRow("sign-out", "&#128682;", "Sign out", "Log out of this device")}
      ${p.is_managed ? "" : menuRow("delete-account", "&#128465;&#65039;", "Delete my account", "Permanently remove your data", " danger")}
    </div>`);
}

const DEC = {
  progress: ["&#9650;", "Moved up", "growth"], hold: ["&#9644;", "Held", "normal"], ease_back: ["&#9660;", "Eased back", "decline"],
  empty_hold: ["&#9644;", "No sessions", "normal"], empty_ease: ["&#9660;", "Eased back", "decline"],
  paused: ["&#9208;", "Paused", "new"], locked: ["&#128274;", "Kept fixed", "new"], recovery_week: ["&#129496;", "Recovery week", "new"],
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

function openPause() {
  openSheet(`<h1 class="panel-title">Take a break</h1><p class="muted small">Pause your plan for any reason. Your weekly progress is paused and nothing counts against you. An injury or illness keeps your streak safe; a holiday or a busy spell resets it. When you come back, your weights ease back if you were away 2 weeks or more.</p>
    <label>What's going on?</label>
    <div class="choices" id="pz-reason">${[["injured", "I'm injured", "Your streak stays safe"], ["sick", "I'm sick", "Your streak stays safe"], ["travelling", "Holiday or trip", "Progress paused. Your streak will reset"], ["busy", "Life is busy", "Progress paused. Your streak will reset"], ["other", "Something else", "Progress paused. Your streak will reset"]].map(([v, l, n], i) => `<button type="button" class="choice${i === 0 ? " on" : ""}" data-act="pick" data-val="${v}"><b>${l}</b><span class="muted small">${n}</span></button>`).join("")}</div>
    <p class="muted small" style="margin-top:12px">If you're injured, check with a doctor or physio before returning to heavy lifting. This only pauses and eases your plan.</p>
    <div style="height:12px"></div><button class="btn" data-act="do-pause">Pause my plan</button>`, "panel");
}

async function doPause() {
  try {
    const reason = picked("pz-reason");
    await api("POST", "/v1/gym/pause", { reason });
    await refreshCore(); closeSheet();
    coachSay(["injured", "sick"].includes(reason)
      ? "Your plan is paused. Your streak is safe. Take the time you need, and tap <b>Resume training</b> when you're ready. I'll ease your weights back in."
      : "Your weekly progress is paused. Your streak will reset if you miss training days, but nothing else counts against you. Enjoy your time away, and tap <b>Resume training</b> when you're back.");
  } catch (e) { toast(e.message, true); }
}

async function doResume() {
  try {
    const r = await api("POST", "/v1/gym/resume");
    await refreshCore(); closeSheet();
    coachSay(`Welcome back! ${r.eased_exercises ? `After ${r.days_paused} days away I eased ${r.eased_exercises} exercises by ${r.ease_pct}% so you can build back up safely.` : "You were away briefly, so your plan is unchanged."}`);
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
      return `<div class="card"><div class="row"><div class="grow"><b>${esc(when)}</b></div>${d.kind === "recovery" ? `<span class="chip ok">Recovery day</span>` : `<span class="chip">${d.exercises.length} exercises &middot; ${sets} sets</span>`}</div>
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
  const age = parseInt($("ed-age").value, 10);
  if (!Number.isInteger(age) || age < 1 || age > 120) { toast("Enter your age (1 to 120).", true); return; }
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
    box.innerHTML = r.relationships.map((x) => `<div class="card"><div class="row"><div class="grow"><b>${esc(x.name)}</b><div class="muted small">${esc(cap(x.relation_type))} &middot; ${esc(x.status)}</div></div>
      ${x.status === "active" ? `<button class="btn secondary small" data-act="view-person" data-id="${x.id}">View</button>` : ""}
      ${x.status === "pending" ? `<button class="btn secondary small" data-act="copy-invite" data-token="${esc(x.invite_token)}">Copy link</button>` : ""}
      <button class="btn danger small" data-act="revoke" data-id="${x.id}">${x.status === "revoked" ? "Remove" : "Revoke"}</button></div></div>`).join("");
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
  try {
    const rel = await api("POST", "/v1/relationships", { relation_type: $("iv-rel").value, name: $("iv-name").value });
    await api("PUT", `/v1/relationships/${rel.id}/pending-profile`, { age: parseInt($("iv-age").value, 10), level: $("iv-level").value, plan_code: $("iv-plan").value });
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
    ${S.recoveryCache[category].map((r) => `<label class="ex" style="margin:0 0 8px"><input type="checkbox" class="rc" value="${r.exercise_id}" style="width:auto">${r.gif_url ? `<img src="${esc(asset(r.gif_url))}" alt="" loading="lazy">` : `<div class="thumb"></div>`}<div class="grow"><div class="name">${esc(r.name)}</div><div class="muted small">${esc(cap(r.target_muscle_group.replace("_", " ")))} &middot; ${esc(r.recovery_type.replace("_", " "))}</div></div></label>`).join("")}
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
    history.replaceState({}, "", location.pathname);
    await route();
  } catch (e) {
    history.replaceState({}, "", location.pathname);
    view("auth"); showAuthError(e.message);
  }
}

const P = { open: false, items: [], idx: 0, sets: {}, saved: {}, editing: {}, weightsOk: {}, saving: false, start: 0, paused: false, pausedAt: 0, pausedMs: 0, rest: null, tick: null, summary: false, stats: null };

const entryOf = (id) => S.entries[id];
const restSeconds = (e) => (e.exercise.movement_type === "compound" ? 120 : 75);
const clockText = (ms) => { const s = Math.max(0, Math.floor(ms / 1000)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };
const elapsedMs = () => (P.paused ? P.pausedAt : Date.now()) - P.start - P.pausedMs;

function ensureSets(id) {
  if (P.sets[id]) return P.sets[id];
  const e = entryOf(id), w = e.working_weight_kg, logged = e.logged_today || [];
  if (logged.length) {
    P.sets[id] = logged.map((x) => ({ reps: String(x.reps), weight: x.weight_kg === null || x.weight_kg === undefined ? "" : fmt(x.weight_kg), done: true }));
    for (let i = logged.length; i < e.sets; i++) P.sets[id].push({ reps: String(e.target_reps), weight: w === null || w === undefined ? "" : fmt(w), done: false });
    P.saved[id] = true;
  } else {
    P.sets[id] = Array.from({ length: e.sets }, () => ({ reps: String(e.target_reps), weight: w === null || w === undefined ? "" : fmt(w), done: false }));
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
  if (P.summary) { renderSummary(); return; }
  const id = P.items[P.idx], e = entryOf(id), ex = e.exercise, sets = ensureSets(id);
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
      <div class="muted small">Hit ${e.target_reps} reps on every set of every planned session this week. When the week closes your target moves up (reps climb to 13, then the weight goes up).${ex.is_assisted ? " Assisted machine: less assistance is harder, so log the assistance you used." : ""}</div>
      ${e.week ? `<div class="small" style="margin-top:8px"><b>This week:</b> ${e.week.sessions_done} of ${e.week.expected} session${e.week.expected === 1 ? "" : "s"} done</div>` : ""}
      ${e.adjust_note ? `<div class="small" style="margin-top:8px">&#128260; ${esc(e.adjust_note)}</div>` : ""}
      <button class="btn secondary small" data-act="lock-toggle" style="margin-top:10px">${e.locked ? "&#128274; Fixed (tap to let it adapt)" : "Keep this exercise fixed"}</button></div>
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
    if (!sets[i] || sets[i].done) return;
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
    const r = await api("PUT", `/v1/gym/plan/${id}/log`, { sets, confirmed: !!P.weightsOk[id] });
    P.weightsOk[id] = false;
    if (r.status === "confirm_weights") { confirmWeights(id, r, doneIdx, () => plMark()); return; }
    P.editing[id] = false; delete P.sets[id];
    await refreshCore();
    ensureSets(id);
    coachSay(`Updated your <b>${esc(e.exercise.name)}</b> sets: ${sets.map((x) => `${x.reps}&times;${x.weight_kg === null ? "BW" : fmt(x.weight_kg) + "kg"}`).join(", ")}.${r.new_record ? ` &#127941; <b>New personal record!</b>` : ""}`);
    if (r.milestone) openMilestone(r.milestone, id);
    toast("Changes saved.");
    renderPlayer();
  } catch (er) { toast(er.message, true); }
}

function finishWorkout() { P.summary = true; P.rest = null; store.del("wip"); renderPlayer(); }

async function closePlayer(finished) {
  const unsaved = P.items.some((id) => !P.saved[id] && (P.sets[id] || []).some((s) => s.done));
  if (!finished && !P.summary && unsaved && !confirm("You have sets that are not saved yet. They stay on this phone and come back when you reopen the workout. Close it for now?")) return;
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

const actions = {
  panel: (d) => showPanel(d.name),
  today: openToday,
  back: () => { if (S.back === "pl") closeSheet(); else showPanel(S.panel || "today"); },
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
  "pl-swap": () => openSwap(P.items[P.idx]),
  "rest-add": () => { if (P.rest) { P.rest.end += 15000; P.rest.total += 15; renderRest(); } },
  "rest-skip": () => { P.rest = null; renderRest(); },
  "water-add": (d) => setWater(S.water.glasses + parseInt(d.d, 10)),
  "water-set": (d) => { const n = parseInt(d.n, 10); setWater(n === S.water.glasses ? n - 1 : n); },
  "swap-search": (d) => openSwap(d.id, $("sw-q").value.trim(), $("sw-staples").checked ? "true" : ""),
  "do-swap": async (d) => {
    const from = S.entries[d.id] ? S.entries[d.id].exercise.name : "the exercise";
    try {
      const r = await api("POST", `/v1/gym/plan/${d.id}/swap`, { exercise_id: d.ex });
      delete P.sets[d.id]; delete P.saved[d.id];
      await refreshCore(); coachSay(`Swapped <b>${esc(from)}</b> for <b>${esc(r.exercise.name)}</b>.`);
      afterChange(); toast("Exercise swapped.");
    } catch (e) { toast(e.message, true); }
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
  "do-pause": doPause,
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
    if (!confirm("Remove this person's access?")) return;
    try { await api("DELETE", `/v1/relationships/${d.id}`); loadPeople(); } catch (e) { toast(e.message, true); }
  },
  "sign-out": async () => {
    try { window.google?.accounts?.id?.disableAutoSelect(); } catch { /* ignore */ }
    try { await api("POST", "/v1/auth/logout", { refresh_token: RT }); } catch { /* ending the local session is the point */ }
    signedOut();
  },
  "delete-account": () => openSheet(`<h1 class="panel-title">Delete your account?</h1><p class="muted">This permanently deletes your plan and history. Type DELETE to confirm.</p><input id="del-in" placeholder="DELETE" autocomplete="off"><div style="height:12px"></div><button class="btn danger" data-act="confirm-delete">Delete forever</button>`, "panel"),
  "confirm-delete": async () => {
    try { await api("DELETE", "/v1/account", { confirm: $("del-in").value }); signedOut(); toast("Account deleted."); }
    catch (e) { toast(e.message, true); }
  },
};

document.addEventListener("click", (ev) => {
  const el = ev.target.closest("[data-act]");
  if (!el) { if (ev.target === $("sheet")) closeSheet(); return; }
  const fn = actions[el.dataset.act];
  if (fn) fn(el.dataset, el);
});

document.addEventListener("submit", (ev) => {
  if (ev.target.id === "onboard-form") submitOnboarding(ev);
  else if (ev.target.id === "chat-form") sendChat(ev);
});

document.addEventListener("change", (ev) => {
  const id = ev.target.id;
  if (id === "lib-muscle") { S.lib.muscle = ev.target.value; libSearch(true); }
  else if (id === "lib-level") { S.lib.level = ev.target.value; libSearch(true); }
  else if (id === "lib-cur") { S.lib.curated = ev.target.value; libSearch(true); }
});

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
  if (ev.target.id === "lib-q") { clearTimeout(libTimer); libTimer = setTimeout(() => { S.lib.q = ev.target.value.trim(); libSearch(true); }, 300); }
});

(async () => {
  const invite = new URLSearchParams(location.search).get("invite");
  initGoogle();
  if (invite) { await openInviteLink(invite); return; }
  if (!AT) { view("auth"); return; }
  try { await route(); }
  catch (e) {
    if (e && (e.status === 401 || e.status === 403)) signedOut("Your session ended. Please sign in again.");
    else { view("auth"); showAuthError(e.message || "Couldn't reach the server."); }
  }
})();
