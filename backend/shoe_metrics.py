"""Canonical shoe cost and lifecycle arithmetic (no HTTP or AI concerns)."""

from backend.models import Shoe
from backend.rounding import round_metric

# One lifespan policy for every page, alert and AI tool (SPEC-055): from 80% of the
# expected mileage watch the pair; from 90% prepare a replacement. The frontend mirrors
# these values in app-format.js and a test keeps the two in sync.
MONITOR_USAGE_PERCENT = 80.0
REPLACE_SOON_USAGE_PERCENT = 90.0


def lifecycle_usage_percent(shoe: Shoe) -> float | None:
    """Lifespan usage percentage rounded half-up to one decimal place.

    The one usage figure there is (SPEC-192): lists, exports, alerts and AI tools compare the same
    number with the thresholds, so 79.95% is 80.0% and "monitor" on every page.
    """
    if not shoe.expected_mileage or shoe.expected_mileage <= 0:
        return None
    return round_metric(shoe.mileage / shoe.expected_mileage * 100, 1)


def shoe_lifecycle(shoe: Shoe) -> tuple[float | None, str]:
    """Single lifecycle usage percentage and status shared by read models, alerts and tools."""
    usage_percent = lifecycle_usage_percent(shoe)
    if usage_percent is None:
        return None, "lifespan_not_configured"
    if usage_percent >= REPLACE_SOON_USAGE_PERCENT:
        return usage_percent, "replace_soon"
    if usage_percent >= MONITOR_USAGE_PERCENT:
        return usage_percent, "monitor"
    return usage_percent, "healthy"


def shoe_metrics(shoe: Shoe) -> dict[str, float | None]:
    return {
        "discount_percent": round_metric(shoe.price / shoe.orig_price * 100)
        if shoe.orig_price > 0
        else None,
        "cost_per_km": round_metric(shoe.price / shoe.mileage) if shoe.mileage > 0 else None,
        "expected_cost_per_km": round_metric(shoe.price / shoe.expected_mileage)
        if shoe.expected_mileage > 0
        else None,
        "usage_percent": lifecycle_usage_percent(shoe),
        "remaining_mileage_km": round_metric(max(0, shoe.expected_mileage - shoe.mileage)),
    }
