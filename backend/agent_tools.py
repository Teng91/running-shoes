"""Trusted Agent tool dispatch without streaming or planning concerns."""

import json
import math
from collections.abc import Callable
from typing import Any

from sqlalchemy.orm import Session

from backend.tools import db_tools
from backend.tools.search_tool import run_web_search


def _lifespan_threshold(raw: Any, default: float = 0.8) -> float:
    """A 0–1 lifespan ratio; booleans and non-finite numbers fall back to the default (TENG-27)."""
    if isinstance(raw, bool):
        return default
    try:
        threshold = float(raw)
    except (TypeError, ValueError):
        return default
    return max(0.0, min(1.0, threshold)) if math.isfinite(threshold) else default


def _tool_failure(name: str, status: str, error: str) -> str:
    return json.dumps(
        {"tool": name, "schema_version": 1, "ok": False, "status": status, "error": error},
        ensure_ascii=False,
        separators=(",", ":"),
    )


def execute_tool(
    name: str,
    arguments: Any,
    db: Session | None,
    user_id: int | None,
    *,
    web_search_fn: Callable[[dict[str, Any]], str] = run_web_search,
) -> str:
    args = arguments if isinstance(arguments, dict) else {}
    if name == "web_search":
        return web_search_fn(args)
    fn = db_tools.REGISTRY.get(name)
    if fn is None:
        # A structured failure so the UI does not report a hallucinated tool as done (TENG-27).
        return _tool_failure(
            name, "unknown_tool", "This tool does not exist; use only the provided tools."
        )
    if db is None or user_id is None:
        return _tool_failure(
            name, "missing_database_context", "Missing user database context."
        )
    if name == "nearing_end_of_life":
        return fn(db, user_id, threshold=_lifespan_threshold(args.get("threshold", 0.8)))
    if name == "compare_shoes":
        shoe_a = args.get("shoe_a", "")
        shoe_b = args.get("shoe_b", "")
        identifiers = {key: value for key in ("shoe_a_id", "shoe_b_id")
                       if isinstance(value := args.get(key), int) and not isinstance(value, bool) and value > 0}
        return fn(
            db, user_id,
            shoe_a=shoe_a if isinstance(shoe_a, str) else "",
            shoe_b=shoe_b if isinstance(shoe_b, str) else "",
            **identifiers,
        )
    if name in {"running_goal_progress", "training_trends", "year_review"}:
        year = args.get("year")
        valid = isinstance(year, int) and not isinstance(year, bool) and 1900 <= year <= 2100
        return fn(db, user_id, year=year if valid else None)
    if name in {"shoe_category_status", "shoe_usage_analytics"}:
        shoe_name = args.get("shoe_name", "")
        shoe_id = args.get("shoe_id")
        identifiers = {"shoe_id": shoe_id} if isinstance(shoe_id, int) and not isinstance(shoe_id, bool) and shoe_id > 0 else {}
        return fn(
            db, user_id,
            shoe_name=shoe_name if isinstance(shoe_name, str) else "",
            **identifiers,
        )
    return fn(db, user_id)
