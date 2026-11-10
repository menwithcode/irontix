import json, os, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
import requests
B = "http://127.0.0.1:5070"
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
u = json.loads(subprocess.run([sys.executable, os.path.join(ROOT, "testing", "tools", "e2e_login.py"), "e2e.sec.6@example.com"], capture_output=True, text=True, env=dict(os.environ, FLASK_ENV="development"), cwd=ROOT).stdout)
time.sleep(61)
n = [0]
def one(_):
    n[0] += 1
    h = {"Authorization": "Bearer " + u["access_token"], "X-Device-Id": u["device_id"], "X-Forwarded-For": f"10.97.0.{n[0] % 250 + 1}"}
    t = time.perf_counter(); r = requests.get(B + "/v1/gym/today", headers=h, timeout=120); return r.status_code, (time.perf_counter() - t) * 1000
for conc in (50,):
    t0 = time.perf_counter()
    with ThreadPoolExecutor(conc) as ex: res = list(ex.map(one, range(conc)))
    lat = sorted(l for _, l in res); codes = [c for c, _ in res]
    print(f"{conc} concurrent /today: codes {dict((c, codes.count(c)) for c in set(codes))} total {time.perf_counter()-t0:.2f}s p50 {lat[len(lat)//2]:.0f}ms p95 {lat[int(len(lat)*.95)]:.0f}ms max {lat[-1]:.0f}ms")
