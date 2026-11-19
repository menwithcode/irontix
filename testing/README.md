# Testing folder

- `tools/e2e_login.py` local-only login helper: `python testing/tools/e2e_login.py <email>` prints tokens as JSON. It refuses to run when `FLASK_ENV=production`.
- `tools/seed_weeks.py <email> [ppl_3day|ppl_6day] [weeks]` an account that already trained for several weeks, with the weekly update run on each week (mixed performance). `tools/make_set_target_user.py`, `make_credit_user.py` and `make_level_prompt_user.py` make accounts with different targets per set, rest-day credits, and open level-up or "add more" choices.
- `tools/show_errors.py [minutes]` prints the server errors recorded in `app_issues` since N minutes ago (read-only). Use it after a manual or browser test: "no errors" is the expected answer.
- `tools/simulate_weekly.py` an 8-week weekly-upgrade simulation (patches "today" in-process; uses temporary users and deletes them).
- `tools/weekly_oracle_test.py` an independent re-implementation of the weekly rules, compared against the app.
- `dom/*.cjs` DOM-harness flow tests (jsdom, not a real browser). They need `jsdom` and a built copy of the frontend.

## DOM harness

Install `jsdom` in a scratch folder, build the frontend against a local backend into that folder's `dist`, then run a flow with a token from the login helper:

```
cd frontend
$env:VITE_API_URL="http://127.0.0.1:5070"
npx vite build --outDir <harness>/dist --emptyOutDir
$env:TOK = '{"at": "<access_token>", "rt": "<refresh_token>", "dev": "<device_id>"}'
node <harness>/flow_name.cjs
```

The scripts expect `TOK` as JSON with `at`, `rt` and `dev`. A brand-new account lands on onboarding, which several flows expect. jsdom is not a browser, so these flows cannot check layout, colour, scrolling or touch behaviour.

- `viewport/check_popups.cjs` opens every pop-up in a real Chrome at 10 screen sizes (with each phone's notch and home-bar insets) and checks that the x and Back stay on screen and tappable, also after scrolling the content to the bottom. Needs `playwright-core` (`npm i playwright-core` in a scratch folder, no browser download: it uses the installed Chrome), the backend at `API` and the frontend built for it: `HARNESS=<folder> DIST=<built frontend> API=http://127.0.0.1:5070 node testing/viewport/check_popups.cjs`. `ONLY="iPhone 15,tiny"` runs just some sizes. It creates one throwaway account (`e2e.vp.*@example.com`).
- `dom/flow_tour_once.cjs` covers the feature tour: no Skip button, Next on every page (the last says "Start my workout"), and it shows once per person (not after a refresh, not on another browser or when the same invite link is opened again).
- `dom/flow_two_tabs.cjs` needs the test backend started with `REFRESH_GRACE_SECONDS=1` (so "after the grace period" takes 2 seconds). `dom/flow_service_pause.cjs` covers Pause/Start/Delete service, the all-or-nothing invite form, the invite-link guard, the tour end, Library "No matches" and "End break and start workout".
