"""Provider identity and safe, user-facing LLM errors."""

from enum import StrEnum


class LLMError(Exception):
    """LLM 呼叫失敗（缺 key、網路錯、模型不存在等）。"""


class LLMProvider(StrEnum):
    openrouter = "openrouter"

    @classmethod
    def from_str(cls, value: str) -> "LLMProvider":
        try:
            return cls(value)
        except ValueError:
            raise LLMError(f"未知的 provider：{value!r}（可用：openrouter）") from None


def user_facing_error(exc: Exception) -> str:
    """Actionable text for the browser; never the provider's raw response.

    The OpenAI SDK embeds the provider's whole error body in its message, which
    can include upstream provider details and account identifiers. That detail
    goes to the server log only. The SDK is matched by class name so this module
    still does not import it at startup.
    """
    names = {cls.__name__ for cls in type(exc).__mro__}
    status = getattr(exc, "status_code", None)
    if "APITimeoutError" in names or isinstance(exc, TimeoutError):
        return "模型回應逾時，請稍後再試或更換模型。"
    if "APIConnectionError" in names:
        return "無法連線到模型服務，請稍後再試。"
    if status == 429:
        return "這個免費模型目前請求過多或今日額度已滿，請稍後再試或更換模型。"
    if status == 402:
        return "模型服務額度不足，請更換模型或稍後再試。"
    if status in (401, 403):
        return "模型服務驗證失敗，請聯絡網站管理員。"
    if status in (400, 404, 422):
        return "這個模型目前無法處理請求，請更換模型。"
    if isinstance(status, int) and status >= 500:
        return "模型服務暫時無法使用，請稍後再試或更換模型。"
    return "模型呼叫發生錯誤，請稍後再試或更換模型。"
