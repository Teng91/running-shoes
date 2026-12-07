"""Pure rules for finished races (SPEC-155, SPEC-157): no database, HTTP or transactions (SPEC-163).

Saving the goal (`services/race_results.follow_goal_edit`) and planning an update restore
(`services/account_import_changes`) apply the same rule, so neither depends on the other.
"""

from collections.abc import Mapping
from typing import Any

from backend import models
from backend.run_metrics import is_plausible_duration


def goal_edit_patch(row: models.RaceResult, goal: Mapping[str, Any]) -> dict[str, Any]:
    """The fields an edit of the goal (same race day) writes into that day's race; empty when unchanged.

    The time stays, unless it gives no plausible pace over the new distance (a 5K time on a
    marathon): it is cleared, so the race can always be archived again
    (`BackupRaceResult.validate_finish`). Restores use the same rule (SPEC-162).
    """
    if all(getattr(row, name) == goal[name] for name in models.RACE_GOAL_COLUMNS):
        return {}
    patch: dict[str, Any] = {name: goal[name] for name in models.RACE_GOAL_COLUMNS}
    if row.finish_seconds is not None and not is_plausible_duration(row.finish_seconds, goal["distance_km"]):
        patch["finish_seconds"] = None
    return patch
