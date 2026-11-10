"""Phase 1/2 checker: calls the RUNNING server (http://localhost:5070, real date) as each persona, compares the
weekly decisions with 05_predictions.json (oracle) and checks that the screens agree with each other.

    python testing/tools/week_check.py phase1        # first review through the server + cross-screen checks
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

import requests

ROOT = "F:/personal_gym_app"
sys.path.insert(0, ROOT + "/testing/tools")
import week_oracle as wo  # noqa: E402

BASE = "http://localhost:5070"
IST = timezone(timedelta(hours=5, minutes=30))
SCRATCH = ROOT + "/testing/scratch"
REPORTS = ROOT + "/testing/reports"
os.makedirs(SCRATCH, exist_ok=True)
# days of each week that the persona's pause covered (week number -> days), for the one-step oracle
PAUSED_N = {"break": {3: 5, 4: 7, 5: 7, 6: 2}}
_ip = [40]


def login(email):
    env = {**os.environ, "FLASK_ENV": "development"}
    out = subprocess.run([sys.executable, ROOT + "/testing/tools/e2e_login.py", email], capture_output=True, text=True,
                         env=env, cwd=ROOT)
    return json.loads(out.stdout)


class Client:
    def __init__(self, email):
        self.email = email
        t = login(email)
        self.uid, self.device, self.tok = t["user_id"], t["device_id"], t["access_token"]
        _ip[0] += 1
        self.ip = f"10.77.{_ip[0]}.{(hash(email) % 200) + 10}"
        self.calls = []

    def h(self):
        return {"Authorization": f"Bearer {self.tok}", "X-Device-Id": self.device, "X-Forwarded-For": self.ip,
                "Content-Type": "application/json"}

    def req(self, method, path, **kw):
        r = requests.request(method, BASE + path, headers=self.h(), timeout=60, **kw)
        self.calls.append((method, path, r.status_code))
        try:
            body = r.json()
        except Exception:
            body = {"_raw": r.text[:300]}
        return r.status_code, body

    def get(self, path):
        return self.req("GET", path)


def monday(d):
    return d - timedelta(days=d.weekday())


def week_of(d: date):
    return monday(d)


def logs_by_exercise(history):
    """history -> {exercise_id: {date: [(reps, weight)]}}"""
    out = defaultdict(dict)
    for day in history["days"]:
        if day["kind"] != "lift":
            continue
        d = date.fromisoformat(day["date"])
        for e in day["exercises"]:
            out[e["exercise_id"]][d] = [(s["reps"], s["weight_kg"]) for s in sorted(e["sets"], key=lambda s: s["set_number"])]
    return out


def same(a, b, tol=1e-6):
    if a is None or b is None:
        return a is None and b is None
    return abs(float(a) - float(b)) <= tol


def compare_weekly(persona_meta, weekly, weeks_filter=None):
    """chain comparison between predictions and /weekly rows. Returns list of per-(week, exercise) result dicts."""
    pred = persona_meta["weeks"]
    actual = {}
    for wk in weekly["weeks"]:
        for it in wk["items"]:
            actual[(wk["week_start"], it["exercise_id"])] = it
    results, seen = [], set()
    for w, rows in pred.items():
        for xid, p in rows.items():
            if weeks_filter and int(w) not in weeks_filter:
                continue
            a = actual.get((p["week_start"], xid))
            seen.add((p["week_start"], xid))
            if a is None:
                results.append({"week": int(w), "ex": xid, "name": p["name"], "pass": False, "why": "no actual row", "pred": p, "act": None})
                continue
            bad = []
            if a["decision"] != p["decision"]:
                bad.append(f"decision {a['decision']} vs predicted {p['decision']}")
            if a["sessions_done"] != p["sessions_done"] or a["sessions_expected"] != p["sessions_expected"]:
                bad.append(f"sessions {a['sessions_done']}/{a['sessions_expected']} vs {p['sessions_done']}/{p['sessions_expected']}")
            if a["old_target_reps"] != p["old_target"] or a["new_target_reps"] != p["new_target"]:
                bad.append(f"target {a['old_target_reps']}->{a['new_target_reps']} vs {p['old_target']}->{p['new_target']}")
            if not same(a["old_weight_kg"], p["old_weight"]) or not same(a["new_weight_kg"], p["new_weight"]):
                bad.append(f"weight {a['old_weight_kg']}->{a['new_weight_kg']} vs {p['old_weight']}->{p['new_weight']}")
            adh = abs(float(a["adherence_pct"]) - p["adherence_pct"]) <= 0.2
            results.append({"week": int(w), "ex": xid, "name": p["name"], "pass": not bad, "why": "; ".join(bad),
                            "adh_ok": adh, "pred": p, "act": a})
    extra = [k for k in actual if k not in seen]
    return results, extra


def one_step(persona, persona_meta, weekly, history, only_failed=None):
    """Re-predict each app row from the APP's own pre-week state and the logs in /history."""
    logs = logs_by_exercise(history)
    ex_meta = {e["exercise_id"]: e for e in persona_meta["exercises"]}
    by_ex = defaultdict(list)
    for wk in sorted(weekly["weeks"], key=lambda x: x["week_start"]):
        for it in wk["items"]:
            by_ex[it["exercise_id"]].append((wk["week_start"], it))
    out = []
    for xid, rows in by_ex.items():
        m = ex_meta.get(xid)
        if m is None:
            continue
        empty_run, awaiting = 0, False
        for ws, it in rows:
            d0 = date.fromisoformat(ws)
            sessions = [s for d, s in sorted(logs.get(xid, {}).items()) if d0 <= d <= d0 + timedelta(days=6)]
            wk_no = (d0 - date.fromisoformat(persona_meta["_start"])).days // 7 + 1
            p = wo.predict_week_decision_given(
                it["old_target_reps"], it["old_weight_kg"], sessions, it["sessions_expected"], ceiling=m["ceiling"],
                assisted=m["assisted"], awaiting=awaiting, empty_run_before=empty_run,
                paused_n=PAUSED_N.get(persona, {}).get(wk_no, 0))
            ok = (p["decision"] == it["decision"] and p["new_target"] == it["new_target_reps"] and
                  same(p["new_weight"], it["new_weight_kg"]) and p["sessions_done"] == it["sessions_done"])
            out.append({"week": wk_no, "ex": xid, "name": it["name"], "pass": ok, "app": it, "oracle": p})
            empty_run = empty_run + 1 if it["decision"].startswith("empty") else 0
            awaiting = awaiting or "Milestone reached" in (it["reason"] or "")
    return out


# ---------------------------------------------------------------------------------------------------------
def streak_from_heatmap(plan_code, heatmap, start_day, today, paused_days):
    cells = {c["date"]: c for c in heatmap}

    def active(d):
        c = cells.get(d.isoformat())
        return bool(c and (c["sets"] > 0 or c["recovery"]))

    if plan_code == "ppl_6day":
        def ok(d):
            return active(d) or d in paused_days or d.weekday() == 6
        end = today if ok(today) else today - timedelta(days=1)
        cur, d = 0, end
        while d >= start_day and ok(d):
            cur += 1
            d -= timedelta(days=1)
        best = run = 0
        d = start_day
        while d <= end:
            run = run + 1 if ok(d) else 0
            best = max(best, run)
            d += timedelta(days=1)
        return {"current": cur, "best": max(best, cur)}
    planned = 3
    per_week = defaultdict(int)
    d = start_day
    while d <= today:
        if active(d):
            per_week[monday(d)] += 1
        d += timedelta(days=1)

    def ok(w):
        return per_week.get(w, 0) >= planned or any(w + timedelta(days=i) in paused_days for i in range(7))
    this_w = monday(today)
    w = this_w if ok(this_w) else this_w - timedelta(days=7)
    cur = 0
    while w >= monday(start_day) and ok(w):
        cur += 1
        w -= timedelta(days=7)
    best = run = 0
    w = monday(start_day)
    while w <= this_w:
        run = run + 1 if ok(w) else 0
        best = max(best, run)
        w += timedelta(days=7)
    return {"current": cur, "best": max(best, cur)}


def est(weight, reps):
    w = float(weight or 0)
    return float(reps) if w <= 0 else w * (1 + reps / 30)


def records_from_history(history):
    best = {}
    for day in sorted(history["days"], key=lambda x: x["date"]):
        if day["kind"] != "lift":
            continue
        for e in day["exercises"]:
            for s in e["sets"]:
                sc = est(s["weight_kg"], s["reps"])
                cur = best.get(e["exercise_id"])
                if cur is None or sc > cur[0] + 1e-9:
                    best[e["exercise_id"]] = (sc, s["weight_kg"], s["reps"], day["date"], e["name"])
    return best


def trend_status(history, ex_id, today):
    """Documented rule: sessions' best strength value; last up to 6; recent 2 (or 1) vs earlier; +/-3%."""
    days = {}
    for day in history["days"]:
        if day["kind"] != "lift":
            continue
        for e in day["exercises"]:
            if e["exercise_id"] == ex_id:
                days[day["date"]] = max(est(s["weight_kg"], s["reps"]) for s in e["sets"])
    vals = [v for _, v in sorted(days.items())][-6:]
    if len(vals) < 2:
        return "new", None, len(days)
    k = 2 if len(vals) >= 4 else 1
    recent = sum(vals[-k:]) / k
    earlier = sum(vals[:-k]) / len(vals[:-k])
    ch = (recent - earlier) / earlier * 100 if earlier else 0.0
    return ("growth" if ch >= 3 else "decline" if ch <= -3 else "normal"), ch, len(days)


def period_status(recent, prev, thr=5.0):
    if recent == 0 and prev == 0:
        return "new"
    if prev == 0:
        return "growth"
    ch = (recent - prev) / prev * 100
    return "growth" if ch >= thr else "decline" if ch <= -thr else "normal"


def screens(c: Client, persona, meta, today, paused_days):
    """Read every screen and cross-check. Returns (findings list, data dict)."""
    f = []
    plan_code = meta["plan"]
    st, plan = c.get("/v1/gym/plan")
    st1, weekly = c.get("/v1/gym/weekly")
    st2, tod = c.get("/v1/gym/today")
    st3, dash = c.get("/v1/gym/dashboard")
    st4, ana = c.get("/v1/gym/analysis")
    st5, stk = c.get("/v1/gym/streak")
    st6, rec = c.get("/v1/gym/records")
    st7, hist = c.get("/v1/gym/history?days=120")
    st8, water = c.get("/v1/gym/water")
    codes = [st, st1, st2, st3, st4, st5, st6, st7, st8]
    if any(x != 200 for x in codes):
        f.append(("S1", f"{persona}: an endpoint failed {codes}"))
        return f, {}
    start_day = date.fromisoformat(meta["_start"])
    # --- heat map vs history
    sets_hist = defaultdict(int)
    rec_days = set()
    for day in hist["days"]:
        if day["kind"] == "lift":
            sets_hist[day["date"]] = sum(len(e["sets"]) for e in day["exercises"])
        else:
            rec_days.add(day["date"])
    heat_bad = [c_["date"] for c_ in dash["heatmap"] if c_["sets"] != sets_hist.get(c_["date"], 0) or
                c_["recovery"] != (c_["date"] in rec_days)]
    if heat_bad:
        f.append(("S2", f"{persona}: heat map disagrees with history on {len(heat_bad)} days, e.g. {heat_bad[:3]}"))
    # --- streak
    mine = streak_from_heatmap(plan_code, dash["heatmap"], start_day, today, paused_days)
    for label, s in (("streak", stk), ("dashboard.streak", dash["streak"])):
        if s["current"] != mine["current"] or s["best"] != mine["best"]:
            f.append(("S2", f"{persona}: {label} {s['current']}/{s['best']} but heat map implies {mine['current']}/{mine['best']}"))
    if stk != dash["streak"]:
        f.append(("S2", f"{persona}: /streak and /dashboard streak differ: {stk} vs {dash['streak']}"))
    if dash["days_using_app"] != (today - start_day).days + 1:
        f.append(("S3", f"{persona}: days_using_app {dash['days_using_app']} vs {(today - start_day).days + 1}"))
    # --- records
    best = records_from_history(hist)
    rec_map = {r["exercise_id"]: r for r in rec["records"]}
    for xid, (sc, w, reps, d, name) in best.items():
        r = rec_map.get(xid)
        if r is None:
            f.append(("S2", f"{persona}: no record for {name}"))
        elif not (same(r["weight_kg"], w) and r["reps"] == reps and r["date"] == d):
            f.append(("S3", f"{persona}: record {name} is {r['weight_kg']}x{r['reps']} on {r['date']} but history best is {w}x{reps} on {d}"))
    if len(rec_map) != len(best):
        f.append(("S3", f"{persona}: {len(rec_map)} records vs {len(best)} exercises in history"))
    if dash["personal_records"] != rec["records"][:10]:
        f.append(("S3", f"{persona}: dashboard personal_records differ from the first 10 of /records"))
    # --- analysis vs history trend
    for it in ana["exercises"]:
        status, ch, n = trend_status(hist, it["exercise_id"], today)
        if it["status"] != status or it["sessions"] != n:
            f.append(("S3", f"{persona}: analysis {it['name']} {it['status']} ({it['change_pct']}, {it['sessions']} sessions) vs trend rule {status} ({None if ch is None else round(ch, 1)}, {n})"))
    lift_days = sorted(d for d, n in sets_hist.items() if n)
    ld = [date.fromisoformat(x) for x in lift_days]
    rf, pf = today - timedelta(days=27), today - timedelta(days=55)
    recent_n = sum(1 for d in ld if d >= rf)
    prev_n = sum(1 for d in ld if pf <= d < rf)
    if ana["consistency"]["status"] != period_status(recent_n, prev_n):
        f.append(("S3", f"{persona}: consistency {ana['consistency']} vs workouts {recent_n} vs {prev_n}"))
    vol_r = vol_p = 0.0
    for day in hist["days"]:
        if day["kind"] != "lift":
            continue
        d = date.fromisoformat(day["date"])
        v = sum(s["reps"] * float(s["weight_kg"] or 0) for e in day["exercises"] for s in e["sets"])
        if d >= rf:
            vol_r += v
        elif d >= pf:
            vol_p += v
    if ana["volume"]["status"] != period_status(vol_r, vol_p):
        f.append(("S3", f"{persona}: volume {ana['volume']} vs {vol_r:.0f} vs {vol_p:.0f}"))
    # --- analysis exercises vs plan entries
    plan_ids = {e["exercise"]["exercise_id"]: e for c_ in plan["days"].values() for e in c_}
    if {i["exercise_id"] for i in ana["exercises"]} != set(plan_ids):
        f.append(("S3", f"{persona}: analysis lists different exercises than the plan"))
    for i in ana["exercises"]:
        e = plan_ids.get(i["exercise_id"])
        if e and (i["target_reps"] != e["target_reps"] or i["working_weight_kg"] != e["working_weight_kg"]):
            f.append(("S3", f"{persona}: analysis target/weight differ from the plan for {i['name']}"))
    # --- today view
    lw = tod["weekly"]
    data = {"plan": plan, "weekly": weekly, "today": tod, "dash": dash, "analysis": ana, "streak": stk,
            "records": rec, "history": hist, "water": water}
    if lw:
        wk_items = [wk for wk in weekly["weeks"] if wk["week_start"] == lw["week_start"]]
        if wk_items:
            items = wk_items[0]["items"]
            cnt = lambda *k: sum(1 for i in items if i["decision"] in k)
            exp = {"progress": cnt("progress"), "hold": cnt("hold", "empty_hold"), "ease_back": cnt("ease_back", "empty_ease"),
                   "paused": cnt("paused"), "locked": cnt("locked")}
            got = {k: lw[k] for k in exp}
            if exp != got:
                f.append(("S3", f"{persona}: today.weekly summary {got} vs /weekly {exp}"))
    else:
        f.append(("S4", f"{persona}: today.weekly is empty although a review exists"))
    # each plan entry shows this week's progress
    for e in plan_ids.values():
        if e["week"]["expected"] < 1:
            f.append(("S3", f"{persona}: plan entry has expected < 1"))
    return f, data


def run_phase1(names=None):
    pred = json.load(open(REPORTS + "/05_predictions.json"))
    start = pred["meta"]["start_monday"]
    out = {"started": datetime.now().isoformat(timespec="seconds"), "personas": {}}
    today = datetime.now(IST).date()
    for name, meta in pred["meta"]["personas"].items():
        if names and name not in names:
            continue
        meta["_start"] = start
        email = meta["email"]
        c = Client(email)
        res = {"email": email}
        # DB snapshot before: weekly rows and entries' last_review_week
        res["before"] = db_snapshot(c.uid)
        st, plan = c.get("/v1/gym/plan")           # THE first review through the server
        res["first_plan_status"] = st
        res["after"] = db_snapshot(c.uid)
        st_b, plan_b = c.get("/v1/gym/plan")       # a second read must not apply anything again
        res["after_second_read"] = db_snapshot(c.uid)
        st_w, weekly = c.get("/v1/gym/weekly")
        cmp_rows, extra = compare_weekly(meta, weekly)
        res["extra_rows"] = [list(k) for k in extra]
        paused_days = set()
        if name == "break":
            p0 = date.fromisoformat(start) + timedelta(days=14 + 2)            # Wed of week 3
            paused_days = {p0 + timedelta(days=i) for i in range(21)}
        findings, data = screens(c, name, meta, today, paused_days)
        st_h, hist = c.get("/v1/gym/history?days=120")
        os_rows = one_step(name, meta, weekly, hist)
        res["compare"] = cmp_rows
        res["one_step"] = os_rows
        res["findings"] = findings
        # final plan state vs oracle final state
        fin = []
        for cat in plan["days"].values():
            for e in cat:
                o = meta["final_state"].get(e["exercise"]["exercise_id"])
                fin.append({"ex": e["exercise"]["exercise_id"], "name": e["exercise"]["name"],
                            "app": [e["target_reps"], e["working_weight_kg"]], "oracle": [o["target"], o["weight"]] if o else None,
                            "awaiting": e["ceiling"]["awaiting_choice"],
                            "ok": bool(o) and e["target_reps"] == o["target"] and same(e["working_weight_kg"], o["weight"])})
        res["final_state"] = fin
        res["screens"] = {k: data.get(k) for k in ("today", "dash", "analysis", "streak", "water")}
        res["calls"] = c.calls
        out["personas"][name] = res
        n_ok = sum(1 for r in cmp_rows if r["pass"])
        print(f"{name}: chain {n_ok}/{len(cmp_rows)} PASS, one-step {sum(1 for r in os_rows if r['pass'])}/{len(os_rows)}, "
              f"findings {len(findings)}, extra rows {len(extra)}, final {sum(1 for x in fin if x['ok'])}/{len(fin)}")
    json.dump(out, open(SCRATCH + ("/05_phase1_edge.json" if names else "/05_phase1_results.json"), "w"), indent=1, default=str)
    return out


def db_snapshot(uid):
    sys.path.insert(0, ROOT)
    from sqlalchemy import func, select
    from app.gym.models import GymPlanEntry, GymWeeklyReview
    from app.platform.db import session_scope
    with session_scope() as s:
        n = s.scalar(select(func.count()).select_from(GymWeeklyReview).where(GymWeeklyReview.user_id == uid))
        lrw = sorted({str(x) for x in s.scalars(select(GymPlanEntry.last_review_week).where(GymPlanEntry.user_id == uid))})
        rows = s.execute(select(GymWeeklyReview.week_start, func.count()).where(GymWeeklyReview.user_id == uid).group_by(GymWeeklyReview.week_start).order_by(GymWeeklyReview.week_start)).all()
    return {"review_rows": n, "last_review_week": lrw, "rows_by_week": {str(a): b for a, b in rows}}


if __name__ == "__main__":
    # the DB helper needs the app environment
    os.chdir(ROOT)
    sys.path.insert(0, ROOT)
    from dotenv import dotenv_values
    for k, v in dotenv_values(ROOT + "/.env.dev").items():
        if v is not None:
            os.environ.setdefault(k, v)
    os.environ.setdefault("FLASK_ENV", "development")
    from app import create_app
    import logging
    create_app()
    logging.disable(logging.WARNING)
    if sys.argv[1] == "phase1":
        run_phase1(sys.argv[2:] or None)
