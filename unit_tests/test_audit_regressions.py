"""SPEC-175: regression tests for audited backend edge cases and data integrity."""

import asyncio
import json
import logging
from datetime import UTC, date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from backend import models
from backend.app_factory import create_app
from backend.backup_contract import parse_backup
from backend.observability import RequestContextMiddleware
from backend.read_models import insights, trends
from backend.services import account_restore, retention, runs, shoes
from backend.services.errors import Invalid, NotFound
from backend.services.strava_imports import InvalidShoeMappingError, _normalize_mapping
from backend.strava_import import parse_csv
from unit_tests.token_helpers import token_for_name
from unit_tests.workspace_helpers import workspace as workspace


def test_operations_rejects_nan_payload_and_nonempty_delete_payload(workspace):
    app = create_app(workspace.config, db_engine=workspace.engine, session_factory=workspace.sessions)
    headers = {"Authorization": "Bearer " + token_for_name(workspace.sessions, "one", secret_key=workspace.config.secret_key or None)}
    with TestClient(app) as client:
        nan_body = b'{"operation_id":"op-nan-payload-0001","kind":"run.create","payload":{"km":NaN}}'
        res = client.post("/api/operations", headers={**headers, "Content-Type": "application/json"}, content=nan_body)
        assert res.status_code == 400

        created = client.post("/api/shoes", headers=headers, json={
            "brand": "Nike", "model": "Pegasus", "date": "2026-01-01",
        })
        assert created.status_code == 200
        shoe_id = created.json()["id"]

        bad_delete = client.post("/api/operations", headers=headers, json={
            "operation_id": "op-bad-delete-0001",
            "kind": "shoe.delete",
            "entity_id": shoe_id,
            "expected_version": 0,
            "payload": {"brand": "Unexpected"},
        })
        assert bad_delete.status_code == 400


def test_write_after_concurrent_account_deletion_returns_401_not_500(workspace):
    from backend import schemas
    from backend.services.errors import Unauthorized

    with workspace.sessions() as db:
        db.query(models.User).filter_by(id=1).delete()
        db.commit()
        with pytest.raises(Unauthorized):
            shoes.create_shoe(
                db, 1, schemas.ShoeCreate(brand="Asics", model="Novablast", date="2026-01-01"), max_shoes=10
            )


def test_strava_csv_unnamed_column_is_not_parsed_as_duration_or_gear():
    csv_bytes = (
        b",Activity ID,Activity Date,Activity Type,Distance,Activity Gear\n"
        b'1800,act-1,"Mar 1, 2026, 1:00:00 AM",Run,5.0,\n'
    )
    rows, invalid, _warnings = parse_csv(csv_bytes, max_rows=100)
    assert invalid == 0
    assert len(rows) == 1
    assert rows[0]["duration_seconds"] is None
    assert rows[0]["gear"] == ""


def test_strava_mapping_rejects_boolean_shoe_ids(workspace):
    with workspace.sessions() as db:
        shoe = models.Shoe(user_id=1, brand="Nike", model="Alpha", date="2026-01-01")
        db.add(shoe)
        db.commit()
        with pytest.raises(InvalidShoeMappingError):
            _normalize_mapping(db, 1, {"Gear A": True})
        with pytest.raises(InvalidShoeMappingError):
            _normalize_mapping(db, 1, {"Gear A": False})


def test_account_restore_normalizes_offset_timestamps_and_rounds_merge_km(workspace):
    archive = {
        "format": "running-shoes-account-backup",
        "version": 7,
        "source_id": "src-tz-test-00000001",
        "username": "one",
        "exported_at": "2026-03-01T00:00:00+00:00",
        "shoes": [{"id": 1, "brand": "Asics", "model": "Superblast", "date": "2026-01-01", "mileage": 0.1, "baseline_mileage": 0}],
        "runs": [{"id": 1, "shoe_id": 1, "date": "2026-02-01", "km": 0.1, "activity_type": "road"}],
        "monthly_mileages": [{"year": 2026, "month": 2, "km": 0.3, "adjustment_km": 0.2}],
        "monthly_reports": [{
            "year": 2026, "month": 2, "content_md": "# Report", "model": "m1", "stats_json": {},
            "created_at": "2026-02-01T08:00:00+08:00",
            "updated_at": "2026-02-02T09:30:00+08:00",
        }],
        "strava_imports": [{
            "imported_at": "2026-02-01T08:00:00+08:00",
            "start_date": "2026-01-01", "end_date": "2026-02-01",
            "imported_count": 1, "imported_km": 0.1, "duplicate_count": 0, "unmapped_count": 0, "invalid_count": 0,
        }],
        "history": [],
    }
    raw = json.dumps(archive).encode("utf-8")
    with workspace.sessions() as db:
        preview = account_restore.preview_restore(db, 1, raw, workspace.config, mode="merge")
        account_restore.apply_restore(db, 1, preview["token"], "restore-tz-00000001", workspace.config)
        month = db.query(models.MonthlyMileage).filter_by(user_id=1, year=2026, month=2).one()
        assert month.km == 0.3
        report = db.query(models.MonthlyReport).filter_by(user_id=1, year=2026, month=2).one()
        assert report.created_at == datetime(2026, 2, 1, 0, 0, 0, tzinfo=UTC).replace(tzinfo=None)
        assert report.updated_at == datetime(2026, 2, 2, 1, 30, 0, tzinfo=UTC).replace(tzinfo=None)
        strava_row = db.query(models.StravaImport).filter_by(user_id=1).one()
        assert strava_row.imported_at == datetime(2026, 2, 1, 0, 0, 0, tzinfo=UTC).replace(tzinfo=None)
        # Re-previewing in update mode must report zero report changes.
        update_preview = account_restore.preview_restore(db, 1, raw, workspace.config, mode="update")
        assert update_preview["summary"]["updated_reports"] == 0
        # Non-UTC aware cutoff must compare in UTC.
        taipei = timezone(timedelta(hours=8))
        future_taipei = (datetime.now(UTC) + timedelta(minutes=25)).astimezone(taipei)
        assert account_restore.discard_expired_previews(db, now=future_taipei) == 1


def test_backup_contract_rejects_future_race_result():
    base = {
        "format": "running-shoes-account-backup",
        "version": 7,
        "source_id": "src-race-test-000001",
        "username": "runner",
        "exported_at": "2026-03-01T00:00:00Z",
        "shoes": [],
        "runs": [],
        "monthly_mileages": [],
        "monthly_reports": [],
        "strava_imports": [],
        "history": [],
    }
    valid = {
        **base,
        "race_results": [{
            "race_name": "Past Marathon",
            "race_date": "2026-02-01",
            "distance_km": 42.195,
            "target_seconds": 12600,
            "finish_seconds": 12500,
        }],
    }
    assert len(parse_backup(json.dumps(valid).encode("utf-8")).race_results) == 1
    future = {
        **base,
        "race_results": [{**valid["race_results"][0], "race_date": "2099-12-31"}],
    }
    with pytest.raises(Invalid):
        parse_backup(json.dumps(future).encode("utf-8"))


def test_cross_source_restore_does_not_resurrect_deleted_strava_run(workspace):
    with workspace.sessions() as db:
        shoe = models.Shoe(user_id=1, brand="Nike", model="Vaporfly", date="2026-01-01")
        db.add(shoe)
        db.flush()
        run = models.Run(user_id=1, shoe_id=shoe.id, date="2026-02-10", km=10.0, strava_id="strava-999")
        db.add(run)
        db.commit()
        runs.delete_run(db, 1, run.id, expected_version=0)

        foreign_archive = {
            "format": "running-shoes-account-backup",
            "version": 7,
            "source_id": "another-backup-source",
            "username": "one",
            "exported_at": "2026-03-01T00:00:00Z",
            "shoes": [{"id": 10, "brand": "Nike", "model": "Vaporfly", "date": "2026-01-01", "mileage": 10.0, "baseline_mileage": 0}],
            "runs": [{"id": 20, "shoe_id": 10, "date": "2026-02-10", "km": 10.0, "strava_id": "strava-999"}],
            "monthly_mileages": [],
            "monthly_reports": [],
            "strava_imports": [],
            "history": [],
        }
        preview = account_restore.preview_restore(
            db, 1, json.dumps(foreign_archive).encode("utf-8"), workspace.config, mode="merge"
        )
        assert preview["summary"]["new_runs"] == 0
        assert preview["summary"]["preserved_deleted_runs"] == 1


def test_update_run_allows_unchanged_soft_deleted_shoe_id(workspace):
    from backend import schemas

    with workspace.sessions() as db:
        shoe_a = shoes.create_shoe(db, 1, schemas.ShoeCreate(brand="A", model="One", date="2026-01-01"), max_shoes=10)
        shoe_b = shoes.create_shoe(db, 1, schemas.ShoeCreate(brand="B", model="Two", date="2026-01-01"), max_shoes=10)
        run = runs.create_run(db, 1, schemas.RunCreate(date="2026-02-01", km=5.0, shoe_id=shoe_a.id), max_runs=100)
        shoes.delete_shoe(db, 1, shoe_a.id, expected_version=shoe_a.version)
        shoes.delete_shoe(db, 1, shoe_b.id, expected_version=shoe_b.version)

        updated = runs.update_run(
            db, 1, run.id, schemas.RunUpdate(shoe_id=shoe_a.id, km=6.5, expected_version=run.version)
        )
        assert updated.km == 6.5
        assert updated.shoe_id == shoe_a.id

        with pytest.raises(NotFound):
            runs.update_run(
                db, 1, run.id, schemas.RunUpdate(shoe_id=shoe_b.id, km=7.0, expected_version=updated.version)
            )


def test_dashboard_daily_average_before_goal_start_year_and_as_of_bounds(workspace):
    with workspace.sessions() as db:
        db.add(models.RunningGoal(user_id=1, start_year=2026, monthly_km=120, yearly_km=1440))
        shoe = models.Shoe(user_id=1, brand="Hoka", model="Clifton", date="2025-01-01", mileage=31.0)
        db.add(shoe)
        db.flush()
        db.add(models.Run(user_id=1, shoe_id=shoe.id, date="2025-01-15", km=31.0))
        future_shoe = models.Shoe(user_id=1, brand="Hoka", model="Mach", date="2026-01-01", mileage=10.0)
        db.add(future_shoe)
        db.flush()
        db.add(models.Run(user_id=1, shoe_id=future_shoe.id, date="2026-03-02", km=10.0))
        db.commit()

        dash = insights.dashboard_analytics(db, 1, 2025, 1, today=date(2026, 3, 1))
        assert dash["forecast"]["daily_average_km"] == 1.0

        as_of = date(2026, 3, 1)
        analytics = insights.shoe_analytics(db, 1, future_shoe.id, today=as_of)
        assert analytics is not None
        assert analytics["lifecycle"]["forecast_source"] == "no_runs"

        timeline = trends.shoe_timeline(db, 1, as_of)
        assert future_shoe.id not in {row["shoe_id"] for row in timeline["shoes"]}


def test_retention_receipt_pruning_keeps_exact_cap_on_timestamp_ties(workspace):
    with workspace.sessions() as db:
        for i in range(5):
            db.add(models.MutationReceipt(
                user_id=1,
                operation_id=f"tie-op-{i:010d}",
                payload_hash="h",
                response_json={},
                recorded_at=0.0,
            ))
        db.commit()
        retention.prune_account_history(db, 1, receipts=3)
        db.commit()
        kept = [r.operation_id for r in db.query(models.MutationReceipt).filter_by(user_id=1).all()]
        assert len(kept) == 3


def test_request_context_middleware_logs_499_on_client_disconnect(caplog):
    async def silent_disconnect(_scope, _receive, _send):
        return

    middleware = RequestContextMiddleware(silent_disconnect)
    scope = {"type": "http", "method": "POST", "path": "/api/runs", "headers": []}

    async def receive():
        return {"type": "http.disconnect"}

    async def send(_message):
        pass

    with caplog.at_level(logging.INFO, logger="running_shoes.http"):
        asyncio.run(middleware(scope, receive, send))

    payload = json.loads(caplog.records[-1].message)
    assert payload["status"] == 499


def test_rollback_schema_twelve_clears_email_codes_so_account_deletion_succeeds(tmp_path):
    import sqlite3
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    db_path = tmp_path / "rb12.sqlite"
    con = sqlite3.connect(db_path)
    con.execute("PRAGMA foreign_keys=ON;")
    con.executescript("""
        CREATE TABLE schema_metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        INSERT INTO schema_metadata VALUES ('schema_version', '12');
        CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT);
        CREATE UNIQUE INDEX uq_users_email_lower ON users (lower(email)) WHERE email IS NOT NULL;
        INSERT INTO users VALUES (1, 'a@example.com');
        CREATE TABLE email_codes (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id));
        INSERT INTO email_codes VALUES (1, 1);
    """)
    con.executescript((root / "scripts/rollback_schema_twelve.sql").read_text(encoding="utf-8"))
    # Schema-11 account deletion only deletes users (does not know about email_codes): must succeed.
    con.execute("DELETE FROM users WHERE id = 1;")
    assert con.execute("SELECT value FROM schema_metadata WHERE key = 'schema_version'").fetchone()[0] == "11"
    con.close()


def test_rollback_schema_thirteen_never_reuses_deleted_monthly_mileage_id(tmp_path):
    import sqlite3
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    db_path = tmp_path / "rb13.sqlite"
    con = sqlite3.connect(db_path)
    con.executescript("""
        CREATE TABLE schema_metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        INSERT INTO schema_metadata VALUES ('schema_version', '13');
        CREATE TABLE entity_sequences (name TEXT PRIMARY KEY, next_id INTEGER NOT NULL);
        INSERT INTO entity_sequences VALUES ('monthly_mileages', 50);
        CREATE TABLE monthly_mileages (
            id INTEGER PRIMARY KEY, user_id INTEGER, version INTEGER, year INTEGER, month INTEGER,
            km REAL, adjustment_km REAL
        );
        INSERT INTO monthly_mileages VALUES (1, 1, 0, 2026, 1, 10.0, 0.0);
        CREATE TABLE runs (id INTEGER PRIMARY KEY, user_id INTEGER, date TEXT, km REAL, activity_type TEXT);
        INSERT INTO runs VALUES (1, 1, '2026-02-05', 4.5, 'hike');
    """)
    con.executescript((root / "scripts/rollback_schema_thirteen.sql").read_text(encoding="utf-8"))
    feb_id, feb_km = con.execute(
        "SELECT id, km FROM monthly_mileages WHERE user_id = 1 AND year = 2026 AND month = 2"
    ).fetchone()
    assert feb_id >= 50
    assert feb_km == 4.5
    next_id = con.execute("SELECT next_id FROM entity_sequences WHERE name = 'monthly_mileages'").fetchone()[0]
    assert next_id == feb_id + 1
    con.close()


def test_strava_import_after_concurrent_account_deletion_returns_401(workspace):
    from fastapi import HTTPException

    from backend.clock import DEFAULT_ZONE
    from backend.routers.strava import _import_upload

    csv_bytes = (
        b"Activity ID,Activity Date,Activity Type,Distance,Activity Gear\n"
        b'act-del-1,"Mar 1, 2026, 1:00:00 AM",Run,5.0,MyShoe\n'
    )
    with workspace.sessions() as db:
        db.query(models.User).filter_by(id=1).delete()
        db.commit()
        with pytest.raises(HTTPException) as exc_info:
            _import_upload(
                db, 1, DEFAULT_ZONE, csv_bytes, "{}", "2026-01-01", "2026-12-31", workspace.config
            )
        assert exc_info.value.status_code == 401


def test_backup_contract_rejects_sub_cent_goal_and_blank_strava_id():
    base = {
        "format": "running-shoes-account-backup",
        "version": 7,
        "source_id": "src-spec176-test-001",
        "username": "runner",
        "exported_at": "2026-03-01T00:00:00Z",
        "shoes": [{"id": 1, "brand": "Nike", "model": "Pegasus", "date": "2026-01-01", "mileage": 5.0}],
        "runs": [],
        "monthly_mileages": [],
        "monthly_reports": [],
        "strava_imports": [],
        "history": [],
    }
    tiny_goal = {**base, "running_goal": {"start_year": 2026, "monthly_km": 0.0001, "yearly_km": 0.0012}}
    with pytest.raises(Invalid):
        parse_backup(json.dumps(tiny_goal).encode("utf-8"))

    blank_strava = {
        **base,
        "runs": [{"id": 1, "shoe_id": 1, "date": "2026-02-01", "km": 5.0, "strava_id": ""}],
    }
    with pytest.raises(Invalid):
        parse_backup(json.dumps(blank_strava).encode("utf-8"))


def test_strava_import_normalizes_unpadded_dates_for_latest_run_date(workspace):
    from backend.clock import DEFAULT_ZONE
    from backend.read_models.runs import recent_strava_imports
    from backend.routers.strava import _import_upload

    csv_bytes = (
        b"Activity ID,Activity Date,Activity Type,Distance,Activity Gear\n"
        b'act-jan,"Jan 3, 2026, 1:00:00 AM",Run,5.0,ShoeA\n'
    )
    with workspace.sessions() as db:
        shoe = models.Shoe(user_id=1, brand="Nike", model="ShoeA", date="2025-01-01")
        db.add(shoe)
        db.flush()
        db.add(models.Run(user_id=1, shoe_id=shoe.id, date="2026-09-30", km=8.0, strava_id="act-sep"))
        db.commit()
        _import_upload(
            db, 1, DEFAULT_ZONE, csv_bytes, json.dumps({"ShoeA": shoe.id}), "2026-1-1", "2026-1-5", workspace.config
        )
        imports = recent_strava_imports(db, 1, limit=5)
        assert imports[0]["start_date"] == "2026-01-01"
        assert imports[0]["end_date"] == "2026-01-05"
        assert imports[0]["latest_run_date"] == "2026-01-03"


def test_startup_migrations_create_spec176_lookup_indexes(workspace):
    from sqlalchemy import inspect

    insp = inspect(workspace.engine)
    assert "idx_rate_limit_window_started" in {idx["name"] for idx in insp.get_indexes("rate_limit_buckets")}
    assert "idx_runs_user_shoe" in {idx["name"] for idx in insp.get_indexes("runs")}
    assert "idx_audit_user_imported_id" in {idx["name"] for idx in insp.get_indexes("audit_events")}
