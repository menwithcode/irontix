// UI flow 05: manage plans (invite, copy, open link, managed-person limits, view, revoke, revoked link) and XSS in names.
// usage: HARNESS=<dir> node flow_ui_05_manage_plans.cjs <throwaway manager email>
const { boot, check, finish, sleep, login, API } = require("./lib.cjs");
(async () => {
  const email = process.argv[2] || "e2e.ui.m1@example.com";
  const tok = await login(email); tok.em = email;
  const setup = await boot({ tok }); await setup.api("POST", "/v1/gym/onboarding", { age: 33, level: "easy", plan_code: "ppl_3day" });
  let confirms = 0;
  const t = await boot({ tok, confirm: () => { confirms++; return true; } }); await sleep(2500);
  const evilRaw = `<img src=x onerror="window.__n=1"><script>window.__n2=1</script> "O'Brien" \u{1F600}`;
  const evil = `&lt;img src=x onerror=window.__n=1&gt; "O'Brien" &amp; \u{1F600}`;
  // open Manage plans via header icon
  t.click('.icon-btn[data-name="people"]'); await sleep(900);
  check("H1.1", "header people icon opens Manage plans with an Invite button", /Manage plans/.test(t.sheet()) && !!t.q('[data-act="invite"]'));
  t.click('[data-act="invite"]'); await sleep(200);
  check("H1.2", "invite form has labelled fields (name, relation, age, level, plan) and Back", ["iv-name", "iv-rel", "iv-age", "iv-level", "iv-plan"].every((id) => t.q(`label[for="${id}"]`) && t.$(id)) && !t.$("sheet-back").classList.contains("hidden"));
  // empty name
  let n = (await t.api("GET", "/v1/relationships")).data.relationships.length;
  t.click('[data-act="create-invite"]'); await sleep(1200);
  const n2 = (await t.api("GET", "/v1/relationships")).data.relationships.length;
  check("H1.3", "empty name is refused with a clear message and no person is created", n2 === n && /name/i.test(t.$("toast").textContent), `toast='${t.$("toast").textContent}' created=${n2 - n}`);
  // bad age
  t.$("iv-name").value = "Age Test"; t.$("iv-age").value = "0"; t.click('[data-act="create-invite"]'); await sleep(1200);
  const n3 = (await t.api("GET", "/v1/relationships")).data.relationships.length;
  check("H1.4", "age 0 is refused; no dangling person is left behind by the first of the two API calls", /age/i.test(t.$("toast").textContent) && n3 === n2, `toast='${t.$("toast").textContent}' people before=${n2} after=${n3}`);
  // names with < or > are refused by the server; then an entity-looking name + double click
  t.$("iv-name").value = evilRaw; t.$("iv-age").value = "40"; t.click('[data-act="create-invite"]'); await sleep(1200);
  check("X3.1", "a name containing < or > is refused with a clear message", /cannot contain/i.test(t.$("toast").textContent) && !t.$("iv-link"), t.$("toast").textContent);
  t.$("iv-name").value = evil; t.$("iv-age").value = "40"; t.$("iv-level").value = "medium"; t.$("iv-plan").value = "ppl_6day";
  const nb = (await t.api("GET", "/v1/relationships")).data.relationships.length;
  const btn = t.q('[data-act="create-invite"]'); btn.click(); btn.click(); await sleep(2200);
  const rels = (await t.api("GET", "/v1/relationships")).data.relationships;
  check("H2.1", "double-clicking Create invite creates exactly one person", rels.length - nb === 1, "created=" + (rels.length - nb));
  check("H2.2", "Invite ready sheet shows the link and a Copy button; name shown as text", /Invite ready/.test(t.sheet()) && /\?invite=/.test(t.$("iv-link").value) && t.qa("#sheet-content img, #sheet-content script").length === 0 && t.w.__n === undefined, t.sheet().slice(0, 120));
  console.log("INFO after evil-name create: toast=", t.$("toast").textContent, "| status calls:", t.calls.filter((c) => /relationships/.test(c.u) && c.o && c.o.method).map((c) => c.o.method + " " + c.u.split("5070")[1]).slice(-4).join(" ; "));
  if (!t.$("iv-link")) { check("Z.0", "evil-name invite could not be created (see INFO)", false, t.$("toast").textContent); finish(); return; }
  const link = t.$("iv-link").value;
  { const keep = new URL(link).searchParams.get("invite"); const all = (await t.api("GET", "/v1/relationships")).data.relationships; for (const r of all) if (r.invite_token !== keep) await t.api("DELETE", "/v1/relationships/" + r.id + "?delete=true"); }
  t.click('[data-act="copy-text"]'); await sleep(200);
  check("H2.3", "Copy link toasts 'Link copied.'", /Link copied/.test(t.$("toast").textContent), t.$("toast").textContent);
  t.click('[data-act="back"]'); await sleep(900);
  const card = t.qa("#people .card")[0];
  check("H2.4", "people list shows the name as literal text (XSS safe) with relation and 'pending', Copy link and Delete service", t.qa("#people img, #people script").length === 0 && t.w.__n === undefined && t.w.__n2 === undefined && t.$("people").textContent.includes("&lt;img src=x onerror=window.__n=1&gt;") && /pending/.test(t.$("people").textContent) && !!t.q('[data-act="copy-invite"]'), t.$("people").textContent.slice(0, 140));
  t.click('[data-act="copy-invite"]'); await sleep(200);
  check("H2.5", "list 'Copy link' also works", /Link copied/.test(t.$("toast").textContent));
  // open link in fresh browser profile (with a leftover email in storage, as when the manager shares a browser)
  const token = new URL(link).searchParams.get("invite");
  const fresh = await boot({ url: "http://localhost:5174/?invite=" + token, dev: "e2e-ui-managed-1" }); await sleep(3000);
  check("H3.1", "opening the invite link lands directly in the person's chat with no sign-in", !fresh.$("v-main").classList.contains("hidden"), fresh.$("auth-err").textContent + fresh.errors.join("|"));
  check("H3.2", "the invite token is removed from the address bar", fresh.w.location.search === "", fresh.w.location.href);
  const th = fresh.$("thread").textContent;
  check("H3.3", "managed greeting has no 'there' and shows the 6-day plan (Elite? level Little Experienced)", /Hey!/.test(th) && !/Hey there/.test(th), th.slice(0, 80));
  check("H3.4", "managed chat chips have no Manage plans", !/Manage plans/.test(fresh.$("chips").textContent), fresh.$("chips").textContent);
  fresh.click('.icon-btn[data-name="people"]'); await sleep(300);
  check("H3.5", "UX: header people icon still visible for a managed user and says 'managed by someone else'", /managed by someone else/.test(fresh.sheet()), fresh.sheet());
  fresh.click('[data-act="close-sheet"]'); fresh.click("#h-avatar"); await sleep(300);
  check("A4.1", "managed settings has no Delete my account row (6 rows)", fresh.qa("#sheet-content .mrow").length === 6 && !/Delete my account/.test(fresh.sheet()), fresh.qa("#sheet-content .mrow").length + " rows");
  const mtok = { at: fresh.w.localStorage.getItem("at"), rt: fresh.w.localStorage.getItem("rt"), dev: "e2e-ui-managed-1" };
  const del = await fresh.api("DELETE", "/v1/account", { confirm: "DELETE" }, mtok);
  const inv = await fresh.api("POST", "/v1/relationships", { relation_type: "friend", name: "x" }, mtok);
  check("A4.2", "API: managed user cannot delete the account or invite others (403)", del.status === 403 && inv.status === 403, `delete=${del.status} invite=${inv.status}`);
  check("H3.6", "settings avatar/email for a managed user does not show another person's email", !/e2e\.ui\.m1/.test(fresh.sheet()), "em in storage=" + fresh.w.localStorage.getItem("em"));
  fresh.click('[data-act="close-sheet"]');
  // second open of same link
  const again = await boot({ url: "http://localhost:5174/?invite=" + token, dev: "e2e-ui-managed-2" }); await sleep(2500);
  console.log("INFO second open of the same link ->", !again.$("v-main").classList.contains("hidden") ? "main" : "auth: " + again.$("auth-err").textContent);
  // leftover manager session in same browser
  const same = await boot({ tok, url: "http://localhost:5174/?invite=" + token, dev: tok.dev }); await sleep(2500);
  check("H3.7", "opening an invite link in the manager's own browser does not silently replace the manager's login", same.w.localStorage.getItem("at") === tok.at, "manager's stored access token replaced=" + (same.w.localStorage.getItem("at") !== tok.at) + "; em now shown=" + same.w.localStorage.getItem("em"));
  check("H3.8", "same browser: avatar/email shown for the managed person is not the manager's", !/m1/.test(same.$("h-avatar").textContent === "E" ? "m1" : ""), "avatar letter=" + same.$("h-avatar").textContent + " (manager email's initial)");
  // manager view
  t.click('[data-name="people"]'); t.click('.icon-btn[data-name="people"]'); await sleep(1000);
  check("H4.1", "active person shows View, Pause service and Delete service", !!t.q('[data-act="view-person"]') && /active/.test(t.$("people").textContent), t.$("people").textContent.slice(0, 100));
  t.click('[data-act="view-person"]'); await sleep(1200);
  check("H4.2", "view person: streak, today status and 'Last 30 days' (name escaped), Back works", /Streak:/.test(t.sheet()) && /Last 30 days/.test(t.sheet()) && t.qa("#sheet-content img, #sheet-content script").length === 0 && t.w.__n === undefined, t.sheet().slice(0, 160));
  t.click('[data-act="back"]'); await sleep(900);
  // revoke
  t.click('[data-act="revoke"]'); await sleep(300);
  const asked = /Delete service\?/.test(t.$("dialog-body").textContent);        // the app's own confirmation box (not the browser's)
  t.click('[data-act="dlg-ok"]'); await sleep(1200);
  check("H5.1", "Delete service asks for confirmation then shows 'revoked'", asked && /revoked/.test(t.$("people").textContent), t.$("people").textContent.slice(0, 100));
  const dead = await boot({ url: "http://localhost:5174/?invite=" + token, dev: "e2e-ui-managed-3" }); await sleep(2500);
  check("H5.2", "a revoked link stops working and tells the user in plain words", !dead.$("v-auth").classList.contains("hidden") && dead.$("auth-err").textContent.length > 0, dead.$("auth-err").textContent);
  check("H5.3", "UX: the message for a revoked link tells the person what to do next ('ask the person who invited you')", /ask|invited|new link/i.test(dead.$("auth-err").textContent), dead.$("auth-err").textContent);
  const bad = await boot({ url: "http://localhost:5174/?invite=not-a-real-token", dev: "e2e-ui-managed-4" }); await sleep(2000);
  check("H5.4", "garbage invite token shows a clear message on the login screen", !bad.$("v-auth").classList.contains("hidden") && bad.$("auth-err").textContent.length > 0, bad.$("auth-err").textContent);
  // revoked-managed session mid-use
  const ses = await fresh.api("GET", "/v1/gym/profile", undefined, mtok);
  check("H5.5", "after revoke the managed person's old session is cut (API 401/403)", ses.status === 401 || ses.status === 403, "profile status=" + ses.status);
  t.click('[data-act="revoke"]'); await sleep(300); t.click('[data-act="dlg-ok"]'); await sleep(1000);
  check("H5.6", "second tap (Remove) deletes the entry from the list", !/revoked/.test(t.$("people").textContent), t.$("people").textContent.slice(0, 80));
  check("Z.1", "no script errors", t.errors.length + fresh.errors.length + same.errors.length === 0, t.errors.concat(fresh.errors, same.errors).join("|"));
  finish();
})();
