"""Cross-account isolation regressions for read-model user_id filters (TENG-98, #318)."""

from datetime import date

from backend.clock import local_today
from backend.models import Run, Shoe
from backend.read_models import highlights, insights, strava_preview
from unit_tests.test_run_pace import client, headers, owner

__all__ = ["client"]


def test_dashboard_previous_month_ignores_other_users_runs(db):
    alice, alice_shoe = owner(db, "prev-month-alice")
    bob, bob_shoe = owner(db, "prev-month-bob")
    db.add_all([
        Run(user_id=alice.id, shoe_id=alice_shoe.id, date="2026-09-05", km=8.0),
        Run(user_id=alice.id, shoe_id=alice_shoe.id, date="2026-10-05", km=10.0),
    ])
    db.commit()

    today = date(2026, 10, 20)
    before = insights.dashboard_analytics(db, alice.id, 2026, 10, today=today)
    assert before["previous_month"]["km"] == 8.0
    assert before["comparison"]["previous_km"] == 8.0

    db.add(Run(user_id=bob.id, shoe_id=bob_shoe.id, date="2026-09-10", km=15.0))
    db.commit()

    after = insights.dashboard_analytics(db, alice.id, 2026, 10, today=today)
    assert after == before


def test_dashboard_recent_seven_days_ignores_other_users_runs(db):
    alice, alice_shoe = owner(db, "recent-7d-alice")
    bob, bob_shoe = owner(db, "recent-7d-bob")
    db.add_all([
        Run(user_id=alice.id, shoe_id=alice_shoe.id, date="2026-10-10", km=6.0),
        Run(user_id=alice.id, shoe_id=alice_shoe.id, date="2026-10-18", km=10.0),
    ])
    db.commit()

    today = date(2026, 10, 20)
    before = insights.dashboard_analytics(db, alice.id, 2026, 10, today=today)
    assert before["recent_7_days"]["km"] == 10.0
    assert before["recent_7_days"]["previous_km"] == 6.0

    db.add_all([
        Run(user_id=bob.id, shoe_id=bob_shoe.id, date="2026-10-09", km=9.0),
        Run(user_id=bob.id, shoe_id=bob_shoe.id, date="2026-10-19", km=12.0),
    ])
    db.commit()

    after = insights.dashboard_analytics(db, alice.id, 2026, 10, today=today)
    assert after == before


def test_year_review_shoe_spending_ignores_other_users_shoes(db):
    alice, alice_shoe = owner(db, "review-shoe-alice")
    bob, _ = owner(db, "review-shoe-bob")
    db.add_all([
        Shoe(
            user_id=alice.id,
            brand="Asics",
            model="Novablast 5",
            date="2026-02-01",
            price=3000,
        ),
        Run(user_id=alice.id, shoe_id=alice_shoe.id, date="2026-06-15", km=10.0),
    ])
    db.commit()

    as_of = date(2026, 12, 31)
    before = highlights.year_review(db, alice.id, 2026, as_of)
    assert before["has_runs"] is True
    assert before["shoes_bought"] == 1
    assert before["shoe_spend"] == 3000.0

    db.add(
        Shoe(
            user_id=bob.id,
            brand="Nike",
            model="Pegasus 41",
            date="2026-05-01",
            price=4500,
        )
    )
    db.commit()

    after = highlights.year_review(db, alice.id, 2026, as_of)
    assert after == before


def test_year_review_biggest_week_ignores_other_users_runs(db):
    alice, alice_shoe = owner(db, "review-week-alice")
    bob, bob_shoe = owner(db, "review-week-bob")
    db.add(Run(user_id=alice.id, shoe_id=alice_shoe.id, date="2026-03-11", km=10.0))
    db.commit()

    as_of = date(2026, 12, 31)
    before = highlights.year_review(db, alice.id, 2026, as_of)
    assert before["has_runs"] is True
    assert before["biggest_week"] == {"week_start": "2026-03-09", "km": 10.0}

    db.add(Run(user_id=bob.id, shoe_id=bob_shoe.id, date="2026-03-12", km=25.0))
    db.commit()

    after = highlights.year_review(db, alice.id, 2026, as_of)
    assert after == before


def test_race_results_race_day_run_ignores_other_users_runs(client, db):
    alice, _ = owner(db, "race-day-alice")
    bob, bob_shoe = owner(db, "race-day-bob")
    today = local_today()
    goal_resp = client.put(
        "/api/race-goal",
        headers=headers(alice),
        json={
            "race_name": "示範半馬",
            "race_date": today.isoformat(),
            "distance_km": 21.0975,
            "target_seconds": 7200,
            "reference_distance_km": 10.0,
            "reference_seconds": 3120,
            "reference_temperature_c": None,
            "plan_weeks": 4,
        },
    )
    assert goal_resp.status_code == 200, goal_resp.text

    before = client.get("/api/race-results", headers=headers(alice)).json()
    assert before["current"] is not None
    assert before["current"]["race_day_run"] is None

    db.add(
        Run(
            user_id=bob.id,
            shoe_id=bob_shoe.id,
            date=today.isoformat(),
            km=21.3,
            duration_seconds=7050,
        )
    )
    db.commit()

    after = client.get("/api/race-results", headers=headers(alice)).json()
    assert after == before
    assert after["current"]["race_day_run"] is None


def test_strava_preview_shoe_suggestion_ignores_other_users_shoes(db):
    alice, _ = owner(db, "strava-preview-alice")
    bob, _ = owner(db, "strava-preview-bob")
    rows: list[dict[str, object]] = [
        {
            "strava_id": "9001",
            "date": "2026-10-15",
            "km": 10.0,
            "duration_seconds": 3300,
            "gear": "Asics Superblast 2",
            "activity_type": "road",
        }
    ]

    before = strava_preview.build_preview(db, alice.id, rows, 0, [])
    assert len(before["gear_groups"]) == 1
    assert before["gear_groups"][0]["suggested_shoe_id"] is None
    assert before["gear_groups"][0]["shoe_name"] is None

    db.add(
        Shoe(
            user_id=bob.id,
            brand="Asics",
            model="Superblast 2",
            date="2026-01-01",
        )
    )
    db.commit()

    after = strava_preview.build_preview(db, alice.id, rows, 0, [])
    assert after == before
    assert after["gear_groups"][0]["suggested_shoe_id"] is None
    assert after["gear_groups"][0]["shoe_name"] is None
