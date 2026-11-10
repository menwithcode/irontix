import os
import sys
import uuid
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, "F:/personal_gym_app")
os.chdir("F:/personal_gym_app")
from dotenv import dotenv_values

for k, v in dotenv_values(".env.dev").items():
    if v is not None:
        os.environ.setdefault(k, v)
os.environ.setdefault("FLASK_ENV", "development")

from sqlalchemy import select

from app import create_app
from app.auth import service as auth
from app.auth.models import User
from app.gym import service as gs
from app.gym.models import GymProfile
from app.platform.config import load_config
from app.platform.db import session_scope

create_app()
WEEKS = 8
START = date(2026, 8, 31)                                  # a Monday
cur = {"d": START}
gs.today_ist = lambda: cur["d"]
PLANS = {"ppl_3day": {0: "push", 2: "pull", 4: "legs"},
         "ppl_6day": {0: "push", 1: "pull", 2: "legs", 3: "push", 4: "pull", 5: "legs"}}

with session_scope() as s:
    for old in s.scalars(select(User).where(User.email.like("temp.sim.%@example.com"))).all():
        auth.delete_account(s, load_config(), old.id, confirm="DELETE")


def snap(x):
    return round(x / 2.5) * 2.5


def behave(persona, week, nth_session_in_week, plan, target, weight):
    """Returns (reps, weight) for each of 3 sets, or None to skip the session."""
    if persona == "consistent":
        return [(target, weight)] * 3
    if persona == "skipper":
        if plan == "ppl_6day":
            return [(target, weight)] * 3 if nth_session_in_week == 0 else None
        return None if week % 3 == 2 else [(target, weight)] * 3
    if persona == "struggler":
        return [(max(1, target // 2), weight)] * 3 if week in (2, 3) else [(target, weight)] * 3
    if persona == "lighter":
        return [(max(7, target), max(0.0, weight - 5.0))] * 3 if week >= 2 else [(target, weight)] * 3
    if persona == "injury break":
        return [(target, weight)] * 3
    raise ValueError(persona)


def run(persona, plan):
    cur["d"] = START
    info = {"sub": uuid.uuid4().hex, "email": f"temp.sim.{uuid.uuid4().hex[:8]}@example.com", "email_verified": True, "name": "S"}
    with session_scope() as s:
        user, _, _ = auth.google_login(s, load_config(), info, "sim")
        uid = user.id
        gs.onboard(s, uid, age=28, level="medium", plan_code=plan)
        s.get(GymProfile, uid).onboarded_at = datetime(2026, 8, 31, 6, tzinfo=timezone.utc)
    tracked = None
    rows = []
    for week in range(WEEKS):
        monday = START + timedelta(days=7 * week)
        if persona == "injury break" and week == 3:
            cur["d"] = monday
            with session_scope() as s:
                gs.start_pause(s, uid, "injured")
        if persona == "injury break" and week == 6:
            cur["d"] = monday
            with session_scope() as s:
                info_r = gs.end_pause(s, uid)
        paused_week = persona == "injury break" and 3 <= week < 6
        seen = 0
        before = None
        for offset, category in PLANS[plan].items():
            d = monday + timedelta(days=offset)
            cur["d"] = d
            with session_scope() as s:
                today = gs.today_view(s, uid, on=d)
                if tracked is None and category == "push":
                    tracked = today["exercises"][0]["exercise"]["exercise_id"]
                ex_rows = {e["exercise"]["exercise_id"]: e for e in today["exercises"]}
                if tracked in ex_rows and before is None:
                    e = ex_rows[tracked]
                    before = (e["target_reps"], e["working_weight_kg"])
                if paused_week:
                    continue
                nth = seen
                if category == "push":
                    seen += 1
                for e in today["exercises"]:
                    act = behave(persona, week, nth if category == "push" else 0, plan, e["target_reps"], e["working_weight_kg"] or 0)
                    if act is None:
                        continue
                    gs.log_sets(s, uid, e["entry_id"], [{"reps": r, "weight_kg": w} for r, w in act])
        rows.append((week + 1, before))
    cur["d"] = START + timedelta(days=7 * WEEKS)
    with session_scope() as s:
        gs.run_weekly_review(s, uid, on=cur["d"])
        reviews = gs.weekly_reviews(s, uid, weeks=12)["weeks"]
    by_week = {}
    for wk in reviews:
        for it in wk["items"]:
            if it["exercise_id"] == tracked:
                by_week[wk["week_start"]] = it
    out = []
    for i in range(WEEKS):
        key = (START + timedelta(days=7 * i)).isoformat()
        it = by_week.get(key)
        out.append(it)
    with session_scope() as s:
        for u in s.scalars(select(User).where(User.id == uid)).all():
            auth.delete_account(s, load_config(), u.id, confirm="DELETE")
    return out


LABEL = {"progress": "UP", "hold": "hold", "ease_back": "EASE", "empty_hold": "none", "empty_ease": "NONE-EASE", "paused": "paused", "locked": "locked"}
results = {}
for plan in PLANS:
    for persona in (sys.argv[1:] or ["consistent", "skipper", "struggler", "lighter", "injury break"]):
        results[(plan, persona)] = run(persona, plan)

print("WEEKLY ENGINE, 8 weeks, Barbell Bench Press-type first push exercise (Little Experienced level)\n")
for plan in PLANS:
    print(f"=== {plan}: each exercise is trained {2 if plan == 'ppl_6day' else 1}x per week ===")
    for persona in (sys.argv[1:] or ["consistent", "skipper", "struggler", "lighter", "injury break"]):
        print(f"\n-- {persona}")
        print("wk  done/exp  adherence  decision   target       weight")
        for i, it in enumerate(results[(plan, persona)], start=1):
            if it is None:
                print(f"{i:>2}  (week still open)")
                continue
            w = f"{it['old_weight_kg']:g}->{it['new_weight_kg']:g}" if it["new_weight_kg"] is not None else "-"
            print(f"{i:>2}   {it['sessions_done']}/{it['sessions_expected']}      {it['adherence_pct']:>5.0f}%    {LABEL[it['decision']]:<9}  {it['old_target_reps']:>2} -> {it['new_target_reps']:<2}   {w}")
print("\nTemporary users deleted.")
