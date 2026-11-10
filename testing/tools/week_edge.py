"""Edge cases for the weekly upgrade (step 6). Results go to testing/scratch/05_edge_results.json.

    python testing/tools/week_edge.py concurrent   # two accounts with a review due, hit by parallel requests
    python testing/tools/week_edge.py clock        # the IST day rolls over at midnight (patched datetime clock)
    python testing/tools/week_edge.py post         # onboarding through the real POST route: first week not judged
    python testing/tools/week_edge.py milestone    # ceiling reached by a weekly move up, then week 9
"""
from __future__ import annotations

import json
import os
import sys
import threading
from collections import Counter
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
import week_check as wc  # noqa: E402
import week_oracle as wo  # noqa: E402

RES = wb.SCRATCH + "/05_edge_results.json"


def save(key, val):
    d = json.load(open(RES)) if os.path.exists(RES) else {}
    d[key] = val
    json.dump(d, open(RES, "w"), indent=1, default=str)


def fan_out(client, paths):
    """Fire all requests at the same instant with a barrier. Returns [(path, status, body)]."""
    bar = threading.Barrier(len(paths))
    out = [None] * len(paths)

    def work(i, path):
        import requests
        h = client.h()
        h["X-Forwarded-For"] = f"10.88.{i}.{(hash(path) % 200) + 10}"
        bar.wait()
        t0 = datetime.now()
        r = requests.get(wc.BASE + path, headers=h, timeout=120)
        try:
            body = r.json()
        except Exception:
            body = {"_raw": r.text[:200]}
        out[i] = (path, r.status_code, body, round((datetime.now() - t0).total_seconds(), 2))

    th = [threading.Thread(target=work, args=(i, p)) for i, p in enumerate(paths)]
    [t.start() for t in th]
    [t.join() for t in th]
    return out


def cmd_concurrent():
    wb.setup_app()
    pred = json.load(open(wb.REPORTS + "/05_predictions.json"))
    start = pred["meta"]["start_monday"]
    res = {}
    for name, paths in (("edge_concurrent", ["/v1/gym/plan"] * 8),
                        ("edge_concurrent2", ["/v1/gym/plan", "/v1/gym/today", "/v1/gym/weekly", "/v1/gym/analysis",
                                              "/v1/gym/plan", "/v1/gym/today", "/v1/gym/weekly", "/v1/gym/plan"])):
        meta = pred["meta"]["personas"][name]
        meta["_start"] = start
        c = wc.Client(meta["email"])
        before = wc.db_snapshot(c.uid)
        out = fan_out(c, paths)
        after = wc.db_snapshot(c.uid)
        st, weekly = c.get("/v1/gym/weekly")
        rows, extra = wc.compare_weekly(meta, weekly)
        # duplicate rows per (week, exercise)?
        from sqlalchemy import func, select
        from app.gym.models import GymWeeklyReview
        from app.platform.db import session_scope
        with session_scope() as s:
            dup = s.execute(select(GymWeeklyReview.week_start, GymWeeklyReview.exercise_id, func.count()).where(
                GymWeeklyReview.user_id == c.uid).group_by(GymWeeklyReview.week_start, GymWeeklyReview.exercise_id).having(
                func.count() > 1)).all()
        plans = [b for p, s_, b, t in out if p == "/v1/gym/plan" and s_ == 200]
        same_plan = all(json.dumps(p_["days"], sort_keys=True) == json.dumps(plans[0]["days"], sort_keys=True) for p_ in plans)
        st2, plan = c.get("/v1/gym/plan")
        fin_ok = all(
            (lambda o: o and e["target_reps"] == o["target"] and wc.same(e["working_weight_kg"], o["weight"]))(
                meta["final_state"].get(e["exercise"]["exercise_id"])) for cat in plan["days"].values() for e in cat)
        res[name] = {"statuses": Counter(s_ for _, s_, _, _ in out), "timings_s": [t for *_, t in out],
                     "rows_before": before["review_rows"], "rows_after": after["review_rows"],
                     "dup_rows": len(dup), "chain_pass": sum(1 for r in rows if r["pass"]), "chain_total": len(rows),
                     "extra_rows": len(extra), "all_plans_identical": same_plan, "final_state_matches_oracle": fin_ok,
                     "last_review_week": after["last_review_week"], "paths": paths,
                     "error_bodies": [b for _, s_, b, _ in out if s_ != 200][:3]}
        print(name, res[name])
    save("concurrent", res)


def cmd_clock():
    """Real today_ist() under a fake clock; only the datetime class is replaced."""
    from app import create_app
    import logging
    create_app()
    logging.disable(logging.WARNING)
    from sqlalchemy import select
    from app.gym import service as gs
    from app.gym.models import GymProfile, GymSetLog
    from app.platform.db import session_scope
    import subprocess
    real_dt, real_today, real_now = gs.datetime, gs.today_ist, gs._now
    last_sun = wb.THIS_MON - timedelta(days=1)

    def fake(utc_dt):
        class FakeDT(real_dt):
            @classmethod
            def now(cls, tz=None):
                return utc_dt.astimezone(tz) if tz else utc_dt
        return FakeDT
    cases = []
    for label, utc in (("Sunday 23:55 IST", datetime.combine(last_sun, time(18, 25), tzinfo=timezone.utc)),
                       ("Sunday 23:59:59 IST", datetime.combine(last_sun, time(18, 29, 59), tzinfo=timezone.utc)),
                       ("Monday 00:00:00 IST", datetime.combine(last_sun, time(18, 30), tzinfo=timezone.utc)),
                       ("Monday 00:05 IST", datetime.combine(last_sun, time(18, 35), tzinfo=timezone.utc))):
        gs.datetime = fake(utc)
        cases.append({"case": label, "utc": utc.isoformat(), "today_ist": str(gs.today_ist()),
                      "week_start": str(gs._week_start(gs.today_ist()))})
    gs.datetime = real_dt
    em = "e2e.week.edge_tz@example.com"
    out = subprocess.run([sys.executable, ROOT + "/testing/tools/e2e_login.py", em], capture_output=True, text=True,
                         env={**os.environ, "FLASK_ENV": "development"})
    uid = json.loads(out.stdout)["user_id"]
    with session_scope() as s:
        p = s.get(GymProfile, uid)
        if p is None or p.onboarded_at is None:
            gs.today_ist = lambda: wb.START
            gs._now = lambda: datetime.combine(wb.START, time(6, 0), tzinfo=timezone.utc)
            gs.onboard(s, uid, age=30, level="medium", plan_code="ppl_3day")
            gs.today_ist, gs._now = real_today, real_now
    rows = wb.load_plan(uid)
    first = [r for r in rows if r["category"] == "push"][0]
    results = {}
    for label, utc in (("Sunday 23:55 IST", datetime.combine(last_sun, time(18, 25), tzinfo=timezone.utc)),
                       ("Monday 00:05 IST", datetime.combine(last_sun, time(18, 35), tzinfo=timezone.utc))):
        gs.datetime = fake(utc)
        with session_scope() as s:
            r = gs.log_sets(s, uid, first["entry_id"], [{"reps": 7, "weight_kg": first["weight"]}] * 3)
        results[label] = r["progression"]["type"]
    gs.datetime = real_dt
    with session_scope() as s:
        days = sorted({str(d) for d in s.scalars(select(GymSetLog.logged_on).where(GymSetLog.user_id == uid))})
    cl = wc.Client(em)
    st, plan = cl.get("/v1/gym/plan")
    st2, weekly = cl.get("/v1/gym/weekly")
    wk_rows = [(w["week_start"], i["decision"], i["sessions_done"]) for w in weekly["weeks"] for i in w["items"]
               if i["exercise_id"] == first["exercise_id"]]
    this_week = [e for c_ in plan["days"].values() for e in c_ if e["exercise"]["exercise_id"] == first["exercise_id"]][0]["week"]
    res = {"clock_cases": cases, "logged_days": days, "weekly_rows_for_exercise": sorted(wk_rows),
           "plan_week_progress_now": this_week, "log_results": results, "last_sunday": str(last_sun)}
    print(json.dumps(res, indent=1))
    save("clock", res)


def cmd_post():
    """Onboarding through the real route; the first week must not be judged and nothing may be reviewed."""
    wb.setup_app()
    import subprocess
    em = "e2e.week.edge_post@example.com"
    from sqlalchemy import select
    from app.auth import service as auth
    from app.auth.models import User
    from app.platform.config import load_config
    from app.platform.db import session_scope
    with session_scope() as s:
        u = s.scalar(select(User).where(User.email == em))
        if u:
            auth.delete_account(s, load_config(), u.id, confirm="DELETE")
    c = wc.Client(em)
    st, ob = c.req("POST", "/v1/gym/onboarding", json={"age": 30, "level": "medium", "plan_code": "ppl_3day"})
    st1, plan = c.get("/v1/gym/plan")
    e = plan["days"]["push"][0]
    st2, lg = c.req("POST", f"/v1/gym/plan/{e['entry_id']}/log",
                    json={"sets": [{"reps": 7, "weight_kg": e["working_weight_kg"]}] * 3})
    st3, weekly = c.get("/v1/gym/weekly")
    from app.gym.models import GymPlanEntry
    with session_scope() as s:
        rows = s.execute(select(GymPlanEntry.added_week, GymPlanEntry.last_review_week).where(GymPlanEntry.user_id == c.uid)).all()
    res = {"onboarding_status": st, "plan_status": st1, "log_status": st2, "log_progression": lg.get("progression"),
           "weekly": weekly, "added_week": str(rows[0][0]), "last_review_week": str(rows[0][1]),
           "this_monday": wb.THIS_MON.isoformat()}
    print(json.dumps(res, indent=1)[:900])
    save("post_onboarding", res)


def cmd_milestone():
    gs, cur = wb.setup_app()
    from app.platform.db import session_scope
    pred = json.load(open(wb.REPORTS + "/05_predictions.json"))["meta"]
    start = pred["start_monday"]
    res = {}
    import week_phase2 as p2
    for name, dismiss in (("edge_milestone", False), ("edge_swaplock", True)):
        meta = pred["personas"][name]
        c = wc.Client(meta["email"])
        st, plan = c.get("/v1/gym/plan")
        ex = [e for cat in plan["days"].values() for e in cat if e["ceiling"]["awaiting_choice"]]
        r = {"awaiting_exercises": [e["exercise"]["name"] for e in ex]}
        if not ex:
            res[name] = r
            continue
        e = ex[0]
        st_m, ms = c.get(f"/v1/gym/plan/{e['entry_id']}/milestone")
        r["milestone_status"], r["milestone_msg"] = st_m, (ms.get("message"), ms.get("type"), ms.get("next_level"), len(ms.get("suggestions", [])))
        # log at the ceiling through the real route (real today)
        st_l, lg = c.req("POST", f"/v1/gym/plan/{e['entry_id']}/log", json={"sets": [{"reps": 7, "weight_kg": e["working_weight_kg"]}] * 3})
        r["log_progression_while_awaiting"] = (lg.get("progression") or {}).get("type"), bool(lg.get("milestone"))
        if dismiss:
            st_c, cont = c.req("POST", f"/v1/gym/plan/{e['entry_id']}/continue")
            r["continue_status"] = st_c
        # week 9 in process: every exercise at its plan values, 3 sessions; then the review for it
        st_state = p2.app_state(c.uid)
        exs = {}
        by_cat = {k: [] for k in wb.ROT}
        for x in st_state["entries"]:
            o = wo.Ex(x["exercise_id"], x["name"], x["category"], x["weight"], x["ceiling"], x["assisted"], sets=x["sets"],
                      target=x["target"], added_week=wb.THIS_MON - timedelta(days=7), entry_id=x["entry_id"])
            o.awaiting, o.dismissed, o.locked, o.empty_run = x["awaiting"], x["dismissed"], x["locked"], x["empty_run"]
            exs[o.exercise_id] = o
            by_cat[o.category].append(o)
        last_cat = st_state["last_cat"]
        for d in (0, 2, 4):
            day = wb.THIS_MON + timedelta(days=d)
            cat = wb.ROT[(wb.ROT.index(last_cat) + 1) % 3] if last_cat else "push"
            cur["d"] = day
            for o in by_cat[cat]:
                sets = [(o.target, o.weight)] * o.sets
                with session_scope() as s:
                    gs.log_sets(s, c.uid, o.entry_id, [{"reps": a, "weight_kg": b} for a, b in sets])
                o.on_log(sets)
                o.logs[day] = sets
            last_cat = cat
        rows = {x: o.close_week(wb.THIS_MON, 1, set()) for x, o in exs.items()}
        cur["d"] = wb.THIS_MON + timedelta(days=7)
        with session_scope() as s:
            gs.run_weekly_review(s, c.uid, on=wb.THIS_MON + timedelta(days=7))
        st_w, weekly = c.get("/v1/gym/weekly")
        wk = [w for w in weekly["weeks"] if w["week_start"] == wb.THIS_MON.isoformat()]
        items = {i["exercise_id"]: i for i in wk[0]["items"]} if wk else {}
        mism = []
        for x, p in rows.items():
            a = items.get(x)
            if a is None or a["decision"] != p["decision"] or a["new_target_reps"] != p["new_target"] or not wc.same(a["new_weight_kg"], p["new_weight"]):
                mism.append((p["name"], p["decision"], a and a["decision"]))
        r["week9_rows"] = len(items)
        r["week9_mismatches"] = mism
        r["milestone_exercise_week9"] = {k: items[e["exercise"]["exercise_id"]][k] for k in ("decision", "reason", "old_target_reps", "new_target_reps")}
        st_p, plan2 = c.get("/v1/gym/plan")
        st_p2, plan3 = c.get("/v1/gym/plan")
        r["plan_stable_after_second_read"] = json.dumps(plan2["days"], sort_keys=True) == json.dumps(plan3["days"], sort_keys=True)
        res[name] = r
        print(name, json.dumps(r, indent=1))
    save("milestone", res)


if __name__ == "__main__":
    {"concurrent": cmd_concurrent, "clock": cmd_clock, "post": cmd_post, "milestone": cmd_milestone}[sys.argv[1]]()
