"""User-scoped CSV matching preview, independent of transport."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import cast

from sqlalchemy.orm import Session

from backend import models
from backend.read_models.shoe_matching import shoe_label
from backend.rounding import round_metric
from backend.strava_import import (
    ManualRun,
    date_corrections,
    duration_backfills,
    manual_matches,
    normalize_gear,
)


@dataclass(frozen=True)
class StoredRuns:
    """The user's runs a Strava CSV is matched against (shared by preview and import)."""

    strava: dict[str, tuple[str, int | None, float, str | None]]
    manual: list[ManualRun]
    deleted_ids: set[str]

    @property
    def existing_dates(self) -> dict[str, str]:
        return {strava_id: run[0] for strava_id, run in self.strava.items()}

    @property
    def durations(self) -> dict[str, tuple[int | None, float, str | None]]:
        return {strava_id: (run[1], run[2], run[3]) for strava_id, run in self.strava.items()}

    def manual_matches(
        self, rows: list[dict[str, object]]
    ) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
        return manual_matches(rows, self.manual, set(self.strava) | self.deleted_ids)


def deleted_strava_ids(db: Session, user_id: int) -> set[str]:
    """Strava activities this account deleted; a CSV re-import must not recreate them."""
    rows = db.query(models.RunTombstone.strava_id).filter(
        models.RunTombstone.user_id == user_id, models.RunTombstone.strava_id.isnot(None),
    )
    return {strava_id for (strava_id,) in rows if strava_id}


def stored_runs(db: Session, user_id: int) -> StoredRuns:
    strava: dict[str, tuple[str, int | None, float, str | None]] = {}
    manual: list[ManualRun] = []
    for row in db.query(
        models.Run.id, models.Run.strava_id, models.Run.date, models.Run.duration_seconds, models.Run.km,
        models.Run.activity_type,
    ).filter(models.Run.user_id == user_id):
        if row.strava_id is None:
            manual.append((row.id, row.date, float(row.km), row.duration_seconds, row.activity_type))
        else:
            strava[row.strava_id] = (row.date, row.duration_seconds, float(row.km), row.activity_type)
    return StoredRuns(strava, manual, deleted_strava_ids(db, user_id))


def _new_outside(stored: StoredRuns, outside: list[dict[str, object]]) -> dict[str, object]:
    """SPEC-170: activities the account does not have yet that the date range leaves out.

    A run between an export and its import is in neither that file nor the next default range,
    so the preview says so instead of dropping it silently.
    """
    links, conflicts = stored.manual_matches(outside)
    known = set(stored.strava) | stored.deleted_ids | {str(item["strava_id"]) for item in links + conflicts}
    days = {strava_id: str(row["date"]) for row in outside if (strava_id := str(row["strava_id"])) not in known}
    return {
        "outside_new_count": len(days),
        "outside_new_first_date": min(days.values(), default=None),
        "outside_new_last_date": max(days.values(), default=None),
    }


def _gear_groups(
    rows: list[dict[str, object]],
    conflicts: list[dict[str, object]],
    existing_ids: set[str],
    deleted_ids: set[str],
    manual_ids: set[str],
    shoes: list[models.Shoe],
) -> tuple[list[dict[str, object]], int, int, float]:
    """Group importable activities and manual conflicts by gear."""
    shoes_by_key: dict[str, list[models.Shoe]] = {}
    for shoe in shoes:
        key = normalize_gear(f"{shoe.brand} {shoe.model}")
        if key:
            shoes_by_key.setdefault(key, []).append(shoe)

    groups: dict[str, dict[str, object]] = {}
    seen: set[str] = set()
    duplicate_count = deleted_count = 0
    importable_km = 0.0
    for row in rows:
        strava_id = str(row["strava_id"])
        if strava_id in existing_ids or strava_id in seen:
            duplicate_count += 1
            continue
        seen.add(strava_id)
        if strava_id in deleted_ids:
            deleted_count += 1
            continue
        if strava_id in manual_ids:
            continue
        km = float(cast(float, row["km"]))
        importable_km += km
        gear = str(row["gear"])
        group = groups.setdefault(gear, {"gear": gear, "count": 0, "km": 0.0, "first_date": str(row["date"])})
        group["first_date"] = min(str(group["first_date"]), str(row["date"]))
        group["count"] = int(cast(int, group["count"])) + 1
        group["km"] = round_metric(float(cast(float, group["km"])) + km, 2)

    # SPEC-092: a conflict the user imports needs a shoe, so its gear always gets a group.
    for conflict in conflicts:
        gear = str(conflict["gear"])
        group = groups.setdefault(gear, {"gear": gear, "count": 0, "km": 0.0, "first_date": str(conflict["date"])})
        group["first_date"] = min(str(group["first_date"]), str(conflict["date"]))
        group["conflict_count"] = int(cast(int, group.get("conflict_count", 0))) + 1

    for group in groups.values():
        group.setdefault("conflict_count", 0)
        candidates = shoes_by_key.get(normalize_gear(str(group["gear"])), [])
        suggested = candidates[0] if len(candidates) == 1 else None
        group["suggested_shoe_id"] = suggested.id if suggested else None
        group["shoe_name"] = f"{suggested.brand} {suggested.model}" if suggested else None
        group["ambiguous_match"] = len(candidates) > 1
    return sorted(groups.values(), key=lambda group: str(group["gear"])), duplicate_count, deleted_count, importable_km


def _conflict_candidates(db: Session, user_id: int, conflicts: list[dict[str, object]]) -> dict[int, dict[str, object]]:
    candidate_ids = {run_id for item in conflicts for run_id in cast(list[int], item["candidate_run_ids"])}
    if not candidate_ids:
        return {}
    return {
        row.id: {
            "run_id": row.id,
            "km": float(row.km),
            "duration_seconds": row.duration_seconds,
            "shoe_name": shoe_label(row.brand, row.model, deleted=row.is_deleted) if row.brand else None,
        }
        for row in db.query(
            models.Run.id, models.Run.km, models.Run.duration_seconds,
            models.Shoe.brand, models.Shoe.model, models.Shoe.is_deleted,
        )
        .outerjoin(models.Shoe, (models.Shoe.id == models.Run.shoe_id) & (models.Shoe.user_id == user_id))
        .filter(models.Run.user_id == user_id, models.Run.id.in_(candidate_ids))
    }


def build_preview(
    db: Session,
    user_id: int,
    rows: list[dict[str, object]],
    invalid: int,
    warnings: list[str],
    outside: Sequence[dict[str, object]] = (),
) -> dict[str, object]:
    """What importing `rows` would do; `outside` are the file's rows outside the date range."""
    stored = stored_runs(db, user_id)
    existing_dates = stored.existing_dates
    backfills = duration_backfills(rows, stored.durations)
    existing_ids = set(existing_dates)
    deleted_ids = stored.deleted_ids
    links, conflicts = stored.manual_matches(rows)
    manual_ids = {str(item["strava_id"]) for item in links + conflicts}
    shoes = (
        db.query(models.Shoe)
        .filter(
            models.Shoe.user_id == user_id,
            models.Shoe.is_deleted.is_(False),
        )
        .all()
    )
    groups, duplicate_count, deleted_count, importable_km = _gear_groups(
        rows, conflicts, existing_ids, deleted_ids, manual_ids, shoes
    )
    corrections = date_corrections(rows, existing_dates)
    conflict_candidates = _conflict_candidates(db, user_id, conflicts)
    return {
        "total_rows": len(rows) + invalid,
        "run_count": len(rows),
        "importable_count": len(rows) - duplicate_count - deleted_count - len(manual_ids),
        "importable_km": round_metric(importable_km, 2),
        "duplicate_count": duplicate_count,
        "deleted_count": deleted_count,
        "date_correction_count": len(corrections),
        "date_correction_samples": corrections[:5],
        "duration_backfill_count": len(backfills),
        # SPEC-062: activities already entered by hand are linked, never imported twice.
        "manual_link_count": len(links),
        "manual_link_duration_count": sum(link["duration_seconds"] is not None for link in links),
        "manual_conflict_count": len(conflicts),
        "manual_conflict_samples": [
            {key: conflict[key] for key in ("strava_id", "date", "km")} for conflict in conflicts[:5]
        ],
        # SPEC-091: the user picks skip, link or import for each conflict.
        "manual_conflicts": [
            {"strava_id": conflict["strava_id"], "date": conflict["date"], "km": conflict["km"],
             "duration_seconds": conflict["duration_seconds"], "gear": conflict["gear"],
             "candidates": [conflict_candidates[run_id] for run_id in cast(list[int], conflict["candidate_run_ids"])
                            if run_id in conflict_candidates]}
            for conflict in conflicts
        ],
        "invalid_count": invalid,
        **_new_outside(stored, list(outside)),
        "gear_groups": groups,
        "warnings": warnings,
    }
