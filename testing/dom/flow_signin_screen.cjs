// UI flow: the first screen shows the IRONTIX name and the inviting line, with the Google sign-in area and the legal links.
const { boot, check, finish, sleep } = require("./lib.cjs");
(async () => {
  const t = await boot({}); await sleep(1500);
  const card = t.q("#v-auth .auth-card");
  check("SI1", "the sign-in screen is shown to a visitor", !t.$("v-auth").classList.contains("hidden") && !!card);
  check("SI2", "the big name is IRONTIX", /^IRONTIX$/.test(t.q("#v-auth h1").textContent.trim()), t.q("#v-auth h1").textContent);
  check("SI3", "the inviting line is there", /Need a coach\? Get guided workouts and fresh targets every week\./.test(card.textContent));
  check("SI4", "no old 'Gym App' title on this screen", !/Gym App/.test(card.textContent));
  check("SI5", "the Google button area and the Privacy and Terms links are still there", !!t.$("g-btn") && !!t.q('#v-auth a[href="/privacy.html"]') && !!t.q('#v-auth a[href="/terms.html"]'));
  check("SI6", "no script errors", t.errors.length === 0, t.errors.join(" | "));
  finish();
})().catch((e) => { console.log("CRASH", e.message); process.exit(1); });
