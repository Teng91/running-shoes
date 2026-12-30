"""Provider stream decoding and resource cleanup, independent of model catalog state."""

import json
import logging
from collections.abc import Callable, Generator
from typing import Any

from backend.llm_protocol import LLMError, LLMProvider, user_facing_error

logger = logging.getLogger("running_shoes.llm")


class ReasoningText(str):
    """A streamed fragment of the model's reasoning, never part of the answer.

    Only yielded when ``call_llm_stream(include_reasoning=True)``; callers tell it
    apart from answer text with ``isinstance`` (SPEC-086).
    """


def _reasoning_text(delta: Any) -> str:
    """Readable reasoning carried by one streamed delta, or ``""``.

    OpenRouter streams reasoning as ``delta.reasoning`` (``reasoning_content`` is
    its alias) together with structured ``reasoning_details``. Only one source is
    read per delta so the same text is never shown twice; encrypted details are
    opaque and skipped.
    """
    for name in ("reasoning", "reasoning_content"):
        value = getattr(delta, name, None)
        if isinstance(value, str) and value:
            return value
    details = getattr(delta, "reasoning_details", None)
    parts: list[str] = []
    for detail in details if isinstance(details, list) else []:
        key = _READABLE_REASONING_FIELDS.get(_detail_field(detail, "type"))
        value = _detail_field(detail, key) if key else None
        if isinstance(value, str):
            parts.append(value)
    return "".join(parts)


_READABLE_REASONING_FIELDS = {"reasoning.text": "text", "reasoning.summary": "summary"}


def _detail_field(detail: Any, key: str) -> Any:
    return detail.get(key) if isinstance(detail, dict) else getattr(detail, key, None)


def call_llm_stream(
    provider: LLMProvider,
    model: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    include_reasoning: bool = False,
    *,
    client_factory: Callable[[LLMProvider], Any],
    max_output_tokens: int,
) -> Generator[str, None, dict[str, Any]]:
    """串流呼叫模型，逐 token 產出文字並收集原生 tool calls。

    Yields:
        每個 token 的文字片段（可能為空字串，由呼叫方自行過濾）。
        include_reasoning=True 時，模型的思考片段以 ``ReasoningText`` 產出；
        它不會併入回傳的 content。

    Returns:
        {"content": str, "finish_reason": str | None, "tool_calls": list,
         "model": str | None}
        在 generator 結束時回傳（透過 StopIteration value）。
    """
    client = client_factory(provider)

    kwargs = _stream_request(model, messages, tools, max_output_tokens)
    state = _StreamState()
    stream = None
    try:
        stream = client.chat.completions.create(**kwargs)
        for chunk in stream:
            yield from state.take(chunk, include_reasoning)
    except LLMError:
        raise
    except Exception as exc:
        logger.warning("LLM stream failed (%s / %s): %r", provider.value, model, exc)
        raise LLMError(user_facing_error(exc)) from exc
    finally:
        # Each call builds its own client; closing it releases its HTTP connection pool too.
        _close_quietly(stream)
        _close_quietly(client)

    if not state.content and state.finish_reason is None:
        raise LLMError(f"LLM 回傳空串流（{provider.value} / {model}）")

    return {
        "content": state.content,
        "finish_reason": state.finish_reason,
        "tool_calls": _finished_tool_calls(state.tool_call_parts),
        "model": state.model,
    }


# SPEC-174: how a stream ends when the model did not finish what it was writing.
_INCOMPLETE_ANSWERS = {
    "length": "模型的回應達到長度上限而中斷，內容不完整。請重試或更換模型。",
    "content_filter": "模型中途停止回應，內容不完整。請重試或更換模型。",
    "error": "模型的回應中途中斷，內容不完整。請重試或更換模型。",
}


def incomplete_answer(result: dict[str, Any] | None) -> str | None:
    """User-facing text when a finished stream's answer was cut short, else ``None``.

    ``result`` is what ``call_llm_stream`` returned; a stream its caller stopped early has none.
    A stream that closes without any finish reason was cut off as well.
    """
    if not result:
        return None
    return _INCOMPLETE_ANSWERS.get(result.get("finish_reason") or "error")


class _StreamState:
    """What a streamed answer has gathered so far: text, finish reason, tool calls and model."""

    def __init__(self) -> None:
        self.content = ""
        self.finish_reason: str | None = None
        self.model: str | None = None
        self.tool_call_parts: dict[int, dict[str, str]] = {}

    def take(self, chunk: Any, include_reasoning: bool) -> list[str]:
        """Records one chunk; returns its pieces in order: reasoning (when asked), then answer text."""
        self.model = getattr(chunk, "model", None) or self.model
        if not chunk.choices:
            return []
        choice = chunk.choices[0]
        delta = choice.delta
        pieces: list[str] = []
        reasoning = _reasoning_text(delta) if include_reasoning and delta else None
        if reasoning:
            pieces.append(ReasoningText(reasoning))
        if delta and delta.content:
            self.content += delta.content
            pieces.append(delta.content)
        _merge_tool_call_deltas(self.tool_call_parts, getattr(delta, "tool_calls", None) or [])
        if choice.finish_reason:
            self.finish_reason = choice.finish_reason
        return pieces


def _stream_request(
    model: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None, max_output_tokens: int,
) -> dict[str, Any]:
    kwargs: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": 0.3,
        "max_tokens": max_output_tokens,
        "stream": True,
        "stream_options": {"include_usage": False},
    }
    if tools:
        kwargs["tools"] = tools
    return kwargs


def _close_quietly(resource: Any) -> None:
    """Close the provider stream or client if it was opened; a failing close never escapes.

    The caller closes the stream and then the client in a ``finally``: a close error must neither
    skip the client's close (leaking its connection pool) nor replace the user-facing ``LLMError``.
    """
    close = getattr(resource, "close", None)
    if close is None:
        return
    try:
        close()
    except Exception as exc:  # noqa: BLE001 - a close failure must not mask the real error
        logger.debug("Ignoring LLM resource close failure (%s): %r", type(resource).__name__, exc)


def _merge_tool_call_deltas(parts: dict[int, dict[str, str]], tool_calls: list) -> None:
    """Native tool calls arrive in fragments; join each call's ID, name and arguments by index."""
    for position, tool_call in enumerate(tool_calls):
        index = getattr(tool_call, "index", None)
        index = position if index is None else index
        part = parts.setdefault(index, {"id": "", "name": "", "arguments": ""})
        if getattr(tool_call, "id", None):
            part["id"] = tool_call.id
        function = getattr(tool_call, "function", None)
        if function:
            part["name"] = _merged_name(part["name"], getattr(function, "name", None) or "")
            part["arguments"] += getattr(function, "arguments", None) or ""


def _merged_name(current: str, piece: str) -> str:
    """Some providers send the name in pieces, others repeat the whole (or growing) name in
    every chunk; a piece that already starts with the name so far replaces it."""
    if current and piece.startswith(current):
        return piece
    return current + piece


def _finished_tool_calls(parts: dict[int, dict[str, str]]) -> list[dict[str, Any]]:
    """Named calls in index order; arguments that are not a JSON object become ``{}``."""
    tool_calls = []
    for index, part in sorted(parts.items()):
        if not part["name"]:
            continue
        raw_arguments = part["arguments"] or "{}"
        try:
            arguments = json.loads(raw_arguments)
        except (TypeError, json.JSONDecodeError):
            arguments = None
        normalized_arguments = raw_arguments if isinstance(arguments, dict) else "{}"
        tool_calls.append({
            "id": part["id"] or f"call_{index}",
            "name": part["name"],
            "arguments": arguments if isinstance(arguments, dict) else {},
            "arguments_json": normalized_arguments,
        })
    return tool_calls

__all__ = ['_READABLE_REASONING_FIELDS', 'ReasoningText', '_StreamState', '_close_quietly', '_detail_field', '_finished_tool_calls', '_merge_tool_call_deltas', '_merged_name', '_reasoning_text', '_stream_request', 'incomplete_answer']
