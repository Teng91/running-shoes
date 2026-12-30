"""User-scoped source matching shared by import previews and execution."""

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal

from sqlalchemy.orm import Session

from backend import models
from backend.backup_contract import AccountBackup, BackupImport, BackupRun, backup_fingerprint
from backend.read_models.account_clock import account_today
from backend.run_metrics import counts_toward_training
from backend.services.account_import_changes import ImportChanges, build_changes
from backend.services.errors import Conflict
from backend.services.fingerprints import payload_hash
from backend.services.retention import RACE_RESULTS_PER_USER
from backend.services.run_identity import add_local_tombstones
from backend.settings import Settings

RestoreMode = Literal["merge", "update"]


@dataclass
class ImportPlan:
    user_id: int
    source: str
    mappings: dict[tuple[str, str], int]
    shoes: dict[int, models.Shoe]
    runs: dict[int, models.Run]
    months: dict[tuple[int, int], models.MonthlyMileage]
    reports: dict[tuple[int, int], models.MonthlyReport]
    goal: models.RunningGoal | None
    import_count: int
    run_targets: dict[int, int | None]
    race_goal: models.RaceGoal | None = None
    # SPEC-155: the account's finished races by race day.
    race_results: dict[str, models.RaceResult] = field(default_factory=dict)
    changes: ImportChanges = field(default_factory=ImportChanges)

    def existing(self, entity: str, key: str | int) -> int | None:
        return self.mappings.get((entity, str(key)))


def build_import_plan(db: Session, uid: int, backup: AccountBackup, mode: RestoreMode) -> ImportPlan:
    source = backup.source_id or "legacy:" + backup_fingerprint(backup)
    shoes = {row.id: row for row in db.query(models.Shoe).filter_by(user_id=uid).all()}
    runs = {row.id: row for row in db.query(models.Run).filter_by(user_id=uid).all()}
    imports = db.query(models.StravaImport).filter_by(user_id=uid).all()
    mappings = {(row.entity, row.source_key): row.target_id for row in db.query(models.RestoreMapping).filter_by(user_id=uid, source_id=source).all()}
    if source == db.query(models.User.backup_id).filter_by(id=uid).scalar():
        _map_own_archive(db, uid, mappings, shoes, runs, imports)
    tombstone_strava = {
        strava_id: run_id
        for strava_id, run_id in db.query(models.RunTombstone.strava_id, models.RunTombstone.run_id)
        .filter(models.RunTombstone.user_id == uid, models.RunTombstone.strava_id.isnot(None))
        .all()
        if strava_id is not None
    }
    targets = _run_targets(backup, mappings, runs, mode, tombstone_strava)
    plan = ImportPlan(uid, source, mappings, shoes, runs,
                      {(row.year, row.month): row for row in db.query(models.MonthlyMileage).filter_by(user_id=uid).all()},
                      {(row.year, row.month): row for row in db.query(models.MonthlyReport).filter_by(user_id=uid).all()},
                      db.query(models.RunningGoal).filter_by(user_id=uid).first(), len(imports), targets,
                      db.query(models.RaceGoal).filter_by(user_id=uid).first(),
                      {row.race_date: row for row in db.query(models.RaceResult).filter_by(user_id=uid).all()})
    if mode == "update":
        plan.changes = build_changes(plan, backup)
    return plan


def _map_own_archive(db: Session, uid: int, mappings: dict, shoes: dict, runs: dict, imports: list) -> None:
    """The account's own archive maps every row to itself and keeps local deletions deleted."""
    add_local_tombstones(db, uid, mappings)
    for name, identifiers in (("shoe", shoes), ("run", runs)):
        for identifier in identifiers:
            mappings.setdefault((name, str(identifier)), identifier)
    for (identifier,) in db.query(models.AuditEvent.id).filter_by(user_id=uid).all():
        mappings.setdefault(("history", str(identifier)), identifier)
    for row in imports:
        import_item = BackupImport.model_validate({name: getattr(row, name) for name in BackupImport.model_fields})
        mappings.setdefault(("import", payload_hash(import_item.model_dump(mode="json"))), row.id)


def _run_targets(
    backup: AccountBackup,
    mappings: dict,
    runs: dict,
    mode: RestoreMode,
    tombstone_strava: dict[str, int] | None = None,
) -> dict[int, int | None]:
    """The stored run each source run (or one of its aliases, or its Strava activity) maps to."""
    strava = {row.strava_id: row.id for row in runs.values() if row.strava_id}
    deleted_strava = tombstone_strava or {}
    targets = {}
    claimed: set[int] = set()
    for item in backup.runs:
        candidates = {mappings[("run", str(key))] for key in [item.id, *item.aliases]
                      if ("run", str(key)) in mappings}
        if len(candidates) > 1:
            raise Conflict("跑步來源別名對應不同紀錄，請先核對資料；不會自動合併")
        target = next(iter(candidates), None)
        if target is None and item.strava_id:
            target = strava.get(item.strava_id)
            if target is None:
                target = deleted_strava.get(item.strava_id)
        if mode == "update" and target is not None and target in runs:
            _claim_update_target(item, target, strava, claimed)
        targets[item.id] = target
    return targets


def _claim_update_target(item: Any, target: int, strava: dict, claimed: set[int]) -> None:
    """An update writes each stored run from one source run, and never across Strava activities."""
    if target in claimed:
        raise Conflict("多筆來源跑步對應同一筆 Strava 活動，請先核對資料")
    if item.strava_id and strava.get(item.strava_id, target) != target:
        raise Conflict("Strava 活動已對應其他跑步，請先核對資料")
    claimed.add(target)


def month_key(year: int, month: int) -> str:
    """The source key that maps an archived month to the account's own."""
    return f"{year}-{month}"


def _written_months(plan: ImportPlan, backup: AccountBackup, new_runs: list[BackupRun], mode: RestoreMode) -> set[tuple[int, int]]:
    """The months an import writes. A merge skips archived months it restored before, even when
    deleted since, but a new run still creates its month (TENG-93)."""
    if mode == "update":
        return set(plan.changes.months)
    archived = {(row.year, row.month) for row in backup.monthly_mileages
                if plan.existing("month", month_key(row.year, row.month)) is None}
    return archived | {(int(row.date[:4]), int(row.date[5:7])) for row in new_runs
                       if counts_toward_training(row.activity_type)}


def summarize_import(db: Session, plan: ImportPlan, backup: AccountBackup, config: Settings, mode: RestoreMode) -> dict:
    new_shoes = [s for s in backup.shoes if plan.existing("shoe", str(s.id)) is None]
    new_runs = [row for row in backup.runs if plan.run_targets[row.id] is None]
    active = sum(not row.is_deleted for row in plan.shoes.values())
    owned_shoes = plan.shoes
    matched_shoes = [(item, owned_shoes.get(plan.existing("shoe", str(item.id)) or 0)) for item in backup.shoes]
    if mode == "update":
        active += sum(int(not item.is_deleted) - int(not row.is_deleted) for item, row in matched_shoes if row)
    if active + sum(not row.is_deleted for row in new_shoes) > config.max_shoes_per_user:
        raise Conflict("還原後跑鞋資料會超過上限")
    if len(plan.runs) + len(new_runs) > config.max_runs_per_user:
        raise Conflict("還原後跑步紀錄會超過上限")
    incoming_imports = sum(plan.existing("import", payload_hash(row.model_dump(mode="json"))) is None
                           for row in backup.strava_imports)
    available_imports = max(0, config.max_strava_import_history_per_user - plan.import_count)
    periods = plan.months.keys()
    reports = plan.reports.keys()
    new_race_dates = {row.race_date for row in backup.race_results if row.race_date not in plan.race_results}
    if (mode == "update" and backup.race_goal and plan.race_goal
            and plan.race_goal.race_date != backup.race_goal.race_date
            and date.fromisoformat(plan.race_goal.race_date) <= account_today(db, plan.user_id)
            and plan.race_goal.race_date not in plan.race_results):
        new_race_dates.add(plan.race_goal.race_date)
    new_races = len(new_race_dates)
    if len(plan.race_results) + new_races > RACE_RESULTS_PER_USER:
        raise Conflict("還原後比賽紀錄會超過上限")
    return {"mode": mode, "source_username": backup.username, "exported_at": backup.exported_at.isoformat(),
            "updated_shoes": len(plan.changes.shoes),
            "updated_runs": len(plan.changes.runs),
            "updated_months": sum(period in periods for period in plan.changes.months),
            "updated_reports": len(plan.changes.reports),
            "updated_goal": bool(plan.changes.goal),
            "updated_race_goal": bool(plan.changes.race_goal),
            "updated_race_results": len(plan.changes.race_results),
            "new_race_results": new_races,
            "unchanged_race_results": sum(row.race_date in plan.race_results and row.race_date not in plan.changes.race_results
                                          for row in backup.race_results) if mode == "update" else 0,
            "new_months": len(_written_months(plan, backup, new_runs, mode) - set(periods)),
            "new_reports": sum((row.year, row.month) not in reports for row in backup.monthly_reports),
            "new_goal": bool(backup.running_goal and not plan.goal),
            "new_race_goal": bool(backup.race_goal and not plan.race_goal),
            "unchanged_shoes": sum(row is not None and row.id not in plan.changes.shoes for _, row in matched_shoes) if mode == "update" else 0,
            "unchanged_runs": sum(plan.run_targets[row.id] in plan.runs and plan.run_targets[row.id] not in plan.changes.runs for row in backup.runs) if mode == "update" else 0,
            "unchanged_months": sum((row.year, row.month) in periods and (row.year, row.month) not in plan.changes.months for row in backup.monthly_mileages) if mode == "update" else 0,
            "unchanged_reports": sum((row.year, row.month) in reports and (row.year, row.month) not in plan.changes.reports for row in backup.monthly_reports) if mode == "update" else 0,
            "unchanged_goal": bool(mode == "update" and backup.running_goal and plan.goal and not plan.changes.goal),
            "unchanged_race_goal": bool(mode == "update" and backup.race_goal and plan.race_goal
                                        and not plan.changes.race_goal),
            "preserved_deleted_runs": sum(target is not None and target not in plan.runs for target in plan.run_targets.values()),
            "new_import_summaries": min(incoming_imports, available_imports),
            "skipped_import_summaries": len(backup.strava_imports) - min(incoming_imports, available_imports),
            "new_shoes": len(new_shoes), "new_runs": len(new_runs),
            "skipped_shoes": len(backup.shoes) - len(new_shoes),
            "skipped_runs": len(backup.runs) - len(new_runs),
            "monthly_records": len(backup.monthly_mileages), "reports": len(backup.monthly_reports),
            "history_records": len(backup.history), "legacy": backup.version == 1,
            "policy": "新增並更新同來源鞋款與跑步、檔案內月份調整、目標、目標賽事、比賽紀錄與月報；目標賽事換成別天時，已到比賽日的目標先留在比賽紀錄；同一天的目標修改時，那天的比賽紀錄跟著更新；保留額外資料及已刪除紀錄" if mode == "update"
                      else "合併新增，保留既有鞋款、紀錄、月份調整、目標、目標賽事、比賽紀錄與月報"}

