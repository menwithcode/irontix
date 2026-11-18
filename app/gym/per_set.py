"""The per-set weekly update (behind the GYM_PER_SET_ENGINE switch, off by default).

For weighted exercises, each of the 3 sets has its own reps and weight. Once a week every set is recalculated from
what the person did, using `app.gym.progression`. Everything else keeps using the older weekly check."""
from __future__ import annotations

import logging
import os
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.gym import progression as pg
from app.gym.models import GymPlanEntry, GymSetLog, GymSetTarget, GymWeeklyReview

log = logging.getLogger(__name__)

ENGINE_LOAD_TYPES = ("barbell_total", "dumbbell_each", "stack")      # kilogram exercises; bodyweight and assisted wait
START_REPS = 8                                                       # week-1 suggestion: the bottom of the 8 to 13 range
STEP_BY_LOAD = {"barbell_total": 5.0, "dumbbell_each": 2.5, "stack": 5.0}   # until the dataset has its own step column
SETS = 3


def _g():
    from app.gym import service           # imported late: service imports this module
    return service


def enabled() -> bool:
    return os.environ.get("GYM_PER_SET_ENGINE", "").strip().lower() in ("1", "true", "yes", "on")


def applies_to(load_type, is_assisted, start_weight) -> bool:
    return (load_type in ENGINE_LOAD_TYPES and not is_assisted and start_weight is not None and float(start_weight) > 0)


def uses_engine(ex) -> bool:
    return enabled() and applies_to(ex.load_type, ex.is_assisted, ex.start_weight_kg)


def weight_step(ex) -> float:
    own = getattr(ex, "weight_step_kg", None)
    return float(own) if own else STEP_BY_LOAD.get(ex.load_type, 5.0)


def start_reps(ex) -> int:
    return START_REPS if uses_engine(ex) else _g().REP_FLOOR


# ---------------------------------------------------------------- stored targets
def _default(entry_reps, weight) -> list[dict]:
    reps = min(pg.REP_HI, max(pg.REP_LO, int(entry_reps)))
    return [{"set_number": k, "target_reps": reps, "target_weight_kg": float(weight)} for k in range(1, SETS + 1)]


def stored_targets(session: Session, user_id: str) -> dict[int, list]:
    rows = session.scalars(
        select(GymSetTarget).join(GymPlanEntry, GymPlanEntry.id == GymSetTarget.entry_id)
        .where(GymPlanEntry.user_id == user_id).order_by(GymSetTarget.entry_id, GymSetTarget.set_number)).all()
    out: dict[int, list] = {}
    for r in rows:
        out.setdefault(r.entry_id, []).append(r)
    return out


def _as_dicts(rows) -> list[dict]:
    return [{"set_number": r.set_number, "target_reps": r.target_reps, "target_weight_kg": float(r.target_weight_kg),
             "target_strength": float(r.target_strength) if r.target_strength is not None else None} for r in rows]


def get_targets(session: Session, entry: GymPlanEntry) -> list[dict]:
    rows = session.scalars(select(GymSetTarget).where(GymSetTarget.entry_id == entry.id)
                           .order_by(GymSetTarget.set_number)).all()
    if len(rows) == SETS:
        return _as_dicts(rows)
    return _default(entry.target_reps, entry.working_weight_kg)


def save_targets(session: Session, entry: GymPlanEntry, targets: list[dict]) -> None:
    session.execute(delete(GymSetTarget).where(GymSetTarget.entry_id == entry.id))
    session.flush()
    for t in targets:
        session.add(GymSetTarget(entry_id=entry.id, set_number=t["set_number"], target_reps=t["target_reps"],
                                 target_weight_kg=t["target_weight_kg"], target_strength=t.get("target_strength")))
    entry.target_reps = targets[0]["target_reps"]                 # the older fields follow set 1
    entry.working_weight_kg = targets[0]["target_weight_kg"]
    session.flush()


def reset(session: Session, entry_id: int) -> None:
    session.execute(delete(GymSetTarget).where(GymSetTarget.entry_id == entry_id))


def attach(session: Session, user_id: str, days: dict) -> None:
    """Adds `set_targets` to every plan entry that uses the engine (stored targets, or the week-1 defaults)."""
    stored = stored_targets(session, user_id)
    for cat in days:
        for e in days[cat]:
            ex = e["exercise"]
            if not applies_to(ex["load_type"], ex["is_assisted"], ex["start_weight_kg"]) or e["working_weight_kg"] is None:
                continue
            rows = stored.get(e["entry_id"])
            e["set_targets"] = _as_dicts(rows) if rows and len(rows) == SETS else _default(e["target_reps"], e["working_weight_kg"])


# ---------------------------------------------------------------- the week's data
def week_data(session: Session, user_id: str, exercise_id: str, week: date) -> dict[int, list[tuple]]:
    """{set number: [(reps, weight, day), ...]} in time order. Flagged sets (confirmed very light or very heavy) and
    sets beyond the third are left out."""
    rows = session.execute(
        select(GymSetLog.set_number, GymSetLog.reps, GymSetLog.weight_kg, GymSetLog.logged_on)
        .where(GymSetLog.user_id == user_id, GymSetLog.exercise_id == exercise_id,
               GymSetLog.logged_on >= week, GymSetLog.logged_on <= week + timedelta(days=6),
               GymSetLog.flag.is_(None), GymSetLog.set_number <= SETS, GymSetLog.weight_kg.is_not(None))
        .order_by(GymSetLog.logged_on, GymSetLog.set_number)).all()
    out: dict[int, list[tuple]] = {}
    for n, reps, w, d in rows:
        if float(w) > 0:
            out.setdefault(n, []).append((int(reps), float(w), d))
    return out


def _fmt(t: dict) -> str:
    return f"{t['target_reps']}x{t['target_weight_kg']:g}"


def compute(data: dict[int, list[tuple]], old: list[dict], step: float, *, ceiling, floor_weight,
            problems: list | None = None) -> tuple[list[dict], list[bool]]:
    """The new 3 targets. A slot with no data copies the new target of the slot before it (slot 1 keeps its old one).
    If one slot's maths fails for any reason it keeps its own old target (its number is added to `problems`), so one
    odd set can never lock a person out of the app."""
    new: list[dict] = []
    copied: list[bool] = []
    for k in range(1, SETS + 1):
        samples = data.get(k)
        if samples:
            try:
                e, anchor = pg.aggregate_slot([(r, w) for r, w, _ in samples])
                shown = pg.strength(old[k - 1]["target_weight_kg"], old[k - 1]["target_reps"])
                exact = old[k - 1].get("target_strength") or shown
                base = max(e, exact) if e >= shown * 0.995 else e         # met the plan: keep the exact gain; fell short: start from what was done
                res = pg.next_from_strength(base, anchor, step, ceiling=ceiling, floor_weight=floor_weight)
                new.append({"set_number": k, "target_reps": res["reps"], "target_weight_kg": res["weight"],
                            "target_strength": res["strength"]})
                copied.append(False)
            except Exception:                                              # never lock the person out because of one set
                log.warning("weekly update: could not work out set %s, kept its old target", k, exc_info=True)
                if problems is not None:
                    problems.append(k)
                new.append(dict(old[k - 1]))
                copied.append(True)
        elif k == 1:
            new.append(dict(old[0]))
            copied.append(True)
        else:
            new.append({"set_number": k, "target_reps": new[k - 2]["target_reps"], "target_weight_kg": new[k - 2]["target_weight_kg"],
                        "target_strength": new[k - 2].get("target_strength")})
            copied.append(True)
    return new, copied


def review_week(session: Session, user_id: str, entry: GymPlanEntry, ex, week: date, paused: set, expected: int,
                recovery_week: bool) -> dict:
    """Close one finished week for one exercise. Returns the row shown on the weekly screen."""
    from app.gym import levels            # imported late: levels imports this module
    old = get_targets(session, entry)
    data = week_data(session, user_id, ex.exercise_id, week)
    week_days = {week + timedelta(days=i) for i in range(7)}
    banded = levels.bands(ex) is not None
    awaiting = levels.has_pending(session, user_id, ex.exercise_id) if banded else (
        entry.ceiling_reached_at is not None and not entry.ceiling_dismissed)
    step = weight_step(ex)
    floor_weight = max(step, pg.snap(0.5 * float(ex.start_weight_kg)))
    new = old
    days_done = len({d for rows in data.values() for _, _, d in rows})
    if entry.locked:
        decision, reason = "locked", "Kept fixed, so nothing changed."
    elif recovery_week:
        decision, reason = "recovery_week", "A recovery week you chose: nothing was judged and nothing changed."
    elif awaiting:
        decision, reason = "hold", "You have a level-up choice waiting, so the targets stayed."
    elif not data:
        if len(week_days & paused) >= 4:
            decision, reason = "paused", "Your plan was paused this week."
        elif expected <= 0:
            decision, reason = "excused", "Skipped with a rest-day credit or a break, so nothing was judged and nothing changed."
        else:
            decision, reason = "empty_hold", "Nothing logged this week. Kept the same, no penalty."
    else:
        per_day: dict[date, float] = {}
        for rows in data.values():
            for _, w, d in rows:
                per_day[d] = max(per_day.get(d, 0.0), w)
        heaviest = sum(per_day.values()) / len(per_day)               # the heaviest set of each session, averaged
        check = levels.week_check(session, user_id, entry, ex, heaviest)
        notes = " ".join(check["events"])
        if check["reverted"] is not None:
            new = check["reverted"]
            decision, reason = "ease_back", notes
        else:
            problems: list[int] = []
            new, copied = compute(data, old, step, ceiling=check["ceiling"], floor_weight=floor_weight, problems=problems)
            before = sum(pg.strength(t["target_weight_kg"], t["target_reps"]) for t in old)
            after = sum(pg.strength(t["target_weight_kg"], t["target_reps"]) for t in new)
            decision = "progress" if after > before * 1.001 else "ease_back" if after < before * 0.999 else "hold"
            reason = "; ".join(f"Set {o['set_number']}: {_fmt(o)} -> {_fmt(n)}{' (copied)' if c else ''}"
                               for o, n, c in zip(old, new, copied))
            if problems:
                reason += ". " + ("Set " if len(problems) == 1 else "Sets ") + ", ".join(str(k) for k in problems) + " kept the same (could not work out a new target)"
            if notes:
                reason += ". " + notes
            save_targets(session, entry, new)
            if banded:
                if levels.maybe_level_up(session, user_id, ex, check, heaviest):
                    reason += " Level up! Choose a new exercise or keep this one."
            elif check["ceiling"] is not None and heaviest >= check["ceiling"] - 1e-9:
                entry.ceiling_reached_at, entry.ceiling_dismissed = datetime.now(timezone.utc), False
                reason += " Milestone reached!"
    reason = reason[:240]
    row = {"week_start": week.isoformat(), "exercise_id": ex.exercise_id, "name": ex.name, "decision": decision,
           "adherence_pct": 100.0 if (days_done and expected <= 0) else round(min(100.0, 100.0 * days_done / max(1, expected)), 1),
           "sessions_done": days_done, "sessions_expected": expected,
           "old_target_reps": old[0]["target_reps"], "new_target_reps": new[0]["target_reps"],
           "old_weight_kg": old[0]["target_weight_kg"], "new_weight_kg": new[0]["target_weight_kg"], "reason": reason}
    session.add(GymWeeklyReview(
        user_id=user_id, exercise_id=ex.exercise_id, week_start=week, sessions_done=days_done, sessions_expected=expected,
        adherence_pct=row["adherence_pct"], decision=decision, old_target_reps=row["old_target_reps"],
        new_target_reps=row["new_target_reps"], old_weight_kg=row["old_weight_kg"], new_weight_kg=row["new_weight_kg"],
        reason=reason))
    return row
