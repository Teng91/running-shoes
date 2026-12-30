"""Strava CSV upload and import HTTP routes."""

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
from backend.routers.slots import exclusive_slot
from backend.services import strava_imports
from backend.settings import Settings, megabytes_label

router = APIRouter(tags=["strava"])

# SPEC-074: one Strava CSV is parsed per process; a 10 MB file takes several copies in memory.
STRAVA_BUSY_DETAIL = "另一個 Strava 匯入正在處理，請稍後再試。"


def _parse_strava_csv(
    raw: bytes, max_rows: int, zone: ZoneInfo = DEFAULT_ZONE
) -> tuple[list[dict[str, object]], int, list[str]]:
    try:
        return strava_import.parse_csv(raw, max_rows=max_rows, zone=zone)
    except strava_import.InvalidCSVError as exc:
        raise HTTPException(status_code=413 if exc.row_limit else 400, detail=str(exc)) from exc


async def _read_strava_upload(file: UploadFile, max_bytes: int) -> bytes:
    raw = await file.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise HTTPException(status_code=413, detail=f"CSV 檔案不可超過 {megabytes_label(max_bytes)}")
    return raw


def _preview_upload(db: Session, user_id: int, zone: ZoneInfo, raw: bytes, start_date: str, end_date: str,
                    config: Settings, include_walks_hikes: bool = False):
    """Keep one sequential worker responsible for parsing and request-session DB work."""
    try:
        return strava_imports.preview_upload(
            db, user_id, zone, raw, start_date, end_date, config.max_strava_csv_rows, include_walks_hikes
        )
    except strava_import.InvalidCSVError as exc:
        raise HTTPException(status_code=413 if exc.row_limit else 400, detail=str(exc)) from exc


def _import_upload(db: Session, user_id: int, zone: ZoneInfo, raw: bytes, mapping: str, start_date: str,
                   end_date: str, config: Settings, conflicts: str = "{}", include_walks_hikes: bool = False):
    try:
        with service_errors():
            return strava_imports.import_upload(
                db, user_id, zone, raw, mapping, start_date, end_date, config.max_strava_csv_rows,
                config.max_runs_per_user, config.max_strava_import_history_per_user, conflicts,
                include_walks_hikes,
            )
    except strava_import.InvalidCSVError as exc:
        raise HTTPException(status_code=413 if exc.row_limit else 400, detail=str(exc)) from exc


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
    with exclusive_slot(request.app.state.strava_upload_slot, STRAVA_BUSY_DETAIL):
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
    with exclusive_slot(request.app.state.strava_upload_slot, STRAVA_BUSY_DETAIL):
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
