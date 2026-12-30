"""Goal API schemas."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.run_metrics import MAX_RUN_DURATION_SECONDS, is_plausible_duration
from backend.schema_common import (
    ReasonableYear,
    SqliteInteger,
    round_two_decimals,
    validate_iso_date,
)


class RunningGoalUpdate(BaseModel):
    expected_version: SqliteInteger | None = Field(default=None, ge=0)
    start_year: ReasonableYear
    monthly_km: Annotated[float, Field(gt=0, le=100_000, allow_inf_nan=False)]

    @field_validator("monthly_km")
    @classmethod
    def normalize_monthly_km(cls, value: float) -> float:
        value = round_two_decimals(value)
        if value < 0.01:
            raise ValueError("monthly_km must be at least 0.01")
        return value


class RunningGoalOut(RunningGoalUpdate):
    expected_version: int | None = Field(default=None, exclude=True)
    version: int = 0
    yearly_km: float


# ── Race Goal Schemas (SPEC-065) ─────────────────────────

RaceDistanceKm = Annotated[float, Field(ge=1, le=250, allow_inf_nan=False)]
RaceSeconds = Annotated[int, Field(ge=60, le=MAX_RUN_DURATION_SECONDS, strict=True)]


class RaceGoalUpdate(BaseModel):
    expected_version: SqliteInteger | None = Field(default=None, ge=0)
    race_name: Annotated[str, Field(max_length=80)] = ""
    race_date: str
    distance_km: RaceDistanceKm
    target_seconds: RaceSeconds
    reference_distance_km: RaceDistanceKm | None = None
    reference_seconds: RaceSeconds | None = None
    reference_temperature_c: Annotated[float, Field(ge=-30, le=50, allow_inf_nan=False)] | None = None
    # SPEC-119: weeks of training including race week; None uses the distance's default.
    plan_weeks: Annotated[int, Field(strict=True, ge=4, le=24)] | None = None

    @field_validator("race_name")
    @classmethod
    def strip_race_name(cls, value: str) -> str:
        return value.strip()

    @field_validator("race_date")
    @classmethod
    def validate_race_date(cls, value: str) -> str:
        try:
            return validate_iso_date(value)
        except ValueError as exc:
            raise ValueError("race_date must be YYYY-MM-DD") from exc

    @field_validator("distance_km", "reference_distance_km")
    @classmethod
    def round_distance(cls, value: float | None) -> float | None:
        return None if value is None else round(value, 4)

    @model_validator(mode="after")
    def validate_paces(self) -> "RaceGoalUpdate":
        if not is_plausible_duration(self.target_seconds, self.distance_km):
            raise ValueError("target_seconds must give a pace between 1:00 and 60:00 per km")
        if (self.reference_distance_km is None) != (self.reference_seconds is None):
            raise ValueError("reference_distance_km and reference_seconds go together")
        if self.reference_seconds is None and self.reference_temperature_c is not None:
            raise ValueError("reference_temperature_c needs a reference result")
        if (self.reference_seconds is not None and self.reference_distance_km is not None
                and not is_plausible_duration(self.reference_seconds, self.reference_distance_km)):
            raise ValueError("reference_seconds must give a pace between 1:00 and 60:00 per km")
        return self


class RaceGoalOut(BaseModel):
    version: int
    race_name: str
    race_date: str
    distance_km: float
    target_seconds: int
    reference_distance_km: float | None
    reference_seconds: int | None
    reference_temperature_c: float | None
    plan_weeks: int | None


class RaceResultCreate(BaseModel):
    """SPEC-155: the official finish time of the goal race, from race day on."""
    model_config = ConfigDict(extra="forbid")
    expected_goal_version: SqliteInteger | None = Field(default=None, ge=0)
    finish_seconds: RaceSeconds


class RaceResultUpdate(BaseModel):
    """SPEC-155: a kept race's official time; None clears it."""
    model_config = ConfigDict(extra="forbid")
    expected_version: SqliteInteger | None = Field(default=None, ge=0)
    finish_seconds: RaceSeconds | None


class RaceResultPlanSummary(BaseModel):
    weeks_total: int
    weeks_done: int
    weeks_partial: int
    weeks_missed: int


class RaceResultOut(RaceGoalOut):
    id: int
    finish_seconds: int | None
    finish_pace: int | None
    target_gap_seconds: int | None
    predicted_seconds: int | None
    predicted_gap_seconds: int | None
    plan: RaceResultPlanSummary


class RaceDayRun(BaseModel):
    km: float
    seconds: int


class CurrentRaceResult(BaseModel):
    race_date: str
    goal_version: int
    recorded: RaceResultOut | None
    race_day_run: RaceDayRun | None


class RaceResultsOut(BaseModel):
    current: CurrentRaceResult | None
    races: list[RaceResultOut]
