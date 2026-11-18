"""Local test helper: an account whose weighted exercises have DIFFERENT targets per set (13 x W, 13 x W, 9 x W+5).

    python testing/tools/make_set_target_user.py <email>

Prints tokens as JSON (like e2e_login.py). The screens must show each set's own target, not set 1's for every row.
Local use only; needs GYM_PER_SET_ENGINE=true (as in .env.dev)."""
from __future__ import annotations

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
os.environ["GYM_PER_SET_ENGINE"] = "true"

import e2e_login  # noqa: E402  (also loads .env.dev and refuses to run in production)

from sqlalchemy import select  # noqa: E402

from app.gym import per_set, service  # noqa: E402
from app.gym.models import GymExercise, GymPlanEntry  # noqa: E402
from app.platform.db import session_scope  # noqa: E402


def main(email: str) -> dict:
    tokens = e2e_login.mint(email)
    uid = tokens["user_id"]
    with session_scope() as s:
        service.purge_user_gym_data(s, uid)
    with session_scope() as s:
        service.onboard(s, uid, age=30, level="easy", plan_code="ppl_3day")
        rows = s.execute(select(GymPlanEntry, GymExercise).join(GymExercise, GymExercise.exercise_id == GymPlanEntry.exercise_id)
                         .where(GymPlanEntry.user_id == uid)).all()
        changed = 0
        for entry, ex in rows:
            if not per_set.uses_engine(ex):
                continue
            w = float(entry.working_weight_kg)
            per_set.save_targets(s, entry, [
                {"set_number": 1, "target_reps": 13, "target_weight_kg": w, "target_strength": None},
                {"set_number": 2, "target_reps": 13, "target_weight_kg": w, "target_strength": None},
                {"set_number": 3, "target_reps": 9, "target_weight_kg": w + 5, "target_strength": None}])
            changed += 1
        tokens["engine_exercises"] = changed
    return tokens


if __name__ == "__main__":
    import logging
    logging.disable(logging.CRITICAL)
    print(json.dumps(main(sys.argv[1])))
