# Weekly update redesign: per-set targets and per-exercise levels

**Status (16 Nov 2026):** phases 1 and 2 are **built and tested** (`app/gym/progression.py`, `per_set.py`, `levels.py`; tests `test_per_set_engine.py`, `test_levels.py`), behind the switch `GYM_PER_SET_ENGINE` (off by default; on in `.env.dev`). With the switch off the old weekly check (`run_weekly_review` in `app/gym/service.py`) is unchanged. Screens for the new fields are the owner's job. Interim choices made while building are listed in section 9.

## 1. Fixed rules

- **3 sets always.** The app always suggests 3 sets. A person may do 2 or 3. Sets beyond the third are saved but ignored for targets.
- **Reps are always 8 to 13** (hard floor and ceiling).
- **Weight moves by the exercise's own step** (2.5 kg or 5 kg), up when reps would pass 13, down when reps would fall under 8.
- **Weight ceilings are per level.** Elite has no weight ceiling.
- **Week 1:** the app suggests 3 sets, each with reps and kg (dataset start values). After that every number comes from what the person did, never from what the app suggested.
- **The week is the person's own 7 days, starting on the day they signed up** (IST). A Wednesday sign-up closes the first window on Tuesday night, and it is judged the first time the person opens the app from Wednesday. Each person is processed alone when they open the app, so the work spreads over the week. An exercise added or swapped mid-window is judged when that window closes, from the sets logged since (none = held, no penalty).

## 2. The weekly maths (each set slot separately)

For set slot 1, 2 and 3:

1. **Data:** the sets the person did in that slot during the week. With several sessions (6-day plan, or an extra session on a 3-day plan), take the **average** of the sessions' strength, not the best, so a PR attempt cannot distort it. The weight used for the conversion is the one used most often that week (ties: the latest).
2. **Strength shown:** `E = y × (1 + x / 30)` for x reps at y kg (Epley). **To be validated** before coding (see section 7).
3. **Weekly gain** comes from the dataset's step: `g = (weight step ÷ weight) ÷ weeks per step`, with **5 weeks per step for every level**. Target strength `E' = E × (1 + g)`. Example: 5 kg step at 40 kg gives g = 2.5% per week.
4. **Reps at the same weight:** `r = 30 × (E' / y − 1)`, rounded to the nearest whole number.
5. **Keep inside 8 to 13:** if the rounded r is above 13, add one weight step and recalculate; if below 8, remove one step and recalculate; repeat until it fits.
6. **Level ceiling:** see section 3.
7. **No data for a slot:** copy the previous slot's new target **(to confirm)**.
8. **No data at all that week:** targets stay as they are. Breaks, rest-day credits and missed weeks never lower a target.

Worked examples (g = 2.5%, 5 kg steps):

| Did | Strength | Target | Next |
|---|---|---|---|
| 12 × 40 | 56.0 | 57.4 | **13 × 40** (rounds to 13, which is allowed; the weight moves only when the rounded number passes 13) |
| 8 × 40 | 50.7 | 51.9 | **9 × 40** |
| 4 × 40 | 45.3 | 46.5 | **10 × 35** |
| 13 × 55 | 78.8 | 80.3 | **10 × 60** (at 55 kg the weekly gain is smaller than at 40 kg: 5 / 55 / 5 = 1.8%) |

Someone who beats the suggestions climbs faster, because every week starts from what they actually did.

## 3. Levels

- **Level belongs to each exercise.** It is the weight band that holds the person's heaviest set (averaged over the week). Any number of reps counts; PRs will have their own option.
- **Bands:** the dataset gives the exercise's own band (`start_weight_kg` to `levelup_weight_kg`). The ceiling of the next level up is the ceiling raised by **40% (Beginner to Little Experienced)** and **35% (Little Experienced to Pro)**. Elite has no ceiling. Lower bands are worked out by dividing. A weight exactly on a boundary belongs to the upper level. Values snap to the exercise's step.
- **Muscle level** is the **highest** level among that muscle's exercises. The Add exercise button shows that level and everything below it.
- **Profile:** shows percentages counted over **exercises** (for example 2 of 7 at Pro = 29%), with the muscles listed inside each percentage. Only exercises that can level count (weighted ones with a weight range); bodyweight and assisted exercises are left out, so levelling every weighted exercise shows 100%. A "main level" (the largest share, ties go higher; the sign-up level when nothing can level) is what the admin portal's "users per level" chart should use. The sign-up level only builds the first plan.

## 4. Level-up

- **Trigger:** the heaviest set, averaged over the week, reaches the exercise's ceiling weight.
- **Popup per exercise, cannot be closed.** The person must choose:
  - **Replace** with a new exercise for the same muscle at the new level (it starts at its dataset start weight), or
  - **Keep** the old one: its **upper and lower limits both move up**.
- Only the exercise that hit its ceiling is affected. It is asked again only at its next ceiling. Several level-ups in one week are answered one after another.
- **The exercise pop-up cannot be closed.** It returns until answered, and the backend refuses to log that exercise meanwhile (`409 level_choice_required`). Other exercises are not blocked.
- **"Add more" is a separate, compulsory pop-up.** When the person's main level rises above the highest level they were asked about, each day with fewer exercises than the usual count for that level (3/3/5 Beginner, 5/5/5 Little Experienced, 6/6/6 Pro, 7/7/7 Elite for Push/Pull/Legs) must add exactly the missing number. There is no skip. The gap is the usual count minus the day's current count, so adding with the Add button first closes it. If fewer suitable exercises exist than the gap, only that many are needed. It is asked once per level (a level that drops and returns is not asked again) and removing exercises later never brings it back.
- **The Add exercise button is always free** (up to 12 per day); manually added exercises count toward the usual number.

## 5. Level-down

- After a level-up, if **none of the sets reach the new level's lower limit** for **2 weeks in a row** (a rolling 14 days; the count restarts whenever the limit is reached; warning after about a week), the exercise drops to the band that holds the heaviest set (it can skip levels).
- Breaks, credit weeks and missed weeks **do not count**.
- A replaced exercise **comes back**; a kept exercise has its limits lowered. The person sees a message only, no popup.
- New targets then come from the weekly maths, limited to the lower band. **No extra fixed 30 to 40% cut.**

## 6. Not part of this work (pending)

- **Bodyweight and assisted exercises** (need their own maths; they keep using the current weekly check).
- **A separate PR option.**
- **Drop sets and supersets.**
- **Body weight in the profile** (would improve the maths for the exercises above).

## 7. Before coding

1. **Validate the strength formula** against realistic cases (for example 4 reps at 40 kg), compare candidates, and choose one.
2. **Weight step per exercise:** the dataset has no `weight_step_kg` column yet. Interim rule until it exists **(to confirm)**: dumbbell exercises 2.5 kg, barbell and machine exercises 5 kg.
3. **Confirm the items marked (to confirm).**
4. **Decide how the old weekly decisions** (progress, hold, ease back, empty hold, paused, excused) map onto the new update: the new update is data-based, so weeks with no data stay unchanged and keep the "paused" or "excused" labels.

## 8. Build phases

1. **Engine:** per-set targets stored per plan entry, the weekly maths, tests.
2. **Levels:** bands, per-exercise level state, ceiling trigger, level-up choices (API only), level-down timer, tests.
3. **Profile and Add sheet:** percentages and main level, muscle level for the Add sheet, "You can add more".
4. **Screens:** done by the owner; the API will keep the current fields (`target_reps`, `working_weight_kg`) and add a per-set array so the existing screens keep working.

## 9. Built: choices made while coding
- **Rounding first.** The reps are rounded to a whole number, then checked against 13 (so 12 × 40 gives 13 × 40, not 8 × 45).
- **Exact strength is carried.** Each set target stores its exact strength, so a heavy weight with a gain under half a rep per week still moves up over several weeks instead of being rounded back to the same number. The strength is carried only when the person met the target (within 0.5%); otherwise the new number starts from what they did.
- **Weight step (interim):** dumbbell 2.5 kg, barbell and stack machines 5 kg, because the dataset has no `weight_step_kg`. Targets snap to 2.5 kg. Lowest weight a target can fall to: half the start weight, never under one step.
- **Strength formula:** Epley (`E = y (1 + x / 30)`), kept for consistency with the agreed examples.
- **Data used:** the first 3 sets of each day with a weight and a reps count. A missing slot copies the previous one.
- **Level choice is by heaviest set of each session**, averaged over the week. Reaching the ceiling creates a `level_up` choice; the targets then stay (`hold`) until it is answered.
- **Exercises without a usable weight range** (no start or ceiling) have no levels and use the old milestone.
- **Level-down:** two weeks with data under the lower limit; weeks with no data, breaks, credits or recovery weeks do not count and do not reset the count; reaching the limit again resets it. A replaced exercise returns with the targets it had when it was replaced.
- **Status:** the sign-up-day window, the exercise pop-up guard, the compulsory "add more", weighted-only percentages and the two pop-up screens (level-up keep/replace and add more) are built and tested (`test_review_window.py`, `test_levels.py`, `flow_level_gate.cjs`). While a level-up choice is open the exercise cannot be logged, swapped or removed and the plan cannot be rebuilt; a rebuild clears old choices and levels.
- **Pending (not built):** bodyweight and assisted maths, the PR option, drop sets and supersets, body weight in the profile, a `weight_step_kg` dataset column, and the admin "users per level" chart still reads the sign-up level (it should read `main_level` from `GET /v1/gym/levels`).
