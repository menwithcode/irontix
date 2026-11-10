"""Security probe part 2: token theft handling, account deletion completeness, orphaned managed accounts, rate limits.
Local only. Uses e2e.sec.4 and e2e.sec.5 accounts.  python testing/tools/sec_probe2.py
"""
import json, os, subprocess, sys, uuid
import requests
import psycopg

B = "http://localhost:5070"
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_c = [0]


def ip():
    _c[0] += 1
    return f"10.88.{_c[0] // 250}.{_c[0] % 250 + 1}"


def login(email):
    env = dict(os.environ, FLASK_ENV="development")
    out = subprocess.run([sys.executable, os.path.join(ROOT, "testing", "tools", "e2e_login.py"), email], capture_output=True, text=True, env=env, cwd=ROOT).stdout
    return json.loads(out)


def call(m, p, tok=None, dev=None, **kw):
    h = {"X-Forwarded-For": ip(), "X-Device-Id": dev or "sp2-" + uuid.uuid4().hex[:6]}
    if tok:
        h["Authorization"] = "Bearer " + tok
    return requests.request(m, B + p, headers=h, timeout=30, **kw)


db = psycopg.connect("postgresql://postgres:postgres@localhost:5432/gym_app", autocommit=True)


def q(sql, *a):
    cur = db.cursor()
    cur.execute(sql, a)
    return cur.fetchall()


def rec(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ("  -> " + str(detail)[:250] if detail else ""))


# ------------- A. refresh-token rotation and theft handling
u = login("e2e.sec.4@example.com")
dev = u["device_id"]
r1 = call("POST", "/v1/auth/refresh", dev=dev, json={"refresh_token": u["refresh_token"]})
rec("refresh rotates (200, new token differs)", r1.status_code == 200 and r1.json()["refresh_token"] != u["refresh_token"], r1.status_code)
new = r1.json()
# immediate replay of the old token from the same device within grace
r2 = call("POST", "/v1/auth/refresh", dev=dev, json={"refresh_token": u["refresh_token"]})
rec("replay of old token within 30s grace from same device = 200 (grace design)", r2.status_code == 200, r2.status_code)
# replay from a different device = theft
r3 = call("POST", "/v1/auth/refresh", dev="attacker-device", json={"refresh_token": u["refresh_token"]})
rec("replay of rotated token from different device -> 401 theft", r3.status_code == 401, f"{r3.status_code} {r3.text[:120]}")
# after theft, all sessions are dead
r4 = call("POST", "/v1/auth/refresh", dev=dev, json={"refresh_token": new["refresh_token"]})
rec("after theft, legit newest refresh token also dead (revoke-all)", r4.status_code == 401, r4.status_code)
r5 = call("GET", "/v1/gym/profile", tok=new["access_token"], dev=dev)
rec("after theft, access token revoked", r5.status_code in (401, 403), r5.status_code)
# unknown refresh
r6 = call("POST", "/v1/auth/refresh", json={"refresh_token": "x" * 64})
rec("unknown refresh token -> 401", r6.status_code == 401, r6.status_code)
r7 = call("POST", "/v1/auth/refresh", json={})
rec("refresh missing field -> 422", r7.status_code == 422, r7.status_code)

# logout revokes
u = login("e2e.sec.4@example.com")
rl = call("POST", "/v1/auth/logout", tok=u["access_token"], dev=u["device_id"], json={"refresh_token": u["refresh_token"]})
rec("logout 200", rl.status_code == 200, rl.status_code)
ra = call("GET", "/v1/gym/profile", tok=u["access_token"], dev=u["device_id"])
rec("access token dead after logout", ra.status_code in (401, 403), ra.status_code)
rr = call("POST", "/v1/auth/refresh", dev=u["device_id"], json={"refresh_token": u["refresh_token"]})
rec("refresh token dead after logout", rr.status_code == 401, rr.status_code)
# logout WITHOUT refresh token leaves refresh alive
u = login("e2e.sec.4@example.com")
call("POST", "/v1/auth/logout", tok=u["access_token"], dev=u["device_id"], json={})
rr = call("POST", "/v1/auth/refresh", dev=u["device_id"], json={"refresh_token": u["refresh_token"]})
rec("FINDING check: logout without refresh_token leaves the refresh token usable", rr.status_code, rr.status_code)

# token TTL
rows = q("select max(expires_at - created_at) from refresh_tokens where user_id=%s", u["user_id"])
rec("INFO: refresh token lifetime", True, rows[0][0])

# ------------- B. account deletion completeness (manager with a managed person)
m = login("e2e.sec.5@example.com")
mt, md, muid = m["access_token"], m["device_id"], m["user_id"]
call("POST", "/v1/gym/onboarding", tok=mt, dev=md, json={"age": 30, "level": "easy", "plan_code": "ppl_6day"})
plan = call("GET", "/v1/gym/plan", tok=mt, dev=md).json()
eid = plan["days"]["push"][0]["entry_id"]
call("POST", f"/v1/gym/plan/{eid}/log", tok=mt, dev=md, json={"sets": [{"reps": 8, "weight_kg": 20}] * 3})
call("PUT", "/v1/gym/water", tok=mt, dev=md, json={"glasses": 3})
call("POST", "/v1/gym/pause", tok=mt, dev=md, json={"reason": "busy"})
call("POST", "/v1/gym/resume", tok=mt, dev=md)
call("POST", "/v1/gym/recovery", tok=mt, dev=md, json={"exercise_ids": []})
call("GET", "/v1/gym/weekly", tok=mt, dev=md)
rel = call("POST", "/v1/relationships", tok=mt, dev=md, json={"relation_type": "friend", "name": "Orphan Test"}).json()
call("PUT", f"/v1/relationships/{rel['id']}/pending-profile", tok=mt, dev=md, json={"age": 20, "level": "easy", "plan_code": "ppl_3day"})
mo = call("POST", "/v1/relationships/open", dev="sp2-managed", json={"invite_token": rel["invite_token"]}).json()
muid2 = mo["user_id"]
mtok = mo["access_token"]
meid = call("GET", "/v1/gym/plan", tok=mtok, dev="sp2-managed").json()["days"]["push"][0]["entry_id"]
call("POST", f"/v1/gym/plan/{meid}/log", tok=mtok, dev="sp2-managed", json={"sets": [{"reps": 8, "weight_kg": 15}] * 3})
# force an app_issue for the manager via giant-int path
call("GET", "/v1/gym/plan/99999999999999999999/alternatives", tok=mt, dev=md)

TABLES = ["gym_set_logs", "gym_recovery_logs", "gym_water_logs", "gym_pauses", "gym_weekly_reviews", "gym_plan_entries",
          "gym_profiles", "refresh_tokens", "device_push_tokens", "app_issues"]
def counts(uid):
    out = {t: q(f"select count(*) from {t} where user_id=%s", uid)[0][0] for t in TABLES}
    out["managed_relationships(manager)"] = q("select count(*) from managed_relationships where manager_user_id=%s", uid)[0][0]
    out["managed_relationships(managed)"] = q("select count(*) from managed_relationships where managed_user_id=%s", uid)[0][0]
    out["users row"] = q("select count(*) from users where id=%s", uid)[0][0]
    return out
print("BEFORE manager:", counts(muid))
print("BEFORE managed:", counts(muid2))
rd = call("DELETE", "/v1/account", tok=mt, dev=md, json={"confirm": "delete"})
rec("manager delete account (lowercase 'delete') -> 200", rd.status_code == 200, rd.text[:100])
print("AFTER manager:", counts(muid))
print("AFTER managed (orphan check):", counts(muid2))
row = q("select email, google_sub, left(password_hash,12), deleted_at is not null, auth_provider from users where id=%s", muid)[0]
print("manager users row after delete:", row)
rec("manager PII scrubbed from users row (email renamed, google_sub null)", row[0].endswith("@deleted.invalid") and row[1] is None, row)
rec("FINDING check: password_hash of deleted user retained", True, row[2])
# deleted manager token
rt = call("GET", "/v1/gym/profile", tok=mt, dev=md)
rec("deleted account's access token rejected", rt.status_code in (401, 403), rt.status_code)
# managed account orphan still works?
ro = call("GET", "/v1/gym/profile", tok=mtok, dev="sp2-managed")
rec("FINDING check: managed person's session still valid after manager deletes account", ro.status_code, ro.status_code)
ro2 = call("DELETE", "/v1/account", tok=mtok, dev="sp2-managed", json={"confirm": "DELETE"})
rec("orphaned managed user can now delete itself (cleanup)", ro2.status_code == 200, ro2.status_code)
print("AFTER managed self-delete:", counts(muid2))
# same email can sign up again
again = login("e2e.sec.5@example.com")
rec("same email can sign up again as a NEW user", again["is_new_user"] and again["user_id"] != muid, again["user_id"])
# deleted rows remaining for deleted users: count
print("deletion_requests rows total:", q("select count(*) from deletion_requests")[0][0])
print("users soft-deleted rows total:", q("select count(*) from users where deleted_at is not null")[0][0])

# ------------- C. rate limits
# pre-auth per device: 60/h on /v1/gym/meta  (public read)
dev_rl = "rl-dev-" + uuid.uuid4().hex[:6]
fixed_ip = ip()
codes = []
for i in range(70):
    r = requests.get(B + "/v1/gym/meta", headers={"X-Forwarded-For": fixed_ip, "X-Device-Id": dev_rl}, timeout=10)
    codes.append(r.status_code)
rec("public read limit: 429 after 60 requests/hour per device", 429 in codes, f"first 429 at request #{codes.index(429) + 1 if 429 in codes else None}")
# spoof X-Forwarded-For & device: unlimited?
codes2 = []
for i in range(80):
    r = requests.get(B + "/v1/gym/meta", headers={"X-Forwarded-For": ip(), "X-Device-Id": "spoof-" + str(i)}, timeout=10)
    codes2.append(r.status_code)
rec("FINDING check: rotating X-Forwarded-For/X-Device-Id bypasses limits (expected only if proxy does not overwrite XFF)", True, f"429 count={codes2.count(429)} of 80")
# auth per-user limit 120/min
u = login("e2e.sec.4@example.com")
codes3 = []
for i in range(130):
    r = requests.get(B + "/v1/gym/streak", headers={"Authorization": "Bearer " + u["access_token"], "X-Device-Id": u["device_id"], "X-Forwarded-For": ip()}, timeout=10)
    codes3.append(r.status_code)
rec("per-user limit: 429 after 120/min", 429 in codes3, f"first 429 at #{codes3.index(429) + 1 if 429 in codes3 else None}")
# google login brute force limit
codes4 = []
fip = ip(); fdev = "g-" + uuid.uuid4().hex[:5]
for i in range(70):
    r = requests.post(B + "/v1/auth/google", headers={"X-Forwarded-For": fip, "X-Device-Id": fdev}, json={"credential": "bad"}, timeout=10)
    codes4.append(r.status_code)
rec("google endpoint preauth limit", 429 in codes4, f"first 429 at #{codes4.index(429) + 1 if 429 in codes4 else None}")
