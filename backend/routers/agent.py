"""LLM provider and chat HTTP endpoints."""

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from backend import agent as agent_service
from backend import llm, models, schemas
from backend.auth import get_current_user
from backend.dependencies import get_db
from backend.rate_limits import enforce_agent_request_limits, enforce_model_refresh_limits

router = APIRouter(prefix="/api/agent", tags=["agent"])


@router.get("/providers")
def list_agent_providers(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    # SPEC-192: an expired model list is fetched from OpenRouter, up to 30 seconds. Authentication
    # left a read transaction open, so every route here releases the connection before that.
    db.close()
    return llm.list_providers()


@router.post("/models/refresh")
def refresh_agent_models(
    request: Request,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_model_refresh_limits(request, current_user.id)
    db.close()
    return llm.list_providers(force=True)


@router.post("/chat/stream")
def agent_chat_stream(
    request: Request,
    payload: schemas.AgentChatRequest,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    user_id = current_user.id
    # SPEC-093: the stream can last minutes, so the connection is released now. Tools reconnect
    # on demand and release it again.
    db.close()
    try:
        provider = llm.LLMProvider.from_str(payload.provider)
        model = llm.resolve_allowed_model(provider, payload.model)
    except llm.LLMError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    # Like monthly reports (SPEC-133): a request refused above never spends the AI quota.
    enforce_agent_request_limits(request, user_id)
    return StreamingResponse(
        agent_service.run_agent_stream(
            user_message=payload.user_message,
            history=[turn.model_dump() for turn in payload.history],
            provider=provider.value,
            model=model,
            db=db,
            user_id=user_id,
        ),
        media_type="text/event-stream",
    )
