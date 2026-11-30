"""User-scoped weekly race training plan (SPEC-119).

The plan is a deterministic function of the race goal and the runner's own volume, so the
same data always gives the same plan and past weeks never move:

- The plan starts the runner's chosen number of weeks before race week (4–24, including race
  week); a goal saved without a choice stores `suggested_plan_weeks` (SPEC-125), so only goals
  saved before SPEC-125 may lack one and use the distance's default.
- Its baseline is the average weekly distance of the four weeks before the plan starts (or
  before this week, while the plan has not started), so it no longer changes once it starts.
- Build weeks grow at most 10% a week, every fourth week is a lighter recovery week, then the
  plan tapers into race week. The long run grows the same way, is at most half the week, and
  the last full long run ends at least two weeks before the race (as race readiness asks).
  A long run that already exceeds the distance's usual peak is kept, never cut (SPEC-122).
- A week whose two previous weeks reached less than 60% of their distance starts again from
  what was actually run (SPEC-123); when both of them ran at least 10% more than planned, it
  continues from the runner's real volume instead (SPEC-150). The weeks after it grow from
  there, taper and race week included, and weeks that already started keep their targets, so
  only the weeks ahead move. The long run is only ever lowered this way, never raised.
- Every week suggests how many runs to do in each intensity zone (SPEC-124): build weeks one
  race-pace run plus one faster (5K/10K) or steady (half/full) run, a single race-pace run in
  light weeks and below 25 km, nothing extra in race week; the rest is easy running.
- Every week is split into runs (SPEC-151): as many a week as the runner ran on average in the
  baseline weeks (3–6), one long run, each quality run about a fifth of the week (at least 5 km)
  and easy runs sharing the rest (at least 3 km each); race week is the race plus easy runs.
  The zone counts follow these runs, with the long run as easy and the race at race pace.
- The runs keep the week easy (SPEC-152): a second quality run needs four runs a week, quality
  runs together are at most 40% of the week and each no longer than the long run or the race,
  easy runs never outgrow the long run (an easy run is added instead, up to six runs), and the
  runs add up to the week exactly.
- When the longest planned run stays below 75% of the race, the plan says which longer plan
  length or weekly base would reach it (SPEC-122).
- After the race the plan stays, with race week judged as well, until the runner sets the next
  race (SPEC-153).

Volume counts every training activity (`TRAINING_RUN`); the AI coach only explains the numbers.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy.orm import Session

from backend import models
from backend.read_models.race_readiness import (
    LONG_RUN_SHARE,
    ZONES,
    goal_pace,
    race_readiness,
    zone_for,
)
from backend.read_models.rounding import round_metric
from backend.read_models.run_statistics import TRAINING_RUN
from backend.run_metrics import PACE_ACTIVITY_TYPES

BASELINE_WEEKS = 4
# A beginner still gets a plan: the baseline is never below this weekly distance.
MIN_BASE_KM = 15
MIN_LONG_KM = 5
WEEKLY_GROWTH = 1.10
# Peak volume is at most 50% above the baseline, however long the plan is, unless the runner
# already runs more (SPEC-150).
MAX_PEAK_GROWTH = 1.5
RECOVERY_EVERY = 4
RECOVERY_SHARE = 0.8
LONG_RUN_MAX_SHARE = 0.5
RACE_WEEK_EASY_SHARE = 0.3
# A week counts as done at 90% of its distance and long run, as partly done at 60%.
DONE_SHARE = 0.9
PARTIAL_SHARE = 0.6
# A week looks back at this many finished weeks before it adapts (SPEC-123).
ADAPT_WEEKS = 2
# Both finished weeks ran at least this share of their target: plan from the real volume (SPEC-150).
RAISE_SHARE = 1.1


# Weeks below this distance get a single quality run (SPEC-124).
TWO_QUALITY_MIN_KM = 25
# Each week is split into the runner's own number of runs, within these bounds (SPEC-151).
MIN_RUNS_PER_WEEK = 3
MAX_RUNS_PER_WEEK = 6
# A quality run is about this share of the week but at least 5 km; an easy run is at least 3 km.
QUALITY_SHARE = 0.2
MIN_QUALITY_KM = 5
MIN_EASY_KM = 3
# Quality runs together are at most this share of the week (SPEC-152).
MAX_QUALITY_SHARE = 0.4
# The intensity zone of the runs that are not named after one (SPEC-151).
RUN_ZONES = {"long": "easy", "event": "race"}

MIN_PLAN_WEEKS = 4
MAX_PLAN_WEEKS = 24
# The highest weekly base the long-run suggestion searches (SPEC-122).
MAX_SUGGESTED_BASE_KM = 150


@dataclass(frozen=True)
class Profile:
    weeks: int
    peak_km: int
    long_peak_km: int
    taper: tuple[float, ...]  # share of peak volume in each week between the build and race week
    second_quality: str  # the zone of a build week's second quality run (SPEC-124)


# Upper distance (km) for each profile: 5K, 10K, half and full marathon.
PROFILES = (
    (5.5, Profile(weeks=8, peak_km=30, long_peak_km=10, taper=(0.7,), second_quality="fast")),
    (10.5, Profile(weeks=10, peak_km=40, long_peak_km=14, taper=(0.7,), second_quality="fast")),
    (21.5, Profile(weeks=12, peak_km=50, long_peak_km=19, taper=(0.75,), second_quality="steady")),
    (float("inf"), Profile(weeks=16, peak_km=65, long_peak_km=32, taper=(0.8, 0.6), second_quality="steady")),
)


def profile_for(distance_km: float) -> Profile:
    return next(profile for limit, profile in PROFILES if distance_km <= limit)


def suggested_plan_weeks(distance_km: float, race_day: date, today: date) -> int:
    """The weeks left until race week, at most the distance's default (SPEC-125).

    A goal saved without a length stores this, as the race goal form does, so the plan start
    is fixed when the goal is saved instead of moving as the race comes closer.
    """
    weeks_until_race = (_monday(race_day) - _monday(today)).days // 7 + 1
    return max(MIN_PLAN_WEEKS, min(profile_for(distance_km).weeks, weeks_until_race))


def _km(value: float) -> int:
    return int(round_metric(value, 0))


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _adapted(weeks: list[dict], recent: list[tuple[float, float]], volume: float,
             long: float) -> tuple[str, float, float] | None:
    """Move the volume to what the last finished weeks actually ran, or None to keep the plan.

    Weeks that fell short lower volume and long run to what was run (SPEC-123). Weeks that both
    ran at least 10% more raise the volume by the smaller of the two overshoots, so the plan never
    asks for more than was already run twice; the long run keeps its own growth (SPEC-150).
    """
    planned = weeks[-ADAPT_WEEKS:]
    actual = sum(km for km, _ in recent)
    if actual < sum(week["km"] for week in planned) * PARTIAL_SHARE:
        volume = min(volume, max(MIN_BASE_KM, actual / ADAPT_WEEKS))
        longest = max(MIN_LONG_KM, max(longest for _, longest in recent))
        return "lowered", volume, min(long, longest, volume * LONG_RUN_MAX_SHARE)
    overshoot = min(km / max(week["km"], 1) for (km, _), week in zip(recent, planned, strict=True))
    if overshoot >= RAISE_SHARE:
        return "raised", volume * overshoot, long
    return None


def _planned_weeks(profile: Profile, total: int, base: float, long_base: float, distance: float,
                   finished: list[tuple[float, float]] | None = None) -> list[dict]:
    """Weekly targets; `finished` holds the (distance, longest run) of plan weeks that have ended.

    Every week decides on its Monday from finished weeks only, so a started week never moves.
    """
    finished = finished or []
    # Taper and race week follow the highest volume the plan reaches, so a short plan never
    # tapers above its own peak week (SPEC-121).
    peak = max(base, min(profile.peak_km, base * MAX_PEAK_GROWTH))
    # A long run already above the distance's usual peak is kept, never cut (SPEC-122).
    long_peak = max(profile.long_peak_km, long_base)
    build_count = total - len(profile.taper) - 1
    weeks: list[dict] = []
    volume, long = base, long_base
    # Weeks judged after an adjustment are both planned from it, so one change counts once.
    next_check = ADAPT_WEEKS
    for index in range(total):
        adapted = None
        if next_check <= index <= len(finished):
            adapted = _adapted(weeks, finished[index - ADAPT_WEEKS:index], volume, long)
        kind = adapted[0] if adapted else None
        if adapted:
            _, volume, long = adapted
            # A raised volume is kept: later weeks never plan below what was already run.
            peak = max(peak, volume)
            next_check = index + ADAPT_WEEKS
        if index < build_count:
            recovery = index % RECOVERY_EVERY == RECOVERY_EVERY - 1 and index != build_count - 1
            if index and not recovery:
                volume, long = _grown(volume, long, peak, long_peak, kind)
            week = _build_week(volume, long, recovery)
        else:
            week = _closing_week(profile, index - build_count, volume, long, distance)
        weeks.append({**week, "adjusted": kind == "lowered", "raised": kind == "raised"})
    if build_count and weeks[build_count - 1]["phase"] == "build":
        weeks[build_count - 1]["phase"] = "peak"
    return weeks


def _grown(volume: float, long: float, peak: float, long_peak: float, kind: str | None) -> tuple[float, float]:
    """A build week's volume and long run: 10% more each, except what the week just adapted.

    A lowered week keeps both (SPEC-123); a raised week keeps its volume, but its long run
    still grows by its own rule (SPEC-150). The long run is never more than half the week.
    """
    if kind is None:
        volume = min(peak, volume * WEEKLY_GROWTH)
    if kind != "lowered":
        long = min(long_peak, max(long * WEEKLY_GROWTH, long + 1))
    return volume, min(long, volume * LONG_RUN_MAX_SHARE)


def _build_week(volume: float, long: float, recovery: bool) -> dict:
    share = RECOVERY_SHARE if recovery else 1
    return {"phase": "recovery" if recovery else "build", "km": _km(volume * share), "long_km": _km(long * share)}


def _closing_week(profile: Profile, offset: int, volume: float, long: float, distance: float) -> dict:
    """A taper week (by its offset after the build) or race week, scaled from the volume reached."""
    if offset < len(profile.taper):
        share = profile.taper[offset]
        return {"phase": "taper", "km": _km(volume * share), "long_km": _km(long * share)}
    return {"phase": "race", "km": _km(volume * RACE_WEEK_EASY_SHARE + distance), "long_km": round_metric(distance, 1)}


def _longest_planned(weeks: list[dict]) -> float:
    return max(week["long_km"] for week in weeks if week["phase"] != "race")


def _long_run_options(profile: Profile, total: int, base: float, long_base: float, distance: float,
                      threshold: float, weeks_until_race: int, started: bool) -> tuple[int | None, int | None]:
    """The shortest plan length and the lowest weekly base whose plan reaches `threshold` (SPEC-122).

    A longer plan is only offered while it can still start this week or later, and a higher base
    only before the plan starts, because a started plan keeps its baseline.
    """
    def reaches(weeks: int, weekly: float, long: float) -> bool:
        return _longest_planned(_planned_weeks(profile, weeks, weekly, long, distance)) >= threshold

    longer = next((weeks for weeks in range(total + 1, min(MAX_PLAN_WEEKS, weeks_until_race) + 1)
                   if reaches(weeks, base, long_base)), None)
    if started:
        return longer, None
    # A higher base keeps the runner's own long-run share of the week.
    share = long_base / base
    higher = next((weekly for weekly in range(int(base) + 1, MAX_SUGGESTED_BASE_KM + 1)
                   if reaches(total, weekly, max(MIN_LONG_KM, weekly * share))), None)
    return longer, higher


def _quality_runs(profile: Profile, week: dict, per_week: int) -> dict[str, int]:
    """Suggested runs per intensity zone for one week; the rest of the week is easy (SPEC-124).

    The second quality run needs four runs a week, so every week keeps an easy run (SPEC-152).
    """
    counts = {key: 0 for key, _, _, _ in ZONES}
    if week["phase"] == "race":
        return counts
    counts["race"] = 1
    if week["phase"] in {"build", "peak"} and week["km"] >= TWO_QUALITY_MIN_KM and per_week > MIN_RUNS_PER_WEEK:
        counts[profile.second_quality] += 1
    return counts


def runs_per_week(baseline_runs: int) -> int:
    """The runner's average runs a week in the baseline weeks, 3 to 6 (SPEC-151)."""
    return max(MIN_RUNS_PER_WEEK, min(MAX_RUNS_PER_WEEK, int(baseline_runs / BASELINE_WEEKS + 0.5)))


def _tenths(km: float) -> int:
    return int(round_metric(km * 10, 0))


def _split(tenths: int, count: int) -> list[float]:
    """`tenths` (0.1 km) as `count` runs that add up exactly (SPEC-152).

    Equal runs when tenths allow it; otherwise whole kilometres when the total is whole (5, 4, 4
    rather than 4.4, 4.3, 4.3), else tenths as equal as possible, the longer runs first.
    """
    unit = 10 if tenths % count and not tenths % 10 else 1
    each, extra = divmod(tenths // unit, count)
    return [(each + (index < extra)) * unit / 10 for index in range(count)]


def _easy_runs(tenths: int, slots: int) -> list[dict]:
    """`tenths` (0.1 km) as at most `slots` easy runs of at least 3 km (a single shorter one when less is left)."""
    if tenths <= 0 or slots <= 0:
        return []
    count = max(1, min(slots, tenths // (MIN_EASY_KM * 10)))
    return [{"kind": "easy", "km": km} for km in _split(tenths, count)]


def _quality_tenths(week: dict, kinds: int, distance: float) -> int:
    """Each quality run's distance in tenths (SPEC-151, SPEC-152).

    A fifth of the week and at least 5 km, but together at most 40% of the week and each no
    longer than the long run or the race; what is left of the week never goes to them. A quality
    run gives up its 5 km before the easy run beside it drops under 3 km.
    """
    long, rest = _tenths(week["long_km"]), _tenths(week["km"] - week["long_km"])
    # The 40% share is rounded down to whole kilometres, like the fifth of the week.
    share = int(week["km"] * MAX_QUALITY_SHARE / kinds) * 10
    cap = min(long, _tenths(distance), share, rest // kinds)
    quality = min(cap, max(MIN_QUALITY_KM * 10, _tenths(_km(week["km"] * QUALITY_SHARE))))
    easy = rest - quality * kinds
    if 0 < easy < MIN_EASY_KM * 10:
        quality -= -(-(MIN_EASY_KM * 10 - easy) // kinds)
    return max(0, quality)


def _week_runs(week: dict, quality: dict[str, int], per_week: int, distance: float) -> list[dict]:
    """The week's suggested runs: the long run, quality runs, then easy runs sharing the rest (SPEC-151).

    Together they add up to the week's distance exactly (SPEC-152).
    """
    if week["phase"] == "race":
        event = round_metric(distance, 1)
        return [{"kind": "event", "km": event}, *_easy_runs(_tenths(week["km"] - event), per_week - 1)]
    kinds = [key for key, count in quality.items() if key != "easy" for _ in range(count)]
    slots = per_week - 1 - len(kinds)
    each = _quality_tenths(week, len(kinds), distance) if kinds else 0
    easy, long = _tenths(week["km"] - week["long_km"]) - each * len(kinds), _tenths(week["long_km"])
    if easy > slots * long:
        # Easy runs never outgrow the long run: add easy runs instead, up to six runs a week.
        slots = min(MAX_RUNS_PER_WEEK - 1 - len(kinds), -(-easy // long))
    return [{"kind": "long", "km": week["long_km"]},
            *({"kind": kind, "km": each / 10} for kind in kinds), *_easy_runs(easy, slots)]


def _week_targets(profile: Profile, week: dict, per_week: int, distance: float) -> dict:
    """A week's runs and the suggested runs per intensity zone they add up to (SPEC-124, SPEC-151)."""
    runs = _week_runs(week, _quality_runs(profile, week, per_week), per_week, distance)
    counts = {key: 0 for key, _, _, _ in ZONES}
    for run in runs:
        counts[RUN_ZONES.get(run["kind"], run["kind"])] += 1
    return {"runs": runs, "quality_runs": counts}


def _zone_runs(timed_runs: list[tuple[date, float, int]], pace_goal: float) -> dict[str, int]:
    """Road runs with a time per intensity zone, the same zones as the readiness chart (SPEC-121)."""
    counts = {key: 0 for key, _, _, _ in ZONES}
    for _, km, seconds in timed_runs:
        counts[zone_for(seconds / km, pace_goal)] += 1
    return counts


def _status(week: dict, start: date, as_of: date, race_over: bool) -> str:
    """A week's status; once the race is over, race week is judged too, even before its Sunday (SPEC-153)."""
    if start > as_of:
        return "upcoming"
    if start + timedelta(days=6) >= as_of and not race_over:
        return "current"
    done_km = week["actual_km"] >= week["km"] * DONE_SHARE
    if done_km and week["actual_longest_km"] >= week["long_km"] * DONE_SHARE:
        return "done"
    return "partial" if week["actual_km"] >= week["km"] * PARTIAL_SHARE else "missed"


def build_plan(goal: dict, runs: list[tuple[date, float]], as_of: date,
               timed_runs: list[tuple[date, float, int]] | None = None) -> dict:
    """The weekly plan for `goal`, with each started week's actual distance.

    `timed_runs` are the road runs with a time, counted per intensity zone in started weeks.
    After the race the plan stays, every week judged, until the runner sets the next race (SPEC-153).
    """
    race_day = date.fromisoformat(goal["race_date"])
    race_over = race_day < as_of
    distance = float(goal["distance_km"])
    profile = profile_for(distance)
    total = goal.get("plan_weeks") or profile.weeks
    race_monday = _monday(race_day)
    start = race_monday - timedelta(weeks=total - 1)
    baseline_end = min(start, _monday(as_of))
    baseline_runs = [km for day, km in runs if baseline_end - timedelta(weeks=BASELINE_WEEKS) <= day < baseline_end]
    baseline = sum(baseline_runs) / BASELINE_WEEKS
    base = max(baseline, MIN_BASE_KM)
    long_base = max(MIN_LONG_KM, min(max(baseline_runs, default=0.0), base * LONG_RUN_MAX_SHARE))
    per_week = runs_per_week(len(baseline_runs))
    starts =[start + timedelta(weeks=offset) for offset in range(total)]
    actuals = []
    for week_start in starts:
        rows = [km for day, km in runs if week_start <= day <= min(week_start + timedelta(days=6), as_of)]
        actuals.append((round_metric(sum(rows)), round_metric(max(rows, default=0.0))))
    finished = [actual for week_start, actual in zip(starts, actuals, strict=True)
                if week_start + timedelta(days=6) < as_of]
    weeks = []
    planned_weeks = _planned_weeks(profile, total, base, long_base, distance, finished)
    for offset, (week_start, planned, (actual_km, longest)) in enumerate(zip(starts, planned_weeks, actuals, strict=True)):
        week_end = min(week_start + timedelta(days=6), as_of)
        timed = [run for run in timed_runs or [] if week_start <= run[0] <= week_end]
        week = {"week": offset + 1, "week_start": week_start.isoformat(), **planned,
                **_week_targets(profile, planned, per_week, distance), "actual_km": actual_km,
                "actual_longest_km": longest, "zone_runs": _zone_runs(timed, goal_pace(goal))}
        week["status"] = _status(week, week_start, as_of, race_over)
        weeks.append(week)
    longest_planned = _longest_planned(weeks)
    long_threshold = round_metric(distance * LONG_RUN_SHARE, 1)
    weeks_until_race = (race_monday - _monday(as_of)).days // 7 + 1
    longer, higher = (None, None)
    if longest_planned < long_threshold:
        longer, higher = _long_run_options(profile, total, base, long_base, distance, long_threshold,
                                           weeks_until_race, start <= as_of)
    return {
        "weeks_total": total,
        "weeks_chosen": goal.get("plan_weeks") is not None,
        "default_weeks": profile.weeks,
        "weeks_until_race": weeks_until_race,
        "start_date": start.isoformat(),
        "started": start <= as_of,
        "race_over": race_over,
        "baseline_km": round_metric(baseline, 1),
        "baseline_start": (baseline_end - timedelta(weeks=BASELINE_WEEKS)).isoformat(),
        "baseline_end": (baseline_end - timedelta(days=1)).isoformat(),
        "runs_per_week": per_week,
        "peak_km": max(week["km"] for week in weeks if week["phase"] != "race"),
        "longest_planned_km": longest_planned,
        "long_threshold_km": long_threshold,
        "long_below_threshold": longest_planned < long_threshold,
        "long_weeks_needed": longer,
        "long_base_needed_km": higher,
        "weeks_done": sum(week["status"] == "done" for week in weeks),
        "weeks_past": sum(week["status"] in {"done", "partial", "missed"} for week in weeks),
        "weeks": weeks,
    }


def race_preparation(db: Session, user_id: int, as_of: date) -> dict:
    """Race readiness (SPEC-065) plus the weekly plan; `plan` is None only without a goal (SPEC-153)."""
    readiness = race_readiness(db, user_id, as_of)
    goal = readiness["goal"]
    return {**readiness, "plan": None if goal is None else _race_plan(db, user_id, goal, as_of)}


def _race_plan(db: Session, user_id: int, goal: dict, as_of: date) -> dict:
    rows = (
        db.query(models.Run.date, models.Run.km, models.Run.duration_seconds, models.Run.activity_type)
        .filter(models.Run.user_id == user_id, TRAINING_RUN, models.Run.date <= as_of.isoformat())
        .all()
    )
    runs = [(date.fromisoformat(day), float(km)) for day, km, _, _ in rows]
    # Pace zones use road runs only, like race readiness (SPEC-096).
    timed = [(date.fromisoformat(day), float(km), seconds) for day, km, seconds, kind in rows
             if seconds and kind in PACE_ACTIVITY_TYPES]
    return build_plan(goal, runs, as_of, timed)
