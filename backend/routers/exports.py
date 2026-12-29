"""Account backup and shoe export HTTP adapters."""

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy.orm import Session

from backend import models
from backend.auth import get_current_user
from backend.clock import zone_for
from backend.dependencies import get_db
from backend.routers.errors import service_errors
from backend.routers.slots import BACKUP_BUSY_DETAIL, exclusive_slot
from backend.services import exports as export_service

router = APIRouter(tags=["exports"])


@router.get("/api/export/account")
def export_account_data(
    request: Request,
    include_history: bool = Query(True),
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    with exclusive_slot(request.app.state.restore_slot, BACKUP_BUSY_DETAIL):
        with service_errors():
            payload, filename = export_service.build_account_export(db, current_user, include_history=include_history)
        # Encoding copies the whole archive again, so it stays inside the slot.
        return JSONResponse(
            payload,
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )


@router.get("/api/export")
def export_shoes(
    format: str = Query("xlsx", pattern="^(csv|xlsx)$"),
    mode: str = Query("active", pattern="^(all|active|retired)$"),
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        export_file = export_service.build_shoe_export(
            format, mode, current_user.id, db, zone=zone_for(current_user)
        )
    except export_service.NoExportRowsError as exc:
        raise HTTPException(status_code=404, detail="沒有可匯出的跑鞋資料") from exc
    except export_service.ExportDependencyError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return Response(
        content=export_file.content,
        media_type=export_file.media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{export_file.filename}"'
        },
    )
