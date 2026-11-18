from __future__ import annotations

from collections import defaultdict
from statistics import mean, median
from datetime import date, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.admin.models import AdminAudit
from app.auth.models import User
from app.gym.service import IST, today_ist

MANAGED_DOMAIN = "@managed.invalid"
LEVEL_ORDER = ("easy", "medium", "hard", "pro")
LEVEL_LABEL = {"easy": "Beginner", "medium": "Little Experienced", "hard": "Pro", "pro": "Elite"}
PLAN_LABEL = {"ppl_3day": "3-day", "ppl_6day": "6-day"}


def mask_email(email: str) -> str:
    if "@" not in email:
        return "***"
    name, domain = email.split("@", 1)
    return f"{name[:1]}***@{domain}"


def audit(session: Session, admin_user_id: str, action: str, params: dict, ip: str | None) -> None:
    session.add(AdminAudit(admin_user_id=admin_user_id, action=action[:64], params=params, ip=(ip or "")[:64] or None))
    session.flush()


def _by_day(session: Session, sql: str, **params) -> dict[date, int]:
    return {row[0]: int(row[1]) for row in session.execute(text(sql), params)}


def _days(end: date, n: int) -> list[date]:
    return [end - timedelta(days=n - 1 - i) for i in range(n)]


def _series(data: dict[date, int], days: list[date]) -> list[dict]:
    return [{"date": d.isoformat(), "value": data.get(d, 0)} for d in days]


def _pct_change(now: float, before: float) -> float | None:
    if before == 0:
        return None if now == 0 else 100.0
    return round((now - before) / before * 100, 1)


def _real_users_filter() -> str:
    return "u.deleted_at is null"


def _signups(session: Session) -> dict[date, int]:
    return _by_day(session, """select (u.created_at at time zone 'Asia/Kolkata')::date d, count(*) from users u group by 1""")


def _invited_signups(session: Session) -> dict[date, int]:
    return _by_day(session, f"""select (u.created_at at time zone 'Asia/Kolkata')::date d, count(*) from users u
        where u.deleted_at is null and u.email like '%{MANAGED_DOMAIN}' group by 1""")


def _invited_total(session: Session) -> int:
    return int(session.scalar(text(f"select count(*) from users u where u.deleted_at is null and u.email like '%{MANAGED_DOMAIN}'")) or 0)


def _deletions(session: Session) -> dict[date, int]:
    return _by_day(session, """select (u.deleted_at at time zone 'Asia/Kolkata')::date d, count(*) from users u
        where u.deleted_at is not null group by 1""")


def _engaged_pairs(session: Session, since: date) -> dict[date, set[str]]:
    out: dict[date, set[str]] = defaultdict(set)
    for d, uid in session.execute(text("select logged_on, user_id::text from gym_set_logs where logged_on >= :s "
                                       "union select logged_on, user_id::text from gps_activities where logged_on >= :s"), {"s": since}):
        out[d].add(uid)
    return out


def _window_count(pairs: dict[date, set[str]], end: date, n: int) -> int:
    seen: set[str] = set()
    for i in range(n):
        seen |= pairs.get(end - timedelta(days=i), set())
    return len(seen)


def _total_users(session: Session) -> int:
    return int(session.scalar(text(f"select count(*) from users u where {_real_users_filter()}")) or 0)


def overview(session: Session, days: int = 30) -> dict:
    days = max(7, min(days, 365))
    today = today_ist()
    rng = _days(today, days)
    spark_days = _days(today, 14)
    signups, deletions = _signups(session), _deletions(session)
    pairs = _engaged_pairs(session, today - timedelta(days=days + 28))
    total = _total_users(session)
    invited, invited_n = _invited_signups(session), _invited_total(session)

    dau = {d: len(pairs.get(d, ())) for d in rng}
    wau = {d: _window_count(pairs, d, 7) for d in rng}
    mau = {d: _window_count(pairs, d, 28) for d in rng}
    stick = {d: (round(dau[d] / mau[d] * 100) if mau[d] else 0) for d in rng}

    cum = total
    cumulative: dict[date, int] = {}
    for d in reversed(rng):
        cumulative[d] = cum
        cum -= signups.get(d, 0) - deletions.get(d, 0)

    def spark(m: dict) -> list[int]:
        return [m.get(d, 0) for d in spark_days]

    def card(key, label, value, now, before, series, suffix=""):
        return {"key": key, "label": label, "value": value, "suffix": suffix,
                "change_pct": _pct_change(now, before), "spark": series}

    yday = today - timedelta(days=1)
    cards = [
        card("total_users", "Total users", total, total, cumulative.get(spark_days[0], total), spark(cumulative)),
        card("invited_users", "Invited by link", invited_n, invited_n, invited_n - sum(invited.get(d, 0) for d in spark_days), spark(invited)),
        card("dau", "DAU", dau[today], dau[today], dau.get(yday, 0), spark(dau)),
        card("wau", "WAU", wau[today], wau[today], wau.get(today - timedelta(days=7), 0), spark(wau)),
        card("mau", "MAU", mau[today], mau[today], mau.get(today - timedelta(days=28), 0), spark(mau)),
        card("stickiness", "Stickiness", stick[today], stick[today], stick.get(yday, 0), spark(stick), "%"),
        card("signups_today", "Sign-ups today", signups.get(today, 0), signups.get(today, 0), signups.get(yday, 0), spark(signups)),
        card("deletions_today", "Deletions today", deletions.get(today, 0), deletions.get(today, 0), deletions.get(yday, 0), spark(deletions)),
        {"key": "avg_session", "label": "Average session", "value": None, "suffix": "", "change_pct": None, "spark": [],
         "note": "Starts when time tracking ships"},
        _growth_card(session),
    ]
    return {
        "as_of": datetime.now(IST).isoformat(timespec="seconds"),
        "days": days,
        "cards": cards,
        "charts": {
            "dau": _series(dau, rng),
            "signups": _series(signups, rng),
            "deletions": _series(deletions, rng),
        },
        "errors": errors(session, days=14)["groups"][:3],
        "health": health(session),
        "server": _server_state(session),
    }


def _server_state(session: Session) -> dict | None:
    try:
        from app.admin import server
        state = server.quick_state(session)
        return {"state": state} if state else None
    except Exception:
        return None


def timeseries(session: Session, days: int = 30) -> dict:
    days = max(7, min(days, 365))
    today = today_ist()
    rng = _days(today, days)
    signups, deletions = _signups(session), _deletions(session)
    invited = _invited_signups(session)
    pairs = _engaged_pairs(session, today - timedelta(days=days))
    total = _total_users(session)
    cum, cumulative = total, {}
    for d in reversed(rng):
        cumulative[d] = cum
        cum -= signups.get(d, 0) - deletions.get(d, 0)
    dau = {d: len(pairs.get(d, ())) for d in rng}
    rows = [{"date": d.isoformat(), "signups": signups.get(d, 0), "deletions": deletions.get(d, 0),
             "net": signups.get(d, 0) - deletions.get(d, 0), "invited": invited.get(d, 0), "active": dau[d], "total": cumulative[d]} for d in reversed(rng)]
    s_total, d_total = sum(signups.get(d, 0) for d in rng), sum(deletions.get(d, 0) for d in rng)
    return {
        "days": days,
        "total_users": _series(cumulative, rng),
        "signups": _series(signups, rng),
        "deletions": _series(deletions, rng),
        "engaged": _series(dau, rng),
        "invited": _series(invited, rng),
        "totals": {"invited": sum(invited.get(d, 0) for d in rng), "invited_total": _invited_total(session), "signups": s_total, "deletions": d_total, "net": s_total - d_total,
                   "deletion_rate_pct": round(d_total / s_total * 100, 1) if s_total else None},
        "rows": rows[:60],
    }


def levels(session: Session) -> dict:
    rows = session.execute(text(f"""select p.level, p.plan_code, count(*) from gym_profiles p join users u on u.id = p.user_id
        where {_real_users_filter()} and p.onboarded_at is not null group by 1, 2""")).all()
    by_level: dict[str, int] = defaultdict(int)
    by_plan: dict[str, int] = defaultdict(int)
    matrix: dict[tuple[str, str], int] = defaultdict(int)
    for level, plan, n in rows:
        by_level[level] += n
        by_plan[plan] += n
        matrix[(level, plan)] += n
    total = sum(by_level.values())
    since = today_ist() - timedelta(days=30)
    new_rows = session.execute(text(f"""select p.level, count(*) from gym_profiles p join users u on u.id = p.user_id
        where {_real_users_filter()} and p.onboarded_at is not null
          and (u.created_at at time zone 'Asia/Kolkata')::date >= :s group by 1"""), {"s": since}).all()
    new_total = sum(n for _, n in new_rows)
    new_map = {lv: n for lv, n in new_rows}

    def share(n: int, whole: int) -> float:
        return round(n / whole * 100, 1) if whole else 0.0

    return {
        "total": total,
        "levels": [{"level": lv, "label": LEVEL_LABEL[lv], "users": by_level.get(lv, 0), "pct": share(by_level.get(lv, 0), total)} for lv in LEVEL_ORDER],
        "plans": [{"plan": pc, "label": PLAN_LABEL[pc], "users": by_plan.get(pc, 0), "pct": share(by_plan.get(pc, 0), total)} for pc in PLAN_LABEL],
        "matrix": [{"level": lv, "label": LEVEL_LABEL[lv], **{pc: matrix.get((lv, pc), 0) for pc in PLAN_LABEL}} for lv in LEVEL_ORDER],
        "new_signups_30d": {"total": new_total, "levels": [{"level": lv, "label": LEVEL_LABEL[lv], "users": new_map.get(lv, 0), "pct": share(new_map.get(lv, 0), new_total)} for lv in LEVEL_ORDER]},
        "level_changes": None,
        "by_source": _levels_by_source(session),
    }


GROWTH_FLAT = 0.02
GROWTH_BUCKETS = ((-1e9, -0.10, "Down more than 10%"), (-0.10, -GROWTH_FLAT, "Down 2% to 10%"), (-GROWTH_FLAT, GROWTH_FLAT, "About the same"),
                  (GROWTH_FLAT, 0.10, "Up 2% to 10%"), (0.10, 0.25, "Up 10% to 25%"), (0.25, 0.50, "Up 25% to 50%"), (0.50, 1e9, "Up more than 50%"))
TENURE_BUCKETS = ((0, 4, "Under 4 weeks"), (4, 8, "4 to 8 weeks"), (8, 1e9, "8 weeks or more"))


def summarise_growth(rows: list, level_of: dict, source_of: dict | None = None) -> dict:
    by_ue: dict[tuple, dict] = defaultdict(dict)
    for user, exercise, week, e1 in rows:
        by_ue[(user, exercise)][week] = float(e1)
    per_user: dict[str, list] = defaultdict(list)
    for (user, _), weeks in by_ue.items():
        keys = sorted(weeks)
        span = (keys[-1] - keys[0]).days
        if len(keys) < 2 or span < 14:
            continue
        base, cur = weeks[keys[0]], weeks[keys[-1]]
        if base <= 0 or cur <= 0:
            continue
        total = max(-0.5, min(2.0, cur / base - 1))
        weekly = max(-0.2, min(0.5, (cur / base) ** (7 / span) - 1))
        per_user[user].append((total, weekly, span / 7))
    people = [{"user": u, "g": mean(i[0] for i in items), "w": mean(i[1] for i in items), "weeks": max(i[2] for i in items)}
              for u, items in per_user.items()]
    out = {"eligible_users": len(people), "users_with_sets": len({r[0] for r in rows}), "mean_growth_pct": None, "median_growth_pct": None,
           "mean_weekly_pct": None, "improved_pct": None, "same_pct": None, "declined_pct": None, "histogram": [], "by_level": [], "by_tenure": [], "by_source": [],
           "note": ("Average change in estimated strength (heaviest set, adjusted for reps) from each person's first week to their latest week, "
                    "averaged over their lifts, then averaged over people. Needs a lift logged in two weeks at least 14 days apart. "
                    "Bodyweight, assisted and flagged sets are left out.")}
    if not people:
        return out
    gs = [p["g"] for p in people]
    n = len(people)
    pct = lambda v: round(v * 100, 1)
    out.update(mean_growth_pct=pct(mean(gs)), median_growth_pct=pct(median(gs)), mean_weekly_pct=round(mean(p["w"] for p in people) * 100, 2),
               improved_pct=round(sum(g > GROWTH_FLAT for g in gs) / n * 100), same_pct=round(sum(-GROWTH_FLAT <= g <= GROWTH_FLAT for g in gs) / n * 100),
               declined_pct=round(sum(g < -GROWTH_FLAT for g in gs) / n * 100))
    out["histogram"] = [{"label": lab, "people": sum(lo <= g < hi for g in gs)} for lo, hi, lab in GROWTH_BUCKETS]
    levels: dict[str, list] = defaultdict(list)
    for p in people:
        levels[level_of.get(p["user"])].append(p["g"])
    out["by_level"] = [{"level": lv, "label": LEVEL_LABEL[lv], "people": len(levels[lv]), "mean_growth_pct": pct(mean(levels[lv])) if levels[lv] else None}
                       for lv in LEVEL_ORDER]
    out["by_tenure"] = [{"label": lab, "people": len(sel), "mean_growth_pct": pct(mean(sel)) if sel else None}
                        for lo, hi, lab in TENURE_BUCKETS for sel in [[p["g"] for p in people if lo <= p["weeks"] < hi]]]
    sources: dict[str, list] = defaultdict(list)
    for p in people:
        sources[(source_of or {}).get(p["user"], "self")].append(p["g"])
    out["by_source"] = [{"key": k, "label": lab, "people": len(sources[k]), "mean_growth_pct": pct(mean(sources[k])) if sources[k] else None}
                        for k, lab in (("self", "Signed up themselves"), ("invited", "Invited by link"))]
    return out


def progress(session: Session) -> dict:
    rows = session.execute(text(f"""select l.user_id::text, l.exercise_id, date_trunc('week', l.logged_on)::date wk,
          max(l.weight_kg * (1 + l.reps / 30.0)) e1
        from gym_set_logs l join users u on u.id = l.user_id join gym_exercises x on x.exercise_id = l.exercise_id
        where {_real_users_filter()} and l.flag is null and l.weight_kg > 0 and l.reps between 1 and 20
          and not (x.start_weight_kg is null and x.name ilike '%assist%')
        group by 1, 2, 3""")).all()
    level_of = {uid: lv for uid, lv in session.execute(text("select user_id::text, level from gym_profiles"))}
    source_of = {uid: ("invited" if inv else "self") for uid, inv in session.execute(
        text(f"select id::text, (email like '%{MANAGED_DOMAIN}') from users where deleted_at is null"))}
    return summarise_growth(rows, level_of, source_of)


def _growth_card(session: Session) -> dict:
    g = progress(session)
    value = g["mean_growth_pct"]
    note = f"{g['eligible_users']} people, median {g['median_growth_pct']}%" if value is not None else "Needs people who trained 2+ weeks apart"
    return {"key": "avg_growth", "label": "Average strength growth", "value": value, "suffix": "%" if value is not None else "",
            "change_pct": None, "spark": [], "note": note}


def _levels_by_source(session: Session) -> list:
    rows = session.execute(text(f"""select (u.email like '%{MANAGED_DOMAIN}') inv, p.level, count(*) from gym_profiles p join users u on u.id = p.user_id
        where {_real_users_filter()} and p.onboarded_at is not null group by 1, 2""")).all()
    out = {lv: {"self": 0, "invited": 0} for lv in LEVEL_ORDER}
    for inv, lv, n in rows:
        if lv in out:
            out[lv]["invited" if inv else "self"] += int(n)
    return [{"level": lv, "label": LEVEL_LABEL[lv], **out[lv]} for lv in LEVEL_ORDER]


def weekly_engine(session: Session) -> dict:
    today = today_ist()
    start = today - timedelta(days=today.weekday() + 7 * 7)
    rows = session.execute(text("select week_start, decision, count(*) from gym_weekly_reviews where week_start >= :s group by 1, 2 order by 1"), {"s": start}).all()
    weeks: dict[date, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for wk, decision, n in rows:
        weeks[wk][decision] += n
    decisions = sorted({d for w in weeks.values() for d in w})
    last = session.scalar(text("select max(created_at) from gym_weekly_reviews"))
    this_week = today - timedelta(days=today.weekday())
    this_total = sum(weeks.get(this_week, {}).values())
    engine_errors = int(session.scalar(text("select count(*) from app_issues where created_at > now() - interval '24 hours' and (message ilike '%weekly%' or path ilike '%weekly%')")) or 0)
    if last is None:
        status, reasons = "idle", ["No weekly review has run yet."]
    elif engine_errors:
        status, reasons = "red", [f"{engine_errors} error(s) mentioning the weekly review in the last 24 hours."]
    else:
        status, reasons = "green", ["No weekly-review errors in the last 24 hours.", "Reviews have run before."]
    return {
        "status": status,
        "reasons": reasons,
        "last_run": last.isoformat() if last else None,
        "decisions": decisions,
        "weeks": [{"week_start": wk.isoformat(), "total": sum(v.values()), **{k: v.get(k, 0) for k in decisions}} for wk, v in sorted(weeks.items())],
        "this_week_reviews": this_total,
        "overdue_weeks": None,
        "self_test": None,
    }


def invites(session: Session) -> dict:
    today = today_ist()
    rng = _days(today, 30)
    status_rows = session.execute(text("select status, count(*) from managed_relationships group by 1")).all()
    by_status = {s: int(n) for s, n in status_rows}
    total = sum(by_status.values())
    accepted = by_status.get("accepted", 0) + by_status.get("active", 0)
    per_day = _by_day(session, "select (created_at at time zone 'Asia/Kolkata')::date, count(*) from managed_relationships group by 1")
    by_type = {t: int(n) for t, n in session.execute(text("select relation_type, count(*) from managed_relationships group by 1")).all()}
    avg_hours = session.scalar(text("select avg(extract(epoch from (accepted_at - created_at)) / 3600) from managed_relationships where accepted_at is not null"))
    creators = session.execute(text(f"""select u.id::text, u.email, count(*) total,
          count(*) filter (where r.accepted_at is not null) accepted,
          count(*) filter (where r.status = 'pending') pending,
          count(*) filter (where r.revoked_at is not null) revoked,
          max(r.created_at) last_created,
          count(*) filter (where r.managed_user_id is not null and exists (select 1 from gym_set_logs l where l.user_id = r.managed_user_id)) trained
        from managed_relationships r join users u on u.id = r.manager_user_id
        group by u.id, u.email order by total desc limit 50""")).all()
    inv = session.execute(text(f"""select count(*), count(*) filter (where exists (select 1 from gym_set_logs l where l.user_id = u.id)),
          count(*) filter (where exists (select 1 from gym_set_logs l where l.user_id = u.id and l.logged_on >= :since))
        from users u where u.deleted_at is null and u.email like '%{MANAGED_DOMAIN}'"""), {"since": today - timedelta(days=6)}).one()
    return {
        "invitees": {"accounts": int(inv[0]), "trained": int(inv[1]), "active_7d": int(inv[2]),
                     "trained_pct": round(inv[1] / inv[0] * 100) if inv[0] else None},
        "total": total,
        "by_status": by_status,
        "accepted": accepted,
        "accept_rate_pct": round(accepted / total * 100) if total else None,
        "avg_hours_to_accept": round(float(avg_hours), 1) if avg_hours is not None else None,
        "per_day": _series(per_day, rng),
        "by_type": [{"type": t, "count": by_type.get(t, 0)} for t in ("coach", "parent", "friend", "other")],
        "creators": [{"user_id": uid, "email": mask_email(em), "created": t, "accepted": a, "pending": p, "revoked": r,
                      "trained": int(tr), "last_created": lc.isoformat() if lc else None} for uid, em, t, a, p, r, lc, tr in creators],
        "note": "Counts come from the current invite rows. Links made by someone who later deleted their account are no longer included.",
    }


def users(session: Session, q: str = "", level: str = "", plan: str = "", page: int = 1, per_page: int = 25, source: str = "") -> dict:
    page = max(1, page)
    where = [_real_users_filter()]
    params: dict = {"limit": per_page, "offset": (page - 1) * per_page}
    if q:
        where.append("u.email ilike :q")
        params["q"] = f"%{q.strip()[:80]}%"
    if level in LEVEL_ORDER:
        where.append("p.level = :level")
        params["level"] = level
    if plan in PLAN_LABEL:
        where.append("p.plan_code = :plan")
        params["plan"] = plan
    if source == "invited":
        where.append(f"u.email like '%{MANAGED_DOMAIN}'")
    elif source == "self":
        where.append(f"u.email not like '%{MANAGED_DOMAIN}'")
    cond = " and ".join(where)
    base = f"from users u left join gym_profiles p on p.user_id = u.id where {cond}"
    total = int(session.scalar(text(f"select count(*) {base}"), params) or 0)
    rows = session.execute(text(f"""select u.id::text, u.email, u.created_at, p.level, p.plan_code,
          (select max(logged_on) from gym_set_logs l where l.user_id = u.id) last_set,
          (select count(distinct logged_on) from gym_set_logs l where l.user_id = u.id) days_trained,
          (u.email like '%{MANAGED_DOMAIN}') invited
        {base} order by u.created_at desc limit :limit offset :offset"""), params).all()
    return {
        "total": total, "page": page, "per_page": per_page,
        "items": [{"user_id": uid, "email": "Invited by link" if inv else mask_email(em), "source": "Invited" if inv else "Self", "joined": (c.astimezone(IST).date().isoformat() if c else None),
                   "level": LEVEL_LABEL.get(lv), "plan": PLAN_LABEL.get(pc),
                   "last_trained": ls.isoformat() if ls else None, "days_trained": int(dt or 0)}
                  for uid, em, c, lv, pc, ls, dt, inv in rows],
    }


def reveal_email(session: Session, user_id: str) -> str | None:
    user = session.get(User, user_id)
    return user.email if user is not None else None


def errors(session: Session, days: int = 14) -> dict:
    days = max(1, min(days, 90))
    rows = session.execute(text("""select issue_type, left(message, 160) m, coalesce(path, '') p, count(*) n,
          count(distinct user_id) people, min(created_at) first_seen, max(created_at) last_seen
        from app_issues where created_at > now() - make_interval(days => :d)
        group by 1, 2, 3 order by max(created_at) desc limit 50"""), {"d": days}).all()
    return {"days": days, "groups": [{"type": t, "message": m, "endpoint": p, "count": int(n), "people": int(pe),
                                       "first_seen": f.isoformat(), "last_seen": l.isoformat()} for t, m, p, n, pe, f, l in rows]}


def health(session: Session) -> dict:
    exercises = int(session.scalar(text("select count(*) from gym_exercises")) or 0)
    recent = int(session.scalar(text("select count(*) from app_issues where created_at > now() - interval '1 hour'")) or 0)
    return {
        "database": "ok",
        "exercises_loaded": exercises,
        "errors_last_hour": recent,
        "status": "red" if exercises == 0 else ("amber" if recent else "green"),
        "checked_at": datetime.now(IST).isoformat(timespec="seconds"),
    }
