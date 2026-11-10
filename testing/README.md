# Testing folder

- `tools/e2e_login.py` local-only login helper: `python testing/tools/e2e_login.py <email>` prints tokens as JSON. It refuses to run when `FLASK_ENV=production`.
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
