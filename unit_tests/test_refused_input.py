"""SPEC-180: impossible dates, distance rounding and the messages the app translates."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend import models, schemas
from backend.app_factory import create_app
from backend.shoe_metrics import shoe_metrics
from backend.strava_import import parse_csv
from unit_tests.token_helpers import token_for_name
from unit_tests.workspace_helpers import workspace as workspace

HEADER = "活動 ID,活動日期,活動類型,活動裝備,距離\n"
GOOD_ROW = "2,2026年1月5日 上午8:00:00,跑步,Nike,5000\n"
REFUSED_FIELDS = json.loads((Path(__file__).parent / "fixtures" / "refused_fields.json").read_text(encoding="utf-8"))
# Values too long to write out in the fixture.
LONG_VALUES = {"BRAND_OF_101": "N" * 101, "USERNAME_OF_51": "u" * 51, "PASSWORD_OF_90_BYTES": "密" * 30}


@pytest.mark.parametrize(("activity_date", "timezone"), [
    ("9999年12月31日 下午11:00:00", "Asia/Taipei"),
    ('"Dec 31, 9999, 11:00:00 PM"', "Asia/Taipei"),
    ("0001年1月1日 上午1:00:00", "America/New_York"),
])
def test_a_date_outside_the_calendar_skips_only_its_own_row(workspace, activity_date, timezone):
    """AC-1: the account's zone pushes these past datetime's first or last day."""
    with workspace.sessions() as db:
        db.get(models.User, 1).timezone = timezone
        db.commit()
    app = create_app(workspace.config, db_engine=workspace.engine, session_factory=workspace.sessions)
    headers = {"Authorization": "Bearer " + token_for_name(workspace.sessions, "one", secret_key=workspace.config.secret_key or None)}
    upload = {"file": ("activities.csv", (HEADER + f"1,{activity_date},跑步,Nike,5000\n" + GOOD_ROW).encode("utf-8"), "text/csv")}
    with TestClient(app) as client:
        preview = client.post("/api/runs/import/strava/preview", headers=headers, files=upload)
        assert preview.status_code == 200, preview.text
        assert preview.json()["importable_count"] == 1
        imported = client.post("/api/runs/import/strava", headers=headers, files=upload)
        assert imported.status_code == 200, imported.text


@pytest.mark.parametrize(("metres", "km"), [
    ("5005", 5.01), ("5015", 5.02), ("15", 0.02), ("5004.9", 5.0), ("7285.7", 7.29), ("1,005", 1.01), ("1000000", 1000.0),
])
def test_strava_metres_round_half_up_to_hundredths(metres, km):
    """AC-2: the rule README gives, and the one a typed-in distance follows."""
    rows, invalid, _ = parse_csv((HEADER + f'1,2026年1月5日,跑步,Nike,"{metres}"\n').encode(), max_rows=10)
    assert (invalid, [row["km"] for row in rows]) == (0, [km])


@pytest.mark.parametrize("metres", ["1e300", "inf", "nan", "-5", "0", "4", "1000001", ""])
def test_an_unusable_strava_distance_is_an_invalid_row(metres):
    """AC-2: decimal rounding refuses huge numbers, so the bounds are checked before it."""
    rows, invalid, _ = parse_csv((HEADER + f"1,2026年1月5日,跑步,Nike,{metres}\n").encode(), max_rows=10)
    assert (rows, invalid) == ([], 1)


def test_shoe_metrics_round_half_up():
    """AC-2: 500 / 800 is 0.625, which Python's round() turns into 0.62."""
    metrics = shoe_metrics(models.Shoe(price=500, orig_price=800, mileage=800, expected_mileage=800))
    assert metrics == {"discount_percent": 62.5, "cost_per_km": 0.63, "expected_cost_per_km": 0.63,
                       "usage_percent": 100.0, "remaining_mileage_km": 0.0}


@pytest.mark.parametrize("case", REFUSED_FIELDS, ids=lambda case: case["text"])
def test_refused_fields_answer_with_the_messages_the_app_translates(case):
    """AC-3: the frontend reads these English sentences; a reworded one fails here first."""
    payload = {key: LONG_VALUES.get(value, value) if isinstance(value, str) else value
               for key, value in case["payload"].items()}
    with pytest.raises(ValidationError) as refused:
        getattr(schemas, case["schema"])(**payload)
    assert [(list(error["loc"]), error["msg"]) for error in refused.value.errors()] == [(case["loc"], case["msg"])]
