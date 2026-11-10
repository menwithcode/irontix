"""Local E2E helper: create or find an account for an email and print tokens as JSON.

    python testing/tools/e2e_login.py someone@example.com

The real sign-in is a Google popup that cannot be automated. This helper calls the same service function the
real sign-in uses (with a fake Google identity), so the account, the tokens and the onboarding state are exactly
what the app produces. It refuses to run in production.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

from dotenv import dotenv_values

for k, v in dotenv_values(os.path.join(ROOT, ".env.dev")).items():
    if v is not None:
        os.environ.setdefault(k, v)
os.environ.setdefault("FLASK_ENV", "development")
if os.environ.get("FLASK_ENV") == "production":
    raise SystemExit("Refusing to run: this helper is for local testing only.")

from app import create_app
from app.auth import service
from app.platform.config import load_config
from app.platform.db import session_scope


def mint(email: str) -> dict:
    email = email.strip().lower()
    device = "e2e-" + hashlib.sha1(email.encode()).hexdigest()[:10]
    info = {"sub": "e2e-" + hashlib.sha1(email.encode()).hexdigest(), "email": email, "email_verified": True, "name": "E2E"}
    create_app()
    with session_scope() as s:
        user, pair, is_new = service.google_login(s, load_config(), info, device)
        return {"email": email, "user_id": user.id, "is_new_user": is_new, "device_id": device,
                "access_token": pair.access_token, "refresh_token": pair.refresh_token}


if __name__ == "__main__":
    if len(sys.argv) != 2 or "@" not in sys.argv[1]:
        raise SystemExit("usage: python testing/tools/e2e_login.py <email>")
    import logging
    logging.disable(logging.CRITICAL)
    print(json.dumps(mint(sys.argv[1])))
