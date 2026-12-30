"""One transaction owns the business mutation, audit context and replay receipt."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from backend import models, schemas
from backend.read_models.shoes import shoe_outputs
from backend.services import goals, history, monthly, runs, shoes
from backend.services.errors import Conflict, Invalid, NotFound
from backend.services.fingerprints import payload_hash
from backend.services.transactions import write_transaction
from backend.settings import Settings


def execute_operation(
    db: Session, user_id: int, command: schemas.MutationCommand, config: Settings, *,
    request_fingerprint: dict[str, Any] | None = None, infer_legacy_version: bool = False,
) -> dict:
    try:
        fingerprint = payload_hash(request_fingerprint if request_fingerprint is not None
                                   else command.model_dump(exclude={"operation_id"}))
    except ValueError as exc:
        raise Invalid("操作內容包含不合法的數值") from exc
    with write_transaction(db, user_id, reason=command.kind, operation_id=command.operation_id):
        receipt = db.query(models.MutationReceipt).filter_by(
            user_id=user_id, operation_id=command.operation_id
        ).first()
        if receipt is not None:
            if receipt.payload_hash != fingerprint:
                raise Conflict("操作識別碼已用於不同內容")
            return receipt.response_json
        dispatch_command = command
        if infer_legacy_version and command.expected_version is None:
            current_version = _legacy_current_version(db, user_id, command.kind, command.entity_id)
            dispatch_command = command.model_copy(update={"expected_version": current_version or 0})
        response = _dispatch(db, user_id, dispatch_command, config)
        db.add(models.MutationReceipt(user_id=user_id, operation_id=command.operation_id,
                                       payload_hash=fingerprint, response_json=response))
        return response


@dataclass(frozen=True)
class _EntityHandlers:
    create_schema: type[BaseModel]
    create: Callable[..., Any]
    create_limits: Callable[[Settings], dict[str, int]]
    update_schema: type[BaseModel]
    update: Callable[..., Any]
    delete: Callable[..., dict]
    output: type[BaseModel]


_HANDLERS: dict[str, _EntityHandlers] = {
    "run": _EntityHandlers(
        schemas.RunCreate, runs.create_run, lambda config: {"max_runs": config.max_runs_per_user},
        schemas.RunUpdate, runs.update_run, runs.delete_run, schemas.RunOut,
    ),
    "shoe": _EntityHandlers(
        schemas.ShoeCreate, shoes.create_shoe, lambda config: {"max_shoes": config.max_shoes_per_user},
        schemas.ShoeUpdate, shoes.update_shoe, shoes.delete_shoe, schemas.ShoeOut,
    ),
    "monthly": _EntityHandlers(
        schemas.MonthlyMileageCreate, monthly.create_monthly_mileage, lambda config: {},
        schemas.MonthlyMileageUpdate, monthly.update_monthly_mileage,
        monthly.delete_monthly_mileage, schemas.MonthlyMileageOut,
    ),
}


def _reject_unknown_fields(payload: dict, schema: type[BaseModel]) -> None:
    if set(payload) - set(schema.model_fields):
        raise Invalid("操作包含不支援的欄位")


def _dispatch(db: Session, user_id: int, command: schemas.MutationCommand, config: Settings) -> dict:
    kind, payload, entity_id = command.kind, command.payload, command.entity_id
    if kind == "history.restore":
        if payload:
            raise Invalid("操作包含不支援的欄位")
        return history.restore_deleted(db, user_id, int(entity_id or 0), config)
    entity, action = kind.split(".")
    if entity == "goal":
        _reject_unknown_fields(payload, schemas.RunningGoalUpdate)
        return goals.update_goal(db, user_id, schemas.RunningGoalUpdate.model_validate(
            {**payload, "expected_version": command.expected_version}
        ))
    handlers = _HANDLERS[entity]
    if action == "create":
        _reject_unknown_fields(payload, handlers.create_schema)
        row = handlers.create(
            db, user_id, handlers.create_schema.model_validate(payload), **handlers.create_limits(config)
        )
    elif action == "update":
        _reject_unknown_fields(payload, handlers.update_schema)
        row = handlers.update(db, user_id, entity_id, handlers.update_schema.model_validate(
            {**payload, "expected_version": command.expected_version}
        ))
    else:
        if payload:
            raise Invalid("操作包含不支援的欄位")
        return handlers.delete(db, user_id, int(entity_id or 0), command.expected_version)
    db.flush()
    db.refresh(row)
    response = handlers.output.model_validate(row).model_dump(mode="json")
    if entity == "shoe":
        response = shoe_outputs(db, user_id, [row])[0].model_dump(mode="json")
    return response


def legacy_operation(
    db: Session, user_id: int, kind: schemas.MutationKind, config: Settings, key: str | None,
    payload: Mapping[str, Any] | None = None, entity_id: int | None = None, expected_version: int | None = None,
) -> dict:
    """Run a legacy per-entity route through the canonical receipt-keyed operation."""
    data = dict(payload or {})
    version = data.pop("expected_version", expected_version)
    if entity_id is not None and entity_id <= 0:
        raise NotFound("找不到這筆資料")
    request_fingerprint = {"kind": kind, "entity_id": entity_id, "expected_version": version, "payload": data}
    try:
        # Legacy writes historically allowed an omitted version. Capture the current version
        # only after checking for a matching receipt, so a retry can replay after the row changed.
        if version is None and kind.endswith((".update", ".delete")):
            command = schemas.MutationCommand.model_construct(
                operation_id=key or "", kind=kind, payload=data, entity_id=entity_id, expected_version=None
            )
            return execute_operation(db, user_id, command, config,
                                     request_fingerprint=request_fingerprint, infer_legacy_version=True)
        command = schemas.MutationCommand(operation_id=key or "", kind=kind, payload=data,
                                           entity_id=entity_id, expected_version=version)
        return execute_operation(db, user_id, command, config, request_fingerprint=request_fingerprint)
    except ValidationError as exc:
        raise Invalid("操作內容格式錯誤；更新或刪除必須提供版本") from exc


def _legacy_current_version(
    db: Session, user_id: int, kind: schemas.MutationKind, entity_id: int | None,
) -> int | None:
    """Resolve a legacy update's version inside its write reservation, after receipt lookup."""
    entity = kind.split(".", 1)[0]
    if entity == "goal":
        return db.query(models.RunningGoal.version).filter_by(user_id=user_id).scalar()
    version_column = {
        "run": models.Run.version,
        "shoe": models.Shoe.version,
        "monthly": models.MonthlyMileage.version,
    }.get(entity)
    if version_column is None or entity_id is None:
        return None
    return db.query(version_column).filter_by(id=entity_id, user_id=user_id).scalar()
