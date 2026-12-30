"""User-scoped shoe rows and per-shoe run aggregates shared by the read models, independent of HTTP/tools."""

from collections.abc import Sequence
from datetime import date, timedelta
from typing import NamedTuple

from sqlalchemy import case, func
from sqlalchemy.orm import Session

from backend.forecasting import ShoeForecast, retirement_forecast
from backend.models import Run, Shoe
from backend.read_models.account_clock import account_today
from backend.read_models.run_statistics import PACE_RUN
from backend.read_models.shoe_matching import DELETED_SHOE_NAME, shoe_label
from backend.rounding import round_metric
from backend.run_metrics import pace_seconds_per_km


def shoes_by_status(db: Session, user_id: int, *, retired: bool) -> list[Shoe]:
    """This account's undeleted shoes on one side of the active/retired split, oldest ID first."""
    return (
        db.query(Shoe)
        .filter(Shoe.user_id == user_id, Shoe.is_retired.is_(retired), Shoe.is_deleted.is_(False))
        .order_by(Shoe.id)
        .all()
    )


class ShoeUsage(NamedTuple):
    """One shoe's part of a set of runs; ``km`` is not rounded yet."""

    shoe_id: int
    name: str
    km: float
    run_count: int


def usage_by_shoe(db: Session, user_id: int, runs: Sequence[Run]) -> list[ShoeUsage]:
    """Each shoe's share of ``runs``, most kilometres first; a deleted shoe keeps its kilometres.

    Equal kilometres go by shoe ID, so a report's main shoe never depends on row order (SPEC-192).
    """
    if not runs:
        return []
    totals: dict[int, float] = {}
    counts: dict[int, int] = {}
    for run in runs:
        totals[run.shoe_id] = totals.get(run.shoe_id, 0.0) + run.km
        counts[run.shoe_id] = counts.get(run.shoe_id, 0) + 1
    rows = (
        db.query(Shoe.id, Shoe.brand, Shoe.model)
        .filter(Shoe.user_id == user_id, Shoe.is_deleted.is_(False), Shoe.id.in_(list(totals)))
        .all()
    )
    names = {row.id: shoe_label(row.brand, row.model) for row in rows}
    return [
        ShoeUsage(shoe_id, names.get(shoe_id, DELETED_SHOE_NAME), km, counts[shoe_id])
        for shoe_id, km in sorted(totals.items(), key=lambda pair: (-pair[1], pair[0]))
    ]


def shoe_run_statistics(
    db: Session, user_id: int, shoe_ids: list[int], as_of: date, *, include_details: bool = True
) -> dict[int, dict]:
    if not shoe_ids:
        return {}
    scope = (Run.user_id == user_id, Run.shoe_id.in_(shoe_ids))
    end = as_of.isoformat()
    rows = (
        db.query(
            Run.shoe_id,
            func.sum(Run.km),
            func.count(Run.id),
            func.count(func.distinct(Run.date)),
            func.min(Run.date),
            func.max(Run.date),
            func.sum(
                case(
                    (
                        (Run.date >= (as_of - timedelta(days=29)).isoformat()) & (Run.date <= end),
                        Run.km,
                    ),
                    else_=0,
                )
            ),
            func.sum(
                case(
                    (
                        (Run.date >= (as_of - timedelta(days=89)).isoformat()) & (Run.date <= end),
                        Run.km,
                    ),
                    else_=0,
                )
            ),
            # Average pace over the shoe's timed road runs (SPEC-096).
            func.sum(case((Run.duration_seconds.isnot(None) & PACE_RUN, Run.duration_seconds), else_=0)),
            func.sum(case((Run.duration_seconds.isnot(None) & PACE_RUN, Run.km), else_=0)),
        )
        .filter(*scope)
        .group_by(Run.shoe_id)
        .all()
    )
    result: dict[int, dict] = {
        shoe_id: {
            "km": 0.0,
            "count": 0,
            "days": 0,
            "first": None,
            "last": None,
            "km_30": 0.0,
            "km_90": 0.0,
            "average_pace": None,
            "monthly": {},
            "recent": [],
        }
        for shoe_id in shoe_ids
    }
    for shoe_id, km, count, days, first, last, km_30, km_90, timed_seconds, timed_km in rows:
        result[shoe_id].update(
            km=km, count=count, days=days, first=first, last=last, km_30=km_30, km_90=km_90,
            average_pace=pace_seconds_per_km(timed_seconds, timed_km),
        )

    if not include_details:
        return result

    _add_shoe_details(db, user_id, shoe_ids, as_of, result)
    return result


def _add_shoe_details(db: Session, user_id: int, shoe_ids: list[int], as_of: date, result: dict[int, dict]) -> None:
    """Add the bounded calendar history and latest twelve runs for each shoe."""
    scope = (Run.user_id == user_id, Run.shoe_id.in_(shoe_ids))

    month_index = as_of.year * 12 + as_of.month - 1
    start_year, start_month = divmod(month_index - 11, 12)
    next_year, next_month = divmod(month_index + 1, 12)
    month = func.substr(Run.date, 1, 7)
    for shoe_id, key, km, count in (
        db.query(Run.shoe_id, month, func.sum(Run.km), func.count(Run.id))
        .filter(
            *scope,
            Run.date >= f"{start_year:04d}-{start_month + 1:02d}-01",
            Run.date < f"{next_year:04d}-{next_month + 1:02d}-01",
        )
        .group_by(Run.shoe_id, month)
        .all()
    ):
        result[shoe_id]["monthly"][key] = {"km": km, "count": count}

    ranked = (
        db.query(
            Run.shoe_id,
            Run.id,
            Run.date,
            Run.km,
            Run.duration_seconds,
            Run.activity_type,
            func.row_number()
            .over(partition_by=Run.shoe_id, order_by=(Run.date.desc(), Run.id.desc()))
            .label("position"),
        )
        .filter(*scope)
        .subquery()
    )
    for row in (
        db.query(ranked.c.shoe_id, ranked.c.id, ranked.c.date, ranked.c.km, ranked.c.duration_seconds,
                 ranked.c.activity_type)
        .filter(
            ranked.c.position <= 12,
        )
        .order_by(ranked.c.shoe_id, ranked.c.date.desc(), ranked.c.id.desc())
        .all()
    ):
        result[row.shoe_id]["recent"].append(
            {"id": row.id, "date": row.date, "km": round_metric(float(row.km), 2),
             "pace_seconds_per_km": pace_seconds_per_km(row.duration_seconds, float(row.km)),
             # The shoe's own history lists every activity, labelled (SPEC-098).
             "activity_type": row.activity_type}
        )


def forecasts_for_shoes(
    db: Session, user_id: int, shoes: Sequence[Shoe], *, today: date | None = None
) -> dict[int, ShoeForecast]:
    """Batch recent mileage in one scoped query, never one query per shoe."""
    rows = [shoe for shoe in shoes if shoe.user_id == user_id and not shoe.is_deleted]
    if not rows:
        return {}
    as_of = today or account_today(db, user_id)
    start = (as_of - timedelta(days=89)).isoformat()
    recent = func.sum(case((Run.date >= start, Run.km), else_=0))
    totals = {shoe_id: (km, count, first) for shoe_id, km, count, first in db.query(
        Run.shoe_id, recent, func.count(Run.id), func.min(Run.date)
    ).filter(
        Run.user_id == user_id,
        Run.shoe_id.in_([shoe.id for shoe in rows]),
        Run.date <= as_of.isoformat(),
    ).group_by(Run.shoe_id).all()}
    forecasts = {}
    for shoe in rows:
        km_90, count, first = totals.get(shoe.id, (0, 0, None))
        forecasts[shoe.id] = retirement_forecast(
            shoe, round_metric(km_90), as_of, has_runs=bool(count), first_run=first
        )
    return forecasts
