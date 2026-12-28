"""Monotonic identifiers: a deleted ID is never handed out again.

A stale form cannot edit another run or finished race, a stale admin page cannot revoke or delete
a newer invite (SPEC-184), and a request that outlives its account
(an AI answer streams for minutes) can never read or write the account registered after it.
A target race has no ID in the API, so its version plays that part (`first_race_goal_version`).
"""

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from backend import audit_schema, models


def allocate_id(db: Session, entity: str) -> int:
    model: Any = {"users": models.User, "runs": models.Run, "monthly_mileages": models.MonthlyMileage,
                  "race_results": models.RaceResult, "invites": models.Invite}[entity]
    # Only PK allocator metadata is global: no user record values are read or exposed.
    floor = select(func.coalesce(func.max(model.id), 0) + 1).scalar_subquery()
    statement = sqlite_insert(models.EntitySequence).values(name=entity, next_id=floor + 1)
    value = db.execute(statement.on_conflict_do_update(
        index_elements=["name"],
        set_={"next_id": func.max(models.EntitySequence.next_id, floor) + 1},
    ).returning(models.EntitySequence.next_id)).scalar_one()
    return int(value) - 1


def first_race_goal_version(db: Session) -> int:
    """The version a new target race starts at: above every version a deleted one reached (SPEC-170).

    The race_goals DELETE trigger raises the floor, so a form still open on a deleted goal never
    matches the goal set after it. Call it inside the write transaction that inserts the goal.
    """
    floor = db.query(models.EntitySequence.next_id).filter_by(name=audit_schema.RACE_GOAL_VERSIONS).scalar()
    return int(floor or 1)
