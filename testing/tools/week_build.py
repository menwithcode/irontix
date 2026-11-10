"""Build two months of history for the e2e.week.* persona accounts and write the oracle predictions.

    python testing/tools/week_build.py reset      # delete and re-create every e2e.week.* persona (login helper)
    python testing/tools/week_build.py onboard    # onboard each persona on the first Monday of the history
    python testing/tools/week_build.py gen        # oracle: scripts + predictions  -> reports/05_predictions.json
    python testing/tools/week_build.py apply      # replay the scripts through the app's own service functions
    python testing/tools/week_build.py all

History is written with the app's own service functions (log_sets, replace_today_sets, log_recovery, set_water,
start_pause, end_pause, set_locked, swap_exercise) while `today` is patched in-process. No table is edited by hand.
The weekly review is NOT run during the build except where a real user would have opened the app (a "sync":
get_plan on that day) before a state-changing event (pause, resume, lock, swap, lighter-than-planned log, or after
a weekly ease-back that lowers the weight the lifter will use). Everything else is left for the first real
GET /v1/gym/plan against the running server.
"""
from __future__ import annotations

import json
import os
import random
import subprocess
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

import week_oracle as wo  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
TODAY_REAL = datetime.now(IST).date()
THIS_MON = wo.monday(TODAY_REAL)
START = THIS_MON - timedelta(days=56)           # Monday of week 1; week 8 ends last Sunday
WEEKS = 8
SCHED = {"ppl_3day": {0: "push", 2: "pull", 4: "legs"},
         "ppl_6day": {0: "push", 1: "pull", 2: "legs", 3: "push", 4: "pull", 5: "legs"}}
ROT = ["push", "pull", "legs"]
REPORTS = ROOT + "/testing/reports"
SCRATCH = ROOT + "/testing/scratch"
os.makedirs(SCRATCH, exist_ok=True)

PERSONAS = {
    "consistent3": dict(level="medium", plan="ppl_3day", age=31, seed=101),
    "consistent6": dict(level="hard", plan="ppl_6day", age=27, seed=102),
    "skipper3": dict(level="easy", plan="ppl_3day", age=44, seed=103),
    "skipper6": dict(level="pro", plan="ppl_6day", age=35, seed=104),
    "struggler": dict(level="hard", plan="ppl_3day", age=52, seed=105),
    "injured": dict(level="pro", plan="ppl_3day", age=38, seed=106),
    "break": dict(level="easy", plan="ppl_6day", age=23, seed=107),
    "comeback": dict(level="medium", plan="ppl_6day", age=29, seed=108),
    "erratic": dict(level="hard", plan="ppl_3day", age=33, seed=20261109),
    # ---- edge-case accounts (step 6) ----
    "edge_swaplock": dict(level="easy", plan="ppl_3day", age=36, seed=201),
    "edge_milestone": dict(level="easy", plan="ppl_3day", age=41, seed=202),
    "edge_boundary": dict(level="easy", plan="ppl_3day", age=30, seed=203),
    "edge_concurrent": dict(level="medium", plan="ppl_3day", age=34, seed=204),
    "edge_concurrent2": dict(level="easy", plan="ppl_6day", age=39, seed=205),
}
CORE = ["consistent3", "consistent6", "skipper3", "skipper6", "struggler", "injured", "break", "comeback", "erratic"]
EDGE = ["edge_swaplock", "edge_milestone", "edge_boundary", "edge_concurrent", "edge_concurrent2"]
# special events: (week, weekday) -> list of (kind, exercise index in that day's list)
SPECIALS = {
    "consistent3": {(2, 0): [("extra", 0)], (3, 2): [("typo_low", 0)], (5, 2): [("outlier", 0)],
                    (6, 4): [("skip", -1)], (4, 5): [("recovery", 0)]},
    "consistent6": {(2, 1): [("extra", 0)], (4, 0): [("typo_high", 0)], (6, 3): [("outlier", 0)],
                    (5, 5): [("skip", -1)], (3, 6): [("recovery", 0)], (6, 6): [("recovery", 0)]},
    "skipper3": {(2, 0): [("extra", 0)], (6, 2): [("typo_low", 1)], (2, 4): [("outlier", 0)],
                 (5, 1): [("recovery", 0)]},
    "skipper6": {(1, 0): [("extra", 0)], (3, 1): [("typo_high", 0)], (2, 2): [("outlier", 0)],
                 (4, 2): [("recovery", 0)]},
    "struggler": {(5, 0): [("typo_low", 0)], (6, 2): [("extra", 0)], (7, 4): [("outlier", 0)],
                  (4, 5): [("recovery", 0)]},
    "injured": {(2, 0): [("typo_high", 0)], (2, 2): [("extra", 0)], (5, 5): [("recovery", 0)]},
    "break": {(1, 0): [("extra", 0)], (7, 1): [("typo_low", 0)], (2, 0): [("outlier", 1)],
              (2, 6): [("recovery", 0)], (3, 2): [("pause", "injured")], (6, 2): [("resume", 0)]},
    "comeback": {(2, 2): [("typo_low", 0)], (1, 0): [("extra", 0)], (8, 3): [("outlier", 1)],
                 (2, 6): [("recovery", 0)]},
    "erratic": {},
    "edge_swaplock": {(3, 0): [("lock", "push:0")], (4, 2): [("swap", "pull:1")], (5, 0): [("oneset", "push:2")],
                      (6, 0): [("unlock", "push:0")], (2, 5): [("recovery", 0)]},
    "edge_milestone": {},
    "edge_boundary": {(4, 6): [("recovery", 0)]},
    "edge_concurrent": {},
    "edge_concurrent2": {},
}


# ---------------------------------------------------------------------------------------------------------
def setup_app():
    from app import create_app
    import logging
    create_app()
    logging.disable(logging.WARNING)
    from app.gym import service as gs
    cur = {"d": START}
    gs.today_ist = lambda: cur["d"]
    gs._now = lambda: datetime.combine(cur["d"], time(6, 0), tzinfo=timezone.utc)
    return gs, cur


def email_of(name):
    return f"e2e.week.{name}@example.com"


def user_id(email):
    from sqlalchemy import select
    from app.auth.models import User
    from app.platform.db import session_scope
    with session_scope() as s:
        return s.scalar(select(User.id).where(User.email == email))


def cmd_reset(names):
    gs, cur = setup_app()
    from sqlalchemy import select
    from app.auth import service as auth
    from app.auth.models import User
    from app.platform.config import load_config
    from app.platform.db import session_scope
    for n in names:
        em = email_of(n)
        assert em.startswith("e2e.week.") and em.endswith("@example.com")
        with session_scope() as s:
            u = s.scalar(select(User).where(User.email == em))
            if u:
                auth.delete_account(s, load_config(), u.id, confirm="DELETE")
        out = subprocess.run([sys.executable, ROOT + "/testing/tools/e2e_login.py", em], capture_output=True, text=True,
                             env={**os.environ, "FLASK_ENV": "development"})
        assert out.returncode == 0, out.stderr[-500:]
        print("created", em, json.loads(out.stdout)["user_id"])


def cmd_onboard(names):
    gs, cur = setup_app()
    from app.gym.models import GymProfile
    from app.platform.db import session_scope
    for n in names:
        p = PERSONAS[n]
        uid = user_id(email_of(n))
        cur["d"] = START
        with session_scope() as s:
            prof = s.get(GymProfile, uid)
            if prof is not None and prof.onboarded_at is not None:
                print("already onboarded", n)
                continue
            gs.onboard(s, uid, age=p["age"], level=p["level"], plan_code=p["plan"])
        print("onboarded", n, p["level"], p["plan"])


def load_plan(uid):
    """Plan composition per category, in position order (read straight from the plan table: no review)."""
    from sqlalchemy import select
    from app.gym.models import GymExercise, GymPlanEntry
    from app.platform.db import session_scope
    out = []
    with session_scope() as s:
        rows = s.execute(select(GymPlanEntry, GymExercise).join(
            GymExercise, GymExercise.exercise_id == GymPlanEntry.exercise_id).where(
            GymPlanEntry.user_id == uid).order_by(GymPlanEntry.day_category, GymPlanEntry.position)).all()
        for e, x in rows:
            out.append(dict(entry_id=e.id, category=e.day_category, position=e.position, exercise_id=x.exercise_id,
                            name=x.name, weight=None if e.working_weight_kg is None else float(e.working_weight_kg),
                            ceiling=None if x.levelup_weight_kg is None else float(x.levelup_weight_kg),
                            assisted=x.is_assisted, added_week=e.added_week, last_review_week=e.last_review_week,
                            target=e.target_reps, sets=e.sets))
    return out


# ---------------------------------------------------------------------------------------------------------
def sessions_for(name, w, rngs, sched_days):
    if name in ("consistent3", "consistent6", "struggler", "injured"):
        return list(sched_days)
    if name == "skipper3":
        return {1: [0, 2, 4], 2: [0, 2, 4], 3: [], 4: [], 5: [0, 4], 6: [0, 2, 4], 7: [], 8: [0, 2, 4]}[w]
    if name == "skipper6":
        return {1: [0, 1, 2], 2: [0, 1, 2], 3: [0, 1, 2], 4: [], 5: [0, 1, 2], 6: [0, 1, 2, 3, 4], 7: [0, 1, 2],
                8: [0, 1, 2]}[w]
    if name == "break":
        return {1: list(sched_days), 2: list(sched_days), 3: [0, 1], 4: [], 5: [], 6: [2, 3, 4, 5],
                7: list(sched_days), 8: list(sched_days)}[w]
    if name == "comeback":
        return [] if w in (3, 4, 5, 6) else list(sched_days)
    if name == "edge_boundary":
        return [0, 2, 6] if w == 4 else list(sched_days)
    if name.startswith("edge_"):
        return list(sched_days)
    if name == "erratic":
        r = rngs["sched"]
        off = r.random() < 0.12 and w > 1
        return [] if off else [d for d in sched_days if r.random() < 0.82]
    raise ValueError(name)


def behave(name, w, ex, rng, start_weight):
    """Sets for one exercise on one session, or None to skip it. Uses the oracle's current plan state."""
    t, wt = ex.target, ex.weight

    def noisy():
        out = []
        for _ in range(ex.sets):
            r, x = t, rng.random()
            if x < 0.08:
                r -= 1
            elif x < 0.22:
                r += 1
            out.append((max(1, r), wt))
        return out

    if name == "struggler" and w in (3, 4):
        return [(max(1, t // 2), wt)] * ex.sets
    if name == "injured" and w >= 3:
        lim = wo.snap(0.7 * start_weight) if start_weight else wt
        return [(t, min(wt, lim) if wt else wt)] * ex.sets
    if name == "erratic":
        if rng.random() < 0.10:
            return None
        mode = rng.choices(["normal", "heavy", "light", "poor"], [0.45, 0.15, 0.15, 0.25])[0]
        if mode == "light" and wt:
            lw = wo.snap(wt * rng.choice([0.9, 0.8]))
            return [(t + rng.choice([0, 0, 1]), lw) for _ in range(ex.sets)]
        if mode == "heavy" and wt:
            hw = wo.snap(wt * 1.1)
            return [(max(1, t + rng.randint(-2, 1)), hw) for _ in range(ex.sets)]
        if mode == "poor":
            return [(max(1, t - rng.randint(1, 4)), wt) for _ in range(ex.sets)]
        return [(max(1, t + rng.randint(-1, 1)), wt) for _ in range(ex.sets)]
    return noisy()


def choose_swap(uid, entry_id):
    from app.gym import service as gs
    from app.platform.db import session_scope
    with session_scope() as s:
        alts = gs.alternatives(s, uid, entry_id, curated=True, limit=5)["items"]
        alts = [a for a in alts if a["start_weight_kg"]] or alts
        return alts[0]


def pick_weighted(exs, idx):
    n = len(exs)
    for k in range(n):
        j = (idx % n + k) % n
        if exs[j].weight:
            return j
    return idx % n


def make_script(name, plan_rows, uid=None):
    p = PERSONAS[name]
    sched = SCHED[p["plan"]]
    sched_days = sorted(sched)
    rngs = {"sched": random.Random(p["seed"]), "sets": random.Random(p["seed"] + 1), "water": random.Random(p["seed"] + 2)}
    exs = {}
    by_cat = {c: [] for c in ROT}
    for r in plan_rows:
        e = wo.Ex(r["exercise_id"], r["name"], r["category"], r["weight"], r["ceiling"], r["assisted"],
                  sets=r["sets"], target=r["target"], added_week=START, entry_id=r["entry_id"])
        e.start_weight = r["weight"]
        exs[r["exercise_id"]] = e
        by_cat[r["category"]].append(e)
    expected = {c: max(1, sum(1 for v in sched.values() if v == c)) for c in ROT}
    script, preds, syncs = [], {}, []
    last_cat, paused, pause_start = None, set(), None
    closed_since_sync, drop_pending = False, False
    specials = SPECIALS[name]
    notes = []
    for w in range(1, WEEKS + 1):
        mon = START + timedelta(days=7 * (w - 1))
        train_days = sessions_for(name, w, rngs, sched_days)
        for d in range(7):
            day = mon + timedelta(days=d)
            ops, needs_sync = [], False
            sp = specials.get((w, d), [])
            kinds = {k for k, _ in sp}
            if "pause" in kinds:
                needs_sync = True
                ops.append({"op": "pause", "reason": [a for k, a in sp if k == "pause"][0]})
                pause_start = day
            if "resume" in kinds:
                needs_sync = True
                ops.append({"op": "resume"})
                days_away = (day - pause_start).days
                for dd in range((day - pause_start).days):
                    paused.add(pause_start + timedelta(days=dd))
                for e in exs.values():
                    r = e.return_ease(days_away)
                    if r and r[1] < r[0]:
                        drop_pending = False     # applied directly at resume; nothing pending for the next log
                pause_start = None
            for kind, arg in sp:
                if kind in ("lock", "unlock"):
                    cat_, ix_ = arg.split(":")
                    tgt = by_cat[cat_][int(ix_)]
                    needs_sync = True
                    tgt.locked = kind == "lock"
                    ops.append({"op": "lock", "entry_id": tgt.entry_id, "locked": kind == "lock", "exercise_id": tgt.exercise_id})
                elif kind == "swap":
                    cat_, ix_ = arg.split(":")
                    old = by_cat[cat_][int(ix_)]
                    nx = choose_swap(uid, old.entry_id)
                    needs_sync = True
                    ne = wo.Ex(nx["exercise_id"], nx["name"], cat_, nx["start_weight_kg"], nx["levelup_weight_kg"],
                               nx["is_assisted"], sets=old.sets, target=wo.FLOOR, added_week=mon, entry_id=old.entry_id)
                    ne.start_weight = nx["start_weight_kg"]
                    by_cat[cat_][int(ix_)] = ne
                    del exs[old.exercise_id]
                    exs[ne.exercise_id] = ne
                    ops.append({"op": "swap", "entry_id": old.entry_id, "new_exercise_id": ne.exercise_id,
                                "old_exercise_id": old.exercise_id})
            lifted_today = False
            if d in train_days and pause_start is None:
                cat = ROT[(ROT.index(last_cat) + 1) % 3] if last_cat else "push"
                today_exs = by_cat[cat]
                logs = []
                for idx, e in enumerate(today_exs):
                    sets = behave(name, w, e, rngs["sets"], e.start_weight)
                    extra = {}
                    for kind, ix in sp:
                        if kind in ("lock", "unlock", "swap", "pause", "resume", "recovery"):
                            continue
                        if kind == "skip" and (ix % len(today_exs)) == idx:
                            sets = None
                        elif sets is not None and kind == "oneset" and int(ix.split(":")[1]) == idx and ix.split(":")[0] == cat:
                            sets = list(sets)[:1]
                        elif sets is not None and kind == "extra" and (ix % len(today_exs)) == idx:
                            sets = list(sets) + [(e.target, e.weight)]
                        elif sets is not None and kind == "outlier" and pick_weighted(today_exs, ix) == idx and e.weight:
                            sets = list(sets)
                            sets[1] = (sets[1][0], wo.snap(e.weight * 1.5))
                        elif sets is not None and kind in ("typo_low", "typo_high") and pick_weighted(today_exs, ix) == idx and e.weight:
                            f = 0.1 if kind == "typo_low" else 10.0
                            extra["typo"] = [(s[0], round(s[1] * f, 2)) for s in sets]
                    if sets is None:
                        continue
                    ev = e.peek_log(sets)
                    if ev:
                        needs_sync = True
                    logs.append((e, sets, extra, ev))
                if logs:
                    lifted_today = True
                    last_cat = cat
                    for e, sets, extra, ev in logs:
                        ops.append({"op": "log", "entry_id": e.entry_id, "exercise_id": e.exercise_id, "sets": sets,
                                    "typo": extra.get("typo"), "oracle_event": ev})
                        e.on_log(sets)
                        e.logs[day] = sets
            if "recovery" in kinds and not lifted_today and pause_start is None:
                ops.append({"op": "recovery"})
            r = rngs["water"]
            if lifted_today or r.random() < 0.6:
                ops.append({"op": "water", "glasses": r.randint(4, 10)})
            if ops and any(o["op"] in ("log", "pause", "resume", "lock", "swap") for o in ops):
                if closed_since_sync and (needs_sync or drop_pending):
                    ops.insert(0, {"op": "sync"})
                    syncs.append(day.isoformat())
                    closed_since_sync = drop_pending = False
            for o in ops:
                o["date"] = day.isoformat()
                script.append(o)
        # ---- close the week (the oracle judges it) ---------------------------------------------------
        if pause_start is not None:
            for dd in range((mon + timedelta(days=6) - pause_start).days + 1):
                paused.add(pause_start + timedelta(days=dd))
        weeks_row = {}
        for e in exs.values():
            if mon >= e.added_week + timedelta(days=7):
                before = e.weight
                row = e.close_week(mon, expected[e.category], paused)
                weeks_row[e.exercise_id] = row
                closed_since_sync = True
                if row["new_weight"] is not None and before is not None and row["new_weight"] < before and not e.assisted:
                    drop_pending = True
        preds[str(w)] = weeks_row
    final = {x: {"target": e.target, "weight": e.weight, "awaiting": e.awaiting} for x, e in exs.items()}
    return script, preds, final, syncs, expected


def cmd_gen(names):
    setup_app()
    out = {"meta": {"start_monday": START.isoformat(), "last_sunday": (THIS_MON - timedelta(days=1)).isoformat(),
                    "weeks": WEEKS, "written_before_review": datetime.now().isoformat(timespec="seconds"),
                    "oracle": "testing/tools/week_oracle.py (rules text only)", "personas": {}}}
    scripts = {}
    for n in names:
        uid = user_id(email_of(n))
        plan_rows = load_plan(uid)
        assert plan_rows, f"{n} is not onboarded"
        script, preds, final, syncs, expected = make_script(n, plan_rows, uid)
        p = PERSONAS[n]
        out["meta"]["personas"][n] = {
            "email": email_of(n), "level": p["level"], "plan": p["plan"], "seed": p["seed"],
            "expected_sessions": expected, "sync_days": syncs,
            "exercises": [{k: r[k] for k in ("entry_id", "exercise_id", "name", "category", "position", "weight",
                                             "ceiling", "assisted")} for r in plan_rows],
            "weeks": preds, "final_state": final}
        scripts[n] = script
        print(n, "sessions", sum(1 for o in script if o["op"] == "log"), "syncs", syncs)
    os.makedirs(REPORTS, exist_ok=True)
    pj = REPORTS + "/05_predictions.json"
    if os.path.exists(pj):
        old = json.load(open(pj))
        old["meta"]["personas"].update(out["meta"]["personas"])
        out["meta"]["personas"] = old["meta"]["personas"]
    json.dump(out, open(pj, "w"), indent=1)
    sp = SCRATCH + "/05_scripts.json"
    old_s = json.load(open(sp)) if os.path.exists(sp) else {}
    old_s.update(scripts)
    json.dump(old_s, open(sp, "w"))


def cmd_apply(names):
    gs, cur = setup_app()
    from app.platform.db import session_scope
    scripts = json.load(open(SCRATCH + "/05_scripts.json"))
    logfile = SCRATCH + "/05_build_log.json"
    blog = json.load(open(logfile)) if os.path.exists(logfile) else {}
    for n in names:
        uid = user_id(email_of(n))
        results = []
        for o in scripts[n]:
            cur["d"] = date.fromisoformat(o["date"])
            op = o["op"]
            with session_scope() as s:
                if op == "sync":
                    gs.get_plan(s, uid)
                elif op == "pause":
                    gs.start_pause(s, uid, o["reason"])
                elif op == "resume":
                    r = gs.end_pause(s, uid)
                    results.append({"date": o["date"], "op": "resume", "res": r})
                elif op == "water":
                    gs.set_water(s, uid, o["glasses"])
                elif op == "recovery":
                    gs.log_recovery(s, uid, [])
                elif op == "lock":
                    gs.set_locked(s, uid, o["entry_id"], o["locked"])
                elif op == "swap":
                    gs.swap_exercise(s, uid, o["entry_id"], o["new_exercise_id"])
                elif op == "log":
                    sets = [{"reps": r, "weight_kg": w} for r, w in o["sets"]]
                    rec = {"date": o["date"], "ex": o["exercise_id"], "oracle_event": o["oracle_event"]}
                    if o.get("typo"):
                        t = gs.log_sets(s, uid, o["entry_id"], [{"reps": r, "weight_kg": w} for r, w in o["typo"]])
                        rec["typo_result"] = t["progression"]["type"]
                        res = gs.replace_today_sets(s, uid, o["entry_id"], sets)
                    else:
                        res = gs.log_sets(s, uid, o["entry_id"], sets)
                    rec["result"] = res["progression"]["type"]
                    rec["milestone"] = bool(res.get("milestone"))
                    results.append(rec)
        blog[n] = results
        print("applied", n, len(scripts[n]), "ops")
    json.dump(blog, open(logfile, "w"), indent=1, default=str)


if __name__ == "__main__":
    step = sys.argv[1]
    names = sys.argv[2:] or CORE
    steps = {"reset": cmd_reset, "onboard": cmd_onboard, "gen": cmd_gen, "apply": cmd_apply}
    if step == "all":
        for s_ in ("reset", "onboard", "gen", "apply"):
            steps[s_](names)
    else:
        steps[step](names)
