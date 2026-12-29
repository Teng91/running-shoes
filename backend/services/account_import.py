"""Apply a validated account import plan inside its caller-owned transaction."""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from backend import models
from backend.backup_contract import AccountBackup
from backend.read_models.account_clock import account_today
from backend.read_models.goal_progress import yearly_goal_km
from backend.services.account_import_plan import ImportPlan, month_key
from backend.services.errors import Conflict
from backend.services.fingerprints import payload_hash
from backend.services.identifiers import allocate_id, first_race_goal_version
from backend.services.mileage import RunDelta, apply_run_mileage_deltas
from backend.services.race_results import keep_finished_goal
from backend.settings import Settings


def _naive_utc(value: datetime) -> datetime:
    """SQLite DateTime columns store naive UTC; convert aware instants before writing."""
    return value.astimezone(UTC).replace(tzinfo=None) if value.tzinfo is not None else value


def _utc_epoch(value: datetime) -> float:
    return (value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)).timestamp()


def _update_fields(row: Any, values: dict) -> None:
    if not values:
        return
    for name, value in values.items():
        setattr(row, name, value)
    if hasattr(row, "version"):
        row.version += 1


def _remember(db: Session, plan: ImportPlan, entity: str, key: str | int, target: int) -> None:
    identity = (entity, str(key))
    if identity not in plan.mappings:
        db.add(models.RestoreMapping(user_id=plan.user_id, source_id=plan.source, entity=entity,
                                     source_key=str(key), target_id=target))
        plan.mappings[identity] = target


def execute_import(db: Session, uid: int, backup: AccountBackup, config: Settings, plan: ImportPlan, *, update_existing: bool = False) -> None:
    """Merge (or, with ``update_existing``, update from) one archive; each step keeps the original order."""
    original_periods = set(plan.months)
    shoes = _import_shoes(db, uid, backup, plan, update_existing)
    _import_runs(db, uid, backup, plan, shoes, update_existing)
    if update_existing:
        _apply_month_changes(db, uid, plan)
    _import_months(db, uid, backup, plan, original_periods, update_existing)
    _import_goal(db, uid, backup, plan, update_existing)
    # The archive's finished races first, so a goal kept below never takes an archived race's day.
    _import_race_results(db, uid, backup, plan, update_existing)
    _import_race_goal(db, uid, backup, plan, update_existing)
    _import_reports(db, uid, backup, plan, update_existing)
    _import_strava_history(db, uid, backup, config, plan)
    _import_audit_history(db, uid, backup, plan)
    db.flush()


def _import_shoes(db: Session, uid: int, backup: AccountBackup, plan: ImportPlan, update_existing: bool) -> dict[int, int]:
    """Create unmatched shoes (and update matched ones); returns source shoe ID -> target shoe ID."""
    if update_existing:
        for identifier, values in plan.changes.shoes.items():
            _update_fields(plan.shoes[identifier], values)
    shoes = {}
    for shoe_item in backup.shoes:
        target = plan.existing("shoe", str(shoe_item.id))
        if target is None:
            data = shoe_item.model_dump(exclude={"id", "is_deleted", "nickname"})
            data["mileage"] = plan.changes.new_shoe_mileages[shoe_item.id] if update_existing else shoe_item.baseline_mileage
            shoe_row = models.Shoe(user_id=uid, **data, is_deleted=shoe_item.is_deleted)
            db.add(shoe_row)
            db.flush()
            target = shoe_row.id
        elif update_existing and plan.shoes.get(target) is None:
            raise Conflict("來源鞋款已不存在，無法更新")
        shoes[shoe_item.id] = target
        _remember(db, plan, "shoe", shoe_item.id, target)
    return shoes


def _import_runs(db: Session, uid: int, backup: AccountBackup, plan: ImportPlan, shoes: dict[int, int],
                 update_existing: bool) -> None:
    """Create unmatched runs (and patch matched ones); a merge then adds the new runs' mileage."""
    deltas: list[RunDelta] = []
    db.flush()
    available_shoes = {identifier for (identifier,) in db.query(models.Shoe.id).filter_by(user_id=uid).all()}
    for run_item in backup.runs:
        target = plan.run_targets[run_item.id]
        if target is None:
            shoe_id = shoes[run_item.shoe_id]
            if shoe_id not in available_shoes:
                raise Conflict("來源鞋款已有後續刪除，無法合併跑步紀錄")
            target = _create_run(db, uid, run_item, shoe_id)
            deltas.append((shoe_id, run_item.date, run_item.km, run_item.activity_type))
        elif update_existing and target in plan.runs:
            values = dict(plan.changes.runs.get(target, {}))
            if "shoe_id" in values:
                values["shoe_id"] = shoes[values["shoe_id"]]
            _update_fields(plan.runs[target], values)
            db.flush()
        for source_key in [run_item.id, *run_item.aliases]:
            _remember(db, plan, "run", source_key, target)
    if not update_existing:
        apply_run_mileage_deltas(db, uid, deltas, 1)
        db.expire_all()


def _create_run(db: Session, uid: int, run_item: Any, shoe_id: int) -> int:
    run_row = models.Run(id=allocate_id(db, "runs"), user_id=uid, shoe_id=shoe_id, date=run_item.date, km=run_item.km,
                         strava_id=run_item.strava_id, duration_seconds=run_item.duration_seconds,
                         activity_type=run_item.activity_type)
    db.add(run_row)
    db.flush()
    return run_row.id


def _apply_month_changes(db: Session, uid: int, plan: ImportPlan) -> None:
    """An update writes the projected monthly totals, creating months that do not exist yet."""
    for (year, month), values in plan.changes.months.items():
        row = plan.months.get((year, month))
        if row is None:
            row = models.MonthlyMileage(id=allocate_id(db, "monthly_mileages"), user_id=uid, year=year, month=month,
                                        **values)
            db.add(row)
            plan.months[(year, month)] = row
        else:
            _update_fields(row, values)
    db.flush()


def _import_months(db: Session, uid: int, backup: AccountBackup, plan: ImportPlan,
                   original_periods: set[tuple[int, int]], update_existing: bool) -> None:
    """A merge carries over adjustments for months the account did not have; both modes map each month."""
    for month_item in backup.monthly_mileages:
        key = month_key(month_item.year, month_item.month)
        if plan.existing("month", key) is not None and not update_existing:
            continue
        month_row = db.query(models.MonthlyMileage).filter_by(user_id=uid, year=month_item.year, month=month_item.month).first()
        if not update_existing and (month_item.year, month_item.month) not in original_periods:
            if month_row is None:
                month_row = models.MonthlyMileage(id=allocate_id(db, "monthly_mileages"), user_id=uid, year=month_item.year,
                                                  month=month_item.month, km=0, adjustment_km=0)
                db.add(month_row)
                db.flush()
            month_row.km = round(month_row.km + float(month_item.adjustment_km or 0), 2)
            month_row.adjustment_km = float(month_item.adjustment_km or 0)
        if month_row is None:
            raise Conflict("月份資料不存在，請重試")
        _remember(db, plan, "month", key, month_row.id)


def _import_goal(db: Session, uid: int, backup: AccountBackup, plan: ImportPlan, update_existing: bool) -> None:
    existing_goal = db.query(models.RunningGoal).filter_by(user_id=uid).first()
    if not backup.running_goal or not (update_existing or not existing_goal):
        return
    goal = backup.running_goal
    if existing_goal:
        _update_fields(existing_goal, plan.changes.goal)
    else:
        db.add(models.RunningGoal(user_id=uid, start_year=goal.start_year, monthly_km=goal.monthly_km,
                                  yearly_km=yearly_goal_km(goal.monthly_km), version=1))


def _import_race_goal(db: Session, uid: int, backup: AccountBackup, plan: ImportPlan, update_existing: bool) -> None:
    """SPEC-126: a missing target race is added; only an update overwrites an existing one.

    An update that moves the goal to another day first keeps the goal's race once its day has
    come, as saving the goal does (SPEC-155, SPEC-157); an archived race of that day stays.
    """
    if backup.race_goal is None:
        return
    if plan.race_goal is None:
        db.add(models.RaceGoal(user_id=uid, version=first_race_goal_version(db), **backup.race_goal.model_dump()))
    elif update_existing:
        if "race_date" in plan.changes.race_goal:
            keep_finished_goal(db, plan.race_goal, account_today(db, uid))
        _update_fields(plan.race_goal, plan.changes.race_goal)


def _import_race_results(db: Session, uid: int, backup: AccountBackup, plan: ImportPlan, update_existing: bool) -> None:
    """SPEC-155: a finished race the account lacks is added; only an update overwrites one it keeps.

    An update's patches also hold the race on the goal's day when the goal changes on that day
    and the archive has no race there (SPEC-162).
    """
    for race in backup.race_results:
        if race.race_date not in plan.race_results:
            db.add(models.RaceResult(id=allocate_id(db, "race_results"), user_id=uid, version=1, **race.model_dump()))
    if update_existing:
        for day, patch in plan.changes.race_results.items():
            _update_fields(plan.race_results[day], patch)


def _import_reports(db: Session, uid: int, backup: AccountBackup, plan: ImportPlan, update_existing: bool) -> None:
    """Missing reports are added; an update also patches existing ones and drops their generation state."""
    for report_item in backup.monthly_reports:
        report_row = db.query(models.MonthlyReport).filter_by(user_id=uid, year=report_item.year, month=report_item.month).first()
        if report_row is None:
            data = report_item.model_dump(exclude_none=True)
            for field_name in ("created_at", "updated_at"):
                if isinstance(data.get(field_name), datetime):
                    data[field_name] = _naive_utc(data[field_name])
            db.add(models.MonthlyReport(user_id=uid, **data))
        elif update_existing:
            _update_fields(report_row, plan.changes.reports.get((report_item.year, report_item.month), {}))
        if update_existing:
            db.query(models.ReportGeneration).filter_by(user_id=uid, year=report_item.year, month=report_item.month).delete(synchronize_session=False)


def _import_strava_history(db: Session, uid: int, backup: AccountBackup, config: Settings, plan: ImportPlan) -> None:
    """Newest Strava import records first, up to the account's remaining history quota."""
    import_slots = max(0, config.max_strava_import_history_per_user - db.query(models.StravaImport).filter_by(user_id=uid).count())
    for import_item in sorted(backup.strava_imports, key=lambda row: _utc_epoch(row.imported_at), reverse=True):
        key = payload_hash(import_item.model_dump(mode="json"))
        if plan.existing("import", key) is not None:
            continue
        if import_slots == 0:
            _remember(db, plan, "import", key, 0)  # Explicitly skipped metadata, not a business-row reference.
            continue
        import_slots -= 1
        data = import_item.model_dump()
        data["imported_at"] = _naive_utc(import_item.imported_at)
        import_row = models.StravaImport(user_id=uid, **data)
        db.add(import_row)
        db.flush()
        _remember(db, plan, "import", key, import_row.id)


def _import_audit_history(db: Session, uid: int, backup: AccountBackup, plan: ImportPlan) -> None:
    for history_item in backup.history:
        if plan.existing("history", str(history_item.id)) is None:
            history_row = models.AuditEvent(user_id=uid, **history_item.model_dump(exclude={"id", "imported"}), imported=True)
            db.add(history_row)
            db.flush()
            _remember(db, plan, "history", history_item.id, history_row.id)
