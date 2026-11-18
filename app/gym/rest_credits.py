"""Rest-day credits.

Training on a planned rest day earns one credit. A credit can later cover one planned training day: the streak
stays alive and the weekly check excuses that day. Credits are only spent when the person asks, are limited to
7 covered days per block, and a new block needs two full training weeks first."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.activity import service as activity_service
from app.activity.models import GpsActivity
from app.gym.models import GymExercise, GymPause, GymRestCredit, GymSetLog
from app.platform.errors import Conflict, ValidationError

EARN_MIN_SETS = 3                    # a rest-day workout must be real: one full exercise
EARN_MIN_CARDIO_S = 15 * 60          # or 15 minutes of running or cycling
EARN_MIN_REPS = 5                    # every counted set needs at least this many reps
EARN_MIN_CARDIO_M = 1000             # and a run or cycle needs at least 1 km
CLAIM_DAYS_BACK = 7                  # missed days can be covered up to a week later
AHEAD_DAYS = 7                       # and a day off can be booked up to a week ahead
BLOCK_CAP = 7                        # at most 7 covered days per block
UNLOCK_WEEKS = 2                     # then two full training weeks before the next block
GRACE_DAYS = 2                       # a finished week waits until Wednesday so missed days can be claimed first
BREAK_PROTECTED_DAYS = 7             # a personal break protects the streak for up to 7 days per 30
WINDOW_DAYS = 30
SMALL_USE_DAYS = {"ppl_3day": 1, "ppl_6day": 2}   # a little of one tool never conflicts with the other
ELIGIBLE_WEEKS, ELIGIBLE_OF = 2, 4   # a protected break needs 2 full training weeks in the last 4
MEDICAL = ("injured", "sick")        # these breaks are unlimited and always protect the streak
ROTATION = ("push", "pull", "legs")


def _g():
    from app.gym import service          # imported late: service imports this module
    return service


# ---------------------------------------------------------------- small helpers
def planned_category(prof, d: date) -> str:
    g = _g()
    by_weekday = {g.WEEKDAYS.index(x["weekday"]): x["category"] for x in g.plan_templates()[prof.plan_code]}
    return by_weekday[d.weekday()]


def planned_per_week(prof) -> int:
    g = _g()
    return sum(1 for x in g.plan_templates()[prof.plan_code] if x["category"] != "rest")


def _joined(prof, on: date) -> date:
    g = _g()
    return prof.onboarded_at.astimezone(g.IST).date() if prof.onboarded_at else on


def covered_days(session: Session, user_id: str, since: date | None = None, until: date | None = None) -> set[date]:
    stmt = select(GymRestCredit.used_for).where(GymRestCredit.user_id == user_id, GymRestCredit.used_for.is_not(None))
    if since is not None:
        stmt = stmt.where(GymRestCredit.used_for >= since)
    if until is not None:
        stmt = stmt.where(GymRestCredit.used_for <= until)
    return set(session.scalars(stmt))


def balance(session: Session, user_id: str) -> int:
    return session.scalar(select(func.count()).select_from(GymRestCredit).where(
        GymRestCredit.user_id == user_id, GymRestCredit.used_for.is_(None))) or 0


def _active_days(session: Session, user_id: str, since: date) -> set[date]:
    """Days the person was active by themselves (lifting, recovery, GPS), not counting covered days."""
    g = _g()
    return set(g._lift_days(session, user_id, since)) | g._recovery_days(session, user_id, since) \
        | activity_service.activity_days(session, user_id, since)


# ---------------------------------------------------------------- earning
def maybe_earn(session: Session, user_id: str, day: date, by: str) -> dict | None:
    prof = _g().get_profile(session, user_id)
    if planned_category(prof, day) != "rest":
        return None
    row = session.execute(pg_insert(GymRestCredit).values(user_id=user_id, earned_on=day, earned_by=by)
                          .on_conflict_do_nothing(index_elements=["user_id", "earned_on"])
                          .returning(GymRestCredit.id)).first()
    if row is None:                                      # this rest day already earned its credit
        return None
    return {"earned": True, "earned_by": by, "balance": balance(session, user_id)}


def release_day_if_covered(session: Session, user_id: str, day: date) -> bool:
    """Training on a day that was booked as a day off gives the credit back."""
    row = session.scalar(select(GymRestCredit).where(GymRestCredit.user_id == user_id, GymRestCredit.used_for == day))
    if row is None:
        return False
    row.used_for, row.used_at = None, None
    session.flush()
    return True


def on_lift_logged(session: Session, user_id: str, day: date) -> dict | None:
    out = None
    rows = session.execute(select(GymSetLog.reps, GymSetLog.weight_kg, GymExercise.load_type, GymExercise.start_weight_kg)
                           .join(GymExercise, GymExercise.exercise_id == GymSetLog.exercise_id)
                           .where(GymSetLog.user_id == user_id, GymSetLog.logged_on == day)).all()
    # A set counts when it has enough reps and, on a weighted exercise, a real weight. Bodyweight and assisted
    # exercises have no weight to check.
    real = sum(1 for reps, w, lt, start in rows
               if reps >= EARN_MIN_REPS and ((lt or "").startswith("bodyweight") or start is None or (w is not None and float(w) > 0)))
    if real >= EARN_MIN_SETS:
        out = maybe_earn(session, user_id, day, "lift")
    elif len(rows) >= EARN_MIN_SETS and planned_category(_g().get_profile(session, user_id), day) == "rest":
        out = {"earned": False, "note": f"Saved. This did not count for a rest-day credit: sets need at least {EARN_MIN_REPS} reps and a weight."}
    if release_day_if_covered(session, user_id, day):
        out = {**(out or {}), "returned": True, "balance": balance(session, user_id)}
    return out


def on_activity_saved(session: Session, user_id: str, kind: str, day: date, moving_s: int, distance_m: float = 0) -> dict | None:
    g = _g()
    out = None
    if kind in ("run", "cycle") and moving_s >= EARN_MIN_CARDIO_S:
        if distance_m >= EARN_MIN_CARDIO_M:
            out = maybe_earn(session, user_id, day, kind)
        elif planned_category(g.get_profile(session, user_id), day) == "rest":
            out = {"earned": False, "note": f"Saved. This did not count for a rest-day credit: it was shorter than {EARN_MIN_CARDIO_M // 1000} km."}
    if release_day_if_covered(session, user_id, day):
        out = {**(out or {}), "returned": True, "balance": balance(session, user_id)}
    if kind == "walk":
        prof = g.get_profile(session, user_id)
        wk = g._week_start(day)
        if (prof.plan_code == "ppl_6day" and not g._lift_days(session, user_id, day).get(day)
                and not any(g._week_start(d) == wk for d in g._recovery_days(session, user_id, wk))):
            session.add(g.GymRecoveryLog(user_id=user_id, logged_on=day, exercise_ids=""))
            session.flush()
            out = {**(out or {}), "recovery_day": "used"}
    return out


def _drop_walk_recovery_day(session: Session, user_id: str, day: date, first_walk_at) -> None:
    """The recovery day a walk used (6-day plan) is given back when the person's last walk of that day is deleted.
    Only a record made together with the walks is removed: one the person logged before the first walk stays."""
    g = _g()
    walks_left = session.scalar(select(func.count()).select_from(GpsActivity).where(
        GpsActivity.user_id == user_id, GpsActivity.logged_on == day, GpsActivity.kind == "walk")) or 0
    if walks_left or first_walk_at is None:
        return
    row = session.scalar(select(g.GymRecoveryLog).where(
        g.GymRecoveryLog.user_id == user_id, g.GymRecoveryLog.logged_on == day,
        g.GymRecoveryLog.exercise_ids == "", g.GymRecoveryLog.created_at >= first_walk_at))
    if row is not None:
        session.delete(row)
        session.flush()


def on_activity_deleted(session: Session, user_id: str, day: date, kind: str | None = None, first_walk_at=None) -> None:
    """A credit earned by an activity that is then deleted goes away, unless it was already spent.
    Deleting the last walk of a day also gives back the recovery day that walk used."""
    if kind == "walk":
        _drop_walk_recovery_day(session, user_id, day, first_walk_at)
    row = session.scalar(select(GymRestCredit).where(
        GymRestCredit.user_id == user_id, GymRestCredit.earned_on == day, GymRestCredit.used_for.is_(None),
        GymRestCredit.earned_by.in_(("run", "cycle"))))
    if row is None:
        return
    still = session.scalar(select(func.count()).select_from(GpsActivity).where(
        GpsActivity.user_id == user_id, GpsActivity.logged_on == day, GpsActivity.kind.in_(("run", "cycle")),
        GpsActivity.moving_s >= EARN_MIN_CARDIO_S, GpsActivity.distance_m >= EARN_MIN_CARDIO_M)) or 0
    if not still:
        session.delete(row)
        session.flush()


# ---------------------------------------------------------------- blocks: 7 days, then two training weeks
def _qualifying_weeks(session: Session, user_id: str, prof, after: date, before: date, active: set[date]) -> int:
    """Longest run of full training weeks that start after `after` and end before `before`."""
    g = _g()
    need = planned_per_week(prof)
    w = g._week_start(after) + timedelta(days=7)
    run = best = 0
    while w + timedelta(days=6) < before:
        days = sum(1 for i in range(7) if (w + timedelta(days=i)) in active)
        run = run + 1 if days >= need else 0
        best = max(best, run)
        w += timedelta(days=7)
    return best


def _block(session: Session, user_id: str, prof, on: date) -> tuple[int, int]:
    """(covered days in the current block, full training weeks done toward the next block)."""
    covers = sorted(covered_days(session, user_id))
    if not covers:
        return 0, UNLOCK_WEEKS
    g = _g()
    active = _active_days(session, user_id, g._week_start(covers[0]))
    used, last = 0, None
    for d in covers:
        if last is not None and _qualifying_weeks(session, user_id, prof, last, d, active) >= UNLOCK_WEEKS:
            used = 0
        used += 1
        last = d
    weeks = min(UNLOCK_WEEKS, _qualifying_weeks(session, user_id, prof, last, on, active))
    if weeks >= UNLOCK_WEEKS:
        used = 0
    return used, weeks


# ---------------------------------------------------------------- missed days
def missed_days(session: Session, user_id: str, since: date, until: date, on: date) -> list[date]:
    """Planned training days in [since, until] with nothing done, nothing covered and no break."""
    g = _g()
    prof = g.get_profile(session, user_id)
    since = max(since, _joined(prof, on))
    if since > until:
        return []
    active = _active_days(session, user_id, since)
    covered = covered_days(session, user_id, since, until)
    paused = g._paused_days(session, user_id, since, until)
    rweeks = g.recovery_week_rows(session, user_id)
    out = [since + timedelta(days=i) for i in range((until - since).days + 1)]
    out = [d for d in out if planned_category(prof, d) != "rest" and d not in active and d not in covered
           and d not in paused and g._week_start(d) not in rweeks]
    if prof.plan_code != "ppl_6day":
        # on the 3-day plan the days can move around: only offer as many as the week is really short
        per_week: dict[date, list[date]] = {}
        for d in out:
            per_week.setdefault(g._week_start(d), []).append(d)
        keep: list[date] = []
        need = planned_per_week(prof)
        every = _active_days(session, user_id, g._week_start(since)) | covered_days(session, user_id, g._week_start(since))
        for wk, days in per_week.items():
            done = sum(1 for i in range(7) if (wk + timedelta(days=i)) in every and (wk + timedelta(days=i)) <= on)
            ahead = sum(1 for i in range(7) if on <= wk + timedelta(days=i) <= wk + timedelta(days=6)
                        and planned_category(prof, wk + timedelta(days=i)) != "rest" and (wk + timedelta(days=i)) not in every)
            keep += sorted(days)[:max(0, need - done - ahead)]
        out = keep
    return sorted(out)


# ---------------------------------------------------------------- status, use, release
def status(session: Session, user_id: str, on: date | None = None) -> dict:
    g = _g()
    on = on or g.today_ist()
    prof = g.get_profile(session, user_id)
    bal = balance(session, user_id)
    used, weeks = _block(session, user_id, prof, on)
    usable = max(0, min(bal, BLOCK_CAP - used))
    small = SMALL_USE_DAYS[prof.plan_code]
    protected_now = len(protected_break_days(session, user_id, on - timedelta(days=WINDOW_DAYS - 1), on))
    limited_by_break = protected_now > small
    if limited_by_break:
        credit_days = len(covered_days(session, user_id, on - timedelta(days=WINDOW_DAYS - 1), on + timedelta(days=AHEAD_DAYS)))
        usable = min(usable, max(0, small - credit_days))
    missed = missed_days(session, user_id, on - timedelta(days=CLAIM_DAYS_BACK), on - timedelta(days=1), on)
    covered = covered_days(session, user_id, on - timedelta(days=CLAIM_DAYS_BACK))
    ahead = []
    for i in range(0, AHEAD_DAYS + 1):
        d = on + timedelta(days=i)
        if planned_category(prof, d) != "rest":
            ahead.append({"date": d.isoformat(), "weekday": g.WEEKDAYS[d.weekday()], "covered": d in covered,
                          "can_use": d not in covered and usable > 0 and not (d == on and _trained_today(session, user_id, on)),
                          "can_release": d in covered})
    cover_now, left = missed[:usable], missed[usable:]
    locked = bal > 0 and usable == 0 and not limited_by_break
    return {
        "balance": bal, "usable": usable, "locked": locked, "limited_by_break": limited_by_break and usable == 0 and bal > 0,
        "small_use_days": small,
        "block": {"used": used, "cap": BLOCK_CAP, "weeks_trained": weeks, "weeks_needed": UNLOCK_WEEKS},
        "missed": [d.isoformat() for d in missed],
        "suggestion": {"cover": [d.isoformat() for d in cover_now], "left": [d.isoformat() for d in left]} if missed and usable else None,
        "covered": sorted(d.isoformat() for d in covered), "ahead": ahead,
        "rules": {"earn": "Train on a rest day (lifting, a run or a cycle) to earn a credit.",
                  "block": f"Up to {BLOCK_CAP} days can be covered at once; after that, {UNLOCK_WEEKS} full training weeks unlock the next ones."},
    }


def _trained_today(session: Session, user_id: str, on: date) -> bool:
    return bool(_active_days(session, user_id, on) & {on})


def use(session: Session, user_id: str, days) -> dict:
    g = _g()
    if not isinstance(days, list) or not days or len(days) > 14 or not all(isinstance(x, str) for x in days):
        raise ValidationError("days must be a list of up to 14 dates.")
    try:
        wanted = sorted({date.fromisoformat(x) for x in days})
    except ValueError as exc:
        raise ValidationError("days must be dates like 2026-11-16.") from exc
    on = g.today_ist()
    prof = g.get_profile(session, user_id)
    active = _active_days(session, user_id, on - timedelta(days=CLAIM_DAYS_BACK))
    covered = covered_days(session, user_id)
    paused = g._paused_days(session, user_id, on - timedelta(days=CLAIM_DAYS_BACK), on + timedelta(days=AHEAD_DAYS))
    for d in wanted:
        if d < on - timedelta(days=CLAIM_DAYS_BACK) or d > on + timedelta(days=AHEAD_DAYS):
            raise ValidationError(f"{d.isoformat()} is outside the days you can cover (a week back to a week ahead).")
        if d < _joined(prof, on):
            raise ValidationError(f"{d.isoformat()} is before you started.")
        if planned_category(prof, d) == "rest":
            raise ValidationError(f"{d.isoformat()} is already a rest day.")
        if d in covered:
            raise Conflict(f"{d.isoformat()} is already covered.")
        if d in active:
            raise ValidationError(f"You already trained on {d.isoformat()}.")
        if d in paused:
            raise ValidationError(f"{d.isoformat()} is inside a break, which already protects your plan.")
    st = status(session, user_id, on)
    if st["balance"] == 0:
        raise Conflict("You have no rest-day credits. Train on a rest day to earn one.")
    if st["usable"] == 0 and st["limited_by_break"]:
        raise Conflict(f"You took a break recently. For the next 30 days you can use at most {st['small_use_days']} rest-day credit "
                       f"day{'s' if st['small_use_days'] != 1 else ''} (a break and credits share the same monthly allowance).")
    if st["usable"] == 0:
        b = st["block"]
        raise Conflict(f"You have used {b['used']} covered days. Your next credits unlock after {b['weeks_needed']} full training weeks "
                       f"({b['weeks_trained']} of {b['weeks_needed']} done).")
    cover, left = wanted[:st["usable"]], wanted[st["usable"]:]
    rows = session.scalars(select(GymRestCredit).where(
        GymRestCredit.user_id == user_id, GymRestCredit.used_for.is_(None))
        .order_by(GymRestCredit.earned_on).limit(len(cover)).with_for_update()).all()
    now = datetime.now(timezone.utc)
    for row, d in zip(rows, cover):
        row.used_for, row.used_at = d, now
    session.flush()
    return {"covered": [d.isoformat() for d in cover], "left_over": [d.isoformat() for d in left],
            "status": status(session, user_id, on)}


def release(session: Session, user_id: str, day) -> dict:
    g = _g()
    try:
        d = date.fromisoformat(day) if isinstance(day, str) else None
    except ValueError:
        d = None
    if d is None:
        raise ValidationError("day must be a date like 2026-11-16.")
    if d < g.today_ist():
        raise ValidationError("A day that has passed cannot be given back.")
    if not release_day_if_covered(session, user_id, d):
        raise ValidationError("That day is not covered by a credit.")
    return {"released": d.isoformat(), "status": status(session, user_id)}


# ---------------------------------------------------------------- weekly review
def excused_by_category(session: Session, user_id: str, week: date, prof=None) -> dict[str, int]:
    """Each covered day in the week removes one expected session from the muscle day that would have come next in
    the Push, Pull, Legs cycle, because a skipped day does not use up a muscle day."""
    g = _g()
    prof = prof or g.get_profile(session, user_id)
    end = week + timedelta(days=6)
    k = sum(1 for d in excused_days(session, user_id, week, end) if planned_category(prof, d) != "rest")
    if not k:
        return {}
    lifts = {d: c for d, c in g._lift_days(session, user_id, week - timedelta(days=60)).items() if d <= end}
    last_cat = None
    if lifts:
        newest = max(lifts)
        last_cat = max(lifts[newest], key=lifts[newest].get)
    start = ROTATION.index(last_cat) + 1 if last_cat else 0
    out: dict[str, int] = {}
    for i in range(k):
        cat = ROTATION[(start + i) % 3]
        out[cat] = out.get(cat, 0) + 1
    return out


def review_should_wait(session: Session, user_id: str, week: date, on: date) -> bool:
    """A finished week with unclaimed missed days waits until Wednesday while the person holds usable credits."""
    g = _g()
    if on > week + timedelta(days=7 + GRACE_DAYS):
        return False
    prof = g.get_profile(session, user_id)
    if balance(session, user_id) == 0:
        return False
    used, _ = _block(session, user_id, prof, on)
    if used >= BLOCK_CAP:
        return False
    return bool(missed_days(session, user_id, week, week + timedelta(days=6), on))


# ---------------------------------------------------------------- breaks: protected days and excused days
def trained_weeks(session: Session, user_id: str, prof, before: date) -> int:
    """Full training weeks among the last four complete weeks before `before`'s week."""
    g = _g()
    wk = g._week_start(before)
    need = planned_per_week(prof)
    active = _active_days(session, user_id, wk - timedelta(days=7 * ELIGIBLE_OF))
    count = 0
    for i in range(1, ELIGIBLE_OF + 1):
        w = wk - timedelta(days=7 * i)
        if sum(1 for j in range(7) if (w + timedelta(days=j)) in active) >= need:
            count += 1
    return count


def protected_break_days(session: Session, user_id: str, since: date, until: date) -> set[date]:
    """Days of eligible personal breaks that protect the streak: at most 7 per rolling 30 days, and only the small
    amount on days when credits above the small amount were used in the previous 30 days."""
    g = _g()
    prof = g.get_profile(session, user_id)
    small = SMALL_USE_DAYS[prof.plan_code]
    today = g.today_ist()
    lo = since - timedelta(days=WINDOW_DAYS - 1)
    pauses = session.scalars(select(GymPause).where(
        GymPause.user_id == user_id, GymPause.eligible.is_(True), GymPause.reason.not_in(MEDICAL),
        GymPause.start_on <= until, (GymPause.end_on.is_(None)) | (GymPause.end_on >= lo))).all()
    days: set[date] = set()
    for p in pauses:
        d, end = max(p.start_on, lo), min(p.end_on or min(until, today), until)
        while d <= end:
            days.add(d)
            d += timedelta(days=1)
    if not days:
        return set()
    covers = covered_days(session, user_id, lo - timedelta(days=WINDOW_DAYS), until)
    protected: list[date] = []
    for d in sorted(days):
        window_start = d - timedelta(days=WINDOW_DAYS - 1)
        credit_days = sum(1 for c in covers if window_start <= c <= d)
        cap = BREAK_PROTECTED_DAYS if credit_days <= small else small
        if sum(1 for p in protected if window_start <= p < d) < cap:
            protected.append(d)
    return {d for d in protected if since <= d <= until}


def break_status(session: Session, user_id: str, on: date | None = None) -> dict:
    g = _g()
    on = on or g.today_ist()
    prof = g.get_profile(session, user_id)
    small = SMALL_USE_DAYS[prof.plan_code]
    eligible = trained_weeks(session, user_id, prof, on) >= ELIGIBLE_WEEKS
    window = (on - timedelta(days=WINDOW_DAYS - 1), on)
    used_days = sorted(protected_break_days(session, user_id, *window))
    credit_days = len(covered_days(session, user_id, window[0], on + timedelta(days=AHEAD_DAYS)))
    cap = BREAK_PROTECTED_DAYS if credit_days <= small else small
    left = max(0, cap - len(used_days)) if eligible else 0
    reason = None
    if not eligible:
        reason = f"Your streak is not protected on a break unless you trained {ELIGIBLE_WEEKS} full weeks in the last {ELIGIBLE_OF}."
    elif cap == small and cap < BREAK_PROTECTED_DAYS:
        reason = f"Rest-day credits used this month limit protection to {small} day{'s' if small != 1 else ''}."
    if eligible and left == 0 and used_days and reason is None:
        reason = "You have used your protected break days for this month."
    next_on = (used_days[0] + timedelta(days=WINDOW_DAYS)).isoformat() if used_days and left == 0 else None
    return {"eligible": eligible, "protected_days_left": left, "cap": cap, "used": len(used_days),
            "small_use_days": small, "reason": reason, "next_available_on": next_on,
            "medical_unlimited": True}


def excused_days(session: Session, user_id: str, since: date, until: date) -> set[date]:
    """Days the weekly check ignores: credit-covered days and every break day (any reason), except days the person
    actually trained."""
    g = _g()
    out = set(covered_days(session, user_id, since, until))
    today = g.today_ist()
    pauses = session.scalars(select(GymPause).where(
        GymPause.user_id == user_id, GymPause.start_on <= until,
        (GymPause.end_on.is_(None)) | (GymPause.end_on >= since))).all()
    for p in pauses:
        d, end = max(p.start_on, since), min(p.end_on or min(until, today), until)
        while d <= end:
            out.add(d)
            d += timedelta(days=1)
    if not out:
        return out
    return out - _active_days(session, user_id, since)
