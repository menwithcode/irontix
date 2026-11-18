"""Per-set weekly progression maths. Pure functions: no database, no clock.

Every set slot (1, 2, 3) is worked out on its own from what the person actually did, never from what the app
suggested. See WEEKLY_UPDATE_DESIGN.md for the rules this implements."""
from __future__ import annotations

REP_LO, REP_HI = 8, 13          # reps are always inside this range
WEEKS_PER_STEP = 5              # one weight step takes about five weeks: roughly +1 rep a week across the range
EPLEY = 30.0                    # strength = weight x (1 + reps / 30)
SNAP = 2.5                      # weights are always a multiple of 2.5 kg
MAX_STEP_PCT = 0.20             # a step is never more than 20% of the current weight


def snap(x: float, unit: float = SNAP) -> float:
    return round(x / unit) * unit


def half_up(x: float) -> int:
    return int(x + 0.5)


def strength(weight: float, reps: float) -> float:
    """Estimated strength of a set (Epley): how much the person could lift once, roughly."""
    return weight * (1 + reps / EPLEY)


def reps_for(strength_value: float, weight: float) -> float:
    """How many reps at `weight` are worth `strength_value`."""
    return EPLEY * (strength_value / weight - 1)


def effective_step(step: float, weight: float) -> float:
    """The exercise's weight step, but never more than 20% of the weight and always a multiple of 2.5 kg, so a
    light weight does not jump by a huge percentage."""
    cap = (weight * MAX_STEP_PCT // SNAP) * SNAP
    return max(SNAP, min(step, cap))


def weekly_gain(step: float, weight: float) -> float:
    """Strength gain for one week. It follows the dataset's own step: a step takes WEEKS_PER_STEP weeks, so heavier
    loads (where one step is a smaller share) gain more slowly."""
    return (effective_step(step, weight) / weight) / WEEKS_PER_STEP


def next_from_strength(strength_value: float, weight: float, step: float, *, ceiling: float | None = None,
                       floor_weight: float | None = None) -> dict:
    """The next target (reps, weight) for a set whose current strength is `strength_value`, anchored on `weight`.

    Returns {"reps", "weight", "capped", "strength"}. `capped` is True when the weight is held at the level ceiling;
    `strength` is the exact (unrounded) target strength, which the plan keeps so small weekly gains are not lost to
    rounding."""
    if weight <= 0 or strength_value <= 0:
        raise ValueError("weight and strength must be positive")
    if strength_value <= weight:
        # A week with very different loads (15 reps at 32.5 kg on Monday, 3 reps at 57.5 kg on Thursday) can average to
        # less than one rep at the base weight. Start instead from the weight where that strength is worth about
        # REP_LO reps, rounded down to a real step. This only runs where the old code raised an error.
        weight = max(SNAP, (strength_value / (1 + REP_LO / EPLEY)) // SNAP * SNAP)
        if strength_value <= weight:
            weight = SNAP
    target = strength_value * (1 + weekly_gain(step, weight))
    w, r, capped = float(weight), reps_for(target, float(weight)), False
    for _ in range(8):                                               # too many reps: add weight
        if half_up(r) <= REP_HI:
            break
        nw = w + effective_step(step, w)
        if ceiling is not None and nw > ceiling + 1e-9:
            if w < ceiling - 1e-9:
                w = ceiling                                          # go up to the ceiling itself, no further
                r = reps_for(target, w)
            capped = True
            r = min(r, float(REP_HI))
            break
        w, r = nw, reps_for(target, nw)
    for _ in range(8):                                               # too few reps: take weight off
        if half_up(r) >= REP_LO:
            break
        nw = w - effective_step(step, w)
        if floor_weight is not None and nw < floor_weight - 1e-9:
            if w <= floor_weight + 1e-9:
                r = float(REP_LO)                                    # cannot go lighter
                break
            nw = floor_weight
        if nw <= 0:
            r = float(REP_LO)
            break
        w, r = nw, reps_for(target, nw)
    return {"reps": min(REP_HI, max(REP_LO, half_up(r))), "weight": snap(w), "capped": capped, "strength": target}


def next_target(reps: int, weight: float, step: float, **kw) -> dict:
    if reps < 1:
        raise ValueError("a set needs at least one rep")
    return next_from_strength(strength(weight, reps), weight, step, **kw)


def aggregate_slot(samples: list[tuple[int, float]]) -> tuple[float, float]:
    """One set slot over a week. `samples` are (reps, weight) in time order, one per session.

    Returns (average strength, anchor weight). The average, not the best, so a one-off PR attempt cannot distort the
    plan. The anchor is the weight used most often (a tie goes to the latest)."""
    if not samples:
        raise ValueError("no samples")
    e = sum(strength(w, r) for r, w in samples) / len(samples)
    counts: dict[float, list[int]] = {}
    for i, (_, w) in enumerate(samples):
        counts.setdefault(w, []).append(i)
    anchor = max(counts, key=lambda w: (len(counts[w]), counts[w][-1]))
    return e, anchor
