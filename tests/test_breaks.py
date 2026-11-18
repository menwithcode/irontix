from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import update

from app.gym import rest_credits, service
from app.gym.loader import load_gym_exercises
from app.gym.models import GymPause, GymPlanEntry, GymProfile, GymRestCredit, GymSetLog
from app.platform.db import session_scope

D = date


@pytest.fixture(scope="module", autouse=True)
def _seed(app):
    with session_scope() as s:
        load_gym_exercises(s)


def _plan(client, user):
    return client.get("/v1/gym/plan", headers=user["headers"]).get_json()["days"]


def _onboard(uid, day):
    with session_scope() as s:
        s.get(GymProfile, uid).onboarded_at = datetime(day.year, day.month, day.day, 6, tzinfo=timezone.utc)


def _lift(uid, day, ex_id, weight=20.0, reps=7):
    with session_scope() as s:
        for i in (1, 2, 3):
            s.add(GymSetLog(user_id=uid, exercise_id=ex_id, logged_on=day, set_number=i, reps=reps, weight_kg=weight))


def _train_days(uid, ex, start, n=6):
    for i in range(n):
        _lift(uid, start + timedelta(days=i), ex)


def _pause(uid, start, end=None, reason="travelling", eligible=True):
    with session_scope() as s:
        s.add(GymPause(user_id=uid, start_on=start, end_on=end, reason=reason, eligible=eligible))


def _credit(uid, earned_on, used_for=None):
    with session_scope() as s:
        s.add(GymRestCredit(user_id=uid, earned_on=earned_on, earned_by="lift", used_for=used_for,
                            used_at=datetime.now(timezone.utc) if used_for else None))


def _today(monkeypatch, holder):
    monkeypatch.setattr(service, "today_ist", lambda: holder[0])


def _trained_user(client, make_user, plan_code="ppl_6day", weeks=((2, 6), (9, 6))):
    """Onboarded 5 Oct, trained the given weeks (start day of November, days): Mon 2 and Mon 9 Nov by default."""
    user = make_user(plan_code=plan_code)
    uid = user["user_id"]
    _onboard(uid, D(2026, 10, 5))
    ex = _plan(client, user)["push"][0]["exercise"]["exercise_id"]
    for start_day, n in weeks:
        _train_days(uid, ex, D(2026, 11, start_day), n)
    return user, uid, ex


# ---------------------------------------------------------------- eligibility and the budget
def test_protection_needs_two_full_training_weeks_in_the_last_four(client, make_user):
    one, uid1, _ = _trained_user(client, make_user, weeks=((9, 6),))
    two, uid2, _ = _trained_user(client, make_user)
    with session_scope() as s:
        assert rest_credits.break_status(s, uid1, D(2026, 11, 16))["eligible"] is False
        st = rest_credits.break_status(s, uid2, D(2026, 11, 16))
        assert st["eligible"] is True and st["protected_days_left"] == 7 and st["cap"] == 7


def test_a_personal_break_protects_seven_days_then_the_streak_is_not_safe(client, make_user, monkeypatch):
    user, uid, _ = _trained_user(client, make_user)
    now = [D(2026, 11, 16)]
    _today(monkeypatch, now)
    with session_scope() as s:
        out = service.start_pause(s, uid, "travelling")
    assert out["protection"]["streak_safe"] is True and out["protection"]["protected_days"] == 7
    now[0] = D(2026, 11, 22)                                              # day 7 of the break (a Sunday)
    with session_scope() as s:
        assert service.streak(s, uid, on=D(2026, 11, 22))["current"] == 22                       # 1 Nov (a rest day) to 22 Nov, nothing lost
        assert service.today_view(s, uid, on=D(2026, 11, 22))["pause"]["freezes_streak"] is True
    now[0] = D(2026, 11, 24)                                              # day 9: day 8 (Monday 23) was not protected
    with session_scope() as s:
        assert service.streak(s, uid, on=D(2026, 11, 24))["current"] == 0
        assert service.today_view(s, uid, on=D(2026, 11, 24))["pause"]["freezes_streak"] is False


def test_a_break_for_someone_not_eligible_does_not_protect_the_streak(client, make_user, monkeypatch):
    user, uid, _ = _trained_user(client, make_user, weeks=((9, 6),))
    now = [D(2026, 11, 16)]
    _today(monkeypatch, now)
    with session_scope() as s:
        out = service.start_pause(s, uid, "busy")
    assert out["protection"]["streak_safe"] is False and "full weeks" in out["protection"]["note"]
    now[0] = D(2026, 11, 18)
    with session_scope() as s:
        assert service.streak(s, uid, on=D(2026, 11, 18))["current"] == 0


def test_injury_and_illness_stay_unlimited_and_protected(client, make_user, monkeypatch):
    user, uid, _ = _trained_user(client, make_user, weeks=((9, 6),))             # not even eligible
    now = [D(2026, 11, 16)]
    _today(monkeypatch, now)
    with session_scope() as s:
        out = service.start_pause(s, uid, "injured")
    assert out["protection"] == {"streak_safe": True, "unlimited": True, "note": "Your streak stays safe for as long as you need."}
    now[0] = D(2026, 12, 20)                                              # five weeks later, still on the break
    with session_scope() as s:
        assert service.streak(s, uid, on=D(2026, 12, 20))["current"] > 30
        assert rest_credits.break_status(s, uid, D(2026, 12, 20))["used"] == 0           # medical days never use the monthly allowance


def test_existing_breaks_keep_their_old_behaviour(client, make_user, monkeypatch):
    user, uid, _ = _trained_user(client, make_user)
    _pause(uid, D(2026, 11, 16), D(2026, 11, 18), eligible=False)                      # a break from before this change
    _today(monkeypatch, [D(2026, 11, 19)])
    with session_scope() as s:
        assert service.streak(s, uid, on=D(2026, 11, 19))["current"] == 0


def test_the_unused_days_of_a_ended_break_stay_available(client, make_user, monkeypatch):
    user, uid, _ = _trained_user(client, make_user)
    _pause(uid, D(2026, 11, 16), D(2026, 11, 18))                                      # 3 days used, then he trained
    _today(monkeypatch, [D(2026, 11, 25)])
    with session_scope() as s:
        st = rest_credits.break_status(s, uid, D(2026, 11, 25))
        assert st["used"] == 3 and st["protected_days_left"] == 4
    _pause(uid, D(2026, 11, 25), D(2026, 11, 30))                                      # a second break of 6 days
    with session_scope() as s:
        assert len(rest_credits.protected_break_days(s, uid, D(2026, 11, 25), D(2026, 11, 30))) == 4
        st = rest_credits.break_status(s, uid, D(2026, 12, 1))
        assert st["protected_days_left"] == 0 and st["next_available_on"] == "2026-12-16"        # the oldest protected day leaves the window


# ---------------------------------------------------------------- the shared budget with credits
def test_credits_above_the_small_amount_limit_break_protection(client, make_user, monkeypatch):
    six, uid6, _ = _trained_user(client, make_user)
    for i in range(5):                                                                 # 5 credit days in the last 30 days
        _credit(uid6, D(2026, 9, 1) + timedelta(days=7 * i), used_for=D(2026, 11, 3) + timedelta(days=i))
    _pause(uid6, D(2026, 11, 16), D(2026, 11, 22))
    _today(monkeypatch, [D(2026, 11, 22)])
    with session_scope() as s:
        assert len(rest_credits.protected_break_days(s, uid6, D(2026, 11, 16), D(2026, 11, 22))) == 2     # the small amount on the 6-day plan
        assert "limit protection to 2 days" in rest_credits.break_status(s, uid6, D(2026, 11, 22))["reason"]
    three, uid3, _ = _trained_user(client, make_user, plan_code="ppl_3day", weeks=((2, 3), (9, 3)))
    for i in range(2):
        _credit(uid3, D(2026, 9, 1) + timedelta(days=7 * i), used_for=D(2026, 11, 3) + timedelta(days=i))
    _pause(uid3, D(2026, 11, 16), D(2026, 11, 22))
    with session_scope() as s:
        assert len(rest_credits.protected_break_days(s, uid3, D(2026, 11, 16), D(2026, 11, 22))) == 1     # the small amount on the 3-day plan


def test_a_small_amount_of_credits_never_blocks_a_break(client, make_user, monkeypatch):
    user, uid, _ = _trained_user(client, make_user)
    for i in range(2):
        _credit(uid, D(2026, 9, 1) + timedelta(days=7 * i), used_for=D(2026, 11, 3) + timedelta(days=i))
    _pause(uid, D(2026, 11, 16), D(2026, 11, 22))
    _today(monkeypatch, [D(2026, 11, 22)])
    with session_scope() as s:
        assert len(rest_credits.protected_break_days(s, uid, D(2026, 11, 16), D(2026, 11, 22))) == 7


def test_break_days_above_the_small_amount_limit_credits(client, make_user, monkeypatch):
    user, uid, _ = _trained_user(client, make_user, weeks=((2, 6),))
    _pause(uid, D(2026, 11, 2), D(2026, 11, 6))                                        # 5 protected break days earlier this month
    for i in range(5):
        _credit(uid, D(2026, 8, 1) + timedelta(days=7 * i))
    _today(monkeypatch, [D(2026, 11, 12)])
    h = user["headers"]
    st = client.get("/v1/gym/rest-credits", headers=h).get_json()
    assert st["balance"] == 5 and st["usable"] == 2 and st["small_use_days"] == 2           # limited to the small amount
    r = client.post("/v1/gym/rest-credits/use", json={"days": ["2026-11-10", "2026-11-11", "2026-11-12"]}, headers=h).get_json()
    assert len(r["covered"]) == 2 and len(r["left_over"]) == 1
    again = client.post("/v1/gym/rest-credits/use", json={"days": ["2026-11-13"]}, headers=h)
    assert again.status_code == 409 and "took a break recently" in again.get_json()["error"]["message"]


# ---------------------------------------------------------------- the weekly check excuses break days
def _decisions(rows):
    return {r["name"]: r["decision"] for r in rows}


def test_a_mid_week_break_no_longer_costs_the_week_one_rep_step(client, make_user):
    """Ravi: trains Mon (Push) and Tue (Pull), then a break from Wed to Tue. Push and Pull expected 2, did 1 each."""
    user = make_user(plan_code="ppl_6day")
    uid = user["user_id"]
    _onboard(uid, D(2026, 10, 5))
    plan = _plan(client, user)
    with session_scope() as s:
        s.execute(update(GymPlanEntry).where(GymPlanEntry.user_id == uid).values(
            added_week=D(2026, 10, 26), last_review_week=D(2026, 11, 2)))
    for day, cat in ((2, "push"), (3, "pull")):
        e = plan[cat][0]
        _lift(uid, D(2026, 11, day), e["exercise"]["exercise_id"], weight=e["working_weight_kg"])
    _pause(uid, D(2026, 11, 4), D(2026, 11, 10))
    with session_scope() as s:
        rows = service.run_weekly_review(s, uid, on=D(2026, 11, 9))
    got = _decisions(rows)
    assert got[plan["push"][0]["exercise"]["name"]] == "progress"                    # was "hold" before
    assert got[plan["pull"][0]["exercise"]["name"]] == "progress"
    assert got[plan["legs"][0]["exercise"]["name"]] == "paused"                      # nothing logged and 4+ break days: as before


def test_the_second_week_of_the_break_is_excused_too(client, make_user):
    """Week 2: Mon and Tue are still on the break, then Legs, Push, Pull, Legs on Wed to Sat."""
    user = make_user(plan_code="ppl_6day")
    uid = user["user_id"]
    _onboard(uid, D(2026, 10, 5))
    plan = _plan(client, user)
    with session_scope() as s:
        s.execute(update(GymPlanEntry).where(GymPlanEntry.user_id == uid).values(
            added_week=D(2026, 11, 2), last_review_week=D(2026, 11, 9)))
    for day, cat in ((11, "legs"), (12, "push"), (13, "pull"), (14, "legs")):
        e = plan[cat][0]
        _lift(uid, D(2026, 11, day), e["exercise"]["exercise_id"], weight=e["working_weight_kg"])
    _pause(uid, D(2026, 11, 4), D(2026, 11, 10))
    with session_scope() as s:
        got = _decisions(service.run_weekly_review(s, uid, on=D(2026, 11, 16)))
    assert got[plan["push"][0]["exercise"]["name"]] == "progress"
    assert got[plan["pull"][0]["exercise"]["name"]] == "progress"
    assert got[plan["legs"][0]["exercise"]["name"]] == "progress"


def test_a_break_day_is_not_an_empty_week_on_the_three_day_plan(client, make_user):
    """Asha: Monday is still on the break; she trains Wed (Pull) and Fri (Legs). Push used to count as an empty week."""
    user = make_user(plan_code="ppl_3day")
    uid = user["user_id"]
    _onboard(uid, D(2026, 10, 5))
    plan = _plan(client, user)
    with session_scope() as s:
        s.execute(update(GymPlanEntry).where(GymPlanEntry.user_id == uid).values(
            added_week=D(2026, 11, 2), last_review_week=D(2026, 11, 9)))
    for day, cat in ((11, "pull"), (13, "legs")):
        e = plan[cat][0]
        _lift(uid, D(2026, 11, day), e["exercise"]["exercise_id"], weight=e["working_weight_kg"])
    _pause(uid, D(2026, 11, 3), D(2026, 11, 9))
    with session_scope() as s:
        got = _decisions(service.run_weekly_review(s, uid, on=D(2026, 11, 16)))
    assert got[plan["push"][0]["exercise"]["name"]] == "excused"                     # was "empty_hold"


def test_a_day_the_person_trained_is_not_excused(client, make_user):
    user, uid, ex = _trained_user(client, make_user)
    _pause(uid, D(2026, 11, 9), D(2026, 11, 11))                                       # but he trained on all three of those days
    with session_scope() as s:
        assert rest_credits.excused_days(s, uid, D(2026, 11, 9), D(2026, 11, 11)) == set()
    _pause(uid, D(2026, 11, 20), D(2026, 11, 21))
    with session_scope() as s:
        assert rest_credits.excused_days(s, uid, D(2026, 11, 20), D(2026, 11, 21)) == {D(2026, 11, 20), D(2026, 11, 21)}


def test_the_break_status_route(client, make_user):
    user = make_user()
    r = client.get("/v1/gym/break-status", headers=user["headers"])
    assert r.status_code == 200
    body = r.get_json()
    assert set(body) >= {"eligible", "protected_days_left", "cap", "used", "small_use_days", "reason", "next_available_on", "medical_unlimited"}
    assert body["eligible"] is False and body["protected_days_left"] == 0
    assert client.get("/v1/gym/break-status").status_code == 401
