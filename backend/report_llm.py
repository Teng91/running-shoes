"""One-shot model adapter: prompts and safe model failures, no persistence."""

from collections.abc import Generator

from backend import llm
from backend.read_models.report_snapshot import build_report_messages
from backend.services.reports import ReportModelError


def stream_report_text(model: str, stats: dict) -> Generator[str]:
    try:
        result = yield from llm.call_llm_stream(
            llm.LLMProvider.openrouter, model, build_report_messages(stats), tools=None
        )
    except llm.LLMError as exc:
        raise ReportModelError(str(exc)) from exc
    # SPEC-174: a cut-off report must never replace the saved one.
    incomplete = llm.incomplete_answer(result)
    if incomplete:
        raise ReportModelError(incomplete)
