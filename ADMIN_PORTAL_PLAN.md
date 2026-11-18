# Admin portal: implementation plan

A read-only super-admin portal that shows how the app is used and whether it is healthy. This plan says what to measure, where each number comes from, how it is collected, stored, secured and drawn, and in what order to build it.

## 1. Goals, non-goals, principles

**Goals.** One place where the owner can answer, without opening a database:

- How many people signed up, stayed, left or deleted their account, per day.
- How many people used the app each day, and each feature each day.
- How long people spend in the app (total, average, per session).
- How many people opened the "coming soon" coach chat and how many tried to use it.
- Which part of the app is failing right now, and what the errors are.

**Non-goals (first version).** Editing users, sending messages, refunds, A/B testing, session replay, any third-party tracker, any per-person workout detail.

**Principles.**

1. **Server is the source of truth.** Anything the server already knows (sign-ups, sets logged, water, breaks) is read from the real tables. The browser only reports what the server cannot see (screens opened, searches, time spent, front-end crashes).
2. **Count, do not spy.** Store counts and ids, never message text, weights, emails or health detail in analytics. Admins see aggregates first and masked emails if they open a person.
3. **Read from rollups, not raw events.** Raw events are for debugging and recomputing. Charts read a small daily table, so the portal stays fast and cheap as the app grows.
4. **One day means one IST day** everywhere (the app already rolls the day at midnight India time).
5. **Boring tech, zero new cost.** Postgres, Redis, Flask, the existing Vite frontend, Cloudflare. No new service to run.
6. **Ship a thin vertical slice first.** The first release uses only data that already exists, so the owner sees real numbers in the first days, before any instrumentation is written.

## 2. What exists today (checked in the code) and what is missing

| Need | Exists today | Gap |
|---|---|---|
| Sign-ups per day | `users.created_at` | none |
| Deleted accounts per day | `users.deleted_at` (soft delete keeps the row) and `DeletionRequest` | none; raw data is purged but the row and the date stay |
| Active people per day (proxy) | `gym_set_logs.logged_on` (date) | only people who logged a set; not people who merely opened the app |
| Feature use for core features | `gym_set_logs`, `gym_water_logs`, `gym_recovery_logs`, `gym_recovery_weeks`, `gym_pauses`, `gym_plan_entries`, `gym_weekly_reviews`, relationships | each is a table, so a daily count is one query |
| UI-only features (library search, history, records, analysis, settings, coach chat) | nothing | needs client events |
| Time in app, sessions | nothing | needs session heartbeats |
| Server errors | `app_issues` (written by the 500 handler, plus the Slack alert) | no grouping, no endpoint, no status, no trend |
| Front-end crashes and failed API calls | nothing | needs a client error reporter |
| Latency and error rate per endpoint | nothing | needs request metrics |
| "Which feature is down" | nothing | needs endpoint-to-feature mapping and health rules |
| Admin identity | `users.is_staff` | add an email allow-list |

## 3. Metric definitions (so every chart means one thing)

- **Sign-up:** a `users` row created that IST day. A person who opens an invite link gets their own account and counts as a new user. Every total includes them; screens also show them separately as "invited by link", and growth is split into people who signed up themselves and people invited by link.
- **Deleted account:** a `users` row whose `deleted_at` falls on that IST day.
- **Active user (DAU):** a user with at least one session that IST day (a session = the app was open and visible). **Engaged user:** a user who logged at least one set that day. Both are shown; engaged is the honest "really used it" number.
- **WAU / MAU:** distinct active users over the trailing 7 / 28 days. **Stickiness:** DAU divided by MAU.
- **New vs returning:** new = first session ever is that day.
- **Retention D1 / D7 / D30:** of the users who signed up on day 0, the share active on day 1, day 7, day 30.
- **Session:** starts when the app becomes visible after sign-in, continues while visible with a heartbeat every 30 seconds, ends after 2 minutes without one.
- **Time in app:** the sum of heartbeat intervals, each capped at 45 seconds, so a tab left open in the background cannot inflate it. Reported as total, average per active user per day, average per session, and a histogram.
- **Feature user:** a distinct user who triggered that feature's event (or has a row in its table) that day.
- **Average strength growth:** for each person and each lift, the change in estimated strength (heaviest set adjusted for reps) from their first logged week to their latest, needing two weeks at least 14 days apart; bodyweight, assisted and flagged sets are left out; each lift is limited to between -50% and +200%; a person's growth is the average over their lifts; the platform figure is the average over people (shown with the median, the per-week rate, the share who improved, stayed the same or declined, and a split by level and by time training). One number for everyone, not one per person.
- **Feature health:** for each feature, the error rate of its endpoints over the last 15 minutes, green under 2%, amber 2% to 10%, red above 10% (and ignored below 10 requests).
- **Coach interest:** distinct users who opened the coach chat, and distinct users who sent a message to it.
- **Level share:** the number of users whose current level (`gym_profiles.level`) is Beginner, Little Experienced, Pro or Elite, and the same for plan (3-day, 6-day). A history of changes comes from the `level_change` event.
- **Invite link:** one `managed_relationships` row created by one person (the "manager"). Counted at the moment it is created, so it still counts after the person deletes their account. Statuses are pending, accepted and revoked.
- **Weekly engine healthy:** all four are true: (1) no overdue weeks, meaning no finished week without a review for anyone who was active in the last 7 days; (2) no errors from the review code in the last 24 hours; (3) the daily self-test passes; (4) the mix of outcomes is normal (the share of "ease back" is not above twice its 28-day average).

## 4. Your list, mapped to its source

| What you asked | Metric | Source |
|---|---|---|
| How many users create accounts | sign-ups per day, total | `users.created_at` |
| How many are actively using | DAU, WAU, MAU, engaged | sessions, `gym_set_logs` |
| Per day: date X has so many people | table and line of DAU per date | `daily_metrics` |
| How many people use each feature, per day | one table per feature, date and users | server tables plus client events (section 8) |
| How many delete the account | deletions per day, total, deletion rate | `users.deleted_at` |
| How many want the coach chatbot | opens and messages, unique users | client events `chat_open`, `chat_message` |
| Which feature is down | feature health board | request metrics and probes |
| App crash, errors | error groups with counts, first and last seen, trend | `app_issues` (extended) and client errors |
| Total time people used the app | total active hours per day | `app_sessions.active_seconds` |
| Average time per person | active seconds per active user, per session | same |
| How many users chose which level (and plan) | users per level, per plan, level by plan, how it changes over time | `gym_profiles.level`, `gym_profiles.plan_code`, `level_change` events |
| Is the weekly progress engine working | health badge, reviews run per week, outcome mix (move up, hold, ease back, paused, locked), overdue weeks, errors, last run, self-test result | `gym_weekly_reviews`, `app_issues`, daily self-test (section 7.9) |
| How many invite links were created in total | links created per day and total, by status (pending, accepted, revoked), accept rate | `invite_create`, `invite_accept` events written by the server |
| Which Gmail created how many links | per creator: links created, accepted, still pending, revoked | server-side `invite_create` events, grouped by creator |

Extra views worth having at no extra cost: retention table, onboarding funnel (opened sign-in, signed in, finished onboarding, first workout, three workouts in week one, back in week two), time-of-day heat map, level and plan split (Beginner / Little Experienced / Pro / Elite, 3-day / 6-day), device and browser split, app-version adoption, backup age and uptime.

## 5. Architecture

```
 Browser (web app)                         Browser (admin page)
   track(name, props)  ----- batch ------>   charts, tables
   heartbeat / session
   error reporter                                   |
        |                                           | GET /v1/admin/*  (Google sign-in, allow-list)
        v                                           v
 Flask API on the VM  --------------------  Admin blueprint (read-only)
   POST /v1/events (validate, dedupe)              |
   request middleware ---> Redis counters          |
   error handler ---------> app_issues             |
        |                                           |
        v                                           v
 Postgres: usage_events, app_sessions, app_issues, request_metrics,        daily_metrics  <---  nightly rollup job
           probe_results, admin_audit  + existing tables                   (cron on the VM, idempotent)
```

Cloudflare sits in front as today. The admin page is a separate static site (`admin.irontix.com`) behind Cloudflare Access (free for up to 50 people) as a second lock. The API still checks the allow-list itself, because the edge is never the only gate.

## 6. Data model (new migration `0008_analytics`)

```
usage_events
  id           bigint identity primary key
  event_id     uuid not null unique             client-made, makes retries safe
  ts           timestamptz not null default now()   server time is the truth
  day_ist      date not null                    (ts in Asia/Kolkata)::date, set on insert
  user_id      uuid null
  session_id   uuid null
  name         text not null                    from a fixed list (section 8)
  props        jsonb not null default '{}'      at most 1 KB, no personal data
  app_version  text, platform text
  index (day_ist, name), index (user_id, ts)

app_sessions
  id uuid primary key, user_id uuid not null, day_ist date,
  started_at, last_seen_at, ended_at null,
  active_seconds int, screens int, app_version text, platform text
  index (day_ist), index (user_id, started_at)

app_issues  (existing table, extended)
  + fingerprint text, status int, method text, source text ('server' | 'client' | 'api_failure'),
    exception text, app_version text
  index (fingerprint, created_at)

request_metrics (per minute, per endpoint)
  minute timestamptz, endpoint text, method text,
  count int, errors_4xx int, errors_5xx int, dur_ms_sum bigint, dur_buckets int[]
  primary key (minute, endpoint, method)

probe_results
  ts, probe text ('healthz' | 'plan' | 'today' ...), ok bool, ms int, detail text

ops_status
  key text primary key ('last_backup', 'last_rollup', ...), value jsonb, updated_at

daily_metrics   (the only table the charts read)
  day date, metric text, dimension text default '', value double precision,
  primary key (day, metric, dimension)
  examples: ('2026-11-10','dau',''), ('...','feature_users','water'), ('...','signups',''),
            ('...','active_seconds',''), ('...','retention_d7','cohort:2026-11-03')

admin_audit
  id, ts, admin_user_id, action, params jsonb, ip
```

Rules: `daily_metrics` rows for finished days are written once and kept forever (they hold no personal data). Only the last three days are recomputed on each run. Raw `usage_events` and `app_sessions` are kept 90 days, then pruned by a weekly job.

**Account deletion.** The existing `_purge_user_data` also deletes that user's rows in `usage_events` and `app_sessions`, and sets `user_id` to null in `app_issues`. Past `daily_metrics` stay, since they are anonymous totals. This keeps the privacy promise and the history.

## 7. How the data is collected

**7.1 Client tracker (about 120 lines in the web app).** `track(name, props)` puts an event in an in-memory queue, copied to `localStorage` so a closed tab does not lose it. It flushes every 10 seconds, at 20 events, or when the page is hidden (`fetch` with `keepalive`). Each event has a UUID, so a retry is harmless. Events are sent only after sign-in, plus three anonymous ones (`signin_view`, `signin_click`, `signin_failed`) keyed by the existing device id. Failures are silent: analytics must never break the app, never block a screen, and stop retrying after 3 attempts.

**7.2 Ingest endpoint `POST /v1/events`.** Authenticated, body of at most 50 events. The server checks each name against the allow-list, drops unknown names, truncates `props` to 1 KB and rejects nested structures, rate-limits to 120 events a minute per device, sets `ts` and `day_ist` itself, and inserts with `ON CONFLICT (event_id) DO NOTHING`. It answers `204` in all cases that are not a client error.

**7.3 Sessions and time in app.** On open and whenever the page becomes visible the client calls `POST /v1/session` and gets a session id. While visible it sends `POST /v1/session/<id>/beat` every 30 seconds. The server does one `UPDATE` of the session row (`active_seconds += min(gap, 45)`, `last_seen_at = now()`), not one insert per beat, so the heartbeat costs almost nothing. `visibilitychange` stops and restarts it. A session with no beat for 2 minutes is treated as ended.

**7.4 Server-derived facts.** The nightly rollup reads these straight from the app tables: sign-ups, deletions, engaged users, sets logged, water use, recovery days, recovery weeks, breaks (with reason), weekly upgrades run, plan level and plan code, managed-plan invites and accepts. These are exact and cannot be blocked by an ad blocker.

**7.4a Invite links need a server-side count.** Today `managed_relationships` rows are deleted when either person deletes their account, so counting rows later would lose history. The invite endpoints therefore also write a server-side event (`invite_create` with the relation type, `invite_accept`, `invite_revoke`) at the moment each happens. These are written by the server, not the browser, so they are exact. The per-person table (who created how many) is built from these events while the creator still exists; after deletion the person's rows go, and only the anonymous daily totals remain.

**7.5 Errors.**

- Server: the existing 500 handler already writes `app_issues`. Extend `record_issue` with the endpoint, method, status, exception class and a **fingerprint** (a hash of exception class plus the top application frame plus the endpoint) so 400 repeats of one bug show as one group with a count.
- 4xx are not errors, but a spike of 401 or 429 is shown as a signal.
- Client: `window.onerror`, `unhandledrejection`, and every failed API call (network failure or 5xx) are reported as `client_error` / `api_failure` events with a screen name and a fingerprint. De-duplicated in the browser (same fingerprint at most once per minute) and capped at 20 per session.
- The Slack alert stays the "wake me up" channel. The portal is where trends live.

**7.6 Request metrics.** A Flask `after_request` hook increments Redis hash counters keyed by minute and endpoint pattern (the route rule, not the raw URL, so ids do not create thousands of keys): request count, 4xx, 5xx, a duration histogram with fixed buckets (50, 100, 250, 500, 1000, 2500 ms). A cron job every 5 minutes moves finished minutes into `request_metrics` and deletes them from Redis. No database write happens in the request path.

**7.7 Probes.** A cron job on the VM every 5 minutes calls `/healthz` and a few cheap read endpoints with a dedicated canary account, and writes `probe_results`. This catches "the app is down" when no user is around to hit the error. The uptime monitor from the deploy guide stays as the independent outside check.

**7.9 Weekly engine monitor.** The weekly review runs lazily, when a person opens the plan, logs a set or resumes from a break. That makes "is it working" a question about three things:

1. **Output:** the nightly rollup counts `gym_weekly_reviews` rows per week by `decision` (move up, hold, ease back, paused, locked), so the portal shows how many reviews ran, the outcome mix, average adherence, and how many exercises moved up or down. It also stores the newest `created_at` as the last run.
2. **Overdue weeks:** for every user active in the last 7 days, the job counts finished training weeks (after the first week and outside breaks and recovery weeks) that have no review row. This should be 0. A non-zero count means reviews are being skipped, and the portal lists how many people and which weeks.
3. **Failures:** `run_weekly_review` reports any exception with a stable fingerprint (`weekly_review`), so errors in the engine are a separate line on the Reliability screen, not buried among other errors.
4. **Self-test canary:** once a day a cron job runs a small fixed scenario set (a perfect week, a middling week, a bad week, an empty week, a paused week, a locked exercise) against a throw-away user inside a transaction that is rolled back, and checks each decision against the expected answer. It reuses the independent re-implementation already in `testing/tools/weekly_oracle_test.py`. The result goes into `probe_results` (`weekly_engine_selftest`).

The weekly engine badge is green when all four are healthy, amber when overdue weeks exist or the outcome mix is unusual, and red when the self-test fails or the review code is throwing errors.

**7.8 Ops status.** `scripts/backup_db.sh` writes `last_backup` into `ops_status` on success; the rollup job writes `last_rollup`. The portal shows the age of each in red when stale.

## 8. Event list (fixed; anything else is dropped)

Every event carries `session_id`, `app_version`, `platform`. `props` are tiny and contain no personal data.

| Group | Events (props) | Used for |
|---|---|---|
| Pre-login | `signin_view`, `signin_click`, `signin_failed (reason)` | sign-in funnel |
| App | `app_open`, `screen_view (screen)` | engagement, screen counts |
| Onboarding | `onboarding_start`, `onboarding_step (n)`, `onboarding_done (level, plan)` | funnel |
| Workout | `workout_start`, `exercise_done (idx)`, `workout_finish (exercises, sets)`, `workout_abandon`, `edit_sets`, `weight_check_shown (kind)`, `weight_check_choice (yes\|edit\|back)` | player usage, drop-off |
| Plan | `plan_view`, `exercise_swap`, `exercise_lock`, `custom_exercise_add`, `level_change`, `plan_change` | feature use |
| Library | `library_open`, `library_search (has_query)`, `exercise_detail_open` | feature use |
| Wellness | `water_add`, `water_remove`, `recovery_day`, `recovery_week_start`, `recovery_week_end`, `break_start (reason)`, `break_resume` | feature use |
| Insight | `dashboard_open`, `records_open`, `history_open`, `weekly_open`, `analysis_open` | feature use |
| People | `people_open`, `invite_create (relation)`, `invite_open`, `invite_accept` | managed plans |
| Settings | `settings_open`, `profile_save`, `account_delete_start`, `account_delete_confirm` | feature use, churn |
| Coach | `chat_open`, `chat_message (length)`, `chat_chip_tap` | **how many want the coach** |
| GPS | built: counts come straight from `gps_activities` (`GET /v1/admin/gps`); `gps_denied` would need the tracker | how many people use GPS |
| Quality | `client_error (fingerprint, screen)`, `api_failure (endpoint, status)` | crashes |

Coach messages store their **length only**, not the text. If you later want the text to learn what people ask for, add it as a separate, clearly worded opt-in, and say so in the privacy page.

## 9. Rollups and queries

A nightly script `scripts/rollup_metrics.py` (cron at 02:30 IST) fills `daily_metrics` for the last 3 days and any missing earlier day. It is idempotent: it deletes and rewrites the rows it owns for the window inside one transaction. Example definitions:

```
dau            select day_ist, count(distinct user_id) from app_sessions group by 1
engaged        select logged_on, count(distinct user_id) from gym_set_logs group by 1
signups        select (created_at at time zone 'Asia/Kolkata')::date, count(*) from users group by 1
deletions      select (deleted_at at time zone 'Asia/Kolkata')::date, count(*) from users where deleted_at is not null group by 1
active_seconds select day_ist, sum(active_seconds) from app_sessions group by 1
feature_users  select day_ist, name, count(distinct user_id) from usage_events group by 1, 2   (client features)
               plus one query per server feature (water, recovery, breaks, ...)
retention      cohort = signup day; active on day N = exists a session on cohort_day + N
```

"Today" is the only live number. It is computed on request from the raw tables for the current IST day and cached in Redis for 60 seconds. Everything older reads `daily_metrics`. Backfill: the first run reconstructs history for sign-ups, deletions, engaged users and server-derived features from the existing tables, so charts have history from day one. Sessions and client events start from the day instrumentation ships.

## 10. Admin API (all `GET`, all behind the allow-list)

Common query parameters: `from`, `to` (IST dates), `granularity=day|week|month`, `compare=previous` (adds the previous period for comparison). All responses are `{series: [...], total: ..., meta: {...}}`. No endpoint returns an email unless it is the masked person view.

| Endpoint | Returns |
|---|---|
| `/v1/admin/overview` | headline cards (total users, DAU, WAU, MAU, stickiness, signups today, deletions today, avg session, error rate, uptime, last backup) with 7-day sparklines |
| `/v1/admin/timeseries?metric=` | `signups`, `deletions`, `net_growth`, `dau`, `engaged`, `sessions`, `active_seconds`, `avg_session_seconds` |
| `/v1/admin/features` | every feature: users today, users in range, trend, share of active users |
| `/v1/admin/features/<name>` | one feature: daily users and events, new vs repeat |
| `/v1/admin/funnel?name=onboarding\|first_week` | step counts and drop-off |
| `/v1/admin/retention?cohort=week` | cohort table for D1, D7, D30 |
| `/v1/admin/coach` | opens, messages, unique users per day, share of active users |
| `/v1/admin/levels` | users per level (Beginner, Little Experienced, Pro, Elite), per plan (3-day, 6-day), level by plan, level changes per day, level mix of new sign-ups |
| `/v1/admin/weekly-engine` | health badge and why, last run, reviews per week, outcome mix per week, overdue weeks (count and list), engine errors, self-test history, exercises that moved up or down |
| `/v1/admin/invites` | links created per day and total, by status, accept rate and time to accept, by relation type (coach, parent, friend, other); a creator table (masked email, created, accepted, pending, revoked) |
| `/v1/admin/segments` | splits by platform and app version |
| `/v1/admin/errors` | error groups (fingerprint, message, endpoint, count, users hit, first seen, last seen, trend) |
| `/v1/admin/errors/<fingerprint>` | recent samples with request ids (to find the log line) |
| `/v1/admin/health` | feature health board, endpoint latency (p50, p95), error rate, probe history, uptime, backup age |
| `/v1/admin/users?q=&page=` | masked list (`a***@gmail.com`, joined date, level, plan, last seen) with an explicit audited "open" |
| `/v1/admin/export?metric=` | CSV of a series |

Latency percentiles come from the histogram buckets (an estimate, which is the right trade at this scale). Heavy endpoints are cached in Redis for 60 seconds.

## 11. Security and privacy

**Who can open it.** Three locks: (1) Cloudflare Access on `admin.irontix.com`, (2) the user must be signed in with Google and their verified email must be in `ADMIN_EMAILS` **and** have `is_staff` set, (3) every `/v1/admin/*` call re-checks both on the server, no matter what the page does. Everything is `GET` only. Unknown email gets `403` with no hint that the route exists.

**Audit.** Each admin request writes `admin_audit` (who, what, parameters, IP). Opening a person's unmasked details is a separate, logged action.

**Data minimisation.** Analytics stores user ids and counts. No email, name, message text, weights, body data or free text in events. The portal never shows workout contents. Server-side allow-list for event names and prop keys.

**Retention and deletion.** Raw events and sessions: 90 days. Aggregates: kept (anonymous). Account deletion removes that person's raw analytics rows (section 6). The privacy page gets a plain paragraph: what is counted, why, for how long, and that no third party receives it. This matters under India's DPDP Act (notice, purpose limit, deletion on request).

**Abuse and safety.** Rate limits on ingest, size caps, name allow-list, no `props` that are objects or arrays, parameterised queries only, CSP for the admin page (no inline script), `Cache-Control: no-store` on admin responses, CORS limited to the admin origin.

## 12. The portal screens

A single-page admin app (Vite entry `admin.html`), a left menu and a date-range bar (Today, 7 days, 30 days, 90 days, custom, "compare to previous"). Dates are labelled IST. Auto-refresh every 60 seconds on Overview and Health only.

1. **Overview.** Row of 8 cards: total users, DAU, WAU, MAU, stickiness, signups today, deletions today, average session. Below: DAU line (30 days) with the previous period faint, signups vs deletions bars, engaged vs active line, a health strip (green, amber, red per feature) and the three newest error groups.
2. **Growth.** Signups per day, deletions per day, net growth, total users, deletion rate, a table of date, signups, deletions, active.
2a. **Levels and plans.** A bar chart of how many users chose each level and each plan, a level by plan table, how the mix changes over time, what level new people pick, and how many change level.
3. **Engagement.** DAU / WAU / MAU, stickiness, retention table (colour scale), time-of-day by weekday heat map, active days per user histogram.
4. **Time in app.** Total hours per day, average per active user, average per session, a session-length histogram, sessions per user per day.
5. **Features.** A sortable table: feature, users today, users in range, share of active users, 7-day sparkline. Click opens one feature with its daily table (date, number of users), new vs repeat users, and where people leave.
6. **Funnels.** Onboarding and first-week funnels with step counts and drop-off percent.
7. **Coach interest.** Opens, messages, unique users per day, share of active users: the "do people want the chatbot" number.
8. **Reliability.** Feature health board, error groups, latency p50 and p95 per endpoint, request volume, probe history, uptime, backup age, rollup age. A red banner at the top of every page when something is down.
9. **People (masked).** Search by masked email, joined, level, plan, last seen, sessions. "Reveal" is audited.
10. **Weekly engine.** One badge (green, amber, red) with the reason, the last run, reviews per week, a stacked bar of outcomes (move up, hold, ease back, paused, locked), the overdue-weeks list, engine errors, and the daily self-test history.
11. **Invite links.** Total links created, links per day, pending, accepted and revoked, accept rate, split by coach, parent, friend and other, and a table of who created how many (masked email, created, accepted, pending, revoked) with an audited reveal.

States for every screen: loading skeleton, empty ("no data yet for this range"), error with retry, and a "data as of" timestamp. Phone-friendly layout.

**Charts.** Chart.js 4 for line, bar and doughnut (about 60 KB, loaded only on the admin page), plain CSS grid for heat maps and retention, inline SVG for sparklines, plain HTML tables with sorting. Colour: one accent, red/amber/green only for health, colour-blind-safe sequential scale for heat maps. Numbers use thousands separators and short forms (1.2k) with exact values on hover.

## Server load screen (added)

A "Server load" screen tells the owner when to make the server bigger. A job (`scripts/collect_server_metrics.py`, every minute) records CPU, memory, swap, disk, load, database connections, requests per minute and the slowest 5% of requests (from counters the app keeps in Redis). The screen shows live gauges, charts for the last 1, 6 or 24 hours, what uses the memory, and a verdict: healthy, busy, or upgrade recommended. Upgrade is recommended when the server is under strain for more than a quarter of the day, or in danger for 10 minutes or more. Each check has a warning and danger level and a plain action (more memory, more CPU cores, a bigger disk). Samples are kept 14 days.

## 13. Alternatives considered

| Option | Verdict |
|---|---|
| **Custom portal (this plan)** | Chosen: matches your list exactly, free, no third party sees user behaviour, and the collection layer is needed anyway. |
| **Metabase (open source) on the same VM** | A good stop-gap: connect it to a read-only Postgres role and you get charts over the existing tables in a day. It cannot create the missing data (sessions, events, errors), so it would be a viewer on top of the same collection work. Optional during Phase 1. |
| **PostHog, Plausible, Mixpanel** | They collect and chart events well, but sending user behaviour to a third party, free-tier limits, and no link to your server-side facts make them a worse fit. |
| **Sentry** | Better than a hand-made error table for stack traces. Worth adding later for developer debugging (the free tier is enough), with the portal still showing the counts. |

## 14. Capacity and cost

Assume 1,000 daily users, 40 events and 1 session each. That is 40,000 events a day, about 14.6 million a year, roughly 3 to 4 GB with indexes if kept forever; with 90-day retention the table stays near 1 GB. Heartbeats are one updated row per session. Request metrics are about 100 endpoints times 1,440 minutes, at most 150,000 small rows a day, pruned after 30 days. At 10,000 daily users the same design still works with 30-day raw retention and monthly table partitions. Every component is free: Postgres and Redis on the existing VM, Chart.js, Cloudflare Access (up to 50 users). The extra load on the VM is a few ingest calls per user per minute and two small cron jobs.

## 15. Testing

- **Metric tests:** seeded fixtures with users around midnight IST, deleted users, back-dated sets; assert DAU, engaged, signups, deletions, retention, feature users and time in app against hand-computed values.
- **Rollup tests:** run twice, same result (idempotent); run after a late event, only the last 3 days change; finished days never change.
- **Ingest tests:** unknown names dropped, oversized or nested props rejected, duplicate `event_id` ignored, rate limit enforced, server time used, a failing insert never breaks the user's request.
- **Authorization matrix:** no token 401, normal user 403, staff but not on the list 403, on the list but not staff 403, both 200, and a test that no admin route accepts a write method.
- **Privacy tests:** no admin response contains an unmasked email or any raw props; account deletion removes the person's events and sessions but keeps the daily totals.
- **Front-end tests (jsdom flows):** the tracker batches, survives offline and reload, never throws, and stops retrying; the heartbeat stops when the page is hidden; an error in the tracker does not break a screen.
- **Load test:** ingest at 50 requests a second for 5 minutes while the app is in use; check p95 and database load.
- **Migration test:** upgrade and downgrade, and the backfill matches a manual count.
- **CI:** all of it runs in the GitHub Actions job already added.

## 16. Build order, effort and exit checks

Estimates are focused working days for one developer.

| Phase | Work | Days | Exit check |
|---|---|---|---|
| 0 | Confirm the decisions in section 18 | 0.5 | answers recorded |
| 1 | **Walking skeleton:** admin auth (allow-list, audit), `/overview` and `/timeseries` from existing tables only (signups, deletions, engaged users, server features), a simple admin page with cards and two charts, backfilled history | 2 | you see real numbers for the whole life of the app |
| 2 | Migration `0008`, ingest endpoint, session endpoints, retention prune job, purge-on-delete | 2 | events and sessions stored, tests green |
| 3 | Client tracker, session heartbeat, about 35 instrumented events, privacy page paragraph | 2 | events appear for a real session on a real phone |
| 4 | Error fingerprinting, client error reporter, request metrics, probes, ops status | 2 | a forced error shows as one grouped item with a count |
| 5 | Rollup job, all metrics, all admin endpoints, caching, weekly-engine monitor and self-test, invite and level metrics | 3 | every number in section 4 returns correctly on fixtures, and a deliberately broken review shows the badge red |
| 6 | Full admin UI (all eleven screens), CSV export, compare, states | 3.5 | each screen works on desktop and phone |
| 7 | Cloudflare Access, audit review, load test, docs, runbook | 1.5 | load test passes, a non-admin is locked out |

Total about 16.5 working days (three to four weeks). Phases 1 and 2 are the highest value; everything after them can be cut or reordered without losing the core.

## 17. Risks and how they are handled

| Risk | Handling |
|---|---|
| Analytics slows or breaks the app | Fire-and-forget on the client, no database write in the request path for metrics, ingest is a single insert, all errors swallowed |
| Ad blockers hide client events | Core numbers (signups, engaged users, features) come from the server tables; the client only adds extras |
| Numbers disagree between screens | One definition list (section 3), one `daily_metrics` table, tests against fixtures |
| Admin portal becomes a way to leak user data | Three locks, aggregates first, masked emails, audit log, no personal data in events |
| Table growth | Retention jobs, rollups, indexes on `(day_ist, name)`, partition later |
| Timezone bugs | One IST rule, generated `day_ist` column, midnight fixtures |
| A bug in the portal costs real time | It is read-only and separate from the player and plans; a failure shows an error card, nothing else |
| The VM is lost | Rollups and events are in the database that is already backed up |

## 18. Decisions I need from you

1. **Coach chat:** store only the message length (default), or also the text, with a clear opt-in line in the privacy page?
2. **Retention:** raw events 90 days (default) or shorter?
3. **Admin emails:** which Google account(s) may open it (your own Google account).
4. **Where it lives:** `admin.irontix.com` behind Cloudflare Access (default), or a path on the main site?
5. **Metabase stop-gap in Phase 1:** yes or no (default no; the custom skeleton replaces it).
6. **Consent wording:** a one-line notice in the privacy page (default), or also a first-launch banner?
7. **Invite creators:** show the creator's email masked with an audited "reveal" (default), or full email in that one table because only you can open the portal?
