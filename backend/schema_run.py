"""Run API schemas."""

from datetime import datetime
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    computed_field,
    field_serializer,
    field_validator,
    model_validator,
)

from backend.run_metrics import is_plausible_duration, max_pace_seconds_per_km, pace_seconds_per_km
from backend.schema_common import (
    ActivityType,
    NonNegativeFiniteKm,
    PositiveFiniteKm,
    RunDurationSeconds,
    SqliteInteger,
    reject_explicit_nulls,
    round_two_decimals,
    serialize_utc_timestamp,
    validate_completed_run_date,
    validate_iso_date,
)

# ── Run Log Schemas ────────────────────────────────────

def _validate_run_pace(duration_seconds: int | None, km: float | None, activity_type: str | None) -> None:
    if duration_seconds is not None and km is not None and not is_plausible_duration(
        duration_seconds, km, activity_type
    ):
        limit = max_pace_seconds_per_km(activity_type) // 60
        raise ValueError(f"duration_seconds must give a pace between 1:00 and {limit}:00 per km")


class RunBase(BaseModel):
    date: str
    km: PositiveFiniteKm
    shoe_id: SqliteInteger = Field(gt=0)
    # Optional moving time (SPEC-060); pace is derived, never accepted from clients.
    duration_seconds: RunDurationSeconds | None = None
    # SPEC-096: which statistics the run counts toward; shoes always count it.
    activity_type: ActivityType = "road"

    @field_validator("date")
    @classmethod
    def validate_date(cls, value: str) -> str:
        return validate_iso_date(value)

    @field_validator("km")
    @classmethod
    def normalize_km(cls, value: float) -> float:
        value = round_two_decimals(value)
        if value < 0.01:
            raise ValueError("km must be at least 0.01")
        return value

    @model_validator(mode="after")
    def validate_pace(self):
        _validate_run_pace(self.duration_seconds, self.km, self.activity_type)
        return self


class RunCreate(RunBase):
    @field_validator("date")
    @classmethod
    def validate_completed_date(cls, value: str) -> str:
        return validate_completed_run_date(value)


class RunUpdate(BaseModel):
    expected_version: SqliteInteger | None = Field(default=None, ge=0)
    date: str | None = None
    km: PositiveFiniteKm | None = None
    shoe_id: SqliteInteger | None = Field(default=None, gt=0)
    # Unlike the other fields, an explicit null clears the stored moving time.
    duration_seconds: RunDurationSeconds | None = None
    activity_type: ActivityType | None = None

    @field_validator("date")
    @classmethod
    def validate_date(cls, value: str) -> str:
        return validate_completed_run_date(value)

    @field_validator("km")
    @classmethod
    def validate_km(cls, value: float) -> float:
        value = round_two_decimals(value)
        if value < 0.01:
            raise ValueError("km must be at least 0.01")
        return value

    @model_validator(mode="before")
    @classmethod
    def reject_explicit_nulls(cls, value):
        # A null version used to reach SQL as `version IS NULL` and always
        # failed as a misleading 409; reject it like shoe and month updates.
        # duration_seconds is the exception: null clears the moving time.
        if isinstance(value, dict) and "duration_seconds" in value:
            reject_explicit_nulls({k: v for k, v in value.items() if k != "duration_seconds"}, "run")
            return value
        return reject_explicit_nulls(value, "run")

    @model_validator(mode="after")
    def validate_pace(self):
        # Without a submitted type the stored one is unknown here: allow the loosest bound
        # and let update_run check the effective type (SPEC-139).
        _validate_run_pace(self.duration_seconds, self.km, self.activity_type or "hike")
        return self


class RunOut(RunBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    user_id: int
    version: int = 0
    strava_id: str | None = None
    # Stored rows are trusted: a moving time kept across a distance edit still serializes.
    duration_seconds: int | None = None

    @model_validator(mode="after")
    def validate_pace(self):
        return self

    @computed_field  # type: ignore[prop-decorator]
    @property
    def pace_seconds_per_km(self) -> int | None:
        return pace_seconds_per_km(self.duration_seconds, self.km)


class StravaImportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    imported_at: datetime
    start_date: str
    end_date: str
    imported_count: int
    imported_km: NonNegativeFiniteKm
    duplicate_count: int
    unmapped_count: int
    invalid_count: int
    # SPEC-170: the last Strava run on or before end_date; None when there is none.
    latest_run_date: str | None

    @field_serializer("imported_at")
    def serialize_imported_at(self, value: datetime) -> str:
        return serialize_utc_timestamp(value)


MutationKind = Literal["run.create", "run.update", "run.delete", "shoe.create", "shoe.update", "shoe.delete",
                       "monthly.create", "monthly.update", "monthly.delete", "goal.update", "history.restore"]


class MutationCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operation_id: str = Field(min_length=16, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$")
    kind: MutationKind
    entity_id: SqliteInteger | None = Field(default=None, gt=0)
    expected_version: SqliteInteger | None = Field(default=None, ge=0)
    payload: dict = Field(default_factory=dict)

    @model_validator(mode="after")
    def require_identity_and_version(self):
        if self.kind.endswith((".update", ".delete")) and self.expected_version is None:
            raise ValueError("更新與刪除必須提供 expected_version")
        if self.kind not in {"run.create", "shoe.create", "monthly.create", "goal.update"} and self.entity_id is None:
            raise ValueError("此操作必須提供 entity_id")
        return self


class RestoreApply(BaseModel):
    """Request body for applying a previously validated account restore preview."""

    token: str = Field(min_length=36, max_length=36)
