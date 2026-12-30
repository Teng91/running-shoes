"""How a week of the race training plan is run (SPEC-151, SPEC-152).

`race_plan.py` decides each week's distance and long run; this module only splits one week
into runs and counts the suggested runs per intensity zone they add up to:

- As many runs a week as the runner ran on average in the baseline weeks (3–6): one long run,
  one race-pace run, and in build and peak weeks of at least 25 km with four or more runs a week
  a second quality run (faster for 5K/10K, steady for the half and full marathon, SPEC-124).
- Each quality run is about a fifth of the week (at least 5 km), together at most 40% of the
  week and each no longer than the long run or the race; easy runs share the rest, at least
  3 km each and never longer than the long run (an easy run is added instead, up to six runs,
  quality runs give up the distance it needs to reach 3 km, SPEC-192, and if six runs still
  leave an easy run longer than the long run, that week's long run is raised in whole km until
  every easy run fits, TENG-96).
- Race week is the race plus easy runs. The runs add up to the week's distance exactly.

It is pure arithmetic over one planned week: no queries, dates or user data.
"""

from __future__ import annotations

from backend.read_models.race_readiness import ZONES
from backend.rounding import round_metric

# Weeks below this distance get a single quality run (SPEC-124).
TWO_QUALITY_MIN_KM = 25
# Each week is split into the runner's own number of runs, within these bounds (SPEC-151).
MIN_RUNS_PER_WEEK = 3
MAX_RUNS_PER_WEEK = 6
# A quality run is about this share of the week but at least 5 km; an easy run is at least 3 km.
QUALITY_SHARE = 0.2
MIN_QUALITY_KM = 5
MIN_EASY_KM = 3
# A quality run gives up distance to the easy runs only down to this much (SPEC-192).
MIN_SHORTENED_QUALITY_KM = 1
# Quality runs together are at most this share of the week (SPEC-152).
MAX_QUALITY_SHARE = 0.4
# The intensity zone of the runs that are not named after one (SPEC-151).
RUN_ZONES = {"long": "easy", "event": "race"}


def _whole_km(value: float) -> int:
    return int(round_metric(value, 0))


def _quality_runs(week: dict, second_quality: str, per_week: int) -> dict[str, int]:
    """Suggested runs per intensity zone for one week; the rest of the week is easy (SPEC-124).

    The second quality run needs four runs a week, so every week keeps an easy run (SPEC-152).
    """
    counts = {key: 0 for key, _, _, _ in ZONES}
    if week["phase"] == "race":
        return counts
    counts["race"] = 1
    if week["phase"] in {"build", "peak"} and week["km"] >= TWO_QUALITY_MIN_KM and per_week > MIN_RUNS_PER_WEEK:
        counts[second_quality] += 1
    return counts


def runs_per_week(baseline_runs: int, baseline_weeks: int) -> int:
    """The runner's average runs a week in the baseline weeks, 3 to 6 (SPEC-151)."""
    return max(MIN_RUNS_PER_WEEK, min(MAX_RUNS_PER_WEEK, int(baseline_runs / baseline_weeks + 0.5)))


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
    quality = min(cap, max(MIN_QUALITY_KM * 10, _tenths(_whole_km(week["km"] * QUALITY_SHARE))))
    easy = rest - quality * kinds
    if 0 < easy < MIN_EASY_KM * 10:
        quality -= -(-(MIN_EASY_KM * 10 - easy) // kinds)
    return max(0, quality)


def _given_to_easy_runs(easy: int, long: int, slots: int, quality: int, kinds: int) -> int:
    """Tenths each quality run gives up so that the easy runs can all fit under the long run (SPEC-192).

    Easy runs of at least 3 km may be too few to stay under a short long run: 5 km beside a 4 km
    long run is one run of 5. One more kilometre makes it two runs of 3.
    """
    needed = -(-easy // long) if long else 0
    short = needed * MIN_EASY_KM * 10 - easy
    if not kinds or short <= 0 or needed > slots:
        return 0
    given = -(-short // kinds)
    return given if quality - given >= MIN_SHORTENED_QUALITY_KM * 10 else 0


def _non_race_runs(km: float, long_km: float, kinds: list[str], per_week: int, distance: float) -> list[dict]:
    """The long, quality and easy runs of one non-race week for a fixed `long_km` (SPEC-151, SPEC-192)."""
    slots = per_week - 1 - len(kinds)
    each = _quality_tenths({"km": km, "long_km": long_km}, len(kinds), distance) if kinds else 0
    easy, long = _tenths(km - long_km) - each * len(kinds), _tenths(long_km)
    if easy > slots * long:
        # Easy runs never outgrow the long run: add easy runs instead, up to six runs a week.
        slots = min(MAX_RUNS_PER_WEEK - 1 - len(kinds), -(-easy // long))
    given = _given_to_easy_runs(easy, long, slots, each, len(kinds))
    each, easy = each - given, easy + given * len(kinds)
    return [{"kind": "long", "km": long_km},
            *({"kind": kind, "km": each / 10} for kind in kinds), *_easy_runs(easy, slots)]


def _week_runs(week: dict, quality: dict[str, int], per_week: int, distance: float) -> tuple[float, list[dict]]:
    """The week's long run and suggested runs (SPEC-151, SPEC-152, TENG-96).

    When six runs a week still leave an easy run longer than `long_km` (for example a daily
    runner with uniform distance), `long_km` is raised in whole km until every easy run fits.
    Together the runs add up to the week's distance exactly.
    """
    if week["phase"] == "race":
        event = round_metric(distance, 1)
        return week["long_km"], [{"kind": "event", "km": event},
                                 *_easy_runs(_tenths(week["km"] - event), per_week - 1)]
    kinds = [key for key, count in quality.items() if key != "easy" for _ in range(count)]
    long_km = week["long_km"]
    runs = _non_race_runs(week["km"], long_km, kinds, per_week, distance)
    while any(run["kind"] == "easy" and run["km"] > long_km for run in runs):
        long_km = int(long_km) + 1
        runs = _non_race_runs(week["km"], long_km, kinds, per_week, distance)
    return long_km, runs


def week_targets(week: dict, second_quality: str, per_week: int, distance: float) -> dict:
    """A week's long run, runs and the suggested runs per intensity zone they add up to (SPEC-124, SPEC-151).

    `week` is a planned week (`phase`, `km`, `long_km`), `second_quality` the zone of a build
    week's second quality run and `distance` the race distance in km.
    """
    long_km, runs = _week_runs(week, _quality_runs(week, second_quality, per_week), per_week, distance)
    counts = {key: 0 for key, _, _, _ in ZONES}
    for run in runs:
        counts[RUN_ZONES.get(run["kind"], run["kind"])] += 1
    return {"long_km": long_km, "runs": runs, "quality_runs": counts}
