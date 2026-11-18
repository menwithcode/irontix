"""Local test helper: print the server errors recorded since N minutes ago (read-only, no personal data).

    python testing/tools/show_errors.py [minutes]        # default 30

Every unexpected 5xx the backend answers is written to the `app_issues` table (it is also what the admin Errors screen
and the Slack alerts show). Prints one line per type, route and message with a count. Prints nothing but "no errors"
when the table has nothing new. Local use only."""
from __future__ import annotations

import logging
import os
import sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

from dotenv import dotenv_values  # noqa: E402

for k, v in dotenv_values(os.path.join(ROOT, ".env.dev")).items():
    if v is not None:
        os.environ.setdefault(k, v)
os.environ.setdefault("FLASK_ENV", "development")
if os.environ.get("FLASK_ENV") == "production":
    raise SystemExit("Refusing to run: this helper is for local testing only.")

logging.disable(logging.CRITICAL)
from sqlalchemy import select  # noqa: E402

from app import create_app  # noqa: E402
from app.platform.db import session_scope  # noqa: E402
from app.platform.models import AppIssue  # noqa: E402


def main(minutes: int) -> None:
    create_app()
    since = datetime.now(timezone.utc) - timedelta(minutes=minutes)
    with session_scope() as s:
        raw = s.execute(select(AppIssue.issue_type, AppIssue.path, AppIssue.message, AppIssue.created_at)
                        .where(AppIssue.created_at >= since).order_by(AppIssue.created_at.desc())).all()
    if not raw:
        print(f"no errors in the last {minutes} minutes")
        return
    groups: dict = {}
    for t, path, msg, at in raw:
        key = (t, path or "-", (msg or "")[:160])
        g = groups.setdefault(key, [0, at])
        g[0] += 1
    print(f"{len(raw)} error(s) in the last {minutes} minutes:")
    for (t, path, msg), (n, last) in groups.items():
        print(f"  x{n}  {t}  {path}  {msg}  (last {last.astimezone().strftime('%H:%M:%S')})")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 30)
