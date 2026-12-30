"""Monthly AI report HTTP endpoints."""


from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from backend import llm, models, schemas
from backend.auth import get_current_user
from backend.clock import user_today
from backend.dependencies import get_db
from backend.rate_limits import enforce_agent_request_limits
from backend.read_models import report_snapshot as report_statistics
from backend.read_models.saved_reports import list_saved_reports, saved_report
from backend.report_llm import stream_report_text
from backend.report_protocol import report_sse
from backend.services.reports import generate_report

router = APIRouter(prefix="/api/reports", tags=["reports"])

@router.post("/generate")
def generate_monthly_report(
    request: Request,
    payload: schemas.ReportGenerateRequest,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    user_id, today = current_user.id, user_today(current_user)
    if (payload.year, payload.month) > (today.year, today.month):
        raise HTTPException(status_code=422, detail="未來月份無法產生報告")
    # SPEC-192: checking the model may fetch the list from OpenRouter; hold no connection meanwhile.
    db.close()
    try:
        model = llm.resolve_allowed_model(llm.LLMProvider.openrouter, payload.model)
    except llm.LLMError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    # SPEC-133: a request refused above never spends the AI quota.
    enforce_agent_request_limits(request, user_id)
    return StreamingResponse(
        report_sse(generate_report(
            db, user_id, payload.year, payload.month, model,
            build_stats=lambda: report_statistics.build_report_stats(
                db, user_id, payload.year, payload.month, today=today
            ),
            stream_text=lambda stats: stream_report_text(model, stats),
        )),
        media_type="text/event-stream",
    )


@router.get("")
def list_monthly_reports(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return list_saved_reports(db, current_user.id)


@router.get("/{year}/{month}")
def get_monthly_report(
    year: schemas.SqliteInteger,
    month: schemas.SqliteInteger,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    report = saved_report(db, current_user.id, year, month)
    if report is None:
        raise HTTPException(status_code=404, detail="查無此月份的報告")
    return report
