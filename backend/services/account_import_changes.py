"""Field patches and projected totals shared by account preview and execution."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

from backend import models
from backend.backup_contract import AccountBackup
from backend.clock import naive_utc
from backend.race_result_rules import goal_edit_patch
from backend.read_models.goal_progress import yearly_goal_km
from backend.rounding import round_metric
from backend.run_metrics import counts_toward_training

# A run after the import: (shoe key, date, km, activity type). A shoe key is ('existing', target ID)
# or ('source', archive ID): new source shoe IDs occupy a separate namespace until execution allocates IDs.
ShoeKey = tuple[str, int]
FinalRun = tuple[ShoeKey, str, float, str]


@dataclass
class ImportChanges:
    shoes: dict[int, dict[str, Any]] = field(default_factory=dict)
    runs: dict[int, dict[str, Any]] = field(default_factory=dict)
    months: dict[tuple[int, int], dict[str, Any]] = field(default_factory=dict)
    reports: dict[tuple[int, int], dict[str, Any]] = field(default_factory=dict)
    goal: dict[str, Any] = field(default_factory=dict)
    race_goal: dict[str, Any] = field(default_factory=dict)
    race_results: dict[str, dict[str, Any]] = field(default_factory=dict)
    new_shoe_mileages: dict[int, float] = field(default_factory=dict)


class ImportTargets(Protocol):
    """The account rows an import plan matched; ``account_import_plan.ImportPlan`` provides them.

    Declared here so this module needs nothing from the plan module, which imports it.
    """

    shoes: dict[int, models.Shoe]
    runs: dict[int, models.Run]
    months: dict[tuple[int, int], models.MonthlyMileage]
    reports: dict[tuple[int, int], models.MonthlyReport]
    goal: models.RunningGoal | None
    race_goal: models.RaceGoal | None
    race_results: dict[str, models.RaceResult]
    run_targets: dict[int, int | None]

    def existing(self, entity: str, key: str | int) -> int | None: ...


def changed_fields(row: Any, values: dict[str, Any]) -> dict[str, Any]:
    def comparable(name, value):
        if name in {"mileage", "baseline_mileage", "km", "adjustment_km", "monthly_km", "yearly_km", "expected_mileage"} and isinstance(value, (int, float)):
            return round_metric(value, 2)
        if isinstance(value, datetime):
            return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
        return value
    return {name: value for name, value in values.items() if comparable(name, getattr(row, name)) != comparable(name, value)}


def build_changes(plan: ImportTargets, backup: AccountBackup) -> ImportChanges:
    """Every field an update would write, with shoe and month totals projected from the final runs."""
    changes = ImportChanges()
    final_runs = _run_changes(plan, backup, changes)
    by_shoe, by_month = _projected_totals(final_runs)
    _shoe_changes(plan, backup, by_shoe, changes)
    _month_changes(plan, backup, by_month, changes)
    _goal_changes(plan, backup, changes)
    _race_changes(plan, backup, changes)
    _report_changes(plan, backup, changes)
    return changes


def _goal_changes(plan: ImportTargets, backup: AccountBackup, changes: ImportChanges) -> None:
    if backup.running_goal and plan.goal:
        goal = backup.running_goal
        changes.goal = changed_fields(plan.goal, {'start_year': goal.start_year, 'monthly_km': goal.monthly_km,
                                                  'yearly_km': yearly_goal_km(goal.monthly_km)})


def _race_changes(plan: ImportTargets, backup: AccountBackup, changes: ImportChanges) -> None:
    """Archived races first, then the race goal, whose same-day edit reaches a race the archive lacks."""
    for race in backup.race_results:
        if race.race_date in plan.race_results:
            patch = changed_fields(plan.race_results[race.race_date], race.model_dump())
            if patch:
                changes.race_results[race.race_date] = patch
    if backup.race_goal and plan.race_goal:
        changes.race_goal = changed_fields(plan.race_goal, backup.race_goal.model_dump())
        _follow_goal_edit(plan, plan.race_goal, backup, changes)


def _report_changes(plan: ImportTargets, backup: AccountBackup, changes: ImportChanges) -> None:
    for report_item in backup.monthly_reports:
        period = (report_item.year, report_item.month)
        if period in plan.reports:
            values = report_item.model_dump(exclude_none=True)
            for field_name in ("created_at", "updated_at"):
                stamp = values.get(field_name)
                if isinstance(stamp, datetime) and stamp.tzinfo is not None:
                    values[field_name] = naive_utc(stamp)
            patch = changed_fields(plan.reports[period], values)
            if patch:
                changes.reports[period] = patch


def _follow_goal_edit(plan: ImportTargets, goal: models.RaceGoal, backup: AccountBackup, changes: ImportChanges) -> None:
    """A goal changed on the same race day reaches that day's race, as saving the goal does (SPEC-157, SPEC-162).

    A race of that day in the archive is written from the archive instead.
    """
    day = goal.race_date
    race = plan.race_results.get(day)
    if (not changes.race_goal or "race_date" in changes.race_goal or race is None
            or any(item.race_date == day for item in backup.race_results)):
        return
    values = {name: changes.race_goal.get(name, getattr(goal, name)) for name in models.RACE_GOAL_COLUMNS}
    patch = goal_edit_patch(race, values)
    if patch:
        changes.race_results[day] = patch


def _run_changes(plan: ImportTargets, backup: AccountBackup, changes: ImportChanges) -> dict[tuple[str, int], FinalRun]:
    """Record run patches; returns every run the account will have, keyed like the shoe keys."""
    final_runs = {('existing', row.id): (('existing', row.shoe_id), row.date, row.km, row.activity_type)
                  for row in plan.runs.values()}
    for run_item in backup.runs:
        target = plan.run_targets[run_item.id]
        shoe_target = plan.existing('shoe', run_item.shoe_id)
        shoe_key = ('existing', shoe_target) if shoe_target is not None else ('source', run_item.shoe_id)
        if target is None:
            final_runs[('source', run_item.id)] = (shoe_key, run_item.date, run_item.km, run_item.activity_type)
        elif target in plan.runs:
            run_row = plan.runs[target]
            patch = _run_patch(run_row, run_item, backup.version, shoe_target)
            if patch:
                changes.runs[target] = patch
            activity_type = run_item.activity_type if backup.version >= 5 else run_row.activity_type
            final_runs[('existing', target)] = (shoe_key, run_item.date, run_item.km, activity_type)
        # Missing mapped runs are deletion tombstones and remain absent.
    return final_runs


def _run_patch(run_row: Any, run_item: Any, version: int, shoe_target: int | None) -> dict[str, Any]:
    values = run_item.model_dump(exclude={'id', 'shoe_id', 'aliases'})
    if values.get('duration_seconds') is None:
        # A merge never clears a stored moving time (older archives have none).
        values.pop('duration_seconds', None)
    if version < 5:
        # Older archives have no activity type; a merge keeps the stored one.
        values.pop('activity_type', None)
    patch = changed_fields(run_row, values)
    if run_row.shoe_id != shoe_target:
        # This field contains a source ID; execution resolves it after shoe creation.
        patch['shoe_id'] = run_item.shoe_id
    return patch


def _projected_totals(final_runs: dict[tuple[str, int], FinalRun]) -> tuple[dict[ShoeKey, float], dict[tuple[int, int], float]]:
    """Every activity wears its shoe; only training runs count toward the month (SPEC-096)."""
    by_shoe: dict[ShoeKey, float] = {}
    by_month: dict[tuple[int, int], float] = {}
    for shoe_key, date, km, activity_type in final_runs.values():
        by_shoe[shoe_key] = by_shoe.get(shoe_key, 0) + km
        if counts_toward_training(activity_type):
            period = (int(date[:4]), int(date[5:7]))
            by_month[period] = by_month.get(period, 0) + km
    return by_shoe, by_month


def _shoe_changes(plan: ImportTargets, backup: AccountBackup, by_shoe: dict[ShoeKey, float], changes: ImportChanges) -> None:
    baselines = {row.id: row.baseline_mileage for row in plan.shoes.values()}
    for shoe_item in backup.shoes:
        target = plan.existing('shoe', shoe_item.id)
        if target is None:
            changes.new_shoe_mileages[shoe_item.id] = round_metric(float(shoe_item.baseline_mileage or 0) + by_shoe.get(('source', shoe_item.id), 0))
        elif target in plan.shoes:
            patch = changed_fields(plan.shoes[target], shoe_item.model_dump(exclude={'id', 'mileage', 'nickname'}))
            if patch:
                changes.shoes[target] = patch
            baselines[target] = float(shoe_item.baseline_mileage or 0)
    for identifier, shoe_row in plan.shoes.items():
        total = round_metric(baselines[identifier] + by_shoe.get(('existing', identifier), 0))
        if round_metric(shoe_row.mileage) != total:
            changes.shoes.setdefault(identifier, {})['mileage'] = total


def _month_changes(plan: ImportTargets, backup: AccountBackup, by_month: dict[tuple[int, int], float],
                   changes: ImportChanges) -> None:
    incoming_months = {(item.year, item.month): item for item in backup.monthly_mileages}
    for period in plan.months.keys() | incoming_months.keys() | by_month.keys():
        current = plan.months.get(period)
        incoming = incoming_months.get(period)
        adjustment = float(incoming.adjustment_km or 0) if incoming else float(current.adjustment_km or 0) if current else 0
        values = {'adjustment_km': adjustment, 'km': round_metric(adjustment + by_month.get(period, 0))}
        patch = changed_fields(current, values) if current else values
        if patch:
            changes.months[period] = patch
