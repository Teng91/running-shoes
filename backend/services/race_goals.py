"""User-scoped target-race writes with optimistic concurrency (SPEC-065)."""

from datetime import date

from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from backend import models, schemas
from backend.read_models.race_plan import suggested_plan_weeks
from backend.read_models.race_readiness import race_goal_values
from backend.services.errors import Conflict
from backend.services.identifiers import first_race_goal_version
from backend.services.race_results import follow_goal_edit, keep_finished_goal
from backend.services.transactions import write_transaction

DELETED_GOAL = "比賽目標已被刪除，請重新載入後再設定"
UPDATED_GOAL = "比賽目標已被更新，請重新載入後再編輯"


def save_race_goal(db: Session, user_id: int, payload: schemas.RaceGoalUpdate, today: date) -> dict:
    with write_transaction(db, user_id, reason="race_goal.update"):
        values, expected_version = _goal_values(payload, today)
        current = db.query(models.RaceGoal).filter(models.RaceGoal.user_id == user_id).one_or_none()
        expected_version = _expected_version(current, expected_version)
        previous_day = current.race_date if current is not None else None
        # SPEC-155, SPEC-157: a race whose day has come is kept before another race replaces it.
        if current is not None and current.version == expected_version and previous_day != values["race_date"]:
            keep_finished_goal(db, current, today)
        _upsert_goal(db, user_id, values, expected_version)
        if current is not None:
            db.expire(current)  # the upsert wrote past the loaded row
        goal = race_goal_values(db, user_id)
        if goal is None:
            raise Conflict(UPDATED_GOAL)
        if previous_day == goal["race_date"]:
            # SPEC-157: the race recorded for this day follows the edited goal.
            follow_goal_edit(db, user_id, goal)
        return goal


def _goal_values(payload: schemas.RaceGoalUpdate, today: date) -> tuple[dict, int | None]:
    """The columns to store and the version the form expects (None: the goal as it stands now)."""
    values = payload.model_dump()
    expected_version = values.pop("expected_version", None)
    if values["plan_weeks"] is None:
        # SPEC-125: store the length the race goal form suggests, so every client agrees.
        values["plan_weeks"] = suggested_plan_weeks(
            values["distance_km"], date.fromisoformat(values["race_date"]), today)
    return values, expected_version


def _expected_version(current: models.RaceGoal | None, expected_version: int | None) -> int:
    if current is None and expected_version:
        # SPEC-162: a form opened on a goal that was deleted since never brings it back.
        raise Conflict(DELETED_GOAL)
    if expected_version is None:
        return current.version if current else 0
    return expected_version


def _upsert_goal(db: Session, user_id: int, values: dict, expected_version: int) -> None:
    """Insert the first goal or update the one at the expected version; anything else is a conflict."""
    insert_statement = sqlite_insert(models.RaceGoal).values(
        user_id=user_id, version=first_race_goal_version(db), **values)
    statement = insert_statement.on_conflict_do_update(
        index_elements=["user_id"],
        set_={**values, "version": models.RaceGoal.version + 1},
        where=models.RaceGoal.version == expected_version,
    ).returning(models.RaceGoal.id)
    if db.execute(statement).scalar_one_or_none() is None:
        raise Conflict(UPDATED_GOAL)


def delete_race_goal(db: Session, user_id: int, expected_version: int | None, today: date) -> None:
    with write_transaction(db, user_id, reason="race_goal.delete"):
        query = db.query(models.RaceGoal).filter(models.RaceGoal.user_id == user_id)
        if expected_version is not None:
            query = query.filter(models.RaceGoal.version == expected_version)
        # SPEC-155, SPEC-157: deleting the goal from race day on keeps the race.
        current = query.one_or_none()
        if current is not None:
            keep_finished_goal(db, current, today)
        if query.delete(synchronize_session=False) == 0 and expected_version is not None:
            raise Conflict(UPDATED_GOAL)
