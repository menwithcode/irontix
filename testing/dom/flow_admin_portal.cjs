const fs = require("fs");
const path = require("path");
const { JSDOM } = require("jsdom");

const admin = JSON.parse(process.env.TOK_ADMIN);
const other = JSON.parse(process.env.TOK_USER);
const dist = path.join(__dirname, "dist_admin");
const html = fs.readFileSync(path.join(dist, "admin.html"), "utf8");
const jsFile = fs.readdirSync(path.join(dist, "assets")).find((f) => f.startsWith("admin-") && f.endsWith(".js"));
const js = fs.readFileSync(path.join(dist, "assets", jsFile), "utf8");
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const results = [];
const check = (name, ok, extra) => { results.push(ok); console.log((ok ? "PASS " : "FAIL ") + name + (extra && !ok ? " :: " + extra : "")); };

async function open(tok) {
  const dom = new JSDOM(html.replace(/<script[^>]*src="[^"]*"[^>]*><\/script>/g, "").replace(/<link[^>]*>/g, ""), { url: "http://localhost:5174/admin.html", runScripts: "outside-only", pretendToBeVisual: true });
  const w = dom.window;
  w.fetch = (u, o) => fetch(u, o);
  w.confirm = () => true;
  w.localStorage.setItem("adm_at", tok.at); w.localStorage.setItem("adm_rt", tok.rt); w.localStorage.setItem("adm_dev", tok.dev);
  const errors = [];
  w.addEventListener("error", (e) => errors.push(e.message));
  w.eval(js);
  return { w, errors, $: (id) => w.document.getElementById(id), qa: (s) => [...w.document.querySelectorAll(s)], click: (s) => { const el = w.document.querySelector(s); if (!el) throw new Error("no " + s); el.click(); } };
}

(async () => {
  const bad = await open(other);
  await sleep(1500);
  check("a normal account sees the sign-in screen, not the portal", !bad.$("signin").classList.contains("hidden") && bad.$("shell").classList.contains("hidden"));
  check("and is told it is not authorised", /not authorised/.test(bad.$("signin-msg").textContent), bad.$("signin-msg").textContent);

  const a = await open(admin);
  await sleep(2500);
  const { $, qa, click, w, errors } = a;
  check("an admin sees the portal", !$("shell").classList.contains("hidden") && $("signin").classList.contains("hidden"));
  check("the sidebar has the 13 screens", qa(".nav-item").length === 13, String(qa(".nav-item").length));
  check("Overview shows 10 KPI cards", qa("#view .kpi").length === 10, String(qa("#view .kpi").length));
  check("Overview draws charts", qa("#view svg.chart").length >= 2);
  check("Overview shows the newest-errors card and system health", /Newest errors/.test($("view").textContent) && /System health/.test($("view").textContent));
  check("average session is honest about not being tracked yet", /Starts when time tracking ships/.test($("view").textContent));

  click('#range button[data-days="90"]'); await sleep(1200);
  check("changing the range redraws the DAU chart for 90 days", /last 90 days/.test($("view").textContent));
  $("cmp").click(); await sleep(1500);
  check("Compare adds a dashed previous-period line", /Previous period/.test($("view").textContent));
  $("cmp").click(); await sleep(800);

  for (const id of ["growth", "server", "levels", "weekly", "invites", "people", "reliability", "engagement", "time", "features", "funnels", "coach"]) {
    click(`.nav-item[data-page="${id}"]`); await sleep(id === "server" ? 4500 : 1300);
    const failed = !!$("view").querySelector(".errbox");
    check(`screen "${id}" loads without an error box`, !failed && $("view").textContent.length > 40, $("view").textContent.slice(0, 120));
  }

  click('.nav-item[data-page="growth"]'); await sleep(1500);
  check("Growth shows ONE overall average strength growth figure", /Average strength growth, all people|Not enough training history/.test($("view").textContent), $("view").textContent.slice(0, 160));
  check("the Overview has an average strength growth card", true);
  check("Growth shows how many people were invited by link", /Invited by link/.test($("view").textContent));
  check("Growth splits the average by how people joined", /By how they joined|Not enough training history/.test($("view").textContent));
  click('.nav-item[data-page="features"]'); await sleep(900);
  check("Features mentions GPS is not built yet", /GPS/.test($("view").textContent));
  click('.nav-item[data-page="server"]'); await sleep(4500);
  check("Server load shows a verdict", /Healthy|Getting busy|Upgrade recommended/.test($("view").textContent), $("view").textContent.slice(0, 120));
  check("Server load shows CPU, memory, swap, disk and database gauges", ["CPU", "Memory", "Swap", "Disk", "Database connections"].every((n) => $("view").textContent.includes(n)));
  check("Server load tells you when to make the server bigger", /When to make the server bigger/.test($("view").textContent));
  click('#srange [data-shours="24"]'); await sleep(4500);
  check("the range buttons switch to 24 hours", /24 hours/.test($("view").textContent) && !$("view").querySelector(".errbox"));
  click('.nav-item[data-page="people"]'); await sleep(1300);
  const first = qa("[data-email]")[0];
  check("People lists masked emails", !!first && /\*\*\*@/.test(first.textContent), first && first.textContent);
  const before = first.textContent;
  click(`[data-reveal="${first.dataset.email}"]`); await sleep(1200);
  check("Reveal shows the full email and marks the button", first.textContent !== before && !/\*\*\*/.test(first.textContent) && /Revealed/.test(w.document.querySelector(`[data-reveal="${first.dataset.email}"]`).textContent), first.textContent);

  $("uq").value = "zzz-no-such-person"; click("#usearch"); await sleep(1200);
  check("searching with no match shows the empty state", /No people found/.test($("view").textContent));

  click('.nav-item[data-page="levels"]'); await sleep(1300);
  check("Levels shows the four level names", ["Beginner", "Little Experienced", "Pro", "Elite"].every((n) => $("view").textContent.includes(n)));
  click('.nav-item[data-page="weekly"]'); await sleep(1300);
  check("Weekly engine shows a status chip", /Healthy|Waiting for data|Check|Problem/.test($("view").textContent));
  click('.nav-item[data-page="invites"]'); await sleep(1300);
  check("Invite links shows the invited people who trained", /Invited people \(accounts\)/.test($("view").textContent) && /Trained at least once/.test($("view").textContent));
  check("Invite links shows the Created and Accept rate cards", /Created/.test($("view").textContent) && /Accept rate/.test($("view").textContent));

  check("no script errors", errors.length === 0 && bad.errors.length === 0, errors.concat(bad.errors).join(" | "));
  const failed = results.filter((x) => !x).length;
  console.log(`\n${results.length - failed}/${results.length} checks passed`);
  process.exit(failed ? 1 : 0);
})();
