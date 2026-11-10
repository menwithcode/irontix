"""Two months of data for nine kinds of lifter, then check the weekly upgrade against an independent oracle.

The oracle below is written from the rules in API_REFERENCE.md ("How the plan adapts"). It imports nothing from the
app's progression code. History is written with the app's own log functions and a patched "today" (no hand-edited
tables), the first review is triggered through the RUNNING server, and a ninth, random week is added afterwards.
Run from the repo root with FLASK_ENV=development. Users e2e.week.* are kept in the database for inspection.
"""
import csv
import json
import os
import random
import sys
from datetime import date, datetime, timedelta, timezone

import requests

ROOT = "F:/personal_gym_app"
sys.path.insert(0, ROOT)
os.chdir(ROOT)
from dotenv import dotenv_values

for k, v in dotenv_values(".env.dev").items():
    if v is not None:
        os.environ.setdefault(k, v)
os.environ.setdefault("FLASK_ENV", "development")

import logging
logging.disable(logging.CRITICAL)
from sqlalchemy import select

from app import create_app
from app.auth import service as auth
from app.auth.models import User
from app.gym import service as gs
from app.gym.models import GymPlanEntry, GymProfile, GymSetLog, GymWeeklyReview
from app.platform.config import load_config
from app.platform.db import session_scope

sys.path.insert(0, ROOT + "/testing/tools")
from e2e_login import mint

BASE = "http://localhost:5070"
create_app()
EX = {r["exercise_id"]: r for r in csv.DictReader(open(ROOT + "/data/gym/gym_exercises.csv", encoding="utf-8"))}
HISTORY_WEEKS = 8
START = date(2026, 9, 14)                                 # Monday; week 8 ends Sunday 8 Nov 2026
cur = {"d": START}
gs.today_ist = lambda: cur["d"]
DAYS = {"ppl_3day": {0: "push", 2: "pull", 4: "legs"},
        "ppl_6day": {0: "push", 1: "pull", 2: "legs", 3: "push", 4: "pull", 5: "legs"}}
EXPECTED = {"ppl_3day": 1, "ppl_6day": 2}


# ------------------------------------------------------------------ independent oracle (rules text only)
def snap(x):
    return round(x / 2.5) * 2.5


def step_for(w):
    if not w:
        return 5.0
    cap = w * 0.2
    step = 5.0 if 5.0 <= cap else (cap // 2.5) * 2.5
    return max(2.5, step)


class Oracle:
    def __init__(self, ex_id):
        r = EX[ex_id]
        self.id = ex_id
        self.t = 7
        self.w = float(r["start_weight_kg"]) if r["start_weight_kg"] else None
        self.ceiling = float(r["levelup_weight_kg"]) if r["levelup_weight_kg"] else None
        self.awaiting = False
        self.empty_run = 0

    def adapt(self, sets):
        if self.w is None:
            return
        easier = [s for s in sets if s[1] is not None and s[0] >= 7 and s[1] < self.w]
        if len(easier) < 3:
            return
        top = sorted(easier, key=lambda s: -s[1])[:3]
        new_w = snap(min(s[1] for s in top))
        if new_w != self.w:
            self.w, self.t = new_w, max(7, min(13, min(s[0] for s in top)))

    def ease_return(self, pct):
        if self.w is None or self.w == 0:
            return
        new = min(max(0.0, snap(self.w * (1 - pct))), self.w - 2.5)
        self.w, self.t = max(0.0, new), 7

    def week(self, sessions, expected, paused_days_in_week, locked=False):
        done = len(sessions)
        old = (self.t, self.w)

        def ratio(reps, wt):
            f = 1.0 if (not self.w or wt is None) else wt / self.w
            return max(0.0, min(1.2, reps / self.t * f))

        scores = sorted(((sum(ratio(r, w) for r, w in s[:3]) + 0.0) / 3 for s in sessions), reverse=True)
        adherence = sum(scores[:expected]) / expected * 100
        quality = sum(scores[:expected]) / max(1, min(done, expected)) * 100 if done else 0.0
        if locked:
            dec = "locked"
        elif paused_days_in_week >= 4 and done == 0:
            dec, self.empty_run = "paused", 0
        elif done == 0:
            self.empty_run += 1
            if self.empty_run in (2, 4, 8) and self.w:
                self.ease_return(0.10)
                dec = "empty_ease"
            else:
                dec = "empty_hold"
            return dec, adherence, done, old, (self.t, self.w)
        elif quality >= 90 and done >= expected:
            if self.awaiting:
                dec = "hold"
            elif self.t < 13:
                self.t += 1
                dec = "progress"
            else:
                if self.w is not None:
                    self.w += step_for(self.w)
                self.t = 7
                dec = "progress"
                if self.ceiling is not None and self.w is not None and self.w >= self.ceiling:
                    self.awaiting = True
        elif quality >= 60:
            dec = "hold"
        elif self.t > 7:
            self.t, dec = max(7, self.t - 2), "ease_back"
        elif self.w:
            self.w, dec = max(0.0, self.w - step_for(self.w)), "ease_back"
        else:
            dec = "hold"
        if dec != "empty_hold":
            self.empty_run = 0 if not dec.startswith("empty") else self.empty_run
        return dec, adherence, done, old, (self.t, self.w)


# ------------------------------------------------------------------ the nine kinds of lifter
PERSONAS = [
    ("consistent3", "medium", "ppl_3day"), ("consistent6", "hard", "ppl_6day"), ("skipper3", "easy", "ppl_3day"),
    ("skipper6", "medium", "ppl_6day"), ("struggler", "medium", "ppl_3day"), ("injured", "hard", "ppl_3day"),
    ("break", "pro", "ppl_3day"), ("comeback", "medium", "ppl_3day"), ("erratic", "easy", "ppl_6day"),
]


def behave(name, week, nth, st, init_w, rng):
    """Sets for one exercise in one session, or None to skip. st is the oracle's current state."""
    t, w = st.t, st.w
    full = [(t, w)] * 3
    if name in ("consistent3", "consistent6"):
        return full
    if name == "skipper3":
        return None if week in (2, 5) else full
    if name == "skipper6":
        return None if (nth > 0 or week == 4) else full
    if name == "struggler":
        return [(max(1, t // 2), w)] * 3 if week in (2, 3) else full
    if name == "injured":
        return [(max(7, t), snap(init_w - 5) if init_w and init_w > 5 else init_w)] * 3 if week >= 2 else full
    if name == "break":
        return full
    if name == "comeback":
        return None if 2 <= week <= 5 else full
    if name == "erratic":
        if rng.random() < 0.25:
            return None
        sets = [(max(1, t + rng.choice([-3, -2, -1, 0, 0, 0, 1])), w if (not w or rng.random() > 0.1) else max(0.0, snap(w - 2.5))) for _ in range(3)]
        if rng.random() < 0.1:
            sets.append(sets[-1])
        return sets
    raise ValueError(name)


def new_random_week(rng_seed):
    return random.Random(rng_seed)


def seed_persona(name, level, plan):
    email = f"e2e.week.{name}@example.com"
    with session_scope() as s:
        for old in s.scalars(select(User).where(User.email == email)).all():
            auth.delete_account(s, load_config(), old.id, confirm="DELETE")
    tok = mint(email)
    uid = tok["user_id"]
    cur["d"] = date(2026, 11, 9)
    with session_scope() as s:
        gs.onboard(s, uid, age=30, level=level, plan_code=plan)
        s.get(GymProfile, uid).onboarded_at = datetime(2026, 9, 14, 6, tzinfo=timezone.utc)
        for e in s.scalars(select(GymPlanEntry).where(GymPlanEntry.user_id == uid)).all():
            e.added_week, e.last_review_week = START - timedelta(days=7), START
        entries = {c: [] for c in ("push", "pull", "legs")}
        for e in s.scalars(select(GymPlanEntry).where(GymPlanEntry.user_id == uid).order_by(GymPlanEntry.day_category, GymPlanEntry.position)).all():
            entries[e.day_category].append((e.id, e.exercise_id))
    return tok, uid, entries


def log_session(uid, entry_id, sets):
    with session_scope() as s:
        out = gs.log_sets(s, uid, entry_id, [{"reps": r, "weight_kg": w} for r, w in sets])
        assert out.get("status") == "saved", ("the persona hit the weight check", sets, out)


def run_persona(name, level, plan):
    tok, uid, entries = seed_persona(name, level, plan)
    rng = random.Random(abs(hash(name)) % 1000 if False else sum(map(ord, name)))
    oracles = {eid: Oracle(exid) for cat in entries.values() for eid, exid in cat}
    init_w = {eid: o.w for eid, o in oracles.items()}
    exp = EXPECTED[plan]
    log_of: dict[tuple, list] = {}
    expected_rows = {}
    pause_weeks = range(3, 6) if name == "break" else range(0)
    for week in range(HISTORY_WEEKS):
        monday = START + timedelta(days=7 * week)
        if name == "break" and week == 3:
            cur["d"] = monday
            with session_scope() as s:
                gs.start_pause(s, uid, "injured")
        if name == "break" and week == 6:
            cur["d"] = monday
            with session_scope() as s:
                gs.end_pause(s, uid)
            for o in oracles.values():
                o.ease_return(0.10)
        cur["d"] = monday
        with session_scope() as s_:
            gs.get_plan(s_, uid)                                    # the user opens the app on Monday: last week is closed first
        week_sessions = {eid: [] for eid in oracles}
        nth_push = 0
        for offset, cat in DAYS[plan].items():
            cur["d"] = monday + timedelta(days=offset)
            if week in pause_weeks:
                continue
            for eid, _ in entries[cat]:
                o = oracles[eid]
                sets = behave(name, week, nth_push if cat == "push" else 0, o, init_w[eid], rng)
                if sets is None:
                    continue
                log_session(uid, eid, sets)
                o.adapt(sets)
                week_sessions[eid].append(sets)
            if cat == "push":
                nth_push += 1
        for eid, o in oracles.items():
            paused_in_week = 7 if week in pause_weeks else 0
            expected_rows[(eid, week)] = o.week(week_sessions[eid], exp, paused_in_week)
    return tok, uid, entries, oracles, expected_rows, init_w


def compare(tok, uid, entries, oracles, expected_rows, weeks, label):
    h = {"Authorization": f"Bearer {tok['access_token']}", "X-Device-Id": tok["device_id"]}
    requests.get(BASE + "/v1/gym/plan", headers=h).raise_for_status()       # triggers the weekly review on the server
    wk = requests.get(BASE + "/v1/gym/weekly?weeks=12", headers=h).json()["weeks"]
    actual = {}
    for w in wk:
        for it in w["items"]:
            actual[(it["exercise_id"], w["week_start"])] = it
    out, bad = [], []
    by_entry = {eid: exid for cat in entries.values() for eid, exid in cat}
    for (eid, week), (dec, adh, done, old, new) in expected_rows.items():
        key = (by_entry[eid], (START + timedelta(days=7 * week)).isoformat())
        a = actual.get(key)
        ok = a is not None and a["decision"] == dec and (a["new_target_reps"], a["new_weight_kg"]) == (new[0], new[1] if new[1] is None else float(new[1]))
        out.append((eid, week, dec, a["decision"] if a else None, ok))
        if not ok:
            bad.append({"exercise": EX[by_entry[eid]]["name"], "week": week + 1, "expected": [dec, new[0], new[1]],
                        "actual": None if not a else [a["decision"], a["new_target_reps"], a["new_weight_kg"]],
                        "sessions": done, "adherence_pct": round(adh, 1), "reason": None if not a else a["reason"]})
    return out, bad, wk, h


def main():
    summary, all_bad, notes = {}, {}, []
    for name, level, plan in PERSONAS:
        tok, uid, entries, oracles, expected_rows, init_w = run_persona(name, level, plan)
        cur["d"] = date(2026, 11, 9)
        out, bad, wk, h = compare(tok, uid, entries, oracles, expected_rows, HISTORY_WEEKS, name)
        total = len(out)
        decisions = {}
        for _, _, d, _, _ in out:
            decisions[d] = decisions.get(d, 0) + 1

        # screens must agree with each other
        dash = requests.get(BASE + "/v1/gym/dashboard", headers=h).json()
        hist = requests.get(BASE + "/v1/gym/history?days=100", headers=h).json()["days"]
        sets_history = sum(len(e["sets"]) for d in hist for e in d["exercises"])
        sets_heat = sum(c["sets"] for c in dash["heatmap"])
        cross = {"heatmap_sets": sets_heat, "history_sets": sets_history, "match": sets_heat == sets_history,
                 "streak": dash["streak"], "records": len(dash["personal_records"])}
        # a ninth, random week
        rng9 = random.Random(900 + sum(map(ord, name)))
        monday9 = START + timedelta(days=7 * HISTORY_WEEKS)
        week9 = {eid: [] for eid in oracles}
        n9 = 0
        for offset, cat in DAYS[plan].items():
            cur["d"] = monday9 + timedelta(days=offset)
            for eid, _ in entries[cat]:
                o = oracles[eid]
                if rng9.random() < 0.2:
                    continue
                f = rng9.choice([1.0, 1.0, 1.0, 0.5, 0.0])
                reps_delta = rng9.choice([0, 0, -1, 1])
                sets = [(max(1, round(o.t * f) + reps_delta if f else o.t), o.w)] * 3
                log_session(uid, eid, sets)
                o.adapt(sets)
                week9[eid].append(sets)
        nine = {eid: o.week(week9[eid], EXPECTED[plan], 0) for eid, o in oracles.items()}
        cur["d"] = monday9 + timedelta(days=7)
        with session_scope() as s:
            gs.run_weekly_review(s, uid, on=cur["d"])
        mism9 = []
        with session_scope() as s:
            rows = {r.exercise_id: r for r in s.scalars(select(GymWeeklyReview).where(GymWeeklyReview.user_id == uid, GymWeeklyReview.week_start == monday9))}
            by_entry = {eid: exid for cat in entries.values() for eid, exid in cat}
            for eid, (dec, adh, done, old, new) in nine.items():
                r = rows.get(by_entry[eid])
                got = None if r is None else (r.decision, r.new_target_reps, None if r.new_weight_kg is None else float(r.new_weight_kg))
                want = (dec, new[0], new[1])
                if got != want:
                    mism9.append({"exercise": EX[by_entry[eid]]["name"], "expected": list(want), "actual": got})
        # the server must not have reviewed week 9 early (the real week is not over)
        early = [w for w in requests.get(BASE + "/v1/gym/weekly?weeks=12", headers=h).json()["weeks"] if w["week_start"] == monday9.isoformat()]
        cur["d"] = date(2026, 11, 9)
        summary[name] = {"level": level, "plan": plan, "exercises": len(oracles), "history_checks": total,
                         "history_pass": sum(1 for x in out if x[4]), "decisions": decisions, "cross_screen": cross,
                         "week9_checks": len(nine), "week9_pass": len(nine) - len(mism9),
                         "week9_reviewed_early_on_server": bool(early)}
        all_bad[name] = {"history": bad[:12], "week9": mism9[:12]}
    json.dump({"summary": summary, "mismatches": all_bad}, open(ROOT + "/testing/reports/05_weekly_results.json", "w"), indent=1, default=str)
    print(json.dumps(summary, indent=1, default=str))
    print("MISMATCHES:", {k: (len(v["history"]), len(v["week9"])) for k, v in all_bad.items()})


if __name__ == "__main__":
    main()
