from __future__ import annotations

import logging
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.admin import server
from app.platform import redis_clients
from app.platform.config import load_config
from app.platform.db import init_engine, session_scope

log = logging.getLogger(__name__)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    cfg = load_config()
    init_engine(cfg.database_url)
    redis_clients.init_redis(cfg.redis_durable_url, cfg.redis_cache_url, allow_fallback=not cfg.is_production)
    with session_scope() as session:
        row = server.collect_sample(session)
        if datetime.now().minute == 0:
            log.info("pruned %s old samples", server.prune(session))
        log.info("cpu %.0f%% memory %.0f%% swap %.0f%% requests/min %s", row.cpu_pct, row.mem_pct, row.swap_pct, row.req_count)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
