"""Bounded, credential-free account archive contract (v1 through v7)."""

import json
import math
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from backend import models, schemas
from backend.clock import latest_today
from backend.errors import Invalid
from backend.fingerprints import payload_hash
from backend.retention import (
    AUDIT_EVENTS_PER_USER,
    IMPORTED_AUDIT_EVENTS_PER_USER,
    RACE_RESULTS_PER_USER,
)
from backend.rounding import round_metric
from backend.run_metrics import DEFAULT_ACTIVITY_TYPE, counts_toward_training, is_plausible_duration
from backend.settings import megabytes_label

MAX_RUN_ALIASES = 50_000
# A typed total is at most 1,000,000 km, but runs keep adding to it, so a stored one may be larger.
# The archive still has a bound: beyond it a number no longer rounds to two decimals.
MAX_ARCHIVED_TOTAL_KM = 1_000_000_000
# Parsing a preview holds roughly ten times the file size in memory, and production
# runs on 256 MB machines. A full real account (quota runs, all retained history and
# ten years of monthly reports) exports at about 7 MB, so 10 MiB still fits every account.
MAX_BACKUP_BYTES = 10 * 1024 * 1024
ARCHIVE_LIMITS = {"shoes": 5000,
                  # Twice the default MAX_RUNS_PER_USER (5,000).
                  "runs": 10_000,
                  "monthly_mileages": 2412, "monthly_reports": 2412, "strava_imports": 1000,
                  "race_results": RACE_RESULTS_PER_USER,
                  # Retention never keeps more local plus imported events per account.
                  "history": AUDIT_EVENTS_PER_USER + IMPORTED_AUDIT_EVENTS_PER_USER}


class BackupShoe(schemas.ShoeCreate):
    model_config = ConfigDict(extra="forbid")
    id: schemas.SqliteInteger = Field(gt=0)
    # Shoes had a nickname until schema 17 (SPEC-183). Older archives still carry it and v1
    # fingerprints cover it, so it is read, but no shoe stores it and new archives leave it out.
    nickname: str = Field(default="", max_length=80)
    mileage: float = Field(default=0, ge=0, le=MAX_ARCHIVED_TOTAL_KM, allow_inf_nan=False)
    baseline_mileage: float | None = Field(default=None, ge=0, le=MAX_ARCHIVED_TOTAL_KM, allow_inf_nan=False)
    is_deleted: bool = False


class BackupRun(schemas.RunCreate):
    model_config = ConfigDict(extra="forbid")
    id: schemas.SqliteInteger = Field(gt=0)
    strava_id: str | None = Field(default=None, max_length=128)
    aliases: list[Annotated[schemas.SqliteInteger, Field(gt=0, strict=True)]] = Field(default_factory=list, max_length=MAX_RUN_ALIASES)

    @field_validator("strava_id")
    @classmethod
    def reject_blank_strava_id(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("strava_id must not be blank")
        return value

    @model_validator(mode="after")
    def validate_pace(self):
        # Archived rows are stored data: a moving time kept across a distance
        # edit is restored as-is, so only the duration range is checked.
        return self


class BackupMonth(schemas.MonthlyMileageCreate):
    model_config = ConfigDict(extra="forbid")
    km: float = Field(default=0, ge=0, le=MAX_ARCHIVED_TOTAL_KM, allow_inf_nan=False)
    adjustment_km: float | None = Field(default=None, ge=0, le=MAX_ARCHIVED_TOTAL_KM, allow_inf_nan=False)

    @field_validator("km")
    @classmethod
    def validate_km_limit(cls, value: float) -> float:
        # Replaces the parent's check of the same name: that limit is for one typed month, and a
        # stored month also holds its runs.
        return round_metric(value, 2)


class BackupGoal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start_year: schemas.ReasonableYear
    monthly_km: float = Field(gt=0, le=100_000, allow_inf_nan=False)
    yearly_km: float = Field(gt=0, le=1_200_000, allow_inf_nan=False)

    @field_validator("monthly_km", "yearly_km")
    @classmethod
    def normalize_goal_km(cls, value: float) -> float:
        rounded = round_metric(value, 2)
        if rounded < 0.01:
            raise ValueError("goal km must be at least 0.01")
        return rounded


class BackupRaceGoal(schemas.RaceGoalUpdate):
    """SPEC-126: the target race as `PUT /api/race-goal` accepts it, without the write version."""
    model_config = ConfigDict(extra="forbid")
    expected_version: None = Field(default=None, exclude=True)


# The stored race goal columns an archive carries (SPEC-126), the same list as the tables (SPEC-157).
RACE_GOAL_FIELDS = models.RACE_GOAL_COLUMNS


class BackupRaceResult(BackupRaceGoal):
    """SPEC-155: a finished race, its goal as it was and the official time if recorded."""
    finish_seconds: schemas.RaceSeconds | None = None

    @model_validator(mode="after")
    def validate_finish(self) -> "BackupRaceResult":
        if self.race_date > latest_today().isoformat():
            raise ValueError("race_date must not be in the future")
        if self.finish_seconds is not None and not is_plausible_duration(self.finish_seconds, self.distance_km):
            raise ValueError("finish_seconds must give a pace between 1:00 and 60:00 per km")
        return self


# The stored race result columns an archive carries (SPEC-155).
RACE_RESULT_FIELDS = (*RACE_GOAL_FIELDS, "finish_seconds")


class BackupReport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    year: schemas.ReasonableYear
    month: schemas.CalendarMonth
    content_md: str = Field(max_length=100_000)
    model: str = Field(max_length=200)
    stats_json: dict
    created_at: datetime | None = None
    updated_at: datetime | None = None


class BackupImport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    imported_at: datetime
    start_date: str = Field(max_length=10)
    end_date: str = Field(max_length=10)
    imported_count: int = Field(ge=0, le=50_000)
    imported_km: float = Field(ge=0, le=50_000_000, allow_inf_nan=False)
    duplicate_count: int = Field(ge=0, le=50_000)
    unmapped_count: int = Field(ge=0, le=50_000)
    invalid_count: int = Field(ge=0, le=50_000)


class BackupHistory(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: schemas.SqliteInteger = Field(gt=0)
    operation_id: str = Field(max_length=128)
    reason: str = Field(max_length=40)
    entity: Literal["shoes", "runs", "monthly_mileages", "running_goals"]
    entity_id: schemas.SqliteInteger = Field(gt=0)
    action: Literal["insert", "update", "delete"]
    before_json: dict | None
    after_json: dict | None
    created_at: str = Field(max_length=40)
    restored: bool = False
    imported: bool = False


class AccountBackup(BaseModel):
    model_config = ConfigDict(extra="forbid")
    format: Literal["running-shoes-account-backup"]
    version: Literal[1, 2, 3, 4, 5, 6, 7]
    source_id: str | None = Field(default=None, min_length=16, max_length=80, pattern=r"^[A-Za-z0-9._:-]+$")
    exported_at: datetime
    username: str = Field(max_length=50)
    shoes: list[BackupShoe] = Field(max_length=ARCHIVE_LIMITS["shoes"])
    runs: list[BackupRun] = Field(max_length=ARCHIVE_LIMITS["runs"])
    monthly_mileages: list[BackupMonth] = Field(max_length=ARCHIVE_LIMITS["monthly_mileages"])
    running_goal: BackupGoal | None = None
    race_goal: BackupRaceGoal | None = None
    race_results: list[BackupRaceResult] = Field(default_factory=list, max_length=ARCHIVE_LIMITS["race_results"])
    monthly_reports: list[BackupReport] = Field(default_factory=list, max_length=ARCHIVE_LIMITS["monthly_reports"])
    strava_imports: list[BackupImport] = Field(default_factory=list, max_length=ARCHIVE_LIMITS["strava_imports"])
    history: list[BackupHistory] = Field(default_factory=list, max_length=ARCHIVE_LIMITS["history"])

    @model_validator(mode="after")
    def validate_graph(self):
        """Identities, version features, references and totals must agree before anything is merged."""
        if self.version >= 2 and not self.source_id:
            raise ValueError("備份 v2 以上缺少 source_id")
        self._check_unique_keys()
        self._check_run_features()
        self._check_run_aliases()
        self._check_run_references()
        by_shoe, by_month = self._logged_totals()
        self._reconcile_shoes(by_shoe)
        self._reconcile_months(by_month)
        return self

    def _check_unique_keys(self) -> None:
        collections: list[tuple[list[Any], Any]] = [(self.shoes, lambda row: row.id), (self.runs, lambda row: row.id),
                            (self.monthly_mileages, lambda row: (row.year, row.month)),
                            (self.monthly_reports, lambda row: (row.year, row.month)),
                            (self.race_results, lambda row: row.race_date),
                            (self.history, lambda row: row.id)]
        for items, keys in collections:
            values = [keys(row) for row in items]
            if len(values) != len(set(values)):
                raise ValueError("備份含有重複識別碼或月份")

    def _check_run_features(self) -> None:
        """Aliases need v3, moving time v4, activity types v5, the target race v6 and finished races v7."""
        alias_count = sum(len(row.aliases) for row in self.runs)
        if alias_count > MAX_RUN_ALIASES or (self.version < 3 and alias_count):
            raise ValueError("跑步來源別名版本或容量不正確")
        if self.version < 4 and any(row.duration_seconds is not None for row in self.runs):
            raise ValueError("跑步時間只能出現在 v4 以上備份")
        if self.version < 5 and any(row.activity_type != DEFAULT_ACTIVITY_TYPE for row in self.runs):
            raise ValueError("運動類型只能出現在 v5 以上備份")
        if self.version < 6 and self.race_goal is not None:
            raise ValueError("目標賽事只能出現在 v6 以上備份")
        if self.version < 7 and self.race_results:
            raise ValueError("比賽紀錄只能出現在 v7 備份")

    def _check_run_aliases(self) -> None:
        identities = {row.id for row in self.runs}
        for row in self.runs:
            for alias in row.aliases:
                if alias in identities:
                    raise ValueError("跑步來源別名重複或指向不同紀錄")
                identities.add(alias)

    def _check_run_references(self) -> None:
        shoe_ids = {row.id for row in self.shoes}
        strava_ids = [row.strava_id for row in self.runs if row.strava_id]
        if len(strava_ids) != len(set(strava_ids)) or any(row.shoe_id not in shoe_ids for row in self.runs):
            raise ValueError("跑步鞋款參照或 Strava 識別碼不正確")

    def _logged_totals(self) -> tuple[dict[int, float], dict[tuple[int, int], float]]:
        by_shoe: dict[int, float] = {}
        by_month: dict[tuple[int, int], float] = {}
        for run in self.runs:
            by_shoe[run.shoe_id] = by_shoe.get(run.shoe_id, 0) + run.km
            if counts_toward_training(run.activity_type):
                # SPEC-096: hikes wear the shoe but are not monthly volume.
                period = (int(run.date[:4]), int(run.date[5:7]))
                by_month[period] = by_month.get(period, 0) + run.km
        return by_shoe, by_month

    def _reconcile_shoes(self, by_shoe: dict[int, float]) -> None:
        for shoe in self.shoes:
            logged = round_metric(by_shoe.get(shoe.id, 0))
            baseline = shoe.mileage - logged if shoe.baseline_mileage is None else shoe.baseline_mileage
            if baseline < -0.005 or abs(baseline + logged - shoe.mileage) > 0.011:
                raise ValueError("鞋款總里程與歷史調整／日誌不一致")
            shoe.baseline_mileage = round_metric(max(0, baseline))

    def _reconcile_months(self, by_month: dict[tuple[int, int], float]) -> None:
        for month in self.monthly_mileages:
            logged = round_metric(by_month.get((month.year, month.month), 0))
            adjustment = month.km - logged if month.adjustment_km is None else month.adjustment_km
            if adjustment < -0.005 or abs(adjustment + logged - month.km) > 0.011:
                raise ValueError("月跑量與歷史調整／日誌不一致")
            month.adjustment_km = round_metric(max(0, adjustment))


def parse_backup(raw: bytes) -> AccountBackup:
    if len(raw) > MAX_BACKUP_BYTES:
        raise Invalid(f"備份不可超過 {megabytes_label(MAX_BACKUP_BYTES)}")
    try:
        value = json.loads(raw)
        _check_json(value)
        return AccountBackup.model_validate(value)
    except (ValueError, TypeError, RecursionError, ValidationError) as exc:
        # Never echo arbitrary uploaded content or credentials in error messages.
        raise Invalid("備份格式、數值、日期或資料參照不正確") from exc


def _check_json(value, depth=0):
    if depth > 24:
        raise ValueError("nested backup")
    if isinstance(value, dict):
        for key, child in value.items():
            if str(key).casefold() in {"password", "hashed_password", "secret_key", "api_key", "access_token", "token_version", "user_id"}:
                raise ValueError("credentials or user scope in backup")
            _check_text(key)
            _check_json(child, depth + 1)
    elif isinstance(value, list):
        for child in value:
            _check_json(child, depth + 1)
    elif isinstance(value, str):
        _check_text(value)
    elif isinstance(value, float) and not math.isfinite(value):
        raise ValueError("nonfinite number")


def _check_text(value: str) -> None:
    """Bound a key or text and refuse unpaired surrogates such as "\\ud800", which free-form dicts let
    through and the stored preview cannot hold; UnicodeEncodeError is a ValueError (TENG-93)."""
    if len(value) > 100_000:
        raise ValueError("oversized string")
    value.encode("utf-8")


def backup_fingerprint(backup: AccountBackup) -> str:
    payload = backup.model_dump(mode="json")
    if backup.version < 6:
        # Archives before SPEC-126 have no target race; keep their fingerprints stable.
        payload.pop("race_goal", None)
    if backup.version < 7:
        # Nor finished races before SPEC-155.
        payload.pop("race_results", None)
    for run in payload["runs"]:
        if backup.version < 3:
            run.pop("aliases", None)
        if backup.version < 4:
            # Keep pre-SPEC-060 fingerprints stable for previews and receipts.
            run.pop("duration_seconds", None)
        if backup.version < 5:
            # Every pre-SPEC-096 run is a road run; keep those fingerprints stable.
            run.pop("activity_type", None)
    return payload_hash(payload)


def _export_error() -> Invalid:
    return Invalid("帳號資料超過 JSON 備份容量或不符合匯入格式，未產生下載檔。可取消包含異動歷史後再下載；若仍超限，請使用管理員完整資料庫備份。")


class ArchiveBudget:
    """Bound rows accumulated for export before constructing the final envelope."""

    def __init__(self) -> None:
        self.bytes = 0

    def add(self, value: Any) -> None:
        try:
            self.bytes += len(json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8"))
        except (ValueError, TypeError, RecursionError) as exc:
            raise _export_error() from exc
        # This lower bound excludes envelope/array overhead; final validation checks
        # the exact wire size. It never rejects an otherwise valid boundary file.
        if self.bytes > MAX_BACKUP_BYTES:
            raise _export_error()


def validate_export(payload: dict) -> None:
    """Accept only archives the same import contract can consume, without truncation."""
    try:
        # Match JSONResponse's UTF-8 wire encoding, including compact separators.
        raw = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
        parse_backup(raw)
    except (Invalid, ValueError, TypeError, RecursionError) as exc:
        raise _export_error() from exc
