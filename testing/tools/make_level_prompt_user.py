"""Local test helper: an account with an open level-up choice or open "add more" choices.

    python testing/tools/make_level_prompt_user.py <email> level_up|add_more

Prints tokens as JSON (like e2e_login.py). Needs GYM_PER_SET_ENGINE=true (set here). Local use only."""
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

from app.gym import levels, per_set, service  # noqa: E402
from app.gym.models import LEVELS, GymExercise, GymExerciseLevel, GymPlanEntry  # noqa: E402
from app.platform.db import session_scope  # noqa: E402


def main(email: str, kind: str) -> dict:
    tokens = e2e_login.mint(email)
    uid = tokens["user_id"]
    with session_scope() as s:
        service.purge_user_gym_data(s, uid)
    with session_scope() as s:
        service.onboard(s, uid, age=30, level="easy", plan_code="ppl_3day")
        rows = s.execute(select(GymPlanEntry, GymExercise).join(GymExercise, GymExercise.exercise_id == GymPlanEntry.exercise_id)
                         .where(GymPlanEntry.user_id == uid).order_by(GymPlanEntry.day_category, GymPlanEntry.position)).all()
        weighted = [(e, ex) for e, ex in rows if per_set.uses_engine(ex) and levels.bands(ex) is not None]
        if kind == "level_up":
            e, ex = weighted[0]
            levels.create_level_up_prompt(s, uid, ex, LEVELS.index(ex.level), min(3, LEVELS.index(ex.level) + 1))
            tokens["exercise_id"], tokens["exercise_name"] = ex.exercise_id, ex.name
        else:                                                    # every weighted exercise one level up: the main level rises
            for e, ex in weighted:
                s.add(GymExerciseLevel(user_id=uid, exercise_id=ex.exercise_id, level_idx=min(3, LEVELS.index(ex.level) + 1),
                                       weeks_below=0, up_action="kept"))
            s.flush()
            levels.check_add_more(s, uid)
    return tokens


if __name__ == "__main__":
    import logging
    logging.disable(logging.CRITICAL)
    print(json.dumps(main(sys.argv[1], sys.argv[2])))
