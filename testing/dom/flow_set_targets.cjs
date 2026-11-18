// UI flow: each set row and the Target line show that set's own target (13x25 / 13x25 / 9x30), not set 1's for every row.
// usage: HARNESS=<dir> TOK='<json from testing/tools/make_set_target_user.py>' node flow_set_targets.cjs
const { boot, check, finish, sleep } = require("./lib.cjs");

(async () => {
  const tok = JSON.parse(process.env.TOK);
  const t = await boot({ tok: { at: tok.access_token, rt: tok.refresh_token, dev: tok.device_id, em: tok.email } });
  await sleep(2500);

  const plan = await t.api("GET", "/v1/gym/plan");
  const days = plan.data.days;
  const first = Object.values(days).flat().find((e) => e.set_targets);
  check("S1", "the plan carries a different target for each set", !!first && first.set_targets[2].target_reps === 9
    && first.set_targets[2].target_weight_kg === first.set_targets[0].target_weight_kg + 5);

  const openPlayer = async (x) => {
    x.click('.pills [data-act="today"]'); await sleep(400);
    if (!x.playerOpen() && x.q('[data-act="train-anyway"]')) { x.click('[data-act="train-anyway"]'); await sleep(300); }
    if (!x.playerOpen() && x.q('[data-act="pl-start"]')) { x.click('[data-act="pl-start"]'); await sleep(300); }
  };
  // the Today list shows each exercise's targets before the workout starts
  t.click('.pills [data-act="today"]'); await sleep(400);
  if (t.q('[data-act="train-anyway"]')) { t.click('[data-act="train-anyway"]'); await sleep(400); }      // on a rest day
  const listText = t.sheetOpen() ? t.sheet() : "";
  check("S1b", "the Today list shows all three targets per exercise", /13.?×.?\d+(\.\d+)? \/ 13.?×.?\d+(\.\d+)? \/ 9.?×.?\d+(\.\d+)? kg/.test(listText), listText.slice(0, 300));
  await openPlayer(t);
  check("S2", "the workout player opens", t.playerOpen());

  const rows = t.qa("#pl-body .setrow4");
  const reps = rows.map((r) => r.querySelector(".pl-reps").value);
  const kg = rows.map((r) => r.querySelector(".pl-w").value);
  const body = t.$("pl-body").textContent;
  const name = t.q("#pl-body h1.panel-title").textContent;
  const mine = Object.values(days).flat().find((e) => e.exercise.name === name);
  const w1 = mine.set_targets[0].target_weight_kg;
  const fmtKg = (n) => String(Number(n));
  check("S3", "set rows show 13 / 13 / 9 reps", rows.length === 3 && reps.join(",") === "13,13,9", reps.join(","));
  check("S4", "set rows show W / W / W+5 kg", kg.join(",") === [w1, w1, w1 + 5].map(fmtKg).join(","), kg.join(","));
  check("S5", "the Target line lists each set and the old single-target text is not shown", /13.?×.?\S+ \/ 13.?×.?\S+ \/ 9.?×.?\S+ kg/.test(body) && !/Hit \d+ reps on every set/.test(body), body.slice(0, 400));
  check("S6", "the explanation says each set has its own target", /target shown for each set/.test(body));

  // a refresh builds the rows from the server again, not from anything remembered
  t.click('[data-act="pl-close"]'); await sleep(300);
  const t2 = await boot({ tok: { at: tok.access_token, rt: tok.refresh_token, dev: tok.device_id, em: tok.email } });
  await sleep(2500);
  await openPlayer(t2);
  const reps2 = t2.qa("#pl-body .setrow4").map((r) => r.querySelector(".pl-reps").value).join(",");
  check("S7", "after a fresh load the rows still follow the server's per-set targets", reps2 === "13,13,9", reps2);
  check("S8", "no script errors", t.errors.length === 0 && t2.errors.length === 0, [...t.errors, ...t2.errors].join(" | "));
  finish();
})().catch((e) => { console.log("CRASH", e.message); process.exit(1); });
