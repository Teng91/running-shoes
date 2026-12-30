"""User-scoped finished races and how each one went (SPEC-155).

A finished race keeps its goal as it was (`race_results`), so its weekly plan comes out of
`race_plan.build_plan` again from the runs: after race week every week is already judged
(SPEC-153) and later runs never count, so the plan reads the same as the day after the race.
The prediction is Riegel from the stored reference result; a gap is the finish minus the
target or the prediction, so a negative gap is faster.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from datetime import date, timedelta

from sqlalchemy.orm import Session

from backend import models
from backend.read_models.race_plan import build_plan, training_runs
from backend.read_models.race_readiness import (
    goal_pace,
    predict_seconds,
    race_goal_values,
    zone_bounds,
)
from backend.read_models.run_statistics import TRAINING_RUN
from backend.run_metrics import is_plausible_duration, pace_seconds_per_km

# A plan of at most 24 weeks reads four baseline weeks before it; race week ends within 6 days.
PLAN_LOOKBACK = timedelta(weeks=30)
RACE_WEEK_DAYS = timedelta(days=6)
# A run on race day at least this share of the race distance is offered as the finish (GPS reads short).
RACE_DAY_SHARE = 0.99


def _goal(row: models.RaceResult) -> dict:
    return {"version": row.version, **{name: getattr(row, name) for name in models.RACE_GOAL_COLUMNS}}


def _window(dates: list[date], race_day: date) -> slice:
    """The runs a plan for this race can read: its baseline weeks through race week."""
    return slice(bisect_left(dates, race_day - PLAN_LOOKBACK), bisect_right(dates, race_day + RACE_WEEK_DAYS))


def _plan_summary(
    goal: dict, runs: list, timed: list, as_of: date, run_days: list[date], timed_days: list[date]
) -> dict:
    race_day = date.fromisoformat(goal["race_date"])
    window = _window(run_days, race_day)
    timed_window = _window(timed_days, race_day)
    plan = build_plan(goal, runs[window], as_of, timed[timed_window])
    statuses = [week["status"] for week in plan["weeks"]]
    return {"weeks_total": plan["weeks_total"], "weeks_done": statuses.count("done"),
            "weeks_partial": statuses.count("partial"), "weeks_missed": statuses.count("missed")}


def _row(
    row: models.RaceResult, runs: list, timed: list, as_of: date, run_days: list[date], timed_days: list[date]
) -> dict:
    goal = _goal(row)
    finish = row.finish_seconds
    predicted = (predict_seconds(row.reference_seconds, row.reference_distance_km, row.distance_km)
                 if row.reference_seconds is not None and row.reference_distance_km is not None else None)
    return {
        "id": row.id, **goal,
        "finish_seconds": finish,
        "finish_pace": pace_seconds_per_km(finish, row.distance_km),
        "target_gap_seconds": None if finish is None else finish - row.target_seconds,
        "predicted_seconds": predicted,
        "predicted_gap_seconds": None if finish is None or predicted is None else finish - predicted,
        "plan": _plan_summary(goal, runs, timed, as_of, run_days, timed_days),
    }


def _stored(db: Session, user_id: int) -> list[models.RaceResult]:
    return (db.query(models.RaceResult).filter(models.RaceResult.user_id == user_id)
            .order_by(models.RaceResult.race_date.desc()).all())


def finished_races(db: Session, user_id: int, as_of: date) -> list[dict]:
    """Every finished race of the account, newest first, with its gaps and plan completion."""
    rows = _stored(db, user_id)
    if not rows:
        return []
    runs, timed = training_runs(db, user_id, as_of)
    run_days = [day for day, _ in runs]
    timed_days = [day for day, _, _ in timed]
    return [_row(row, runs, timed, as_of, run_days, timed_days) for row in rows]


def finished_race(db: Session, user_id: int, result_id: int, as_of: date) -> dict | None:
    row = db.query(models.RaceResult).filter_by(id=result_id, user_id=user_id).one_or_none()
    if row is None:
        return None
    runs, timed = training_runs(db, user_id, as_of)
    run_days = [day for day, _ in runs]
    timed_days = [day for day, _, _ in timed]
    return _row(row, runs, timed, as_of, run_days, timed_days)


def finished_race_plan(db: Session, user_id: int, result_id: int, as_of: date) -> dict | None:
    """A finished race's weekly plan in the shape of `GET /api/analytics/race` (goal, zones, plan)."""
    row = db.query(models.RaceResult).filter_by(id=result_id, user_id=user_id).one_or_none()
    if row is None:
        return None
    goal = _goal(row)
    runs, timed = training_runs(db, user_id, as_of)
    return {"goal": goal, "zones": zone_bounds(goal_pace(goal)), "plan": build_plan(goal, runs, as_of, timed)}


def _race_day_run(db: Session, user_id: int, goal: dict) -> dict | None:
    """The longest timed training run on race day that covers the race, offered as the finish."""
    row = (db.query(models.Run.km, models.Run.duration_seconds)
           .filter(models.Run.user_id == user_id, TRAINING_RUN, models.Run.date == goal["race_date"],
                   models.Run.duration_seconds.is_not(None),
                   models.Run.km >= goal["distance_km"] * RACE_DAY_SHARE)
           .order_by(models.Run.km.desc(), models.Run.id).first())
    if row is None or not is_plausible_duration(int(row.duration_seconds), goal["distance_km"]):
        return None
    return {"km": float(row.km), "seconds": int(row.duration_seconds)}


def current_race(db: Session, user_id: int, as_of: date, races: list[dict]) -> dict | None:
    """The race goal's result once race day has come: what was recorded and the race-day run."""
    goal = race_goal_values(db, user_id)
    if goal is None or date.fromisoformat(goal["race_date"]) > as_of:
        return None
    recorded = next((race for race in races if race["race_date"] == goal["race_date"]), None)
    return {"race_date": goal["race_date"], "goal_version": goal["version"], "recorded": recorded,
            "race_day_run": _race_day_run(db, user_id, goal)}


def race_results(db: Session, user_id: int, as_of: date) -> dict:
    """`GET /api/race-results`: the current race's result and every finished race."""
    races = finished_races(db, user_id, as_of)
    return {"current": current_race(db, user_id, as_of, races), "races": races}
