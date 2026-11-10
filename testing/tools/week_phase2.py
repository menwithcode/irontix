"""Phase 2: ONE NEW RANDOM WEEK (week 9 = the current week) for every persona.

The server cannot be time-travelled, so week 9 is logged with a patched in-process 'today' (Monday = the real today,
the later days are future-dated), the review for it is run in-process with on = next Monday (same function that
GET /v1/gym/plan runs, just with a later date), and everything is read back through the real server.

    python testing/tools/week_phase2.py gen      # choose behaviours (recorded seed), oracle predictions
    python testing/tools/week_phase2.py apply    # log the week and run the review for it
"""
from __future__ import annotations

import json
import os
import random
import sys
from datetime import date, datetime, time, timedelta, timezone

ROOT = "F:/personal_gym_app"
sys.path.insert(0, ROOT)
sys.path.insert(0, ROOT + "/testing/tools")
os.chdir(ROOT)
from dotenv import dotenv_values

for k, v in dotenv_values(ROOT + "/.env.dev").items():
    if v is not None:
        os.environ.setdefault(k, v)
os.environ.setdefault("FLASK_ENV", "development")

import week_build as wb  # noqa: E402
import week_oracle as wo  # noqa: E402

MASTER_SEED = 9001
MODES = ["full", "partial", "half", "none", "heavier", "lighter", "noisy", "oneset", "full"]
WK9 = wb.THIS_MON
SCRATCH = wb.SCRATCH
REPORTS = wb.REPORTS


def app_state(uid):
    from sqlalchemy import select
    from app.gym.models import GymExercise, GymPlanEntry, GymSetLog, GymWeeklyReview
    from app.platform.db import session_scope
    out = {"entries": [], "last_cat": None, "empty_tail": {}}
    with session_scope() as s:
        rows = s.execute(select(GymPlanEntry, GymExercise).join(
            GymExercise, GymExercise.exercise_id == GymPlanEntry.exercise_id).where(
            GymPlanEntry.user_id == uid).order_by(GymPlanEntry.day_category, GymPlanEntry.position)).all()
        for e, x in rows:
            out["entries"].append(dict(
                entry_id=e.id, exercise_id=x.exercise_id, name=x.name, category=e.day_category,
                weight=None if e.working_weight_kg is None else float(e.working_weight_kg), target=e.target_reps,
                sets=e.sets, ceiling=None if x.levelup_weight_kg is None else float(x.levelup_weight_kg),
                assisted=x.is_assisted, locked=bool(e.locked), awaiting=e.ceiling_reached_at is not None and not e.ceiling_dismissed,
                dismissed=bool(e.ceiling_dismissed), start_weight=None if x.start_weight_kg is None else float(x.start_weight_kg),
                last_review_week=str(e.last_review_week)))
        last = s.execute(select(GymSetLog.logged_on, GymExercise.category).join(
            GymExercise, GymExercise.exercise_id == GymSetLog.exercise_id).where(
            GymSetLog.user_id == uid, GymSetLog.logged_on < WK9).order_by(GymSetLog.logged_on.desc())).all()
        if last:
            d0 = last[0][0]
            cats = [c for d, c in last if d == d0]
            out["last_cat"] = max(set(cats), key=cats.count)
        for e in out["entries"]:
            dec = s.scalars(select(GymWeeklyReview.decision).where(
                GymWeeklyReview.user_id == uid, GymWeeklyReview.exercise_id == e["exercise_id"]).order_by(
                GymWeeklyReview.week_start.desc()).limit(10)).all()
            n = 0
            for d in dec:
                if d.startswith("empty"):
                    n += 1
                else:
                    break
            e["empty_run"] = n
    return out


def week9_sets(mode, ex, rng, wk_day_idx):
    t, w = ex.target, ex.base_w
    if mode == "half":
        return [(max(1, t // 2), w)] * ex.sets
    if mode == "heavier":
        return [(t, wo.snap(w * 1.1) if w else w)] * ex.sets
    if mode == "lighter":
        return [(t, wo.snap(w * 0.8) if w else w)] * ex.sets
    if mode == "oneset":
        return [(t, w)]
    if mode == "noisy":
        if rng.random() < 0.1:
            return None
        return [(max(1, t + rng.randint(-3, 2)), w) for _ in range(ex.sets)]
    return [(max(1, t + rng.choice([0, 0, 0, 1])), w) for _ in range(ex.sets)]     # full / partial


def cmd_gen():
    wb.setup_app()
    rng_master = random.Random(MASTER_SEED)
    modes = MODES[:]
    rng_master.shuffle(modes)
    pred = json.load(open(REPORTS + "/05_predictions.json"))
    out = {"master_seed": MASTER_SEED, "week9_monday": WK9.isoformat(), "personas": {}}
    scripts = {}
    for n, mode in zip(wb.CORE, modes):
        uid = wb.user_id(wb.email_of(n))
        st = app_state(uid)
        p = wb.PERSONAS[n]
        sched = wb.SCHED[p["plan"]]
        days = sorted(sched)
        seed = MASTER_SEED * 100 + wb.CORE.index(n)
        rng = random.Random(seed)
        exs = {}
        by_cat = {c: [] for c in wb.ROT}
        for r in st["entries"]:
            e = wo.Ex(r["exercise_id"], r["name"], r["category"], r["weight"], r["ceiling"], r["assisted"], sets=r["sets"],
                      target=r["target"], added_week=WK9 - timedelta(days=7), entry_id=r["entry_id"])
            e.base_w = r["weight"]
            e.locked, e.awaiting, e.dismissed, e.empty_run = r["locked"], r["awaiting"], r["dismissed"], r["empty_run"]
            exs[e.exercise_id] = e
            by_cat[e.category].append(e)
        expected = {c: max(1, sum(1 for v in sched.values() if v == c)) for c in wb.ROT}
        if mode == "none":
            train = []
        elif mode == "partial":
            train = days[: (len(days) + 1) // 2] if len(days) == 3 else days[:3]
        else:
            train = days
        last_cat = st["last_cat"]
        script = []
        for d in range(7):
            day = WK9 + timedelta(days=d)
            if d in train:
                cat = wb.ROT[(wb.ROT.index(last_cat) + 1) % 3] if last_cat else "push"
                logged = False
                for idx, e in enumerate(by_cat[cat]):
                    sets = week9_sets(mode, e, rng, idx)
                    if sets is None:
                        continue
                    ev = e.peek_log(sets)
                    script.append({"op": "log", "date": day.isoformat(), "entry_id": e.entry_id, "exercise_id": e.exercise_id,
                                   "sets": sets, "typo": None, "oracle_event": ev})
                    e.on_log(sets)
                    e.logs[day] = sets
                    logged = True
                if logged:
                    last_cat = cat
            script.append({"op": "water", "date": day.isoformat(), "glasses": rng.randint(4, 10)})
        rows = {}
        for e in exs.values():
            before = (e.target, e.weight, e.awaiting)
            row = e.close_week(WK9, expected[e.category], set())
            rows[e.exercise_id] = row
        out["personas"][n] = {"mode": mode, "seed": seed, "pre_state": st["entries"], "last_cat": st["last_cat"],
                              "expected_sessions": expected, "week": rows,
                              "final_state": {x: {"target": e.target, "weight": e.weight, "awaiting": e.awaiting} for x, e in exs.items()}}
        scripts[n] = script
        print(n, mode, "seed", seed, "log ops", sum(1 for o in script if o["op"] == "log"))
    json.dump(out, open(REPORTS + "/05_predictions_week9.json", "w"), indent=1)
    json.dump(scripts, open(SCRATCH + "/05_scripts_week9.json", "w"))


def cmd_apply():
    gs, cur = wb.setup_app()
    from app.platform.db import session_scope
    scripts = json.load(open(SCRATCH + "/05_scripts_week9.json"))
    res = {}
    for n, script in scripts.items():
        uid = wb.user_id(wb.email_of(n))
        log = []
        for o in script:
            cur["d"] = date.fromisoformat(o["date"])
            with session_scope() as s:
                if o["op"] == "water":
                    gs.set_water(s, uid, o["glasses"])
                else:
                    r = gs.log_sets(s, uid, o["entry_id"], [{"reps": a, "weight_kg": b} for a, b in o["sets"]])
                    log.append({"date": o["date"], "ex": o["exercise_id"], "event": o["oracle_event"],
                                "result": r["progression"]["type"], "milestone": bool(r.get("milestone"))})
        # the week ends: run the review exactly as the first plan read next Monday would
        cur["d"] = WK9 + timedelta(days=7)
        with session_scope() as s:
            applied = gs.run_weekly_review(s, uid, on=WK9 + timedelta(days=7))
        res[n] = {"log": log, "applied_rows": len(applied)}
        print("week 9 applied", n, "review rows", len(applied))
    json.dump(res, open(SCRATCH + "/05_week9_apply.json", "w"), indent=1)


if __name__ == "__main__":
    {"gen": cmd_gen, "apply": cmd_apply}[sys.argv[1]]()
