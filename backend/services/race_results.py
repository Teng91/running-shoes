"""User-scoped finished-race writes (SPEC-155).

A race is kept when its result is recorded (race day or later) and, with no time, when a goal
whose race day has come is replaced by another race or deleted (SPEC-157), so the next goal never
wipes the last one. One race per account and day; a full history refuses a new race instead of
pruning.
"""

from collections.abc import Mapping
from datetime import date
from typing import Any

from sqlalchemy import func
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from backend import models, schemas
from backend.run_metrics import is_plausible_duration
from backend.services.errors import Conflict, Invalid, NotFound
from backend.services.retention import RACE_RESULTS_PER_USER
from backend.services.transactions import write_transaction

HISTORY_FULL = f"最多保留 {RACE_RESULTS_PER_USER} 場比賽紀錄，請先刪除較舊的紀錄"
STALE_RESULT = "比賽紀錄已被更新，請重新載入後再編輯"


def _snapshot(goal: models.RaceGoal) -> dict:
    return {name: getattr(goal, name) for name in models.RACE_GOAL_COLUMNS}


def _count(db: Session, user_id: int) -> int:
    return int(db.query(func.count(models.RaceResult.id)).filter(models.RaceResult.user_id == user_id).scalar() or 0)


def ensure_room(db: Session, user_id: int) -> None:
    """Refuses one more race once the account keeps `RACE_RESULTS_PER_USER` (SPEC-155, SPEC-157)."""
    if _count(db, user_id) >= RACE_RESULTS_PER_USER:
        raise Invalid(HISTORY_FULL)


def _check_finish(seconds: int, distance_km: float) -> None:
    if not is_plausible_duration(seconds, distance_km):
        raise Invalid("完賽時間換算的配速不合理（每公里 1:00–60:00），請確認時間")


def keep_finished_goal(db: Session, goal: models.RaceGoal, today: date) -> None:
    """Keeps the goal's race from race day on; runs in the caller's goal or restore transaction.

    Race day counts, as it does for recording a result, so a runner who sets the next race right
    after the finish keeps this one (SPEC-157). A race already kept (with its time) stays as it is,
    and a full history keeps no more.
    """
    # Races added in this transaction (a restore adds the archive's first) count and take their day.
    db.flush()
    if date.fromisoformat(goal.race_date) > today or _count(db, goal.user_id) >= RACE_RESULTS_PER_USER:
        return
    db.execute(sqlite_insert(models.RaceResult)
               .values(user_id=goal.user_id, version=1, **_snapshot(goal))
               .on_conflict_do_nothing(index_elements=["user_id", "race_date"]))


def record_result(db: Session, user_id: int, payload: schemas.RaceResultCreate, today: date) -> int:
    """The goal race's official time, from race day on; the race copies the goal as it is now."""
    with write_transaction(db, user_id, reason="race_result.record"):
        goal = db.query(models.RaceGoal).filter_by(user_id=user_id).one_or_none()
        if goal is None:
            raise NotFound("還沒有目標賽事")
        if payload.expected_goal_version is not None and goal.version != payload.expected_goal_version:
            raise Conflict("比賽目標已被更新，請重新載入後再記錄成績")
        if date.fromisoformat(goal.race_date) > today:
            raise Invalid("比賽當天之後才能記錄成績")
        _check_finish(payload.finish_seconds, goal.distance_km)
        row = db.query(models.RaceResult).filter_by(user_id=user_id, race_date=goal.race_date).one_or_none()
        if row is None:
            ensure_room(db, user_id)
            row = models.RaceResult(user_id=user_id, version=1, finish_seconds=payload.finish_seconds, **_snapshot(goal))
            db.add(row)
        else:
            for name, value in _snapshot(goal).items():
                setattr(row, name, value)
            row.finish_seconds = payload.finish_seconds
            row.version += 1
        db.flush()
        return row.id


def goal_edit_patch(row: models.RaceResult, goal: Mapping[str, Any]) -> dict[str, Any]:
    """The fields an edit of the goal (same race day) writes into that day's race; empty when unchanged.

    The time stays, unless it gives no plausible pace over the new distance (a 5K time on a
    marathon): it is cleared, so the race can always be archived again
    (`BackupRaceResult.validate_finish`). Restores use the same rule (SPEC-162).
    """
    if all(getattr(row, name) == goal[name] for name in models.RACE_GOAL_COLUMNS):
        return {}
    patch: dict[str, Any] = {name: goal[name] for name in models.RACE_GOAL_COLUMNS}
    if row.finish_seconds is not None and not is_plausible_duration(row.finish_seconds, goal["distance_km"]):
        patch["finish_seconds"] = None
    return patch


def follow_goal_edit(db: Session, user_id: int, goal: dict) -> None:
    """An edit of the goal (same race day) reaches the race already recorded for that day (SPEC-157).

    Runs in the goal's transaction; an unchanged race keeps its version.
    """
    row = db.query(models.RaceResult).filter_by(user_id=user_id, race_date=goal["race_date"]).one_or_none()
    patch = goal_edit_patch(row, goal) if row is not None else {}
    if row is None or not patch:
        return
    for name, value in patch.items():
        setattr(row, name, value)
    row.version += 1


def update_result(db: Session, user_id: int, result_id: int, payload: schemas.RaceResultUpdate) -> None:
    """A kept race's official time, set later or cleared (None)."""
    with write_transaction(db, user_id, reason="race_result.update"):
        row = db.query(models.RaceResult).filter_by(id=result_id, user_id=user_id).one_or_none()
        if row is None:
            raise NotFound("找不到這場比賽紀錄")
        if payload.expected_version is not None and row.version != payload.expected_version:
            raise Conflict(STALE_RESULT)
        if payload.finish_seconds is not None:
            _check_finish(payload.finish_seconds, row.distance_km)
        row.finish_seconds = payload.finish_seconds
        row.version += 1


def delete_result(db: Session, user_id: int, result_id: int, expected_version: int | None) -> None:
    """Removes a kept race; the history can bring it back (SPEC-128)."""
    with write_transaction(db, user_id, reason="race_result.delete"):
        query = db.query(models.RaceResult).filter_by(id=result_id, user_id=user_id)
        if expected_version is not None:
            query = query.filter(models.RaceResult.version == expected_version)
        if query.delete(synchronize_session=False):
            return
        if db.query(models.RaceResult.id).filter_by(id=result_id, user_id=user_id).first() is None:
            raise NotFound("找不到這場比賽紀錄")
        raise Conflict(STALE_RESULT)
