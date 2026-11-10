"""Independent oracle for the weekly upgrade.

Written ONLY from the rules text (testing/E2E_TEST_PROMPT.md section 6 and API_REFERENCE.md "How the plan adapts").
It does not import anything from the app and it was not copied from app/gym/service.py.

Rules used (R1..R12):
 R1  Each set scores reps/target x weight_lifted/working_weight, capped at 120%.
 R2  A session is the average of its sets; a missing set counts 0 (planned sets = 3).
 R3  A week is judged on the sessions done (days on which the exercise was logged).
 R4  Move up: quality >= 90% AND sessions done >= expected (1 per week on the 3-day plan, 2 on the 6-day plan).
     Reps +1 up to 13; at 13 the weight goes up 5 kg (never more than 20% of the weight, in real 2.5 kg steps)
     and reps reset to 7.
 R5  Hold: 60% to 90%, or a good week (>= 90%) with a missed session.
 R6  Ease back: under 60%. Reps -2 (minimum 7); at 7 the weight comes down one step.
 R7  Empty week: hold with no penalty; the 2nd, 4th and 8th empty week in a row ease the weight back 10%.
 R8  Instant rule: all planned sets finished at a lower weight than planned -> the plan follows what was lifted.
 R9  Fixed (locked) and paused (mostly paused, i.e. >= 4 of 7 days, and nothing logged) weeks never change.
 R10 The week an exercise was added or swapped is not judged. Each week is judged once, after it ends.
 R11 Ceiling: reaching levelup_weight (lifting at it, or by a weekly move up) pauses further move-ups until the
     lifter continues / swaps / levels up. Assisted movements: less assistance is harder, 0 kg is their milestone.
 R12 Break mode: after 2, 4, 8+ weeks (14, 28, 56 days) away the weights ease back 10%, 20%, 30%.

Assumptions where the text is silent (reported as spec gaps when the app differs):
 A1  "completed" for the instant rule means reps >= current target on every planned set.
 A2  Only the first planned number of sets (3) count towards a session; extra sets are ignored.
 A3  Whenever the weight is eased by an empty-week or a break-return rule, reps reset to 7 (by analogy with
     "weight up, reps reset to 7").
 A4  Rounding to 2.5 kg is round-half-up.
 A5  A bodyweight exercise with working weight 0 uses a 5 kg step (a literal 20% cap would never allow progress).
 A6  An exercise with no weight at all (None, assisted bodyweight) keeps 13 reps at the top (nothing to add).
 A7  A quality for the week is the mean score of the sessions done (all of them).
"""
from __future__ import annotations

import math
from datetime import date, timedelta

FLOOR, CEIL = 7, 13
UP_PCT, EASE_PCT = 90.0, 60.0


def snap(x: float) -> float:
    return math.floor(x / 2.5 + 0.5) * 2.5


def monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def step_for(w) -> float:
    if not w:
        return 5.0                                   # A5
    cap = 0.2 * w
    s = 5.0 if cap >= 5.0 else math.floor(cap / 2.5) * 2.5
    return max(2.5, s)


class Ex:
    def __init__(self, exercise_id, name, category, weight, ceiling, assisted, sets=3, target=FLOOR,
                 added_week=None, entry_id=None):
        self.exercise_id, self.name, self.category = exercise_id, name, category
        self.weight = None if weight is None else float(weight)
        self.ceiling = None if ceiling is None else float(ceiling)
        self.assisted = assisted
        self.sets, self.target = sets, target
        self.added_week = added_week
        self.entry_id = entry_id
        self.locked = False
        self.awaiting = False          # ceiling reached, choice pending
        self.dismissed = False
        self.empty_run = 0
        self.logs: dict[date, list] = {}   # date -> [(reps, weight)]
        self.rows: list[dict] = []

    # ---- scoring -------------------------------------------------------------------------------------
    def set_ratio(self, reps, w) -> float:
        base = reps / max(1, self.target)
        if not self.weight or w is None:
            f = 1.0
        elif self.assisted:
            f = 1.0 if w <= self.weight else self.weight / w
        else:
            f = w / self.weight
        return max(0.0, min(1.2, base * f))

    def session_score(self, sets) -> float:
        r = [self.set_ratio(a, b) for a, b in sets[: self.sets]]
        r += [0.0] * (self.sets - len(r))
        return sum(r) / self.sets

    # ---- instant rule / ceiling at log time ------------------------------------------------------------
    def peek_log(self, sets):
        """What would logging these sets do right now? Returns 'ceiling', 'instant' or None (no mutation)."""
        if self.awaiting:
            return None
        if self.ceiling is not None and not self.assisted and not self.dismissed:
            hi = [s for s in sets if (s[1] or 0) >= self.ceiling and s[0] >= FLOOR]
            if len(hi) >= self.sets:
                return "ceiling"
        if self.weight is not None:
            easier = [s for s in sets if s[1] is not None and s[0] >= self.target and
                      (s[1] > self.weight if self.assisted else s[1] < self.weight)]
            if len(easier) >= self.sets:
                return "instant"
        return None

    def on_log(self, sets):
        ev = self.peek_log(sets)
        if ev == "ceiling":
            self.awaiting = True
        elif ev == "instant":
            easier = [s for s in sets if s[1] is not None and s[0] >= self.target and
                      (s[1] > self.weight if self.assisted else s[1] < self.weight)]
            ws = [s[1] for s in easier[: self.sets]]
            new = snap(max(ws) if self.assisted else min(ws))
            if new != self.weight:
                self.weight = new
            else:
                ev = None
        return ev

    # ---- weekly review ---------------------------------------------------------------------------------
    def _ease10(self, pct=0.10):
        old = self.weight
        if old is None or (old == 0 and not self.assisted):
            return old
        if self.assisted:
            return max(snap(old * (1 + pct)), old + 2.5)
        return max(0.0, min(snap(old * (1 - pct)), old - 2.5))

    def return_ease(self, days_away: int):
        if self.locked:
            return None
        pct = 0.30 if days_away >= 56 else 0.20 if days_away >= 28 else 0.10 if days_away >= 14 else 0.0
        if not pct or self.weight is None:
            return None
        new = self._ease10(pct)
        if new != self.weight:
            old, self.weight, self.target = self.weight, new, FLOOR      # A3
            return (old, new, pct)
        return None

    def close_week(self, week: date, expected: int, paused_days: set):
        days = {d: s for d, s in self.logs.items() if week <= d <= week + timedelta(days=6)}
        done = len(days)
        scores = sorted((self.session_score(s) for s in days.values()), reverse=True)
        quality = (sum(scores) / done * 100) if done else 0.0                 # A7
        adherence = sum(scores[:expected]) / expected * 100
        old_t, old_w = self.target, self.weight
        new_t, new_w = old_t, old_w
        week_days = {week + timedelta(days=i) for i in range(7)}
        decision = "hold"
        if self.locked:
            decision = "locked"
            self.empty_run = 0
        elif len(week_days & paused_days) >= 4 and done == 0:
            decision = "paused"
            self.empty_run = 0
        elif done == 0:
            self.empty_run += 1
            if self.empty_run in (2, 4, 8) and old_w:
                new_w = self._ease10()
                new_t = FLOOR                                                  # A3
                decision = "empty_ease"
            else:
                decision = "empty_hold"
        else:
            self.empty_run = 0
            if quality >= UP_PCT and done >= expected:
                if self.awaiting:
                    decision = "hold"
                elif old_t < CEIL:
                    new_t, decision = old_t + 1, "progress"
                elif old_w is None:
                    new_t, decision = CEIL, "hold"                               # A6
                else:
                    step = step_for(old_w)
                    new_w = max(0.0, old_w - step) if self.assisted else old_w + step
                    new_t, decision = FLOOR, "progress"
                    if not self.dismissed and ((self.assisted and new_w <= 0) or (
                            self.ceiling is not None and not self.assisted and new_w >= self.ceiling)):
                        self.awaiting = True
            elif quality >= EASE_PCT:
                decision = "hold"
            else:
                if old_t > FLOOR:
                    new_t, decision = max(FLOOR, old_t - 2), "ease_back"
                elif old_w:
                    step = step_for(old_w)
                    new_w = old_w + step if self.assisted else max(0.0, old_w - step)
                    decision = "ease_back"
                else:
                    decision = "hold"
        self.target, self.weight = new_t, new_w
        row = {"week_start": week.isoformat(), "exercise_id": self.exercise_id, "name": self.name,
               "decision": decision, "sessions_done": done, "sessions_expected": expected,
               "quality_pct": round(quality, 1), "adherence_pct": round(adherence, 1),
               "old_target": old_t, "new_target": new_t, "old_weight": old_w, "new_weight": new_w,
               "awaiting_after": self.awaiting}
        self.rows.append(row)
        return row


def predict_week_decision_given(pre_target, pre_weight, sessions, expected, *, ceiling=None, assisted=False,
                                locked=False, awaiting=False, empty_run_before=0, paused_n=0, sets=3):
    """One-step prediction from the app's OWN state before the week (used to stop one mismatch from cascading)."""
    e = Ex("x", "x", "x", pre_weight, ceiling, assisted, sets=sets, target=pre_target)
    e.locked, e.awaiting, e.empty_run = locked, awaiting, empty_run_before
    wk = date(2000, 1, 3)
    for i, s in enumerate(sessions):
        e.logs[wk + timedelta(days=i)] = s
    paused = {wk + timedelta(days=i) for i in range(paused_n)}
    return e.close_week(wk, expected, paused)
