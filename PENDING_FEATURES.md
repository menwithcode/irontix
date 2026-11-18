# Pending features

Work that is planned but not built yet. Move an item out of this file when it ships.

## Admin portal (super admin)

A read-only dashboard, visible only to allow-listed admin emails (an `ADMIN_EMAILS` setting, signed in with Google), showing everything about how the app is used. It needs a small usage-events table (event name, user id, time, session id) and an error log, because none of this is stored today.

- **Accounts:** total sign-ups, sign-ups per day, accounts deleted, accounts deleted per day.
- **Daily active users:** a table of date and number of people who used the app that day, plus weekly and monthly active users.
- **Feature usage:** for every feature (workout player, logging a set, edit sets, swap exercise, library search, custom exercise, water, recovery day, recovery week, break mode, weekly upgrade view, history, records, analysis, managed plans, invite links, settings) a table of date and number of people who used it.
- **Coach chat interest:** how many people opened the "coming soon" coach chat, how many typed a message, and the unique people behind that.
- **Health:** which feature or endpoint is failing, error counts per endpoint, app crashes (front-end errors reported by the web app), slow requests, server and database status, last backup time.
- **Time in app:** total time people spent in the app, average time per day and per session, from a session start and end signal sent by the web app.
- **Safety:** read-only, no passwords, no raw health or workout details per person unless an admin opens one user on purpose. Show counts and trends first.

## Exercise data clean-up

- Run the Gemini check on every exercise (name, steps, GIF, muscle, equipment) and merge the corrections.
- Move about 60 stretches, poses and circles out of the strength list.
- Remove leftover tags like "(male)" and "(female)" from names and make casing consistent. (The "(ID nnnn)" tags are gone: the 13 pairs of same-name exercises are now "(version 1)" and "(version 2)".)
- Fix the 115 exercises marked "other" where the equipment is clear from the GIF.
- Confirm the exercise-media licence and add attribution before a public launch.

## Plans and training

- **6-day plan variety:** today the 6-day plan repeats the same exercises on both Push, both Pull and both Legs days. Add an A/B variation.
- **4 and 5 day plans:** only 3 and 6 day plans exist (from `data/gym/plan_templates_ppl.csv`).
- **Custom plan import:** download a CSV template, fill it by hand or with an AI, and import it as the lifter's plan. Template and format are in `data/gym/custom_plan_template.csv` and `data/gym/CUSTOM_PLAN_README.md`.
- **Personal bests screen:** best set per exercise, with its own screen.
- **Goal-based training:** bring back a goal question (build muscle, get stronger, lose fat, general fitness) and use it for rest times, core work for fat loss, strength emphasis, goal-aware messages and coach context. It needs a new migration that adds `goal` to `GymProfile`.
- **Rebuild plan on level change:** today the lifter chooses between rebuilding and keeping their plan. A "suggest harder exercises" flow could replace it.
- **Elite ceilings:** Elite is the top level, so it has no weight ceilings by design.
- **Per-set weekly update (design agreed in principle, not built):** each of the 3 sets is recalculated separately from what the person did (averaged over the week's sessions, not the best session), reps stay in 8 to 13, weight moves by the exercise's own step, level weight ceilings apply and Elite has none. Before coding it: validate the strength formula against real cases (for example 4 reps at 40 kg), decide the weekly gain from the dataset's weight step (a `weight_step_kg` column does not exist yet), and settle the bodyweight and assisted-exercise rule.
- **Bodyweight and assisted exercises need their own progression maths (not built):** they depend mostly on reps (a Pro may do 30 to 40 push-ups, 10 to 12 pull-ups) and the weight is either 0 kg added (522 exercises) or help from a counterweight where less is harder (28 assisted machines), so the kilogram-based strength maths in the per-set design does not apply. Until then they keep using the current weekly check.
- **Separate PR option:** a place to record a personal record directly, so one-off heavy attempts are not logged as normal working sets.
- **Drop sets and supersets:** reduce the weight inside one set and keep going (drop set), or two exercises back to back (superset). Not supported yet, so a drop set cannot be logged as one set.

## Coach

- Replace the "coming soon" coach chat with the real coach (add, undo, analyse and suggest sets), or relabel the box until it exists.
- Voice logging behind a developer feature flag, off by default.
- GPS follow-ups: maps with street tiles, a GPX download, heart rate and a native app for guaranteed background tracking (the web version is best effort).

## Settings and wording

- A time-zone setting (the day currently rolls over at midnight India time for everyone).
- After a long break, explain how much the weights were eased, and do not show a red "Decline" for a paused or broken period.

## Before public launch

- Fill in the placeholders in `frontend/public/privacy.html` and `terms.html` (date, contact email, hosting provider, backup retention, minimum age, media attribution) and have them read once by someone who can give legal advice.
- Test the real Google sign-in and the live site on real phones, especially iPhone Safari.
- Restore a backup into an empty database once, and run the uptime and error alerts for real.
- Move off a free-only Oracle account (or keep a recent off-server backup) so an idle-VM reclaim cannot lose the app.
- Shorter session lifetime (sessions currently last 10 years).
