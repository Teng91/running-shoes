import math
from datetime import UTC, datetime
from datetime import date as calendar_date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    computed_field,
    field_serializer,
    field_validator,
    model_validator,
)

from backend.clock import DEFAULT_TIMEZONE, MAX_TIMEZONE_LENGTH, is_timezone_name, latest_today
from backend.run_metrics import (
    MAX_RUN_DURATION_SECONDS,
    is_plausible_duration,
    max_pace_seconds_per_km,
    pace_seconds_per_km,
)

# All valid shoe purpose/function categories.
SHOE_CATEGORIES = ["Daily", "Speed", "Tempo", "Race"]
TWO_DECIMALS = Decimal("0.01")
MAX_SHOE_PRICE = 100_000_000.0
MAX_SHOE_MILEAGE_KM = 1_000_000.0
MAX_SHOE_MONTHLY_KM = 100_000.0
MAX_MONTHLY_MILEAGE_KM = 1_000_000.0
# SPEC-172: SQLite stores signed 64-bit integers and fails while binding a larger one, so every
# ID, version and offset a client sends is bounded here and answers 422 instead of 500.
SqliteInteger = Annotated[int, Field(ge=-(2**63), le=2**63 - 1)]
ReasonableYear = Annotated[int, Field(ge=1900, le=2100)]
CalendarMonth = Annotated[int, Field(ge=1, le=12)]
# Mirrors backend.run_metrics.ACTIVITY_TYPES (SPEC-096).
ActivityType = Literal["road", "trail", "hike", "walk"]
NonNegativeFiniteKm = Annotated[float, Field(ge=0, allow_inf_nan=False)]
PositiveFiniteKm = Annotated[float, Field(gt=0, le=1000, allow_inf_nan=False)]
RunDurationSeconds = Annotated[int, Field(ge=1, le=MAX_RUN_DURATION_SECONDS, strict=True)]
MAX_PASSWORD_BYTES = 72
MAX_AGENT_CONTEXT_CHARS = 60_000
Username = Annotated[str, Field(min_length=1, max_length=50)]
ShoeName = Annotated[str, Field(min_length=1, max_length=100)]
ShoeSize = Annotated[str, Field(max_length=50)]
FUTURE_RUN_DATE = "run date must not be in the future"


def serialize_utc_timestamp(value: datetime) -> str:
    """SQLite drops timezone metadata; application timestamps are stored as UTC."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat()


def _validate_password(value: str) -> str:
    if len(value.encode("utf-8")) > MAX_PASSWORD_BYTES:
        raise ValueError(f"password must be at most {MAX_PASSWORD_BYTES} UTF-8 bytes")
    return value


Password = Annotated[str, AfterValidator(_validate_password)]


def _reject_explicit_nulls(value, label: str):
    """Partial updates may omit fields, but an explicit null is a client error."""
    if isinstance(value, dict) and any(item is None for item in value.values()):
        raise ValueError(f"{label} fields may be omitted but must not be null")
    return value


def _validate_non_blank(value: str) -> str:
    if not value.strip():
        raise ValueError("must not be blank")
    return value


def _validate_iso_date(value: str) -> str:
    try:
        parsed = calendar_date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValueError("date must be a valid YYYY-MM-DD calendar date") from None
    if not 1900 <= parsed.year <= 2100:
        raise ValueError("year must be between 1900 and 2100")
    if parsed.isoformat() != value:
        raise ValueError("date must use YYYY-MM-DD format")
    return value


def validate_completed_run_date(value: str, today: calendar_date | None = None) -> str:
    """A run date on or before `today`, the account's calendar day (SPEC-147).

    A request schema does not know the account, so without `today` it rejects only a date
    after every zone's today; the run service then checks the account's own today.
    """
    value = _validate_iso_date(value)
    if calendar_date.fromisoformat(value) > (today or latest_today()):
        raise ValueError(FUTURE_RUN_DATE)
    return value


def _round_two_decimals(value: float) -> float:
    """Store user-entered money and distance with one canonical precision."""
    try:
        return float(Decimal(str(value)).quantize(TWO_DECIMALS, rounding=ROUND_HALF_UP))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError("must be a finite number") from None

__all__ = ['DEFAULT_TIMEZONE', 'FUTURE_RUN_DATE', 'MAX_AGENT_CONTEXT_CHARS', 'MAX_MONTHLY_MILEAGE_KM', 'MAX_PASSWORD_BYTES', 'MAX_RUN_DURATION_SECONDS', 'MAX_SHOE_MILEAGE_KM', 'MAX_SHOE_MONTHLY_KM', 'MAX_SHOE_PRICE', 'MAX_TIMEZONE_LENGTH', 'ROUND_HALF_UP', 'SHOE_CATEGORIES', 'TWO_DECIMALS', 'UTC', 'ActivityType', 'AfterValidator', 'Annotated', 'BaseModel', 'CalendarMonth', 'ConfigDict', 'Decimal', 'Field', 'InvalidOperation', 'Literal', 'NonNegativeFiniteKm', 'Password', 'PositiveFiniteKm', 'ReasonableYear', 'RunDurationSeconds', 'ShoeName', 'ShoeSize', 'SqliteInteger', 'Username', '_reject_explicit_nulls', '_round_two_decimals', '_validate_iso_date', '_validate_non_blank', '_validate_password', 'calendar_date', 'computed_field', 'datetime', 'field_serializer', 'field_validator', 'is_plausible_duration', 'is_timezone_name', 'latest_today', 'math', 'max_pace_seconds_per_km', 'model_validator', 'pace_seconds_per_km', 'serialize_utc_timestamp', 'validate_completed_run_date']
