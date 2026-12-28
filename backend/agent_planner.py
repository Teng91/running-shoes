"""Deterministic intent detection and minimum Agent query planning."""

import re
from dataclasses import dataclass
from typing import Any

_TOOL_INTENT_TERMS = (
    "跑鞋", "鞋", "鞋款", "鞋況", "鞋櫃", "跑量", "里程", "壽命", "退役",
    "換鞋", "補鞋", "推薦", "比較", "分析", "課表", "訓練", "馬拉松", "半馬",
    "全馬", "比賽", "競速", "越野", "daily", "tempo", "speed", "race", "trail",
    "資料", "數字", "結果", "重新查", "不對", "錯了", "類別", "缺什麼", "搜尋",
    "查詢", "幫我查", "上網", "search", "new balance", "nb", "rebel",
    "目標", "達標", "達成", "趨勢", "暴增", "連續", "每週", "週跑量", "星期", "最長",
    "回顧", "今年", "去年", "這一年", "整年", "花費", "支出", "花了", "預算",
)
AFFIRMATIVE_REPLIES = (
    "對", "對的", "好", "好的", "是", "是的", "沒錯", "可以", "查吧", "幫我查",
    "對，查吧", "對,查吧", "好，查吧", "好,查吧",
)
_CONTEXT_TOOL_TERMS = ("搜尋", "查詢", "查", "工具", "資料")
_NON_TOOL_REPLIES = ("謝謝", "感謝", "不用了", "沒事", "再見")
_WEB_RESEARCH_TERMS = (
    "市價", "售價", "價格", "定價", "評價", "規格", "上市", "哪裡買", "哪裡有",
    "通路", "折扣", "優惠", "查網路", "上網查",
)
_SHOE_RESEARCH_QUESTIONS = ("怎樣的鞋", "怎麼樣的鞋", "適合我", "值得買", "值得入手", "好穿嗎")
_PERSONAL_FIT_TERMS = ("適合我", "適不適合我", "我適合", "適合我的")
_PRIVATE_DATA_TERMS = (
    "我的跑量", "我最新的月跑量", "我的月跑量", "我的里程", "我的跑鞋", "我的鞋",
    "我的鞋櫃", "我目前", "我的資料", "跑鞋里程", "月跑量", "鞋櫃", "鞋況", "退役", "壽命",
)
_MONTHLY_DATA_TERMS = ("月跑量", "跑量", "跑量趨勢")
_SHOE_DATA_TERMS = ("我的跑鞋", "我的鞋", "鞋櫃", "鞋況", "跑鞋里程")
_LIFECYCLE_TERMS = ("壽命", "退役", "快壞", "換鞋", "剩餘里程")
_CATEGORY_TERMS = ("缺什麼", "缺少", "類別", "覆蓋", "補鞋")
# SPEC-057: native statistics the dashboard already computes.
_GOAL_TERMS = ("目標", "達標", "達成")
_TREND_TERMS = ("趨勢", "暴增", "連續", "每週", "週跑量", "星期", "最長", "訓練量")
_REVIEW_TERMS = ("回顧", "今年跑", "去年", "這一年", "整年")
# SPEC-119: the target race, its readiness and the weekly training plan.
_RACE_TERMS = ("比賽", "課表", "半馬", "全馬", "馬拉松", "備賽", "賽前", "減量")
_SPENDING_TERMS = ("花費", "支出", "花了", "花多少", "預算")
_PERSONAL_MARKERS = ("我", "我的", "目前", "最近", "今年", "本週", "這週")
# SPEC-184: a past or whole year on its own asks about the runner's log ("去年跑了多少"), unless the
# question researches a product ("去年上市的鞋評價").
_YEAR_MARKERS = ("去年", "這一年", "整年")
_USAGE_ANALYTICS_TERMS = (
    "穿幾次", "穿著次數", "使用次數", "輪替", "平均距離", "最後穿", "最近里程", "實際月跑量",
)
_PRODUCT_FRESHNESS_TERMS = (
    "跑鞋", "鞋款", "new balance", "nb", "nike", "adidas", "asics", "mizuno", "puma",
    "hoka", "brooks", "saucony", "rebel", "elite",
)


@dataclass(frozen=True)
class QueryPlan:
    web_queries: tuple[str, ...] = ()
    database_tools: tuple[str, ...] = ()


def should_offer_tools(user_message: str, history: list[dict] | None = None) -> bool:
    normalized = " ".join(user_message.lower().split())
    if any(term in normalized for term in _TOOL_INTENT_TERMS):
        return True
    if any(term in normalized for term in _NON_TOOL_REPLIES):
        return False
    recent_assistant = next((
        str(turn.get("content", "")).lower()
        for turn in reversed(history or []) if turn.get("role") == "assistant"
    ), "")
    if normalized.strip("！!。,.？?") in AFFIRMATIVE_REPLIES:
        return any(term in recent_assistant for term in _CONTEXT_TOOL_TERMS)
    recent_user = next((
        str(turn.get("content", "")).lower()
        for turn in reversed(history or []) if turn.get("role") == "user"
    ), "")
    return any(term in recent_user for term in _TOOL_INTENT_TERMS)


def requires_web_search(user_message: str) -> bool:
    normalized = " ".join(user_message.lower().split())
    is_personal_data = any(term in normalized for term in _PRIVATE_DATA_TERMS) and any(
        marker in normalized for marker in ("我", "我的", "目前", "最近")
    )
    if is_personal_data:
        return any(term in normalized for term in _WEB_RESEARCH_TERMS)
    if any(term in normalized for term in _WEB_RESEARCH_TERMS):
        return True
    if "最新" in normalized and any(term in normalized for term in _PRODUCT_FRESHNESS_TERMS):
        return True
    if any(term in normalized for term in _SHOE_RESEARCH_QUESTIONS):
        return True
    has_model_like_token = bool(re.search(r"[a-z]{2,}[^\n]{0,30}\d", normalized))
    return has_model_like_token and normalized.rstrip("？?!！。 ").endswith("呢")


# Keeps both planned queries far below search_tool.MAX_QUERY_CHARS (TENG-27).
MAX_SEARCH_SUBJECT_CHARS = 120
_CLAUSE_BREAK = re.compile(r"[。！？!?\n；;，,]+")
_SUBJECT_PHRASES = (
    "幫我查", "查一下", "查", "適合我嗎", "適不適合我", "適合我", "是一雙怎樣的鞋",
    "是一雙怎麼樣的鞋", "怎樣的鞋", "怎麼樣的鞋", "值得買嗎", "值得入手嗎", "好穿嗎",
    "最新評價", "市價",
)


def search_subject(user_message: str) -> str:
    subject = _clean_subject(user_message) or user_message.strip()
    if len(subject) <= MAX_SEARCH_SUBJECT_CHARS:
        return subject
    # A long background usually ends with the actual question: search for the last clause
    # that still names something once the question words are removed.
    for clause in reversed(_CLAUSE_BREAK.split(user_message)):
        if cleaned := _clean_subject(clause):
            subject = cleaned
            break
    return subject[-MAX_SEARCH_SUBJECT_CHARS:].strip()


def _clean_subject(text: str) -> str:
    subject = text.strip()
    for phrase in _SUBJECT_PHRASES:
        subject = subject.replace(phrase, " ")
    tokens = subject.strip("？?!！。,.，～~ ").split()
    return " ".join(token for token in tokens if token not in {"的", "與", "和"})


# Personal data tools in the order a plan lists them. A usage-analytics question gets the
# per-shoe analytics instead of the plain shoe list.
_PERSONAL_TOOL_TERMS: tuple[tuple[Any, str], ...] = (
    (_SHOE_DATA_TERMS, "list_my_shoes"),
    (_MONTHLY_DATA_TERMS, "monthly_mileage_stats"),
    (_LIFECYCLE_TERMS, "nearing_end_of_life"),
    (_CATEGORY_TERMS, "shoe_category_status"),
    (_USAGE_ANALYTICS_TERMS, "shoe_usage_analytics"),
    (_GOAL_TERMS, "running_goal_progress"),
    (_TREND_TERMS, "training_trends"),
    (_REVIEW_TERMS, "year_review"),
    (_SPENDING_TERMS, "spending_summary"),
    (_RACE_TERMS, "race_training_plan"),
)


def build_query_plan(user_message: str, history: list[dict] | None = None) -> QueryPlan:
    effective_message = _effective_message(user_message, history)
    lowered = effective_message.casefold()
    web_queries: tuple[str, ...] = ()
    if requires_web_search(effective_message):
        subject = search_subject(effective_message)
        web_queries = (f"{subject} 官方 規格", f"{subject} 評價 價格 台灣")
    personal = _mentions(lowered, _PERSONAL_MARKERS) or (not web_queries and _mentions(lowered, _YEAR_MARKERS))
    database_tool_list = _personal_tools(lowered) if personal else []
    if _mentions(lowered, _PERSONAL_FIT_TERMS):
        database_tool_list.extend(("list_my_shoes", "monthly_mileage_stats"))
    return QueryPlan(
        web_queries=web_queries,
        database_tools=tuple(dict.fromkeys(database_tool_list)),
    )


def _mentions(lowered: str, terms: Any) -> bool:
    return any(term in lowered for term in terms)


def _personal_tools(lowered: str) -> list[str]:
    tools = [tool for terms, tool in _PERSONAL_TOOL_TERMS if _mentions(lowered, terms)]
    if "shoe_usage_analytics" in tools and "list_my_shoes" in tools:
        tools.remove("list_my_shoes")
    return tools


def _effective_message(user_message: str, history: list[dict] | None) -> str:
    """A bare "yes" to an offer to look something up repeats the user's previous request."""
    normalized = " ".join(user_message.casefold().split()).strip("？?!！。,.， ")
    if normalized not in AFFIRMATIVE_REPLIES:
        return user_message
    recent_user = next((
        str(turn.get("content", "")) for turn in reversed(history or [])
        if turn.get("role") == "user" and turn.get("content")
    ), "")
    recent_assistant = next((
        str(turn.get("content", "")).casefold() for turn in reversed(history or [])
        if turn.get("role") == "assistant"
    ), "")
    if recent_user and any(term in recent_assistant for term in _CONTEXT_TOOL_TERMS):
        return recent_user
    return user_message
