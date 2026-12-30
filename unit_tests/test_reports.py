"""Tests for the AI monthly report feature (one-shot generation + persistence)."""

import json
from datetime import UTC, date, datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend import llm, schemas
from backend.credentials import get_password_hash
from backend.database import Base
from backend.dependencies import get_db
from backend.main import app
from backend.models import MonthlyReport, Run, Shoe, User
from backend.read_models import report_snapshot
from backend.routers import agent as agent_routes
from backend.routers import reports as report_routes
from unit_tests.token_helpers import token_for


@pytest.fixture
def db(dispose_test_engines):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    session = TestSession()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def client(db):
    def override_get_db():
        yield db
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
def mock_llm(monkeypatch):
    resolve = MagicMock(return_value="free-model:free")
    stream = MagicMock(return_value=iter(["# 9月報告", "本月跑量穩定。"]))
    monkeypatch.setattr(llm, "resolve_allowed_model", resolve)
    monkeypatch.setattr(llm, "call_llm_stream", stream)
    return stream


def _auth_header(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.parametrize("timestamp", [
    datetime(2026, 10, 20, 0, 30, tzinfo=UTC).replace(tzinfo=None),  # SQLite representation
    datetime(2026, 10, 20, 0, 30, tzinfo=UTC),
    datetime(2026, 10, 20, 8, 30, tzinfo=timezone(timedelta(hours=8))),
])
def test_report_timestamp_normalizes_to_explicit_utc(timestamp):
    assert schemas.serialize_utc_timestamp(timestamp) == "2026-10-20T00:30:00+00:00"


def test_saved_report_timestamps_include_timezone(client, db, user_with_token):
    user, token = user_with_token
    db.add(MonthlyReport(
        user_id=user.id, year=2026, month=9, content_md="mock report", model="mock",
        created_at=datetime(2026, 10, 20, 0, 30, tzinfo=UTC),
        updated_at=datetime(2026, 10, 20, 0, 30, tzinfo=UTC),
    ))
    db.commit()
    db.expire_all()
    result = client.get("/api/reports/2026/9", headers=_auth_header(token))
    assert result.status_code == 200
    for key in ("created_at", "updated_at"):
        assert result.json()[key] == "2026-10-20T00:30:00+00:00"
    history = client.get("/api/reports", headers=_auth_header(token))
    assert history.json()[0]["updated_at"] == result.json()["updated_at"]


def _all_events(text):
    return [
        json.loads(line.removeprefix("data: ").strip())
        for line in text.split("\n")
        if line.startswith("data: ")
    ]


def _add_shoe(db, user_id, brand="Mizuno", model="Wave Sky 7", mileage=100):
    shoe = Shoe(
        user_id=user_id, brand=brand, model=model, date="2026-01-01",
        price=2390, orig_price=4780, mileage=mileage,
        expected_mileage=800, monthly_km=60, categories=["Daily"],
    )
    db.add(shoe)
    db.commit()
    db.refresh(shoe)
    return shoe


def _add_run(db, user_id, shoe_id, date, km):
    run = Run(user_id=user_id, shoe_id=shoe_id, date=date, km=km)
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


# ── build_report_stats ────────────────────────────────────────

def test_build_report_stats_computes_month_numbers(db):
    user = User(username="statsuser", hashed_password=get_password_hash("pass1234"))
    db.add(user)
    db.commit()
    db.refresh(user)
    shoe_a = _add_shoe(db, user.id, brand="Mizuno", model="Wave Sky 7")
    shoe_b = _add_shoe(db, user.id, brand="New Balance", model="Rebel v5")
    _add_run(db, user.id, shoe_a.id, "2026-06-01", 10)
    _add_run(db, user.id, shoe_a.id, "2026-06-05", 8)
    _add_run(db, user.id, shoe_b.id, "2026-06-10", 12)
    _add_run(db, user.id, shoe_a.id, "2026-05-20", 20)
    _add_run(db, user.id, shoe_a.id, "2025-12-31", 5)

    stats = report_snapshot.build_report_stats(db, user.id, 2026, 6)

    assert stats["report_month"] == {"year": 2026, "month": 6}
    assert stats["month_run_stats"]["month_km"] == 30.0
    assert stats["month_run_stats"]["run_count"] == 3
    assert stats["month_run_stats"]["run_days"] == 3
    assert stats["month_run_stats"]["primary_shoe"] == {"shoe": "Mizuno Wave Sky 7", "km": 18.0}
    assert stats["prev_month_run_km"] == 20.0
    assert stats["prev_month_delta_km"] == 10.0
    assert stats["ytd_run_km"] == 50.0
    assert stats["running_goal"]["monthly_km"] == 125.0
    assert stats["running_goal"]["yearly_km"] == 1500.0
    assert stats["running_goal"]["active"] is True
    assert stats["overall_monthly_stats"]["status"] == "no_records"


def test_build_report_stats_handles_month_without_runs(db):
    user = User(username="emptyuser", hashed_password=get_password_hash("pass1234"))
    db.add(user)
    db.commit()
    db.refresh(user)
    _add_shoe(db, user.id)

    stats = report_snapshot.build_report_stats(db, user.id, 2026, 6)

    assert stats["month_run_stats"]["month_km"] == 0.0
    assert stats["month_run_stats"]["run_count"] == 0
    assert stats["month_run_stats"]["primary_shoe"] is None
    assert stats["prev_month_run_km"] == 0.0
    assert stats["prev_month_delta_km"] == 0.0
    assert stats["ytd_run_km"] == 0.0


def test_build_report_stats_masks_soft_deleted_shoe_but_keeps_run_totals(db):
    user = User(username="deletedshoe", hashed_password=get_password_hash("pass1234"))
    db.add(user)
    db.commit()
    db.refresh(user)
    deleted = _add_shoe(db, user.id, brand="SecretBrand", model="DeletedModel")
    deleted.is_deleted = True
    db.commit()
    kept = _add_shoe(db, user.id, brand="Mizuno", model="Wave Sky 7")
    _add_run(db, user.id, deleted.id, "2026-11-03", 10)
    _add_run(db, user.id, kept.id, "2026-11-05", 4)

    stats = report_snapshot.build_report_stats(db, user.id, 2026, 11, today=date(2026, 11, 20))

    month = stats["month_run_stats"]
    assert month["month_km"] == 14.0
    assert month["run_count"] == 2
    assert month["primary_shoe"] == {"shoe": "鞋款已刪除", "km": 10.0}
    assert month["runs_per_shoe"] == [
        {"shoe": "鞋款已刪除", "km": 10.0, "wear_count": 1},
        {"shoe": "Mizuno Wave Sky 7", "km": 4.0, "wear_count": 1},
    ]
    assert "SecretBrand" not in json.dumps(stats, ensure_ascii=False)


def test_build_report_stats_tolerates_run_without_matching_shoe(db):
    user = User(username="orphanrun", hashed_password=get_password_hash("pass1234"))
    other = User(username="orphanowner", hashed_password=get_password_hash("pass1234"))
    db.add_all([user, other])
    db.commit()
    foreign = _add_shoe(db, other.id, brand="Private", model="Hidden")
    # A malformed legacy row: the run is ours but its shoe belongs to someone else.
    _add_run(db, user.id, foreign.id, "2026-11-03", 6)

    stats = report_snapshot.build_report_stats(db, user.id, 2026, 11, today=date(2026, 11, 20))

    assert stats["month_run_stats"]["runs_per_shoe"] == [
        {"shoe": "鞋款已刪除", "km": 6.0, "wear_count": 1},
    ]
    assert "Private" not in json.dumps(stats, ensure_ascii=False)


def test_current_month_report_compares_the_same_period(db):
    user = User(username="sameperiod", hashed_password=get_password_hash("pass1234"))
    db.add(user)
    db.commit()
    shoe = _add_shoe(db, user.id)
    _add_run(db, user.id, shoe.id, "2026-09-05", 40)
    _add_run(db, user.id, shoe.id, "2026-09-20", 60)
    _add_run(db, user.id, shoe.id, "2026-10-05", 50)
    _add_run(db, user.id, shoe.id, "2026-10-20", 100)

    stats = report_snapshot.build_report_stats(
        db, user.id, 2026, 10, today=date(2026, 10, 13)
    )

    assert stats["month_run_stats"]["month_km"] == 50
    assert stats["prev_month_run_km"] == 40
    assert stats["prev_month_delta_km"] == 10
    assert stats["comparison_label"] == "較上月同期"
    assert stats["comparison_through_day"] == 13


def test_build_report_messages_only_provides_backend_numbers(db):
    user = User(username="msguser", hashed_password=get_password_hash("pass1234"))
    db.add(user)
    db.commit()
    db.refresh(user)
    _add_shoe(db, user.id)
    _add_run(db, user.id, db.query(Shoe).first().id, "2026-06-01", 10)

    stats = report_snapshot.build_report_stats(db, user.id, 2026, 6)
    messages = report_snapshot.build_report_messages(stats)

    assert [m["role"] for m in messages] == ["system", "user"]
    assert "不得自行計算、估算或杜撰" in messages[0]["content"]
    assert "目標達成率" in messages[0]["content"]
    assert "本月一句話摘要" in messages[0]["content"]
    assert "markdown 表格" in messages[0]["content"]
    assert "二級標題（##）" in messages[0]["content"]
    assert "鞋款輪替" not in messages[0]["content"]
    assert "鞋款壽命與退役提醒" in messages[0]["content"]
    serialized = json.dumps(stats, ensure_ascii=False)
    assert '"month_km"' in serialized and "10.0" in serialized


# ── POST /api/reports/generate ────────────────────────────────

def test_generate_report_streams_and_persists(client, db, user_with_token, mock_llm):
    user, token = user_with_token
    shoe = _add_shoe(db, user.id)
    _add_run(db, user.id, shoe.id, "2026-06-01", 10)

    res = client.post(
        "/api/reports/generate",
        headers={**_auth_header(token), "Fly-Client-IP": "198.51.100.1"},
        json={"year": 2026, "month": 6},
    )

    assert res.status_code == 200
    events = _all_events(res.text)
    assert [e["type"] for e in events] == ["token", "token", "done"]
    assert events[-1]["model"] == "free-model:free"
    assert mock_llm.call_count == 1

    row = db.query(MonthlyReport).filter(MonthlyReport.user_id == user.id).one()
    assert row.content_md == "# 9月報告本月跑量穩定。"
    assert row.model == "free-model:free"
    assert row.stats_json["report_month"] == {"year": 2026, "month": 6}
    assert row.stats_json["month_run_stats"]["month_km"] == 10.0


def test_generate_report_snapshot_excludes_other_accounts_and_non_training_runs(
    client, db, user_with_token, mock_llm
):
    user, token = user_with_token
    user_id = user.id
    shoe = _add_shoe(db, user.id)
    _add_run(db, user.id, shoe.id, "2026-06-01", 10)
    db.add_all([
        Run(user_id=user.id, shoe_id=shoe.id, date="2026-06-02", km=7, activity_type="hike"),
        Run(user_id=user.id, shoe_id=shoe.id, date="2026-06-03", km=3, activity_type="walk"),
    ])
    other = User(username="reportother", hashed_password=get_password_hash("pass1234"))
    db.add(other)
    db.commit()
    other_id = other.id
    other_shoe = _add_shoe(db, other.id, brand="OtherBrand", model="OtherModel")
    _add_run(db, other.id, other_shoe.id, "2026-06-04", 42)

    res = client.post(
        "/api/reports/generate",
        headers={**_auth_header(token), "Fly-Client-IP": "198.51.100.1"},
        json={"year": 2026, "month": 6},
    )

    assert res.status_code == 200
    row = db.query(MonthlyReport).filter(MonthlyReport.user_id == user_id).one()
    month = row.stats_json["month_run_stats"]
    assert month["month_km"] == 10.0
    assert month["run_count"] == 1
    assert month["runs_per_shoe"] == [{"shoe": "Mizuno Wave Sky 7", "km": 10.0, "wear_count": 1}]
    assert "OtherBrand" not in json.dumps(row.stats_json, ensure_ascii=False)
    assert "OtherBrand" not in json.dumps(mock_llm.call_args, ensure_ascii=False, default=str)
    assert db.query(MonthlyReport).filter(MonthlyReport.user_id == other_id).count() == 0


def test_generate_report_uses_the_model_selected_in_report_tab(
    client, user_with_token, monkeypatch
):
    _user, token = user_with_token
    resolve = MagicMock(return_value="vendor/selected:free")
    stream = MagicMock(return_value=iter(["完成"]))
    monkeypatch.setattr(llm, "resolve_allowed_model", resolve)
    monkeypatch.setattr(llm, "call_llm_stream", stream)

    response = client.post(
        "/api/reports/generate",
        headers={**_auth_header(token), "Fly-Client-IP": "198.51.100.11"},
        json={"year": 2026, "month": 6, "model": "vendor/selected:free"},
    )

    assert response.status_code == 200
    resolve.assert_called_once_with(
        llm.LLMProvider.openrouter, "vendor/selected:free"
    )
    assert stream.call_args.args[1] == "vendor/selected:free"


def test_generate_report_regenerate_overwrites_same_month(
    client, db, user_with_token, mock_llm
):
    user, token = user_with_token
    headers = {**_auth_header(token), "Fly-Client-IP": "198.51.100.2"}
    payload = {"year": 2026, "month": 6}
    assert client.post("/api/reports/generate", headers=headers, json=payload).status_code == 200
    mock_llm.return_value = iter(["第二版報告"])
    assert client.post("/api/reports/generate", headers=headers, json=payload).status_code == 200

    rows = db.query(MonthlyReport).filter(MonthlyReport.user_id == user.id).all()
    assert len(rows) == 1
    assert rows[0].content_md == "第二版報告"


def test_generate_report_rejects_future_month(client, user_with_token, mock_llm):
    _user, token = user_with_token
    now = datetime.now(UTC)

    res = client.post(
        "/api/reports/generate",
        headers={**_auth_header(token), "Fly-Client-IP": "198.51.100.3"},
        json={"year": now.year + 1, "month": now.month},
    )

    assert res.status_code == 422
    assert mock_llm.call_count == 0


def test_refused_report_requests_never_spend_the_ai_quota(client, user_with_token, mock_llm, monkeypatch):
    """SPEC-133: the future-month and model checks run before the AI rate limits."""
    _user, token = user_with_token
    spent = []
    monkeypatch.setattr(report_routes, "enforce_agent_request_limits", lambda request, user_id: spent.append(user_id))
    now = datetime.now(UTC)
    future = client.post("/api/reports/generate", headers=_auth_header(token),
                         json={"year": now.year + 1, "month": now.month})
    assert future.status_code == 422

    def refuse(provider, model):
        raise llm.LLMError("model not allowed")

    monkeypatch.setattr(llm, "resolve_allowed_model", refuse)
    refused = client.post("/api/reports/generate", headers=_auth_header(token),
                          json={"year": 2026, "month": 6, "model": "vendor/retired"})
    assert refused.status_code == 400
    assert spent == []


def test_refused_chat_requests_never_spend_the_ai_quota(client, user_with_token, monkeypatch):
    """An unknown or retired chat model is refused before the AI rate limits, like reports."""
    _user, token = user_with_token
    spent = []
    monkeypatch.setattr(agent_routes, "enforce_agent_request_limits", lambda request, user_id: spent.append(user_id))

    def refuse(provider, model):
        raise llm.LLMError("model not allowed")

    monkeypatch.setattr(llm, "resolve_allowed_model", refuse)
    refused = client.post("/api/agent/chat/stream", headers=_auth_header(token),
                          json={"user_message": "hi", "history": [], "provider": "openrouter", "model": "vendor/retired"})
    assert refused.status_code == 400, refused.text
    assert spent == []


def test_generate_report_uses_taipei_calendar_day(
    client, user_with_token, mock_llm, monkeypatch
):
    _user, token = user_with_token
    monkeypatch.setattr(report_routes, "user_today", lambda user: date(2026, 11, 1))

    response = client.post(
        "/api/reports/generate",
        headers=_auth_header(token),
        json={"year": 2026, "month": 11},
    )

    assert response.status_code == 200
    assert mock_llm.call_count == 1


def test_generate_report_rejects_invalid_month(client, user_with_token):
    _user, token = user_with_token

    res = client.post(
        "/api/reports/generate",
        headers={**_auth_header(token), "Fly-Client-IP": "198.51.100.4"},
        json={"year": 2026, "month": 13},
    )

    assert res.status_code == 422


def test_generate_report_llm_error_persists_nothing(client, db, user_with_token, monkeypatch):
    _user, token = user_with_token
    monkeypatch.setattr(llm, "resolve_allowed_model", MagicMock(return_value="free-model:free"))
    monkeypatch.setattr(
        llm, "call_llm_stream", MagicMock(side_effect=llm.LLMError("model unavailable"))
    )

    res = client.post(
        "/api/reports/generate",
        headers={**_auth_header(token), "Fly-Client-IP": "198.51.100.5"},
        json={"year": 2026, "month": 6},
    )

    assert res.status_code == 200
    events = _all_events(res.text)
    assert events[-1]["type"] == "error"
    assert "model unavailable" in events[-1]["text"]
    assert db.query(MonthlyReport).count() == 0


@pytest.mark.parametrize("finish_reason", ["length", None])
def test_a_cut_off_report_never_replaces_the_saved_one(client, db, user_with_token, mock_llm, monkeypatch, finish_reason):
    """SPEC-174: the text stays on the page with a warning; the finished report stays saved."""
    _user, token = user_with_token
    request = {"headers": _auth_header(token), "json": {"year": 2026, "month": 6}}
    assert _all_events(client.post("/api/reports/generate", **request).text)[-1]["type"] == "done"
    saved = db.query(MonthlyReport).one().content_md

    def cut_off(*_args, **_kwargs):
        yield "# 6月報告\n本月"
        return {"content": "# 6月報告\n本月", "finish_reason": finish_reason, "tool_calls": [], "model": "m"}

    monkeypatch.setattr(llm, "call_llm_stream", cut_off)
    events = _all_events(client.post("/api/reports/generate", **request).text)

    assert [event["type"] for event in events] == ["token", "error"]
    assert "內容不完整" in events[-1]["text"]
    db.expire_all()
    assert db.query(MonthlyReport).one().content_md == saved


def test_generate_report_requires_auth(client):
    assert client.post("/api/reports/generate", json={"year": 2026, "month": 6}).status_code == 401
    assert client.get("/api/reports").status_code == 401


# ── GET /api/reports ──────────────────────────────────────────

def test_get_saved_report(client, db, user_with_token):
    user, token = user_with_token
    db.add(MonthlyReport(
        user_id=user.id, year=2026, month=6,
        content_md="# 報告", model="m:free", stats_json={"report_month": {"year": 2026, "month": 6}},
    ))
    db.commit()

    res = client.get("/api/reports/2026/6", headers=_auth_header(token))

    assert res.status_code == 200
    body = res.json()
    assert body["content_md"] == "# 報告"
    assert body["model"] == "m:free"
    assert body["stats_json"]["report_month"] == {"year": 2026, "month": 6}


def test_get_missing_report_returns_404(client, user_with_token):
    _user, token = user_with_token
    res = client.get("/api/reports/2026/6", headers=_auth_header(token))
    assert res.status_code == 404


def test_reports_are_isolated_per_user(client, db, user_with_token):
    user, _token = user_with_token
    db.add(MonthlyReport(
        user_id=user.id, year=2026, month=6,
        content_md="# A 的報告", model="m:free", stats_json={},
    ))
    other = User(username="otheruser", hashed_password=get_password_hash("pass1234"))
    db.add(other)
    db.commit()
    db.refresh(other)
    other_token = token_for(other)

    empty_list = client.get("/api/reports", headers=_auth_header(other_token))
    stolen = client.get("/api/reports/2026/6", headers=_auth_header(other_token))

    assert empty_list.status_code == 200
    assert empty_list.json() == []
    assert stolen.status_code == 404


def test_reports_list_orders_newest_first(client, db, user_with_token):
    user, token = user_with_token
    db.add_all([
        MonthlyReport(user_id=user.id, year=2026, month=5, content_md="5月", model="m:free", stats_json={}),
        MonthlyReport(user_id=user.id, year=2026, month=6, content_md="6月", model="m:free", stats_json={}),
    ])
    db.commit()

    res = client.get("/api/reports", headers=_auth_header(token))

    assert res.status_code == 200
    assert [(r["year"], r["month"]) for r in res.json()] == [(2026, 6), (2026, 5)]
    assert "content_md" not in res.json()[0]
