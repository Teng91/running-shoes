"""Transactional Strava import orchestration independent of FastAPI."""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, cast
from zoneinfo import ZoneInfo

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend import models
from backend import strava_import as csv_import
from backend.read_models.strava_preview import build_preview, stored_runs
from backend.run_metrics import DEFAULT_ACTIVITY_TYPE
from backend.services.errors import Conflict, Invalid, NotFound
from backend.services.identifiers import allocate_id
from backend.services.mileage import RunDelta, apply_run_mileage_deltas
from backend.services.transactions import write_transaction
from backend.strava_import import date_corrections, duration_backfills, resolve_conflicts


class InvalidShoeMappingError(Invalid):
    """Raised when a mapped shoe is invalid or belongs to another user."""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__("鞋款配對格式錯誤")


class RunQuotaExceededError(Conflict):
    """Raised when an import would exceed the per-user run limit."""

    def __init__(self) -> None:
        super().__init__("匯入後跑步紀錄將超過上限")


class DuplicateImportError(Conflict):
    """Raised when concurrent imports include the same Strava activity."""

    def __init__(self) -> None:
        super().__init__("部分 Strava 活動已存在，請重新預覽")


@dataclass(frozen=True)
class ImportResult:
    imported: int
    skipped_duplicate: int
    skipped_unmapped: int
    skipped_invalid: int
    filtered_out: int
    synced_mileage: float
    total_run_rows: int
    corrected_dates: int = 0
    skipped_deleted: int = 0
    backfilled_durations: int = 0
    linked_manual: int = 0
    skipped_manual_conflict: int = 0

    def as_dict(self) -> dict[str, int | float]:
        return {
            "backfilled_durations": self.backfilled_durations,
            "corrected_dates": self.corrected_dates,
            "imported": self.imported,
            "linked_manual": self.linked_manual,
            "skipped_manual_conflict": self.skipped_manual_conflict,
            "skipped_duplicate": self.skipped_duplicate,
            "skipped_deleted": self.skipped_deleted,
            "skipped_unmapped": self.skipped_unmapped,
            "skipped_invalid": self.skipped_invalid,
            "filtered_out": self.filtered_out,
            "synced_mileage": round(self.synced_mileage, 2),
            "total_run_rows": self.total_run_rows,
        }


def preview(
    db: Session,
    user_id: int,
    rows: list[dict[str, object]],
    invalid: int,
    warnings: list[str],
    outside: Sequence[dict[str, object]] = (),
) -> dict[str, object]:
    return build_preview(db, user_id, rows, invalid, warnings, outside)


def preview_upload(
    db: Session, user_id: int, zone: ZoneInfo, raw: bytes, start_date: str, end_date: str,
    max_rows: int, include_walks_hikes: bool = False,
) -> dict[str, object]:
    """Parse, filter and summarize one uploaded file without HTTP concerns."""
    rows, invalid, warnings = csv_import.parse_csv(raw, max_rows=max_rows, zone=zone)
    rows, outside = csv_import.filter_rows(rows, start_date, end_date)
    rows, walk_count, walk_km = csv_import.split_shoe_only(rows, include_walks_hikes)
    outside_rows = csv_import.split_shoe_only(outside, include_walks_hikes)[0]
    result = preview(db, user_id, rows, invalid, warnings, outside_rows)
    # SPEC-097: hikes and walks in range, and whether this preview includes them.
    result.update({
        "filtered_out": len(outside),
        "walk_hike_count": walk_count,
        "walk_hike_km": walk_km,
        "walk_hike_included": include_walks_hikes,
    })
    if not include_walks_hikes:
        # SPEC-130: rows left out are still rows of the file in range.
        result["total_rows"] = len(rows) + invalid + walk_count
    return result


def import_upload(
    db: Session, user_id: int, zone: ZoneInfo, raw: bytes, mapping: str, start_date: str,
    end_date: str, max_rows: int, max_runs: int, history_limit: int, conflicts: str = "{}",
    include_walks_hikes: bool = False,
) -> dict[str, int | float]:
    """Validate the upload and run the transactional import use case."""
    parsed_mapping = _json_object(mapping, "鞋款配對格式錯誤")
    choices = _json_object(conflicts or "{}", "重複活動的選擇格式錯誤")
    rows, invalid, _warnings = csv_import.parse_csv(raw, max_rows=max_rows, zone=zone)
    normalized_start, normalized_end = csv_import.normalize_date_range(start_date, end_date)
    rows, outside = csv_import.filter_rows(rows, normalized_start, normalized_end)
    rows, walk_count, _walk_km = csv_import.split_shoe_only(rows, include_walks_hikes)
    try:
        result = import_runs(
            db, user_id, rows, parsed_mapping, start_date=normalized_start, end_date=normalized_end,
            invalid=invalid, filtered_out=len(outside), max_runs=max_runs, history_limit=history_limit,
            conflict_choices=choices,
        )
    except csv_import.DuplicateConflictLinkError as exc:
        raise Invalid("同一筆手動紀錄只能連結一個 Strava 活動") from exc
    except csv_import.ConflictChoiceError as exc:
        raise Conflict("重複活動的選擇已過期，請重新預覽") from exc
    except InvalidShoeMappingError as exc:
        if exc.reason == "ownership":
            raise NotFound("鞋款不存在或不屬於目前帳號") from exc
        raise
    response = dict(result.as_dict())
    response["skipped_walk_hike"] = 0 if include_walks_hikes else walk_count
    return response


def _json_object(raw: str, message: str) -> dict[str, Any]:
    try:
        value = json.loads(raw)
    except (TypeError, ValueError, RecursionError) as exc:
        raise Invalid(message) from exc
    if not isinstance(value, dict):
        raise Invalid(message)
    return value


def import_runs(
    db: Session,
    user_id: int,
    rows: list[dict[str, object]],
    mapping: dict[str, Any],
    *,
    start_date: str,
    end_date: str,
    invalid: int,
    filtered_out: int,
    max_runs: int,
    history_limit: int,
    conflict_choices: dict[str, object] | None = None,
) -> ImportResult:
    """Validate, persist, and mileage-sync a user-scoped Strava import.

    SPEC-091: ``conflict_choices`` maps a same-day conflict's Strava ID to "skip", "import"
    or a candidate manual run id; activities without a choice are skipped as before.
    """
    with write_transaction(db, user_id, reason="strava.import"):
        normalized_mapping = _normalize_mapping(db, user_id, mapping)
        stored = stored_runs(db, user_id)
        backfilled = _backfill_durations(db, user_id, duration_backfills(rows, stored.durations))
        corrected = _correct_utc_dates(db, user_id, date_corrections(rows, stored.existing_dates))
        links, conflicts = stored.manual_matches(rows)
        chosen_links, chosen_imports = resolve_conflicts(conflicts, conflict_choices or {}, stored.manual)
        links = links + chosen_links
        linked = _link_manual_runs(db, user_id, links)
        manual_ids = {str(item["strava_id"]) for item in links + conflicts} - chosen_imports
        runs, duplicate_count, unmapped_count, deleted_count = _prepare_runs(
            rows, user_id, normalized_mapping, set(stored.strava) | manual_ids, stored.deleted_ids
        )
        # Linked and conflicting activities were already recorded by hand; history counts
        # them with the Strava-ID duplicates.
        duplicate_count -= len(manual_ids)
        for run in runs:
            run.id = allocate_id(db, "runs")
        current_count = db.query(models.Run).filter(models.Run.user_id == user_id).count()
        if current_count + len(runs) > max_runs:
            raise RunQuotaExceededError

        synced_mileage = apply_run_mileage_deltas(
            db,
            user_id,
            [(run.shoe_id, run.date, run.km, run.activity_type) for run in runs],
            1,
        )
        db.add_all(runs)
        db.add(
            models.StravaImport(
                user_id=user_id,
                start_date=start_date,
                end_date=end_date,
                imported_count=len(runs),
                imported_km=synced_mileage,
                duplicate_count=duplicate_count + len(manual_ids),
                unmapped_count=unmapped_count,
                invalid_count=invalid,
            )
        )
        try:
            db.flush()
            _trim_history(db, user_id, history_limit)
        except IntegrityError as exc:
            raise DuplicateImportError from exc
        return ImportResult(
            imported=len(runs),
            skipped_duplicate=duplicate_count,
            skipped_unmapped=unmapped_count,
            skipped_invalid=invalid,
            filtered_out=filtered_out,
            synced_mileage=synced_mileage,
            total_run_rows=len(rows),
            corrected_dates=corrected,
            skipped_deleted=deleted_count,
            backfilled_durations=backfilled,
            linked_manual=linked,
            skipped_manual_conflict=len(conflicts) - len(chosen_links) - len(chosen_imports),
        )


def _backfill_durations(db: Session, user_id: int, backfills: list[dict[str, object]]) -> int:
    """Fill the moving time of earlier imports; a stored time is never overwritten (SPEC-060)."""
    filled = 0
    for backfill in backfills:
        filled += db.query(models.Run).filter(
            models.Run.user_id == user_id,
            models.Run.strava_id == str(backfill["strava_id"]),
            models.Run.duration_seconds.is_(None),
        ).update(
            {
                models.Run.duration_seconds: int(cast(int, backfill["duration_seconds"])),
                models.Run.version: models.Run.version + 1,
            },
            synchronize_session=False,
        )
    return filled


def _link_manual_runs(db: Session, user_id: int, links: list[dict[str, object]]) -> int:
    """Attach the Strava activity to the hand-entered run it matches (SPEC-062).

    Distance, date and shoe stay as entered, so mileage does not change; a missing moving
    time is filled. The stored Strava ID makes later re-imports recognise the run, and a
    deletion tombstone keeps it from coming back.
    """
    linked = 0
    for link in links:
        values: dict[Any, Any] = {
            models.Run.strava_id: str(link["strava_id"]),
            models.Run.version: models.Run.version + 1,
        }
        if link["duration_seconds"] is not None:
            values[models.Run.duration_seconds] = int(cast(int, link["duration_seconds"]))
        linked += db.query(models.Run).filter(
            models.Run.id == int(cast(int, link["run_id"])),
            models.Run.user_id == user_id,
            models.Run.strava_id.is_(None),
        ).update(values, synchronize_session=False)
    return linked


def _correct_utc_dates(db: Session, user_id: int, corrections: list[dict[str, object]]) -> int:
    """Move runs off the UTC date stored by older imports; mileage follows the month."""
    deltas: list[RunDelta] = []
    for correction in corrections:
        run = db.query(models.Run).filter(
            models.Run.user_id == user_id,
            models.Run.strava_id == str(correction["strava_id"]),
            models.Run.date == str(correction["from_date"]),
        ).first()
        if run is None:
            continue
        shoe_id, km, activity_type = run.shoe_id, float(run.km), run.activity_type
        db.query(models.Run).filter(models.Run.id == run.id, models.Run.user_id == user_id).update(
            {models.Run.date: str(correction["to_date"]), models.Run.version: models.Run.version + 1},
            synchronize_session=False,
        )
        deltas += [(shoe_id, str(correction["from_date"]), -km, activity_type),
                   (shoe_id, str(correction["to_date"]), km, activity_type)]
    apply_run_mileage_deltas(db, user_id, deltas, 1)
    return len(deltas) // 2


def _normalize_mapping(db: Session, user_id: int, mapping: dict[str, Any]) -> dict[str, int | None]:
    shoe_ids = {
        shoe_id
        for (shoe_id,) in db.query(models.Shoe.id)
        .filter(
            models.Shoe.user_id == user_id,
            models.Shoe.is_deleted.is_(False),
        )
        .all()
    }
    normalized: dict[str, int | None] = {}
    for gear, shoe_id in mapping.items():
        if isinstance(shoe_id, bool):
            raise InvalidShoeMappingError("format")
        if shoe_id in (None, "", 0, "0"):
            normalized[str(gear)] = None
            continue
        try:
            shoe_id_int = int(shoe_id)
        except (TypeError, ValueError, OverflowError) as exc:
            raise InvalidShoeMappingError("format") from exc
        if shoe_id_int not in shoe_ids:
            raise InvalidShoeMappingError("ownership")
        normalized[str(gear)] = shoe_id_int
    return normalized


def _prepare_runs(
    rows: list[dict[str, object]],
    user_id: int,
    mapping: dict[str, int | None],
    existing_ids: set[str],
    deleted_ids: set[str],
) -> tuple[list[models.Run], int, int, int]:
    seen: set[str] = set()
    runs: list[models.Run] = []
    duplicate_count = 0
    unmapped_count = 0
    deleted_count = 0
    for row in rows:
        strava_id = str(row["strava_id"])
        if strava_id in existing_ids or strava_id in seen:
            duplicate_count += 1
            continue
        seen.add(strava_id)
        if strava_id in deleted_ids:
            # The user deleted this activity; only history recovery brings it back.
            deleted_count += 1
            continue
        shoe_id = mapping.get(str(row["gear"]))
        if shoe_id is None:
            unmapped_count += 1
            continue
        runs.append(
            models.Run(
                user_id=user_id,
                shoe_id=shoe_id,
                date=str(row["date"]),
                km=float(cast(float | str, row["km"])),
                strava_id=strava_id,
                duration_seconds=cast(int | None, row.get("duration_seconds")),
                activity_type=str(row.get("activity_type") or DEFAULT_ACTIVITY_TYPE),
            )
        )
    return runs, duplicate_count, unmapped_count, deleted_count


def _trim_history(db: Session, user_id: int, history_limit: int) -> None:
    stale_ids = [
        value[0]
        for value in db.query(models.StravaImport.id)
        .filter(
            models.StravaImport.user_id == user_id,
        )
        .order_by(
            models.StravaImport.imported_at.desc(),
            models.StravaImport.id.desc(),
        )
        .offset(history_limit)
        .all()
    ]
    if stale_ids:
        db.query(models.StravaImport).filter(
            models.StravaImport.user_id == user_id,
            models.StravaImport.id.in_(stale_ids),
        ).delete(synchronize_session=False)
