"""Security probe against the LOCAL backend (http://localhost:5070). Read-mostly; uses throwaway e2e.sec.* accounts.
Usage: python testing/tools/sec_probe.py <tokens_dir>   (tokens_dir has sec1.json, sec2.json, sec3.json from e2e_login.py)
"""
import base64, json, os, sys, time, uuid
import requests

B = "http://localhost:5070"
D = sys.argv[1]
T = {n: json.load(open(os.path.join(D, f"sec{n}.json"))) for n in (1, 2, 3)}
_ctr = [0]
OUT = []


def ip():
    _ctr[0] += 1
    return f"10.77.{_ctr[0] // 250}.{_ctr[0] % 250 + 1}"


def H(n=None, dev=None, extra=None):
    h = {"X-Forwarded-For": ip(), "X-Device-Id": dev or ("secprobe-" + uuid.uuid4().hex[:8])}
    if n:
        h["Authorization"] = "Bearer " + T[n]["access_token"]
        h["X-Device-Id"] = T[n]["device_id"]
    if extra:
        h.update(extra)
    return h


def req(m, p, n=None, **kw):
    hdr = H(n, kw.pop("dev", None), kw.pop("headers", None))
    r = requests.request(m, B + p, headers=hdr, timeout=30, **kw)
    return r


def rec(name, ok, detail=""):
    OUT.append((name, "PASS" if ok else "FAIL", detail))
    print(("PASS " if ok else "FAIL ") + name + ("  -> " + str(detail)[:230] if detail else ""))


def js(r):
    try:
        return r.json()
    except Exception:
        return {"_raw": r.text[:200]}


# ---- setup: onboard users 1 and 2
for n in (1, 2):
    r = req("POST", "/v1/gym/onboarding", n, json={"age": 30, "level": "medium", "plan_code": "ppl_3day"})
    rec(f"setup onboard user{n}", r.status_code in (201, 200), r.status_code)

plan1 = js(req("GET", "/v1/gym/plan", 1))
plan2 = js(req("GET", "/v1/gym/plan", 2))
e1 = [e["entry_id"] for c in plan1["days"].values() for e in c]
e2 = [e["entry_id"] for c in plan2["days"].values() for e in c]
rec("plans have disjoint entry ids", not set(e1) & set(e2), f"{e1[:3]} vs {e2[:3]}")

# ---- 1. no token on every route
routes = js(requests.get(B + "/"))["routes"]
bad = []
for rt in routes:
    path = rt["path"].replace("<int:entry_id>", "1").replace("<uid:relationship_id>", str(uuid.uuid4())).replace("<exercise_id>", "0001")
    if path in ("/", "/healthz", "/v1/app/config", "/v1/gym/meta", "/v1/auth/google", "/v1/auth/refresh", "/v1/relationships/open"):
        continue
    for m in rt["methods"]:
        r = requests.request(m, B + path, headers=H(), json={}, timeout=15)
        if r.status_code != 401:
            bad.append((m, path, r.status_code))
rec("every protected route returns 401 without a token", not bad, bad)

# ---- 2. malformed/forged tokens
def b64(d):
    return base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()

uid1 = T[1]["user_id"]
now = int(time.time())
forged = {
    "alg none": b64({"alg": "none", "typ": "JWT", "kid": "dev-1"}) + "." + b64({"sub": uid1, "jti": "x", "iat": now, "exp": now + 999}) + ".",
    "garbage": "abc.def.ghi",
    "empty bearer": "",
}
import jwt
forged["HS256 wrong key"] = jwt.encode({"sub": uid1, "jti": "x", "iat": now, "exp": now + 999}, "wrong-key-wrong-key-wrong-key-123456", algorithm="HS256", headers={"kid": "dev-1"})
forged["HS256 unknown kid"] = jwt.encode({"sub": uid1, "jti": "x", "iat": now, "exp": now + 999}, "k" * 40, algorithm="HS256", headers={"kid": "nope"})
forged["tampered sub"] = None
tok = T[2]["access_token"]
hd, pl, sg = tok.split(".")
claims = json.loads(base64.urlsafe_b64decode(pl + "=="))
claims["sub"] = uid1
forged["tampered sub"] = hd + "." + b64(claims) + "." + sg
forged["expired (valid sig unknown)"] = jwt.encode({"sub": uid1, "jti": "x", "iat": now - 9999, "exp": now - 10}, "k" * 40, algorithm="HS256", headers={"kid": "dev-1"})
for name, t in forged.items():
    r = requests.get(B + "/v1/gym/profile", headers={**H(), "Authorization": "Bearer " + t}, timeout=15)
    rec(f"forged token rejected: {name}", r.status_code == 401, r.status_code)

# ---- 3. IDOR on plan entries (user2 acting on user1's entries)
tgt = e1[0]
cases = [
    ("PUT", f"/v1/gym/plan/{tgt}/lock", {"locked": True}),
    ("POST", f"/v1/gym/plan/{tgt}/ack", {}),
    ("GET", f"/v1/gym/plan/{tgt}/milestone", None),
    ("GET", f"/v1/gym/plan/{tgt}/alternatives", None),
    ("POST", f"/v1/gym/plan/{tgt}/continue", {}),
    ("POST", f"/v1/gym/plan/{tgt}/log", {"sets": [{"reps": 8, "weight_kg": 10}]}),
    ("PUT", f"/v1/gym/plan/{tgt}/log", {"sets": [{"reps": 8, "weight_kg": 10}]}),
    ("POST", f"/v1/gym/plan/{tgt}/swap", {"exercise_id": "0001"}),
]
for m, p, body in cases:
    r = req(m, p, 2, json=body) if body is not None else req(m, p, 2)
    rec(f"IDOR {m} {p.split('/v1/gym/')[1]} as other user -> 404", r.status_code == 404, f"{r.status_code} {js(r).get('error', {}).get('message')}")
# verify user1 data untouched
p1b = js(req("GET", "/v1/gym/plan", 1))
locked_any = [e["locked"] for c in p1b["days"].values() for e in c if e["entry_id"] == tgt]
rec("user1 entry not modified by user2 attempts", locked_any == [False], locked_any)
h1 = js(req("GET", "/v1/gym/history?days=30", 1))
rec("user1 history has no foreign logs", h1["days"] == [], h1["days"][:1])

# user1 logs a set, user2 should not see it anywhere
r = req("POST", f"/v1/gym/plan/{tgt}/log", 1, json={"sets": [{"reps": 8, "weight_kg": 20}] * 3})
rec("user1 can log own set", r.status_code == 200, r.status_code)
for ep in ("history?days=365", "records", "dashboard", "analysis", "today", "weekly", "streak", "water"):
    d = js(req("GET", "/v1/gym/" + ep, 2))
    s = json.dumps(d)
    rec(f"user2 /{ep} has no user1 data", ('"weight_kg": 20.0' not in s) and uid1 not in s and "20.0" not in json.dumps(d.get("personal_records", d.get("records", []))), "")

# water write isolation
req("PUT", "/v1/gym/water", 1, json={"glasses": 5})
w2 = js(req("GET", "/v1/gym/water", 2))
rec("water isolated between users", w2["glasses"] == 0, w2["glasses"])

# ---- 4. relationships IDOR
r = req("POST", "/v1/relationships", 1, json={"relation_type": "friend", "name": "Probe Friend"})
rel = js(r)
rec("create invite", r.status_code == 201, rel.get("id"))
rid, tokn = rel["id"], rel["invite_token"]
for m, p, body in [("GET", f"/v1/relationships/{rid}/activity", None), ("DELETE", f"/v1/relationships/{rid}", None),
                   ("PUT", f"/v1/relationships/{rid}/pending-profile", {"age": 20, "level": "easy", "plan_code": "ppl_3day"})]:
    r = req(m, p, 2, json=body) if body else req(m, p, 2)
    rec(f"IDOR relationships {m} as other user -> 404", r.status_code == 404, r.status_code)
rl2 = js(req("GET", "/v1/relationships", 2))
rec("user2 cannot list user1's invites", rl2["relationships"] == [], rl2)
rec("invite token never exposed to non-owner", tokn not in json.dumps(rl2), "")
# pending-profile validation
for body in ({"age": 0, "level": "easy", "plan_code": "ppl_3day"}, {"age": "5", "level": "easy", "plan_code": "ppl_3day"},
             {"age": 20, "level": "x", "plan_code": "ppl_3day"}, {"age": True, "level": "easy", "plan_code": "ppl_3day"}):
    r = req("PUT", f"/v1/relationships/{rid}/pending-profile", 1, json=body)
    rec(f"pending-profile rejects {body}", r.status_code == 422, r.status_code)
req("PUT", f"/v1/relationships/{rid}/pending-profile", 1, json={"age": 25, "level": "easy", "plan_code": "ppl_3day"})

# open invite
dev_m = "secprobe-managed-" + uuid.uuid4().hex[:6]
r = requests.post(B + "/v1/relationships/open", headers={"X-Forwarded-For": ip(), "X-Device-Id": dev_m}, json={"invite_token": tokn})
mo = js(r)
rec("open invite returns tokens", r.status_code == 200 and "access_token" in mo, r.status_code)
MH = {"Authorization": "Bearer " + mo["access_token"], "X-Device-Id": dev_m}
muid = mo["user_id"]
def mreq(m, p, **kw):
    return requests.request(m, B + p, headers={**MH, "X-Forwarded-For": ip()}, timeout=20, **kw)
r = mreq("DELETE", "/v1/account", json={"confirm": "DELETE"})
rec("managed account cannot delete itself", r.status_code == 403, r.status_code)
r = mreq("POST", "/v1/relationships", json={"relation_type": "friend", "name": "x"})
rec("managed account cannot invite", r.status_code == 403, r.status_code)
r = mreq("GET", "/v1/relationships")
rec("managed account sees no relationships as manager", js(r).get("relationships") == [], js(r))
# managed user cannot see manager's data
r = mreq("GET", "/v1/gym/history?days=30")
rec("managed history has no manager data", js(r).get("days") == [], "")
# manager can see activity
r = req("GET", f"/v1/relationships/{rid}/activity", 1)
rec("manager can view activity", r.status_code == 200, r.status_code)
# second open of same link (anyone with link gets a session): document
r2 = requests.post(B + "/v1/relationships/open", headers={"X-Forwarded-For": ip(), "X-Device-Id": "secprobe-other-device"}, json={"invite_token": tokn})
rec("INFO: invite link re-openable from another device (design: link = permanent credential)", r2.status_code == 200, r2.status_code)
# bad/unknown invite
r = requests.post(B + "/v1/relationships/open", headers={"X-Forwarded-For": ip(), "X-Device-Id": "d"}, json={"invite_token": "nope"})
rec("unknown invite -> 404", r.status_code == 404, r.status_code)
r = requests.post(B + "/v1/relationships/open", headers={"X-Forwarded-For": ip()}, json={"invite_token": tokn})
rec("open invite without X-Device-Id -> 422", r.status_code == 422, r.status_code)
# revoke and check
r = req("DELETE", f"/v1/relationships/{rid}", 1)
rec("revoke ok", r.status_code == 200, js(r))
r = requests.post(B + "/v1/relationships/open", headers={"X-Forwarded-For": ip(), "X-Device-Id": dev_m}, json={"invite_token": tokn})
rec("revoked link stops working", r.status_code == 403, r.status_code)
r = mreq("GET", "/v1/gym/profile")
rec("FINDING check: managed access token still works after revoke without sign_out", r.status_code, r.status_code)
# managed refresh after revoke w/o sign_out
r = requests.post(B + "/v1/auth/refresh", headers={"X-Forwarded-For": ip(), "X-Device-Id": dev_m}, json={"refresh_token": mo["refresh_token"]})
rec("FINDING check: managed refresh token still works after revoke without sign_out", r.status_code, r.status_code)
json.dump({"managed_user_id": muid, "rel_id": rid}, open(os.path.join(D, "managed.json"), "w"))

# ---- 5. input validation
def chk(name, r, want):
    rec(name, r.status_code in want, f"{r.status_code} {str(js(r))[:120]}")

chk("SQLi in search q (plain text, 200)", req("GET", "/v1/gym/exercises?q=%27%3B%20DROP%20TABLE%20gym_exercises%3B--", 1), (200,))
chk("SQLi in muscle_group filter (200, no rows)", req("GET", "/v1/gym/exercises?muscle_group=%27%20OR%20%271%27%3D%271", 1), (200,))
chk("wildcard % search literal", req("GET", "/v1/gym/exercises?q=%25", 1), (200,))
chk("q too long -> 422", req("GET", "/v1/gym/exercises?q=" + "a" * 200, 1), (422,))
chk("limit=abc -> 422", req("GET", "/v1/gym/exercises?limit=abc", 1), (422,))
chk("limit=1e9 clamps", req("GET", "/v1/gym/exercises?limit=1000000000&offset=99999999999999999999", 1), (200, 422))
chk("exercise detail with SQLi id -> 404", req("GET", "/v1/gym/exercises/1'%20OR%20'1'='1", 1), (404,))
chk("history days=-5", req("GET", "/v1/gym/history?days=-5", 1), (200,))
chk("sets: reps float", req("POST", f"/v1/gym/plan/{e1[0]}/log", 1, json={"sets": [{"reps": 8.5, "weight_kg": 10}]}), (422,))
chk("sets: reps string", req("POST", f"/v1/gym/plan/{e1[0]}/log", 1, json={"sets": [{"reps": "8", "weight_kg": 10}]}), (422,))
chk("sets: weight 1001", req("POST", f"/v1/gym/plan/{e1[0]}/log", 1, json={"sets": [{"reps": 8, "weight_kg": 1001}]}), (422,))
chk("sets: weight negative", req("POST", f"/v1/gym/plan/{e1[0]}/log", 1, json={"sets": [{"reps": 8, "weight_kg": -1}]}), (422,))
chk("sets: weight NaN (raw JSON)", req("POST", f"/v1/gym/plan/{e1[0]}/log", 1, data='{"sets":[{"reps":8,"weight_kg":NaN}]}', headers={"Content-Type": "application/json"}), (422,))
chk("sets: weight Infinity (raw JSON)", req("POST", f"/v1/gym/plan/{e1[0]}/log", 1, data='{"sets":[{"reps":8,"weight_kg":Infinity}]}', headers={"Content-Type": "application/json"}), (422,))
chk("sets: 21 sets", req("POST", f"/v1/gym/plan/{e1[0]}/log", 1, json={"sets": [{"reps": 8, "weight_kg": 10}] * 21}), (422,))
chk("sets: null", req("POST", f"/v1/gym/plan/{e1[0]}/log", 1, json={"sets": None}), (422,))
chk("body is a list", req("POST", f"/v1/gym/plan/{e1[0]}/log", 1, json=[1, 2]), (422,))
chk("body not JSON", req("POST", f"/v1/gym/plan/{e1[0]}/log", 1, data="x", headers={"Content-Type": "text/plain"}), (422,))
chk("deeply nested JSON (recursion)", req("POST", f"/v1/gym/plan/{e1[0]}/log", 1, data="[" * 100000 + "]" * 100000, headers={"Content-Type": "application/json"}), (400, 413, 422))
chk("huge body -> 413", req("POST", "/v1/chat", 1, data=json.dumps({"message": "a" * (2 * 1024 * 1024)}), headers={"Content-Type": "application/json"}), (413,))
chk("chat 1001 chars -> 422", req("POST", "/v1/chat", 1, json={"message": "a" * 1001}), (422,))
chk("chat HTML stored? (placeholder reply only)", req("POST", "/v1/chat", 1, json={"message": "<script>alert(1)</script>"}), (200,))
chk("water 31", req("PUT", "/v1/gym/water", 1, json={"glasses": 31}), (422,))
chk("water true", req("PUT", "/v1/gym/water", 1, json={"glasses": True}), (422,))
chk("water 5.5", req("PUT", "/v1/gym/water", 1, json={"glasses": 5.5}), (422,))
chk("onboarding age 0", req("POST", "/v1/gym/onboarding", 3, json={"age": 0, "level": "easy", "plan_code": "ppl_3day"}), (422,))
chk("onboarding age 121", req("POST", "/v1/gym/onboarding", 3, json={"age": 121, "level": "easy", "plan_code": "ppl_3day"}), (422,))
chk("onboarding age float", req("POST", "/v1/gym/onboarding", 3, json={"age": 30.5, "level": "easy", "plan_code": "ppl_3day"}), (422,))
chk("onboarding bad level", req("POST", "/v1/gym/onboarding", 3, json={"age": 30, "level": "god", "plan_code": "ppl_3day"}), (422,))
chk("onboarding level list", req("POST", "/v1/gym/onboarding", 3, json={"age": 30, "level": ["easy"], "plan_code": "ppl_3day"}), (422,))
chk("invite name with <", req("POST", "/v1/relationships", 3, json={"relation_type": "friend", "name": "<b>x"}), (422,))
chk("invite name with quote+emoji OK", req("POST", "/v1/relationships", 3, json={"relation_type": "friend", "name": "O'Neil \"x\" 😀"}), (201,))
chk("pause bad reason", req("POST", "/v1/gym/pause", 3, json={"reason": "x"}), (422,))
chk("recovery unknown id", req("POST", "/v1/gym/recovery", 3, json={"exercise_ids": ["zz"]}), (422,))
chk("delete account without confirm", req("DELETE", "/v1/account", 3, json={}), (422,))
chk("method not allowed JSON", req("PATCH", "/v1/gym/profile", 3), (405,))
chk("404 JSON", req("GET", "/v1/nope", 3), (404,))
r = req("POST", "/v1/auth/login", json={"email": "a@b.c", "password": "x"})
rec("old /v1/auth/login is 404", r.status_code == 404, r.status_code)
r = req("POST", "/v1/auth/google", json={"credential": "not-a-token"})
rec("google endpoint rejects garbage credential (401)", r.status_code == 401, r.status_code)
r = req("POST", "/v1/auth/google", json={"credential": 123})
rec("google endpoint non-string credential (401)", r.status_code == 401, r.status_code)
r = req("POST", "/v1/auth/google", json={"credential": "a" * 5000})
rec("google endpoint oversize credential (401)", r.status_code == 401, r.status_code)

# error leakage
r = req("GET", "/v1/gym/plan/99999999999999999999/alternatives", 1)
rec("giant int in path (no stack trace)", r.status_code in (404, 422, 400) and "Traceback" not in r.text, f"{r.status_code} {r.text[:100]}")
r = req("GET", "/v1/relationships/not-a-uuid/activity", 1)
rec("non-uuid path -> 404 clean", r.status_code == 404 and "Traceback" not in r.text, r.status_code)

# ---- 6. headers
r = requests.get(B + "/healthz")
hdrs = {k: v for k, v in r.headers.items()}
rec("HSTS header present", "Strict-Transport-Security" in hdrs, "missing (set at the proxy or in app)")
rec("CSP header present", "Content-Security-Policy" in hdrs, "missing")
rec("Server header hides version", "Werkzeug" not in hdrs.get("Server", ""), hdrs.get("Server"))
r = requests.get(B + "/healthz", headers={"Origin": "http://evil.example"})
rec("CORS: evil origin not reflected", "Access-Control-Allow-Origin" not in r.headers, r.headers.get("Access-Control-Allow-Origin"))
r = requests.get(B + "/healthz", headers={"Origin": "http://localhost:5174"})
rec("CORS: allowed origin works", r.headers.get("Access-Control-Allow-Origin") == "http://localhost:5174", r.headers.get("Access-Control-Allow-Origin"))
r = requests.get(B + "/static/exercisedb_gifs/0001.gif")
rec("static GIF served", r.status_code == 200, f"{r.status_code} cache={r.headers.get('Cache-Control')} etag={r.headers.get('ETag')} type={r.headers.get('Content-Type')}")
r = requests.get(B + "/static/../app/gym/service.py")
rec("static traversal blocked", r.status_code in (404, 400), r.status_code)
r = requests.get(B + "/static/%2e%2e/%2e%2e/.env.dev")
rec("static traversal (encoded) blocked", r.status_code in (404, 400), r.status_code)
r = requests.get(B + "/static/")
rec("static dir listing not exposed", r.status_code in (404, 400), r.status_code)
r = requests.get(B + "/v1/gym/meta", headers={"X-Request-Id": "A" * 5000})
rec("oversize X-Request-Id echoed? (log/header injection surface)", len(r.headers.get("X-Request-Id", "")) < 200, len(r.headers.get("X-Request-Id", "")))
json.dump(OUT, open(os.path.join(D, "probe_out.json"), "w"))
