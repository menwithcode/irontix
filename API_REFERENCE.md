# Gym App API

JSON over HTTP. Every request needs an `X-Device-Id` header. Signed-in routes need `Authorization: Bearer <access_token>`.
Errors look like `{"error": {"message": "..."}}` (`401` not signed in, `404` not found, `409` conflict, `422` invalid input).

## Sign-in (Google only)

| Route | Notes |
|---|---|
| `POST /v1/auth/google {credential}` | One call for sign-up and sign-in. `201` new account, `200` existing. Returns tokens, `user_id`, `email`, `is_new_user`. An existing account with the same verified email is linked. `404` if the server has no `GOOGLE_CLIENT_ID`. |
| `POST /v1/auth/refresh {refresh_token}` | New token pair. |
| `POST /v1/auth/logout {refresh_token?}` | Ends the session. |
| `DELETE /v1/account {confirm: "DELETE"}` | Deletes the account and all gym data. Managed accounts get `403`. |
| `GET /v1/app/config` | Public. `google_client_id` and version info. |
| `GET /healthz` | `ok` once the database is reachable and the exercises are loaded. |

## Gym engine, `/v1/gym/*`

Data lives in `data/gym/` (1,275 exercises, 134 curated staples, 44 recovery movements). Load or refresh it with `python -m app.gym.loader`.
Levels are cumulative: `easy < medium < hard < pro`. GIFs are served at `/static/exercisedb_gifs/{exercise_id}.gif` with a 30-day cache header. The web app reads them from `VITE_ASSET_URL` when that is set (a CDN), otherwise from the API host. Elite (`pro`) exercises have no weight ceiling: it is the top level.

| Route | What it does |
|---|---|
| `GET /v1/gym/meta` | Public. Levels, plan codes, muscle groups, schedules, rep range. |
| `POST /v1/gym/onboarding {age, level, plan_code}` | Saves the profile and builds the default plan. |
| `GET/PUT /v1/gym/profile` | Level, plan code, age, `onboarded`, `is_managed`. `PUT {level?, plan_code?, age?}`. |
| `POST /v1/gym/plan/generate {level?, plan_code?}` | Rebuilds the plan from curated staples only. Each entry starts at `start_weight_kg`, 3 sets, 7 reps. |
| `GET /v1/gym/plan` | `{level, plan_code, schedule, days: {push, pull, legs}}` with the full exercise for each entry. |
| `GET /v1/gym/today` | Today's status (`lift`, `done`, `rest`, `recovery_done`), the category, the exercises with today's logged sets, and whether a recovery day is available. The muscle day slides: the next category is whatever follows the last one trained. |
| `GET /v1/gym/exercises?q&category&muscle_group&level&equipment&curated&limit&offset` | Search the full library; curated staples sort first. |
| `GET /v1/gym/exercises/{exercise_id}` | One exercise. |
| `GET /v1/gym/plan/{entry_id}/alternatives` | Swap candidates: same muscle group, not already in the plan. |
| `POST /v1/gym/plan/{entry_id}/swap {exercise_id}` | Swap in any library exercise of the same muscle group (`422` otherwise, `409` if already in the plan). |
| `POST /v1/gym/plan/{entry_id}/log {sets: [{reps, weight_kg}], confirmed?}` | Records sets (extra sets allowed, max 20). **Weight check:** each set is compared with your usual weight on that exercise (the middle value of your last 9 sets, confirmed light and heavy sets included, or the plan weight when there is no history). A set much lighter (25% or more below) or much heavier (50% and at least 5 kg above) is not saved; the reply is `{status: "confirm_weights", average_kg, outliers: [{set, weight_kg, kind}]}` and the client asks "Are you sure?". Resend with `confirmed: true` to save. A confirmed heavy set is a possible personal record (`new_record`); a confirmed light set is a light day. Neither counts for the weekly plan, the instant rule or the progress analysis. On the 6-day plan a confirmed light day uses up that week's recovery day (`recovery_day: "used"`) and a second light day in the same week returns `recovery_week_offer: true`. The 3-day plan has no recovery day: a confirmed light day is saved as a light day and offers a recovery week. A second session in a row at the new level is treated as your new normal and not flagged again. Assisted exercises are never flagged. Otherwise `status` is `saved`, with the progression message and, when a weekly check applies, `session` details. |
| `PUT /v1/gym/plan/{entry_id}/log {sets, confirmed?}` | Edit what was logged **today** for that exercise: today's sets are replaced and progression is recomputed from the state before today's first log. Works like `POST` if nothing was logged yet. |
| `POST /v1/gym/plan/{entry_id}/continue` | Keeps the exercise after a ceiling milestone. |
| `GET /v1/gym/recovery?category=push\|pull\|legs` · `POST /v1/gym/recovery {exercise_ids?, cover?}` | Recovery movements, filtered to the muscles of a push, pull or legs day (plus full-body moves). Logging a recovery day (max one per week, not after lifting that day) keeps the streak alive and is not progression input. `cover: "yesterday"` uses the week's recovery day for a missed training day yesterday (`GET /today` shows `recovery_cover` when that is possible). |
| `GET /v1/gym/dashboard` | One call for the dashboard: `streak` (current and best), `days_using_app`, a 140-day `heatmap` (sets and recovery per day), `personal_records` and `water`. |
| `GET /v1/gym/records` | Every exercise's personal best (heaviest set by estimated strength), newest first. |
| `GET /v1/gym/analysis` | Progress analysis. `overall`, `consistency` (workouts, last 28 days vs the 28 before) and `volume` each give a `status` of `growth`, `normal`, `decline` or `new`, plus `exercises`: every active plan exercise with its own status, `change_pct` (recent sessions vs earlier ones, +/-3% counts as growth or decline; 5% for the 28-day comparisons), last set and session count. Also `most_improved` and `needs_attention`. |
| `GET/PUT /v1/gym/water` | Today's glasses (target 8) and the last 7 days. `PUT {glasses}` sets today's count (0 to 30). |
| `GET /v1/gym/streak` | 6-day plan: daily streak (planned rest and recovery days count). 3-day plan: weekly streak. `{type, unit, current, best}`. |
| `GET /v1/gym/history?days=30` | Logged workouts and recovery days, newest first. |

**How the plan adapts (weekly).**
- **Logging** saves your sets and counts the session. It does not change your targets, except the instant rule below.
- **Weekly check.** Once per training week (Monday to Sunday), the first time the plan is read in a new week, every active exercise is compared with what you did. Each set scores reps and weight lifted against the target and weight. A session is the average of its sets (a missing set is 0), and a week is judged on the sessions you did.
  - **Move up:** the sessions you did scored 90% or more **and** you did every session the plan expects (1 per week on the 3-day plan, 2 on the 6-day plan). Reps +1 up to 13; at 13 the weight goes up (5 kg, never more than 20%, always a real 2.5 kg step) and reps reset to 7.
  - **Hold:** 60% to 90%, or a good week with a missed session.
  - **Ease back:** under 60%. Reps -2 (down to 7), then the weight comes down one step.
  - **Nothing logged:** held with no penalty; weeks 2, 4 and 8 in a row ease the weight back 10% each.
  - **Skipped:** exercises kept fixed, weeks mostly paused, and the week an exercise was added or swapped.
- **Instant rule.** If you finish your sets at a lower weight than planned, the plan follows what you lifted straight away.
- **Hard ceiling.** `levelup_weight_kg` is a milestone: reaching it (lifting at it, or by a weekly move up) pauses upgrades until the lifter swaps, raises their level, or continues. Assisted movements log the assistance load: less assistance is harder, and 0 kg is their milestone.
- **Break mode.** `POST /v1/gym/pause {reason}` pauses the weekly check. Injury and illness also keep the streak safe; a holiday, a busy spell or "other" do not. Logging or `POST /v1/gym/resume` ends it, and after 2, 4 or 8+ weeks away the weights ease back 10%, 20% or 30%.

| Route | What it does |
|---|---|
| `GET /v1/gym/weekly` | The last 8 weeks of weekly upgrade decisions: per week a summary and, per exercise, the decision (`progress`, `hold`, `ease_back`, `empty_hold`, `empty_ease`, `paused`, `locked`), adherence, sessions done and expected, old and new target and weight, and the reason. |
| `POST /v1/gym/pause {reason}` · `POST /v1/gym/resume` | Break mode: weekly progress pauses and nothing counts against you. Reasons `injured` and `sick` keep the streak safe; `travelling` (holiday or trip), `busy` and `other` pause progress but the streak resets if training days are missed. |
| `POST /v1/gym/recovery-week` · `DELETE /v1/gym/recovery-week` | Start or end an easy recovery week (the current week only). While it is on nothing is judged, the plan does not change, light weights ask no questions, and the streak is safe. `GET /v1/gym/today` returns `recovery_week: {active, suggested}`; one is suggested after about 4 weeks of training, and only if the user wants it. |
| `PUT /v1/gym/plan/{entry_id}/lock {locked}` | Keep an exercise fixed so the weekly check never changes it. |
| `GET /v1/gym/plan/{entry_id}/milestone` | The level-up choice waiting on an exercise. |
| `POST /v1/gym/plan/{entry_id}/ack` | Clears the note shown after an automatic adjustment. |

Plan entries also carry `week` (`sessions_done`, `expected`), `locked` and `adjust_note`. `GET /v1/gym/today` adds `pause` and `weekly` (a summary of the latest weekly upgrade).

---

## Managed people, `/v1/relationships/*`

| Route | Notes |
|---|---|
| `POST /v1/relationships {relation_type, name}` | `coach`, `parent`, `friend` or `other`. Returns an invite token. |
| `PUT /v1/relationships/{id}/pending-profile {age, level, plan_code}` | Sets their starting profile before they open the link. |
| `GET /v1/relationships` · `DELETE /v1/relationships` | List; clear revoked ones. |
| `POST /v1/relationships/open {invite_token}` | The invited person opens the link and gets their own account and plan. |
| `GET /v1/relationships/{id}/activity` | Their profile, streak, today, and last 30 days. |
| `DELETE /v1/relationships/{id}?delete&sign_out` | Revoke (or delete) access. |

## Coach chat

`POST /v1/chat {message}` returns a placeholder reply for now.

## Admin, `/v1/admin/*`

Read-only. Every route needs a bearer token whose account is active, has a verified email, and whose email is listed in `ADMIN_EMAILS` (comma separated, set on the server). Anyone else gets `403 {"error": {"message": "Not available."}}`. Every call is written to `admin_audit`. All dates are IST days. Emails are always masked (`a***@gmail.com`) except through the audited reveal route. Any method other than `GET` returns `405`. People who joined from an invite link are real users: they are counted in every total, in sign-ups, active users, levels and growth, and each screen also shows them separately (an "invited by link" account has an internal address ending in `@managed.invalid`).

| Route | Returns |
|---|---|
| `GET /v1/admin/me` | `{admin: true}`. The admin page uses it to check access. |
| `GET /v1/admin/overview?days=30` | Cards (total users, invited by link, DAU, WAU, MAU, stickiness, sign-ups today, deletions today, average session, average strength growth) with a change and a 14-day sparkline, the DAU, sign-ups and deletions series, the newest errors and system health. "Active" means the person logged a set that day. |
| `GET /v1/admin/timeseries?days=30` | Total users, sign-ups, deletions, engaged users and people invited by link per day, totals, deletion rate, and a day-by-day table. |
| `GET /v1/admin/progress` | One average strength growth across all people: mean, median, per-week rate, the share who improved, stayed about the same or declined, a histogram, and splits by level, by time training and by how people joined (signed up themselves or invited by link). A lift counts once it is logged in two weeks at least 14 days apart; bodyweight, assisted and flagged sets are left out; each lift is limited to -50% to +200%. |
| `GET /v1/admin/levels` | Users per level and per plan, a level-by-plan table, the level mix of the last 30 days of sign-ups, and a split of each level into people who signed up themselves and people invited by link. |
| `GET /v1/admin/weekly-engine` | Health status, last run, reviews per week by outcome, and this week's count. Overdue weeks and the self-test are `null` until they are built. |
| `GET /v1/admin/invites` | Invite links by status, type and day, the accept rate, a creator table (masked, with how many of each creator's invitees trained), and an `invitees` block: invited accounts, how many trained at least once, how many were active in the last 7 days. Counts come from existing invite rows, so links made by a person who later deleted their account are not included. |
| `GET /v1/admin/users?q=&level=&plan=&source=&page=` | Masked people list (`source` is `self` or `invited`; invited people show as "Invited by link") with joined date, level, plan, last trained day and days trained. |
| `GET /v1/admin/users/{id}/reveal` | The full email of one person. Always written to the audit log. |
| `GET /v1/admin/errors?days=14` | Errors grouped by type, message and endpoint with counts, people hit, first and last seen. |
| `GET /v1/admin/server?hours=6` | Server load: live CPU, memory, swap, disk, load and database connections, what is using the memory, the last 1, 6 or 24 hours of one-minute samples (CPU, memory, requests per minute, slowest 5% of requests), the highest values in 24 hours, each check with its warning and danger level, and a verdict (`healthy`, `busy` or `upgrade`) with plain advice. If nothing is recording history, the call stores one sample itself. |
| `GET /v1/admin/health` | Database, exercises loaded, errors in the last hour, and an overall status. |

