// UI flow: the level-up and "add more" pop-up. It has no close button, comes back on every load until answered,
// ignores extra taps while a request runs, and "add more" needs exactly the number asked for.
// usage: HARNESS=<dir with jsdom and a dist/ built against the test backend on 5070> node flow_level_gate.cjs
const { execFileSync } = require("child_process");
const path = require("path");
const { boot, check, finish, sleep, login } = require("./lib.cjs");

const make = (email, kind) => {
  const out = execFileSync("python", [path.join(__dirname, "..", "tools", "make_level_prompt_user.py"), email, kind], { encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] });
  const j = JSON.parse(out.trim().split("\n").pop());
  return { tok: { at: j.access_token, rt: j.refresh_token, dev: j.device_id, em: j.email }, info: j };
};
const slow = (u, o) => (/level-prompts\/\d+\/resolve$/.test(String(u)) && o && o.method === "POST" ? sleep(700).then(() => fetch(u, o)) : fetch(u, o));
const posts = (t) => t.calls.filter((c) => /level-prompts\/\d+\/resolve$/.test(c.u) && c.o && c.o.method === "POST").length;
const gateOpen = (t) => !t.$("levelgate").classList.contains("hidden");

(async () => {
  // ---- a person with no open choices sees no pop-up
  const quiet = await login("e2e.lg.quiet@example.com");
  const tq = await boot({ tok: quiet });
  await sleep(3000);
  check("G0", "a person with no open choices sees no pop-up", !gateOpen(tq));
  tq.w.close();

  // ---- level-up: keep
  const a = make("e2e.lg.keep@example.com", "level_up");
  const t = await boot({ tok: a.tok, fetchWrap: slow });
  await sleep(3500);
  check("G1", "the level-up pop-up opens by itself and names the exercise", gateOpen(t) && /Level up!/.test(t.$("levelgate-body").textContent)
    && t.$("levelgate-body").textContent.includes(a.info.exercise_name), t.$("levelgate-body") && t.$("levelgate-body").textContent.slice(0, 120));
  check("G2", "there is no close button", !t.q('#levelgate [data-act="close-sheet"], #levelgate [aria-label="Close"], #levelgate .sheet-close'));
  t.w.document.dispatchEvent(new t.w.KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
  t.$("levelgate").click();                                                                // a click on the dark background
  await sleep(300);
  check("G3", "Escape and a click outside do not close it", gateOpen(t));
  const again = await boot({ tok: a.tok });
  await sleep(3500);
  check("G4", "after a reload it is still there (nothing was answered)", gateOpen(again));
  again.w.close();
  const keep = t.q('[data-act="lg-keep"]');
  keep.click(); keep.click(); keep.click();                                                // three quick taps
  await sleep(300);
  check("G5", "the buttons are disabled while the first request runs", [...t.qa("#levelgate-body button")].every((b) => b.disabled));
  await sleep(3500);
  check("G6", "three quick taps send ONE answer, and the pop-up closes", posts(t) === 1 && !gateOpen(t), posts(t));
  const left = await t.api("GET", "/v1/gym/level-prompts");
  check("G7", "no choice is left open on the server", left.data.prompts.length === 0, JSON.stringify(left.data.prompts.length));
  t.w.close();

  // ---- level-up: replace
  const b = make("e2e.lg.replace@example.com", "level_up");
  const t2 = await boot({ tok: b.tok, fetchWrap: slow });
  await sleep(3500);
  t2.q('[data-act="lg-replace-open"]').click(); await sleep(200);
  const opts = t2.qa('#levelgate-body [data-act="lg-pick"]');
  check("G8", "the replacement list shows options and the confirm button is disabled until one is picked",
    opts.length >= 1 && t2.q('[data-act="lg-replace"]').disabled === true, opts.length);
  const chosenId = opts[0].dataset.id;
  opts[0].click(); await sleep(100);
  const confirm = t2.q('[data-act="lg-replace"]');
  check("G9", "picking one enables the confirm button", confirm.disabled === false);
  confirm.click(); confirm.click(); confirm.click();
  await sleep(4000);
  const plan = await t2.api("GET", "/v1/gym/plan");
  const ids = Object.values(plan.data.days).flat().map((e) => e.exercise.exercise_id);
  check("G10", "three quick taps send ONE answer; the old exercise is gone and the new one is in the plan",
    posts(t2) === 1 && !gateOpen(t2) && !ids.includes(b.info.exercise_id) && ids.includes(chosenId), `${posts(t2)} ${ids.includes(chosenId)}`);
  t2.w.close();

  // ---- add more: exact number, one day at a time
  const c = make("e2e.lg.addmore@example.com", "add_more");
  const t3 = await boot({ tok: c.tok, fetchWrap: slow });
  await sleep(3500);
  const first = (await t3.api("GET", "/v1/gym/level-prompts")).data.prompts;
  check("G11", "the add-more pop-up opens with the number of exercises needed", gateOpen(t3) && first.length >= 2 && /Add \d+ more/.test(t3.$("levelgate-body").textContent), t3.$("levelgate-body").textContent.slice(0, 100));
  let answered = 0;
  for (let round = 0; round < first.length && gateOpen(t3); round++) {
    const need = Number((t3.$("levelgate-body").textContent.match(/Add (\d+) more/) || [])[1]);
    const add = () => t3.q('[data-act="lg-add"]');
    check(`G12.${round}`, "the add button is disabled until exactly the needed number is picked", add().disabled === true);
    const picks = t3.qa('#levelgate-body [data-act="lg-add-pick"]');
    for (let i = 0; i < Math.min(need + 1, picks.length); i++) { t3.qa('#levelgate-body [data-act="lg-add-pick"]')[i].click(); }   // tries to pick one too many
    const picked = t3.qa('#levelgate-body [data-act="lg-add-pick"][aria-pressed="true"]').length;
    check(`G13.${round}`, "it never lets you pick more than needed, and the button is then enabled", picked === need && add().disabled === false, `${picked} of ${need}`);
    const before = posts(t3);
    const go = add();
    go.click(); go.click();                                                                // two quick taps
    await sleep(3800);
    check(`G14.${round}`, "two quick taps send ONE answer", posts(t3) === before + 1, posts(t3) - before);
    answered += 1;
  }
  const rest = await t3.api("GET", "/v1/gym/level-prompts");
  check("G15", "after every day is answered the pop-up is gone and nothing is open", !gateOpen(t3) && rest.data.prompts.length === 0 && answered === first.length, `${answered}/${first.length}`);
  check("G16", "no script errors", [t, t2, t3, tq].every((x) => x.errors.length === 0), [...t.errors, ...t2.errors, ...t3.errors].join(" | "));
  finish();
})().catch((e) => { console.log("CRASH", e.message); process.exit(1); });
