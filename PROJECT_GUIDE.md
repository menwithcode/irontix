# Irontix Gym App: Complete Project Guide

For new engineers and for AI models that need to understand, run, change or operate this app. Read it top to bottom once. Then use section 20 ("How to change things safely") as a checklist.

Facts here were taken from the code. When this guide and the code disagree, the code wins. Please fix the guide.

---

## 1. What the app is

A push / pull / legs (PPL) gym app with a chat-style home screen.

- A person signs in with Google (the only sign-in), picks a level and a 3-day or 6-day plan, and gets a ready-made plan.
- They log sets (reps and weight) in a guided workout player. Each week the app looks at what they did and moves each exercise up, holds it, or eases it back.
- Extras: recovery days, recovery weeks, break mode (injured, sick, travelling, busy), streaks, personal records, water tracking, an activity heat map, a progress analysis.
- Managed people: a coach, parent, friend or "other" can create an invite link. The invited person gets their own account and plan, and the person who invited them can see their activity.
- A read-only admin portal for the owner (users, levels, growth, weekly-engine health, invite links, errors, server load).
- A coach chat exists only as a placeholder ("coming soon").

Live setup: web app at https://irontix.com (Cloudflare Pages), API at https://api.irontix.com (one small AWS server), exercise pictures at https://cdn.irontix.com (served by the same server).

Product rules the owner decided (do not change without asking the owner):

- Google sign-in only. No passwords for users, no reset or verify email flow.
- Four levels: Beginner (code `easy`), Little Experienced (`medium`), Pro (`hard`), Elite (`pro`). Levels are cumulative: a person sees exercises of their level and below. Elite is the top level and has no weight ceilings.
- Plans: 3 days a week (Mon, Wed, Fri) or 6 days a week (Mon to Sat). Only these two exist.
- 3 sets by default. Reps start at 7 and go to 13. At 13 the weight goes up and reps reset to 7.
- Recovery day: at most 1 per week, not a progression input, counts for the streak.
- GPS (run, walk, cycle) exists behind the `GPS_ENABLED` switch, off by default. Voice logging is not part of the product for now.

## 2. Technology

| Part | Choice |
|---|---|
| Backend | Python 3.11, Flask 3.1, gunicorn (gthread workers) |
| Database | PostgreSQL, SQLAlchemy 2 ORM, Alembic migrations (psycopg 3 driver) |
| Cache and counters | Redis, two separate instances (see section 7) |
| Sign-in | Google ID tokens verified with `google-auth`; own JWT access tokens and rotating refresh tokens |
| Passwords | argon2 (only used to fill a required column; nobody logs in with a password) |
| Frontend | Plain JavaScript (no framework), Vite 6, Tailwind 4, hand-drawn SVG charts |
| Tests | pytest (backend), Node scripts with jsdom (frontend flows) |
| Hosting | Cloudflare (DNS, proxy, Pages), AWS EC2 t3.micro (Amazon Linux 2023), nginx, systemd |
| CI/CD | GitHub Actions: CI on every push, auto-deploy after CI passes |

`celery`, `pydantic`, `fakeredis` and `python-dotenv` are in `requirements.txt`. Celery is not used by any running feature. `fakeredis` is for tests and local fallback.

## 3. Repository layout

```
app/
  factory.py          create_app(): config, DB, Redis, headers, blueprints, /healthz
  auth/               Google sign-in, tokens, account deletion
  gym/                the whole training engine (models, service, routes, loader)
  relationships/      managed people and invite links
  chat/               placeholder coach chat
  admin/              admin portal API (service.py, server.py, routes.py, models.py)
  gateway/middleware.py   rate limits, require_auth, require_staff
  platform/           config, db, redis, errors, alerts (Slack), metrics, mailer, llm
data/gym/             exercise dataset and validator
frontend/             web app (index.html, admin.html, src/, public/)
migrations/versions/  0001 to 0018
scripts/              backup_db.sh, deploy.sh, collect_server_metrics.py, cleanup_expired_refresh_tokens.py
tests/                backend tests
testing/dom/          frontend flow tests (jsdom) ; testing/tools/ manual scripts
.github/workflows/    ci.yml, deploy.yml
```

Other docs: `README.md` (quick start), `API_REFERENCE.md` (every route and the full rule text), `DEPLOY_FREE.md` (step-by-step hosting), `ADMIN_PORTAL_PLAN.md` (admin design), `PENDING_FEATURES.md` (not built yet), `data/gym/README.md` (dataset), `LICENSE` (all rights reserved).

Entry points: `wsgi.py` exposes `app`. `Procfile` shows the production command (alembic upgrade, load exercises, gunicorn). `run.ps1` is the Windows local runner.

## 4. Running locally (Windows)

Needs Python 3.11, Node 20+, PostgreSQL, Redis (optional locally, see below).

1. `python -m pip install -r requirements.txt`
2. `cd frontend; npm install`
3. Create the database `gym_app`, then with `FLASK_ENV=development` and `DATABASE_URL` set: `python -m alembic upgrade head` and `python -m app.gym.loader`.
4. Copy `.env.example` to `.env.dev` and edit. Set `GOOGLE_CLIENT_ID` (a Google OAuth Web client that lists `http://localhost:5174` as an authorized JavaScript origin). Set `ADMIN_EMAILS=you@gmail.com` to open the admin portal.
5. Backend: `.\run.ps1 -Port 5070` (reads `.env.dev`, hides secret values in the console).
6. Frontend: in `frontend`, set `VITE_API_URL=http://127.0.0.1:5070`, run `npx vite --port 5174 --strictPort --host 127.0.0.1`.
7. Open http://localhost:5174 and http://localhost:5174/admin.html.
8. Exercise GIFs are not in git. Copy the `exercisedb_gifs` folder (1,275 files) into `app/static/` to see pictures locally.

In development, if Redis is unreachable the app falls back to in-memory fakeredis. In production it refuses to start without both Redis URLs.

Tests: `python -m pytest tests` (about 455 tests). Dataset check: `python data/gym/validate_dataset.py`. Frontend flows: `testing/dom/flow_*.cjs` (see `testing/README.md`).

## 5. Configuration (environment variables)

Loaded by `app/platform/config.py`. In production the app refuses to start if a required value is missing or weak.

Required in production: `FLASK_ENV=production`, `SECRET_KEY` (32+ chars), `DATABASE_URL` (not SQLite), `REDIS_DURABLE_URL`, `REDIS_CACHE_URL` (must differ), `JWT_CURRENT_KID`, `JWT_KEY_CURRENT` (32+ chars), `GOOGLE_CLIENT_ID`.

Common optional values:

| Variable | Meaning |
|---|---|
| `CORS_ORIGINS` | Comma list of allowed web origins (production default: none) |
| `ADMIN_EMAILS` | Comma list of emails allowed into the admin portal |
| `JWT_PREVIOUS_KID`, `JWT_KEY_PREVIOUS` | Key rotation (must be set together) |
| `ACCESS_TOKEN_TTL_MINUTES` (30), `REFRESH_TOKEN_TTL_DAYS` (3650), `REFRESH_ABSOLUTE_CAP_DAYS` (3650), `REFRESH_GRACE_SECONDS` (30) | Session lifetime. 10-year sessions are a known item to shorten before launch. |
| `RL_USER_PER_MINUTE` (120), `RL_DEVICE_PER_HOUR` (60), `RL_IP_PER_HOUR` (200) | Rate limits |
| `SLACK_ALERTS_ENABLED`, `SLACK_WEBHOOK_URL`, `ALERT_CAUSE_ANALYSIS_ENABLED`, `ALERT_CAUSE_MODEL`, `ALERT_DEDUP_SECONDS` (900), `ALERT_MAX_PER_HOUR` (20) | Slack error alerts |
| `OPENROUTER_API_KEY` | Only for the AI "likely cause" text in alerts |
| `SMTP_*`, `MAIL_FROM`, `MAIL_SENDER_NAME` | Mail settings (the mailer is legacy; nothing user-facing sends mail today) |
| `SERVICE_ROLE` | `all` (default), `web` or `chat`; chooses which blueprints load |
| `MIN_APP_VERSION`, `SOFT_UPDATE_VERSION` | Returned by `/v1/app/config` |

Frontend build variables (`frontend/.env`): `VITE_API_URL` (API address), `VITE_ASSET_URL` (CDN address for GIFs; defaults to the API address).

Never commit real values. `.env.dev` and `.env` are git-ignored. On the server the file is `/etc/gymapp.env` (mode 600).

## 6. Data model (PostgreSQL)

Tables and their meaning (columns abbreviated; see `app/*/models.py`):

Accounts (`app/auth/models.py`)
- `users`: id (uuid), email (unique), password_hash (random filler), email_verified_at, created_at, deleted_at (soft delete), is_staff, google_sub (unique), auth_provider. Invited people have an email like `managed+<hex>@managed.invalid`.
- `refresh_tokens`: hashed token, device_id, expires_at, chain_started_at, rotated_at, grace_until, revoked_at.
- `deletion_requests`: hash of a deleted user id, for the record.
- `device_push_tokens`: legacy, unused by the UI.

Gym (`app/gym/models.py`)
- `gym_exercises`: the library (1,275 rows). Key fields: exercise_id (4-char text like `0576`), exercise_key, name, category (push/pull/legs), muscle_group, equipment, movement_type, load_type, per_side, level, priority, instructions (steps joined by `|`), start_weight_kg, levelup_weight_kg (the "ceiling milestone"; null for Elite and bodyweight), has_gif, is_curated (134 default staples used to build plans), review_flag/review_note.
- `gym_profiles`: one per user: level, plan_code (`ppl_3day`/`ppl_6day`), age, onboarded_at, tour_seen_at (when the feature tour was first shown).
- `gym_plan_entries`: the user's plan: day_category, position, exercise_id, sets (3), target_reps, working_weight_kg, ceiling fields, snapshot fields (`snap_*`, used by edit-today), locked, added_week, last_review_week, adjust_note. Unique per user and exercise.
- `gym_set_logs`: each logged set: logged_on (IST date), set_number, reps (1 to 100), weight_kg (0 to 1000), flag (`light`/`heavy` when the user confirmed an unusual weight).
- `gym_recovery_logs`: one recovery day per user per date, with the movement ids.
- `gym_water_logs`: glasses per user per day (0 to 30).
- `gym_pauses`: break mode periods with reason (`injured`, `sick`, `travelling`, `busy`, `other`).
- `gym_weekly_reviews`: one decision per user, exercise and week: sessions done/expected, adherence %, decision, old/new reps and weight, reason.
- `gym_recovery_weeks`: weeks the user chose an easy recovery week.

Other
- `managed_relationships`: invite links: manager_user_id, managed_user_id, name, relation_type (coach/parent/friend/other), status (pending/active/revoked), invite_token, pending age/level/plan, timestamps.
- `app_issues`: server errors recorded for the admin portal (type, message, path, user, request id).
- `admin_audit`: every admin API call (who, what, params, ip).
- `server_metrics`: one row per minute (CPU, memory, swap, disk, load, DB connections, requests, 4xx, 5xx, average and slowest-5% latency). Kept 14 days.

All dates that decide "today" or "this week" use India time (IST, UTC+5:30) for every user (`today_ist()`). A time-zone setting is a pending feature.

Migrations: `0001` initial schema, `0002` drop goal, `0003` water, `0004` edit snapshots, `0005` weekly review/pause/lock, `0006` set flag, `0007` recovery weeks, `0008` admin audit, `0009` server metrics, `0010` GPS activities, `0011` GPS activity source, `0012` rest-day credits, `0013` break protection, `0014` per-set targets, `0015` levels and choices, `0016` set-log flag check, `0017` paused service for managed people. Apply with `python -m alembic upgrade head`. Always add a new numbered migration for any schema change.

## 7. Backend internals

### App startup (`app/factory.py`)
`create_app()` loads config, connects the database and Redis, registers error handlers and the request-metrics hook, adds security headers to every response (nosniff, frame deny, no-referrer, Permissions-Policy, a strict CSP for API responses, HSTS in production, `Cache-Control: no-store` when an Authorization header is present, 30-day cache for `/static/`), and registers blueprints: auth, account, gym, admin, relationships (and chat). `GET /healthz` returns 200 only if the database answers and exercises are loaded. `GET /v1/app/config` is public and returns the Google client id and version info.

### Redis
Two instances. Durable (port 6379): token denylist, "valid after" stamps, rate-limit counters, request metrics. Cache (port 6380, evictable). The app refuses to start if both URLs are equal.

### Rate limiting and identity (`app/gateway/middleware.py`)
Per user (120 a minute), per device (60 an hour) and per IP (200 an hour). The client IP is the **last** entry of `X-Forwarded-For`. nginx must set that header from Cloudflare's `CF-Connecting-IP`; if not, everyone looks like one IP and gets blocked together. Every request should send `X-Device-Id`. `require_auth` checks the bearer token and the revocation list. `require_staff` is legacy; the admin portal uses its own allow-list.

### Auth (`app/auth/`)
- `POST /v1/auth/google {credential}`: verifies the Google ID token (issuer, expiry, audience = `GOOGLE_CLIENT_ID`, email verified). Finds the user by `google_sub`; else by verified email (links the account); else creates a user. Returns an access token (30 minutes) and a refresh token. `201` for a new account, `200` otherwise.
- Refresh tokens rotate on every use. A short grace window (30 s) covers a lost response. Reusing an old token counts as theft: all sessions are revoked.
- `POST /v1/auth/logout`, `POST /v1/auth/refresh`.
- `DELETE /v1/account {confirm:"DELETE"}`: soft-deletes the user (`deleted_at`, email replaced by `deleted_<id>_<ts>@deleted.invalid`, `google_sub` cleared), revokes tokens, and deletes all gym data and relationships. Managed (invited) accounts cannot delete themselves; only their manager can.

### Gym engine (`app/gym/service.py`, about 1,300 lines)
Constants: 3 sets, reps 7 to 13, weight step 5 kg (a real 2.5 kg step, never more than 20% in one move), max 20 sets per log, water target 8 glasses.

Plan building: `generate_plan` picks the user's level's number of exercises per day from the curated staples (counts per level come from `levels.csv`) so every muscle group is covered. Entries start at `start_weight_kg`, 3 sets, 7 reps. A user can swap an exercise for any library exercise of the same muscle group, add any library exercise to a day (`add_exercise`, max 12 per day; `suggest_exercises` ranks the top 5 for the chosen filters), remove one (`remove_exercise`, never the last of a day), lock an exercise, or search the whole library.

Today (`today_view`): shows status (`lift`, `done`, `rest`, `recovery_done`), the category, the exercises with today's logged sets, whether a recovery day is allowed, recovery-week state, pause state and the latest weekly summary. The muscle day slides: the next category is whatever follows the last one trained (push, pull, legs, repeat).

Logging (`log_sets`, `replace_today_sets`): validates sets, runs the **weight check** (a set 25% or more lighter, or 50% and at least 5 kg heavier, than the user's usual weight on that exercise needs `confirmed: true`; "usual" is the middle value of the last 9 sets, or the plan weight with no history), stores sets with a flag when confirmed, applies the **instant rule** (finishing at a lower weight than planned lowers the plan weight right away), and checks the ceiling milestone. Editing today restores the snapshot taken before the first log of the day and recomputes.

Weekly review (`run_weekly_review`): runs lazily, once per user per **7-day review window that starts on the day the person signed up** (IST, from `onboarded_at`; see `cycle_start` in `app/gym/service.py`), the first time that user's plan is read after the window closed. A Wednesday sign-up closes its first window on Tuesday night and is judged from Wednesday. There is no scheduled job, and because sign-ups spread over the week the work does too. Streaks, the heat map, recovery weeks and credit blocks still use Monday weeks; a window counts as a recovery week when a recovery week covers 4 or more of its days. For each active exercise it scores the week: each set scores reps and weight against the target, a session is the average of its sets (a missing set counts 0), and the week is the average of the sessions done.
- Move up: score 90% or more and every expected session done (1 per week on the 3-day plan, 2 on the 6-day plan). Reps +1 up to 13; at 13 the weight goes up and reps reset to 7.
- Hold: 60% to 90%, or a good week with a missed session.
- Ease back: below 60%. Reps minus 2 (not below 7), then the weight drops one step.
- Nothing logged: hold with no penalty; weeks 2, 4 and 8 in a row ease the weight 10% each.
- Skipped: locked exercises, windows mostly paused (4+ days), recovery windows. An exercise added or swapped mid-window is judged when that window closes, from the sets logged since (none = held, no penalty). `last_review_week` holds the start of the next window to judge; a chain left on old Monday weeks joins the person's own windows at the next boundary.
- Results are stored in `gym_weekly_reviews` (`week_start` is the window's first day) and shown by `GET /v1/gym/weekly`.

Per-set targets and levels (switch `GYM_PER_SET_ENGINE`, default off; `app/gym/progression.py`, `per_set.py`, `levels.py`): barbell, dumbbell and stack exercises get 3 targets (reps 8 to 13) worked out per set from what the person did, and a level per exercise from the weight bands. Full rules: `WEEKLY_UPDATE_DESIGN.md`. Choices the person must answer, stored in `gym_level_prompts`:
- Level-up (an exercise reached its ceiling): keep it (limits move up) or replace it. No close button; the backend refuses to log, swap or remove that exercise, or rebuild the plan (`409 level_choice_required`), until it is answered. The web app shows it as a full-screen pop-up (`#levelgate`, `checkLevelGate` and `answerLevel` in `frontend/src/main.js`) on every load until answered, one choice at a time, and a second tap is ignored while the first request runs. Tests: `tests/test_levels.py`, `testing/dom/flow_level_gate.cjs` (helper `testing/tools/make_level_prompt_user.py`).
- Add more: when the main level (largest share of exercises that can level, ties higher) rises above the highest level asked about, every day with fewer exercises than the usual count for that level must add exactly the missing number (`exercise_ids`). No skip. Asked once per level; removing exercises later never brings it back; a day filled with the Add button closes the choice by itself.
- Profile percentages and the main level count only exercises that can level (weighted ones with a weight range); bodyweight and assisted ones are left out.

Ceiling milestone: `levelup_weight_kg` is reached by lifting at it or by a weekly move up. Upgrades then pause until the user swaps the exercise, raises their level, or taps continue. Elite exercises have no ceiling. Assisted machines log the assistance load (less assistance is harder; 0 kg is the milestone).

Break mode: `POST /v1/gym/pause {reason}` pauses the weekly check. `injured` and `sick` keep the streak safe; `travelling`, `busy`, `other` do not. After 2, 4 or 8+ weeks away the weights ease 10%, 20% or 30% on return.

Recovery week: the user can start an easy week (current week only). While on, nothing is judged, the plan does not change, light-weight questions are not asked, and the streak is safe. One is suggested after about 4 weeks of training.

Streak: 6-day plan = daily streak (planned rest and recovery days count); 3-day plan = weekly streak.

Records and analysis: personal best per exercise (by estimated strength; bodyweight and assisted handled separately), a 140-day heat map, and an analysis that labels overall, consistency and volume as growth, normal, decline or new (thresholds 3% for exercise trends, 5% for 28-day comparisons).

Account deletion calls `purge_user_gym_data`.

### Managed people (`app/relationships/`)
`POST /v1/relationships` creates a pending invite and a token. The manager can pre-set the invitee's age, level and plan. `POST /v1/relationships/open {invite_token}` (public, rate-limited) creates a new user with a `@managed.invalid` email, onboards them, marks the invite active, and returns tokens. Opening again on another device signs in the same account. Revoking can also delete the account or sign the person out. `GET /v1/relationships/{id}/activity` returns the person's profile, streak, today and last 30 days.

### Chat (`app/chat/`)
`POST /v1/chat {message}` returns a fixed "coming soon" reply (max 1,000 characters). The real coach is not built.

### Breaks and the monthly protected days (`app/gym/rest_credits.py`)
A break (`gym_pauses`) is open-ended. Injury or illness: unlimited, streak safe. A personal break (`travelling`, `busy`, `other`) protects the streak for up to 7 days per rolling 30 days when it was started by someone who trained 2 full weeks in the last 4 (`eligible`, set at the start; breaks from before migration `0013` have `eligible = false` and keep the old behaviour). `protected_break_days` applies the sliding budget; credit days above the small amount (`SMALL_USE_DAYS`: 1 on the 3-day plan, 2 on the 6-day plan) reduce it to that amount, and protected break days above the small amount limit credits the same way (`status.limited_by_break`). For the weekly check, every break day is excused per day through `excused_days` (credit days plus break days, minus days the person trained), using the same Push, Pull, Legs rotation rule as credits; the older rule (4 or more break days and nothing logged = `paused`) still comes first. A workout ends the break (`end_pause`), so only the days used count. Tests: `tests/test_breaks.py`, `testing/dom/flow_break.cjs`.

### Rest-day credits (`app/gym/rest_credits.py`)
Earned by training on a planned rest day (lifting with 3+ sets, or a 15+ minute run or cycle; a walk counts as the recovery day instead), stored in `gym_rest_credits` (migration `0012`; `earned_on` unique per user, `used_for` is the covered training day). Spent only on request, oldest first, to cover missed days up to 7 days back or booked days up to 7 days ahead. Limit: 7 covered days per block, then 2 full training weeks to unlock the next block (constants at the top of the file: `BLOCK_CAP`, `UNLOCK_WEEKS`, `CLAIM_DAYS_BACK`, `AHEAD_DAYS`, `EARN_MIN_SETS`, `EARN_MIN_CARDIO_S`, `GRACE_DAYS`). A covered day counts as active for the streak and is excused in the weekly check: `excused_by_category` removes one expected session from the muscle day that would have come next in the Push, Pull, Legs cycle, and an expected count of 0 gives the `excused` decision. `run_weekly_review` holds a finished week back until Wednesday when the person has usable credits and unclaimed missed days. Credits are deleted with the account. Tests: `tests/test_rest_credits.py`, `testing/dom/flow_rest_credits.cjs` (seed an account with `testing/tools/make_credit_user.py`).

### GPS activities (`app/activity/`, `frontend/src/gps.js`)
Behind `GPS_ENABLED` (default off). A person records a run, walk or cycle in the browser: `frontend/src/gps.js` (pure functions, unit-tested in `testing/dom/gps_engine.test.mjs`) filters bad points (accuracy over 30 m, impossible jumps, GPS wobble), measures distance, moving time and gaps, and thins the route. The page asks the phone to keep the screen on (Wake Lock), saves progress to local storage every few seconds, and offers to continue after a reload. Browsers may pause location when the screen is off or the app is switched, so tracking is best effort; gaps are shown, never hidden. Maps use Leaflet (bundled, loaded only when a map is first shown, file `frontend/src/routeMap.js`) with OpenStreetMap tiles and the on-screen credit "© OpenStreetMap contributors"; if the library or tiles fail the page shows a plain route line, and recording never depends on the map. OpenStreetMap's free tiles are for light use, so move to a paid or self-hosted tile service when usage grows. If GPS measured no distance (a treadmill, indoors) the person types it and the activity is saved with `source: manual`. Saving calls `POST /v1/activity`. Table `gps_activities` (migration `0010`) holds kind, times, India date, durations, distance and a thinned route. A saved activity counts for the streak and the heat map, never for plans, weights or the weekly check, and is deleted with the account. Coaches see totals only; the admin portal sees counts only.

### Alerts (`app/platform/alerts.py`)
Unhandled errors (5xx) are queued to a background thread that posts to Slack with a plain-language likely cause. It first tries rules, optionally an AI call (OpenRouter, off by default). Messages are scrubbed for secrets, deduplicated (15 minutes) and capped (20 an hour). Errors are also saved to `app_issues`.

### Metrics (`app/platform/metrics.py`)
Each request is counted per minute in Redis (count, 4xx, 5xx, latency buckets for the 95th percentile). `scripts/collect_server_metrics.py` (run every minute from cron) writes a `server_metrics` row using `psutil`, database stats and the Redis counters.

## 8. Exercise dataset (`data/gym/`)

| File | Content |
|---|---|
| `gym_exercises.csv` | 1,275 exercises, 21 columns, 134 curated staples |
| `levels.csv` | the 4 levels and exercises per day |
| `muscle_groups.csv` | 11 muscle groups and their day (push, pull, legs) |
| `plan_templates_ppl.csv` | 3-day and 6-day layouts |
| `recovery_exercises.csv` | 44 recovery and stretching moves |
| `exercise_keys_for_ai.csv`, `custom_plan_*` | for the planned custom plan import |

Muscle groups by day: Push = chest, shoulders, triceps. Pull = back (with rear delts and traps), biceps, forearms. Legs = quads, hamstrings, glutes, calves, abs.

Load and refresh into the database with `python -m app.gym.loader` (it also removes stale, unreferenced exercises). The loader runs on every deploy. Check consistency with `python data/gym/validate_dataset.py` (CI runs it).

GIFs: `/static/exercisedb_gifs/<exercise_id>.gif`. They are **not in git** (about 110 MB). They are uploaded to the server separately and served by nginx at `cdn.irontix.com`. The GIF source and licence must be confirmed before a public launch (see section 17).

Data quality work done: unsafe exercises removed; Elite no ceilings; weight outliers checked. Still open: a Gemini review of every exercise (name, steps, GIF, muscle, equipment) merged into the CSV.

## 9. Frontend

Files: `frontend/index.html` (user app), `src/main.js` (about 1,100 lines, all user screens), `src/style.css`, `admin.html`, `src/admin.js`, `src/admin.css`, `public/privacy.html`, `public/terms.html`, `public/_headers`. Vite builds two pages (user app and admin).

How `main.js` works:
- A single object `S` holds state (meta, profile, plan, today, streak). `api(method, path, body)` adds the bearer token and device id; on 401 it calls `refreshTokens()`. A network failure does not sign the user out; only 400/401/403 from refresh does.
- Tokens and a few settings live in `localStorage` (via a safe `store` wrapper).
- The player has two text buttons, "Swap exercise" and "+ Add exercise"; the Today screen lists the day's exercises (a green tick marks finished ones) with its own "+ Add exercise" button. Screens: chat-style home (`greet`, water card in a pinned dock, recovery week and break messages), onboarding, today, workout player, dashboard (heat map, records, water), library and swap, settings, weekly upgrades, analysis, people (invite links), recovery picker, milestone sheet.
- Workout player (`P` state): rows for every set (logged ones filled, remaining ones shown as "Logged N of M sets"), rest timer, weight-check confirmation, extra set button, edit-today. Unfinished work is saved in `localStorage` under `wip` so closing the browser mid-workout loses nothing.
- GIFs load from `VITE_ASSET_URL` (the CDN) when set.
- All user-supplied text is escaped before it is put into HTML.
- **Screen sizes (rule for every new screen or pop-up):** every pop-up uses the one shared container (`#sheet` with `.sheet-head` for the x and Back, and `#sheet-content` as the only scrolling area). Never put a close or Back button inside scrolling content, never size an overlay with `vh` alone or fixed pixels (use `dvh` with a `vh` fallback), and keep clear of the notch and home bar with `env(safe-area-inset-*)`. `testing/viewport/check_popups.cjs` opens every pop-up in Chrome at 10 phone, tablet and desktop sizes and checks that the x and Back stay on screen and tappable; add a new pop-up to its list.

Admin portal (`admin.js`): 13 screens: Overview, Growth, Levels & plans, Engagement, Time in app, Features, Funnels, Coach interest, Reliability, Server load, Weekly engine, Invite links, People. The first screens use real data. Time in app, Features, Funnels and Coach interest need tracking that is not built yet (placeholders).

Security headers for the web host are in `public/_headers` (CSP allowing only Google sign-in, HSTS, nosniff).

## 10. Admin portal (API and rules)

Routes under `/v1/admin/*` (see `API_REFERENCE.md` for the response shapes): `me`, `overview`, `timeseries`, `progress`, `levels`, `weekly-engine`, `invites`, `users`, `users/{id}/reveal`, `errors`, `server`, `health`.

Rules:
- Access needs a valid token, an active account, a verified email, and the email in `ADMIN_EMAILS`. Others get `403 Not available.`
- All routes are GET and read-only. Every call is written to `admin_audit`.
- Emails are masked (`a***@gmail.com`). Only the reveal route shows a full email, and it is always audited.
- Real users = rows with `deleted_at IS NULL`. People who joined by invite link (`@managed.invalid`) count as users and are also shown separately as "invited".
- "Active" means the person logged a set that day. Dates are IST.
- Strength growth: one average over all people. A lift counts once it is logged in two different weeks at least 14 days apart. Bodyweight, assisted and flagged sets are left out. Splits: by level, by time training, by self sign-up vs invited.
- Server load verdict: `healthy`, `busy` or `upgrade`, with each check's warning and danger level and plain advice.

## 11. Production architecture

```
Phone/browser
   |  https://irontix.com  (Cloudflare Pages: built frontend)
   |  https://api.irontix.com  --> Cloudflare (proxy, certificate) --> nginx (443, Cloudflare origin certificate)
   |                                                                     |-- api.*: proxy to gunicorn 127.0.0.1:8000
   |                                                                     |-- cdn.*: static GIF folder /var/www/cdn/static/exercisedb_gifs
   v
AWS EC2 t3.micro, Amazon Linux 2023 (user ec2-user), 1 GB RAM + swap file, Elastic IP
   - gunicorn (2 workers x 8 threads) managed by systemd unit `gymapp`
   - PostgreSQL 15 tuned for 1 GB
   - Redis durable (6379) and Redis cache (6380, systemd unit `redis-cache`, runs as user `redis6`)
   - code in /opt/gymapp (git clone + .venv); settings in /etc/gymapp.env
```

Cloudflare: DNS, proxy, SSL mode Full (strict) with a free origin certificate (`/etc/ssl/cf-origin.pem`, `.key`), Pages for the web app.

Google sign-in: a Google Cloud OAuth Web client. Authorized JavaScript origins must include every address the web app runs on (irontix.com and any www/admin names, plus localhost for development). A missing origin gives `origin_mismatch`.

## 12. Deploying and updating

Normal flow: change code in the repository folder, commit, push to `main` on GitHub. CI runs. When CI succeeds, `deploy.yml` connects to the server over SSH and runs `scripts/deploy.sh <commit>`.

`scripts/deploy.sh`: backs up the database, fetches and checks out the commit, installs requirements, runs `alembic upgrade head` and `python -m app.gym.loader`, restarts `gymapp`, and waits for `/healthz`. If any step fails it goes back to the previous commit and restarts. Required GitHub secrets: `VM_HOST`, `VM_USER` (`ec2-user`), `VM_SSH_KEY`. The server's clone needs read access to the private repository (credential helper or deploy key).

The web app is built and published by Cloudflare Pages from the repository (build: `npm run build` in `frontend`, output `dist`, environment `VITE_API_URL=https://api.irontix.com`, `VITE_ASSET_URL=https://cdn.irontix.com`).

Pushing code to GitHub is enough for code changes. It does not update: GIFs (upload by hand), server settings (`/etc/gymapp.env`), Cloudflare or Google settings, or cron entries.

First-time server setup is in `DEPLOY_FREE.md` (written for Oracle and Ubuntu; on Amazon Linux use `dnf`, user `ec2-user`, `redis6`, `nginx` conf in `/etc/nginx/conf.d`).

## 13. Backups and recovery

- `scripts/backup_db.sh`: `pg_dump` compressed with gzip, verified with `gzip -t`, keeps the newest 30 (`BACKUP_KEEP`). Needs `DATABASE_URL`. Run daily from cron; `deploy.sh` also runs it before each update.
- Off-server copy: plan is an S3 bucket with a 30-day lifecycle and a write-only IAM role for the server. A server-only backup is lost if the server is lost.
- Restore: create an empty database, `gunzip -c file.sql.gz | psql <url>`, then `alembic upgrade head`. Restore into an empty test database at least once and record the date.
- What is lost if the server crashes with no off-server copy: all users and workout history. The code and the dataset are safe in GitHub. The GIFs are safe in the owner's upload bundle.
- Old refresh tokens: `scripts/cleanup_expired_refresh_tokens.py` deletes dead rows (run weekly from cron).

Cron entries needed on the server (check `crontab -l`): backup daily, `collect_server_metrics.py` every minute, token cleanup weekly.

## 14. Monitoring and alerts

- `GET /healthz` for an uptime monitor (UptimeRobot or similar).
- Slack alerts for unhandled errors (set `SLACK_ALERTS_ENABLED=true` and `SLACK_WEBHOOK_URL`).
- Admin portal screens: Reliability (errors), Server load (CPU, memory, requests, slowest requests, verdict), Weekly engine.
- Systemd logs: `journalctl -u gymapp -n 100`.

## 15. Security summary

- Google-only sign-in, ID token verified server side. No user passwords exist.
- Short access tokens, rotating refresh tokens with theft detection, revocation list in Redis.
- Rate limits per user, device and IP; request body limit 1 MB.
- Strict CSP and other headers on API and web app; HSTS in production; CORS limited to listed origins.
- All SQL via SQLAlchemy parameters; frontend escapes user text.
- Admin portal read-only, allow-listed, audited, emails masked.
- Secrets only in environment files and GitHub secrets. A scan of the repository for secrets and personal traces runs when the clean copy is built.
- Known gaps: 10-year session lifetime; no tracking-consent banner (privacy page must match reality); legal pages still have placeholders.

## 16. Testing

- Backend: `tests/` covers auth, tokens, Google sign-in, rate limits, headers, gym engine (logging, weekly review, outliers, recovery week, pause), managed people, admin, server metrics, alerts. About 250 tests. They need PostgreSQL (CI uses a Postgres 16 service).
- Frontend: `testing/dom/flow_*.cjs` run the built bundle in jsdom against a live local backend (player, edit logged sets, recovery week, break mode, device save and refresh, admin portal with 39 checks, and more).
- Simulation helpers for the weekly engine are in `testing/tools/` (oracle comparisons and multi-week simulations).
- CI (`ci.yml`): backend job (validate dataset, migrate, pytest) and frontend job (`npm ci`, `npm run build`).
- Layout (`layout.yml`, a separate workflow so it never blocks a deploy): builds the app, starts the backend and runs `testing/viewport/check_popups.cjs` in Chrome.

## 17. Open items and risks (as of 2026-11-14)

Product and data
- Merge the Gemini exercise review (names, steps, GIF match, equipment, muscle) into the CSV.
- Move about 60 stretches and poses out of the strength list; fix leftover tags in names; fix "other" equipment.
- Confirm the licence for the exercise GIFs and add attribution.
- 6-day plan repeats the same exercises on both push, both pull and both legs days (add A/B variation). 4 and 5 day plans do not exist.
- Real coach chat, custom plan import, goal-based training, time-zone setting, shorter sessions.
- Admin tracking not built: time in app, feature usage (GPS usage is real, from saved activities), funnels, coach interest.

Operations (verify each)
- GIF upload complete (1,275 files) and the CDN address returns a GIF.
- Backups: cron, off-server copy, one tested restore.
- Cron for server metrics; uptime monitor; Slack webhook.
- `www` and `admin` custom domains (if wanted); Google test users or publishing the OAuth screen so friends can sign in.
- Auto-deploy secrets and server git access.
- Real-phone tests, especially iPhone Safari.
- Free-tier or low-cost hosting can be reclaimed; keep an off-server backup.

Legal
- `privacy.html` and `terms.html` have placeholders (date, contact email, hosting provider, retention, minimum age, media attribution). Have them read by someone qualified.
- Irontix is owned by Ayush Kumar (2026). The code base was written by the owner.

## 18. Working agreements for this project

- Do not commit or push from the old working folder. Work and push only from the repository folder that points to the Irontix repository.
- The owner runs git commands. AI assistants should edit files and run tests, then tell the owner what to commit.
- Never paste secrets (keys, passwords, tokens, webhook URLs) into chats, issues or commits.
- GIFs, `.env*` files, backups and logs are never committed.
- Keep answers and explanations short and plain.

## 19. Glossary

- PPL: push / pull / legs training split.
- Curated staple: one of 134 default exercises used to build plans.
- Ceiling milestone (`levelup_weight_kg`): the weight at which upgrades pause for a choice.
- Weight check: a "are you sure?" step for a very light or very heavy set.
- Instant rule: plan weight follows a lower weight lifted today.
- Recovery day vs recovery week vs break mode: a light movement day (max 1 per week), an easy week the user opts into, and a pause for injury, illness, travel or busy time.
- Managed person: an account created through someone else's invite link.
- IST: India Standard Time, used for all days and weeks.

## 20. How to change things safely

1. Read the section above for the area you touch, then the code itself.
2. Backend change: edit the code, add or update tests in `tests/`, run `python -m pytest tests`.
3. Database change: add a new migration file in `migrations/versions/` (next number after `0018`), never edit an old one. Update the model. Test `alembic upgrade head` on a fresh database.
4. Exercise data change: edit the CSV, run `python data/gym/validate_dataset.py`, then `python -m app.gym.loader`.
5. New route: add it in the matching `routes.py`, document it in `API_REFERENCE.md`, protect it with `require_auth`, validate every input, return errors through `app/platform/errors.py`.
6. Frontend change: `npm run build` must pass; run the matching `testing/dom/flow_*.cjs`; escape any user text put into HTML.
7. Weekly-engine rules are product rules. Changing a threshold needs the owner's agreement and updates to tests, `API_REFERENCE.md` and this guide.
8. After merging to `main`, check that CI passed and that `/healthz` on the live API is `ok`.
9. Update this guide and `PENDING_FEATURES.md` in the same change.
