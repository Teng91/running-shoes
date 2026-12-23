"""User-scoped run lists, calendar summaries and import history, independent of transport."""

from calendar import monthrange

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from backend import models
from backend.read_models.rounding import round_metric
from backend.read_models.run_statistics import PACE_RUN, TRAINING_RUN, month_bounds
from backend.run_metrics import pace_seconds_per_km


def month_run_summary(db: Session, user_id: int, year: int, month: int) -> dict:
    """The run page's month: calendar, shoe usage and totals of training runs only.

    Hikes and walks wear the shoe but are not runs, so they stay off the run
    calendar and the month's shoe split (SPEC-096, SPEC-098); the run list still
    shows them so they can be edited.
    """
    start, end = month_bounds(year, month)
    rows = (
        db.query(
            models.Run.date, models.Run.shoe_id, func.sum(models.Run.km), func.count(models.Run.id)
        )
        .filter(
            models.Run.user_id == user_id,
            TRAINING_RUN,
            models.Run.date >= start,
            models.Run.date <= end,
        )
        .group_by(models.Run.date, models.Run.shoe_id)
        .order_by(models.Run.date, models.Run.shoe_id)
        .all()
    )
    calendar: dict[str, dict] = {}
    shoes: dict[int, dict] = {}
    for day, shoe_id, km, count in rows:
        daily = calendar.setdefault(day, {"date": day, "km": 0.0, "count": 0, "shoes": []})
        daily["km"] = round_metric(daily["km"] + km, 2)
        daily["count"] += count
        daily["shoes"].append({"shoe_id": shoe_id, "km": round_metric(km, 2), "count": count})
        shoe = shoes.setdefault(shoe_id, {"shoe_id": shoe_id, "km": 0.0, "count": 0})
        shoe["km"] = round_metric(shoe["km"] + km, 2)
        shoe["count"] += count
    timed_seconds, timed_km, timed_count = db.query(
        func.sum(models.Run.duration_seconds), func.sum(models.Run.km), func.count(models.Run.id)
    ).filter(
        models.Run.user_id == user_id,
        PACE_RUN,
        models.Run.date >= start,
        models.Run.date <= end,
        models.Run.duration_seconds.isnot(None),
    ).one()
    return {
        "year": year,
        "month": month,
        "total_km": round_metric(sum(day["km"] for day in calendar.values()), 2),
        "run_count": sum(day["count"] for day in calendar.values()),
        "run_days": len(calendar),
        "calendar": list(calendar.values()),
        "shoe_usage": sorted(shoes.values(), key=lambda row: (-row["km"], row["shoe_id"])),
        # SPEC-060: time-weighted over the runs that have a moving time.
        "timed_run_count": int(timed_count or 0),
        "average_pace_seconds_per_km": pace_seconds_per_km(timed_seconds, timed_km),
    }


def year_run_summary(db: Session, user_id: int, year: int) -> dict:
    """Return a compact annual matrix without materializing individual runs."""
    month = func.substr(models.Run.date, 6, 2)
    rows = db.query(
        month, models.Run.shoe_id, func.sum(models.Run.km), func.count(models.Run.id)
    ).filter(
        models.Run.user_id == user_id,
        TRAINING_RUN,
        models.Run.date >= f"{year:04d}-01-01",
        models.Run.date <= f"{year:04d}-12-31",
    ).group_by(month, models.Run.shoe_id).order_by(month, models.Run.shoe_id).all()
    matrix: dict[int, list[float]] = {}
    totals = [0.0] * 12
    count = 0
    for number, shoe_id, km, run_count in rows:
        index = int(number) - 1
        matrix.setdefault(shoe_id, [0.0] * 12)[index] = round_metric(km, 2)
        totals[index] += km
        count += run_count
    return {
        "year": year,
        "total_km": round_metric(sum(totals), 2),
        "run_count": count,
        "monthly_km": [round_metric(km, 2) for km in totals],
        "shoes": [{"shoe_id": shoe_id, "monthly_km": kms} for shoe_id, kms in matrix.items()],
    }


def run_totals(db: Session, user_id: int) -> dict:
    """Every logged training run of the account, like Strava's running total (SPEC-070).

    Runs on deleted shoes still count: deleting a shoe never removes its runs.
    Hikes are not runs and stay out (SPEC-096).
    """
    count, km = (
        db.query(func.count(models.Run.id), func.coalesce(func.sum(models.Run.km), 0))
        .filter(models.Run.user_id == user_id, TRAINING_RUN)
        .one()
    )
    return {"run_count": int(count), "total_km": round_metric(float(km), 2)}


def list_runs(
    db: Session,
    user_id: int,
    *,
    year: int | None = None,
    month: int | None = None,
    day: int | None = None,
    limit: int | None = None,
    offset: int = 0,
) -> list[models.Run]:
    """Newest-first runs for an optional year, month or day (callers validate the combination)."""
    query = db.query(models.Run).filter(models.Run.user_id == user_id)
    if year is not None:
        if month is None:
            start, end = f"{year:04d}-01-01", f"{year:04d}-12-31"
        else:
            start, end = month_bounds(year, month)
        query = query.filter(models.Run.date >= start, models.Run.date <= end)
        if month is not None and day is not None:
            query = query.filter(models.Run.date == f"{year:04d}-{month:02d}-{day:02d}")
    query = query.order_by(models.Run.date.desc(), models.Run.id.desc()).offset(offset)
    if limit is not None:
        query = query.limit(limit)
    return query.all()


def is_calendar_day(year: int, month: int, day: int) -> bool:
    return day <= monthrange(year, month)[1]


def recent_strava_imports(db: Session, user_id: int, limit: int = 10) -> list[dict]:
    """The newest imports, each with the last Strava run on or before its range's end.

    SPEC-170: `latest_run_date` is where the next import starts. The end date usually is the day of
    the import, later than the export, so starting after it would skip the runs in between.
    """
    latest_run = (
        select(func.max(models.Run.date))
        .where(
            models.Run.user_id == user_id,
            models.Run.strava_id.is_not(None),
            or_(models.StravaImport.end_date == "", models.Run.date <= models.StravaImport.end_date),
        )
        .correlate(models.StravaImport)
        .scalar_subquery()
    )
    rows = (
        db.query(models.StravaImport, latest_run)
        .filter(models.StravaImport.user_id == user_id)
        .order_by(models.StravaImport.imported_at.desc(), models.StravaImport.id.desc())
        .limit(limit)
        .all()
    )
    return [{**{column.key: getattr(row, column.key) for column in models.StravaImport.__table__.columns},
             "latest_run_date": latest} for row, latest in rows]
