"""Local test helper: an account that has already trained for several weeks, with the weekly update run on each week.

    python testing/tools/seed_weeks.py <email> [ppl_3day|ppl_6day] [weeks]        # default ppl_6day, 3 weeks

Creates the account (or resets it), makes it sign up `weeks` whole weeks ago, logs every planned training day of each week
with a different mix of performance per exercise (exactly the target, more reps, more weight, more weight and fewer reps,
more reps and less weight, everything less), and runs the weekly update after each week. Today then starts a new week,
so the plan shows the new targets, the Weekly upgrades screen lists every week and today can be trained live.
Prints tokens as JSON (like e2e_login.py). Local use only; it refuses to run in production."""
from __future__ import annotations

import json
import logging
import os
import sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
os.environ["GYM_PER_SET_ENGINE"] = "true"

import e2e_login  # noqa: E402  (loads .env.dev and refuses to run in production)

logging.disable(logging.CRITICAL)
from sqlalchemy import select  # noqa: E402

from app.gym import per_set, service  # noqa: E402
from app.gym.models import GymExercise, GymPlanEntry, GymProfile, GymSetLog  # noqa: E402
from app.platform.db import session_scope  # noqa: E402

PATTERNS = ["exact", "reps_up", "weight_up", "weight_up_reps_down", "reps_up_weight_down", "less"]
STEP = {"barbell_total": 5.0, "dumbbell_each": 2.5, "stack": 5.0}


def did(pattern: str, reps: int, w: float, step: float) -> tuple[int, float]:
    lighter = max(2.5, w - 2.5)
    return {"exact": (reps, w), "reps_up": (min(reps + 3, 20), w), "weight_up": (reps, w + step),
            "weight_up_reps_down": (max(1, reps - 2), w + step), "reps_up_weight_down": (min(reps + 4, 20), lighter),
            "less": (max(1, reps - 3), lighter)}[pattern]


def main(email: str, plan_code: str, weeks: int) -> dict:
    real_today = service.today_ist
    tokens = e2e_login.mint(email)
    uid = tokens["user_id"]
    today = real_today()
    start = today - timedelta(days=7 * weeks)                    # sign-up day: today begins window number `weeks`
    clock = {"d": start}
    service.today_ist = lambda: clock["d"]
    try:
        with session_scope() as s:
            service.purge_user_gym_data(s, uid)
        with session_scope() as s:
            service.onboard(s, uid, age=30, level="easy", plan_code=plan_code)
            s.get(GymProfile, uid).onboarded_at = datetime(start.year, start.month, start.day, 6, tzinfo=timezone.utc)
            for e in s.scalars(select(GymPlanEntry).where(GymPlanEntry.user_id == uid)):
                e.added_week = e.last_review_week = start
        sched = {service.WEEKDAYS.index(x["weekday"]): x["category"] for x in service.plan_templates()[plan_code]}
        for w in range(weeks):
            window = start + timedelta(days=7 * w)
            with session_scope() as s:
                rows = s.execute(select(GymPlanEntry, GymExercise).join(GymExercise, GymExercise.exercise_id == GymPlanEntry.exercise_id)
                                 .where(GymPlanEntry.user_id == uid).order_by(GymPlanEntry.day_category, GymPlanEntry.position)).all()
                for i, (e, ex) in enumerate(rows):
                    pattern = PATTERNS[(i + w) % len(PATTERNS)]
                    if per_set.uses_engine(ex):
                        targets = [(t["target_reps"], float(t["target_weight_kg"])) for t in per_set.get_targets(s, e)]
                    else:
                        targets = [(e.target_reps, float(e.working_weight_kg or 0))] * 3
                    step = STEP.get(ex.load_type, 5.0)
                    for d in (window + timedelta(days=k) for k in range(7)):
                        if sched[d.weekday()] != e.day_category:
                            continue
                        for n, (r, wt) in enumerate(targets, start=1):
                            r2, w2 = did(pattern, r, wt, step) if wt > 0 else (r, wt)
                            s.add(GymSetLog(user_id=uid, exercise_id=ex.exercise_id, logged_on=d, set_number=n, reps=r2,
                                            weight_kg=w2 if (wt > 0 or ex.load_type.startswith("bodyweight")) else None))
            clock["d"] = window + timedelta(days=7)                # the first day of the next window: the finished one is judged
            with session_scope() as s:
                service.run_weekly_review(s, uid, on=clock["d"])
        clock["d"] = today
        with session_scope() as s:
            service.run_weekly_review(s, uid, on=today)
    finally:
        service.today_ist = real_today
    tokens["weeks_seeded"] = weeks
    tokens["signed_up_on"] = start.isoformat()
    return tokens


if __name__ == "__main__":
    plan = sys.argv[2] if len(sys.argv) > 2 else "ppl_6day"
    if plan not in ("ppl_3day", "ppl_6day"):
        raise SystemExit("plan must be ppl_3day or ppl_6day")
    print(json.dumps(main(sys.argv[1], plan, int(sys.argv[3]) if len(sys.argv) > 3 else 3)))
