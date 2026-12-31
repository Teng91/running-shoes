"""Additional API coverage for exports, spending, agent routes, and failures."""

import asyncio
import builtins
import csv
import io
import json
import re
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import MagicMock

import openpyxl
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend import llm, models, rate_limits, schemas
from backend.backup_contract import AccountBackup
from backend.credentials import get_password_hash
from backend.dependencies import get_db
from backend.main import app
from backend.models import MonthlyMileage, Shoe
from backend.routers.exports import export_shoes
from backend.routers.monthly import (
    create_monthly_mileage,
    delete_monthly_mileage,
    update_monthly_mileage,
)
from backend.routers.runs import create_run, delete_run, update_run
from backend.routers.shoes import create_shoe, delete_shoe, update_shoe
from unit_tests.token_helpers import create_access_token, token_for


@pytest.fixture
def client(db):
    def override_get_db():
        yield db

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def _limits(monkeypatch, **values):
    """Rate limits are injected settings, read per request (SPEC-047)."""
    monkeypatch.setattr(app.state, "settings", replace(app.state.settings, **values))


def _bucket(db, scope, key):
    db.expire_all()
    return db.query(models.RateLimitBucket).filter_by(scope=scope, bucket_key=key).one_or_none()


def _add_export_shoes(db, user_id):
    active = Shoe(
        user_id=user_id,
        brand="Mizuno",
        model="Wave Rider",
        date="2026-02-03",
        size="US 11",
        price=2000,
        orig_price=4000,
        mileage=500,
        expected_mileage=800,
        monthly_km=60,
        categories=["Daily", "Tempo"],
    )
    retired = Shoe(
        user_id=user_id,
        brand="ASICS",
        model="Old Shoe",
        date="2025-01-02",
        price=1500,
        orig_price=0,
        mileage=0,
        expected_mileage=0,
        monthly_km=0,
        is_retired=True,
        categories=[],
    )
    db.add_all([active, retired])
    db.commit()
    return active, retired


def test_export_csv_all_contains_calculated_fields(client, db, user_with_token):
    user, token = user_with_token
    _add_export_shoes(db, user.id)

    response = client.get("/api/export?format=csv&mode=all", headers=_auth(token))

    assert response.status_code == 200
    assert response.content.startswith(b"\xef\xbb\xbf")
    assert re.search(
        r'attachment; filename="running_shoes_all_\d{8}_\d{6}\.csv"',
        response.headers["content-disposition"],
    )
    rows = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))
    assert [row["鞋款"] for row in rows] == ["Wave Rider", "Old Shoe"]
    assert rows[0]["折數(%)"] == "50.0"
    assert rows[0]["每km成本"] == "4.0"
    assert rows[0]["預期每km成本"] == "2.5"
    assert rows[0]["生命進度(%)"] == "62.5"
    assert "月跑量(km)" not in rows[0]
    assert rows[0]["類別"] == "Daily, Tempo"
    assert rows[0]["狀態"] == "使用中"
    assert rows[1]["折數(%)"] == "0"
    assert rows[1]["每km成本"] == "0"
    assert rows[1]["預期每km成本"] == "0"
    assert rows[1]["狀態"] == "已退役"


def test_exports_preserve_decimal_prices(client, db, user_with_token):
    user, token = user_with_token
    db.add(Shoe(
        user_id=user.id,
        brand="Decimal",
        model="Price",
        date="2026-02-03",
        price=123.46,
        orig_price=200.99,
    ))
    db.commit()

    csv_response = client.get("/api/export?format=csv", headers=_auth(token))
    csv_row = next(csv.DictReader(io.StringIO(csv_response.content.decode("utf-8-sig"))))
    assert csv_row["買價"] == "123.46"
    assert csv_row["原價"] == "200.99"

    xlsx_response = client.get("/api/export?format=xlsx", headers=_auth(token))
    sheet = openpyxl.load_workbook(io.BytesIO(xlsx_response.content))["跑鞋資料"]
    headers = [cell.value for cell in sheet[1]]
    assert sheet.cell(2, headers.index("買價") + 1).value == 123.46
    assert sheet.cell(2, headers.index("原價") + 1).value == 200.99


def test_exports_drop_characters_a_spreadsheet_cannot_hold(client, db, user_with_token):
    """SPEC-172: a vertical tab pasted from Word used to fail the whole XLSX export with a 500."""
    user, token = user_with_token
    db.add(Shoe(user_id=user.id, brand="No\x0bva", model="\x01=1+1", size="日常\uffff鞋", date="2026-02-03"))
    db.commit()

    xlsx_response = client.get("/api/export?format=xlsx", headers=_auth(token))
    assert xlsx_response.status_code == 200
    sheet = openpyxl.load_workbook(io.BytesIO(xlsx_response.content))["跑鞋資料"]
    xlsx_row = {header.value: cell.value for header, cell in zip(sheet[1], sheet[2], strict=True)}
    csv_response = client.get("/api/export?format=csv", headers=_auth(token))
    csv_row = next(csv.DictReader(io.StringIO(csv_response.content.decode("utf-8-sig"))))
    for row in (xlsx_row, csv_row):
        assert (row["品牌"], row["尺寸"]) == ("Nova", "日常鞋")
        assert row["鞋款"] == "'=1+1", "a hidden control character must not let a formula through"


def test_export_csv_retired_omits_status_column(client, db, user_with_token):
    user, token = user_with_token
    _add_export_shoes(db, user.id)

    response = client.get("/api/export?format=csv&mode=retired", headers=_auth(token))

    rows = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))
    assert response.status_code == 200
    assert len(rows) == 1
    assert rows[0]["鞋款"] == "Old Shoe"
    assert "狀態" not in rows[0]


def test_export_xlsx_active_has_styled_sheet(client, db, user_with_token):
    user, token = user_with_token
    _add_export_shoes(db, user.id)

    response = client.get("/api/export?format=xlsx&mode=active", headers=_auth(token))

    assert response.status_code == 200
    assert response.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    workbook = openpyxl.load_workbook(io.BytesIO(response.content))
    sheet = workbook["跑鞋資料"]
    headers = [cell.value for cell in sheet[1]]
    assert "狀態" in headers
    assert "月跑量(km)" not in headers
    assert sheet.cell(2, headers.index("鞋款") + 1).value == "Wave Rider"
    assert sheet["A1"].font.bold is True
    assert sheet.column_dimensions["A"].width == 18


def test_exports_escape_spreadsheet_formulas(client, db, user_with_token):
    user, token = user_with_token
    db.add(Shoe(
        user_id=user.id,
        brand="=HYPERLINK(\"https://evil.example\")",
        model="+cmd|' /C calc'!A0",
        date="2026-01-01",
        size=" @SUM(1+1)",
        categories=["Daily"],
    ))
    db.commit()

    csv_response = client.get("/api/export?format=csv", headers=_auth(token))
    csv_row = next(csv.DictReader(io.StringIO(csv_response.content.decode("utf-8-sig"))))
    assert csv_row["品牌"].startswith("'=")
    assert csv_row["鞋款"].startswith("'+")
    assert csv_row["尺寸"].startswith("' @")

    xlsx_response = client.get("/api/export?format=xlsx", headers=_auth(token))
    sheet = openpyxl.load_workbook(io.BytesIO(xlsx_response.content))["跑鞋資料"]
    headers = [cell.value for cell in sheet[1]]
    assert sheet.cell(2, headers.index("品牌") + 1).data_type == "s"
    assert sheet.cell(2, headers.index("品牌") + 1).value.startswith("'=")


@pytest.mark.parametrize(
    "url",
    [
        "/api/export?format=csv&mode=active",
        "/api/export?format=xlsx&mode=retired",
    ],
)
def test_export_returns_404_when_selection_is_empty(client, user_with_token, url):
    _, token = user_with_token
    response = client.get(url, headers=_auth(token))
    assert response.status_code == 404
    assert response.json()["detail"] == "沒有可匯出的跑鞋資料"


@pytest.mark.parametrize(
    "url",
    [
        "/api/export?format=pdf&mode=active",
        "/api/export?format=csv&mode=unknown",
    ],
)
def test_export_rejects_invalid_query_values(client, user_with_token, url):
    _, token = user_with_token
    assert client.get(url, headers=_auth(token)).status_code == 422


def test_monthly_spending_groups_sorts_and_skips_bad_dates(client, db, user_with_token):
    user, token = user_with_token
    db.add_all(
        [
            Shoe(user_id=user.id, brand="A", model="One", date="2026-02-01", price=100, orig_price=200),
            Shoe(user_id=user.id, brand="B", model="Two", date="2026-02-15", price=300, orig_price=0),
            Shoe(user_id=user.id, brand="C", model="Three", date="2025-12-01", price=50, orig_price=80),
            Shoe(user_id=user.id, brand="D", model="Bad", date="bad-date", price=999, orig_price=999),
            Shoe(user_id=user.id, brand="E", model="Empty", date="", price=999, orig_price=999),
        ]
    )
    db.commit()

    response = client.get("/api/spending/monthly", headers=_auth(token))

    assert response.status_code == 200
    assert response.json() == [
        {"year": 2025, "month": 12, "total_paid": 50.0, "total_orig": 80.0},
        {"year": 2026, "month": 2, "total_paid": 400.0, "total_orig": 200.0},
    ]


def test_agent_provider_routes_delegate_to_llm(client, user_with_token, monkeypatch):
    _, token = user_with_token
    list_providers = MagicMock(return_value=[{"id": "openrouter"}])
    monkeypatch.setattr("backend.routers.agent.llm.list_providers", list_providers)

    public_response = client.get("/api/agent/providers")
    authenticated_response = client.get("/api/agent/providers", headers=_auth(token))
    refresh_response = client.post("/api/agent/models/refresh", headers=_auth(token))

    assert public_response.status_code == 401
    assert authenticated_response.json() == [{"id": "openrouter"}]
    assert refresh_response.json() == [{"id": "openrouter"}]
    assert list_providers.call_args_list[0].kwargs == {}
    assert list_providers.call_args_list[1].kwargs == {"force": True}


def test_model_refresh_has_per_user_cooldown(
    client, db, user_with_token, monkeypatch
):
    _user, token = user_with_token
    monkeypatch.setattr("backend.routers.agent.llm.list_providers", MagicMock(return_value=[]))
    first = client.post("/api/agent/models/refresh", headers=_auth(token))
    second = client.post("/api/agent/models/refresh", headers=_auth(token))
    assert first.status_code == 200
    assert second.status_code == 429
    bucket = db.query(models.RateLimitBucket).filter_by(
        scope="model-refresh-global", bucket_key="global"
    ).one()
    assert bucket.event_count == 1


def test_model_refresh_has_global_limit_across_users(
    client, db, user_with_token, monkeypatch
):
    _first_user, first_token = user_with_token
    second_user = models.User(
        username="second-refresh-user",
        hashed_password=get_password_hash("pass1234"),
    )
    db.add(second_user)
    db.commit()
    second_token = token_for(second_user)
    _limits(monkeypatch, model_refresh_global_per_minute=1)
    monkeypatch.setattr("backend.routers.agent.llm.list_providers", MagicMock(return_value=[]))

    first = client.post("/api/agent/models/refresh", headers=_auth(first_token))
    second = client.post("/api/agent/models/refresh", headers=_auth(second_token))

    assert first.status_code == 200
    assert second.status_code == 429
    assert "模型列表更新" in second.json()["detail"]
    assert _bucket(db, "model-refresh-user", str(second_user.id)) is None


def test_registration_capacity_is_enforced(client, db, monkeypatch):
    monkeypatch.setattr(app.state, "settings", replace(app.state.settings, max_registered_users=1))
    db.add(models.User(
        username="existing",
        hashed_password=get_password_hash("pass1234"),
    ))
    db.commit()
    response = client.post(
        "/api/auth/register",
        headers={"Fly-Client-IP": "198.51.100.8"},
        json={"username": "new-user", "password": "pass1234"},
    )
    assert response.status_code == 403
    # SPEC-092: other 403s say "forbidden"; a full registration keeps "capacity".
    assert response.json()["error"] == {"code": "capacity", "message": "Registration capacity has been reached"}


def test_auth_endpoint_rate_limit_uses_client_ip(client, monkeypatch):
    _limits(monkeypatch, auth_rate_limit_per_minute=1)
    headers = {"Fly-Client-IP": "198.51.100.9"}
    first = client.post(
        "/api/auth/login", headers=headers,
        json={"username": "nobody", "password": "pass1234"},
    )
    second = client.post(
        "/api/auth/login", headers=headers,
        json={"username": "nobody", "password": "pass1234"},
    )
    assert first.status_code == 401
    assert second.status_code == 429


def test_auth_global_limit_rejects_before_creating_new_ip_bucket(
    client, db, monkeypatch
):
    _limits(monkeypatch, auth_rate_limit_per_minute=100)
    _limits(monkeypatch, auth_global_rate_limit_per_minute=1)
    _limits(monkeypatch, fly_app_name="running-shoes")

    payload = {"username": "nobody", "password": "pass1234"}
    first = client.post(
        "/api/auth/login",
        headers={"Fly-Client-IP": "198.51.100.21"},
        json=payload,
    )
    second = client.post(
        "/api/auth/login",
        headers={"Fly-Client-IP": "198.51.100.22"},
        json=payload,
    )

    assert first.status_code == 401
    assert second.status_code == 429
    assert _bucket(db, "auth-ip", "198.51.100.21") is not None
    assert _bucket(db, "auth-ip", "198.51.100.22") is None


def test_throttled_client_does_not_consume_global_auth_budget(client, db, monkeypatch):
    # Regression: an address over its own limit used to spend the global budget
    # on every rejected request, letting one client lock everyone out of login.
    _limits(monkeypatch, auth_rate_limit_per_minute=1)
    _limits(monkeypatch, auth_global_rate_limit_per_minute=3)
    _limits(monkeypatch, fly_app_name="running-shoes")
    payload = {"username": "nobody", "password": "pass1234"}
    attacker = {"Fly-Client-IP": "198.51.100.31"}
    responses = [client.post("/api/auth/login", headers=attacker, json=payload) for _ in range(5)]
    assert [r.status_code for r in responses] == [401, 429, 429, 429, 429]
    global_bucket = db.query(models.RateLimitBucket).filter_by(
        scope="auth-global", bucket_key="global"
    ).one()
    assert global_bucket.event_count == 1
    other = client.post("/api/auth/login", headers={"Fly-Client-IP": "198.51.100.32"}, json=payload)
    assert other.status_code == 401


def test_throttled_account_does_not_consume_global_agent_budget(db, monkeypatch):
    _limits(monkeypatch, agent_rate_limit_per_minute=1)
    request = SimpleNamespace(
        headers={}, client=SimpleNamespace(host="198.51.100.41"),
        app=SimpleNamespace(state=SimpleNamespace(
            settings=replace(app.state.settings, agent_rate_limit_per_minute=1), rate_limit_engine=db.get_bind(),
        )),
    )
    rate_limits.enforce_agent_request_limits(request, 4242)
    for _ in range(3):
        with pytest.raises(HTTPException) as exc_info:
            rate_limits.enforce_agent_request_limits(request, 4242)
        assert exc_info.value.status_code == 429
    global_bucket = db.query(models.RateLimitBucket).filter_by(
        scope="agent-global", bucket_key="global"
    ).one()
    assert global_bucket.event_count == 1


def test_repeated_password_failures_lock_only_that_account(client, db, monkeypatch):
    monkeypatch.setattr(rate_limits, "LOGIN_FAILURE_LIMIT", 2)
    db.add(models.User(username="victim", hashed_password=get_password_hash("correct-horse")))
    db.add(models.User(username="bystander", hashed_password=get_password_hash("correct-horse")))
    db.commit()
    wrong = {"username": "victim", "password": "wrong-pass"}
    assert client.post("/api/auth/login", json=wrong).status_code == 401
    assert client.post("/api/auth/login", json=wrong).status_code == 401
    locked = client.post("/api/auth/login", json={"username": "victim", "password": "correct-horse"})
    assert locked.status_code == 429
    assert int(locked.headers["Retry-After"]) > 60
    change = client.post("/api/auth/change-password", json={
        "username": "victim", "old_password": "correct-horse", "new_password": "new-password",
    })
    assert change.status_code == 429
    other = client.post("/api/auth/login", json={"username": "bystander", "password": "correct-horse"})
    assert other.status_code == 200


def test_wrong_delete_account_passwords_share_the_login_lockout(client, db, monkeypatch):
    """TENG-24: a stolen token must not become an unlimited password-guessing channel."""
    monkeypatch.setattr(rate_limits, "LOGIN_FAILURE_LIMIT", 2)
    db.add(models.User(username="victim", hashed_password=get_password_hash("correct-horse")))
    db.commit()
    token = client.post("/api/auth/login", json={"username": "victim", "password": "correct-horse"})
    headers = {"Authorization": f"Bearer {token.json()['access_token']}"}
    wrong = [client.post("/api/auth/delete-account", headers=headers, json={"password": "wrong-pass"})
             for _ in range(3)]
    assert [r.status_code for r in wrong] == [400, 400, 429]
    assert wrong[0].json()["detail"] == "Incorrect password"
    assert client.post("/api/auth/delete-account", headers=headers,
                       json={"password": "correct-horse"}).status_code == 429
    assert client.post("/api/auth/login", json={"username": "VICTIM", "password": "correct-horse"}).status_code == 429
    db.expire_all()
    assert db.query(models.User).filter_by(username="victim").one()
    assert client.get("/api/auth/me", headers=headers).status_code == 200, "a wrong password does not sign out"


def test_refused_admin_deletions_never_count_as_password_failures(client, db, monkeypatch):
    """TENG-24: ADMIN_CANNOT_DELETE is refused before the password and is not a failed guess."""
    monkeypatch.setattr(rate_limits, "LOGIN_FAILURE_LIMIT", 2)
    _limits(monkeypatch, admin_usernames=frozenset({"boss"}))
    db.add(models.User(username="boss", hashed_password=get_password_hash("correct-horse")))
    db.commit()
    token = client.post("/api/auth/login", json={"username": "boss", "password": "correct-horse"})
    headers = {"Authorization": f"Bearer {token.json()['access_token']}"}
    refused = [client.post("/api/auth/delete-account", headers=headers, json={"password": "wrong-pass"})
               for _ in range(3)]
    assert {r.status_code for r in refused} == {400}
    assert {r.json()["detail"] for r in refused} == {"Admin accounts cannot be deleted"}
    assert _bucket(db, "auth-failure-account", "boss") is None
    assert client.post("/api/auth/login", json={"username": "boss", "password": "correct-horse"}).status_code == 200


def test_failed_logins_lock_one_address_before_the_whole_account(client, db, monkeypatch):
    """SPEC-047: one address cannot lock the owner out; only many addresses lock the account."""
    monkeypatch.setattr(rate_limits, "LOGIN_FAILURE_LIMIT", 2)
    monkeypatch.setattr(rate_limits, "ACCOUNT_FAILURE_LIMIT", 3)
    _limits(monkeypatch, fly_app_name="running-shoes")
    db.add(models.User(username="owner", hashed_password=get_password_hash("correct-horse")))
    db.commit()
    wrong = {"username": "owner", "password": "wrong-pass"}
    right = {"username": "owner", "password": "correct-horse"}
    attacker, owner, second = ({"Fly-Client-IP": ip} for ip in ("198.51.100.61", "198.51.100.62", "198.51.100.63"))
    assert [client.post("/api/auth/login", headers=attacker, json=wrong).status_code for _ in range(3)] == [401, 401, 429]
    assert client.post("/api/auth/login", headers=owner, json=right).status_code == 200
    assert client.post("/api/auth/login", headers=second, json=wrong).status_code == 401
    locked = client.post("/api/auth/login", headers=owner, json=right)
    assert locked.status_code == 429
    assert int(locked.headers["Retry-After"]) > 60


def test_changing_address_inside_one_ipv6_prefix_cannot_lock_the_account(client, db, monkeypatch):
    """TENG-82: a /64 is one client, so it is locked out long before the account is."""
    _limits(monkeypatch, fly_app_name="running-shoes", auth_rate_limit_per_minute=1000,
            auth_global_rate_limit_per_minute=1000)
    db.add(models.User(username="owner", hashed_password=get_password_hash("correct-horse")))
    db.commit()

    def login(address, password):
        return client.post("/api/auth/login", headers={"Fly-Client-IP": address},
                           json={"username": "owner", "password": password}).status_code

    limit = rate_limits.LOGIN_FAILURE_LIMIT
    attempts = [login(f"2001:db8:0:1::{index:x}", "wrong-pass") for index in range(1, limit + 3)]
    assert attempts == [401] * limit + [429, 429]
    assert _bucket(db, "auth-failure-account", "owner").event_count == limit, "refused attempts do not add up"
    assert login("2001:db8:0:2::1", "correct-horse") == 200, "another /64 is another client"
    assert login("198.51.100.64", "correct-horse") == 200


def test_ipv6_prefix_shares_the_per_address_budgets(client, db, monkeypatch):
    """TENG-82: the in-memory API budget and the SQLite sign-in budget both count a /64 once."""
    _limits(monkeypatch, fly_app_name="running-shoes", auth_rate_limit_per_minute=2, api_rate_limit_per_minute=3)

    def login(address):
        return client.post("/api/auth/login", headers={"Fly-Client-IP": address},
                           json={"username": "nobody", "password": "pass1234"})

    assert [login(f"2001:db8:0:3::{index}").status_code for index in (1, 2)] == [401, 401]
    assert login("2001:db8:0:3::3").json()["detail"] == "驗證請求過於頻繁，請稍後再試。"
    assert login("2001:db8:0:3::4").json()["detail"] == "請求過於頻繁，請稍後再試。"
    assert _bucket(db, "auth-ip", "2001:db8:0:3::/64").event_count == 2
    assert login("2001:db8:0:4::1").status_code == 401, "another /64 keeps its own budget"

    assert [login(address).status_code for address in ("198.51.100.65", "::ffff:198.51.100.65")] == [401, 401]
    assert login("::ffff:198.51.100.65").status_code == 429, "a mapped address is the same IPv4 client"
    assert login("::ffff:198.51.100.66").status_code == 401, "IPv4 clients never share one prefix"


def test_unknown_username_still_runs_a_password_hash_check(client, monkeypatch):
    from backend.services import accounts
    calls = []
    original = accounts.verify_password
    monkeypatch.setattr(accounts, "verify_password", lambda *args: calls.append(args) or original(*args))
    response = client.post("/api/auth/login", json={"username": "ghost", "password": "pass1234"})
    assert response.status_code == 401
    assert len(calls) == 1


def test_shoe_record_quota_is_enforced(client, db, user_with_token, monkeypatch):
    user, token = user_with_token
    monkeypatch.setattr(app.state, "settings", replace(app.state.settings, max_shoes_per_user=1))
    db.add(Shoe(user_id=user.id, brand="A", model="One", date="2026-01-01"))
    db.commit()
    response = client.post("/api/shoes", headers=_auth(token), json={
        "brand": "B", "model": "Two", "date": "2026-01-02",
    })
    assert response.status_code == 409


def test_agent_ip_and_global_limits_run_before_llm(client, user_with_token, monkeypatch):
    _user, token = user_with_token
    _limits(monkeypatch, agent_ip_rate_limit_per_minute=1)
    _limits(monkeypatch, agent_rate_limit_per_minute=10)
    _limits(monkeypatch, agent_global_rate_limit_per_minute=10)
    monkeypatch.setattr("backend.routers.agent.llm.resolve_allowed_model", MagicMock(return_value="free"))
    run_agent = MagicMock(return_value=iter(['data: {"type":"done"}\n\n']))
    monkeypatch.setattr("backend.routers.agent.agent_service.run_agent_stream", run_agent)
    headers = {**_auth(token), "Fly-Client-IP": "198.51.100.10"}
    first = client.post(
        "/api/agent/chat/stream", headers=headers, json={"user_message": "hi"}
    )
    second = client.post(
        "/api/agent/chat/stream", headers=headers, json={"user_message": "hi"}
    )
    assert first.status_code == 200
    assert second.status_code == 429
    assert run_agent.call_count == 1


def test_agent_global_limit_rejects_before_creating_ip_or_account_buckets(
    client, db, user_with_token, monkeypatch
):
    user, token = user_with_token
    _limits(monkeypatch, agent_global_rate_limit_per_minute=1)
    _limits(monkeypatch, agent_ip_rate_limit_per_minute=100)
    _limits(monkeypatch, agent_rate_limit_per_minute=100)
    _limits(monkeypatch, fly_app_name="running-shoes")
    monkeypatch.setattr("backend.routers.agent.llm.resolve_allowed_model", MagicMock(return_value="free"))
    monkeypatch.setattr(
        "backend.routers.agent.agent_service.run_agent_stream",
        MagicMock(return_value=iter(['data: {"type":"done"}\n\n'])),
    )

    first = client.post(
        "/api/agent/chat/stream",
        headers={**_auth(token), "Fly-Client-IP": "198.51.100.31"},
        json={"user_message": "hi"},
    )
    second = client.post(
        "/api/agent/chat/stream",
        headers={**_auth(token), "Fly-Client-IP": "198.51.100.32"},
        json={"user_message": "hi"},
    )

    assert first.status_code == 200
    assert second.status_code == 429
    assert _bucket(db, "agent-ip", "198.51.100.31") is not None
    assert _bucket(db, "agent-ip", "198.51.100.32") is None
    assert _bucket(db, "agent-user", str(user.id)).event_count == 1


def test_agent_stream_route_forwards_payload_and_user(client, user_with_token, monkeypatch):
    user, token = user_with_token
    run_agent = MagicMock(return_value=iter(['data: {"type":"done"}\n\n']))
    monkeypatch.setattr("backend.routers.agent.agent_service.run_agent_stream", run_agent)
    resolve_model = MagicMock(return_value="vendor/allowed:free")
    monkeypatch.setattr("backend.routers.agent.llm.resolve_allowed_model", resolve_model)

    response = client.post(
        "/api/agent/chat/stream",
        headers=_auth(token),
        json={
            "user_message": "推薦跑鞋",
            "history": [{"role": "user", "content": "之前"}],
            "provider": "openrouter",
            "model": "vendor/allowed:free",
        },
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert '"type":"done"' in response.text
    assert run_agent.call_args.kwargs["user_id"] == user.id
    assert run_agent.call_args.kwargs["model"] == "vendor/allowed:free"
    resolve_model.assert_called_once()


def test_agent_stream_rejects_unapproved_model_before_llm_call(
    client, user_with_token, monkeypatch
):
    _, token = user_with_token
    run_agent = MagicMock()
    monkeypatch.setattr("backend.routers.agent.agent_service.run_agent_stream", run_agent)
    monkeypatch.setattr(
        "backend.routers.agent.llm.resolve_allowed_model",
        MagicMock(side_effect=llm.LLMError("不允許使用此模型")),
    )
    response = client.post(
        "/api/agent/chat/stream",
        headers=_auth(token),
        json={"user_message": "分析跑鞋", "model": "openai/gpt-paid"},
    )

    assert response.status_code == 400
    assert "不允許" in response.json()["detail"]
    run_agent.assert_not_called()


def test_agent_stream_rejects_malformed_or_oversized_payload(client, user_with_token):
    _, token = user_with_token
    malformed = client.post(
        "/api/agent/chat/stream",
        headers=_auth(token),
        json={"user_message": "分析跑鞋", "history": {"bad": "shape"}},
    )
    oversized = client.post(
        "/api/agent/chat/stream",
        headers=_auth(token),
        json={"user_message": "x" * 12_001},
    )

    assert malformed.status_code == 422
    assert oversized.status_code == 422


def test_rate_limit_windows_reset_after_their_fixed_window(db):
    window = rate_limits.Window("agent-user", "987654", 2, "AI 請求過於頻繁，請稍後再試。")
    engine = db.get_bind()
    rate_limits.consume(engine, [window], now=100)
    rate_limits.consume(engine, [window], now=101)
    with pytest.raises(HTTPException) as exc_info:
        rate_limits.consume(engine, [window], now=102)
    assert exc_info.value.status_code == 429
    assert exc_info.value.headers == {"Retry-After": "58"}

    rate_limits.consume(engine, [window], now=161)


def test_rate_limit_checks_never_commit_the_request_session(db, user_with_token):
    """SPEC-047: throttling uses its own transaction; pending request work is untouched."""
    user, _ = user_with_token
    request = SimpleNamespace(
        headers={}, client=SimpleNamespace(host="198.51.100.51"),
        app=SimpleNamespace(state=SimpleNamespace(settings=app.state.settings, rate_limit_engine=db.get_bind())),
    )
    db.add(Shoe(user_id=user.id, brand="Pending", model="Uncommitted", date="2026-01-01"))
    rate_limits.enforce_auth_rate_limit(request)
    db.rollback()
    assert db.query(Shoe).filter_by(brand="Pending").count() == 0
    assert _bucket(db, "auth-global", "global").event_count == 1


def test_update_shoe_not_found(client, user_with_token):
    _, token = user_with_token
    response = client.put("/api/shoes/999999", headers=_auth(token), json={"mileage": 5})
    assert response.status_code == 404
    assert response.json()["detail"] == "找不到這雙跑鞋，可能已經刪除"


def test_monthly_mileage_rejects_negative_create_and_invalid_updates(client, db, user_with_token):
    user, token = user_with_token
    negative = client.post(
        "/api/monthly-mileage",
        headers=_auth(token),
        json={"year": 2026, "month": 1, "km": -1},
    )
    assert negative.status_code == 422

    entry = MonthlyMileage(user_id=user.id, year=2026, month=1, km=10)
    db.add(entry)
    db.commit()
    db.refresh(entry)

    bad_month = client.put(
        f"/api/monthly-mileage/{entry.id}", headers=_auth(token), json={"month": 0}
    )
    bad_km = client.put(
        f"/api/monthly-mileage/{entry.id}", headers=_auth(token), json={"km": -0.1}
    )
    null_km = client.put(
        f"/api/monthly-mileage/{entry.id}", headers=_auth(token), json={"km": None}
    )
    assert bad_month.status_code == 422
    assert bad_km.status_code == 422
    assert null_km.status_code == 422

    unchanged = client.put(
        f"/api/monthly-mileage/{entry.id}", headers=_auth(token), json={}
    )
    assert unchanged.status_code == 200

    non_conflicting_month = client.put(
        f"/api/monthly-mileage/{entry.id}", headers=_auth(token), json={"month": 2}
    )
    assert non_conflicting_month.status_code == 200
    assert non_conflicting_month.json()["month"] == 2


def _failing_db(existing=None):
    db = MagicMock()
    db.info = {}
    db.query.return_value.filter.return_value.first.return_value = existing
    db.commit.side_effect = RuntimeError("commit failed")
    return db


def test_create_routes_roll_back_failed_commits():
    user = SimpleNamespace(id=7)
    shoe_db = _failing_db()
    shoe_db.query.return_value.filter.return_value.count.return_value = 0
    with pytest.raises(RuntimeError, match="commit failed"):
        create_shoe(
            schemas.ShoeCreate(brand="A", model="B", date="2026-01-01"),
            current_user=user,
            db=shoe_db,
            config=app.state.settings,
        )
    shoe_db.rollback.assert_called_once_with()

    mileage_db = _failing_db(existing=None)
    with pytest.raises(RuntimeError, match="commit failed"):
        create_monthly_mileage(
            schemas.MonthlyMileageCreate(year=2026, month=1, km=1),
            current_user=user,
            db=mileage_db,
        )
    mileage_db.rollback.assert_called_once_with()

    run_db = _failing_db(existing=SimpleNamespace(id=3))
    run_db.query.return_value.filter.return_value.first.side_effect = [
        SimpleNamespace(id=3),
        None,
    ]
    run_db.query.return_value.filter.return_value.count.return_value = 0
    with pytest.raises(RuntimeError, match="commit failed"):
        create_run(
            schemas.RunCreate(date="2026-08-01", km=5, shoe_id=3),
            current_user=user,
            db=run_db,
            config=app.state.settings,
        )
    run_db.rollback.assert_called_once_with()


def test_update_routes_roll_back_failed_commits():
    user = SimpleNamespace(id=7)
    shoe = SimpleNamespace(id=1, mileage=1)
    shoe_db = _failing_db(existing=shoe)
    with pytest.raises(RuntimeError, match="commit failed"):
        update_shoe(
            1,
            schemas.ShoeUpdate(mileage=2),
            current_user=user,
            db=shoe_db,
        )
    shoe_db.rollback.assert_called_once_with()

    entry = SimpleNamespace(id=1, year=2026, month=1, km=1, version=1)
    mileage_db = _failing_db(existing=entry)
    with pytest.raises(RuntimeError, match="commit failed"):
        update_monthly_mileage(
            1,
            schemas.MonthlyMileageUpdate(km=2),
            current_user=user,
            db=mileage_db,
        )
    mileage_db.rollback.assert_called_once_with()

    run = SimpleNamespace(id=1, date="2026-08-01", km=1, shoe_id=3, version=1)
    run_db = _failing_db(existing=run)
    run_db.query.return_value.filter.return_value.first.side_effect = [
        run,
        SimpleNamespace(id=4, km=10),
        SimpleNamespace(id=4, km=9),
    ]
    with pytest.raises(RuntimeError, match="commit failed"):
        update_run(
            1,
            schemas.RunUpdate(km=2),
            current_user=user,
            db=run_db,
        )
    run_db.rollback.assert_called_once_with()


def test_delete_routes_roll_back_failed_commits():
    user = SimpleNamespace(id=7)
    shoe_db = _failing_db(existing=SimpleNamespace(id=1))
    shoe_db.query.return_value.filter.return_value.first.side_effect = [
        SimpleNamespace(id=1),
        None,
    ]
    with pytest.raises(RuntimeError, match="commit failed"):
        delete_shoe(1, current_user=user, db=shoe_db)
    shoe_db.rollback.assert_called_once_with()

    mileage_db = _failing_db(existing=SimpleNamespace(id=1, year=2026, month=8))
    mileage_db.query.return_value.filter.return_value.scalar.return_value = 0
    with pytest.raises(RuntimeError, match="commit failed"):
        delete_monthly_mileage(1, current_user=user, db=mileage_db)
    mileage_db.rollback.assert_called_once_with()

    run_db = _failing_db(existing=SimpleNamespace(id=1))
    run_db.query.return_value.filter.return_value.first.side_effect = [
        SimpleNamespace(id=1, shoe_id=3, date="2026-08-01", km=5),
        SimpleNamespace(id=4, km=5),
    ]
    with pytest.raises(RuntimeError, match="commit failed"):
        delete_run(1, current_user=user, db=run_db)
    run_db.rollback.assert_called_once_with()


def test_signed_tokens_without_valid_user_are_rejected(client):
    no_subject = create_access_token({})
    missing_user = create_access_token({"sub": "does-not-exist"})
    assert client.get("/api/auth/me", headers=_auth(no_subject)).status_code == 401
    assert client.get("/api/auth/me", headers=_auth(missing_user)).status_code == 401


def test_static_asset_and_non404_http_errors(client):
    asset = client.get("/favicon.svg")
    assert asset.status_code == 200
    assert "svg" in asset.headers["content-type"]

    manifest = client.get("/manifest.webmanifest")
    assert manifest.status_code == 200
    assert manifest.json()["display"] == "standalone"

    service_worker = client.get("/service-worker.js")
    assert service_worker.status_code == 200
    assert "running-shoes-shell-v202" in service_worker.text

    agent_script = client.get("/app-agent.js")
    assert agent_script.status_code == 200
    assert "sendAgentMessage" in agent_script.text

    report_script = client.get("/app-reports.js")
    assert report_script.status_code == 200
    assert "generateReport" in report_script.text

    runs_script = client.get("/app-runs.js")
    assert runs_script.status_code == 200
    assert "async function fetchRunPage(" in runs_script.text

    shoes_script = client.get("/app-shoes.js")
    assert shoes_script.status_code == 200
    assert "class ShoeModal" in shoes_script.text

    core_script = client.get("/app-core.js")
    assert core_script.status_code == 200
    assert "async function loadData" in core_script.text

    app_script = client.get("/app.js")
    assert app_script.status_code == 200
    assert "async function init" in app_script.text

    stylesheet = client.get("/styles.css")
    assert stylesheet.status_code == 200
    assert "--bg" in stylesheet.text

    method_error = client.post("/api/agent/providers")
    assert method_error.status_code == 405
    assert method_error.json()["detail"] == "Method Not Allowed"


def test_index_html_is_always_served_with_revalidation(client):
    """TENG-47: "/index.html" must not bypass the SPA shell's no-cache header."""
    for path in ("/", "/index.html", "/some/spa/route"):
        response = client.get(path)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-cache, must-revalidate", path
    assert "cache-control" not in client.get("/app.js").headers


def test_http_exception_429_reports_rate_limited_code(client, monkeypatch):
    """TENG-47: every 429 shares ApiRateLimitMiddleware's machine-readable code."""
    from backend.app_factory import http_exception_handler

    request = SimpleNamespace(url=SimpleNamespace(path="/api/auth/login"))
    response = asyncio.run(http_exception_handler(
        request, StarletteHTTPException(status_code=429, detail="busy", headers={"Retry-After": "30"})
    ))
    body = json.loads(response.body)
    assert response.status_code == 429
    assert body["error"] == {"code": "rate_limited", "message": "busy"}
    assert response.headers["Retry-After"] == "30"

    _limits(monkeypatch, auth_rate_limit_per_minute=1)
    payload = {"username": "nobody", "password": "wrong-password"}
    statuses = [client.post("/api/auth/login", json=payload) for _ in range(2)]
    assert statuses[-1].status_code == 429
    assert statuses[-1].json()["error"]["code"] == "rate_limited"


def test_404_handler_falls_back_when_path_resolution_fails(monkeypatch):
    request = SimpleNamespace(
        method="GET",
        url=SimpleNamespace(path="/broken"),
        app=SimpleNamespace(state=SimpleNamespace(frontend_dir=None)),
    )
    bad_frontend = MagicMock()
    bad_frontend.__truediv__.return_value.resolve.side_effect = OSError("bad path")
    request.app.state.frontend_dir = bad_frontend
    fallback = MagicMock(name="fallback-response")
    monkeypatch.setattr(app.state, "frontend_dir", bad_frontend)
    monkeypatch.setattr("backend.app_factory._index_response", MagicMock(return_value=fallback))

    from backend.app_factory import http_exception_handler

    response = asyncio.run(
        http_exception_handler(request, StarletteHTTPException(status_code=404, detail="missing"))
    )
    assert response is fallback


def test_xlsx_export_reports_missing_openpyxl(client, db, user_with_token, monkeypatch):
    user, token = user_with_token
    _add_export_shoes(db, user.id)
    original_import = builtins.__import__

    def fail_openpyxl(name, *args, **kwargs):
        if name == "openpyxl" or name.startswith("openpyxl."):
            raise ImportError("missing")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fail_openpyxl)
    response = client.get("/api/export?format=xlsx&mode=active", headers=_auth(token))
    assert response.status_code == 500
    assert "缺少 openpyxl" in response.json()["detail"]


def test_export_defensive_empty_rows(db, user_with_token, monkeypatch):
    user, _ = user_with_token
    _add_export_shoes(db, user.id)
    monkeypatch.setattr(
        "backend.services.exports.generate_shoe_rows",
        lambda *args, **kwargs: iter([]),
    )

    csv_response = export_shoes(format="csv", mode="all", current_user=user, db=db)
    xlsx_response = export_shoes(format="xlsx", mode="all", current_user=user, db=db)

    assert csv_response.media_type == "text/csv; charset=utf-8"
    assert xlsx_response.media_type.endswith("spreadsheetml.sheet")


def test_agent_daily_budget_caps_each_account_and_the_whole_site(client, db, user_with_token, monkeypatch):
    """SPEC-071: open registration cannot drain the LLM credit; minute limits alone allow ~170k calls a day."""
    user, token = user_with_token
    _limits(monkeypatch, agent_daily_limit_per_user=2, agent_global_daily_limit=100)
    monkeypatch.setattr("backend.routers.agent.llm.resolve_allowed_model", MagicMock(return_value="free"))
    run_agent = MagicMock(side_effect=lambda *a, **k: iter(['data: {"type":"done"}\n\n']))
    monkeypatch.setattr("backend.routers.agent.agent_service.run_agent_stream", run_agent)
    statuses = [
        client.post("/api/agent/chat/stream", headers=_auth(token), json={"user_message": "hi"}).status_code
        for _ in range(3)
    ]
    assert statuses == [200, 200, 429]
    assert run_agent.call_count == 2
    daily = _bucket(db, "agent-user-daily", str(user.id))
    assert daily is not None and daily.event_count == 2

    _limits(monkeypatch, agent_daily_limit_per_user=100, agent_global_daily_limit=2)
    over_site = client.post("/api/agent/chat/stream", headers=_auth(token), json={"user_message": "hi"})
    assert over_site.status_code == 429
    assert "今天全站" in over_site.json()["detail"]
    assert int(over_site.headers["Retry-After"]) > 3600
    assert run_agent.call_count == 2


def test_every_api_route_has_a_per_address_budget_before_any_work(client, user_with_token, monkeypatch):
    """SPEC-073: a flood gets 429 without authentication, sessions or database work; pages are not limited."""
    _user, token = user_with_token
    _limits(monkeypatch, api_rate_limit_per_minute=3, fly_app_name="running-shoes")
    flood = {"Fly-Client-IP": "198.51.100.40"}
    statuses = [client.get("/api/shoes/active", headers=flood).status_code for _ in range(3)]
    assert statuses == [401, 401, 401]
    blocked = client.get("/api/shoes/active", headers={**flood, **_auth(token)})
    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "rate_limited"
    assert 1 <= int(blocked.headers["Retry-After"]) <= 61
    assert blocked.headers["x-content-type-options"] == "nosniff", "the rejection is still hardened"
    other = client.get("/api/shoes/active", headers={"Fly-Client-IP": "198.51.100.41", **_auth(token)})
    assert other.status_code == 200, "another address keeps its own budget"
    assert client.get("/health/live", headers=flood).status_code == 200


def test_strava_uploads_have_a_per_account_budget(client, user_with_token, monkeypatch):
    """SPEC-074: each preview parses up to 10 MB in memory, so an account cannot repeat it endlessly."""
    _user, token = user_with_token
    _limits(monkeypatch, strava_upload_rate_limit_per_minute=1)
    upload = {"file": ("a.csv", b"id,date\n", "text/csv")}
    first = client.post("/api/runs/import/strava/preview", headers=_auth(token), files=upload)
    second = client.post("/api/runs/import/strava/preview", headers=_auth(token), files=upload)
    assert first.status_code == 400, "the first upload is parsed (and rejected for missing columns)"
    assert second.status_code == 429 and "Strava 匯入過於頻繁" in second.json()["detail"]


def test_default_auth_budget_keeps_bcrypt_under_a_minute_of_cpu():
    """SPEC-074: every login/register attempt costs a ~0.2-0.3 s bcrypt check on one shared CPU."""
    from backend.settings import Settings
    config = Settings.from_env({})
    assert config.auth_rate_limit_per_minute == 20
    assert config.auth_global_rate_limit_per_minute * 0.3 < 60


TOO_LARGE = 2**63


@pytest.mark.parametrize(("method", "path", "body"), [
    ("PUT", f"/api/runs/{TOO_LARGE}", {"km": 5}),
    ("DELETE", f"/api/runs/{TOO_LARGE}", None),
    ("DELETE", f"/api/runs/1?expected_version={TOO_LARGE}", None),
    ("GET", f"/api/runs?limit=5&offset={TOO_LARGE}", None),
    ("POST", "/api/runs", {"date": "2026-01-02", "km": 5, "shoe_id": TOO_LARGE}),
    ("PUT", f"/api/shoes/{TOO_LARGE}", {"size": "x"}),
    ("DELETE", f"/api/shoes/{TOO_LARGE}", None),
    ("GET", f"/api/shoes/{TOO_LARGE}/analytics", None),
    ("DELETE", f"/api/monthly-mileage/{TOO_LARGE}", None),
    ("GET", f"/api/race-results/{TOO_LARGE}/plan", None),
    ("DELETE", f"/api/race-goal?expected_version={TOO_LARGE}", None),
    ("GET", f"/api/reports/{TOO_LARGE}/1", None),
    ("GET", f"/api/history?before={TOO_LARGE}", None),
    ("POST", "/api/operations", {"operation_id": "synthetic-operation", "kind": "run.delete",
                                 "entity_id": TOO_LARGE, "expected_version": 0}),
])
def test_numbers_beyond_sqlite_integers_are_refused(client, user_with_token, method, path, body):
    """SPEC-172: SQLite cannot bind them, which used to answer 500."""
    _, token = user_with_token
    response = client.request(method, path, json=body, headers=_auth(token))
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "validation"


def test_an_unknown_id_within_range_is_still_not_found(client, user_with_token):
    _, token = user_with_token
    for path in (f"/api/shoes/{TOO_LARGE - 1}/analytics", "/api/shoes/0/analytics", "/api/reports/2/5"):
        assert client.get(path, headers=_auth(token)).status_code == 404, path


def _unbounded_integers(node, components, path=()):
    """Every integer in a request schema without an upper bound, by its place in the schema."""
    if isinstance(node, list):
        return [found for item in node for found in _unbounded_integers(item, components, path)]
    if not isinstance(node, dict):
        return []
    if "$ref" in node:
        name = node["$ref"].rsplit("/", 1)[-1]
        return [] if name in path else _unbounded_integers(components[name], components, (*path, name))
    if node.get("type") == "integer":
        bounded = {"maximum", "exclusiveMaximum", "const", "enum"} & node.keys()
        return [] if bounded else ["/".join(path)]
    nested = [_unbounded_integers(value, components, (*path, key)) for key, value in node.get("properties", {}).items()]
    nested += [_unbounded_integers(node[key], components, path) for key in ("anyOf", "allOf", "oneOf", "items") if key in node]
    return [found for group in nested for found in group]


def test_every_integer_a_client_sends_has_an_upper_bound():
    """SPEC-172: a new route or field uses schemas.SqliteInteger, or its own tighter limit."""
    contract = app.openapi()
    components = contract["components"]["schemas"]
    unbounded = []
    for path, operations in contract["paths"].items():
        for method, operation in operations.items():
            inputs = [(item["name"], item["schema"]) for item in operation.get("parameters", [])]
            inputs += [("body", content["schema"]) for content in operation.get("requestBody", {}).get("content", {}).values()]
            for name, schema in inputs:
                unbounded += [f"{method} {path} {found}" for found in _unbounded_integers(schema, components, (name,))]
    assert unbounded == []
    archive = AccountBackup.model_json_schema()
    assert _unbounded_integers(archive, archive["$defs"], ("AccountBackup",)) == []
