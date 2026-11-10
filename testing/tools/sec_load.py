"""Timing, concurrency and weekly-review race checks against the LOCAL backend with throwaway user e2e.sec.6.
python testing/tools/sec_load.py
"""
import json, os, statistics, subprocess, sys, time, uuid
from concurrent.futures import ThreadPoolExecutor
import requests
import psycopg

B = "http://127.0.0.1:5070"  # not "localhost": on this Windows box requests tries IPv6 first and adds ~2 s per call
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
env = dict(os.environ, FLASK_ENV="development")
u = json.loads(subprocess.run([sys.executable, os.path.join(ROOT, "testing", "tools", "e2e_login.py"), "e2e.sec.6@example.com"],
                              capture_output=True, text=True, env=env, cwd=ROOT).stdout)
_n = [0]


def hdr():
    _n[0] += 1
    return {"Authorization": "Bearer " + u["access_token"], "X-Device-Id": u["device_id"], "X-Forwarded-For": f"10.99.{_n[0] // 250}.{_n[0] % 250 + 1}"}


def call(m, p, **kw):
    return requests.request(m, B + p, headers=hdr(), timeout=60, **kw)


call("POST", "/v1/gym/onboarding", json={"age": 28, "level": "hard", "plan_code": "ppl_6day"})
plan = call("GET", "/v1/gym/plan").json()
for c in ("push", "pull", "legs"):
    for e in plan["days"][c][:3]:
        call("POST", f"/v1/gym/plan/{e['entry_id']}/log", json={"sets": [{"reps": 8, "weight_kg": e["working_weight_kg"] or 0}] * 3})

print("== sequential timing (ms): median / max of 15 calls, warm")
eps = ["/healthz", "/v1/gym/meta", "/v1/gym/profile", "/v1/gym/plan", "/v1/gym/today", "/v1/gym/dashboard", "/v1/gym/analysis",
       "/v1/gym/weekly", "/v1/gym/streak", "/v1/gym/records", "/v1/gym/history?days=365", "/v1/gym/exercises?limit=30",
       "/v1/gym/exercises?q=press&limit=30", "/v1/gym/water", "/static/exercisedb_gifs/0001.gif"]
for ep in eps:
    ts = []
    for _ in range(15):
        t = time.perf_counter()
        r = requests.get(B + ep, headers=hdr(), timeout=60)
        ts.append((time.perf_counter() - t) * 1000)
        if r.status_code != 200:
            print("  !!", ep, r.status_code)
            break
    print(f"  {ep:42s} median {statistics.median(ts):7.1f}  max {max(ts):7.1f}  size {len(r.content)}")

print("== 50 concurrent GET /v1/gym/today (one user, under the 120/min limit)")
def one(_):
    t = time.perf_counter()
    r = requests.get(B + "/v1/gym/today", headers=hdr(), timeout=120)
    return r.status_code, (time.perf_counter() - t) * 1000
t0 = time.perf_counter()
with ThreadPoolExecutor(50) as ex:
    res = list(ex.map(one, range(50)))
tot = time.perf_counter() - t0
codes = [c for c, _ in res]
lat = sorted(l for _, l in res)
print(f"  codes {dict((c, codes.count(c)) for c in set(codes))}  total {tot:.2f}s  p50 {lat[25]:.0f}ms p95 {lat[47]:.0f}ms max {lat[-1]:.0f}ms")

print("== 50 concurrent GET /v1/gym/analysis")
def two(_):
    t = time.perf_counter()
    r = requests.get(B + "/v1/gym/analysis", headers=hdr(), timeout=120)
    return r.status_code, (time.perf_counter() - t) * 1000
time.sleep(61)  # reset the 120/min window
t0 = time.perf_counter()
with ThreadPoolExecutor(50) as ex:
    res = list(ex.map(two, range(50)))
tot = time.perf_counter() - t0
codes = [c for c, _ in res]; lat = sorted(l for _, l in res)
print(f"  codes {dict((c, codes.count(c)) for c in set(codes))}  total {tot:.2f}s  p50 {lat[25]:.0f}ms p95 {lat[47]:.0f}ms max {lat[-1]:.0f}ms")

print("== concurrent public endpoint /v1/gym/exercises?q=press x50 (fresh user window)")
time.sleep(61)
def three(_):
    t = time.perf_counter()
    r = requests.get(B + "/v1/gym/exercises?q=press&limit=100", headers=hdr(), timeout=120)
    return r.status_code, (time.perf_counter() - t) * 1000
t0 = time.perf_counter()
with ThreadPoolExecutor(50) as ex:
    res = list(ex.map(three, range(50)))
tot = time.perf_counter() - t0
codes = [c for c, _ in res]; lat = sorted(l for _, l in res)
print(f"  codes {dict((c, codes.count(c)) for c in set(codes))}  total {tot:.2f}s  p50 {lat[25]:.0f}ms p95 {lat[47]:.0f}ms max {lat[-1]:.0f}ms")

print("== weekly review race: push last_review_week back 4 weeks, fire 12 concurrent /plan + /weekly + /today")
time.sleep(61)
db = psycopg.connect("postgresql://postgres:postgres@localhost:5432/gym_app", autocommit=True)
cur = db.cursor()
cur.execute("update gym_plan_entries set last_review_week = date_trunc('week', now() at time zone 'Asia/Kolkata')::date - 28, added_week = date_trunc('week', now() at time zone 'Asia/Kolkata')::date - 35 where user_id=%s", (u["user_id"],))
cur.execute("select count(*) from gym_plan_entries where user_id=%s", (u["user_id"],))
entries = cur.fetchone()[0]
paths = ["/v1/gym/plan", "/v1/gym/weekly", "/v1/gym/today"] * 4
def four(p):
    r = requests.get(B + p, headers=hdr(), timeout=120)
    return r.status_code
with ThreadPoolExecutor(12) as ex:
    codes = list(ex.map(four, paths))
cur.execute("select count(*), count(distinct (exercise_id, week_start)) from gym_weekly_reviews where user_id=%s", (u["user_id"],))
tot, dist = cur.fetchone()
print(f"  entries={entries}  expected reviews={entries * 4}  codes={dict((c, codes.count(c)) for c in set(codes))}  rows={tot} distinct={dist}")
cur.execute("select count(*) from app_issues where created_at > now() - interval '3 minutes' and user_id=%s", (u["user_id"],))
print("  app_issues in last 3 min for this user:", cur.fetchone()[0])

print("== concurrent double-save of the same set (same entry twice at once)")
time.sleep(5)
e = plan["days"]["push"][3]["entry_id"] if len(plan["days"]["push"]) > 3 else plan["days"]["push"][0]["entry_id"]
def five(_):
    return requests.post(B + f"/v1/gym/plan/{e}/log", headers=hdr(), json={"sets": [{"reps": 8, "weight_kg": 10}] * 3}, timeout=60).status_code
with ThreadPoolExecutor(6) as ex:
    codes = list(ex.map(five, range(6)))
cur.execute("select count(*) from gym_set_logs where user_id=%s and exercise_id=(select exercise_id from gym_plan_entries where id=%s) and logged_on=(now() at time zone 'Asia/Kolkata')::date", (u["user_id"], e))
print(f"  codes={codes}  rows logged today for that exercise={cur.fetchone()[0]}  (6 posts x 3 sets would be 18: duplicates are accepted, no dedupe)")

print("== first-touch race: brand-new user (no profile row yet), 8 concurrent GET /v1/gym/profile")
u7 = json.loads(subprocess.run([sys.executable, os.path.join(ROOT, "testing", "tools", "e2e_login.py"), "e2e.sec.7@example.com"],
                               capture_output=True, text=True, env=env, cwd=ROOT).stdout)
def six(_):
    _n[0] += 1
    h = {"Authorization": "Bearer " + u7["access_token"], "X-Device-Id": u7["device_id"], "X-Forwarded-For": f"10.98.{_n[0] // 250}.{_n[0] % 250 + 1}"}
    return requests.get(B + "/v1/gym/profile", headers=h, timeout=60).status_code
with ThreadPoolExecutor(8) as ex:
    codes = list(ex.map(six, range(8)))
print(f"  codes={dict((c, codes.count(c)) for c in set(codes))}  (any 500 = lazy profile creation race)")
