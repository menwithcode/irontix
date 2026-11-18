"""Levels per exercise (behind the GYM_PER_SET_ENGINE switch).

A person's level on an exercise is the weight band their heaviest set sits in. The band edges come from the dataset's
own range for the exercise (start to ceiling) and are extended up and down by fixed percentages. Reaching a ceiling
asks the person to replace the exercise or keep it; staying below a band's lower limit for two weeks lowers the level."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.gym import per_set, progression as pg
from app.gym.models import CATEGORIES, LEVELS, GymExercise, GymExerciseLevel, GymLevelPrompt, GymPlanEntry
from app.platform.errors import Conflict, NotFound, ValidationError

UP_RATIO = {0: 1.40, 1: 1.35}        # the ceiling of level i+1 is the ceiling of level i times this (Elite has none)
WEEKS_BELOW_TO_DROP = 2              # two weeks in a row under the lower limit lowers the level


def _g():
    from app.gym import service
    return service


def label(idx: int) -> str:
    return _g().level_config()[LEVELS[idx]]["label"]


# ---------------------------------------------------------------- the weight bands of one exercise
def bands(ex) -> list | None:
    """The ceilings [Beginner, Intermediate, Pro, None] of one exercise, or None if the dataset gives no usable range.

    The dataset's own range (start to ceiling) is the band of the exercise's own level. The levels above are the ceiling
    raised by 40% (to Intermediate) and 35% (to Pro). The levels below are worked out by dividing."""
    if ex.start_weight_kg is None or float(ex.start_weight_kg) <= 0:
        return None
    idx = LEVELS.index(ex.level)
    start = float(ex.start_weight_kg)
    ceiling = float(ex.levelup_weight_kg) if ex.levelup_weight_kg is not None else None
    ceil: list = [None] * 4
    if idx < 3:
        if ceiling is None:
            return None
        ceil[idx] = ceiling
    if idx > 0:
        ceil[idx - 1] = start
    for i in range(idx + 1, 3):
        ceil[i] = ceil[i - 1] * UP_RATIO[i - 1]
    for i in range(idx - 2, -1, -1):
        ceil[i] = ceil[i + 1] / UP_RATIO[i]
    return [None if v is None else pg.snap(v) for v in ceil]


def level_of_weight(ceil: list, weight: float) -> int:
    """The level whose band holds `weight`. A weight exactly on a ceiling belongs to the level above."""
    for i in range(3):
        if weight < ceil[i] - 1e-9:
            return i
    return 3


# ---------------------------------------------------------------- stored state
def get_state(session: Session, user_id: str, ex, create: bool = False) -> GymExerciseLevel | None:
    row = session.scalar(select(GymExerciseLevel).where(
        GymExerciseLevel.user_id == user_id, GymExerciseLevel.exercise_id == ex.exercise_id))
    if row is None and create:
        row = GymExerciseLevel(user_id=user_id, exercise_id=ex.exercise_id, level_idx=LEVELS.index(ex.level), weeks_below=0)
        session.add(row)
        session.flush()
    return row


def has_pending(session: Session, user_id: str, exercise_id: str) -> bool:
    return session.scalar(select(GymLevelPrompt.id).where(
        GymLevelPrompt.user_id == user_id, GymLevelPrompt.exercise_id == exercise_id,
        GymLevelPrompt.kind == "level_up", GymLevelPrompt.resolved_at.is_(None))) is not None


def open_count(session: Session, user_id: str) -> int:
    """Open choices after noticing a level rise and closing 'add more' choices that are already met."""
    check_add_more(session, user_id)
    _settle_add_more(session, user_id)
    return pending_count(session, user_id)


def pending_count(session: Session, user_id: str) -> int:
    return len(session.scalars(select(GymLevelPrompt.id).where(
        GymLevelPrompt.user_id == user_id, GymLevelPrompt.resolved_at.is_(None))).all())


def create_level_up_prompt(session: Session, user_id: str, ex, from_idx: int, to_idx: int) -> None:
    if has_pending(session, user_id, ex.exercise_id):
        return
    session.add(GymLevelPrompt(user_id=user_id, kind="level_up", exercise_id=ex.exercise_id,
                               from_level=from_idx, to_level=to_idx))
    session.flush()


# ---------------------------------------------------------------- the weekly check
def week_check(session: Session, user_id: str, entry: GymPlanEntry, ex, heaviest: float) -> dict:
    """Level-down check for a week that had data. Returns {"ceiling", "state", "events", "reverted", "bands"}.

    `ceiling` is the weight the targets may not pass: the upper limit of the current band (None for Elite)."""
    ceil = bands(ex)
    if ceil is None:                                           # no usable range in the dataset: no levels for this exercise
        legacy = None if entry.ceiling_dismissed else _g()._f(ex.levelup_weight_kg)
        return {"ceiling": legacy, "state": None, "events": [], "reverted": None, "bands": None}
    st = get_state(session, user_id, ex, create=True)
    events: list[str] = []
    if st.level_idx > 0:
        lower = ceil[st.level_idx - 1]
        if heaviest < lower - 1e-9:
            st.weeks_below += 1
            if st.weeks_below < WEEKS_BELOW_TO_DROP:
                events.append(f"Your heaviest sets were under {lower:g} kg, the start of {label(st.level_idx)}. "
                              f"Another week like this and your level goes back to {label(level_of_weight(ceil, heaviest))}.")
            else:
                new_idx = level_of_weight(ceil, heaviest)
                events.append(f"Level lowered to {label(new_idx)} after {WEEKS_BELOW_TO_DROP} weeks under {lower:g} kg.")
                reverted = _revert(session, user_id, entry, ex, st)
                st.level_idx, st.weeks_below, st.up_action = new_idx, 0, None
                session.flush()
                if reverted is not None:
                    events.append("Your earlier exercise is back.")
                    return {"ceiling": None, "state": st, "events": events, "reverted": reverted, "bands": ceil}
        else:
            st.weeks_below = 0
    return {"ceiling": ceil[st.level_idx], "state": st, "events": events, "reverted": None, "bands": ceil}


def _revert(session: Session, user_id: str, entry: GymPlanEntry, ex, st: GymExerciseLevel):
    """A replaced exercise comes back, with the targets it had. A kept exercise just has its limits lowered."""
    if st.up_action != "replaced" or not st.replaced_from_exercise_id:
        return None
    g = _g()
    old_id, snapshot = st.replaced_from_exercise_id, st.replaced_targets
    try:
        g.swap_exercise(session, user_id, entry.id, old_id, _internal=True)
    except Exception:                                          # the old exercise is already in the plan, or gone: leave things be
        return None
    session.delete(st)
    session.flush()
    if snapshot:
        per_set.save_targets(session, entry, snapshot)
    return per_set.get_targets(session, entry)


def maybe_level_up(session: Session, user_id: str, ex, check: dict, heaviest: float) -> bool:
    """After the targets are saved: did the heaviest set reach the ceiling? Then the person must choose."""
    ceil, st, ceiling = check["bands"], check["state"], check["ceiling"]
    if ceil is None or st is None or ceiling is None:
        return False
    if heaviest >= ceiling - 1e-9:
        create_level_up_prompt(session, user_id, ex, st.level_idx, level_of_weight(ceil, heaviest))
        return True
    return False


# ---------------------------------------------------------------- the choices
def _plan_rows(session: Session, user_id: str):
    return session.execute(select(GymPlanEntry, GymExercise).join(
        GymExercise, GymExercise.exercise_id == GymPlanEntry.exercise_id)
        .where(GymPlanEntry.user_id == user_id)).all()


def usual_count(p: GymLevelPrompt) -> int:
    return _g().level_config()[LEVELS[p.to_level]]["counts"][p.day_category]


def current_count(session: Session, user_id: str, category: str) -> int:
    return session.scalar(select(func.count()).select_from(GymPlanEntry).where(
        GymPlanEntry.user_id == user_id, GymPlanEntry.day_category == category)) or 0


def eligible(session: Session, user_id: str, prompt: GymLevelPrompt) -> list[GymExercise]:
    """Every exercise the person may pick for this choice, best first."""
    if prompt.kind == "level_up":
        muscle, cat = session.get(GymExercise, prompt.exercise_id).muscle_group, None
    else:
        muscle, cat = None, prompt.day_category
    in_plan = {e.exercise_id for e, _ in _plan_rows(session, user_id)}
    stmt = select(GymExercise).where(GymExercise.exercise_id.not_in(in_plan or {""}))
    if muscle:
        stmt = stmt.where(GymExercise.muscle_group == muscle)
    if cat:
        stmt = stmt.where(GymExercise.category == cat)
    rows = [r for r in session.scalars(stmt).all() if LEVELS.index(r.level) >= prompt.to_level]
    rows.sort(key=lambda r: (LEVELS.index(r.level) != prompt.to_level, not r.is_curated, r.priority, r.exercise_id))
    return rows


def candidates(session: Session, user_id: str, prompt: GymLevelPrompt, limit: int = 12) -> list[dict]:
    g = _g()
    return [g.exercise_out(r) for r in eligible(session, user_id, prompt)[:limit]]


def needed(session: Session, user_id: str, p: GymLevelPrompt) -> int:
    """How many exercises an 'add more' choice still needs: the usual count for the level minus what the day has now,
    never more than the number of suitable exercises that exist."""
    gap = usual_count(p) - current_count(session, user_id, p.day_category)
    return max(0, min(gap, len(eligible(session, user_id, p)))) if gap > 0 else 0


def prompt_out(session: Session, user_id: str, p: GymLevelPrompt) -> dict:
    g = _g()
    out = {"id": p.id, "kind": p.kind, "from_level": LEVELS[p.from_level], "to_level": LEVELS[p.to_level],
           "to_level_label": label(p.to_level), "day_category": p.day_category, "dismissible": False,
           "created_at": p.created_at.isoformat() if p.created_at else None,
           "options": candidates(session, user_id, p)}
    if p.exercise_id:
        ex = session.get(GymExercise, p.exercise_id)
        out["exercise"] = g.exercise_out(ex)
        ceil = bands(ex)
        out["new_ceiling_kg"] = ceil[p.to_level] if ceil else None
    if p.kind == "add_more":
        out["usual_count"] = usual_count(p)
        out["current_count"] = current_count(session, user_id, p.day_category)
        out["needed"] = needed(session, user_id, p)
    return out


def _settle_add_more(session: Session, user_id: str) -> None:
    """An 'add more' choice whose day already has enough exercises (the person used the Add button) closes by itself."""
    now = datetime.now(timezone.utc)
    for p in session.scalars(select(GymLevelPrompt).where(
            GymLevelPrompt.user_id == user_id, GymLevelPrompt.kind == "add_more", GymLevelPrompt.resolved_at.is_(None))):
        if needed(session, user_id, p) == 0:
            p.resolved_at, p.choice = now, "auto"
    session.flush()


def list_prompts(session: Session, user_id: str) -> list[dict]:
    check_add_more(session, user_id)
    _settle_add_more(session, user_id)
    rows = session.scalars(select(GymLevelPrompt).where(
        GymLevelPrompt.user_id == user_id, GymLevelPrompt.resolved_at.is_(None))
        .order_by(GymLevelPrompt.id)).all()
    return [prompt_out(session, user_id, p) for p in rows]


def resolve(session: Session, user_id: str, prompt_id: int, action, exercise_id=None, exercise_ids=None) -> dict:
    g = _g()
    g._lock_profile(session, user_id)            # same order everywhere (person first), so two requests can never wait on each other
    p = session.execute(select(GymLevelPrompt).where(GymLevelPrompt.id == prompt_id)
                        .with_for_update().execution_options(populate_existing=True)).scalar_one_or_none()
    if p is None or p.user_id != user_id:
        raise NotFound("That choice was not found.")
    if p.resolved_at is not None:
        raise Conflict("That choice has already been made.")
    now = datetime.now(timezone.utc)
    if p.kind == "level_up":
        if action not in ("keep", "replace"):
            raise ValidationError("action must be keep or replace.")
        ex = session.get(GymExercise, p.exercise_id)
        if action == "keep":
            st = get_state(session, user_id, ex, create=True)
            st.level_idx, st.up_action, st.weeks_below = p.to_level, "kept", 0
        else:
            entry = session.scalar(select(GymPlanEntry).where(
                GymPlanEntry.user_id == user_id, GymPlanEntry.exercise_id == p.exercise_id))
            if entry is None:
                raise Conflict("That exercise is no longer in your plan.")
            new = session.get(GymExercise, exercise_id) if isinstance(exercise_id, str) else None
            if new is None:
                raise ValidationError("exercise_id is required to replace.")
            if new.muscle_group != ex.muscle_group or LEVELS.index(new.level) < p.to_level:
                raise ValidationError(f"Pick a {label(p.to_level)} (or higher) exercise for the same muscle.")
            snapshot = [{"set_number": t["set_number"], "target_reps": t["target_reps"],
                         "target_weight_kg": t["target_weight_kg"], "target_strength": t.get("target_strength")}
                        for t in per_set.get_targets(session, entry)]
            g.swap_exercise(session, user_id, entry.id, new.exercise_id, _internal=True)
            st = get_state(session, user_id, new, create=True)
            st.up_action, st.replaced_from_exercise_id, st.replaced_targets, st.weeks_below = "replaced", ex.exercise_id, snapshot, 0
            p.chosen_exercise_id = new.exercise_id
        p.choice = action
    else:
        if action != "add":
            raise ValidationError("action must be add.")                  # there is no way to skip this choice
        ids = exercise_ids if exercise_ids is not None else ([exercise_id] if exercise_id is not None else [])
        if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids) or len(set(ids)) != len(ids):
            raise ValidationError("exercise_ids must be a list of different exercise ids.")
        need = needed(session, user_id, p)
        if need == 0:
            p.choice = "auto"                                               # the day already has enough
        else:
            if len(ids) != need:
                raise ValidationError(f"Add exactly {need} exercise{'s' if need != 1 else ''} to your {p.day_category} day.")
            allowed = {r.exercise_id for r in eligible(session, user_id, p)}
            if any(i not in allowed for i in ids):
                raise ValidationError(f"Pick {label(p.to_level)} (or higher) exercises for your {p.day_category} day.")
            for i in ids:
                g.add_exercise(session, user_id, i)
            p.choice, p.chosen_exercise_id = "add", ids[0]
    p.resolved_at = now
    session.flush()
    check_add_more(session, user_id)
    return {"resolved": True, "choice": p.choice, "pending": pending_count(session, user_id)}


# ---------------------------------------------------------------- the profile view
def _levels_of_plan(session: Session, user_id: str) -> list[tuple]:
    states = {r.exercise_id: r for r in session.scalars(select(GymExerciseLevel).where(GymExerciseLevel.user_id == user_id))}
    out = []
    for entry, ex in _plan_rows(session, user_id):
        idx = LEVELS.index(ex.level)
        st = states.get(ex.exercise_id)
        if st is not None and bands(ex) is not None:
            idx = st.level_idx
        out.append((entry, ex, idx, st))
    return out


def _percentages(counts: list[int]) -> list[int]:
    total = sum(counts)
    if not total:
        return [0] * len(counts)
    raw = [c * 100 / total for c in counts]
    out = [int(r) for r in raw]
    for i in sorted(range(len(raw)), key=lambda i: raw[i] - out[i], reverse=True)[:100 - sum(out)]:
        out[i] += 1
    return out


def can_level(ex) -> bool:
    """Only weighted exercises with a weight range have levels. Bodyweight and assisted ones stay where the dataset puts them."""
    return bands(ex) is not None


def _main_index(session: Session, user_id: str, rows: list[tuple]) -> int:
    """The level holding the most exercises that can level (a tie goes higher). With none, the sign-up level."""
    counts = [0] * 4
    for _, ex, idx, _ in rows:
        if can_level(ex):
            counts[idx] += 1
    if not sum(counts):
        return LEVELS.index(_g().get_profile(session, user_id).level)
    return max(range(4), key=lambda i: (counts[i], i))


def overview(session: Session, user_id: str) -> dict:
    rows = _levels_of_plan(session, user_id)
    counts = [0] * 4
    muscles: dict[str, int] = {}
    items = []
    for entry, ex, idx, _ in rows:
        counts_it = can_level(ex)
        if counts_it:
            counts[idx] += 1
        muscles[ex.muscle_group] = max(muscles.get(ex.muscle_group, 0), idx)
        items.append({"exercise_id": ex.exercise_id, "name": ex.name, "muscle_group": ex.muscle_group,
                      "level": LEVELS[idx], "level_label": label(idx), "can_level": counts_it})
    pct = _percentages(counts)
    main = _main_index(session, user_id, rows)
    by_muscle: dict[str, dict] = {}
    for m, idx in sorted(muscles.items()):
        by_muscle[m] = {"level": LEVELS[idx], "level_label": label(idx),
                        "exercises": [i["name"] for i in items if i["muscle_group"] == m]}
    return {"exercises": items,
            "percentages": [{"level": LEVELS[i], "label": label(i), "percent": pct[i], "count": counts[i],
                             "muscles": sorted({it["muscle_group"] for it in items if it["can_level"] and it["level"] == LEVELS[i]})}
                            for i in range(4)],
            "muscles": by_muscle, "main_level": LEVELS[main], "main_level_label": label(main)}


def muscle_level_idx(session: Session, user_id: str, muscle_group: str) -> int | None:
    best = None
    for _, ex, idx, _ in _levels_of_plan(session, user_id):
        if ex.muscle_group == muscle_group:
            best = idx if best is None else max(best, idx)
    return best


# ---------------------------------------------------------------- "you can add more"
def check_add_more(session: Session, user_id: str) -> list[GymLevelPrompt]:
    """When the person's main level rises above the highest level they were asked about, every day with fewer exercises
    than the usual number for that level gets an 'add more' choice that must be answered. Asked once per level: a level
    that drops and comes back is not asked again, and the person may remove exercises later without being asked."""
    if not per_set.enabled():
        return []
    g = _g()
    rows = _levels_of_plan(session, user_id)
    if not any(can_level(ex) for _, ex, _, _ in rows):
        return []
    main = _main_index(session, user_id, rows)
    asked = session.scalar(select(func.max(GymLevelPrompt.to_level)).where(
        GymLevelPrompt.user_id == user_id, GymLevelPrompt.kind == "add_more"))
    base = asked if asked is not None else LEVELS.index(g.get_profile(session, user_id).level)
    if main <= base:
        return []
    got = session.execute(text("SELECT pg_try_advisory_xact_lock(hashtext(:k))"), {"k": "add_more:" + user_id}).scalar()
    if not got:
        return []                                                  # another request is creating them right now: do not wait (no deadlocks), the next read shows them
    asked = session.scalar(select(func.max(GymLevelPrompt.to_level)).where(
        GymLevelPrompt.user_id == user_id, GymLevelPrompt.kind == "add_more"))
    base = asked if asked is not None else LEVELS.index(g.get_profile(session, user_id).level)
    if main <= base:
        return []
    usual = g.level_config()[LEVELS[main]]["counts"]
    now = datetime.now(timezone.utc)
    made = []
    for cat in CATEGORIES:
        have = sum(1 for e, _, _, _ in rows if e.day_category == cat)
        p = GymLevelPrompt(user_id=user_id, kind="add_more", day_category=cat, from_level=base, to_level=main)
        if have >= usual[cat]:
            p.resolved_at, p.choice = now, "not_needed"                    # recorded, so this level is not asked about again
        else:
            made.append(p)
        session.add(p)
    session.flush()
    return made
