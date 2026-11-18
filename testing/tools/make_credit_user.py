"""Local test helper: a 6-day-plan account with two missed training days and three rest-day credits.

    python testing/tools/make_credit_user.py <email> [eligible]

Prints tokens as JSON (like e2e_login.py). The account has trained every planned day of the last week except the last
two planned training days, which are the "missed" days the credit screens should offer to cover. Local use only."""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)

import e2e_login  # noqa: E402  (also loads .env.dev and refuses to run in production)

from sqlalchemy import select  # noqa: E402

from app.gym import rest_credits, service  # noqa: E402
from app.gym.models import GymExercise, GymProfile, GymRestCredit, GymSetLog  # noqa: E402
from app.platform.db import session_scope  # noqa: E402


def main(email: str) -> dict:
    tokens = e2e_login.mint(email)
    uid = tokens["user_id"]
    today = service.today_ist()
    with session_scope() as s:
        service.onboard(s, uid, age=30, level="easy", plan_code="ppl_6day")
        s.get(GymProfile, uid).onboarded_at = datetime.combine(today - timedelta(days=12), datetime.min.time(), tzinfo=timezone.utc)
        prof = s.get(GymProfile, uid)
        ex = s.scalar(select(GymExercise.exercise_id).where(GymExercise.category == "push", GymExercise.is_curated.is_(True)).limit(1))
        planned = [today - timedelta(days=i) for i in range(1, 8) if rest_credits.planned_category(prof, today - timedelta(days=i)) != "rest"]
        missed = sorted(planned, reverse=True)[:2]                                  # the two most recent planned days
        for d in planned:
            if d not in missed:
                for n in (1, 2, 3):
                    s.add(GymSetLog(user_id=uid, exercise_id=ex, logged_on=d, set_number=n, reps=7, weight_kg=20))
        if len(sys.argv) > 2 and sys.argv[2] == "eligible":             # also train every planned day of the last 4 full weeks
            for i in range(8, 36):
                d = today - timedelta(days=i)
                if rest_credits.planned_category(prof, d) != "rest" and d not in planned:
                    for n in (1, 2, 3):
                        s.add(GymSetLog(user_id=uid, exercise_id=ex, logged_on=d, set_number=n, reps=7, weight_kg=20))
        for i in range(3):
            s.add(GymRestCredit(user_id=uid, earned_on=today - timedelta(days=60 + 7 * i), earned_by="lift"))
        tokens["missed"] = sorted(d.isoformat() for d in missed)
    return tokens


if __name__ == "__main__":
    import logging
    logging.disable(logging.CRITICAL)
    print(json.dumps(main(sys.argv[1])))

