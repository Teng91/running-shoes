"""Finished-race HTTP endpoints (SPEC-155)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.orm import Session

from backend import models, schemas
from backend.auth import get_current_user
from backend.clock import user_today
from backend.dependencies import get_db
from backend.read_models import race_results as finished
from backend.routers.errors import service_errors
from backend.services import race_results
from backend.services.errors import NotFound

router = APIRouter(prefix="/api/race-results", tags=["goals"])
ResultId = Annotated[schemas.SqliteInteger, Path(ge=1)]


def _race(db: Session, user: models.User, result_id: int) -> dict:
    with service_errors():
        race = finished.finished_race(db, user.id, result_id, user_today(user))
        if race is None:
            raise NotFound("找不到這場比賽紀錄")
        return race


@router.get("", response_model=schemas.RaceResultsOut)
def list_race_results(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return finished.race_results(db, current_user.id, user_today(current_user))


@router.post("", response_model=schemas.RaceResultOut)
def record_race_result(
    payload: schemas.RaceResultCreate,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    with service_errors():
        result_id = race_results.record_result(db, current_user.id, payload, user_today(current_user))
    return _race(db, current_user, result_id)


@router.put("/{result_id}", response_model=schemas.RaceResultOut)
def update_race_result(
    result_id: ResultId,
    payload: schemas.RaceResultUpdate,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    with service_errors():
        race_results.update_result(db, current_user.id, result_id, payload)
    return _race(db, current_user, result_id)


@router.delete("/{result_id}")
def delete_race_result(
    result_id: ResultId,
    expected_version: Annotated[schemas.SqliteInteger | None, Query(ge=0)] = None,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    with service_errors():
        race_results.delete_result(db, current_user.id, result_id, expected_version)
    return {"deleted": True}


@router.get("/{result_id}/plan")
def race_result_plan(
    result_id: ResultId,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    with service_errors():
        plan = finished.finished_race_plan(db, current_user.id, result_id, user_today(current_user))
        if plan is None:
            raise NotFound("找不到這場比賽紀錄")
        return plan
