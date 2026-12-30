"""SPEC-038 training trends and shoe rotation read models."""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from backend.credentials import get_password_hash
from backend.dependencies import get_db
from backend.main import app
from backend.models import Run, RunningGoal, Shoe, User
from backend.read_models.highlights import year_review
from backend.read_models.trends import shoe_timeline, training_trends
from unit_tests.token_helpers import token_for


@pytest.fixture
def client(db):
    def override_get_db():
        yield db

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _shoe(db, user_id, **values):
    shoe = Shoe(user_id=user_id, brand=values.pop("brand", "Mizuno"), model=values.pop("model", "Sky"),
                date="2026-01-01", price=5000, mileage=0, expected_mileage=800, monthly_km=0, **values)
    db.add(shoe)
    db.flush()
    return shoe


def _runs(db, user_id, shoe_id, *rows):
    db.add_all(Run(user_id=user_id, shoe_id=shoe_id, date=day, km=km) for day, km in rows)
    db.commit()


def test_heatmap_merges_same_day_runs_and_counts_streaks(db, user_with_token):
    user, _ = user_with_token
    shoe = _shoe(db, user.id)
    _runs(db, user.id, shoe.id, ("2026-03-01", 5), ("2026-03-01", 3.5), ("2026-03-02", 10),
          ("2026-03-03", 4), ("2026-03-10", 6), ("2026-03-11", 6), ("2026-03-12", 6))

    result = training_trends(db, user.id, 2026, date(2026, 3, 13))

    assert result["daily"][0] == {"date": "2026-03-01", "km": 8.5}
    assert len(result["daily"]) == 6
    assert result["streaks"] == {"longest_days": 3, "longest_end": "2026-03-03", "current_days": 3}
    # A full day without a run ends the current streak.
    assert training_trends(db, user.id, 2026, date(2026, 3, 14))["streaks"]["current_days"] == 0


def test_streaks_continue_across_new_year(db, user_with_token):
    """SPEC-170 AC-3: a streak that began in December goes on in January; past years have no current one."""
    user, _ = user_with_token
    shoe = _shoe(db, user.id)
    other = User(username="streak-other", hashed_password="synthetic")
    db.add(other)
    db.flush()
    # 2026-12-13 .. 2027-01-02 without a break, after an older run; another account ran on 12-12.
    streak = [(date(2026, 12, 13) + timedelta(days=offset)).isoformat() for offset in range(21)]
    _runs(db, user.id, shoe.id, ("2026-12-10", 5), *((day, 5) for day in streak), ("2027-01-05", 5))
    _runs(db, other.id, _shoe(db, other.id).id, ("2026-12-12", 5))

    def streaks(year, as_of):
        return training_trends(db, user.id, year, as_of)["streaks"]

    assert streaks(2026, date(2026, 12, 31))["current_days"] == 19
    # Not run yet on 1 January: the streak is still alive and nothing contradicts it.
    db.query(Run).filter(Run.date >= "2027-01-01", Run.user_id == user.id).delete()
    db.commit()
    assert streaks(2027, date(2027, 1, 1)) == {"longest_days": 19, "longest_end": "2026-12-31", "current_days": 19}
    assert streaks(2027, date(2027, 1, 2)) == {"longest_days": 0, "longest_end": None, "current_days": 0}
    _runs(db, user.id, shoe.id, ("2027-01-01", 5), ("2027-01-02", 5), ("2027-01-05", 5))
    assert streaks(2027, date(2027, 1, 2)) == {"longest_days": 21, "longest_end": "2027-01-02", "current_days": 21}
    # The year keeps the length it reached after the streak ends, and the year review agrees.
    assert streaks(2027, date(2027, 1, 5)) == {"longest_days": 21, "longest_end": "2027-01-02", "current_days": 1}
    assert year_review(db, user.id, 2027, date(2027, 1, 5))["longest_streak_days"] == 21
    assert streaks(2026, date(2027, 1, 5)) == {"longest_days": 19, "longest_end": "2026-12-31", "current_days": None}
    assert streaks(2028, date(2027, 1, 5))["current_days"] is None, "a year that has not started"


def test_weekly_load_flags_jump_over_previous_four_week_average(db, user_with_token):
    user, _ = user_with_token
    shoe = _shoe(db, user.id)
    # Four steady 20 km weeks (Mondays 2026-09-07 .. 09-28), then a 30 km week (+50%).
    _runs(db, user.id, shoe.id, ("2026-09-07", 20), ("2026-09-14", 20), ("2026-09-21", 20),
          ("2026-09-28", 20), ("2026-10-05", 30), ("2026-10-12", 25))

    weeks = training_trends(db, user.id, 2026, date(2026, 10, 14))["weekly"]

    assert len(weeks) == 16
    by_start = {week["week_start"]: week for week in weeks}
    assert by_start["2026-10-05"]["baseline_km"] == 20
    assert by_start["2026-10-05"]["change_percent"] == 50
    assert by_start["2026-10-05"]["spike"] is True
    # 25 km over a 22.5 km baseline is +11%: normal variation, not flagged.
    assert by_start["2026-10-12"]["spike"] is False
    assert by_start["2026-10-12"]["partial"] is True
    assert by_start["2026-10-05"]["partial"] is False
    # Tiny base weeks never flag, however large the percentage.
    assert by_start["2026-09-07"]["spike"] is False
    assert weeks[-1]["week_start"] == "2026-10-12"


def test_cumulative_goal_line_and_projection(db, user_with_token):
    user, _ = user_with_token
    db.add(RunningGoal(user_id=user.id, start_year=2026, monthly_km=100))
    shoe = _shoe(db, user.id)
    _runs(db, user.id, shoe.id, ("2026-01-01", 10), ("2026-01-10", 20))

    cumulative = training_trends(db, user.id, 2026, date(2026, 1, 10))["cumulative"]

    assert cumulative["yearly_goal_km"] == 1200
    assert len(cumulative["goal_km"]) == 365 and cumulative["goal_km"][-1] == 1200
    assert len(cumulative["actual_km"]) == 10
    assert cumulative["actual_km"][0] == 10 and cumulative["actual_km"][-1] == 30
    assert cumulative["expected_km"] == round(1200 * 10 / 365, 2)
    assert cumulative["delta_km"] == round(30 - 1200 * 10 / 365, 2)
    assert cumulative["projected_km"] == round(30 / 10 * 365, 2)


def test_future_year_is_empty_and_past_year_is_complete(db, user_with_token):
    user, _ = user_with_token
    shoe = _shoe(db, user.id)
    _runs(db, user.id, shoe.id, ("2025-12-31", 12))

    future = training_trends(db, user.id, 2027, date(2026, 5, 1))
    assert future["end_date"] is None and future["daily"] == [] and future["weekly"] == []
    past = training_trends(db, user.id, 2025, date(2026, 5, 1))
    assert past["end_date"] == "2025-12-31"
    assert len(past["cumulative"]["actual_km"]) == 365
    assert past["cumulative"]["ytd_km"] == 12


def test_shoe_timeline_orders_rotation_and_flags_idle_active_shoes(db, user_with_token):
    user, _ = user_with_token
    old = _shoe(db, user.id, model="Old", is_retired=True)
    idle = _shoe(db, user.id, model="Idle")
    daily = _shoe(db, user.id, model="Daily")
    deleted = _shoe(db, user.id, model="Gone", is_deleted=True)
    _shoe(db, user.id, model="Unworn")
    _runs(db, user.id, old.id, ("2025-01-01", 10), ("2025-08-01", 5))
    _runs(db, user.id, idle.id, ("2025-06-01", 8), ("2026-03-01", 8))
    _runs(db, user.id, daily.id, ("2026-02-01", 7), ("2026-04-28", 9))
    _runs(db, user.id, deleted.id, ("2024-01-01", 3))

    result = shoe_timeline(db, user.id, date(2026, 5, 1))

    # Retired, deleted and never-worn shoes are not in rotation.
    assert [row["shoe_id"] for row in result["shoes"]] == [idle.id, daily.id]
    rows = {row["shoe_id"]: row for row in result["shoes"]}
    assert rows[idle.id]["idle"] is True and rows[idle.id]["days_since_last_run"] == 61
    assert rows[daily.id] == {
        "shoe_id": daily.id, "first_run_date": "2026-02-01",
        "last_run_date": "2026-04-28", "km": 16, "shoe_km": 0, "other_km": -16, "run_count": 2,
        "days_since_last_run": 3, "idle": False,
    }


def test_shoe_timeline_splits_shoe_mileage_into_runs_and_walking(db, user_with_token):
    # SPEC-067: the shoes table shows total mileage; walks and warm-ups on the shoe are outside the run log.
    user, _ = user_with_token
    rider = _shoe(db, user.id, model="Wave Rider 29")
    rider.mileage = 407.2
    _runs(db, user.id, rider.id, ("2026-11-05", 6.04), ("2026-11-10", 359.15))
    row = shoe_timeline(db, user.id, date(2026, 11, 18))["shoes"][0]
    assert (row["km"], row["shoe_km"], row["other_km"], row["run_count"]) == (365.19, 407.2, 42.01, 2)


def test_trend_endpoints_are_user_scoped(client, db, user_with_token):
    user, token = user_with_token
    other = User(username="other", hashed_password=get_password_hash("pass1234"))
    db.add(other)
    db.commit()
    mine, theirs = _shoe(db, user.id), _shoe(db, other.id)
    _runs(db, user.id, mine.id, ("2026-01-05", 5))
    _runs(db, other.id, theirs.id, ("2026-01-06", 42))
    headers = {"Authorization": f"Bearer {token}"}

    trends = client.get("/api/analytics/trends?year=2026", headers=headers).json()
    timeline = client.get("/api/analytics/shoe-timeline", headers=headers).json()

    assert [row["date"] for row in trends["daily"]] == ["2026-01-05"]
    assert [row["shoe_id"] for row in timeline["shoes"]] == [mine.id]
    other_headers = {"Authorization": f"Bearer {token_for(other)}"}
    other_trends = client.get("/api/analytics/trends?year=2026", headers=other_headers).json()
    assert [row["km"] for row in other_trends["daily"]] == [42]
    assert client.get("/api/analytics/trends?year=2026").status_code == 401
    assert client.get("/api/analytics/trends?year=1800", headers=headers).status_code == 422


def test_weekly_goal_longest_run_and_weekday_mix(db, user_with_token):
    """SPEC-056: the weekly target follows the annual goal line; each week has its longest run."""
    user, _ = user_with_token
    db.add(RunningGoal(user_id=user.id, start_year=2026, monthly_km=100))
    shoe = _shoe(db, user.id)
    # Monday 10-05 has two runs (25 km, longest 15); Saturday 10-10 a 21.1 km long run.
    _runs(db, user.id, shoe.id, ("2025-12-29", 9), ("2026-10-05", 10), ("2026-10-05", 15),
          ("2026-10-10", 21.1), ("2026-10-12", 5))

    result = training_trends(db, user.id, 2026, date(2026, 10, 14))

    assert result["weekly_goal"] == {"active": True, "km": round(1200 * 7 / 365, 2)}
    weeks = {week["week_start"]: week for week in result["weekly"]}
    assert (weeks["2026-10-05"]["km"], weeks["2026-10-05"]["longest_km"], weeks["2026-10-05"]["goal_met"]) == (46.1, 21.1, True)
    assert (weeks["2026-10-12"]["longest_km"], weeks["2026-10-12"]["goal_met"]) == (5, False)
    assert weeks["2026-09-28"]["longest_km"] == 0
    weekday = result["weekday"]
    assert [row["weekday"] for row in weekday] == list(range(7))
    # The 2025-12-29 Monday belongs to the previous year and is not counted.
    # Two runs on Monday 10-05 count as two runs on one running day (v4.14.1).
    assert weekday[0] == {"weekday": 0, "km": 30, "run_days": 2, "runs": 3, "pace": None}
    assert weekday[5] == {"weekday": 5, "km": 21.1, "run_days": 1, "runs": 1, "pace": None}
    assert sum(row["run_days"] for row in weekday) == 3

    before_goal = training_trends(db, user.id, 2025, date(2026, 10, 14))
    assert before_goal["weekly_goal"]["active"] is False
    assert not any(week["goal_met"] for week in before_goal["weekly"])
    future = training_trends(db, user.id, 2027, date(2026, 10, 14))
    assert future["weekday"] == [{"weekday": day, "km": 0, "run_days": 0, "runs": 0, "pace": None} for day in range(7)]


def test_weekly_window_pages_through_a_past_year_and_stays_inside_it(db):
    """SPEC-072: a past year's weekly charts can go back to January instead of only Sep–Dec."""
    user = User(username="pager", hashed_password="x")
    other = User(username="pager-other", hashed_password="x")
    db.add_all([user, other])
    db.flush()
    _runs(db, user.id, _shoe(db, user.id).id, ("2024-03-05", 21.0))
    _runs(db, other.id, _shoe(db, other.id).id, ("2024-03-05", 99.0))
    today = date(2026, 11, 18)

    latest = training_trends(db, user.id, 2024, today)
    assert latest["weekly_window"] == {"end": "2024-12-31", "has_earlier": True, "has_later": False}
    assert latest["weekly"][0]["week_start"] == "2024-09-16"

    spring = training_trends(db, user.id, 2024, today, date(2024, 4, 30))
    assert spring["weekly_window"] == {"end": "2024-04-30", "has_earlier": True, "has_later": True}
    march = next(week for week in spring["weekly"] if week["week_start"] == "2024-03-04")
    assert march["km"] == 21.0 and march["longest_km"] == 21.0, "only this account's runs"
    assert not any(week["partial"] for week in spring["weekly"])

    first = training_trends(db, user.id, 2024, today, date(2023, 6, 1))
    assert first["weekly_window"]["has_earlier"] is False
    assert first["weekly"][0]["week_start"] == "2024-01-01" and len(first["weekly"]) == 16
    beyond = training_trends(db, user.id, 2024, today, date(2025, 3, 1))
    assert beyond["weekly_window"]["end"] == "2024-12-31"


def test_trends_api_accepts_a_weekly_window_end(client, user_with_token):
    _user, token = user_with_token
    headers = {"Authorization": f"Bearer {token}"}
    ok = client.get("/api/analytics/trends?year=2024&weeks_end=2024-05-01", headers=headers)
    assert ok.status_code == 200 and ok.json()["weekly_window"]["end"] == "2024-05-01"
    assert client.get("/api/analytics/trends?year=2024&weeks_end=not-a-date", headers=headers).status_code == 422


def test_a_window_ending_earlier_in_the_latest_week_has_no_later_weeks(db):
    """SPEC-192: paging forward from Thursday 14 May would show the same weeks again."""
    user = User(username="same-week", hashed_password="hash")
    db.add(user)
    db.commit()
    as_of = date(2026, 5, 16)  # Saturday
    for end, later in ((date(2026, 5, 14), False), (date(2026, 5, 10), True)):
        assert training_trends(db, user.id, 2026, as_of, weeks_end=end)["weekly_window"]["has_later"] is later
