from __future__ import annotations

import csv
from decimal import Decimal
from pathlib import Path

from sqlalchemy import delete, select

from app.gym.models import GymExercise, GymPlanEntry, GymSetLog, GymWeeklyReview
from app.platform.config import load_config
from app.platform.db import init_engine, session_scope

DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "gym"
CSV_PATH = DATA_DIR / "gym_exercises.csv"


def _bool(v: str) -> bool:
    return v.strip().upper() == "TRUE"


def _weight(v: str):
    v = v.strip()
    return Decimal(v) if v else None


def _row_to_fields(r: dict) -> dict:
    return dict(
        exercise_key=r["exercise_key"], name=r["name"], category=r["category"], muscle_group=r["muscle_group"],
        sub_muscle=r["sub_muscle"], secondary_muscles=r["secondary_muscles"], equipment=r["equipment"],
        movement_type=r["movement_type"], load_type=r["load_type"], per_side=_bool(r["per_side"]),
        level=r["level"], priority=int(r["priority"]), instructions=r["instructions"],
        start_weight_kg=_weight(r["start_weight_kg"]), levelup_weight_kg=_weight(r["levelup_weight_kg"]),
        has_gif=_bool(r["has_gif"]), is_curated=_bool(r["is_curated"]), source=r["source"],
        review_flag=_bool(r["review_flag"]), review_note=r["review_note"],
    )


def load_gym_exercises(session, path: Path = CSV_PATH) -> int:
    with open(path, encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    existing = {e.exercise_id: e for e in session.scalars(select(GymExercise))}
    for r in rows:
        fields = _row_to_fields(r)
        row = existing.get(r["exercise_id"])
        if row is None:
            session.add(GymExercise(exercise_id=r["exercise_id"], **fields))
        else:
            for k, v in fields.items():
                setattr(row, k, v)
    session.flush()
    gone = set(existing) - {r["exercise_id"] for r in rows}
    for exercise_id in gone:
        used = any(session.scalar(select(m.exercise_id).where(m.exercise_id == exercise_id).limit(1))
                   for m in (GymPlanEntry, GymSetLog, GymWeeklyReview))
        if not used:
            session.execute(delete(GymExercise).where(GymExercise.exercise_id == exercise_id))
    session.flush()
    return len(rows)


def main() -> int:
    cfg = load_config()
    init_engine(cfg.database_url)
    with session_scope() as s:
        n = load_gym_exercises(s)
    print(f"gym exercises {n:5}  (upserted from {CSV_PATH.name})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
