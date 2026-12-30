"""User-scoped running-goal writes and optimistic concurrency."""
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from backend import models, schemas
from backend.read_models import goal_progress as goal_service
from backend.services.errors import Conflict
from backend.services.transactions import write_transaction


def update_goal(db: Session, user_id: int, payload: schemas.RunningGoalUpdate):
    with write_transaction(db, user_id, reason="goal.update"):
        current_version = db.query(models.RunningGoal.version).filter(
            models.RunningGoal.user_id == user_id
        ).scalar()
        expected_version = payload.expected_version
        if expected_version is None:
            expected_version = int(current_version or 0)
        elif current_version is None and expected_version != 0:
            raise Conflict("跑量目標已被更新，請重新載入後再編輯")
        yearly_km = goal_service.yearly_goal_km(payload.monthly_km)
        insert_statement = sqlite_insert(models.RunningGoal).values(
            user_id=user_id,
            version=1,
            start_year=payload.start_year,
            monthly_km=payload.monthly_km,
            yearly_km=yearly_km,
        )
        statement = insert_statement.on_conflict_do_update(
            index_elements=["user_id"],
            set_={
                "start_year": payload.start_year,
                "monthly_km": payload.monthly_km,
                "yearly_km": yearly_km,
                "version": models.RunningGoal.version + 1,
            },
            where=models.RunningGoal.version == expected_version,
        ).returning(models.RunningGoal.id)
        if db.execute(statement).scalar_one_or_none() is None:
            raise Conflict("跑量目標已被更新，請重新載入後再編輯")
        return goal_service.goal_values(db, user_id)
