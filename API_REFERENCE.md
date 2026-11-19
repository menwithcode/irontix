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
| `GET /v1/app/config` | Public. `google_client_id`, version info and `gps_enabled` (the web app hides every GPS button when it is false). |
| `GET /healthz` | `ok` once the database is reachable and the exercises are loaded. |

## Gym engine, `/v1/gym/*`

Data lives in `data/gym/` (1,275 exercises, 134 curated staples, 44 recovery movements). Load or refresh it with `python -m app.gym.loader`.
Levels are cumulative: `easy < medium < hard < pro`. GIFs are served at `/static/exercisedb_gifs/{exercise_id}.gif` with a 30-day cache header. The web app reads them from `VITE_ASSET_URL` when that is set (a CDN), otherwise from the API host. Elite (`pro`) exercises have no weight ceiling: it is the top level.

| Route | What it does |
|---|---|
| `GET /v1/gym/meta` | Public. Levels, plan codes, muscle groups, schedules, rep range. |
| `POST /v1/gym/onboarding {age, level, plan_code}` | Saves the profile and builds the default plan. |
| `GET/PUT /v1/gym/profile` | Level, plan code, age, `onboarded`, `tour_seen`, `is_managed`. `PUT {level?, plan_code?, age?}`. |
| `POST /v1/gym/tour-seen` | The feature tour was shown to this person: remembered on the server (`tour_seen: true`), so it never shows again on another phone or browser. Safe to repeat; no body. |
| `POST /v1/gym/plan/generate {level?, plan_code?}` | Rebuilds the plan from curated staples only. Each entry starts at `start_weight_kg`, 3 sets, 7 reps. |
| `GET /v1/gym/plan` | `{level, plan_code, schedule, days: {push, pull, legs}}` with the full exercise for each entry. |
| `GET /v1/gym/today` | Today's status (`lift`, `done`, `rest`, `recovery_done`), the category, the exercises with today's logged sets, and whether a recovery day is available. The muscle day slides: the next category is whatever follows the last one trained. |
| `GET /v1/gym/exercises?q&category&muscle_group&level&equipment&curated&not_in_plan&levels&limit&offset` | Search the full library; curated staples sort first. `level` matches one level exactly. `levels=easy,medium` merges several chosen levels (exactly those, not a range). `levels` also works on `/plan/{entry_id}/alternatives` and on `/exercises/suggested`, where suggestions still never go above the lifter's own level. |
| `GET /v1/gym/exercises/{exercise_id}` | One exercise. |
| `GET /v1/gym/plan/{entry_id}/alternatives` | Swap candidates: same muscle group, not already in the plan. |
| `GET /v1/gym/plan/{entry_id}/swap-suggestions` | The best replacements for one plan exercise: up to 5 exercises for the same muscle group at the same level, not already in the plan, closest first (same focus area, staple, same movement, same equipment), each with a `reason`. When none are left, `keep_current` is `true`, `suggested` is empty and `current` is the exercise itself with a reason. |
| `POST /v1/gym/plan/{entry_id}/swap {exercise_id}` | Swap in any library exercise of the same muscle group (`422` otherwise, `409` if already in the plan). |
| `POST /v1/gym/plan {exercise_id}` | Adds any library exercise to the end of its own day (push, pull or legs) with 3 sets of 7 reps at its start weight. `201` with the plan entry; `404` unknown exercise, `409` already in the plan, `422` when that day already has 12 exercises. The new entry is not judged by this week's weekly check. |
| `DELETE /v1/gym/plan/{entry_id}` | Removes an exercise from the plan. Logged sets and weekly reviews are kept. `422` if it is the last exercise of that day. |
| `GET /v1/gym/exercises/suggested?category&muscle_group&level&equipment` | Up to 5 "best for you" exercises to add: never above the lifter's level, never ones already in the plan, ranked by staple, own level, compound lift and muscles that have few exercises in the plan. Each has a `reason`. A `level` above the lifter's own returns an empty list. |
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
- **Weekly check.** Once per **7-day window that starts on the day you signed up** (a Wednesday sign-up closes Tuesday night), the first time the plan is read after the window closed, every active exercise is compared with what you did. Each set scores reps and weight lifted against the target and weight. A session is the average of its sets (a missing set is 0), and a week is judged on the sessions you did.
  - **Move up:** the sessions you did scored 90% or more **and** you did every session the plan expects (1 per week on the 3-day plan, 2 on the 6-day plan). Reps +1 up to 13; at 13 the weight goes up (5 kg, never more than 20%, always a real 2.5 kg step) and reps reset to 7.
  - **Hold:** 60% to 90%, or a good week with a missed session.
  - **Ease back:** under 60%. Reps -2 (down to 7), then the weight comes down one step.
  - **Nothing logged:** held with no penalty; weeks 2, 4 and 8 in a row ease the weight back 10% each.
  - **Skipped:** exercises kept fixed and windows mostly paused. An exercise added or swapped mid-window is judged when that window closes, from the sets logged since it was added.
- **Instant rule.** If you finish your sets at a lower weight than planned, the plan follows what you lifted straight away.
- **Hard ceiling.** `levelup_weight_kg` is a milestone: reaching it (lifting at it, or by a weekly move up) pauses upgrades until the lifter swaps, raises their level, or continues. Assisted movements log the assistance load: less assistance is harder, and 0 kg is their milestone.
- **Break mode.** `POST /v1/gym/pause {reason}` pauses the weekly check. Injury and illness also keep the streak safe; a holiday, a busy spell or "other" do not. Logging or `POST /v1/gym/resume` ends it, and after 2, 4 or 8+ weeks away the weights ease back 10%, 20% or 30%.

| Route | What it does |
|---|---|
| `GET /v1/gym/weekly` | The last 8 weeks of weekly upgrade decisions: per week a summary and, per exercise, the decision (`progress`, `hold`, `ease_back`, `empty_hold`, `empty_ease`, `paused`, `locked`), adherence, sessions done and expected, old and new target and weight, and the reason. |
| `POST /v1/gym/pause {reason}` · `POST /v1/gym/resume` · `GET /v1/gym/break-status` | Break mode: weekly progress pauses and nothing counts against you, and every break day is excused in the weekly check (per day, not only whole weeks). `injured` and `sick` keep the streak safe with no limit. `travelling`, `busy` and `other` protect the streak for **up to 7 break days per rolling 30 days**, only for someone who trained 2 full weeks in the last 4 (checked when the break starts); later days still pause the plan but the streak is not protected. A workout ends the break, and only the days used count. The pause response has `protection {streak_safe, protected_days, note}`. `break-status` returns `eligible`, `protected_days_left`, `cap`, `used`, `small_use_days`, `reason` and `next_available_on`. A break and rest-day credits share one monthly allowance: credit days above 1 (3-day plan) or 2 (6-day plan) in 30 days limit protected break days to that small amount, and protected break days above it limit credits the same way. `today.pause` has per-day `freezes_streak` and `protected_days_left`. |
| `POST /v1/gym/recovery-week` · `DELETE /v1/gym/recovery-week` | Start or end an easy recovery week (the current week only). While it is on nothing is judged, the plan does not change, light weights ask no questions, and the streak is safe. `GET /v1/gym/today` returns `recovery_week: {active, suggested}`; one is suggested after about 4 weeks of training, and only if the user wants it. |
| `PUT /v1/gym/plan/{entry_id}/lock {locked}` | Keep an exercise fixed so the weekly check never changes it. |
| `GET /v1/gym/plan/{entry_id}/milestone` | The level-up choice waiting on an exercise. |
| `POST /v1/gym/plan/{entry_id}/ack` | Clears the note shown after an automatic adjustment. |

Plan entries also carry `week` (`sessions_done`, `expected`), `locked` and `adjust_note`. `GET /v1/gym/today` adds `pause` and `weekly` (a summary of the latest weekly upgrade).

---

## Input rules that apply to every route

- **Ids in the address** (plan entries, activities, level-up choices) are accepted from 1 to 2,147,483,647. Anything else is a plain `404 not_found`, for every method.
- **A NUL character** in the address, the query or any JSON text (keys and nested values included) is refused with `422 validation_failed` ("Text can't contain a null character."), before the route runs. It is refused, not cleaned.
- **Saving a workout twice:** `POST /v1/gym/plan/{id}/log` for an exercise that already has sets saved today is an edit: it replaces today's sets (the same as `PUT`). The same sets sent twice leave the same sets once. Saves for one person go one at a time.
- **Water, recovery week, recovery day** are safe to send twice at once: water keeps the last total; the others answer `409` / `422` ("already...") for the second.
- **GPS times** that cannot be converted (an extreme year with an offset) are `422`.
- **Rate limits** key on the address the proxies we run saw (`TRUSTED_PROXY_COUNT`, production default 1; 0 ignores `X-Forwarded-For`). Sign-in, refresh and invite-open also share one cap for everybody (`RL_PREAUTH_GLOBAL_PER_MINUTE`).

## Added on 17 Nov 2026

- `POST /v1/auth/logout-all` (login required): ends every refresh token of the person and refuses every access token issued up to now. `POST /v1/auth/logout` without a `refresh_token` now ends that device's refresh tokens (by `X-Device-Id`); other devices are untouched.
- `POST /v1/gym/plan/generate`, `/v1/gym/recovery`, `/v1/gym/pause`: a missing body is fine; a body that is present but unreadable or not an object is `422` with code `bad_request_body`.
- `PUT /v1/gym/plan/{id}/log` accepts an optional `base` (the sets the screen believes are saved, a list of `{reps, weight_kg}`). If the stored sets differ and the edit is not already what is stored: `409` code `workout_changed`. Without `base` the edit works as before.
- `POST /v1/gym/plan/{id}/swap` on a fixed (locked) exercise: `409` code `exercise_locked` unless the body has `confirm_unlock: true`; the swap then removes the lock.
- `POST /v1/gym/water/add {delta}` (a whole number from -30 to 30, not 0): adds or takes away glasses for today on the server (never below 0 or above 30) and answers with the water summary plus `before`, the glasses there were before this tap. `PUT /v1/gym/water` still sets an exact total.
- `GET /v1/admin/users/{id}/reveal`: an id that is not a UUID is a plain `404`.
- Rest-day credit rules: a lifting credit needs at least 3 sets of at least 5 reps (and a weight above 0 on a weighted exercise); a run or cycle credit needs 15 minutes and at least 1 km. A save that does not qualify is still saved; `rest_credit` then has `{earned: false, note}`.

## Per-set targets and levels (switch `GYM_PER_SET_ENGINE=true`)

With the switch off nothing below exists and the old weekly check runs. With it on, barbell, dumbbell and stack-machine exercises (not bodyweight or assisted ones) get **3 targets per exercise** and a **level per exercise**. Design and maths: `WEEKLY_UPDATE_DESIGN.md`.

| Route | What it does |
|---|---|
| `GET /v1/gym/plan` | Each engine entry gains `set_targets: [{set_number, target_reps, target_weight_kg}]` (3 items). `target_reps` and `working_weight_kg` still follow set 1, so older screens keep working. |
| `GET /v1/gym/levels` | `exercises` (each with `exercise_id`, `name`, `muscle_group`, `level`, `level_label`, `can_level`), `percentages` (`[{level, label, percent, count, muscles}]`, adding to 100, counted over exercises that can level: weighted ones, not bodyweight or assisted), `muscles` (each muscle at its highest level, with its exercise names) and `main_level` (the largest share, ties go higher). |
| `GET /v1/gym/level-prompts` | Open choices, oldest first: `kind` is `level_up` (the exercise reached its ceiling; has `exercise`, `to_level`, `new_ceiling_kg`, `options` = same-muscle exercises at the new level or higher) or `add_more` (the main level rose and this day has fewer exercises than the usual count; has `day_category`, `usual_count`, `current_count`, `needed` and `options`). Every prompt has `dismissible: false`: the screen cannot close it. `add_more` ones are created here, in `GET /v1/gym/today` and after a choice, once per level; one whose day is already full closes by itself. |
| `POST /v1/gym/level-prompts/{id}/resolve` | `level_up`: `{action: "keep"}` raises the exercise's limits; `{action: "replace", exercise_id}` swaps it for a same-muscle exercise at the new level or higher and remembers the old one. `add_more`: `{action: "add", exercise_ids: [...]}` with exactly `needed` different exercises for that day at the new level or higher (`exercise_id` works when `needed` is 1). There is no skip: `422`. `404` for someone else's choice, `409` if already answered, `422` for a bad action, wrong count or exercise. |
| `POST/PUT /v1/gym/plan/{id}/log`, `POST /v1/gym/plan/{id}/swap`, `DELETE /v1/gym/plan/{id}` | While that exercise has an open level-up choice: `409` with error code `level_choice_required`. Other exercises are not blocked. The choice's own "replace" does the swap. |
| `POST /v1/gym/plan/generate` and a second `POST /v1/gym/onboarding` | `409 level_choice_required` while any level-up choice is open. Otherwise the rebuild also clears every old choice and level (a new plan starts at the start weights). Adding, swapping, removing and rebuilding go one at a time per person, and a choice can only be answered once (a second answer gets `409`). |
| `GET /v1/gym/today` | Gains `level_prompts`: the number of open choices (0 when the switch is off). |
| `GET /v1/gym/exercises/suggested` | With a `muscle_group`, the levels offered stop at that muscle's own level. |

Weekly review rows (`GET /v1/gym/weekly`) keep their shape, and `week_start` is the first day of the person's 7-day window; `reason` lists each set (for example `Set 1: 8x40 -> 13x40`) plus any level notes. A level-up waiting for an answer shows decision `hold`.

## GPS activities, `/v1/activity/*`

Run, walk and cycle recorded with the phone's GPS. Behind the `GPS_ENABLED` setting: while it is off every route answers `404 Not available.`. A saved activity counts as an active day for the streak (6-day plan: daily, 3-day plan: toward the weekly count) and stops the "Cover yesterday" prompt for that day. It never changes plans, weights or the weekly check. Managed-person followers see only totals (kind, distance, time), never routes.

| Route | Notes |
|---|---|
| `POST /v1/activity {client_id, kind, source?, started_at, ended_at, duration_s, moving_s, gap_s, distance_m, route}` | `kind` is `run`, `walk` or `cycle`; times are ISO with a time zone; `route` is a list of `[lat, lon, seconds_from_start]` (at most 1,500 received, thinned to 600 when stored). `201` created, `200` if the same `client_id` was already saved (a safe retry). `source` is `gps` (default) or `manual` (the person typed the distance because GPS measured none: no route allowed, same speed and time checks). `422` when there is no distance (under 50 m; type it by hand instead), when it is under a minute, too fast for the kind (average above walk 4, run 10, cycle 25 m/s), times that do not add up, a bad coordinate, or a start older than 14 days. |
| `GET /v1/activity?days=30` | Activities (no route) with `totals` and `weeks`. |
| `GET /v1/activity/{id}` | One activity with its `route`. `404` for anyone else's. |
| `DELETE /v1/activity/{id}` | Deletes it. |
| `GET /v1/admin/gps?days=30` | Admin only. Counts per day, people, and per kind with the average distance. No routes or places. |

`GET /v1/gym/dashboard` heat map days carry `activity: true/false`, and `GET /v1/gym/history` days include `activities` (summaries only; days with only an activity have `kind: "activity"`).

## Rest-day credits, `/v1/gym/rest-credits*`

Training on a **planned rest day** earns one credit (one per day): lifting (at least 3 logged sets), or a saved run or cycle of at least 15 minutes. A walk never earns; on the 6-day plan a saved walk counts as that week's recovery day. Credits pile up with no cap and no expiry. A credit covers one planned training day: the streak treats it as done (daily and weekly streak), and the weekly check **excuses** it (see below). Credits are only spent when the person asks. At most **7 covered days per block**; after that, **2 full training weeks** (as many active days as the plan asks for in each) unlock the next block. Logging, a saved run or cycle, or any activity on a booked day returns the credit.

| Route | Notes |
|---|---|
| `GET /v1/gym/rest-credits` | `balance`, `usable` (now), `locked`, `block {used, cap, weeks_trained, weeks_needed}`, `missed` (planned training days in the last 7 days with nothing done, nothing covered and no break), `suggestion {cover, left}` (the oldest `usable` missed days are offered, the rest count as missed), `covered` dates, `ahead` (the next training days with `can_use` / `can_release`) and `rules`. |
| `POST /v1/gym/rest-credits/use {days: ["2026-11-16"]}` | Covers planned training days from a week back to a week ahead. Spends the oldest credits and covers the **oldest** requested days first; days beyond `usable` come back as `left_over` and count as missed. `422` for a rest day, a trained day, a break day, a day outside the range or before sign-up; `409` for no credits, a locked block, or an already covered day. Returns `{covered, left_over, status}`. |
| `POST /v1/gym/rest-credits/release {day}` | Gives the credit back for today or a future covered day. `422` for a past day. |

Where credits show up elsewhere: `POST /v1/gym/plan/{id}/log` and `POST /v1/activity` add `rest_credit` (`{earned, balance}` or `{returned: true}`) to their response; `GET /v1/gym/today` has a `rest_credits` summary and a new `status: "rest_credit"` for a covered day; the heat map has `credit`; plan entries' `week.expected` drops for a covered day (0 means excused). **Weekly check:** each covered day removes one expected session from the muscle day that would have come next in the Push, Pull, Legs cycle (a skipped day does not use up a muscle day). When a category's expected sessions reach 0 the decision is `excused` ("Skipped with a rest-day credit, so nothing was judged and nothing changed"). A finished week with unclaimed missed days waits until Wednesday while the person holds usable credits, so they can claim before it is judged.

## Managed people, `/v1/relationships/*`

| Route | Notes |
|---|---|
| `POST /v1/relationships {relation_type, name, age?, level?, plan_code?}` | `coach`, `parent`, `friend` or `other`. Returns an invite token. With `age`, `level` and `plan_code` the person and their starting plan are saved in one request: a wrong value refuses the whole request and nothing is created. |
| `PUT /v1/relationships/{id}/pending-profile {age, level, plan_code}` | Sets their starting profile before they open the link. |
| `GET /v1/relationships` · `DELETE /v1/relationships` | List; clear revoked ones. |
| `POST /v1/relationships/open {invite_token}` | The invited person opens the link and gets their own account and plan. |
| `GET /v1/relationships/{id}/activity` | Their profile, streak, today, and last 30 days. |
| `POST /v1/relationships/{id}/pause` · `POST /v1/relationships/{id}/start` | Pause service / Start service (manager only, 404 for anyone else). A paused person gets `403 service_paused` ("Access paused. Ask your link manager.") on every route except `/v1/auth/*`, and their link says the same; their session and data are kept, so Start service brings the same session back. Pause needs an active person (409 otherwise); repeating either call changes nothing. |
| `DELETE /v1/relationships/{id}?delete&sign_out` | Revoke (shown as "Delete service"): the link is dead for good. A second call removes the row. |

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

