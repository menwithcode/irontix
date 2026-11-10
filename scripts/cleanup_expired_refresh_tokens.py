from __future__ import annotations

import logging
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import delete, or_

from app.auth.models import RefreshToken
from app.platform.config import load_config
from app.platform.db import init_engine, session_scope

_log = logging.getLogger(__name__)

RETENTION_DAYS = 365


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    cfg = load_config()
    init_engine(cfg.database_url)

    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=RETENTION_DAYS)

    with session_scope() as session:
        result = session.execute(
            delete(RefreshToken).where(
                or_(
                    RefreshToken.rotated_at < cutoff,
                    RefreshToken.revoked_at < cutoff,
                    RefreshToken.expires_at < now,
                )
            )
        )
        deleted = result.rowcount

    _log.info(
        "cleanup_expired_refresh_tokens: deleted %d dead row(s) "
        "(rotated/revoked before %s, or already expired)",
        deleted, cutoff.date(),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
