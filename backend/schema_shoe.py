"""Shoe API schemas."""

import math
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.schema_common import (
    MAX_MONTHLY_MILEAGE_KM,
    MAX_SHOE_MILEAGE_KM,
    MAX_SHOE_MONTHLY_KM,
    MAX_SHOE_PRICE,
    SHOE_CATEGORIES,
    CalendarMonth,
    NonNegativeFiniteKm,
    ReasonableYear,
    ShoeName,
    ShoeSize,
    SqliteInteger,
    reject_explicit_nulls,
    round_two_decimals,
    validate_iso_date,
    validate_non_blank,
)

# ── Shoe Schemas ──────────────────────────────────────────────

def _finite_non_negative(value: float) -> float:
    # Reject NaN/Inf — SQLite treats them as NULL and the NOT NULL
    # constraint turns a legit client into a 500.
    if not math.isfinite(value):
        raise ValueError("must be a finite number")
    if value < 0:
        raise ValueError("must be non-negative")
    return round_two_decimals(value)


def _at_most(limit: float) -> AfterValidator:
    def check(value: float) -> float:
        if value > limit:
            raise ValueError(f"must be at most {limit:g}")
        return value
    return AfterValidator(check)


def _shoe_categories(values: list[str]) -> list[str]:
    if len(values) != len(set(values)):
        raise ValueError("categories must not contain duplicates")
    invalid = [category for category in values if category not in SHOE_CATEGORIES]
    if invalid:
        raise ValueError(f"Invalid categories: {invalid}. Must be subset of {SHOE_CATEGORIES}")
    return values


# One definition per field rule, shared by create, update and output schemas.
NonBlankShoeName = Annotated[ShoeName, AfterValidator(validate_non_blank)]
ShoeAmount = Annotated[float, AfterValidator(_finite_non_negative)]
ShoePrice = Annotated[ShoeAmount, _at_most(MAX_SHOE_PRICE)]
ShoeMileage = Annotated[ShoeAmount, _at_most(MAX_SHOE_MILEAGE_KM)]
ShoeMonthlyKm = Annotated[ShoeAmount, _at_most(MAX_SHOE_MONTHLY_KM)]
ShoeCategories = Annotated[
    list[str], Field(max_length=len(SHOE_CATEGORIES)), AfterValidator(_shoe_categories)
]
ShoePurchaseDate = Annotated[str, AfterValidator(validate_iso_date)]


class ShoeBase(BaseModel):
    brand: NonBlankShoeName
    model: NonBlankShoeName
    date: str
    size: ShoeSize = ""
    price: ShoeAmount = 0
    orig_price: ShoeAmount = 0
    mileage: ShoeAmount = 0
    expected_mileage: ShoeAmount = 800
    monthly_km: ShoeAmount = 60
    is_retired: bool = False
    categories: ShoeCategories = Field(default_factory=lambda: ["Daily"])


class ShoeCreate(ShoeBase):
    # user_id is set by the backend, never by the client.
    date: ShoePurchaseDate
    price: ShoePrice = 0
    orig_price: ShoePrice = 0
    mileage: ShoeMileage = 0
    expected_mileage: ShoeMileage = 800
    monthly_km: ShoeMonthlyKm = 60


class ShoeUpdate(BaseModel):
    expected_version: SqliteInteger | None = Field(default=None, ge=0)
    brand: NonBlankShoeName | None = None
    model: NonBlankShoeName | None = None
    date: ShoePurchaseDate | None = None
    size: ShoeSize | None = None
    price: ShoePrice | None = None
    orig_price: ShoePrice | None = None
    mileage: ShoeMileage | None = None
    expected_mileage: ShoeMileage | None = None
    monthly_km: ShoeMonthlyKm | None = None
    is_retired: bool | None = None
    categories: ShoeCategories | None = None

    @model_validator(mode="before")
    @classmethod
    def reject_explicit_nulls(cls, value):
        return reject_explicit_nulls(value, "shoe")


class ShoeOut(ShoeBase):
    discount_percent: float | None = None
    cost_per_km: float | None = None
    expected_cost_per_km: float | None = None
    usage_percent: float | None = None
    remaining_mileage_km: float = 0
    forecast_retirement_date: str | None = None
    forecast_source: Literal["recent_90_days", "first_14_days", "no_runs", "idle_90_days", "retired"] | None = None
    forecast_monthly_km: float = 0
    actual_monthly_km_90_days: float = 0
    version: int = 0
    baseline_mileage: float = 0
    model_config = ConfigDict(from_attributes=True)
    id: int
    user_id: int


# ── Monthly Mileage Schemas ───────────────────────────────────

class MonthlyMileageBase(BaseModel):
    year: ReasonableYear
    month: CalendarMonth
    km: NonNegativeFiniteKm = 0

    @field_validator("km")
    @classmethod
    def normalize_km(cls, value: float) -> float:
        return round_two_decimals(value)


class MonthlyMileageCreate(MonthlyMileageBase):
    @field_validator("km")
    @classmethod
    def validate_km_limit(cls, value: float) -> float:
        if value > MAX_MONTHLY_MILEAGE_KM:
            raise ValueError(f"must be at most {MAX_MONTHLY_MILEAGE_KM:g}")
        return value


class MonthlyMileageUpdate(BaseModel):
    expected_version: SqliteInteger | None = Field(default=None, ge=0)
    year: ReasonableYear | None = None
    month: CalendarMonth | None = None
    km: NonNegativeFiniteKm | None = None

    @model_validator(mode="before")
    @classmethod
    def reject_explicit_nulls(cls, value):
        return reject_explicit_nulls(value, "monthly mileage")

    @field_validator("km")
    @classmethod
    def normalize_km(cls, value: float | None) -> float | None:
        if value is None:
            return value
        value = round_two_decimals(value)
        if value > MAX_MONTHLY_MILEAGE_KM:
            raise ValueError(f"must be at most {MAX_MONTHLY_MILEAGE_KM:g}")
        return value


class MonthlyMileageOut(MonthlyMileageBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    user_id: int
    version: int = 0
    adjustment_km: float = 0
