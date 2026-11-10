import json
import os
import sys
import uuid
from datetime import timedelta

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
from app.gym import service as gs
from app.gym.models import GymPlanEntry, GymSetLog
from app.platform.config import load_config
from app.platform.db import session_scope

create_app()
dev = "e2e-ui-" + uuid.uuid4().hex[:8]
info = {"sub": uuid.uuid4().hex, "email": f"e2e.ui.wk{uuid.uuid4().hex[:6]}@example.com", "email_verified": True, "name": "Smoke"}
with session_scope() as s:
    user, pair, _ = auth.google_login(s, load_config(), info, dev)
    uid = user.id
    gs.onboard(s, uid, age=27, level="medium", plan_code="ppl_3day")
    base = gs._week_start(gs.today_ist()) - timedelta(days=14)
    entries = s.scalars(select(GymPlanEntry).where(GymPlanEntry.user_id == uid)).all()
    for e in entries:
        e.last_review_week, e.added_week = base, base - timedelta(days=7)
        for i in range(2):
            for n in range(1, 4):
                s.add(GymSetLog(user_id=uid, exercise_id=e.exercise_id, logged_on=base + timedelta(days=7 * i), set_number=n,
                                reps=e.target_reps + i, weight_kg=e.working_weight_kg))
    print(json.dumps({"at": pair.access_token, "rt": pair.refresh_token, "dev": dev}))
