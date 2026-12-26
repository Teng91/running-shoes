"""Strava CSV upload and import HTTP routes."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from threading import Lock
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from backend import models, schemas, strava_import
from backend.auth import get_current_user
from backend.clock import DEFAULT_ZONE, zone_for
from backend.dependencies import get_db, get_settings
from backend.rate_limits import enforce_strava_upload_limits
from backend.read_models.runs import recent_strava_imports
from backend.routers.errors import service_errors
from backend.services import strava_imports
from backend.settings import Settings, megabytes_label

router = APIRouter(tags=["strava"])

STRAVA_BUSY_DETAIL = "另一個 Strava 匯入正在處理，請稍後再試。"


@contextmanager
def strava_upload_slot(request: Request) -> Iterator[None]:
    """Parse one Strava CSV per process (SPEC-074); a 10 MB file takes several copies in memory.

    A busy slot is rejected at once instead of queued, like the backup restore slot.
    """
    slot: Lock = request.app.state.strava_upload_slot
    if not slot.acquire(blocking=False):
        raise HTTPException(429, detail=STRAVA_BUSY_DETAIL, headers={"Retry-After": "5"})
    try:
        yield
    finally:
        slot.release()


def _parse_strava_csv(
    raw: bytes, max_rows: int, zone: ZoneInfo = DEFAULT_ZONE
) -> tuple[list[dict[str, object]], int, list[str]]:
    try:
        return strava_import.parse_csv(raw, max_rows=max_rows, zone=zone)
    except strava_import.InvalidCSVError as exc:
        raise HTTPException(status_code=413 if exc.row_limit else 400, detail=str(exc)) from exc


def _filter_strava_rows(
    rows: list[dict[str, object]], start_date: str, end_date: str
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    try:
        return strava_import.filter_rows(rows, start_date, end_date)
    except strava_import.InvalidCSVError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


async def _read_strava_upload(file: UploadFile, max_bytes: int) -> bytes:
    raw = await file.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise HTTPException(status_code=413, detail=f"CSV 檔案不可超過 {megabytes_label(max_bytes)}")
    return raw


def _parsed_mapping(raw_mapping: str) -> dict[str, Any]:
    try:
        parsed = json.loads(raw_mapping)
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail="鞋款配對格式錯誤") from exc
    if not isinstance(parsed, dict):
        raise HTTPException(status_code=400, detail="鞋款配對格式錯誤")
    return parsed


def _preview_upload(db: Session, user_id: int, zone: ZoneInfo, raw: bytes, start_date: str, end_date: str,
                    config: Settings, include_walks_hikes: bool = False):
    """One sequential worker owns CSV parsing and all request-session DB work."""
    rows, invalid, warnings = _parse_strava_csv(raw, config.max_strava_csv_rows, zone)
    rows, outside = _filter_strava_rows(rows, start_date, end_date)
    rows, walk_hike_count, walk_hike_km = strava_import.split_shoe_only(rows, include_walks_hikes)
    outside_rows = strava_import.split_shoe_only(outside, include_walks_hikes)[0]
    result = strava_imports.preview(db, user_id, rows, invalid, warnings, outside_rows)
    result["filtered_out"] = len(outside)
    # SPEC-097: hikes and walks in range, and whether this preview includes them.
    result["walk_hike_count"] = walk_hike_count
    result["walk_hike_km"] = walk_hike_km
    result["walk_hike_included"] = include_walks_hikes
    if not include_walks_hikes:
        # SPEC-130: rows left out are still rows of the file in range.
        result["total_rows"] = len(rows) + invalid + walk_hike_count
    return result


def _conflict_choices(raw_choices: str) -> dict[str, object]:
    try:
        parsed = json.loads(raw_choices or "{}")
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail="重複活動的選擇格式錯誤") from exc
    if not isinstance(parsed, dict):
        raise HTTPException(status_code=400, detail="重複活動的選擇格式錯誤")
    return parsed


def _import_upload(db: Session, user_id: int, zone: ZoneInfo, raw: bytes, mapping: str, start_date: str,
                   end_date: str, config: Settings, conflicts: str = "{}", include_walks_hikes: bool = False):
    parsed_mapping = _parsed_mapping(mapping)
    choices = _conflict_choices(conflicts)
    rows, invalid, _ = _parse_strava_csv(raw, config.max_strava_csv_rows, zone)
    try:
        normalized_start, normalized_end = strava_import.normalize_date_range(start_date, end_date)
    except strava_import.InvalidCSVError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    rows, outside = _filter_strava_rows(rows, normalized_start, normalized_end)
    rows, walk_hike_count, _ = strava_import.split_shoe_only(rows, include_walks_hikes)
    try:
        with service_errors():
            result = strava_imports.import_runs(
                db,
                user_id,
                rows,
                parsed_mapping,
                start_date=normalized_start,
                end_date=normalized_end,
                invalid=invalid,
                filtered_out=len(outside),
                max_runs=config.max_runs_per_user,
                history_limit=config.max_strava_import_history_per_user,
                conflict_choices=choices,
            )
    except strava_import.DuplicateConflictLinkError as exc:
        raise HTTPException(status_code=400, detail="同一筆手動紀錄只能連結一個 Strava 活動") from exc
    except strava_import.ConflictChoiceError as exc:
        raise HTTPException(status_code=409, detail="重複活動的選擇已過期，請重新預覽") from exc
    except strava_imports.InvalidShoeMappingError as exc:
        if str(exc) == "ownership":
            raise HTTPException(
                status_code=404, detail="鞋款不存在或不屬於目前帳號"
            ) from exc
        raise HTTPException(status_code=400, detail="鞋款配對格式錯誤") from exc
    except strava_imports.RunQuotaExceededError as exc:
        raise HTTPException(status_code=409, detail="匯入後跑步紀錄將超過上限") from exc
    except strava_imports.DuplicateImportError as exc:
        raise HTTPException(
            status_code=409, detail="部分 Strava 活動已存在，請重新預覽"
        ) from exc
    response: dict[str, object] = dict(result.as_dict())
    response["skipped_walk_hike"] = 0 if include_walks_hikes else walk_hike_count
    return response


@router.post("/api/runs/import/strava/preview")
async def preview_strava_import(
    request: Request,
    file: UploadFile = File(...),
    start_date: str = Form(""),
    end_date: str = Form(""),
    include_walks_hikes: bool = Form(False),
    config: Settings = Depends(get_settings),
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    user_id = current_user.id
    with strava_upload_slot(request):
        # Inside the slot, so a busy rejection does not spend the account's budget.
        await run_in_threadpool(enforce_strava_upload_limits, request, user_id)
        raw = await _read_strava_upload(file, config.max_strava_csv_bytes)
        return await run_in_threadpool(
            _preview_upload, db, user_id, zone_for(current_user), raw, start_date, end_date, config,
            include_walks_hikes,
        )


@router.post("/api/runs/import/strava")
async def import_strava_runs(
    request: Request,
    file: UploadFile = File(...),
    mapping: str = Form("{}"),
    start_date: str = Form(""),
    end_date: str = Form(""),
    conflicts: str = Form("{}"),
    include_walks_hikes: bool = Form(False),
    config: Settings = Depends(get_settings),
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    user_id = current_user.id
    with strava_upload_slot(request):
        await run_in_threadpool(enforce_strava_upload_limits, request, user_id)
        raw = await _read_strava_upload(file, config.max_strava_csv_bytes)
        return await run_in_threadpool(
            _import_upload, db, user_id, zone_for(current_user), raw, mapping, start_date, end_date, config,
            conflicts, include_walks_hikes,
        )


@router.get("/api/runs/import/strava/history", response_model=list[schemas.StravaImportOut])
def list_strava_imports(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return recent_strava_imports(db, current_user.id)
