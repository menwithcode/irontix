from __future__ import annotations

import csv
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache

from sqlalchemy import case, delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.activity import service as activity_service
from app.gym import levels, per_set, rest_credits
from app.gym import levels as _levels_mod
from app.gym.loader import DATA_DIR
from app.gym.models import (
    CATEGORIES, LEVELS, PLAN_CODES, GymExercise, GymPlanEntry, GymProfile, GymRecoveryLog, GymSetLog,
    GymWaterLog, GymPause, GymWeeklyReview, GymRecoveryWeek, GymRestCredit, GymExerciseLevel, GymLevelPrompt,
)
from app.platform.errors import Conflict, NotFound, ValidationError

DEFAULT_SETS = 3
REP_FLOOR = 7
REP_CEILING = 13
WEIGHT_STEP = 5.0
MAX_SETS_PER_LOG = 20
MAX_PAGE = 100
IST = timezone(timedelta(hours=5, minutes=30))
WEEKDAYS = ('Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun')
ROTATION = ('push', 'pull', 'legs')
MAX_RECOVERY_PICKS = 10


def _read(name: str) -> list[dict]:
    with open(DATA_DIR / name, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


@lru_cache(maxsize=1)
def level_config() -> dict[str, dict]:
    out = {}
    for r in _read("levels.csv"):
        out[r["level"]] = {
            "label": r["onboarding_label"], "order": int(r["sort_order"]),
            "visible": r["visible_levels"].split("|"),
            "counts": {"push": int(r["exercises_push"]), "pull": int(r["exercises_pull"]),
                       "legs": int(r["exercises_legs"])},
        }
    return out


@lru_cache(maxsize=1)
def muscles_by_category() -> dict[str, list[str]]:
    out: dict[str, list[str]] = {c: [] for c in CATEGORIES}
    for r in sorted(_read("muscle_groups.csv"), key=lambda r: int(r["sort_order"])):
        out[r["category"]].append(r["muscle_group"])
    return out


@lru_cache(maxsize=1)
def plan_templates() -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for r in _read("plan_templates_ppl.csv"):
        out.setdefault(r["plan_code"], []).append(
            {"day_number": int(r["day_number"]), "weekday": r["weekday"], "category": r["category"]})
    return out


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _f(v) -> float | None:
    return None if v is None else float(v)


def exercise_out(ex: GymExercise) -> dict:
    return {
        "exercise_id": ex.exercise_id, "exercise_key": ex.exercise_key, "name": ex.name,
        "category": ex.category, "muscle_group": ex.muscle_group, "sub_muscle": ex.sub_muscle,
        "secondary_muscles": [m.strip() for m in ex.secondary_muscles.split(",") if m.strip()],
        "equipment": ex.equipment, "movement_type": ex.movement_type, "load_type": ex.load_type,
        "per_side": ex.per_side, "level": ex.level, "is_curated": ex.is_curated,
        "is_assisted": ex.is_assisted, "steps": ex.steps, "gif_url": ex.gif_url,
        "start_weight_kg": _f(ex.start_weight_kg), "levelup_weight_kg": _f(ex.levelup_weight_kg),
    }


def _entry_out(entry: GymPlanEntry, ex: GymExercise) -> dict:
    awaiting = entry.ceiling_reached_at is not None and not entry.ceiling_dismissed
    return {
        "entry_id": entry.id, "day_category": entry.day_category, "position": entry.position,
        "sets": entry.sets, "target_reps": entry.target_reps, "rep_range": [REP_FLOOR, REP_CEILING],
        "working_weight_kg": _f(entry.working_weight_kg),
        "locked": bool(entry.locked), "adjust_note": entry.adjust_note, "week": None,
        "ceiling": {"levelup_weight_kg": _f(ex.levelup_weight_kg), "reached": entry.ceiling_reached_at is not None,
                    "awaiting_choice": awaiting},
        "exercise": exercise_out(ex),
    }


def get_profile(session: Session, user_id: str) -> GymProfile:
    prof = session.get(GymProfile, user_id)
    if prof is None:
        # A new person's web app asks for the profile, plan, today and dashboard at the same moment. Each one used to
        # try to insert the row and the losers failed with a duplicate-key error. "Do nothing if it exists" lets the
        # losers carry on and read the row the winner made.
        session.execute(pg_insert(GymProfile).values(user_id=user_id, level="easy", plan_code="ppl_3day")
                        .on_conflict_do_nothing(index_elements=["user_id"]))
        session.flush()
        prof = session.get(GymProfile, user_id)
    return prof


def _lock_profile(session: Session, user_id: str) -> GymProfile:
    """Make the actions that rebuild or pause a person's plan one at a time per person: a second request for the same
    person waits for the first to finish and then sees its result (so a double tap cannot duplicate anything)."""
    get_profile(session, user_id)
    return session.execute(select(GymProfile).where(GymProfile.user_id == user_id)
                           .with_for_update().execution_options(populate_existing=True)).scalar_one()


def profile_out(prof: GymProfile) -> dict:
    cfg = level_config()
    return {"level": prof.level, "plan_code": prof.plan_code, "age": prof.age,
            "onboarded": prof.onboarded_at is not None,
            "tour_seen": prof.tour_seen_at is not None,
            "levels": [{"level": k, "label": v["label"], "visible_levels": v["visible"],
                        "exercises_per_day": v["counts"]} for k, v in sorted(cfg.items(), key=lambda kv: kv[1]["order"])],
            "plan_codes": list(PLAN_CODES)}


def mark_tour_seen(session: Session, user_id: str) -> dict:
    """The feature tour was shown to this person: remember it, so it never shows again on any phone or browser. Safe to repeat."""
    prof = get_profile(session, user_id)
    if prof.tour_seen_at is None:
        prof.tour_seen_at = _now()
        session.flush()
    return {"tour_seen": True}


def set_profile(session: Session, user_id: str, *, level: str | None = None,
                plan_code: str | None = None, age=None) -> GymProfile:
    if level is not None and level not in LEVELS:
        raise ValidationError(f"level must be one of {', '.join(LEVELS)}.")
    if plan_code is not None and plan_code not in PLAN_CODES:
        raise ValidationError(f"plan_code must be one of {', '.join(PLAN_CODES)}.")
    if age is not None and (isinstance(age, bool) or not isinstance(age, int) or not 1 <= age <= 120):
        raise ValidationError("Age must be a whole number between 1 and 120.")
    prof = get_profile(session, user_id)
    if age is not None:
        prof.age = age
    if level is not None:
        prof.level = level
    if plan_code is not None:
        prof.plan_code = plan_code
    session.flush()
    return prof


def _pick_day(session: Session, category: str, level: str) -> list[GymExercise]:
    visible = level_config()[level]["visible"]
    target = level_config()[level]["counts"][category]
    rows = session.scalars(select(GymExercise).where(
        GymExercise.category == category, GymExercise.is_curated.is_(True), GymExercise.level.in_(visible))).all()

    def rank(ex: GymExercise):
        return (ex.level != level, -LEVELS.index(ex.level), ex.priority, ex.exercise_id)

    queues = {m: sorted([e for e in rows if e.muscle_group == m], key=rank) for m in muscles_by_category()[category]}
    picked: list[GymExercise] = []
    while len(picked) < target and any(queues.values()):
        for m in muscles_by_category()[category]:
            if len(picked) >= target:
                break
            if queues[m]:
                picked.append(queues[m].pop(0))
    return sorted(picked, key=lambda e: 0 if e.movement_type == "compound" else 1)


def generate_plan(session: Session, user_id: str, *, level: str | None = None,
                  plan_code: str | None = None) -> dict:
    _lock_profile(session, user_id)
    if per_set.enabled() and session.scalar(select(GymLevelPrompt.id).where(
            GymLevelPrompt.user_id == user_id, GymLevelPrompt.kind == "level_up", GymLevelPrompt.resolved_at.is_(None)).limit(1)) is not None:
        raise Conflict("Answer your level-up choices before rebuilding your plan.", code="level_choice_required")
    prof = set_profile(session, user_id, level=level, plan_code=plan_code)
    session.execute(delete(GymPlanEntry).where(GymPlanEntry.user_id == user_id))
    session.execute(delete(GymLevelPrompt).where(GymLevelPrompt.user_id == user_id))      # a new plan starts at the start weights:
    session.execute(delete(GymExerciseLevel).where(GymExerciseLevel.user_id == user_id))  # old choices and levels no longer apply
    session.flush()
    window = cycle_start(prof, today_ist())                       # the first review covers the window the plan was made in
    for category in CATEGORIES:
        for pos, ex in enumerate(_pick_day(session, category, prof.level), start=1):
            session.add(GymPlanEntry(
                user_id=user_id, day_category=category, position=pos, exercise_id=ex.exercise_id,
                sets=DEFAULT_SETS, target_reps=per_set.start_reps(ex), working_weight_kg=ex.start_weight_kg,
                added_week=window, last_review_week=window))
    session.flush()
    return get_plan(session, user_id)


def get_plan(session: Session, user_id: str) -> dict:
    prof = get_profile(session, user_id)
    run_weekly_review(session, user_id)
    rows = session.execute(
        select(GymPlanEntry, GymExercise).join(GymExercise, GymExercise.exercise_id == GymPlanEntry.exercise_id)
        .where(GymPlanEntry.user_id == user_id)
        .order_by(GymPlanEntry.day_category, GymPlanEntry.position)).all()
    days: dict[str, list[dict]] = {c: [] for c in CATEGORIES}
    for entry, ex in rows:
        days[entry.day_category].append(_entry_out(entry, ex))
    window = cycle_start(prof, today_ist())
    progress = _this_week_progress(session, user_id, today_ist(), window)
    excused = rest_credits.excused_by_category(session, user_id, window, prof)
    for c in days:
        for e in days[c]:
            e["week"] = {"sessions_done": progress.get(e["exercise"]["exercise_id"], 0),
                         "expected": max(0, _expected_sessions(prof.plan_code, c) - excused.get(c, 0))}
    if per_set.enabled():
        per_set.attach(session, user_id, days)
    return {"level": prof.level, "plan_code": prof.plan_code, "schedule": plan_templates()[prof.plan_code],
            "days": days}


def _int(value, name: str, default: int, lo: int, hi: int) -> int:
    if value in (None, ""):
        return default
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise ValidationError(f"{name} must be a whole number.")
    return max(lo, min(hi, n))


def search_exercises(session: Session, *, q: str = "", category: str | None = None,
                     muscle_group: str | None = None, level: str | None = None, equipment: str | None = None,
                     curated: bool | None = None, exclude_ids: set[str] | None = None,
                     min_level: str | None = None, levels: list[str] | None = None, limit=30, offset=0) -> dict:
    if category and category not in CATEGORIES:
        raise ValidationError(f"category must be one of {', '.join(CATEGORIES)}.")
    if level and level not in LEVELS:
        raise ValidationError(f"level must be one of {', '.join(LEVELS)}.")
    levels = [l for l in (levels or []) if l]
    bad = [l for l in levels if l not in LEVELS]
    if bad:
        raise ValidationError(f"levels must be from {', '.join(LEVELS)}.")
    q = (q or "").strip()
    if len(q) > 80:
        raise ValidationError("Search text is too long.")
    limit = _int(limit, "limit", 30, 1, MAX_PAGE)
    offset = _int(offset, "offset", 0, 0, 100000)

    stmt = select(GymExercise)
    if q:
        esc = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        like = f"%{esc}%"
        stmt = stmt.where(or_(*(c.ilike(like, escape="\\") for c in (
            GymExercise.name, GymExercise.muscle_group, GymExercise.sub_muscle,
            GymExercise.secondary_muscles, GymExercise.equipment))))
    if category:
        stmt = stmt.where(GymExercise.category == category)
    if muscle_group:
        stmt = stmt.where(GymExercise.muscle_group == muscle_group)
    if level:
        stmt = stmt.where(GymExercise.level == level)
    if min_level:
        stmt = stmt.where(GymExercise.level.in_(LEVELS[LEVELS.index(min_level):]))
    if levels:
        stmt = stmt.where(GymExercise.level.in_(levels))
    if equipment:
        stmt = stmt.where(GymExercise.equipment == equipment)
    if curated is not None:
        stmt = stmt.where(GymExercise.is_curated.is_(curated))
    if exclude_ids:
        stmt = stmt.where(GymExercise.exercise_id.not_in(exclude_ids))

    total = session.scalar(select(func.count()).select_from(stmt.subquery()))
    level_rank = case(*[(GymExercise.level == l, i) for i, l in enumerate(LEVELS)], else_=9)
    rows = session.scalars(stmt.order_by(GymExercise.is_curated.desc(), level_rank, GymExercise.priority,
                                         GymExercise.name).limit(limit).offset(offset)).all()
    return {"total": total, "limit": limit, "offset": offset, "items": [exercise_out(e) for e in rows]}


def get_exercise(session: Session, exercise_id: str) -> dict:
    ex = session.get(GymExercise, exercise_id)
    if ex is None:
        raise NotFound("Exercise not found.")
    return exercise_out(ex)


def _own_entry(session: Session, user_id: str, entry_id: int) -> tuple[GymPlanEntry, GymExercise]:
    entry = session.get(GymPlanEntry, entry_id)
    if entry is None or entry.user_id != user_id:
        raise NotFound("That exercise is not in your plan.")
    return entry, session.get(GymExercise, entry.exercise_id)


def _plan_exercise_ids(session: Session, user_id: str) -> set[str]:
    return set(session.scalars(select(GymPlanEntry.exercise_id).where(GymPlanEntry.user_id == user_id)))


def alternatives(session: Session, user_id: str, entry_id: int, *, q: str = "", level: str | None = None,
                 levels: list[str] | None = None, equipment: str | None = None, curated: bool | None = None,
                 limit=30, offset=0) -> dict:
    _, ex = _own_entry(session, user_id, entry_id)
    out = search_exercises(session, q=q, muscle_group=ex.muscle_group, level=level, levels=levels,
                           equipment=equipment,
                           curated=curated, exclude_ids=_plan_exercise_ids(session, user_id),
                           limit=limit, offset=offset)
    out["muscle_group"] = ex.muscle_group
    return out


def swap_exercise(session: Session, user_id: str, entry_id: int, new_exercise_id: str, *, _internal: bool = False,
                  confirm_unlock: bool = False) -> dict:
    _lock_profile(session, user_id)                 # plan changes go one at a time per person (two at once could put the same exercise in twice)
    entry, old = _own_entry(session, user_id, entry_id)
    if not _internal:
        _require_level_choice(session, user_id, old, "swapping it")
        if entry.locked and not confirm_unlock:
            # A swap makes a different exercise, so the lock is removed. The person must confirm it first.
            raise Conflict("This exercise is kept fixed. Swapping it removes the lock, and the new exercise updates automatically.",
                           code="exercise_locked")
    new = session.get(GymExercise, new_exercise_id)
    if new is None:
        raise NotFound("Exercise not found.")
    if new.exercise_id == old.exercise_id:
        raise ValidationError("That exercise is already in your plan in this spot.")
    if new.muscle_group != old.muscle_group:
        raise ValidationError(f"Pick an exercise that targets the same muscle group ({old.muscle_group}).")
    if new.exercise_id in _plan_exercise_ids(session, user_id):
        raise Conflict("That exercise is already in your plan.")
    entry.exercise_id = new.exercise_id
    entry.working_weight_kg = new.start_weight_kg
    entry.target_reps = per_set.start_reps(new)
    per_set.reset(session, entry.id)
    entry.ceiling_reached_at = None
    entry.ceiling_dismissed = False
    entry.snap_date = None
    entry.locked, entry.adjust_note = False, None
    entry.added_week = cycle_start(get_profile(session, user_id), today_ist())
    entry.last_review_week = entry.added_week                     # judged when this window closes, from the sets logged since the swap
    session.flush()
    return _entry_out(entry, new)


SUGGEST_COUNT = 5


def swap_suggestions(session: Session, user_id: str, entry_id: int, limit: int = SUGGEST_COUNT) -> dict:
    """The best replacements for one plan exercise: the same muscle group at the same level, not already in
    the plan, recommended ones first, then closest (same focus area, same movement and equipment). When nothing else fits,
    the exercise itself is the best choice and `keep_current` is true."""
    _, ex = _own_entry(session, user_id, entry_id)
    rows = session.scalars(select(GymExercise).where(
        GymExercise.muscle_group == ex.muscle_group, GymExercise.level == ex.level,
        GymExercise.exercise_id.not_in(_plan_exercise_ids(session, user_id) | {ex.exercise_id}))).all()

    def score(c: GymExercise) -> tuple:
        # recommended exercises always come first, then the closest match
        pts = (3 if c.sub_muscle and c.sub_muscle == ex.sub_muscle else 0)             + (1 if c.movement_type == ex.movement_type else 0) + (1 if c.equipment == ex.equipment else 0)
        return (not c.is_curated, -pts, c.priority, c.exercise_id)

    def reason(c: GymExercise) -> str:
        same_focus = bool(c.sub_muscle) and c.sub_muscle == ex.sub_muscle
        if c.is_curated:
            return f"Recommended, same {c.sub_muscle} focus, same level" if same_focus else "Recommended, same muscle and level"
        return f"Same {c.sub_muscle} focus, same level" if same_focus else "Same muscle and level"

    top = sorted(rows, key=score)[:max(1, min(int(limit), 10))]
    if not top:
        return {"suggested": [], "keep_current": True, "muscle_group": ex.muscle_group, "level": ex.level,
                "current": {**exercise_out(ex), "reason": f"No other {ex.muscle_group} exercise at this level is free, so this one is best for you"}}
    return {"suggested": [{**exercise_out(c), "reason": reason(c)} for c in top], "keep_current": False,
            "muscle_group": ex.muscle_group, "level": ex.level, "current": None}


MAX_EXERCISES_PER_DAY = 12


def add_exercise(session: Session, user_id: str, exercise_id: str) -> dict:
    """Add a library exercise to the end of its day (push, pull or legs) in the lifter's plan."""
    _lock_profile(session, user_id)
    ex = session.get(GymExercise, exercise_id)
    if ex is None:
        raise NotFound("Exercise not found.")
    if ex.exercise_id in _plan_exercise_ids(session, user_id):
        raise Conflict("That exercise is already in your plan.")
    count, last = session.execute(
        select(func.count(), func.coalesce(func.max(GymPlanEntry.position), 0))
        .where(GymPlanEntry.user_id == user_id, GymPlanEntry.day_category == ex.category)).one()
    if count >= MAX_EXERCISES_PER_DAY:
        raise ValidationError(f"A {ex.category} day can have at most {MAX_EXERCISES_PER_DAY} exercises. Remove one first.")
    week = cycle_start(get_profile(session, user_id), today_ist())
    entry = GymPlanEntry(
        user_id=user_id, day_category=ex.category, position=last + 1, exercise_id=ex.exercise_id,
        sets=DEFAULT_SETS, target_reps=per_set.start_reps(ex), working_weight_kg=ex.start_weight_kg,
        added_week=week, last_review_week=week)
    session.add(entry)
    session.flush()
    return _entry_out(entry, ex)


def remove_exercise(session: Session, user_id: str, entry_id: int) -> dict:
    """Take an exercise out of the plan. History (logged sets, weekly reviews) is kept."""
    _lock_profile(session, user_id)
    entry, gone = _own_entry(session, user_id, entry_id)
    _require_level_choice(session, user_id, gone, "removing it")
    category = entry.day_category
    left = session.scalar(select(func.count()).select_from(GymPlanEntry).where(
        GymPlanEntry.user_id == user_id, GymPlanEntry.day_category == category))
    if left <= 1:
        raise ValidationError(f"Your {category} day needs at least one exercise. Swap it instead.")
    session.delete(entry)
    session.flush()
    rest = session.scalars(select(GymPlanEntry).where(
        GymPlanEntry.user_id == user_id, GymPlanEntry.day_category == category)
        .order_by(GymPlanEntry.position, GymPlanEntry.id)).all()
    for pos, row in enumerate(rest, start=1):
        row.position = pos
    session.flush()
    return {"removed": True, "day_category": category}


def suggest_exercises(session: Session, user_id: str, *, category: str | None = None,
                      muscle_group: str | None = None, levels: list[str] | None = None,
                      equipment: str | None = None, limit: int = SUGGEST_COUNT) -> dict:
    """The best few exercises to add for the chosen filters: never above the lifter's level, never ones
    already in the plan, recommended exercises first, then the lifter's own level, compound lifts and muscles that
    have few exercises in the plan."""
    if category and category not in CATEGORIES:
        raise ValidationError(f"category must be one of {', '.join(CATEGORIES)}.")
    levels = [l for l in (levels or []) if l]
    if any(l not in LEVELS for l in levels):
        raise ValidationError(f"levels must be from {', '.join(LEVELS)}.")
    prof = get_profile(session, user_id)
    visible = level_config()[prof.level]["visible"]
    if per_set.enabled() and muscle_group:                      # with levels per muscle, the muscle's own level sets the cap
        m_idx = _levels_mod.muscle_level_idx(session, user_id, muscle_group)
        if m_idx is not None:
            visible = list(LEVELS[:m_idx + 1])
    # `levels` are the levels the lifter is looking at; suggestions never go above the lifter's own level
    allowed = [l for l in visible if not levels or l in levels]
    stmt = select(GymExercise).where(GymExercise.level.in_(allowed))
    if category:
        stmt = stmt.where(GymExercise.category == category)
    if muscle_group:
        stmt = stmt.where(GymExercise.muscle_group == muscle_group)
    if equipment:
        stmt = stmt.where(GymExercise.equipment == equipment)
    in_plan = _plan_exercise_ids(session, user_id)
    if in_plan:
        stmt = stmt.where(GymExercise.exercise_id.not_in(in_plan))
    rows = session.scalars(stmt).all()
    in_plan_count: dict[tuple[str, str], int] = {}
    for cat, mg, n in session.execute(
            select(GymPlanEntry.day_category, GymExercise.muscle_group, func.count())
            .join(GymExercise, GymExercise.exercise_id == GymPlanEntry.exercise_id)
            .where(GymPlanEntry.user_id == user_id)
            .group_by(GymPlanEntry.day_category, GymExercise.muscle_group)).all():
        in_plan_count[(cat, mg)] = n

    def have(ex: GymExercise) -> int:
        return in_plan_count.get((ex.category, ex.muscle_group), 0)

    def score(ex: GymExercise) -> tuple:
        # recommended exercises always come first, then the best fit for this lifter
        pts = (2 if ex.level == prof.level else 0) + (1 if ex.movement_type == "compound" else 0)             + (2 if have(ex) <= 1 else 0)
        return (not ex.is_curated, -pts, ex.priority, ex.exercise_id)

    def reason(ex: GymExercise) -> str:
        n = have(ex)
        parts = ["Recommended"] if ex.is_curated else []
        if ex.level == prof.level:
            parts.append("matches your level")
        if n == 0:
            parts.append(f"your plan has no {ex.muscle_group} exercise yet")
        elif n == 1:
            parts.append(f"your plan has only 1 {ex.muscle_group} exercise")
        if not parts:
            parts.append("compound lift" if ex.movement_type == "compound" else "good extra work")
        text = ", ".join(parts)
        return text[0].upper() + text[1:]

    top = sorted(rows, key=score)[:max(1, min(int(limit), 10))]
    return {"suggested": [{**exercise_out(ex), "reason": reason(ex)} for ex in top]}


def _validate_sets(raw) -> list[dict]:
    if not isinstance(raw, list) or not raw:
        raise ValidationError("sets must be a non-empty list.")
    if len(raw) > MAX_SETS_PER_LOG:
        raise ValidationError(f"At most {MAX_SETS_PER_LOG} sets can be logged at once.")
    out = []
    for i, s in enumerate(raw, start=1):
        if not isinstance(s, dict):
            raise ValidationError(f"Set {i}: expected an object with reps and weight_kg.")
        reps, weight = s.get("reps"), s.get("weight_kg")
        if isinstance(reps, bool) or not isinstance(reps, int) or not 1 <= reps <= 100:
            raise ValidationError(f"Set {i}: reps must be a whole number from 1 to 100.")
        if weight is not None:
            if isinstance(weight, bool) or not isinstance(weight, (int, float)) or not 0 <= weight <= 1000:
                raise ValidationError(f"Set {i}: weight_kg must be a number from 0 to 1000.")
            weight = round(float(weight), 2)
        out.append({"reps": reps, "weight_kg": weight})
    return out


def _next_level(level: str) -> str | None:
    i = LEVELS.index(level)
    return LEVELS[i + 1] if i + 1 < len(LEVELS) else None


def _milestone(session: Session, user_id: str, entry: GymPlanEntry, ex: GymExercise, kind: str) -> dict:
    prof = get_profile(session, user_id)
    harder = LEVELS[LEVELS.index(ex.level) + 1:]
    suggestions = []
    if harder:
        suggestions = search_exercises(
            session, muscle_group=ex.muscle_group, min_level=harder[0],
            exclude_ids=_plan_exercise_ids(session, user_id), limit=5)["items"]
    if kind == "bodyweight":
        msg = f"You've reached full bodyweight on {ex.name}. Time to move up!"
    else:
        if ex.load_type == "bodyweight_added":
            msg = f"You can now add {float(ex.levelup_weight_kg):g} kg on {ex.name}. Time to level up!"
        else:
            msg = f"You've hit {float(ex.levelup_weight_kg):g} kg on {ex.name} - you've mastered this one."
    return {"type": kind, "message": msg, "exercise": ex.name, "current_level": prof.level,
            "next_level": _next_level(prof.level), "suggestions": suggestions,
            "options": ["swap", "level_up", "continue"]}


def _typical_weight(session: Session, user_id: str, ex: GymExercise, entry: GymPlanEntry,
                    exclude_day: date | None = None) -> float | None:
    """The lifter's usual weight on this exercise: the middle value of their last 9 sets, or the plan weight when there
    is no history. Real recovery sets (light sets on a recovery day or inside a recovery week) are left out, because
    they are a planned easy day and say nothing about the usual weight. Every other set counts, including lighter
    sessions done without any recovery left (the person is simply lifting less, so the average follows them)."""
    q = select(GymSetLog.weight_kg, GymSetLog.logged_on, GymSetLog.flag).where(
        GymSetLog.user_id == user_id, GymSetLog.exercise_id == ex.exercise_id, GymSetLog.weight_kg.is_not(None))
    if exclude_day is not None:
        q = q.where(GymSetLog.logged_on != exclude_day)
    rows = session.execute(q.order_by(GymSetLog.logged_on.desc(), GymSetLog.id.desc()).limit(80)).all()
    if rows:
        rec_days = _recovery_days(session, user_id, min(r[1] for r in rows))
        rec_weeks = recovery_week_rows(session, user_id)
        rows = [r for r in rows if not (r[2] == "light" and (r[1] in rec_days or _week_start(r[1]) in rec_weeks))]
    vals = sorted(float(r[0]) for r in rows[:9])
    if not vals:
        return _f(entry.working_weight_kg)
    mid = len(vals) // 2
    return vals[mid] if len(vals) % 2 else (vals[mid - 1] + vals[mid]) / 2


def _last_flag(session: Session, user_id: str, ex: GymExercise, exclude_day: date | None) -> str | None:
    q = select(GymSetLog.logged_on).where(GymSetLog.user_id == user_id, GymSetLog.exercise_id == ex.exercise_id)
    if exclude_day is not None:
        q = q.where(GymSetLog.logged_on != exclude_day)
    last = session.scalar(q.order_by(GymSetLog.logged_on.desc()).limit(1))
    if last is None:
        return None
    return session.scalar(select(GymSetLog.flag).where(
        GymSetLog.user_id == user_id, GymSetLog.exercise_id == ex.exercise_id, GymSetLog.logged_on == last,
        GymSetLog.flag.is_not(None)).limit(1))


def _flag_sets(ex: GymExercise, sets: list[dict], avg, last_flag: str | None) -> list[str | None]:
    """Much lighter (25% or more below your usual weight) or much heavier (50% and 5 kg above).
    A second session in a row of the same kind is your new normal, so it is not flagged again."""
    if ex.is_assisted or not avg or avg <= 0:
        return [None] * len(sets)
    drop, rise = max(2.5, avg * 0.25), max(5.0, avg * 0.5)
    out: list[str | None] = []
    for s in sets:
        w = s["weight_kg"]
        kind = None
        if w is not None:
            if avg - w >= drop:
                kind = "light"
            elif w - avg >= rise:
                kind = "heavy"
        out.append(None if kind == last_flag else kind)
    return out


def _recovery_left(session: Session, user_id: str, plan_code: str, day: date) -> bool:
    """Can a light session still be this week's recovery? Only on the 6-day plan, and only while no other day of the
    week has used it. The 3-day plan has no recovery day, only a recovery week the person starts."""
    if plan_code != "ppl_6day":
        return False
    wk = _week_start(day)
    return not any(_week_start(d) == wk and d != day for d in _recovery_days(session, user_id, wk))


def _confirm_response(entry: GymPlanEntry, avg, sets: list[dict], flags: list[str | None]) -> dict:
    return {"status": "confirm_weights", "saved": False, "average_kg": None if avg is None else round(avg, 1),
            "outliers": [{"set": i + 1, "weight_kg": s["weight_kg"], "kind": f}
                         for i, (s, f) in enumerate(zip(sets, flags)) if f]}


def _require_level_choice(session: Session, user_id: str, ex: GymExercise, action: str = "logging it") -> None:
    """An exercise with an open level-up choice cannot be logged, swapped or removed until the person answers it
    (keep or replace). The screen shows the pop-up; this is the safety net for another device or an older app."""
    if per_set.enabled() and _levels_mod.has_pending(session, user_id, ex.exercise_id):
        raise Conflict(f"Choose how to level up this exercise before {action}.", code="level_choice_required")


def log_sets(session: Session, user_id: str, entry_id: int, raw_sets, confirmed: bool = False) -> dict:
    sets = _validate_sets(raw_sets)
    run_weekly_review(session, user_id)
    entry, ex = _own_entry(session, user_id, entry_id)
    _require_level_choice(session, user_id, ex)
    _lock_profile(session, user_id)                 # saves for one person go one at a time, so two at once cannot both insert
    day = today_ist()
    if session.scalar(select(func.count()).select_from(GymSetLog).where(
            GymSetLog.user_id == user_id, GymSetLog.exercise_id == ex.exercise_id, GymSetLog.logged_on == day)):
        # Sets for this exercise are already saved today: a second save (double tap, retry, second device) is an edit that
        # replaces them. The same sets sent twice therefore leave the same sets once.
        return replace_today_sets(session, user_id, entry_id, raw_sets, confirmed=confirmed)
    for s in sets:
        if s["weight_kg"] is None:
            s["weight_kg"] = _f(entry.working_weight_kg)
    avg = _typical_weight(session, user_id, ex, entry)
    flags = _flag_sets(ex, sets, avg, _last_flag(session, user_id, ex, None))
    rweek = recovery_week_active(session, user_id, day)
    if rweek:
        flags = ["heavy" if f == "heavy" else "light" for f in flags]      # a recovery week: nothing is judged, no questions
    elif any(flags) and not confirmed:
        return _confirm_response(entry, avg, sets, flags)
    plan_code = get_profile(session, user_id).plan_code
    light_session = not rweek and bool(flags) and all(f == "light" for f in flags)        # the whole session was light
    recovery_left = light_session and _recovery_left(session, user_id, plan_code, day)
    offer_recovery_week = light_session and not (plan_code == "ppl_6day" and recovery_left)
    if light_session and not recovery_left:
        flags = [None] * len(flags)                  # no recovery left: this is simply a lighter session and it counts

    resumed = end_pause(session, user_id) if active_pause(session, user_id) is not None else None
    if entry.snap_date != day:
        entry.snap_date, entry.snap_target_reps = day, entry.target_reps
        entry.snap_weight, entry.snap_ceiling_reached_at = entry.working_weight_kg, entry.ceiling_reached_at
        entry.snap_ceiling_dismissed = entry.ceiling_dismissed

    prior = [_pr_score(ex, w, r) for w, r in session.execute(
        select(GymSetLog.weight_kg, GymSetLog.reps).where(
            GymSetLog.user_id == user_id, GymSetLog.exercise_id == ex.exercise_id)).all()]
    top = max(sets, key=lambda x: _pr_score(ex, x["weight_kg"], x["reps"]))
    new_record = None
    if (prior or "heavy" in flags) and _pr_score(ex, top["weight_kg"], top["reps"]) > max(prior, default=-1):
        new_record = {"exercise": ex.name, "weight_kg": top["weight_kg"], "reps": top["reps"]}
    for n, (s, f) in enumerate(zip(sets, flags), start=1):
        session.add(GymSetLog(user_id=user_id, exercise_id=ex.exercise_id, logged_on=day, set_number=n,
                              reps=s["reps"], weight_kg=s["weight_kg"], flag=f))

    result = {"status": "saved", "entry_id": entry.id, "logged_sets": len(sets), "progression": {"type": "none"},
              "milestone": None, "new_record": new_record, "resumed": resumed,
              "flags": {"heavy": flags.count("heavy"), "light": flags.count("light")}}
    session.flush()
    credit = rest_credits.on_lift_logged(session, user_id, day)
    if credit:
        result["rest_credit"] = credit
    if offer_recovery_week:
        result["recovery_week_offer"] = True                          # a light session on the 3-day plan: offer a recovery week
    normal = [s for s, f in zip(sets, flags) if f is None]
    if not normal:
        heavy_only = "heavy" in flags and "light" not in flags
        message = "Saved. That heavy set doesn't change your weekly plan." if heavy_only and not new_record else ""
        if rweek:
            message = "Recovery week: nice and easy. This won't change your plan."
        elif "light" in flags:
            wk = _week_start(day)
            if get_profile(session, user_id).plan_code != "ppl_6day":
                result["recovery_week_offer"] = True                      # the 3-day plan has no recovery day, only a recovery week
                message = "Saved as a light day. It won't change your plan."
            elif any(_week_start(d) == wk for d in _recovery_days(session, user_id, wk)):
                result["recovery_week_offer"] = True
                message = "Saved. You've already used this week's recovery day."
            else:
                session.add(GymRecoveryLog(user_id=user_id, logged_on=day, exercise_ids=""))
                result["recovery_day"] = "used"
                message = "Saved. This counts as your recovery day this week."
        result["progression"] = {"type": "heavy" if heavy_only else "light", "message": message}
        session.flush()
        return result

    if entry.ceiling_reached_at is not None and not entry.ceiling_dismissed:
        result["progression"] = {"type": "paused", "message": "Choose how to level up (or continue) to keep progressing."}
        result["milestone"] = _milestone(session, user_id, entry, ex,
                                         "bodyweight" if ex.is_assisted else "ceiling")
        return result

    working = _f(entry.working_weight_kg)
    need = entry.sets
    ceiling = _f(ex.levelup_weight_kg)

    if ceiling is not None and not ex.is_assisted and not per_set.uses_engine(ex):    # the weekly update handles levels for these
        at_ceiling = [s for s in normal if (s["weight_kg"] or 0) >= ceiling and s["reps"] >= REP_FLOOR]
        if len(at_ceiling) >= need and not entry.ceiling_dismissed:
            entry.ceiling_reached_at = _now()
            entry.ceiling_dismissed = False
            result["milestone"] = _milestone(session, user_id, entry, ex, "ceiling")
            session.flush()
            return result

    adapted = None if per_set.uses_engine(ex) else _adapt_to_lifted(entry, ex, normal, working, need)   # the weekly update follows the person instead
    score = _session_score(ex, entry, [(s["weight_kg"], s["reps"]) for s in normal], padded=len(normal) == len(sets))
    session.flush()
    prof = get_profile(session, user_id)
    done = len(_counted_sessions(_week_logs(session, user_id, ex.exercise_id, cycle_start(prof, day), day)))
    expected = _expected_sessions(prof.plan_code, entry.day_category)
    hit = score * 100 >= PROGRESS_PCT
    result["session"] = {"score_pct": round(score * 100), "on_target": hit,
                         "sessions_this_week": done, "sessions_expected": expected}
    if adapted:
        result["progression"] = adapted
    else:
        tail = (f"On target. {done} of {expected} session{'s' if expected != 1 else ''} this week."
                + (" Your target moves up when the week closes." if done >= expected else "")) if hit else (
            f"Saved ({round(score * 100)}% of the plan). Hit {entry.target_reps} reps on every set to move up when the week closes.")
        result["progression"] = {"type": "logged", "message": tail}
    return result


def _norm_sets(rows) -> list[tuple]:
    return [(int(r), None if w is None else round(float(w), 2)) for r, w in rows]


def _check_base(session: Session, user_id: str, ex: GymExercise, day: date, base, sets: list[dict]) -> None:
    """An edit carries the sets the screen believes are saved (the 'base'). If another screen changed them since, the
    edit is refused instead of silently overwriting that change. An edit that already equals the stored sets (a retry
    after a lost reply) is accepted."""
    if base is None:
        return                                                      # an older app: the edit works as it always did
    if not isinstance(base, list) or len(base) > 60 or not all(
            isinstance(b, dict) and isinstance(b.get("reps"), int) and not isinstance(b.get("reps"), bool)
            and (b.get("weight_kg") is None or (isinstance(b.get("weight_kg"), (int, float)) and not isinstance(b.get("weight_kg"), bool)))
            for b in base):
        raise ValidationError("base must be a list of {reps, weight_kg}.")
    stored = _norm_sets(session.execute(select(GymSetLog.reps, GymSetLog.weight_kg).where(
        GymSetLog.user_id == user_id, GymSetLog.exercise_id == ex.exercise_id, GymSetLog.logged_on == day)
        .order_by(GymSetLog.id)).all())
    if stored != _norm_sets([(b["reps"], b.get("weight_kg")) for b in base]) and stored != _norm_sets([(s["reps"], s["weight_kg"]) for s in sets]):
        raise Conflict("This workout was changed on another device. Your edit was not saved. Reload to see the latest.",
                       code="workout_changed")


def replace_today_sets(session: Session, user_id: str, entry_id: int, raw_sets, confirmed: bool = False, base=None) -> dict:
    """Edit what was logged today for one exercise: the day's sets are replaced and progression is
    recomputed from the state the exercise had before today's first log."""
    sets = _validate_sets(raw_sets)
    _lock_profile(session, user_id)                 # edits go one at a time too
    entry, ex = _own_entry(session, user_id, entry_id)
    _require_level_choice(session, user_id, ex)
    day = today_ist()
    _check_base(session, user_id, ex, day, base, sets)
    for s_ in sets:
        if s_["weight_kg"] is None:
            s_["weight_kg"] = _f(entry.working_weight_kg)
    avg = _typical_weight(session, user_id, ex, entry, exclude_day=day)
    flags = _flag_sets(ex, sets, avg, _last_flag(session, user_id, ex, day))
    if any(flags) and not confirmed:
        return _confirm_response(entry, avg, sets, flags)
    mine = (GymSetLog.user_id == user_id, GymSetLog.exercise_id == ex.exercise_id, GymSetLog.logged_on == day)
    if session.scalar(select(func.count()).select_from(GymSetLog).where(*mine)) == 0:
        return log_sets(session, user_id, entry_id, raw_sets, confirmed=True)
    if entry.snap_date == day:
        entry.target_reps, entry.working_weight_kg = entry.snap_target_reps, entry.snap_weight
        entry.ceiling_reached_at = entry.snap_ceiling_reached_at
        entry.ceiling_dismissed = bool(entry.snap_ceiling_dismissed)
        entry.snap_date = None
    session.execute(delete(GymSetLog).where(*mine))
    session.flush()
    return log_sets(session, user_id, entry_id, raw_sets, confirmed=True)


def continue_past_ceiling(session: Session, user_id: str, entry_id: int) -> dict:
    entry, ex = _own_entry(session, user_id, entry_id)
    if entry.ceiling_reached_at is None:
        raise ValidationError("This exercise has not reached its ceiling.")
    entry.ceiling_dismissed = True
    session.flush()
    return _entry_out(entry, ex)


def purge_user_gym_data(session: Session, user_id: str) -> None:
    activity_service.purge_user_activities(session, user_id)
    for model in (GymSetLog, GymRecoveryLog, GymWaterLog, GymPause, GymWeeklyReview, GymRecoveryWeek, GymRestCredit, GymExerciseLevel, GymLevelPrompt, GymPlanEntry, GymProfile):
        session.execute(delete(model).where(model.user_id == user_id))


def today_ist() -> date:
    return datetime.now(IST).date()


def meta() -> dict:
    cfg = level_config()
    return {
        "levels": [{"level": k, "label": v["label"], "visible_levels": v["visible"],
                    "exercises_per_day": v["counts"]} for k, v in sorted(cfg.items(), key=lambda kv: kv[1]["order"])],
        "plan_codes": list(PLAN_CODES),
        "muscle_groups": muscles_by_category(), "schedules": plan_templates(),
        "rep_range": [REP_FLOOR, REP_CEILING], "default_sets": DEFAULT_SETS,
    }


def onboard(session: Session, user_id: str, *, age, level, plan_code) -> dict:
    if isinstance(age, bool) or not isinstance(age, int) or not 1 <= age <= 120:
        raise ValidationError("Age must be a whole number between 1 and 120.")
    _lock_profile(session, user_id)
    prof = set_profile(session, user_id, level=level, plan_code=plan_code)
    prof.age = age
    if prof.onboarded_at is None:
        prof.onboarded_at = _now()
    plan = generate_plan(session, user_id)
    return {"profile": profile_out(prof), "plan": plan}


def _lift_days(session: Session, user_id: str, since: date) -> dict[date, dict[str, int]]:
    rows = session.execute(
        select(GymSetLog.logged_on, GymExercise.category, func.count())
        .join(GymExercise, GymExercise.exercise_id == GymSetLog.exercise_id)
        .where(GymSetLog.user_id == user_id, GymSetLog.logged_on >= since)
        .group_by(GymSetLog.logged_on, GymExercise.category)).all()
    out: dict[date, dict[str, int]] = {}
    for d, cat, n in rows:
        out.setdefault(d, {})[cat] = n
    return out


def _recovery_days(session: Session, user_id: str, since: date) -> set[date]:
    return set(session.scalars(select(GymRecoveryLog.logged_on).where(
        GymRecoveryLog.user_id == user_id, GymRecoveryLog.logged_on >= since)))


def _week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


def cycle_start(prof: GymProfile, d: date) -> date:
    """First day of the person's own 7-day review window that holds `d`. Windows start on the day they signed up
    (IST), so a Wednesday sign-up closes its first window on Tuesday night. Streaks, the heat map and credit blocks
    still use Monday weeks."""
    anchor = prof.onboarded_at.astimezone(IST).date() if prof.onboarded_at else d
    return anchor + timedelta(days=7 * ((d - anchor).days // 7))


def _recovery_week_info(session: Session, user_id: str, on: date, prof: GymProfile, pause) -> dict:
    weeks = recovery_week_rows(session, user_id)
    active = _week_start(on) in weeks
    started = prof.onboarded_at is not None and (on - prof.onboarded_at.astimezone(IST).date()).days >= RECOVERY_WEEK_EVERY_DAYS
    last = max(weeks) if weeks else None
    due = last is None or (_week_start(on) - last).days >= RECOVERY_WEEK_EVERY_DAYS
    return {"active": active, "suggested": bool(started and due and not active and pause is None)}


def _credit_summary(session: Session, user_id: str, on: date) -> dict:
    st = rest_credits.status(session, user_id, on)
    return {"balance": st["balance"], "usable": st["usable"], "locked": st["locked"], "block": st["block"],
            "missed": st["missed"], "suggestion": st["suggestion"], "covered_today": on.isoformat() in st["covered"]}


def today_view(session: Session, user_id: str, on: date | None = None) -> dict:
    """What the lifter should do today. The muscle day slides: the next category is whatever follows the last
    one trained, so a skipped or recovery day never loses a workout."""
    on = on or today_ist()
    prof = get_profile(session, user_id)
    by_weekday = {WEEKDAYS.index(d["weekday"]): d["category"] for d in plan_templates()[prof.plan_code]}
    scheduled = by_weekday[on.weekday()]
    lifts = _lift_days(session, user_id, on - timedelta(days=60))
    rec = _recovery_days(session, user_id, on - timedelta(days=7))
    act = activity_service.activity_days(session, user_id, on - timedelta(days=7))
    cov = rest_credits.covered_days(session, user_id, on - timedelta(days=7), on + timedelta(days=7))
    pause = active_pause(session, user_id)
    past = sorted(d for d in lifts if d < on)
    last_cat = max(lifts[past[-1]], key=lifts[past[-1]].get) if past else None
    due = ROTATION[(ROTATION.index(last_cat) + 1) % 3] if last_cat else ROTATION[0]

    if pause is not None and on not in lifts:
        status, category = "paused", None
    elif on in lifts:
        status, category = "done", max(lifts[on], key=lifts[on].get)
    elif on in rec:
        status, category = "recovery_done", None
    elif on in cov:
        status, category = "rest_credit", None
    elif scheduled == "rest":
        status, category = "rest", None
    else:
        status, category = "lift", due
    wk = _week_start(on)
    recovery_used = any(_week_start(d) == wk for d in rec)
    show = category or due
    exercises = get_plan(session, user_id)["days"].get(show, [])
    logged: dict[str, list] = {}
    if exercises:
        for ex_id, reps, w, n in session.execute(
                select(GymSetLog.exercise_id, GymSetLog.reps, GymSetLog.weight_kg, GymSetLog.set_number)
                .where(GymSetLog.user_id == user_id, GymSetLog.logged_on == on)
                .order_by(GymSetLog.id)).all():
            logged.setdefault(ex_id, []).append({"set_number": n, "reps": reps, "weight_kg": _f(w)})
    for e in exercises:
        e["logged_today"] = logged.get(e["exercise"]["exercise_id"], [])
    exercises_done = sum(1 for e in exercises if e["logged_today"])
    if status == "done" and exercises_done < len(exercises):
        status = "lift"                                  # some exercises are still to do: keep the workout open
    cover = None
    yday = on - timedelta(days=1)
    started = prof.onboarded_at is not None and yday >= prof.onboarded_at.astimezone(IST).date()
    if (pause is None and started and prof.plan_code == "ppl_6day" and by_weekday[yday.weekday()] != "rest" and yday not in lifts and yday not in rec and yday not in act and yday not in cov
            and not any(_week_start(d) == _week_start(yday) for d in rec)):
        cover = {"date": yday.isoformat(), "category": by_weekday[yday.weekday()]}
    return {"date": on.isoformat(), "weekday": WEEKDAYS[on.weekday()], "status": status, "category": category,
            "recovery_cover": cover,
            "scheduled_category": scheduled, "next_category": due, "level": prof.level,
            "recovery_available": status in ("lift", "rest") and on not in lifts and not recovery_used and prof.plan_code == "ppl_6day",
            "progress": {"done": exercises_done, "total": len(exercises)},
            "recovery_used_this_week": recovery_used, "exercises": exercises,
            "pause": None if pause is None else {"reason": pause.reason, "since": pause.start_on.isoformat(),
                                                 "days": (on - pause.start_on).days + 1,
                                                 "freezes_streak": pause.reason in FREEZE_REASONS or on in rest_credits.protected_break_days(session, user_id, on, on),
                                                 "protected_days_left": None if pause.reason in FREEZE_REASONS else rest_credits.break_status(session, user_id, on)["protected_days_left"]},
            "recovery_week": _recovery_week_info(session, user_id, on, prof, pause),
            "rest_credits": _credit_summary(session, user_id, on),
            "level_prompts": levels.open_count(session, user_id) if per_set.enabled() else 0,
            "weekly": weekly_latest(session, user_id)}


@lru_cache(maxsize=1)
def recovery_catalog() -> dict[str, dict]:
    out = {}
    for r in _read("recovery_exercises.csv"):
        out[r["exercise_id"]] = {
            "exercise_id": r["exercise_id"], "name": r["name"], "recovery_type": r["recovery_type"],
            "target_muscle_group": r["target_muscle_group"], "equipment": r["equipment"],
            "duration_seconds": int(r["duration_seconds"]) if r["duration_seconds"] else None,
            "reps": int(r["reps"]) if r["reps"] else None, "per_side": r["per_side"].upper() == "TRUE",
            "steps": [x.strip() for x in r["instructions"].split("|") if x.strip()],
            "gif_url": f"/static/exercisedb_gifs/{r['exercise_id']}.gif" if r["has_gif"].upper() == "TRUE" else None,
        }
    return out


def list_recovery(muscle_group: str | None = None, category: str | None = None) -> list[dict]:
    """Recovery moves. `category` (push, pull or legs) keeps the moves for that day's muscles plus full-body ones."""
    if category is not None and category not in CATEGORIES:
        raise ValidationError(f"category must be one of {', '.join(CATEGORIES)}.")
    wanted = None if category is None else set(muscles_by_category()[category]) | {"full_body"}
    items = list(recovery_catalog().values())
    return [i for i in items if (not muscle_group or i["target_muscle_group"] == muscle_group)
            and (wanted is None or i["target_muscle_group"] in wanted)]


def log_recovery(session: Session, user_id: str, exercise_ids, cover=None) -> dict:
    """A recovery day: counts for the streak, is not progression input, and at most one per week."""
    ids = exercise_ids or []
    if not isinstance(ids, list) or len(ids) > MAX_RECOVERY_PICKS or not all(isinstance(i, str) for i in ids):
        raise ValidationError(f"exercise_ids must be a list of up to {MAX_RECOVERY_PICKS} ids.")
    unknown = [i for i in ids if i not in recovery_catalog()]
    if unknown:
        raise ValidationError(f"Unknown recovery exercise(s): {', '.join(unknown)}")
    if get_profile(session, user_id).plan_code != "ppl_6day":
        raise ValidationError("Recovery days are part of the 6-day plan. On the 3-day plan, use a recovery week instead.")
    if cover not in (None, "yesterday"):
        raise ValidationError('cover must be "yesterday" or left out.')
    today = today_ist()
    on = today - timedelta(days=1) if cover == "yesterday" else today
    if cover == "yesterday":
        prof = get_profile(session, user_id)
        by_weekday = {WEEKDAYS.index(d["weekday"]): d["category"] for d in plan_templates()[prof.plan_code]}
        if by_weekday[on.weekday()] == "rest":
            raise ValidationError("Yesterday was a rest day, so there is nothing to cover.")
        if prof.onboarded_at is None or on < prof.onboarded_at.astimezone(IST).date():
            raise ValidationError("Yesterday was before you started.")
    if _lift_days(session, user_id, on).get(on):
        raise ValidationError("You already trained that day." if cover else "You already trained today.")
    _lock_profile(session, user_id)
    wk = _week_start(on)
    if any(_week_start(d) == wk for d in _recovery_days(session, user_id, wk)):
        raise ValidationError("Only one recovery day is allowed per week.")
    session.add(GymRecoveryLog(user_id=user_id, logged_on=on, exercise_ids=",".join(ids)))
    session.flush()
    return {"status": "recovery_logged", "date": on.isoformat(), "covered": cover,
            "exercises": [recovery_catalog()[i] for i in ids]}


def streak(session: Session, user_id: str, on: date | None = None) -> dict:
    """6-day plans count a daily streak (planned rest and recovery days keep it alive); 3-day plans count weeks."""
    on = on or today_ist()
    prof = get_profile(session, user_id)
    start = prof.onboarded_at.astimezone(IST).date() if prof.onboarded_at else on
    sched = plan_templates()[prof.plan_code]
    by_weekday = {WEEKDAYS.index(d["weekday"]): d["category"] for d in sched}
    active = (set(_lift_days(session, user_id, start)) | _recovery_days(session, user_id, start)
              | activity_service.activity_days(session, user_id, start)
              | rest_credits.covered_days(session, user_id, start, on))
    paused = _frozen_days(session, user_id, start, on)

    if prof.plan_code == "ppl_6day":
        ok = lambda d: d in active or d in paused or by_weekday[d.weekday()] == "rest"
        end = on if ok(on) else on - timedelta(days=1)
        cur, d = 0, end
        while d >= start and ok(d):
            cur, d = cur + 1, d - timedelta(days=1)
        best = run = 0
        d = start
        while d <= end:
            run = run + 1 if ok(d) else 0
            best, d = max(best, run), d + timedelta(days=1)
        return {"type": "daily", "unit": "days", "current": cur, "best": max(best, cur)}

    planned = sum(1 for d in sched if d["category"] != "rest")
    per_week: dict[date, int] = {}
    for d in active:
        per_week[_week_start(d)] = per_week.get(_week_start(d), 0) + 1
    ok = lambda w: per_week.get(w, 0) >= planned or any(w + timedelta(days=i) in paused for i in range(7))
    this_week = _week_start(on)
    w = this_week if ok(this_week) else this_week - timedelta(days=7)
    cur = 0
    while w >= _week_start(start) and ok(w):
        cur, w = cur + 1, w - timedelta(days=7)
    best = run = 0
    w = _week_start(start)
    while w <= this_week:
        run = run + 1 if ok(w) else 0
        best, w = max(best, run), w + timedelta(days=7)
    return {"type": "weekly", "unit": "weeks", "current": cur, "best": max(best, cur)}


def history(session: Session, user_id: str, days=30) -> dict:
    days = _int(days, "days", 30, 1, 365)
    since = today_ist() - timedelta(days=days)
    rows = session.execute(
        select(GymSetLog, GymExercise).join(GymExercise, GymExercise.exercise_id == GymSetLog.exercise_id)
        .where(GymSetLog.user_id == user_id, GymSetLog.logged_on >= since)
        .order_by(GymSetLog.logged_on.desc(), GymSetLog.id)).all()
    out: dict[date, dict] = {}
    for log, ex in rows:
        day = out.setdefault(log.logged_on, {"date": log.logged_on.isoformat(), "kind": "lift", "exercises": {}})
        e = day["exercises"].setdefault(ex.exercise_id, {"exercise_id": ex.exercise_id, "name": ex.name,
                                                         "category": ex.category, "sets": []})
        e["sets"].append({"set_number": log.set_number, "reps": log.reps, "weight_kg": _f(log.weight_kg)})
    for d in _recovery_days(session, user_id, since):
        out.setdefault(d, {"date": d.isoformat(), "kind": "recovery", "exercises": {}})
    acts: dict[date, list] = {}
    for a in activity_service.activity_summaries(session, user_id, since):
        acts.setdefault(date.fromisoformat(a["date"]), []).append(a)
        out.setdefault(date.fromisoformat(a["date"]), {"date": a["date"], "kind": "activity", "exercises": {}})
    result = []
    for d in sorted(out, reverse=True):
        item = out[d]
        item["exercises"] = list(item["exercises"].values())
        item["activities"] = acts.get(d, [])
        result.append(item)
    return {"days": result}


WATER_TARGET = 8
WATER_MAX = 30
HEATMAP_DAYS = 140


def _pr_score(ex: GymExercise, weight, reps: int) -> float:
    """One comparable number per set: estimated 1RM for loaded lifts, reps for bodyweight work, and LESS
    assistance (then more reps) for assisted movements."""
    w = float(weight or 0)
    if ex.is_assisted:
        return (1000 - w) * 1000 + reps
    if w <= 0:
        return float(reps)
    return w * (1 + reps / 30)


def personal_records(session: Session, user_id: str, limit: int = 10) -> list[dict]:
    rows = session.execute(
        select(GymSetLog, GymExercise).join(GymExercise, GymExercise.exercise_id == GymSetLog.exercise_id)
        .where(GymSetLog.user_id == user_id).order_by(GymSetLog.logged_on, GymSetLog.id)).all()
    best: dict[str, tuple[float, GymSetLog, GymExercise]] = {}
    for log, ex in rows:
        score = _pr_score(ex, log.weight_kg, log.reps)
        cur = best.get(ex.exercise_id)
        if cur is None or score > cur[0]:
            best[ex.exercise_id] = (score, log, ex)
    items = [{"exercise_id": ex.exercise_id, "name": ex.name, "muscle_group": ex.muscle_group,
              "weight_kg": _f(log.weight_kg), "reps": log.reps, "date": log.logged_on.isoformat(),
              "is_assisted": ex.is_assisted} for _, log, ex in best.values()]
    items.sort(key=lambda i: (i["date"], i["name"]), reverse=True)
    return items[:limit]


def heatmap(session: Session, user_id: str, days: int = HEATMAP_DAYS, on: date | None = None) -> list[dict]:
    """The first block is the day the person signed up, then one block per day. Days still to come are empty
    (`future`). After `days` days the window slides so the newest day is always inside it."""
    on = on or today_ist()
    prof = get_profile(session, user_id)
    joined = prof.onboarded_at.astimezone(IST).date() if prof.onboarded_at else on
    since = max(min(joined, on), on - timedelta(days=days - 1))
    sets = dict(session.execute(
        select(GymSetLog.logged_on, func.count()).where(GymSetLog.user_id == user_id, GymSetLog.logged_on >= since)
        .group_by(GymSetLog.logged_on)).all())
    rec = _recovery_days(session, user_id, since)
    act = activity_service.activity_days(session, user_id, since)
    cov = rest_credits.covered_days(session, user_id, since)
    return [{"date": (since + timedelta(days=i)).isoformat(),
             "sets": sets.get(since + timedelta(days=i), 0),
             "recovery": (since + timedelta(days=i)) in rec,
             "activity": (since + timedelta(days=i)) in act,
             "credit": (since + timedelta(days=i)) in cov,
             "future": (since + timedelta(days=i)) > on} for i in range(days)]


def add_water(session: Session, user_id: str, delta) -> dict:
    """Add (or take away) glasses on the server, so two screens that tap at the same time add up instead of one
    overwriting the other. The answer holds the real total and how many glasses were there before this tap."""
    if isinstance(delta, bool) or not isinstance(delta, int) or not -WATER_MAX <= delta <= WATER_MAX or delta == 0:
        raise ValidationError(f"delta must be a whole number from -{WATER_MAX} to {WATER_MAX}, not 0.")
    on = today_ist()
    new = func.least(WATER_MAX, func.greatest(0, GymWaterLog.glasses + delta))
    before = session.scalar(select(GymWaterLog.glasses).where(GymWaterLog.user_id == user_id, GymWaterLog.logged_on == on).with_for_update()) or 0
    session.execute(pg_insert(GymWaterLog).values(user_id=user_id, logged_on=on, glasses=max(0, min(WATER_MAX, delta)))
                    .on_conflict_do_update(index_elements=["user_id", "logged_on"], set_={"glasses": new}))
    session.flush()
    session.expire_all()
    out = get_water(session, user_id, on)
    out["before"] = before
    return out


def get_water(session: Session, user_id: str, on: date | None = None) -> dict:
    on = on or today_ist()
    rows = dict(session.execute(
        select(GymWaterLog.logged_on, GymWaterLog.glasses)
        .where(GymWaterLog.user_id == user_id, GymWaterLog.logged_on >= on - timedelta(days=6))).all())
    return {"glasses": rows.get(on, 0), "target": WATER_TARGET,
            "week": [{"date": (on - timedelta(days=6 - i)).isoformat(), "glasses": rows.get(on - timedelta(days=6 - i), 0)}
                     for i in range(7)]}


def set_water(session: Session, user_id: str, glasses) -> dict:
    if isinstance(glasses, bool) or not isinstance(glasses, int) or not 0 <= glasses <= WATER_MAX:
        raise ValidationError(f"glasses must be a whole number from 0 to {WATER_MAX}.")
    on = today_ist()
    # "create it, or update it if it exists": two requests for the first write of the day both succeed, the last total wins
    session.execute(pg_insert(GymWaterLog).values(user_id=user_id, logged_on=on, glasses=glasses).on_conflict_do_update(
        index_elements=["user_id", "logged_on"], set_={"glasses": glasses}))
    session.flush()
    session.expire_all()
    return get_water(session, user_id, on)


def dashboard(session: Session, user_id: str) -> dict:
    on = today_ist()
    prof = get_profile(session, user_id)
    start = prof.onboarded_at.astimezone(IST).date() if prof.onboarded_at else on
    return {
        "streak": streak(session, user_id, on),
        "days_using_app": max(1, (on - start).days + 1),
        "heatmap": heatmap(session, user_id, on=on),
        "personal_records": personal_records(session, user_id),
        "water": get_water(session, user_id, on),
    }


TREND_PCT = 3.0
PERIOD_PCT = 5.0
ANALYSIS_DAYS = 120


def _trend_value(ex: GymExercise, weight, reps: int) -> float:
    w = float(weight or 0)
    if ex.is_assisted:
        return max(1.0, 100 - w) + reps
    if w <= 0:
        return float(reps)
    return w * (1 + reps / 30)


def _status(change: float, threshold: float) -> str:
    return "growth" if change >= threshold else "decline" if change <= -threshold else "normal"


def _period(recent: float, previous: float) -> dict:
    if recent == 0 and previous == 0:
        return {"recent": 0, "previous": 0, "change_pct": None, "status": "new"}
    if previous == 0:
        return {"recent": round(recent, 1), "previous": 0, "change_pct": None, "status": "growth"}
    change = (recent - previous) / previous * 100
    return {"recent": round(recent, 1), "previous": round(previous, 1), "change_pct": round(change, 1),
            "status": _status(change, PERIOD_PCT)}


def analysis(session: Session, user_id: str, on: date | None = None) -> dict:
    """Growth / decline / normal for every active exercise, plus consistency and volume over 28-day periods."""
    on = on or today_ist()
    rows = session.execute(
        select(GymSetLog.exercise_id, GymSetLog.logged_on, GymSetLog.weight_kg, GymSetLog.reps)
        .where(GymSetLog.user_id == user_id, GymSetLog.logged_on >= on - timedelta(days=ANALYSIS_DAYS),
               or_(GymSetLog.flag.is_(None), GymSetLog.flag == "heavy"))
        .order_by(GymSetLog.logged_on, GymSetLog.id)).all()
    plan = get_plan(session, user_id)
    ex_by_id = {e["exercise"]["exercise_id"]: e for c in CATEGORIES for e in plan["days"][c]}
    exercises_db = {x.exercise_id: x for x in session.scalars(
        select(GymExercise).where(GymExercise.exercise_id.in_(list(ex_by_id) or [""])))}

    best: dict[str, dict[date, tuple[float, float | None, int]]] = {}
    lift_days_recent, lift_days_prev = set(), set()
    vol_recent = vol_prev = 0.0
    recent_from, prev_from = on - timedelta(days=27), on - timedelta(days=55)
    for ex_id, d, w, reps in rows:
        wf = _f(w)
        if d >= recent_from:
            lift_days_recent.add(d)
            vol_recent += reps * (wf or 0)
        elif d >= prev_from:
            lift_days_prev.add(d)
            vol_prev += reps * (wf or 0)
        ex = exercises_db.get(ex_id)
        if ex is None:
            continue
        val = _trend_value(ex, wf, reps)
        day = best.setdefault(ex_id, {})
        if d not in day or val > day[d][0]:
            day[d] = (val, wf, reps)

    items, changes = [], []
    for category in CATEGORIES:
        for e in plan["days"][category]:
            ex = e["exercise"]
            sessions = sorted(best.get(ex["exercise_id"], {}).items())
            status, change, last = "new", None, None
            if sessions:
                d, (_, lw, lr) = sessions[-1]
                last = {"date": d.isoformat(), "weight_kg": lw, "reps": lr}
            if len(sessions) >= 2:
                vals = [v for _, (v, _, _) in sessions][-6:]
                k = 2 if len(vals) >= 4 else 1
                recent = sum(vals[-k:]) / k
                earlier = sum(vals[:-k]) / len(vals[:-k])
                change = (recent - earlier) / earlier * 100 if earlier else 0.0
                status = _status(change, TREND_PCT)
                changes.append((change, ex["name"]))
            items.append({
                "entry_id": e["entry_id"], "exercise_id": ex["exercise_id"], "name": ex["name"],
                "muscle_group": ex["muscle_group"], "day_category": category, "is_assisted": ex["is_assisted"],
                "status": status, "change_pct": None if change is None else round(change, 1),
                "sessions": len(sessions), "last": last, "sets": e["sets"], "target_reps": e["target_reps"],
                "working_weight_kg": e["working_weight_kg"]})

    counts = {s: sum(1 for i in items if i["status"] == s) for s in ("growth", "normal", "decline", "new")}
    if changes:
        avg = sum(c for c, _ in changes) / len(changes)
        overall = {"status": _status(avg, TREND_PCT), "change_pct": round(avg, 1)}
    else:
        overall = {"status": "new", "change_pct": None}
    growth = [c for c in changes if c[0] >= TREND_PCT]
    decline = [c for c in changes if c[0] <= -TREND_PCT]
    return {
        "has_data": bool(rows), "overall": {**overall, "counts": counts},
        "consistency": {**_period(len(lift_days_recent), len(lift_days_prev)), "unit": "workouts"},
        "volume": {**_period(vol_recent, vol_prev), "unit": "kg"},
        "most_improved": max(growth)[1] if growth else None,
        "needs_attention": min(decline)[1] if decline else None,
        "exercises": items,
    }


PROGRESS_PCT = 90.0
EASE_PCT = 60.0
MAX_CHANGE_PCT = 20.0
WEIGHT_SNAP = 2.5
PAUSE_REASONS = ("injured", "sick", "travelling", "busy", "other")
FREEZE_REASONS = ("injured", "sick")        # these keep the streak safe; a holiday, a busy spell or "other" pause the plan but not the streak
RECOVERY_WEEK_EVERY_DAYS = 28
EMPTY_EASE_AT = (2, 4, 8)
EMPTY_EASE_PCT = 0.10
RETURN_EASE = ((56, 0.30), (28, 0.20), (14, 0.10))
MAX_REVIEW_WEEKS = 26


def _snap(x: float) -> float:
    return round(x / WEIGHT_SNAP) * WEIGHT_SNAP


def _expected_sessions(plan_code: str, category: str) -> int:
    return max(1, sum(1 for d in plan_templates()[plan_code] if d["category"] == category))


def _set_ratio(ex: GymExercise, working, target: int, reps: int, weight) -> float:
    """How much of the planned work one set delivered: reps against the target, scaled by the load used."""
    base = reps / max(1, target)
    if not working or weight is None:
        factor = 1.0
    elif ex.is_assisted:
        factor = 1.0 if weight <= working else working / weight
    else:
        factor = weight / working
    return max(0.0, min(1.2, base * factor))


def _session_score(ex: GymExercise, entry: GymPlanEntry, rows: list[tuple], padded: bool = True) -> float:
    need = entry.sets
    working = _f(entry.working_weight_kg)
    ratios = [_set_ratio(ex, working, entry.target_reps, reps, _f(w)) for w, reps in rows[:need]]
    if padded:
        ratios += [0.0] * (need - len(ratios))
        return sum(ratios) / need
    return sum(ratios) / max(1, len(ratios))


def _step_for(working, pct_cap: float = MAX_CHANGE_PCT) -> float:
    """One weight step, never more than 20% of the current weight, always a real 2.5 kg step."""
    if not working:
        return WEIGHT_STEP
    cap = working * pct_cap / 100
    step = WEIGHT_STEP if WEIGHT_STEP <= cap else (cap // WEIGHT_SNAP) * WEIGHT_SNAP
    return max(WEIGHT_SNAP, step)


def _paused_days(session: Session, user_id: str, since: date, until: date) -> set[date]:
    rows = session.scalars(select(GymPause).where(
        GymPause.user_id == user_id, GymPause.start_on <= until,
        or_(GymPause.end_on.is_(None), GymPause.end_on >= since))).all()
    out: set[date] = set()
    for p in rows:
        d, end = max(p.start_on, since), min(p.end_on or until, until)
        while d <= end:
            out.add(d)
            d += timedelta(days=1)
    return out


def recovery_week_rows(session: Session, user_id: str) -> set[date]:
    return set(session.scalars(select(GymRecoveryWeek.week_start).where(GymRecoveryWeek.user_id == user_id)))


def recovery_week_active(session: Session, user_id: str, on: date) -> bool:
    return _week_start(on) in recovery_week_rows(session, user_id)


def start_recovery_week(session: Session, user_id: str) -> dict:
    _lock_profile(session, user_id)
    wk = _week_start(today_ist())
    if wk in recovery_week_rows(session, user_id):
        raise Conflict("This week is already a recovery week.")
    session.add(GymRecoveryWeek(user_id=user_id, week_start=wk))
    session.flush()
    return {"status": "recovery_week_started", "week_start": wk.isoformat()}


def end_recovery_week(session: Session, user_id: str) -> dict:
    wk = _week_start(today_ist())
    row = session.scalar(select(GymRecoveryWeek).where(GymRecoveryWeek.user_id == user_id, GymRecoveryWeek.week_start == wk))
    if row is None:
        raise ValidationError("This week is not a recovery week.")
    session.delete(row)
    session.flush()
    return {"status": "recovery_week_ended"}


def _frozen_days(session: Session, user_id: str, since: date, until: date) -> set[date]:
    """Days the streak ignores: injury or illness breaks, and recovery weeks."""
    pauses = session.scalars(select(GymPause).where(
        GymPause.user_id == user_id, GymPause.reason.in_(FREEZE_REASONS), GymPause.start_on <= until,
        or_(GymPause.end_on.is_(None), GymPause.end_on >= since))).all()
    out: set[date] = set()
    for p in pauses:
        d, end = max(p.start_on, since), min(p.end_on or until, until)
        while d <= end:
            out.add(d)
            d += timedelta(days=1)
    for wk in recovery_week_rows(session, user_id):
        for i in range(7):
            d = wk + timedelta(days=i)
            if since <= d <= until:
                out.add(d)
    out |= rest_credits.protected_break_days(session, user_id, since, until)
    return out


def active_pause(session: Session, user_id: str):
    return session.scalar(select(GymPause).where(GymPause.user_id == user_id, GymPause.end_on.is_(None)))


def _return_pct(days_away: int) -> float:
    for threshold, pct in RETURN_EASE:
        if days_away >= threshold:
            return pct
    return 0.0


def _ease_weight(entry: GymPlanEntry, ex: GymExercise, pct: float) -> tuple[float | None, float | None]:
    old = _f(entry.working_weight_kg)
    if old is None or old == 0 and not ex.is_assisted:
        return old, old
    if ex.is_assisted:
        new = _snap(old * (1 + pct)) if old else WEIGHT_STEP
        new = max(new, old + WEIGHT_SNAP)
    else:
        new = max(0.0, _snap(old * (1 - pct)))
        new = min(new, old - WEIGHT_SNAP)
        new = max(0.0, new)
    return old, new


def start_pause(session: Session, user_id: str, reason) -> dict:
    if reason not in PAUSE_REASONS:
        raise ValidationError(f"reason must be one of {', '.join(PAUSE_REASONS)}.")
    _lock_profile(session, user_id)                 # a double tap waits here, then sees the first break and is refused
    if active_pause(session, user_id) is not None:
        raise Conflict("Your plan is already paused.")
    prof = get_profile(session, user_id)
    medical = reason in rest_credits.MEDICAL
    eligible = (not medical) and rest_credits.trained_weeks(session, user_id, prof, today_ist()) >= rest_credits.ELIGIBLE_WEEKS
    info = rest_credits.break_status(session, user_id)
    session.add(GymPause(user_id=user_id, start_on=today_ist(), reason=reason, eligible=eligible))
    session.flush()
    if medical:
        protection = {"streak_safe": True, "unlimited": True, "note": "Your streak stays safe for as long as you need."}
    else:
        left = info["protected_days_left"] if eligible else 0
        protection = {"streak_safe": left > 0, "protected_days": left, "note": (
            f"Your streak is safe for up to {left} day{'s' if left != 1 else ''}. After that it is no longer protected." if left
            else (info["reason"] or "Your streak is not protected on this break."))}
    return {"status": "paused", "reason": reason, "protection": protection}


def end_pause(session: Session, user_id: str) -> dict:
    p = active_pause(session, user_id)
    if p is None:
        raise ValidationError("Your plan is not paused.")
    run_weekly_review(session, user_id)
    today = today_ist()
    p.end_on = today
    days = (today - p.start_on).days + 1
    pct = _return_pct(days)
    eased = 0
    if pct:
        rows = session.execute(select(GymPlanEntry, GymExercise).join(
            GymExercise, GymExercise.exercise_id == GymPlanEntry.exercise_id).where(GymPlanEntry.user_id == user_id)).all()
        for entry, ex in rows:
            if entry.locked:
                continue
            if per_set.enabled() and per_set.uses_engine(ex):
                continue                            # per-set exercises: a break never lowers their targets (design 2.8)
            old, new = _ease_weight(entry, ex, pct)
            if new is not None and new != old:
                entry.working_weight_kg = new
                entry.target_reps = REP_FLOOR
                entry.adjust_note = f"Welcome back! After {days} days away we eased this from {old:g} to {new:g} kg. Build back up from here."
                eased += 1
    session.flush()
    return {"status": "resumed", "days_paused": days, "eased_exercises": eased, "ease_pct": int(pct * 100)}


def _adapt_to_lifted(entry: GymPlanEntry, ex: GymExercise, sets: list[dict], working, need: int):
    """Lifted lighter than planned and still finished the sets? Follow what the lifter can actually do, now."""
    if working is None:
        return None
    easier = [s for s in sets if s["weight_kg"] is not None and s["reps"] >= REP_FLOOR and
              (s["weight_kg"] > working if ex.is_assisted else s["weight_kg"] < working)]
    if len(easier) < need:
        return None
    easier.sort(key=lambda s: s["weight_kg"], reverse=not ex.is_assisted)
    top = easier[:need]
    new_w = _snap(max(s["weight_kg"] for s in top) if ex.is_assisted else min(s["weight_kg"] for s in top))
    if new_w == working:
        return None
    entry.working_weight_kg = new_w
    entry.target_reps = max(REP_FLOOR, min(REP_CEILING, min(s["reps"] for s in top)))
    return {"type": "adapt", "next_weight_kg": new_w, "next_target_reps": entry.target_reps,
            "message": f"Your plan now follows what you lifted: {new_w:g} kg. Hit {entry.target_reps} reps on every set and it moves up."}


def _week_logs(session: Session, user_id: str, exercise_id: str, since: date, until: date):
    rows = session.execute(
        select(GymSetLog.logged_on, GymSetLog.weight_kg, GymSetLog.reps, GymSetLog.flag)
        .where(GymSetLog.user_id == user_id, GymSetLog.exercise_id == exercise_id,
               GymSetLog.logged_on >= since, GymSetLog.logged_on <= until)
        .order_by(GymSetLog.logged_on, GymSetLog.id)).all()
    days: dict[date, list[tuple]] = {}
    for d, w, r, f in rows:
        days.setdefault(d, []).append((w, r, f))
    return days


def _counted_sessions(days: dict[date, list[tuple]]) -> dict[date, tuple[list[tuple], bool]]:
    """Sessions that count for the weekly plan: sets confirmed as much heavier (a possible personal best) or much
    lighter (a recovery-style day) are left out; a day with no other sets is not a session at all."""
    out = {}
    for d, rows in days.items():
        normal = [(w, r) for w, r, f in rows if f is None]
        if normal:
            out[d] = (normal, len(normal) < len(rows))
    return out


def _review_week(session: Session, user_id: str, entry: GymPlanEntry, ex: GymExercise, week: date,
                 expected: int, paused: set[date], empty_run: int, recovery_week: bool = False) -> tuple[dict, int]:
    old_t, old_w = entry.target_reps, _f(entry.working_weight_kg)
    days = _counted_sessions(_week_logs(session, user_id, ex.exercise_id, week, week + timedelta(days=6)))
    if ex.is_assisted and old_w is None:
        # The dataset gives assisted exercises no starting assistance. Learn it from what the person logged this week
        # (the middle value), so the plan shows it and the weight can be lowered a step at the top of the rep range.
        used = sorted(float(w) for rows, _ in days.values() for w, _r in rows if w is not None and float(w) > 0)
        if used:
            old_w = used[len(used) // 2]
            entry.working_weight_kg = old_w
    if expected <= 0 and days:
        expected = 1                      # a day was excused with a credit, but the person trained this muscle anyway: judge it normally
    scores = sorted((_session_score(ex, entry, rows, padded=not had_flag) for rows, had_flag in days.values()), reverse=True)
    done = len(days)
    adherence = sum(scores[:expected]) / expected * 100 if expected > 0 else 100.0
    quality = sum(scores[:expected]) / max(1, min(done, expected)) * 100 if done else 0.0
    decision, reason, new_t, new_w = "hold", "", old_t, old_w
    awaiting = entry.ceiling_reached_at is not None and not entry.ceiling_dismissed

    week_days = {week + timedelta(days=i) for i in range(7)}
    if entry.locked:
        decision, reason = "locked", "Kept fixed, so nothing changed."
    elif recovery_week:
        decision, reason = "recovery_week", "A recovery week you chose: nothing was judged and nothing changed."
    elif len(week_days & paused) >= 4 and done == 0:
        decision, reason = "paused", "Your plan was paused this week."
    elif expected <= 0:
        decision, reason = "excused", "Skipped with a rest-day credit, so nothing was judged and nothing changed."
    elif done == 0:
        n = empty_run + 1
        if n in EMPTY_EASE_AT and old_w:
            _, new_w = _ease_weight(entry, ex, EMPTY_EASE_PCT)
            new_t = REP_FLOOR
            decision, reason = "empty_ease", f"Nothing logged for {n} weeks in a row, so the weight was eased back 10%."
        else:
            decision, reason = "empty_hold", "Nothing logged this week. Kept the same, no penalty."
    elif quality >= PROGRESS_PCT and done >= expected:
        if awaiting:
            decision, reason = "hold", "You hit your target, but you have a level-up choice waiting."
        elif old_t < REP_CEILING:
            new_t = old_t + 1
            decision, reason = "progress", f"{quality:.0f}% of the plan on {done} of {expected} sessions: +1 rep."
        elif ex.is_assisted and old_w is None:
            decision, reason = "hold", "Top of the range. Log the assistance you use so we can lower it next week."
        else:
            step = _step_for(old_w)
            if ex.is_assisted and old_w is not None:
                new_w = max(0.0, old_w - step)
            elif old_w is not None:
                new_w = old_w + step
            new_t = REP_FLOOR
            decision, reason = "progress", f"{quality:.0f}% on {done} of {expected} sessions at the top of the rep range: weight up, reps reset."
            ceiling = _f(ex.levelup_weight_kg)
            if not entry.ceiling_dismissed and ((ex.is_assisted and new_w is not None and new_w <= 0) or (
                    ceiling is not None and new_w is not None and not ex.is_assisted and new_w >= ceiling)):
                entry.ceiling_reached_at, entry.ceiling_dismissed = _now(), False
                reason += " Milestone reached!"
    elif quality >= EASE_PCT:
        decision = "hold"
        reason = (f"{quality:.0f}% on {done} of {expected} sessions: held. "
                  f"{'Do every planned session and hit your target to move up.' if done < expected else 'Hit every rep on every set to move up.'}")
    else:
        if old_t > REP_FLOOR:
            new_t = max(REP_FLOOR, old_t - 2)
            decision, reason = "ease_back", f"Only {quality:.0f}% of the plan: target eased back 2 reps."
        elif old_w:
            step = _step_for(old_w)
            new_w = old_w + step if ex.is_assisted else max(0.0, old_w - step)
            decision, reason = "ease_back", f"Only {quality:.0f}% of the plan: weight eased back {step:g} kg."
        else:
            decision, reason = "hold", f"Only {quality:.0f}% of the plan. Already at the lowest target."

    entry.target_reps = new_t
    if new_w is not None:
        entry.working_weight_kg = new_w
    row = {"week_start": week.isoformat(), "exercise_id": ex.exercise_id, "name": ex.name, "decision": decision,
           "adherence_pct": round(adherence, 1), "sessions_done": done, "sessions_expected": expected,
           "old_target_reps": old_t, "new_target_reps": new_t, "old_weight_kg": old_w, "new_weight_kg": new_w,
           "reason": reason}
    session.add(GymWeeklyReview(
        user_id=user_id, exercise_id=ex.exercise_id, week_start=week, sessions_done=done, sessions_expected=expected,
        adherence_pct=round(adherence, 1), decision=decision, old_target_reps=old_t, new_target_reps=new_t,
        old_weight_kg=old_w, new_weight_kg=new_w, reason=reason))
    return row, (empty_run + 1 if decision.startswith("empty") else 0)


def _recovery_window(rweeks: set[date], week: date) -> bool:
    """A review window counts as a recovery week when a recovery week (Monday to Sunday) covers 4 or more of its days."""
    return sum(1 for i in range(7) if _week_start(week + timedelta(days=i)) in rweeks) >= 4


def run_weekly_review(session: Session, user_id: str, on: date | None = None) -> list[dict]:
    """Close every finished training week for every active exercise: move up, hold or ease back."""
    on = on or today_ist()
    prof = get_profile(session, user_id)
    this_week = cycle_start(prof, on)                         # the start of the person's current 7-day window
    rows = session.execute(
        select(GymPlanEntry, GymExercise).join(GymExercise, GymExercise.exercise_id == GymPlanEntry.exercise_id)
        .where(GymPlanEntry.user_id == user_id).with_for_update(of=GymPlanEntry)).all()
    applied: list[dict] = []
    floor_week = this_week - timedelta(days=7 * MAX_REVIEW_WEEKS)
    last_week = this_week - timedelta(days=7)
    excuse_cache: dict[date, dict] = {}
    wait_last = (on - this_week).days <= rest_credits.GRACE_DAYS and rest_credits.review_should_wait(session, user_id, last_week, on)
    for entry, ex in rows:
        nxt = entry.last_review_week or entry.added_week or this_week
        if (nxt - this_week).days % 7:                           # a chain from the old Monday weeks: join the person's own windows
            nxt = cycle_start(prof, nxt) + timedelta(days=7)
        nxt = max(nxt, floor_week)
        if nxt >= this_week:
            entry.last_review_week = max(nxt, entry.last_review_week or nxt) if entry.last_review_week else nxt
            continue
        expected = _expected_sessions(prof.plan_code, entry.day_category)
        paused = _paused_days(session, user_id, nxt, this_week)
        rweeks = recovery_week_rows(session, user_id)
        prev = session.scalars(select(GymWeeklyReview.decision).where(
            GymWeeklyReview.user_id == user_id, GymWeeklyReview.exercise_id == ex.exercise_id)
            .order_by(GymWeeklyReview.week_start.desc()).limit(10)).all()
        empty_run = 0
        for d in prev:
            if d.startswith("empty"):
                empty_run += 1
            else:
                break
        week = nxt
        while week < this_week:
            if week == last_week and wait_last:
                break                                   # missed days of last week can still be covered with credits
            exists = session.scalar(select(func.count()).select_from(GymWeeklyReview).where(
                GymWeeklyReview.user_id == user_id, GymWeeklyReview.exercise_id == ex.exercise_id,
                GymWeeklyReview.week_start == week))
            if not exists:
                if week not in excuse_cache:
                    excuse_cache[week] = rest_credits.excused_by_category(session, user_id, week, prof)
                excused = excuse_cache[week].get(entry.day_category, 0)
                recovery = _recovery_window(rweeks, week)
                if per_set.uses_engine(ex):
                    row, empty_run = per_set.review_week(session, user_id, entry, ex, week, paused, max(0, expected - excused), recovery), 0
                else:
                    row, empty_run = _review_week(session, user_id, entry, ex, week, max(0, expected - excused), paused, empty_run, recovery)
                applied.append(row)
            week += timedelta(days=7)
        entry.last_review_week = week
    session.flush()
    return applied


def weekly_reviews(session: Session, user_id: str, weeks: int = 8) -> dict:
    run_weekly_review(session, user_id)
    since = cycle_start(get_profile(session, user_id), today_ist()) - timedelta(days=7 * weeks)
    rows = session.execute(
        select(GymWeeklyReview, GymExercise.name).join(GymExercise, GymExercise.exercise_id == GymWeeklyReview.exercise_id)
        .where(GymWeeklyReview.user_id == user_id, GymWeeklyReview.week_start >= since)
        .order_by(GymWeeklyReview.week_start.desc(), GymExercise.name)).all()
    out: dict[date, dict] = {}
    for r, name in rows:
        wk = out.setdefault(r.week_start, {"week_start": r.week_start.isoformat(), "summary": {
            "progress": 0, "hold": 0, "ease_back": 0, "paused": 0, "locked": 0, "empty": 0, "recovery_week": 0}, "items": []})
        key = "empty" if r.decision.startswith("empty") else r.decision
        wk["summary"][key] = wk["summary"].get(key, 0) + 1
        wk["items"].append({
            "exercise_id": r.exercise_id, "name": name, "decision": r.decision, "adherence_pct": _f(r.adherence_pct),
            "sessions_done": r.sessions_done, "sessions_expected": r.sessions_expected,
            "old_target_reps": r.old_target_reps, "new_target_reps": r.new_target_reps,
            "old_weight_kg": _f(r.old_weight_kg), "new_weight_kg": _f(r.new_weight_kg), "reason": r.reason})
    return {"weeks": list(out.values())}


def set_locked(session: Session, user_id: str, entry_id: int, locked) -> dict:
    if not isinstance(locked, bool):
        raise ValidationError("locked must be true or false.")
    entry, ex = _own_entry(session, user_id, entry_id)
    entry.locked = locked
    session.flush()
    return _entry_out(entry, ex)


def ack_note(session: Session, user_id: str, entry_id: int) -> dict:
    entry, ex = _own_entry(session, user_id, entry_id)
    entry.adjust_note = None
    session.flush()
    return _entry_out(entry, ex)


def get_milestone(session: Session, user_id: str, entry_id: int) -> dict:
    entry, ex = _own_entry(session, user_id, entry_id)
    if entry.ceiling_reached_at is None or entry.ceiling_dismissed:
        raise ValidationError("There is no level-up choice waiting on this exercise.")
    return _milestone(session, user_id, entry, ex, "bodyweight" if ex.is_assisted else "ceiling")


def _this_week_progress(session: Session, user_id: str, on: date, since: date | None = None) -> dict[str, int]:
    rows = session.execute(
        select(GymSetLog.exercise_id, func.count(func.distinct(GymSetLog.logged_on)))
        .where(GymSetLog.user_id == user_id, GymSetLog.flag.is_(None),
               GymSetLog.logged_on >= (since or _week_start(on)), GymSetLog.logged_on <= on)
        .group_by(GymSetLog.exercise_id)).all()
    return dict(rows)


def weekly_latest(session: Session, user_id: str) -> dict | None:
    wk = session.scalar(select(func.max(GymWeeklyReview.week_start)).where(GymWeeklyReview.user_id == user_id))
    if wk is None or (cycle_start(get_profile(session, user_id), today_ist()) - wk).days > 7:
        return None
    rows = session.scalars(select(GymWeeklyReview.decision).where(
        GymWeeklyReview.user_id == user_id, GymWeeklyReview.week_start == wk)).all()
    c = lambda *k: sum(1 for d in rows if d in k)
    return {"week_start": wk.isoformat(), "progress": c("progress"), "hold": c("hold", "empty_hold"),
            "ease_back": c("ease_back", "empty_ease"), "paused": c("paused"), "locked": c("locked"), "excused": c("excused")}
