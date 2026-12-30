"""SPEC-017: behavioral invariants, ambiguity and bounded query budgets."""

import json
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from backend import models
from backend.dependencies import get_db
from backend.main import app
from backend.read_models import goal_progress, insights, report_snapshot
from backend.read_models.shoe_statistics import usage_by_shoe
from backend.shoe_metrics import lifecycle_usage_percent, shoe_metrics
from backend.tools import db_tools


@pytest.fixture
def stats_client(db, user_with_token):
    def session():
        yield db

    app.dependency_overrides[get_db] = session
    try:
        with TestClient(app) as client:
            yield client, {"Authorization": f"Bearer {user_with_token[1]}"}
    finally:
        app.dependency_overrides.clear()


def test_goal_progress_api_excludes_manual_adjustment(db, user_with_token, stats_client):
    user, _ = user_with_token
    shoe = models.Shoe(user_id=user.id, brand="A", model="Goal", date="2026-01-01")
    db.add(shoe)
    db.flush()
    db.add_all(
        [
            models.Run(user_id=user.id, shoe_id=shoe.id, date="2026-01-05", km=50),
            models.MonthlyMileage(user_id=user.id, year=2026, month=1, km=150, adjustment_km=100),
        ]
    )
    db.commit()
    client, headers = stats_client
    response = client.get("/api/running-goal/progress?year=2026&month=1", headers=headers)
    assert response.status_code == 200
    assert response.json()["month_km"] == 50
    assert response.json()["month_achievement_percent"] == 40
    assert response.json()["ytd_km"] == 50
    assert response.json() == goal_progress.goal_progress(db, user.id, 2026, 1)
    assert (
        client.get("/api/running-goal/progress?year=2026&month=13", headers=headers).status_code
        == 422
    )


def test_spending_read_model_uses_calendar_months_and_user_scope(db, user_with_token):
    from backend.read_models.spending import spending_summary

    user, _ = user_with_token
    other = models.User(username="spending-other", hashed_password="synthetic")
    db.add(other)
    db.flush()
    db.add_all(
        [
            models.Shoe(
                user_id=user.id,
                brand="A",
                model="One",
                date="2026-03-01",
                price=800,
                orig_price=1000,
            ),
            models.Shoe(
                user_id=user.id,
                brand="A",
                model="Hidden",
                date="2025-01-01",
                price=9999,
                is_deleted=True,
            ),
            models.Shoe(
                user_id=other.id, brand="B", model="Private", date="2020-01-01", price=9999
            ),
        ]
    )
    db.commit()
    result = spending_summary(db, user.id, today=date(2026, 10, 20))
    assert result["start_month"] == "2026-03"
    assert result["month_span"] == 8
    assert result["average_monthly_paid"] == 100
    assert result["total_paid"] == 800
    assert result["savings"] == 200
    assert result["average_discount_percent"] == 80
    assert result["highest_month"] == {"year": 2026, "month": 3, "total_paid": 800}

    # SPEC-133: a legacy shoe without a valid purchase date counts in the totals but not in the
    # monthly average, so the average matches the months it is divided over.
    db.add(models.Shoe(user_id=user.id, brand="A", model="Legacy", date="2024/05/01", price=400))
    db.commit()
    legacy = spending_summary(db, user.id, today=date(2026, 10, 20))
    assert (legacy["total_paid"], legacy["month_span"], legacy["average_monthly_paid"]) == (1200, 8, 100)


def test_spending_summary_api_and_empty_history(stats_client):
    client, headers = stats_client
    result = client.get("/api/spending/summary", headers=headers)
    assert result.status_code == 200
    assert result.json()["month_span"] == 0
    assert result.json()["start_month"] is None
    assert result.json()["monthly"] == []


def test_tools_require_disambiguation_and_accept_owned_ids(db, user_with_token):
    user, _ = user_with_token
    other = models.User(username="matching-other", hashed_password="synthetic")
    db.add(other)
    db.flush()
    shoes = [
        models.Shoe(
            user_id=user.id,
            brand="A",
            model="Same",
            date="2025-01-01",
            mileage=700,
            is_retired=True,
        ),
        models.Shoe(user_id=user.id, brand="A", model="Same", date="2026-01-01", mileage=20),
        models.Shoe(user_id=other.id, brand="A", model="Private", date="2026-01-01"),
        models.Shoe(user_id=user.id, brand="A", model="Gone", date="2026-01-01", is_deleted=True),
    ]
    db.add_all(shoes)
    db.commit()
    for function in (db_tools.shoe_category_status, db_tools.shoe_usage_analytics):
        result = json.loads(function(db, user.id, shoe_name="A Same"))
        assert result["ok"] is False
        assert result["error"] == "ambiguous_shoe"
        assert {row["shoe_id"] for row in result["candidates"]} == {shoes[0].id, shoes[1].id}
        selected = json.loads(function(db, user.id, shoe_id=shoes[1].id))
        assert selected["ok"] is True
        for forbidden in shoes[2:]:
            assert (
                json.loads(function(db, user.id, shoe_id=forbidden.id))["error"] == "shoe_not_found"
            )
    compared = json.loads(
        db_tools.compare_shoes(db, user.id, shoe_a_id=shoes[0].id, shoe_b_id=shoes[1].id)
    )
    assert compared["ok"] is True
    assert compared["shoe_a"]["shoe_id"] != compared["shoe_b"]["shoe_id"]
    assert (
        json.loads(db_tools.compare_shoes(db, user.id, "Same", "Same"))["error"] == "ambiguous_shoe"
    )


@pytest.mark.parametrize("shoe_count", [0, 1, 12])
def test_shoe_usage_batch_has_constant_query_budget(db, user_with_token, shoe_count):
    user, _ = user_with_token
    uid = user.id
    shoes = [
        models.Shoe(user_id=uid, brand="A", model=str(i), date="2026-01-01")
        for i in range(shoe_count)
    ]
    db.add_all(shoes)
    db.flush()
    if shoes:
        db.add(models.Run(user_id=uid, shoe_id=shoes[0].id, date="2026-01-05", km=7))
    db.commit()
    queries = []

    def record(_conn, _cursor, statement, _parameters, _context, _executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            queries.append(statement)

    engine = db.get_bind()
    event.listen(engine, "before_cursor_execute", record)
    try:
        result = json.loads(db_tools.shoe_usage_analytics(db, uid))
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert result["shoe_count"] == shoe_count
    assert sum(row["logged_mileage_km"] for row in result["shoes"]) == (7 if shoes else 0)
    assert len(queries) <= 3, f"N+1 regression: {len(queries)} SELECTs"


def test_strava_parser_errors_are_framework_independent():
    from backend.strava_import import InvalidCSVError, parse_csv

    with pytest.raises(InvalidCSVError):
        parse_csv(b"invalid,headers\n1,2", max_rows=10)


def test_run_summary_is_complete_across_detail_pages_and_deleted_shoes(
    db, user_with_token, stats_client
):
    user, _ = user_with_token
    uid = user.id
    shoe = models.Shoe(
        user_id=uid, brand="A", model="Historical", date="2026-01-01", is_deleted=True
    )
    other = models.User(username="calendar-private", hashed_password="synthetic")
    db.add_all([shoe, other])
    db.flush()
    foreign_shoe = models.Shoe(user_id=other.id, brand="B", model="Private", date="2026-01-01")
    db.add(foreign_shoe)
    db.flush()
    db.add_all(
        [models.Run(user_id=uid, shoe_id=shoe.id, date="2026-01-05", km=1) for _ in range(205)]
    )
    db.add(models.Run(user_id=other.id, shoe_id=foreign_shoe.id, date="2026-01-05", km=999))
    db.commit()
    client, headers = stats_client
    summary = client.get("/api/runs/summary?year=2026&month=1", headers=headers).json()
    assert summary["total_km"] == 205
    assert summary["run_count"] == 205
    assert summary["run_days"] == 1
    assert summary["calendar"][0]["shoes"][0]["shoe_id"] == shoe.id
    rows = client.get("/api/runs?year=2026&month=1&offset=200&limit=201", headers=headers).json()
    assert len(rows) == 5
    assert client.get("/api/runs?year=2026&month=1&day=6", headers=headers).json() == []
    assert client.get("/api/runs?day=1", headers=headers).status_code == 422
    assert client.get("/api/runs?year=2026&month=2&day=31", headers=headers).status_code == 422


def test_shoe_metrics_agree_across_list_analysis_tools_and_export(
    db, user_with_token, stats_client
):
    from backend.exporting import generate_shoe_rows

    user, _ = user_with_token
    shoe = models.Shoe(
        user_id=user.id,
        brand="A",
        model="Metrics",
        date="2026-01-01",
        price=2400,
        orig_price=4000,
        mileage=100,
        expected_mileage=800,
    )
    db.add(shoe)
    db.commit()
    client, headers = stats_client
    listed = client.get("/api/shoes/active", headers=headers).json()[0]
    analysis = client.get(f"/api/shoes/{shoe.id}/analytics", headers=headers).json()
    tool = json.loads(db_tools.compare_shoes(db, user.id, shoe_a_id=shoe.id))
    assert tool["ok"] is False  # Missing second selection never guesses.
    exported = next(generate_shoe_rows([shoe]))
    assert listed["discount_percent"] == exported["折數(%)"] == 60
    assert listed["cost_per_km"] == analysis["usage"]["cost_per_km"] == exported["每km成本"] == 24
    assert (
        listed["usage_percent"]
        == analysis["lifecycle"]["usage_percent"]
        == exported["生命進度(%)"]
        == 12.5
    )


def test_lifecycle_thresholds_agree_at_rounding_boundaries(db, user_with_token):
    from backend.read_models import highlights, insights, report_snapshot
    from backend.read_models import shoes as shoe_reads

    user, _ = user_with_token
    near_monitor = models.Shoe(
        user_id=user.id, brand="A", model="Near80", date="2026-01-01", mileage=639.7, expected_mileage=800
    )
    near_replace = models.Shoe(
        user_id=user.id, brand="A", model="Near90", date="2026-01-01", mileage=719.7, expected_mileage=800
    )
    below_monitor = models.Shoe(
        user_id=user.id, brand="A", model="Below80", date="2026-01-01", mileage=639.568, expected_mileage=800
    )
    below_replace = models.Shoe(
        user_id=user.id, brand="A", model="Below90", date="2026-01-01", mileage=719.5, expected_mileage=800
    )
    no_lifespan = models.Shoe(
        user_id=user.id, brand="A", model="NoCap", date="2026-01-01", mileage=100, expected_mileage=0
    )
    db.add_all([near_monitor, near_replace, below_monitor, below_replace, no_lifespan])
    db.flush()
    # Give Near90 the longest rest so it only drops behind others when flagged near_end.
    db.add_all(
        [
            models.Run(user_id=user.id, shoe_id=near_replace.id, date="2026-04-01", km=5),
            models.Run(user_id=user.id, shoe_id=near_monitor.id, date="2026-05-09", km=5),
            models.Run(user_id=user.id, shoe_id=below_monitor.id, date="2026-05-08", km=5),
            models.Run(user_id=user.id, shoe_id=below_replace.id, date="2026-05-07", km=5),
            models.Run(user_id=user.id, shoe_id=no_lifespan.id, date="2026-05-09", km=5),
        ]
    )
    db.commit()

    listed = {row["model"]: row for row in shoe_reads.list_my_shoes(db, user.id)["shoes"]}
    assert (listed["Near80"]["usage_percent"], listed["Near80"]["lifecycle_status"]) == (80.0, "monitor")
    assert (listed["Near90"]["usage_percent"], listed["Near90"]["lifecycle_status"]) == (90.0, "replace_soon")
    assert (listed["Below80"]["usage_percent"], listed["Below80"]["lifecycle_status"]) == (79.9, "healthy")
    assert (listed["Below90"]["usage_percent"], listed["Below90"]["lifecycle_status"]) == (89.9, "monitor")
    assert (listed["NoCap"]["usage_percent"], listed["NoCap"]["lifecycle_status"]) == (
        None,
        "lifespan_not_configured",
    )

    eol_80 = {row["model"] for row in shoe_reads.nearing_end_of_life(db, user.id, threshold=0.8)["shoes"]}
    assert eol_80 == {"Near80", "Below90", "Near90"}
    eol_90 = {row["model"] for row in shoe_reads.nearing_end_of_life(db, user.id, threshold=0.9)["shoes"]}
    assert eol_90 == {"Near90"}
    eol_0 = {row["model"] for row in shoe_reads.nearing_end_of_life(db, user.id, threshold=0.0)["shoes"]}
    assert "NoCap" not in eol_0

    snapshot = report_snapshot.build_report_stats(db, user.id, 2026, 5, today=date(2026, 5, 10))
    assert {row["model"] for row in snapshot["nearing_end_of_life"]} == {"Near80", "Below90", "Near90"}

    alerts = {
        alert["shoe_id"]: alert
        for alert in insights.dashboard_analytics(db, user.id, 2026, 5, today=date(2026, 5, 10))["alerts"]
    }
    assert set(alerts) == {near_monitor.id, below_replace.id, near_replace.id}
    assert alerts[near_monitor.id]["severity"] == "warning"
    assert "80.0%" in alerts[near_monitor.id]["message"]
    assert alerts[below_replace.id]["severity"] == "warning"
    assert "89.9%" in alerts[below_replace.id]["message"]
    assert alerts[near_replace.id]["severity"] == "urgent"
    assert "90.0%" in alerts[near_replace.id]["message"]

    assert insights.shoe_analytics(db, user.id, near_monitor.id, today=date(2026, 5, 10))["lifecycle"][
        "usage_percent"
    ] == 80.0
    assert insights.shoe_analytics(db, user.id, near_replace.id, today=date(2026, 5, 10))["lifecycle"][
        "usage_percent"
    ] == 90.0

    # Near90 (89.9625% -> 90.0%) is demoted past the top-3 suggestions even though it rested longest.
    top_suggestions = highlights.shoe_suggestion(db, user.id, date(2026, 5, 10))
    assert near_replace.id not in [row["shoe_id"] for row in top_suggestions]
    by_id = {row["shoe_id"]: row for row in top_suggestions}
    assert (by_id[below_replace.id]["usage_percent"], by_id[below_replace.id]["near_end"]) == (89.9, False)

    # When only Near80 and Near90 remain active, Near90 is flagged near_end and ranked after Near80.
    db.query(models.Shoe).filter(
        models.Shoe.id.in_([below_monitor.id, below_replace.id, no_lifespan.id])
    ).update({"is_retired": True})
    db.commit()
    pair_suggestions = highlights.shoe_suggestion(db, user.id, date(2026, 5, 10))
    assert [(row["shoe_id"], row["usage_percent"], row["near_end"]) for row in pair_suggestions] == [
        (near_monitor.id, 80.0, False),
        (near_replace.id, 90.0, True),
    ]


def test_dashboard_and_monthly_report_share_the_same_shoe_totals(db, user_with_token):
    """SPEC-181: both read models take each shoe's month from usage_by_shoe."""
    user, _token = user_with_token
    other = models.User(username="usage-other", hashed_password="synthetic")
    db.add(other)
    db.flush()
    light = models.Shoe(user_id=user.id, brand="A", model="Light", date="2026-01-01")
    heavy = models.Shoe(user_id=user.id, brand="B", model="Heavy", date="2026-01-01")
    deleted = models.Shoe(user_id=user.id, brand="Secret", model="Gone", date="2026-01-01", is_deleted=True)
    foreign = models.Shoe(user_id=other.id, brand="Private", model="Theirs", date="2026-01-01")
    db.add_all([light, heavy, deleted, foreign])
    db.flush()
    db.add_all([
        models.Run(user_id=user.id, shoe_id=light.id, date="2026-10-01", km=3.335),
        models.Run(user_id=user.id, shoe_id=heavy.id, date="2026-10-02", km=10.1),
        models.Run(user_id=user.id, shoe_id=heavy.id, date="2026-10-03", km=10.2),
        models.Run(user_id=user.id, shoe_id=deleted.id, date="2026-10-04", km=7),
        models.Run(user_id=user.id, shoe_id=foreign.id, date="2026-10-05", km=1),
        models.Run(user_id=other.id, shoe_id=foreign.id, date="2026-10-05", km=99),
    ])
    db.commit()

    runs = db.query(models.Run).filter(models.Run.user_id == user.id).all()
    assert [(row.shoe_id, row.name, row.run_count) for row in usage_by_shoe(db, user.id, runs)] == [
        (heavy.id, "B Heavy", 2), (deleted.id, "鞋款已刪除", 1), (light.id, "A Light", 1), (foreign.id, "鞋款已刪除", 1),
    ]
    assert usage_by_shoe(db, user.id, []) == []
    dashboard = insights.dashboard_analytics(db, user.id, 2026, 10, today=date(2026, 10, 20))["shoe_usage"]
    report = report_snapshot.build_report_stats(db, user.id, 2026, 10, today=date(2026, 10, 20))["month_run_stats"]
    assert [(row["name"], row["km"], row["count"]) for row in dashboard] == [
        (row["shoe"], row["km"], row["wear_count"]) for row in report["runs_per_shoe"]
    ]


def test_the_shoe_list_and_the_alerts_use_one_rounded_usage():
    """SPEC-192: 89.96% was "90%, replace soon" in the alerts and under 90% in the list."""
    shoe = models.Shoe(brand="A", model="Near", date="2026-01-01", price=0, orig_price=0,
                       mileage=719.7, expected_mileage=800, categories=["Daily"])
    assert shoe_metrics(shoe)["usage_percent"] == lifecycle_usage_percent(shoe) == 90.0


def test_equal_kilometres_order_shoes_by_id(db, user_with_token):
    """SPEC-192: the month's main shoe does not depend on the order the runs were read in."""
    user, _token = user_with_token
    runs = [models.Run(user_id=user.id, shoe_id=shoe_id, date="2026-05-01", km=5) for shoe_id in (9, 4)]
    assert [row.shoe_id for row in usage_by_shoe(db, user.id, runs)] == [4, 9]


def test_the_month_before_a_future_month_ends_today(db, user_with_token):
    """SPEC-192: a run dated tomorrow (saved further east) is in no month's figures yet."""
    user, _token = user_with_token
    db.add_all([models.Run(user_id=user.id, shoe_id=1, date=day, km=5) for day in ("2026-05-10", "2026-05-11")])
    db.commit()
    answer = insights.dashboard_analytics(db, user.id, 2026, 6, today=date(2026, 5, 10))
    assert answer["previous_month"]["km"] == 5.0
