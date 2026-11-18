import "./admin.css";

const API = import.meta.env.VITE_API_URL || "";
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const num = (n) => (n === null || n === undefined ? "—" : Number(n).toLocaleString("en-US"));
const BLUE = "#60a5fa", VIOLET = "#a78bfa", GREEN = "#4ade80", AMBER = "#fbbf24", RED = "#ff6b6b", GRAY = "#9aa1ab", WHITE = "rgba(255,255,255,.85)";

const store = {
  get(k) { try { return localStorage.getItem(k); } catch { return null; } },
  set(k, v) { try { localStorage.setItem(k, v); } catch { /* storage unavailable */ } },
  del(k) { try { localStorage.removeItem(k); } catch { /* storage unavailable */ } },
};
let AT = store.get("adm_at"), RT = store.get("adm_rt"), DEV = store.get("adm_dev");
if (!DEV) { DEV = (crypto.randomUUID && crypto.randomUUID()) || String(Date.now()) + Math.random().toString(16).slice(2); store.set("adm_dev", DEV); }
const setTokens = (d) => { AT = d.access_token; RT = d.refresh_token; store.set("adm_at", AT); store.set("adm_rt", RT); };
const clearTokens = () => { AT = RT = null; store.del("adm_at"); store.del("adm_rt"); };

let refreshing = null;
async function refreshTokens() {
  if (!RT) throw Object.assign(new Error("Please sign in again."), { status: 401 });
  if (!refreshing) {
    refreshing = (async () => {
      let r;
      try { r = await fetch(API + "/v1/auth/refresh", { method: "POST", headers: { "Content-Type": "application/json", "X-Device-Id": DEV }, body: JSON.stringify({ refresh_token: RT }) }); }
      catch { throw Object.assign(new Error("Can't reach the server."), { status: 0 }); }
      if (!r.ok) throw Object.assign(new Error("Please sign in again."), { status: r.status === 400 || r.status === 401 || r.status === 403 ? 401 : r.status });
      setTokens(await r.json());
    })().finally(() => { refreshing = null; });
  }
  return refreshing;
}

async function api(method, path, body, retried) {
  const headers = { "X-Device-Id": DEV };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (AT) headers.Authorization = "Bearer " + AT;
  let res;
  try { res = await fetch(API + path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) }); }
  catch { throw Object.assign(new Error("Can't reach the server."), { status: 0 }); }
  if (res.status === 401 && !retried && RT && !path.startsWith("/v1/auth/")) {
    try { await refreshTokens(); } catch (e) { if (e.status === 401) showSignin("Your session ended. Sign in again."); throw e; }
    return api(method, path, body, true);
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw Object.assign(new Error((data.error && data.error.message) || "Something went wrong."), { status: res.status });
  return data;
}
const get = (p) => api("GET", p);

const ICONS = {
  server: "M4 4h16v6H4zM4 14h16v6H4zM8 7h.01M8 17h.01",
  grid: "M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z",
  trend: "M3 17l6-6 4 4 8-8M15 7h6v6",
  layers: "M12 3l9 5-9 5-9-5zM3 13l9 5 9-5M3 17l9 5 9-5",
  chat: "M4 5h16v11H9l-5 4z",
  clock: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 7v5l3 2",
  rocket: "M5 19c0-3 1-5 3-7l5-5c3-3 6-3 6-3s0 3-3 6l-5 5c-2 2-4 3-7 3zM9 15l-3 3M14 10a1 1 0 1 0 0-.1",
  funnel: "M3 5h18l-7 8v6l-4-2v-4z",
  users: "M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM2 21c0-4 3-6 7-6s7 2 7 6M17 4a4 4 0 0 1 0 7M22 21c0-3-2-5-4-5.6",
  shield: "M12 3l8 3v6c0 5-3 8-8 9-5-1-8-4-8-9V6z",
  cal: "M4 6h16v14H4zM4 10h16M8 3v4M16 3v4",
  link: "M10 14a4 4 0 0 0 6 0l3-3a4 4 0 0 0-6-6l-1 1M14 10a4 4 0 0 0-6 0l-3 3a4 4 0 0 0 6 6l1-1",
  person: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21c0-4 4-6 8-6s8 2 8 6",
};
const icon = (k) => `<svg viewBox="0 0 24 24" class="ic"><path d="${ICONS[k]}"/></svg>`;

const PAGES = [
  { id: "overview", title: "Overview", icon: "grid", range: true, compare: true },
  { id: "growth", title: "Growth", icon: "trend", range: true },
  { id: "levels", title: "Levels & plans", icon: "layers" },
  { id: "engagement", title: "Engagement", icon: "chat" },
  { id: "time", title: "Time in app", icon: "clock" },
  { id: "features", title: "Features", icon: "rocket" },
  { id: "funnels", title: "Funnels", icon: "funnel" },
  { id: "coach", title: "Coach interest", icon: "users" },
  { id: "reliability", title: "Reliability", icon: "shield" },
  { id: "server", title: "Server load", icon: "server" },
  { id: "weekly", title: "Weekly engine", icon: "cal" },
  { id: "invites", title: "Invite links", icon: "link" },
  { id: "people", title: "People", icon: "person" },
];

const S = { days: 30, cmp: false, page: "overview", serverHours: 6, usersQ: "", usersLevel: "", usersPlan: "", usersSource: "", usersPage: 1, token: 0 };

function niceMax(v) {
  if (v <= 4) return 4;
  const p = Math.pow(10, Math.floor(Math.log10(v)));
  const m = v / p;
  return (m <= 1 ? 1 : m <= 2 ? 2 : m <= 2.5 ? 2.5 : m <= 5 ? 5 : 10) * p;
}
const short = (n) => (n >= 10000 ? (n / 1000).toFixed(0) + "k" : num(n));
let uid = 0;

function xLabels(labels, n) {
  const step = Math.max(1, Math.ceil(labels.length / n));
  return labels.map((l, i) => ({ l, i })).filter((x) => x.i % step === 0 || x.i === labels.length - 1);
}
const dLabel = (iso) => { const d = new Date(iso + "T00:00:00"); return d.toLocaleDateString("en-GB", { day: "numeric", month: "short" }); };

function lineChart({ labels, series, height = 250, area = true }) {
  const W = 640, H = height, L = 40, R = 12, T = 10, B = 26;
  const id = "g" + ++uid;
  const n = labels.length;
  const all = series.flatMap((s) => s.values);
  const top = niceMax(Math.max(1, ...all));
  const x = (i) => L + (n === 1 ? 0 : (i * (W - L - R)) / (n - 1));
  const y = (v) => T + (H - T - B) * (1 - v / top);
  let svg = `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img">`;
  svg += `<defs>${series.map((s, k) => `<linearGradient id="${id}${k}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${s.color}" stop-opacity=".45"/><stop offset="1" stop-color="${s.color}" stop-opacity="0"/></linearGradient>`).join("")}</defs>`;
  for (let k = 0; k <= 4; k++) {
    const v = (top * k) / 4, yy = y(v);
    svg += `<line x1="${L}" x2="${W - R}" y1="${yy}" y2="${yy}" stroke="#2a2d33" stroke-width="1" ${k === 0 ? "" : 'stroke-dasharray="3 4"'}/><text class="axis" x="${L - 6}" y="${yy + 4}" text-anchor="end">${short(Math.round(v * 10) / 10)}</text>`;
  }
  xLabels(labels, 6).forEach(({ l, i }) => { svg += `<text class="axis" x="${x(i)}" y="${H - 6}" text-anchor="${i === 0 ? "start" : i === n - 1 ? "end" : "middle"}">${esc(l)}</text>`; });
  series.forEach((s, k) => {
    if (!s.values.length) return;
    let d = `M${x(0)},${y(s.values[0])}`;
    for (let i = 1; i < n; i++) { const mx = (x(i - 1) + x(i)) / 2; d += ` C${mx},${y(s.values[i - 1])} ${mx},${y(s.values[i])} ${x(i)},${y(s.values[i])}`; }
    if (area && s.area !== false && !s.dashed) svg += `<path d="${d} L${x(n - 1)},${y(0)} L${x(0)},${y(0)} Z" fill="url(#${id}${k})"/>`;
    svg += `<path d="${d}" fill="none" stroke="${s.color}" stroke-width="2.2" stroke-linecap="round" ${s.dashed ? 'stroke-dasharray="5 5" opacity=".7"' : ""}/>`;
  });
  const bw = (W - L - R) / Math.max(1, n - 1);
  for (let i = 0; i < n; i++) {
    const tip = `<b>${esc(labels[i])}</b>` + series.map((s) => `<br><span style="color:${s.color}">●</span> ${esc(s.name)}: ${num(s.values[i])}`).join("");
    svg += `<rect x="${x(i) - bw / 2}" y="${T}" width="${bw}" height="${H - T - B}" fill="transparent" data-tip="${esc(tip)}"/>`;
  }
  return svg + "</svg>";
}

function barChart({ labels, series, height = 250 }) {
  const W = 640, H = height, L = 40, R = 8, T = 10, B = 26;
  const n = labels.length, m = series.length;
  const top = niceMax(Math.max(1, ...series.flatMap((s) => s.values)));
  const gw = (W - L - R) / n, bw = Math.max(2, Math.min(18, (gw * 0.7) / m));
  const y = (v) => T + (H - T - B) * (1 - v / top);
  let svg = `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img">`;
  for (let k = 0; k <= 4; k++) { const v = (top * k) / 4, yy = y(v); svg += `<line x1="${L}" x2="${W - R}" y1="${yy}" y2="${yy}" stroke="#2a2d33"/><text class="axis" x="${L - 6}" y="${yy + 4}" text-anchor="end">${short(Math.round(v))}</text>`; }
  xLabels(labels, 8).forEach(({ l, i }) => { svg += `<text class="axis" x="${L + gw * i + gw / 2}" y="${H - 6}" text-anchor="middle">${esc(l)}</text>`; });
  for (let i = 0; i < n; i++) {
    const tip = `<b>${esc(labels[i])}</b>` + series.map((s) => `<br><span style="color:${s.color}">●</span> ${esc(s.name)}: ${num(s.values[i])}`).join("");
    svg += `<g data-tip="${esc(tip)}"><rect x="${L + gw * i}" y="${T}" width="${gw}" height="${H - T - B}" fill="transparent"/>`;
    series.forEach((s, k) => {
      const bx = L + gw * i + (gw - bw * m - (m - 1) * 2) / 2 + k * (bw + 2), by = y(s.values[i]);
      svg += `<rect x="${bx}" y="${by}" width="${bw}" height="${Math.max(0, y(0) - by)}" rx="3" fill="${s.color}"/>`;
    });
    svg += "</g>";
  }
  return svg + "</svg>";
}

function stackedBars({ labels, keys, colors, names, rows, height = 240 }) {
  const W = 640, H = height, L = 12, R = 12, T = 10, B = 26;
  const n = labels.length;
  const tops = rows.map((r) => keys.reduce((a, k) => a + (r[k] || 0), 0));
  const top = niceMax(Math.max(1, ...tops));
  const gw = (W - L - R) / n, bw = Math.min(64, gw * 0.6);
  let svg = `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img">`;
  for (let k = 0; k <= 4; k++) { const yy = T + ((H - T - B) * k) / 4; svg += `<line x1="${L}" x2="${W - R}" y1="${yy}" y2="${yy}" stroke="#2a2d33"/>`; }
  rows.forEach((r, i) => {
    let acc = 0;
    const tip = `<b>${esc(labels[i])}</b>` + keys.map((k) => `<br><span style="color:${colors[k]}">●</span> ${esc(names[k])}: ${num(r[k] || 0)}`).join("");
    svg += `<g data-tip="${esc(tip)}"><rect x="${L + gw * i}" y="${T}" width="${gw}" height="${H - T - B}" fill="transparent"/>`;
    keys.forEach((k) => {
      const v = r[k] || 0, h = ((H - T - B) * v) / top, yy = H - B - ((H - T - B) * acc) / top - h;
      if (v) svg += `<rect x="${L + gw * i + (gw - bw) / 2}" y="${yy}" width="${bw}" height="${h}" fill="${colors[k]}"/>`;
      acc += v;
    });
    svg += `<text class="axis" x="${L + gw * i + gw / 2}" y="${H - 6}" text-anchor="middle">${esc(labels[i])}</text></g>`;
  });
  return svg + "</svg>";
}

function donut({ parts, big, small, size = 170 }) {
  const total = parts.reduce((a, p) => a + p.value, 0) || 1;
  const r = 60, c = 2 * Math.PI * r;
  let off = 0, arcs = "";
  parts.forEach((p) => {
    const len = (p.value / total) * c;
    arcs += `<circle r="${r}" cx="90" cy="90" fill="none" stroke="${p.color}" stroke-width="22" stroke-dasharray="${Math.max(0, len - 2)} ${c - Math.max(0, len - 2)}" stroke-dashoffset="${-off}" transform="rotate(-90 90 90)" data-tip="${esc(p.label)}: ${num(p.value)}"/>`;
    off += len;
  });
  return `<svg viewBox="0 0 180 180" width="${size}" height="${size}" role="img"><circle r="${r}" cx="90" cy="90" fill="none" stroke="#1d2024" stroke-width="22"/>${arcs}<text x="90" y="88" text-anchor="middle" fill="#f2f4f7" font-size="26" font-weight="800">${esc(big)}</text><text x="90" y="108" text-anchor="middle" class="axis">${esc(small)}</text></svg>`;
}

function spark(values, color = BLUE) {
  if (!values || values.length < 2) return "";
  const W = 100, H = 30, top = Math.max(1, ...values), lo = Math.min(...values);
  const span = Math.max(1, top - lo);
  const pts = values.map((v, i) => [(i * W) / (values.length - 1), H - 3 - ((v - lo) / span) * (H - 8)]);
  const d = pts.map((p, i) => (i ? "L" : "M") + p[0].toFixed(1) + "," + p[1].toFixed(1)).join(" ");
  const id = "s" + ++uid;
  return `<svg viewBox="0 0 ${W} ${H}" width="84" height="26" aria-hidden="true"><defs><linearGradient id="${id}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${color}" stop-opacity=".4"/><stop offset="1" stop-color="${color}" stop-opacity="0"/></linearGradient></defs><path d="${d} L${W},${H} L0,${H} Z" fill="url(#${id})"/><path d="${d}" fill="none" stroke="${color}" stroke-width="1.8"/></svg>`;
}

function badge(pct, invert) {
  if (pct === null || pct === undefined) return `<span class="badge flat">—</span>`;
  const up = pct > 0, down = pct < 0;
  const good = invert ? down : up, bad = invert ? up : down;
  return `<span class="badge ${good ? "up" : bad ? "down" : "flat"}">${up ? "+" : ""}${pct}%</span>`;
}

function kpi(c, { invert = false } = {}) {
  const v = c.value === null || c.value === undefined ? `<span class="muted">—</span>` : `${num(c.value)}${c.suffix ? `<small>${esc(c.suffix)}</small>` : ""}`;
  return `<div class="card kpi"><div class="l">${esc(c.label)}</div><div class="v">${v}</div><div class="foot">${c.note ? `<span class="muted small">${esc(c.note)}</span>` : badge(c.change_pct, invert)}${spark(c.spark, invert ? RED : BLUE)}</div></div>`;
}

const empty = (title, text) => `<div class="empty"><b>${esc(title)}</b>${esc(text)}</div>`;
const card = (title, body, right = "") => `<div class="card"><div class="head"><h2>${esc(title)}</h2>${right}</div>${body}</div>`;
const legend = (items) => `<div class="legend">${items.map(([c, t]) => `<span><i style="background:${c}"></i>${esc(t)}</span>`).join("")}</div>`;
const ago = (iso) => {
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  return s < 90 ? "just now" : s < 5400 ? Math.round(s / 60) + "m ago" : s < 129600 ? Math.round(s / 3600) + "h ago" : Math.round(s / 86400) + "d ago";
};

function errorsTable(groups) {
  if (!groups.length) return empty("No errors", "Nothing has been recorded in this period.");
  return `<div class="table-wrap"><table><thead><tr><th>Error</th><th>Endpoint</th><th class="num">Count</th><th class="num">People</th><th class="num">Last seen</th></tr></thead><tbody>${groups.map((g) => `<tr><td>${esc(g.message)}</td><td class="muted">${esc(g.endpoint || "—")}</td><td class="num">${num(g.count)}</td><td class="num">${num(g.people)}</td><td class="num muted">${ago(g.last_seen)}</td></tr>`).join("")}</tbody></table></div>`;
}

const rangeDays = () => Math.max(7, S.days);

async function pageOverview() {
  const days = rangeDays();
  const [d, ts] = await Promise.all([get(`/v1/admin/overview?days=${days}`), S.cmp ? get(`/v1/admin/timeseries?days=${days * 2}`) : Promise.resolve(null)]);
  const labels = d.charts.dau.map((p) => dLabel(p.date));
  const series = [{ name: "Active users", color: BLUE, values: d.charts.dau.map((p) => p.value) }];
  if (ts) series.push({ name: "Previous period", color: WHITE, dashed: true, values: ts.engaged.slice(0, days).map((p) => p.value) });
  const barDays = Math.min(days, 21);
  const su = d.charts.signups.slice(-barDays), de = d.charts.deletions.slice(-barDays);
  const h = d.health;
  const pill = (t, ok, warn) => `<span class="chip ${ok ? "ok" : warn ? "warn" : "bad"}">${esc(t)}</span>`;
  $("updated").textContent = "Updated " + istTime();
  return `<div class="grid g8">${d.cards.map((c) => kpi(c, { invert: c.key === "deletions_today" })).join("")}</div>
    <div class="grid g2">
      ${card(`Daily active users, last ${days} days`, lineChart({ labels, series }), legend([[BLUE, "Active (logged a set)"], ...(ts ? [[WHITE, "Previous period"]] : [])]))}
      ${card("Sign-ups vs deletions per day", barChart({ labels: su.map((p) => dLabel(p.date)), series: [{ name: "Sign-ups", color: BLUE, values: su.map((p) => p.value) }, { name: "Deletions", color: RED, values: de.map((p) => p.value) }] }), legend([[BLUE, "Sign-ups"], [RED, "Deletions"]]))}
    </div>
    <div class="grid g2">
      ${card("System health", `<div class="row" style="flex-wrap:wrap;gap:8px">${pill("Database " + h.database, h.database === "ok")}${pill(num(h.exercises_loaded) + " exercises loaded", h.exercises_loaded > 0)}${pill(num(h.errors_last_hour) + " errors in the last hour", h.errors_last_hour === 0, h.errors_last_hour < 5)}${d.server ? pill("Server " + ({ healthy: "healthy", busy: "busy", upgrade: "needs a bigger size" }[d.server.state]), d.server.state === "healthy", d.server.state === "busy") : ""}</div><p class="muted small" style="margin:14px 0 0">Health for each feature starts when request tracking ships.</p>`)}
      ${card("Newest errors", errorsTable(d.errors))}
    </div>
    <p class="muted small">"Active" means the person logged at least one set that day. People who joined from an invite link are counted as users everywhere, and "Invited by link" shows how many. Time in app and screen use start when tracking ships.</p>`;
}


const signed = (n) => (n === null || n === undefined ? "\u2014" : (n > 0 ? "+" : "") + n + "%");

function progressSection(p) {
  if (p.mean_growth_pct === null) {
    return card("Strength progress", empty("Not enough training history yet", `${num(p.users_with_sets)} people have logged sets. A person counts once a lift has been logged in two weeks at least 14 days apart.`));
  }
  const maxH = Math.max(1, ...p.histogram.map((h) => h.people));
  const hist = p.histogram.map((h) => `<div class="hb"><span class="small muted" style="width:150px">${esc(h.label)}</span><div class="grow bar"><i style="width:${(h.people / maxH) * 100}%;background:${BLUE}"></i></div><span class="small" style="width:36px;text-align:right">${num(h.people)}</span></div>`).join("");
  const rows = (list) => list.map((r) => `<tr><td>${esc(r.label)}</td><td class="num">${num(r.people)}</td><td class="num">${signed(r.mean_growth_pct)}</td></tr>`).join("");
  const split = `<div style="display:flex;height:10px;border-radius:99px;overflow:hidden;margin:12px 0 8px"><i style="width:${p.improved_pct}%;background:${GREEN}"></i><i style="width:${p.same_pct}%;background:${GRAY}"></i><i style="width:${p.declined_pct}%;background:${RED}"></i></div>${legend([[GREEN, `Improved ${p.improved_pct}%`], [GRAY, `About the same ${p.same_pct}%`], [RED, `Declined ${p.declined_pct}%`]])}`;
  return `<div class="grid g3" style="grid-template-columns:1.2fr 1fr 1fr">
      <div class="card"><div class="l muted small">Average strength growth, all people</div><div style="font-size:44px;font-weight:800;letter-spacing:-1px;margin:6px 0">${signed(p.mean_growth_pct)}</div>
        <div class="muted small">One number for everyone: ${num(p.eligible_users)} of ${num(p.users_with_sets)} people with logged sets.</div>
        <div class="row small" style="margin-top:12px;gap:18px"><span><b>${signed(p.median_growth_pct)}</b> <span class="muted">median</span></span><span><b>${signed(p.mean_weekly_pct)}</b> <span class="muted">per week</span></span></div>${split}</div>
      ${card("By level", `<div class="table-wrap"><table><thead><tr><th>Level</th><th class="num">People</th><th class="num">Avg growth</th></tr></thead><tbody>${rows(p.by_level)}</tbody></table></div>`)}
      ${card("By time training", `<div class="table-wrap"><table><thead><tr><th>Time</th><th class="num">People</th><th class="num">Avg growth</th></tr></thead><tbody>${rows(p.by_tenure)}</tbody></table></div>`)}
    </div>
    <div class="grid g3">${card("How people are spread", hist)}${card("By how they joined", `<div class="table-wrap"><table><thead><tr><th>Joined</th><th class="num">People</th><th class="num">Avg growth</th></tr></thead><tbody>${rows(p.by_source)}</tbody></table></div>`)}${card("How this is measured", `<p class="muted small" style="line-height:1.6;margin:0">${esc(p.note)}</p>`)}</div>`;
}

async function pageGrowth() {
  const [d, pg] = await Promise.all([get(`/v1/admin/timeseries?days=${rangeDays()}`), get("/v1/admin/progress")]);
  const labels = d.total_users.map((p) => dLabel(p.date));
  const barDays = Math.min(d.days, 30);
  const su = d.signups.slice(-barDays), de = d.deletions.slice(-barDays);
  const t = d.totals;
  return `${progressSection(pg)}<div class="grid g5" style="margin-top:14px">
      ${kpi({ label: "Sign-ups", value: t.signups, spark: d.signups.map((p) => p.value) })}
      ${kpi({ label: "Deletions", value: t.deletions, spark: d.deletions.map((p) => p.value) }, { invert: true })}
      ${kpi({ label: "Net growth", value: t.net, spark: d.total_users.map((p) => p.value) })}
      ${kpi({ label: "Deletion rate", value: t.deletion_rate_pct, suffix: "%", spark: [] })}
      ${kpi({ label: "Invited by link", value: t.invited, spark: d.invited.map((p) => p.value) })}
    </div>
    <div class="grid g2">
      ${card("Total users", lineChart({ labels, series: [{ name: "Total users", color: BLUE, values: d.total_users.map((p) => p.value) }] }))}
      ${card("Sign-ups and deletions per day", barChart({ labels: su.map((p) => dLabel(p.date)), series: [{ name: "Sign-ups", color: BLUE, values: su.map((p) => p.value) }, { name: "Deletions", color: RED, values: de.map((p) => p.value) }] }), legend([[BLUE, "Sign-ups"], [RED, "Deletions"]]))}
    </div>
    ${card("Day by day", `<div class="table-wrap"><table><thead><tr><th>Date</th><th class="num">Sign-ups</th><th class="num">Deletions</th><th class="num">Net</th><th class="num">Invited</th><th class="num">Active</th><th class="num">Total users</th></tr></thead><tbody>${d.rows.map((r) => `<tr><td>${dLabel(r.date)}</td><td class="num">${num(r.signups)}</td><td class="num">${num(r.deletions)}</td><td class="num">${r.net > 0 ? "+" : ""}${num(r.net)}</td><td class="num">${num(r.invited)}</td><td class="num">${num(r.active)}</td><td class="num">${num(r.total)}</td></tr>`).join("")}</tbody></table></div>`)}`;
}

const LEVEL_COLOR = { easy: BLUE, medium: VIOLET, hard: GREEN, pro: AMBER };

async function pageLevels() {
  const d = await get("/v1/admin/levels");
  if (!d.total) return card("Levels & plans", empty("No onboarded users yet", "This fills in as people finish setup."));
  const max = Math.max(1, ...d.levels.map((l) => l.users));
  const bars = d.levels.map((l) => `<div class="hb"><div class="grow"><div class="fill" style="width:${Math.max(8, (l.users / max) * 100)}%;background:${LEVEL_COLOR[l.level]}">${esc(l.label)}: ${num(l.users)} users</div></div><span class="muted" style="width:44px;text-align:right">${l.pct}%</span></div>`).join("");
  const plan = d.plans;
  const newRows = d.new_signups_30d;
  return `<div class="grid g3" style="grid-template-columns:2fr 1.1fr 1fr">
      ${card("Users per level", bars)}
      ${card("3-day vs 6-day split", `<div class="donut-wrap">${donut({ parts: plan.map((p, i) => ({ label: p.label, value: p.users, color: i ? VIOLET : BLUE })), big: num(d.total), small: "total lifters" })}<div class="donut-legend">${plan.map((p, i) => `<div><i style="background:${i ? VIOLET : BLUE}"></i>${esc(p.label)} plan: ${p.pct}% (${num(p.users)})</div>`).join("")}</div></div>`)}
      ${card("Chosen by new sign-ups (30 days)", newRows.total ? newRows.levels.map((l) => `<div style="margin-bottom:12px"><div class="row small"><span class="grow">${esc(l.label)}</span><span class="muted">${l.pct}%</span></div><div class="bar"><i style="width:${l.pct}%;background:${LEVEL_COLOR[l.level]}"></i></div></div>`).join("") : empty("No new sign-ups", "Nobody joined in the last 30 days."))}
    </div>
    <div class="grid g2">
      ${card("Level by plan", `<div class="table-wrap"><table><thead><tr><th>Level</th><th class="num">3-day plan</th><th class="num">6-day plan</th><th class="num">Total</th><th class="num">Share</th></tr></thead><tbody>${d.matrix.map((m, i) => `<tr><td>${esc(m.label)}</td><td class="num">${num(m.ppl_3day)}</td><td class="num">${num(m.ppl_6day)}</td><td class="num">${num(m.ppl_3day + m.ppl_6day)}</td><td class="num">${d.levels[i].pct}%</td></tr>`).join("")}</tbody></table></div>`)}
      ${card("Signed up themselves vs invited by link", `<div class="table-wrap"><table><thead><tr><th>Level</th><th class="num">Signed up themselves</th><th class="num">Invited by link</th></tr></thead><tbody>${d.by_source.map((x) => `<tr><td>${esc(x.label)}</td><td class="num">${num(x.self)}</td><td class="num">${num(x.invited)}</td></tr>`).join("")}</tbody></table></div>`)}
    </div>
    ${card("Level mix over time and level changes", empty("Collecting", "Level changes start being counted when tracking ships."))}`;
}

const DEC = { progress: ["Moved up", BLUE], hold: ["Held", VIOLET], ease_back: ["Eased back", GREEN], paused: ["Paused", AMBER], locked: ["Locked", GRAY] };

async function pageWeekly() {
  const d = await get("/v1/admin/weekly-engine");
  const chipClass = { green: "ok", idle: "", amber: "warn", red: "bad" }[d.status] || "";
  const label = { green: "Healthy", idle: "Waiting for data", amber: "Check", red: "Problem" }[d.status];
  const keys = d.decisions.filter((k) => DEC[k]);
  const sum = (k) => d.weeks.reduce((a, w) => a + (w[k] || 0), 0);
  const total = d.weeks.reduce((a, w) => a + w.total, 0);
  const pct = (n) => (total ? Math.round((n / total) * 100) : 0);
  const colors = Object.fromEntries(keys.map((k) => [k, DEC[k][1]])), names = Object.fromEntries(keys.map((k) => [k, DEC[k][0]]));
  const cards = [["Total reviews", total, ""], ...keys.map((k) => [DEC[k][0], pct(sum(k)) + "%", num(sum(k))])];
  return `<div class="card"><div class="banner"><span class="chip ${chipClass}">${esc(label)}</span><span class="muted">${d.last_run ? `Last run ${ago(d.last_run)} · ${num(d.this_week_reviews)} reviews this week` : "No weekly review has run yet."}</span></div><div class="reasons">${d.reasons.map((r) => `<span>✓ ${esc(r)}</span>`).join("")}</div></div>
    <div class="grid g5" style="margin-top:14px">${cards.map(([l, v, b]) => `<div class="card kpi"><div class="l">${esc(l)}</div><div class="v">${typeof v === "number" ? num(v) : esc(v)}</div><div class="foot">${b ? `<span class="badge">${num(b)}</span>` : "<span></span>"}</div></div>`).join("")}</div>
    ${card("Weekly review outcomes (last 8 weeks)", d.weeks.length ? stackedBars({ labels: d.weeks.map((w) => dLabel(w.week_start)), keys, colors, names, rows: d.weeks }) : empty("No reviews yet", "The weekly review runs when someone opens their plan, logs a set or resumes."), legend(keys.map((k) => [colors[k], names[k]])))}
    <div class="grid g2" style="margin-top:14px">
      ${card("Overdue weeks", empty("Not measured yet", "Overdue reviews are checked once tracking and the daily self-test ship."))}
      ${card("Daily self-test", empty("Not running yet", "A daily check of the weekly rules will show 14 days of results here."))}
    </div>`;
}

const TYPE_COLOR = { coach: BLUE, parent: VIOLET, friend: GREEN, other: AMBER };

async function pageInvites() {
  const d = await get("/v1/admin/invites");
  const st = d.by_status;
  const pending = st.pending || 0, revoked = st.revoked || 0;
  const labels = d.per_day.map((p) => dLabel(p.date));
  const typeTotal = d.by_type.reduce((a, t) => a + t.count, 0);
  const creators = d.creators.length ? `<div class="table-wrap"><table><thead><tr><th>Masked email</th><th class="num">Created</th><th class="num">Accepted</th><th class="num">Pending</th><th class="num">Revoked</th><th class="num">Invitees trained</th><th class="num">Action</th></tr></thead><tbody>${d.creators.map((c) => `<tr><td data-email="${esc(c.user_id)}">${esc(c.email)}</td><td class="num">${num(c.created)}</td><td class="num" style="color:${GREEN}">${num(c.accepted)}</td><td class="num" style="color:${AMBER}">${num(c.pending)}</td><td class="num" style="color:${RED}">${num(c.revoked)}</td><td class="num">${num(c.trained)}</td><td class="num"><button class="btn secondary tiny" data-reveal="${esc(c.user_id)}">Reveal</button></td></tr>`).join("")}</tbody></table></div>` : empty("No invite links yet", "Links appear here when someone invites a coach, parent or friend.");
  return `<div class="grid g5">
      ${kpi({ label: "Created", value: d.total, spark: d.per_day.map((p) => p.value) })}
      ${kpi({ label: "Accepted", value: d.accepted, spark: [] })}
      ${kpi({ label: "Pending", value: pending, spark: [] })}
      ${kpi({ label: "Revoked", value: revoked, spark: [] }, { invert: true })}
      ${kpi({ label: "Accept rate", value: d.accept_rate_pct, suffix: d.accept_rate_pct === null ? "" : "%", spark: [] })}
    </div>
    <div class="grid g5">
      ${kpi({ label: "Invited people (accounts)", value: d.invitees.accounts, spark: [] })}
      ${kpi({ label: "Trained at least once", value: d.invitees.trained, spark: [] })}
      ${kpi({ label: "Active in the last 7 days", value: d.invitees.active_7d, spark: [] })}
      ${kpi({ label: "Trained share", value: d.invitees.trained_pct, suffix: d.invitees.trained_pct === null ? "" : "%", spark: [] })}
    </div>
    <div class="grid g2">
      ${card("Links created per day", lineChart({ labels, series: [{ name: "Created", color: BLUE, values: d.per_day.map((p) => p.value) }] }))}
      ${card("Split by relationship", `<div class="donut-wrap">${donut({ parts: d.by_type.map((t) => ({ label: t.type, value: t.count, color: TYPE_COLOR[t.type] })), big: num(typeTotal), small: "invites" })}<div class="donut-legend">${d.by_type.map((t) => `<div><i style="background:${TYPE_COLOR[t.type]}"></i>${esc(t.type[0].toUpperCase() + t.type.slice(1))} <span class="muted">${num(t.count)}</span></div>`).join("")}</div></div>`, `<span class="muted small">${num(d.total)} total</span>`)}
    </div>
    ${card("Who created links", `<div class="notice">Emails are masked. Clicking Reveal is recorded in the admin audit log.${d.avg_hours_to_accept !== null ? ` Invites are accepted after about ${d.avg_hours_to_accept} hours on average.` : ""}</div>${creators}<p class="muted small" style="margin:12px 0 0">${esc(d.note)}</p>`)}`;
}

async function pagePeople() {
  const p = new URLSearchParams({ page: S.usersPage });
  if (S.usersQ) p.set("q", S.usersQ);
  if (S.usersLevel) p.set("level", S.usersLevel);
  if (S.usersPlan) p.set("plan", S.usersPlan);
  if (S.usersSource) p.set("source", S.usersSource);
  const d = await get("/v1/admin/users?" + p);
  const pages = Math.max(1, Math.ceil(d.total / d.per_page));
  const opt = (v, cur, t) => `<option value="${v}" ${v === cur ? "selected" : ""}>${t}</option>`;
  return `<div class="card"><div class="row" style="flex-wrap:wrap;margin-bottom:12px"><input class="search" id="uq" placeholder="Search email" value="${esc(S.usersQ)}"><select class="sel" id="ul">${opt("", S.usersLevel, "All levels")}${opt("easy", S.usersLevel, "Beginner")}${opt("medium", S.usersLevel, "Little Experienced")}${opt("hard", S.usersLevel, "Pro")}${opt("pro", S.usersLevel, "Elite")}</select><select class="sel" id="up">${opt("", S.usersPlan, "All plans")}${opt("ppl_3day", S.usersPlan, "3-day")}${opt("ppl_6day", S.usersPlan, "6-day")}</select><select class="sel" id="us">${opt("", S.usersSource, "Everyone")}${opt("self", S.usersSource, "Signed up themselves")}${opt("invited", S.usersSource, "Invited by link")}</select><button class="btn secondary" id="usearch">Search</button></div>
    <div class="notice">Emails are masked. Reveal is logged. Showing counts and dates only, never workout details.</div>
    ${d.items.length ? `<div class="table-wrap"><table><thead><tr><th>Masked email</th><th>Type</th><th>Joined</th><th>Level</th><th>Plan</th><th>Last trained</th><th class="num">Days trained</th><th class="num">Action</th></tr></thead><tbody>${d.items.map((u) => `<tr><td data-email="${esc(u.user_id)}">${esc(u.email)}</td><td>${esc(u.source)}</td><td>${esc(u.joined || "—")}</td><td>${esc(u.level || "—")}</td><td>${esc(u.plan || "—")}</td><td>${esc(u.last_trained || "—")}</td><td class="num">${num(u.days_trained)}</td><td class="num"><button class="btn secondary tiny" data-reveal="${esc(u.user_id)}">Reveal</button></td></tr>`).join("")}</tbody></table></div>` : empty("No people found", "Try a different search.")}
    <div class="pager"><span class="muted small">${num(d.total)} people · page ${d.page} of ${pages}</span><button class="btn secondary tiny" id="uprev" ${d.page <= 1 ? "disabled" : ""}>Previous</button><button class="btn secondary tiny" id="unext" ${d.page >= pages ? "disabled" : ""}>Next</button></div></div>`;
}

const LEVEL_CLASS = ["ok", "warn", "bad"];
const LEVEL_COLOR_BAR = [GREEN, AMBER, RED];
const STATE = { healthy: ["Healthy", "ok", "The server has plenty of room."], busy: ["Getting busy", "warn", "The server is working hard. Keep an eye on it."], upgrade: ["Upgrade recommended", "bad", "The server is under strain. Increase its size."] };

function gauge(label, value, f, extra) {
  const level = f ? f.level : 0;
  const shown = value === null || value === undefined ? "\u2014" : value;
  const pct = Math.max(0, Math.min(100, Number(value) || 0));
  return `<div class="card kpi"><div class="l">${esc(label)}</div><div class="v">${shown}<small>${value === null || value === undefined ? "" : "%"}</small></div>
    <div class="bar" style="margin-top:10px"><i style="width:${pct}%;background:${LEVEL_COLOR_BAR[level]}"></i></div><div class="muted small" style="margin-top:8px">${esc(extra || "")}</div></div>`;
}

async function pageServer() {
  const d = await get(`/v1/admin/server?hours=${S.serverHours}`);
  const n = d.now, v = d.verdict, st = STATE[v.state];
  const f = Object.fromEntries(d.findings.map((x) => [x.key, x]));
  const labels = d.series.map((p) => new Date(p.ts).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "Asia/Kolkata" }));
  const col = (k) => d.series.map((p) => p[k] || 0);
  const seg = [1, 6, 24].map((h) => `<button data-shours="${h}" class="${h === d.hours ? "on" : ""}">${h === 24 ? "24 hours" : h + (h === 1 ? " hour" : " hours")}</button>`).join("");
  const chart = (title, series, extra = "") => card(title, d.series.length > 1 ? lineChart({ labels, series, height: 200 }) : empty("Not enough history yet", "Samples are recorded once a minute. A chart appears after a few minutes."), extra);
  return `<div class="card"><div class="banner"><span class="chip ${st[1]}" style="font-size:13px">${st[0]}</span><span class="muted">${st[2]}</span><span class="grow"></span><div class="seg" id="srange">${seg}</div></div>
      ${v.reasons.length ? `<div class="reasons" style="flex-direction:column;gap:6px">${v.reasons.map((r) => `<span>\u2022 ${esc(r)}</span>`).join("")}</div>` : ""}
      ${v.advice.length ? `<div class="notice" style="margin-top:12px"><b style="color:var(--text)">What to do:</b> ${v.advice.map(esc).join(" ")}</div>` : ""}
      <div class="muted small" style="margin-top:10px">${d.collector.recording ? `Recording every minute. ${num(d.collector.samples_24h)} samples in the last 24 hours.` : "History is not being recorded. Run scripts/collect_server_metrics.py every minute (see DEPLOY_FREE.md). Until then this page records a sample each time it is opened."}</div></div>
    <div class="grid g5" style="margin-top:14px">
      ${gauge("CPU", n.cpu_pct, f.cpu_pct, `${n.cpus} cores, load ${n.load5} (5 min)`)}
      ${gauge("Memory", n.mem_pct, f.mem_pct, `${num(n.mem_used_mb)} of ${num(n.mem_total_mb)} MB used`)}
      ${gauge("Swap", n.swap_pct, f.swap_pct, n.swap_total_mb ? `${num(n.swap_total_mb)} MB swap file` : "No swap file")}
      ${gauge("Disk", n.disk_pct, f.disk_pct, `${n.disk_used_gb} of ${n.disk_total_gb} GB used`)}
      ${gauge("Database connections", n.db_max ? Math.round((n.db_conns / n.db_max) * 100) : null, f.db_pct, n.db_max ? `${n.db_conns} of ${n.db_max} in use` : "Not available")}
    </div>
    <div class="grid g2">
      ${chart("CPU and memory", [{ name: "CPU %", color: BLUE, values: col("cpu_pct") }, { name: "Memory %", color: VIOLET, values: col("mem_pct") }], legend([[BLUE, "CPU"], [VIOLET, "Memory"]]))}
      ${chart("Requests per minute", [{ name: "Requests", color: GREEN, values: col("req_per_min") }])}
    </div>
    <div class="grid g2">
      ${chart("Slowest 5% of requests (ms)", [{ name: "p95 ms", color: AMBER, values: col("p95_ms") }])}
      ${card("What is using the memory", n.top_processes.length ? `<div class="table-wrap"><table><thead><tr><th>Program</th><th class="num">Processes</th><th class="num">Memory</th></tr></thead><tbody>${n.top_processes.map((p) => `<tr><td>${esc(p.name)}</td><td class="num">${num(p.processes)}</td><td class="num">${num(p.memory_mb)} MB</td></tr>`).join("")}</tbody></table></div>` : empty("No data", "Process list is not available."))}
    </div>
    ${card("When to make the server bigger", `<div class="table-wrap"><table><thead><tr><th>Sign</th><th class="num">Warning at</th><th class="num">Danger at</th><th class="num">Now</th><th>Then</th></tr></thead><tbody>${d.findings.map((x) => `<tr><td>${esc(x.label)}</td><td class="num">${x.amber_at}${esc(x.unit)}</td><td class="num">${x.red_at}${esc(x.unit)}</td><td class="num"><span class="chip ${LEVEL_CLASS[x.level]}">${x.value}${esc(x.unit)}</span></td><td class="muted small">${esc(x.advice || "No action needed")}</td></tr>`).join("")}</tbody></table></div>
      <p class="muted small" style="margin:12px 0 0">Busy for more than a quarter of the day, or in danger for 10 minutes or more, means it is time to upgrade. Highest in the last 24 hours: CPU ${d.peaks_24h.cpu_pct}%, memory ${d.peaks_24h.mem_pct}%, ${num(d.peaks_24h.req_per_min)} requests in one minute.</p>`)}`;
}

async function pageReliability() {
  const [h, e] = await Promise.all([get("/v1/admin/health"), get("/v1/admin/errors?days=14")]);
  const status = { green: ["Healthy", "ok"], amber: ["Check", "warn"], red: ["Problem", "bad"] }[h.status];
  return `<div class="grid g5">
      <div class="card kpi"><div class="l">Status</div><div class="v"><span class="chip ${status[1]}" style="font-size:14px">${status[0]}</span></div><div class="foot"><span class="muted small">Checked ${esc(h.checked_at.slice(11, 16))} IST</span></div></div>
      <div class="card kpi"><div class="l">Database</div><div class="v">${esc(h.database)}</div><div class="foot"><span></span></div></div>
      <div class="card kpi"><div class="l">Exercises loaded</div><div class="v">${num(h.exercises_loaded)}</div><div class="foot"><span></span></div></div>
      <div class="card kpi"><div class="l">Errors, last hour</div><div class="v">${num(h.errors_last_hour)}</div><div class="foot"><span></span></div></div>
    </div>
    ${card("Errors, last 14 days", errorsTable(e.groups))}
    <div class="card" style="margin-top:14px">${empty("Feature health, speed and checks", "Per-feature health, slow requests and the 5-minute checks start when request tracking ships.")}</div>`;
}

async function pageFeatures() {
  let d;
  try { d = await get("/v1/admin/gps?days=30"); } catch (e) { return card("GPS: runs, walks and cycles", empty("Not available", "The GPS feature is switched off on the server (GPS_ENABLED), or could not be read.")); }
  const labels = d.series.map((p) => dLabel(p.date));
  const kinds = ["run", "walk", "cycle"];
  return `<div class="grid g5">
      ${kpi({ label: "Activities, 30 days", value: d.activities, spark: d.series.map((p) => p.activities) })}
      ${kpi({ label: "People who recorded one", value: d.people, spark: d.series.map((p) => p.people) })}
      ${kinds.map((k) => kpi({ label: `${k[0].toUpperCase() + k.slice(1)}s (avg ${(d.by_kind[k].avg_distance_m / 1000).toFixed(1)} km)`, value: d.by_kind[k].count, spark: [] })).join("")}
    </div>
    ${card("GPS activities per day", d.series.length > 1 ? lineChart({ labels, series: [{ name: "Activities", color: GREEN, values: d.series.map((p) => p.activities) }, { name: "People", color: BLUE, values: d.series.map((p) => p.people) }], height: 220 }) : empty("No data yet", "Activities show up here once people record them."))}
    <div class="card" style="margin-top:14px">${empty("Other features", "Usage of the other features (workout player, swap, add exercise, water and more) needs the usage-event tracker, which has not shipped yet. GPS comes straight from the saved activities, so it is real. Routes and places are never shown here.")}</div>`;
}

const SOON = {
  engagement: ["Engagement", "Daily, weekly and monthly users, stickiness, retention and the time-of-day heat map. The first numbers (active users from sets logged) are on Overview. Full engagement needs the session tracker."],
  time: ["Time in app", "Total hours, average per person and per session, and a session length chart. This needs the session heartbeat, which has not shipped yet."],
  funnels: ["Funnels", "Onboarding and first-week funnels with drop-off. This needs the usage-event tracker."],
  coach: ["Coach interest", "How many people open the coming-soon coach chat and how many try to use it. This needs the usage-event tracker."],
};
const pageSoon = (id) => async () => card(SOON[id][0], empty("Collecting data soon", SOON[id][1]));

const LOADERS = { overview: pageOverview, growth: pageGrowth, levels: pageLevels, weekly: pageWeekly, invites: pageInvites, people: pagePeople, reliability: pageReliability, server: pageServer, engagement: pageSoon("engagement"), time: pageSoon("time"), features: pageFeatures, funnels: pageSoon("funnels"), coach: pageSoon("coach") };

function istTime() { return new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "Asia/Kolkata" }).format(new Date()) + " IST"; }

function buildNav() {
  $("nav").innerHTML = PAGES.map((p) => `<button class="nav-item${p.id === S.page ? " on" : ""}" data-page="${p.id}">${icon(p.icon)}<span>${esc(p.title)}</span></button>`).join("");
}

async function render(silent) {
  const page = PAGES.find((p) => p.id === S.page) || PAGES[0];
  const mine = ++S.token;
  $("title").textContent = page.title;
  document.title = page.title + " · Gym App Admin";
  buildNav();
  $("range").classList.toggle("hidden", !page.range);
  $("cmp-wrap").classList.toggle("hidden", !page.compare);
  if (!silent) $("view").innerHTML = `<div class="grid g8">${"<div class=\"skel\"></div>".repeat(4)}</div>`;
  try {
    const html = await LOADERS[page.id]();
    if (mine !== S.token) return;
    $("view").innerHTML = html;
    if (page.id !== "overview") $("updated").textContent = "Updated " + istTime();
  } catch (e) {
    if (mine !== S.token) return;
    if (e.status === 403) { showSignin("This Google account is not authorised for the admin portal."); clearTokens(); return; }
    $("view").innerHTML = `<div class="errbox"><b>${esc(e.message || "Something went wrong.")}</b><p class="muted small">Check the connection and try again.</p><button class="btn" id="retry">Retry</button></div>`;
  }
}

function go(id) {
  S.page = id;
  if (location.hash !== "#/" + id) location.hash = "#/" + id;
  $("side").classList.remove("open"); $("scrim").classList.remove("open");
  render();
}

function showSignin(msg) {
  $("shell").classList.add("hidden");
  $("signin").classList.remove("hidden");
  const m = $("signin-msg");
  m.textContent = msg || "";
  m.classList.toggle("hidden", !msg);
  initGoogle();
}

function showShell() {
  $("signin").classList.add("hidden");
  $("shell").classList.remove("hidden");
  const h = (location.hash || "").replace("#/", "");
  S.page = PAGES.some((p) => p.id === h) ? h : "overview";
  render();
}

let gReady = false;
async function initGoogle() {
  if (gReady) return;
  let clientId = "";
  try { clientId = (await fetch(API + "/v1/app/config").then((r) => r.json())).google_client_id || ""; } catch { return; }
  if (!clientId) return;
  for (let i = 0; i < 50 && !(window.google && window.google.accounts && window.google.accounts.id); i++) await new Promise((r) => setTimeout(r, 100));
  if (!(window.google && window.google.accounts && window.google.accounts.id)) return;
  gReady = true;
  window.google.accounts.id.initialize({ client_id: clientId, callback: onGoogle, auto_select: false, ux_mode: "popup" });
  window.google.accounts.id.renderButton($("g-btn"), { theme: "filled_black", size: "large", text: "continue_with", shape: "pill", width: 300 });
}

async function onGoogle(resp) {
  try {
    setTokens(await api("POST", "/v1/auth/google", { credential: resp.credential }));
    await get("/v1/admin/me");
    showShell();
  } catch (e) {
    clearTokens();
    showSignin(e.status === 403 ? "This Google account is not authorised for the admin portal." : e.message);
  }
}

document.addEventListener("click", async (ev) => {
  const t = ev.target.closest("button, .nav-item");
  if (!t) return;
  if (t.dataset.page) return go(t.dataset.page);
  if (t.id === "retry" || t.id === "refresh") return render();
  if (t.id === "avatar") { if (confirm("Sign out of the admin portal?")) { clearTokens(); showSignin(""); } return; }
  if (t.id === "menu-btn") { $("side").classList.toggle("open"); $("scrim").classList.toggle("open"); return; }
  if (t.dataset.shours) { S.serverHours = parseInt(t.dataset.shours, 10); return render(); }
  if (t.dataset.days) { S.days = parseInt(t.dataset.days, 10); document.querySelectorAll("#range button").forEach((b) => b.classList.toggle("on", b === t)); return render(); }
  if (t.id === "usearch") { S.usersQ = $("uq").value.trim(); S.usersLevel = $("ul").value; S.usersPlan = $("up").value; S.usersSource = $("us").value; S.usersPage = 1; return render(); }
  if (t.id === "uprev") { S.usersPage = Math.max(1, S.usersPage - 1); return render(); }
  if (t.id === "unext") { S.usersPage += 1; return render(); }
  if (t.dataset.reveal) {
    t.disabled = true;
    try {
      const r = await get(`/v1/admin/users/${encodeURIComponent(t.dataset.reveal)}/reveal`);
      document.querySelectorAll(`[data-email="${t.dataset.reveal.replace(/[^0-9a-zA-Z-]/g, "")}"]`).forEach((c) => { c.textContent = r.email; });
      t.textContent = "Revealed";
    } catch (e) { t.disabled = false; $("updated").textContent = e.message; }
  }
});
$("scrim").addEventListener("click", () => { $("side").classList.remove("open"); $("scrim").classList.remove("open"); });
$("cmp").addEventListener("change", (ev) => { S.cmp = ev.target.checked; render(); });
document.addEventListener("keydown", (ev) => { if (ev.key === "Enter" && ev.target.id === "uq") $("usearch").click(); });
window.addEventListener("hashchange", () => { const h = location.hash.replace("#/", ""); if (PAGES.some((p) => p.id === h) && h !== S.page) { S.page = h; render(); } });

const tip = $("tip");
document.addEventListener("mousemove", (ev) => {
  const el = ev.target.closest && ev.target.closest("[data-tip]");
  if (!el) { tip.classList.add("hidden"); return; }
  tip.innerHTML = el.dataset.tip;
  tip.classList.remove("hidden");
  const w = tip.offsetWidth;
  tip.style.left = Math.min(window.innerWidth - w - 8, ev.clientX + 14) + "px";
  tip.style.top = ev.clientY + 14 + "px";
});

setInterval(() => { if (S.page === "overview" && !document.hidden && AT) render(true); }, 60000);

(async function boot() {
  if (!AT) return showSignin("");
  try { await get("/v1/admin/me"); showShell(); }
  catch (e) { clearTokens(); showSignin(e.status === 403 ? "This Google account is not authorised for the admin portal." : ""); }
})();
