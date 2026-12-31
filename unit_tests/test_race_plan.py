"""SPEC-119: deterministic weekly race training plan built from the runner's own volume."""

import json
from datetime import date, timedelta
from pathlib import Path

from backend import agent_planner, agent_tools
from backend.clock import local_today
from backend.models import RaceGoal, Run
from backend.read_models.race_plan import (
    MAX_PLAN_WEEKS,
    MIN_PLAN_WEEKS,
    PROFILES,
    build_plan,
    profile_for,
    race_preparation,
    suggested_plan_weeks,
)
from backend.tools import db_tools
from unit_tests.test_run_pace import client, headers, owner

__all__ = ["client"]

HALF = {"race_name": "示範半馬", "race_date": "2027-02-21", "distance_km": 21.0975, "target_seconds": 7200,
        "reference_distance_km": None, "reference_seconds": None, "reference_temperature_c": None}


def weekly_runs(start: date, end: date, weekly_km: float) -> list[tuple[date, float]]:
    """Tuesday and Thursday a quarter of the week each, Sunday the other half."""
    runs, day = [], start
    while day < end:
        if day.weekday() in (1, 3):
            runs.append((day, weekly_km * 0.25))
        elif day.weekday() == 6:
            runs.append((day, weekly_km * 0.5))
        day += timedelta(days=1)
    return runs


def test_plan_builds_from_the_baseline_with_recovery_taper_and_race_week():
    plan = build_plan(HALF, weekly_runs(date(2026, 9, 1), date(2026, 11, 26), 30), date(2026, 11, 25))

    assert profile_for(21.0975).weeks == plan["weeks_total"] == len(plan["weeks"]) == 12
    assert (plan["start_date"], plan["started"]) == ("2026-11-30", False)
    assert (plan["baseline_km"], plan["baseline_start"], plan["baseline_end"]) == (30, "2026-10-26", "2026-11-22")
    assert [week["phase"] for week in plan["weeks"]] == [
        "build", "build", "build", "recovery", "build", "build", "build", "recovery", "build", "peak", "taper", "race"]
    assert [week["km"] for week in plan["weeks"]] == [30, 33, 36, 29, 40, 44, 45, 36, 45, 45, 34, 35]
    assert [week["long_km"] for week in plan["weeks"]] == [15, 17, 18, 15, 19, 19, 19, 15, 19, 19, 14, 21.1]
    assert plan["peak_km"] == 45, "peak volume is at most 50% above the baseline"
    assert (plan["longest_planned_km"], plan["long_threshold_km"], plan["long_below_threshold"]) == (19, 15.8, False)
    # Build weeks grow by at most 10%; the long run is never more than half the week.
    for previous, week in zip(plan["weeks"], plan["weeks"][1:], strict=False):
        if week["phase"] in {"build", "peak"} and previous["phase"] in {"build", "peak"}:
            assert week["km"] <= previous["km"] * 1.1 + 0.5
    assert all(week["long_km"] <= week["km"] / 2 + 0.5 for week in plan["weeks"] if week["phase"] != "race")
    assert all(week["status"] == "upcoming" for week in plan["weeks"])


def test_a_beginner_gets_a_floor_and_a_warning_that_long_runs_stay_short():
    plan = build_plan({**HALF, "race_date": "2027-03-21", "distance_km": 42.195}, [], date(2026, 11, 25))
    assert plan["weeks_total"] == 16 and plan["baseline_km"] == 0
    assert plan["weeks"][0]["km"] == 15 and plan["weeks"][0]["long_km"] == 5
    assert plan["long_below_threshold"] is True and plan["longest_planned_km"] < plan["long_threshold_km"]
    assert [week["phase"] for week in plan["weeks"][-3:]] == ["taper", "taper", "race"]


def test_started_weeks_compare_actual_distance_and_past_weeks_never_move():
    goal = {**HALF, "race_date": "2026-12-27", "distance_km": 10}  # 10 weeks from Monday 2026-10-19
    runs = weekly_runs(date(2026, 9, 1), date(2026, 10, 19), 20)
    runs += [(date(2026, 10, 21), 10), (date(2026, 10, 25), 10)]   # week 1: 20 of 20 km, long 10 → done
    runs += [(date(2026, 10, 27), 14)]                              # week 2: 14 of 22 km → partial
    runs += [(date(2026, 11, 4), 5)]                                # week 3: 5 of 24 km → missed
    runs += [(date(2026, 11, 10), 6), (date(2026, 11, 30), 30)]     # current week; a future run is ignored
    plan = build_plan(goal, runs, date(2026, 11, 11))

    assert (plan["start_date"], plan["started"], plan["baseline_km"]) == ("2026-10-19", True, 20)
    first = plan["weeks"][:4]
    # Weeks 2 and 3 reached 19 of 46 km, so the current week starts again from 15 km (SPEC-123).
    assert [(week["km"], week["long_km"]) for week in first] == [(20, 10), (22, 11), (24, 12), (12, 6)]
    assert [week["adjusted"] for week in first] == [False, False, False, True]
    assert [week["status"] for week in first] == ["done", "partial", "missed", "current"]
    assert [week["actual_km"] for week in first] == [20, 14, 5, 6]
    assert first[0]["actual_longest_km"] == 10
    assert (plan["weeks_done"], plan["weeks_past"]) == (1, 3)

    later = build_plan(goal, runs, date(2026, 12, 2))
    assert later["baseline_km"] == 20, "the baseline is fixed"
    assert [week["km"] for week in later["weeks"][:4]] == [week["km"] for week in first], "started weeks never move"
    assert later["weeks"][3]["status"] == "missed"


def test_weeks_ahead_restart_from_what_was_run_after_a_shortfall():
    # SPEC-123: ten weeks before a 10K (from Monday 2026-10-19) on 20 km weeks.
    goal = {**HALF, "race_date": "2026-12-27", "distance_km": 10}
    runs = weekly_runs(date(2026, 9, 1), date(2026, 10, 26), 20)
    before = build_plan(goal, runs, date(2026, 10, 28))
    assert [week["km"] for week in before["weeks"]] == [20, 22, 24, 19, 27, 29, 30, 30, 21, 19]
    assert not any(week["adjusted"] for week in before["weeks"])

    # Week 2 ran nothing, so on its Monday week 3 starts again from the 15 km floor.
    stopped = [*runs, (date(2026, 11, 3), 6), (date(2026, 11, 7), 6)]
    plan = build_plan(goal, stopped, date(2026, 11, 3))
    assert [(week["km"], week["long_km"], week["adjusted"]) for week in plan["weeks"][:5]] == [
        (20, 10, False), (22, 11, False), (15, 8, True), (12, 6, False), (17, 8, False)]
    assert plan["weeks"][2]["status"] == "current"
    assert plan["weeks"][-2]["km"] < before["weeks"][-2]["km"], "taper and race week follow the lower volume"

    # Running the lowered weeks keeps the plan growing from there; one gap lowers it only once.
    back = [*stopped, (date(2026, 11, 12), 6), (date(2026, 11, 15), 6), (date(2026, 11, 18), 8), (date(2026, 11, 22), 9)]
    resumed = build_plan(goal, back, date(2026, 11, 25))
    assert [week["status"] for week in resumed["weeks"][2:5]] == ["partial", "done", "done"]
    assert [(week["km"], week["adjusted"]) for week in resumed["weeks"][2:6]] == [(15, True), (12, False), (17, False), (18, False)]
    assert [week["km"] for week in resumed["weeks"][:3]] == [week["km"] for week in plan["weeks"][:3]], "started weeks never move"


def test_a_short_plan_follows_a_runner_who_runs_more_into_taper_and_race_week():
    # SPEC-150: the reported 4-week half marathon plan from 33 km, with 41 km run in weeks 1 and 2.
    goal = {**HALF, "race_date": "2026-12-06", "plan_weeks": 4}
    runs = weekly_runs(date(2026, 10, 12), date(2026, 11, 9), 33)
    runs += weekly_runs(date(2026, 11, 9), date(2026, 11, 23), 41)
    runs += [(date(2026, 11, 24), 10), (date(2026, 11, 27), 10), (date(2026, 11, 29), 10.4)]
    planned = [(week["phase"], week["km"], week["long_km"]) for week in build_plan(goal, runs[:12], date(2026, 11, 9))["weeks"]]
    assert planned == [("build", 33, 17), ("peak", 36, 18), ("taper", 27, 14), ("race", 32, 21.1)]

    # Both weeks ran over 10% more (41/33, 41/36), so the taper starts from 36 × 41/36 = 41 km.
    plan = build_plan(goal, runs, date(2026, 11, 25))
    weeks = [(week["phase"], week["km"], week["long_km"], week["raised"], week["adjusted"]) for week in plan["weeks"]]
    assert weeks == [("build", 33, 17, False, False), ("peak", 36, 18, False, False),
                     ("taper", 31, 14, True, False), ("race", 34, 21.1, False, False)]
    assert plan["weeks"][2]["status"] == "current"
    # The raised week has started, so race week stays put once the taper week is over.
    later = build_plan(goal, runs, date(2026, 11, 30))
    assert [week["km"] for week in later["weeks"]] == [week["km"] for week in plan["weeks"]]
    assert later["weeks"][2]["status"] == "partial", "the long run still counts toward done"

    # One big week is not enough: week 2 at its target keeps the plan.
    once = weekly_runs(date(2026, 10, 12), date(2026, 11, 16), 33) + weekly_runs(date(2026, 11, 9), date(2026, 11, 16), 8)
    once += weekly_runs(date(2026, 11, 16), date(2026, 11, 23), 36)
    kept = build_plan(goal, once, date(2026, 11, 25))
    assert [week["km"] for week in kept["weeks"]] == [33, 36, 27, 32]
    assert not any(week["raised"] for week in kept["weeks"])


def test_a_raised_volume_keeps_growing_from_what_was_run_but_never_the_long_run():
    # SPEC-150: a 10K plan from 20 km weeks (from Monday 2026-10-19) whose runner runs 36 km weeks.
    goal = {**HALF, "race_date": "2026-12-27", "distance_km": 10}
    runs = weekly_runs(date(2026, 9, 1), date(2026, 10, 19), 20) + weekly_runs(date(2026, 10, 19), date(2026, 11, 2), 36)
    before = build_plan(goal, runs[:-6], date(2026, 10, 19))
    assert [week["km"] for week in before["weeks"]] == [20, 22, 24, 19, 27, 29, 30, 30, 21, 19]

    plan = build_plan(goal, runs, date(2026, 11, 4))
    weeks = plan["weeks"]
    # Week 3 continues from 22 × 36/22 = 36 km instead of adding 10% to the plan; nothing grows above it.
    assert [week["km"] for week in weeks] == [20, 22, 36, 29, 36, 36, 36, 36, 25, 21]
    assert [week["raised"] for week in weeks] == [False, False, True] + [False] * 7
    assert plan["peak_km"] == 36, "a raised volume may pass the usual 50% cap"
    # The long run keeps its own 10% growth instead of jumping to the 18 km actually run.
    assert [week["long_km"] for week in weeks[:5]] == [10, 11, 12, 10, 13]
    # SPEC-152: three runs a week keep a single quality run, and the easy runs never outgrow the
    # 12 km long run, so the raised week adds an easy run.
    assert runs_of(weeks[2]) == [("long", 12), ("race", 7), ("easy", 8.5), ("easy", 8.5)]


def test_the_runner_chooses_how_many_weeks_the_plan_lasts():
    # Seven weeks before a half marathon: the default 12-week plan began five weeks ago.
    as_of = date(2027, 1, 6)
    default = build_plan(HALF, [], as_of)
    assert (default["weeks_total"], default["weeks_chosen"], default["default_weeks"]) == (12, False, 12)
    assert (default["start_date"], default["weeks_until_race"]) == ("2026-11-30", 7)
    chosen = build_plan({**HALF, "plan_weeks": 7}, [], as_of)
    assert (chosen["weeks_total"], chosen["weeks_chosen"], chosen["start_date"]) == (7, True, "2027-01-04")
    assert [week["phase"] for week in chosen["weeks"]] == [
        "build", "build", "build", "recovery", "peak", "taper", "race"]
    assert chosen["weeks"][0]["status"] == "current"
    full = build_plan({**HALF, "distance_km": 42.195, "plan_weeks": 4}, [], as_of)
    assert [week["phase"] for week in full["weeks"]] == ["peak", "taper", "taper", "race"]


def test_plan_weeks_are_saved_with_the_goal(client, db):
    user, _ = owner(db, "plan-weeks")
    saved = client.put("/api/race-goal", headers=headers(user), json={**HALF, "race_date": "2099-06-07", "plan_weeks": 9})
    assert saved.status_code == 200, saved.text
    assert saved.json()["plan_weeks"] == 9
    assert client.get("/api/race-goal", headers=headers(user)).json()["plan_weeks"] == 9
    assert race_preparation(db, user.id, date(2099, 4, 1))["plan"]["weeks_total"] == 9


def test_suggested_plan_weeks_follow_the_race_goal_form_rule():
    # Same rule as the form's suggestedPlanWeeks: the weeks left, at most the default, at least 4.
    today = date(2026, 11, 25)  # a Wednesday
    assert suggested_plan_weeks(21.0975, date(2026, 12, 27), today) == 5
    assert suggested_plan_weeks(21.0975, date(2027, 6, 6), today) == 12
    assert suggested_plan_weeks(42.195, date(2026, 11, 29), today) == 4
    assert suggested_plan_weeks(5, date(2026, 11, 20), today) == 4


def test_the_api_stores_suggested_plan_weeks_so_the_plan_start_stays_put(client, db):
    user, _ = owner(db, "plan-weeks-blank")
    today = local_today()
    race_day = today + timedelta(weeks=5)
    saved = client.put("/api/race-goal", headers=headers(user), json={**HALF, "race_date": race_day.isoformat()})
    assert saved.status_code == 200, saved.text
    assert saved.json()["plan_weeks"] == suggested_plan_weeks(HALF["distance_km"], race_day, today) == 6
    plan = race_preparation(db, user.id, today)["plan"]
    assert (plan["weeks_total"], plan["weeks"][0]["status"]) == (6, "current")
    # A week later the stored length keeps the same start instead of shrinking with the weeks left.
    later = race_preparation(db, user.id, today + timedelta(weeks=1))["plan"]
    assert (later["weeks_total"], later["start_date"]) == (6, plan["start_date"])


def test_a_short_plan_never_tapers_above_its_own_peak_and_counts_zones():
    # SPEC-121: four weeks before a half marathon from 33 km a week (the reported plan).
    goal = {**HALF, "race_date": "2026-12-06", "plan_weeks": 4}
    # Weeks 1 and 2 run 33 km as well, so the taper does not adapt (SPEC-123, SPEC-150).
    runs = weekly_runs(date(2026, 10, 12), date(2026, 11, 23), 33)
    goal_pace = HALF["target_seconds"] / HALF["distance_km"]  # 341 s/km
    timed = [(date(2026, 11, 10), 10, round(10 * (goal_pace + 60))),   # easy
             (date(2026, 11, 12), 8, round(8 * (goal_pace + 20))),     # steady
             (date(2026, 11, 15), 16, round(16 * goal_pace)),          # race pace
             (date(2026, 11, 13), 5, round(5 * (goal_pace - 30))),     # fast
             (date(2026, 11, 26), 6, round(6 * (goal_pace + 60)))]     # after as_of: ignored
    plan = build_plan(goal, runs, date(2026, 11, 25), timed)
    assert [(week["phase"], week["km"]) for week in plan["weeks"]] == [
        ("build", 33), ("peak", 36), ("taper", 27), ("race", 32)]
    peak = max(week["km"] for week in plan["weeks"] if week["phase"] in {"build", "peak"})
    assert all(week["km"] < peak for week in plan["weeks"] if week["phase"] == "taper")
    assert plan["weeks"][0]["zone_runs"] == {"easy": 1, "steady": 1, "race": 1, "fast": 1}
    assert plan["weeks"][2]["zone_runs"] == {"easy": 0, "steady": 0, "race": 0, "fast": 0}
    assert "race_pace_km" not in plan["weeks"][0]


def test_the_plan_stays_after_the_race_until_the_next_goal():
    # SPEC-153: a 4-week half marathon on Sunday 2026-12-06 from 33 km weeks, then the race itself.
    goal = {**HALF, "race_date": "2026-12-06", "plan_weeks": 4}
    runs = [*four_runs_a_week(date(2026, 10, 12), date(2026, 12, 6), 33), (date(2026, 12, 6), 21.3)]
    race_day = build_plan(goal, runs, date(2026, 12, 6))
    assert race_day["race_over"] is False and race_day["weeks"][-1]["status"] == "current"
    after = build_plan(goal, runs, date(2026, 12, 7))
    assert after["race_over"] is True
    assert (after["weeks"][-1]["actual_longest_km"], after["weeks"][-1]["status"]) == (21.3, "done")
    # The 15 km peak long run was 13.2 km, so week 2 stays partly done.
    assert [week["status"] for week in after["weeks"]] == ["done", "partial", "done", "done"]
    assert (after["weeks_past"], after["weeks_done"]) == (4, 3)
    # Months later the same plan is still there and no week moves; runs after race week are not counted.
    later = build_plan(goal, [*runs, (date(2027, 1, 10), 30)], date(2027, 3, 1))
    assert later["weeks"] == after["weeks"] and later["race_over"] is True
    # A Saturday race is judged the next day, before race week's Sunday.
    saturday = build_plan({**goal, "race_date": "2026-12-05"}, runs, date(2026, 12, 6))
    assert saturday["race_over"] is True and saturday["weeks"][-1]["status"] != "current"


def test_race_analytics_include_a_user_scoped_plan_that_ignores_hikes(client, db):
    user, shoe = owner(db, "plan-owner")
    other, other_shoe = owner(db, "plan-other")
    db.add(RaceGoal(user_id=user.id, version=1, **{**HALF, "race_date": "2026-03-29"}))
    db.add(Run(user_id=user.id, shoe_id=shoe.id, date="2026-01-01", km=12, activity_type="trail"))
    # Zones count timed road runs only: this timed trail run in week 1 is not counted.
    db.add(Run(user_id=user.id, shoe_id=shoe.id, date="2026-01-06", km=10, duration_seconds=3600, activity_type="trail"))
    db.add(Run(user_id=user.id, shoe_id=shoe.id, date="2026-01-07", km=10, duration_seconds=4000))
    db.add(Run(user_id=user.id, shoe_id=shoe.id, date="2026-01-02", km=40, activity_type="hike"))
    db.add(Run(user_id=other.id, shoe_id=other_shoe.id, date="2026-01-02", km=50))
    db.commit()

    # The plan starts Monday 2026-01-05; its baseline counts the trail run but not the hike.
    assert race_preparation(db, user.id, date(2026, 1, 5))["plan"]["baseline_km"] == 3
    plan = race_preparation(db, user.id, date(2026, 1, 8))["plan"]
    assert (plan["start_date"], plan["started"], plan["baseline_km"]) == ("2026-01-05", True, 3)
    assert plan["weeks"][0]["zone_runs"] == {"easy": 1, "steady": 0, "race": 0, "fast": 0}
    assert plan["weeks"][0]["actual_km"] == 20, "the trail run still counts toward distance"
    response = client.get("/api/analytics/race", headers=headers(user)).json()
    assert response["goal"]["race_date"] == "2026-03-29"
    assert response["plan"]["race_over"] is True, "the race is over by the real date, and the plan stays (SPEC-153)"
    assert client.get("/api/analytics/race", headers=headers(other)).json()["plan"] is None


def test_race_training_plan_tool_reads_the_same_plan(db):
    user, shoe = owner(db, "plan-tool")
    empty = json.loads(db_tools.race_training_plan(db, user.id))
    assert (empty["ok"], empty["goal"]) == (True, None) and "設定比賽" in empty["message"]

    race_day = local_today() + timedelta(weeks=6)
    db.add(RaceGoal(user_id=user.id, version=1, **{**HALF, "race_date": race_day.isoformat()}))
    db.add(Run(user_id=user.id, shoe_id=shoe.id, date=(local_today() - timedelta(days=10)).isoformat(), km=12))
    db.commit()
    result = json.loads(agent_tools.execute_tool("race_training_plan", {}, db, user.id))
    expected = race_preparation(db, user.id, local_today())
    assert result["tool"] == "race_training_plan" and result["plan"] == expected["plan"]
    assert result["plan"]["weeks"][-1]["phase"] == "race" and "plan.weeks.status" in result["field_definitions"]
    assert "intensity" not in result and len(result["intensity_zones"]) == 4
    assert agent_planner.build_query_plan("我的半馬課表這週要跑多少？").database_tools == ("race_training_plan",)
    assert "race_training_plan" in {tool["function"]["name"] for tool in db_tools.TOOL_DEFINITIONS}


def test_an_experienced_runner_keeps_a_long_run_above_the_distance_peak():
    # SPEC-122: 40 km weeks with a 20 km Sunday long run, ten weeks before a 10K (long peak 14).
    goal = {**HALF, "race_date": "2027-02-07", "distance_km": 10}
    plan = build_plan(goal, weekly_runs(date(2026, 10, 1), date(2026, 11, 25), 40), date(2026, 11, 25))
    build = [week for week in plan["weeks"] if week["phase"] in {"build", "peak"}]
    assert [week["long_km"] for week in build] == [20] * len(build), "the long run is never cut to 14 km"
    assert plan["long_below_threshold"] is False
    assert (plan["long_weeks_needed"], plan["long_base_needed_km"]) == (None, None)


def test_a_short_long_run_says_which_plan_length_or_base_reaches_it():
    as_of = date(2026, 11, 25)
    full = {**HALF, "distance_km": 42.195}
    # A beginner sixteen weeks out: only a 42 km base gets the long run to 75% of the marathon.
    beginner = build_plan({**full, "race_date": "2027-03-21"}, [], as_of)
    assert (beginner["longest_planned_km"], beginner["long_threshold_km"]) == (11, 31.6)
    assert (beginner["long_weeks_needed"], beginner["long_base_needed_km"]) == (None, 42)
    # An 8-week plan from 44 km weeks stops at 29 km; 9 weeks or a 48 km base reach 31.6 km.
    runs = weekly_runs(date(2026, 10, 1), date(2026, 11, 25), 44)
    short = build_plan({**full, "race_date": "2027-06-20", "plan_weeks": 8}, runs, as_of)
    assert (short["longest_planned_km"], short["weeks_until_race"]) == (29, 30)
    assert (short["long_weeks_needed"], short["long_base_needed_km"]) == (9, 48)
    assert build_plan({**full, "race_date": "2027-06-20", "plan_weeks": 9}, runs, as_of)["long_below_threshold"] is False
    # A started plan keeps its baseline and cannot start earlier, so it offers neither.
    started = build_plan({**full, "race_date": "2026-12-20", "plan_weeks": 8}, [], as_of)
    assert started["started"] and started["long_below_threshold"]
    assert (started["long_weeks_needed"], started["long_base_needed_km"]) == (None, None)


def test_every_week_suggests_runs_per_intensity_zone():
    # SPEC-124: one race-pace run a week, a second quality run in build weeks from 25 km, only the race in
    # race week. SPEC-151: easy counts the long run and easy runs of the runner's three runs a week.
    # SPEC-152: three runs a week keep a single quality run, so every week still has an easy run.
    half = build_plan(HALF, weekly_runs(date(2026, 9, 1), date(2026, 11, 26), 20), date(2026, 11, 25))
    suggested = [(week["phase"], week["km"], {key: count for key, count in week["quality_runs"].items() if count})
                 for week in half["weeks"]]
    assert suggested[:5] == [("build", 20, {"easy": 2, "race": 1}), ("build", 22, {"easy": 2, "race": 1}),
                             ("build", 24, {"easy": 2, "race": 1}), ("recovery", 19, {"easy": 2, "race": 1}),
                             ("build", 27, {"easy": 2, "race": 1})]
    assert suggested[-2:] == [("taper", 23, {"easy": 2, "race": 1}), ("race", 30, {"easy": 2, "race": 1})]
    assert all(sum(week["quality_runs"].values()) == half["runs_per_week"] == 3 for week in half["weeks"])
    # Four runs a week get the second quality run in build weeks.
    ten = build_plan({**HALF, "distance_km": 10, "race_date": "2027-02-07"},
                     four_runs_a_week(date(2026, 9, 1), date(2026, 11, 26), 30), date(2026, 11, 25))
    assert ten["weeks"][0]["quality_runs"] == {"easy": 2, "steady": 0, "race": 1, "fast": 1}
    assert ten["weeks"][3]["phase"] == "recovery" and ten["weeks"][3]["quality_runs"]["fast"] == 0


def four_runs_a_week(start: date, end: date, weekly_km: float) -> list[tuple[date, float]]:
    """Tuesday, Thursday and Saturday a fifth of the week each, Sunday the other 40%."""
    shares = {1: 0.2, 3: 0.2, 5: 0.2, 6: 0.4}
    return [(start + timedelta(days=offset), weekly_km * shares[(start + timedelta(days=offset)).weekday()])
            for offset in range((end - start).days) if (start + timedelta(days=offset)).weekday() in shares]


def runs_of(week: dict) -> list[tuple[str, float]]:
    return [(run["kind"], run["km"]) for run in week["runs"]]


def test_each_week_is_split_into_as_many_runs_as_the_runner_runs():
    # SPEC-151: the reported 4-week half marathon from 33 km over four runs a week.
    goal = {**HALF, "race_date": "2026-12-06", "plan_weeks": 4}
    runs = four_runs_a_week(date(2026, 10, 12), date(2026, 11, 9), 33)
    plan = build_plan(goal, runs, date(2026, 11, 9))
    assert plan["runs_per_week"] == 4
    weeks = plan["weeks"]
    assert [(week["phase"], week["km"], week["long_km"]) for week in weeks] == [
        ("build", 33, 13), ("peak", 36, 15), ("taper", 27, 11), ("race", 32, 21.1)]
    # A long run, a fifth of the week per quality run (at least 5 km, together at most 40%: 6 + 6 of
    # 33 km, SPEC-152) and easy runs sharing the rest.
    assert runs_of(weeks[0]) == [("long", 13), ("steady", 6), ("race", 6), ("easy", 8)]
    assert runs_of(weeks[2]) == [("long", 11), ("race", 5), ("easy", 5.5), ("easy", 5.5)]
    # SPEC-152: the runs add up to the week exactly, so 10.9 km is 3.7 + 3.6 + 3.6, not 3.6 × 3.
    assert runs_of(weeks[3]) == [("event", 21.1), ("easy", 3.7), ("easy", 3.6), ("easy", 3.6)]
    assert all(round(sum(km for _, km in runs_of(week)), 1) == week["km"] for week in weeks)
    # The zone counts follow the runs: the long run is easy and the race is at race pace.
    assert weeks[2]["quality_runs"] == {"easy": 3, "steady": 0, "race": 1, "fast": 0}
    assert weeks[3]["quality_runs"] == {"easy": 3, "steady": 0, "race": 1, "fast": 0}


def test_run_counts_stay_between_three_and_six_and_short_weeks_drop_easy_runs():
    # SPEC-151: a beginner without runs still gets three runs; daily doubles still stop at six.
    beginner = build_plan(HALF, [], date(2026, 11, 25))
    assert beginner["runs_per_week"] == 3
    assert runs_of(beginner["weeks"][0]) == [("long", 5), ("race", 5), ("easy", 5)]
    doubles = [(day, km / 2) for day, km in weekly_runs(date(2026, 9, 1), date(2026, 11, 26), 60) for _ in range(5)]
    assert build_plan(HALF, doubles, date(2026, 11, 25))["runs_per_week"] == 6
    # 5 km left beside a 10K race is one easy run, not two under 3 km.
    short = build_plan({**HALF, "distance_km": 10, "race_date": "2026-12-20", "plan_weeks": 4}, [], date(2026, 11, 25))
    assert runs_of(short["weeks"][-1]) == [("event", 10), ("easy", 5)]


def three_equal_runs_a_week(start: date, end: date, km: float) -> list[tuple[date, float]]:
    """Tuesday, Thursday and Sunday, `km` each."""
    return [(start + timedelta(days=offset), km) for offset in range((end - start).days)
            if (start + timedelta(days=offset)).weekday() in (1, 3, 6)]


def daily_equal_runs(start: date, end: date, km: float) -> list[tuple[date, float]]:
    """Every day from `start` until `end`, `km` each."""
    return [(start + timedelta(days=offset), km) for offset in range((end - start).days)]


def sample_plans() -> list[tuple[float, dict]]:
    """5K to marathon plans from three, four, six and daily runs a week, for the rules every week keeps."""
    as_of, start, end = date(2026, 11, 25), date(2026, 9, 1), date(2026, 11, 26)
    sixes = [(day, km / 2) for day, km in four_runs_a_week(start, end, 30) for _ in range(2)]
    plans = []
    for distance, race_date in ((5, "2027-01-24"), (10, "2027-02-07"), (21.0975, "2027-02-21"), (42.195, "2027-03-21")):
        goal = {**HALF, "distance_km": distance, "race_date": race_date}
        for runs in (weekly_runs(start, end, 20), three_equal_runs_a_week(start, end, 10),
                     four_runs_a_week(start, end, 12), four_runs_a_week(start, end, 50), sixes,
                     daily_equal_runs(start, end, 5), daily_equal_runs(start, end, 8),
                     daily_equal_runs(start, end, 10)):
            plans.append((distance, build_plan(goal, runs, as_of)))
    return plans


def test_quality_runs_stay_a_share_of_the_week_and_never_take_what_is_left():
    # SPEC-152: three runs a week keep a single quality run, so the rest of the week is an easy run.
    half = build_plan(HALF, weekly_runs(date(2026, 9, 1), date(2026, 11, 26), 20), date(2026, 11, 25))
    assert runs_of(half["weeks"][5]) == [("long", 15), ("race", 6), ("easy", 8)]
    # A 5K quality run is never longer than the race; the rest of the 40 km week is easy running.
    five = build_plan({**HALF, "distance_km": 5, "race_date": "2027-01-24"},
                      four_runs_a_week(date(2026, 9, 1), date(2026, 11, 26), 40), date(2026, 11, 25))
    assert runs_of(five["weeks"][0]) == [("long", 16), ("race", 5), ("fast", 5), ("easy", 14)]
    for distance, plan in sample_plans():
        for week in plan["weeks"]:
            quality = [km for kind, km in runs_of(week) if kind in {"race", "steady", "fast"}]
            assert sum(quality) <= week["km"] * 0.4, (distance, week)
            assert all(km <= min(week["long_km"], distance) for km in quality), (distance, week)
            if plan["runs_per_week"] == 3:
                assert len(quality) <= 1, (distance, week)


def test_easy_runs_never_outgrow_the_long_run_and_the_runs_add_up_exactly():
    # SPEC-152: three 10 km runs a week give a 10 km long run, so the other 14 km are two easy runs.
    equal = build_plan(HALF, three_equal_runs_a_week(date(2026, 9, 1), date(2026, 11, 26), 10), date(2026, 11, 25))
    assert runs_of(equal["weeks"][0]) == [("long", 10), ("race", 6), ("easy", 7), ("easy", 7)]
    # Whole weeks split into whole kilometres, the longer runs first.
    sixes = [(day, km / 2) for day, km in four_runs_a_week(date(2026, 9, 1), date(2026, 11, 26), 30) for _ in range(2)]
    six = build_plan(HALF, sixes, date(2026, 11, 25))
    assert runs_of(six["weeks"][1]) == [("long", 7), ("steady", 6), ("race", 6), ("easy", 5), ("easy", 5), ("easy", 4)]
    # A quality run gives up its 5 km before the easy run beside it drops under 3 km.
    full = build_plan({**HALF, "distance_km": 42.195, "race_date": "2027-03-21"},
                      four_runs_a_week(date(2026, 9, 1), date(2026, 11, 26), 12), date(2026, 11, 25))
    assert runs_of(full["weeks"][14]) == [("long", 7), ("race", 4), ("easy", 3)]
    for distance, plan in sample_plans():
        for week in plan["weeks"]:
            runs = runs_of(week)
            assert round(sum(km for _, km in runs), 1) == week["km"], (distance, week)
            assert all(km >= 3 for kind, km in runs if kind == "easy"), (distance, week)
            if week["phase"] != "race":
                assert runs[0] == ("long", week["long_km"]), (distance, week)
                assert all(km <= week["long_km"] for kind, km in runs if kind == "easy"), (distance, week)


def test_a_week_is_split_into_runs_without_the_plan_or_the_database():
    """SPEC-154: race_plan_runs splits one planned week; it needs no query, date or user."""
    import ast
    import inspect

    from backend.read_models import race_plan_runs

    targets = race_plan_runs.week_targets({"phase": "build", "km": 33, "long_km": 13}, "steady", 4, 21.0975)
    assert [(run["kind"], run["km"]) for run in targets["runs"]] == [("long", 13), ("steady", 6), ("race", 6), ("easy", 8)]
    assert targets["quality_runs"] == {"easy": 2, "steady": 1, "race": 1, "fast": 0}
    race_week = race_plan_runs.week_targets({"phase": "race", "km": 32, "long_km": 21.1}, "steady", 4, 21.0975)
    assert [run["kind"] for run in race_week["runs"]] == ["event", "easy", "easy", "easy"]
    assert round(sum(run["km"] for run in race_week["runs"]), 1) == 32
    assert race_plan_runs.runs_per_week(13, 4) == 3 and race_plan_runs.runs_per_week(40, 4) == 6
    imported = {node.module for node in ast.walk(ast.parse(inspect.getsource(race_plan_runs)))
                if isinstance(node, ast.ImportFrom)}
    assert imported == {"__future__", "backend.read_models.race_readiness", "backend.rounding"}


def test_the_race_form_mirrors_the_default_plan_lengths():
    """SPEC-172: the form's blank plan length and its limits are the backend's."""
    form = Path("frontend/app-race-goal.js").read_text(encoding="utf-8")
    view = Path("frontend/runtime/race-plan-view.mjs").read_text(encoding="utf-8")
    defaults = ", ".join(
        f"[{'Infinity' if limit == float('inf') else limit}, {profile.weeks}]" for limit, profile in PROFILES
    )
    assert f"const RACE_PLAN_DEFAULT_WEEKS = [{defaults}];" in form
    assert f"const RACE_PLAN_MIN_WEEKS = {MIN_PLAN_WEEKS};" in form
    assert f"const RACE_PLAN_MAX_WEEKS = {MAX_PLAN_WEEKS};" in form
    assert f"const MIN_PLAN_WEEKS = {MIN_PLAN_WEEKS};" in view
    assert f"const MAX_PLAN_WEEKS = {MAX_PLAN_WEEKS};" in view


def test_quality_runs_give_way_so_easy_runs_stay_under_a_short_long_run():
    """SPEC-192: 5 easy km beside a 4 km long run cannot be one run, nor two of at least 3 km."""
    from backend.read_models.race_plan_runs import week_targets

    taper = week_targets({"phase": "taper", "km": 12, "long_km": 4}, "steady", 3, 3)
    assert [(run["kind"], run["km"]) for run in taper["runs"]] == [
        ("long", 4), ("race", 2.0), ("easy", 3.0), ("easy", 3.0)]


def test_daily_runners_raise_the_long_run_so_easy_runs_never_exceed_it():
    """TENG-96: when six runs still leave an easy run longer than `long_km`, raise `long_km` for that week."""
    from backend.read_models.race_plan_runs import week_targets

    as_of, start, end = date(2026, 11, 25), date(2026, 9, 1), date(2026, 11, 26)
    cases = [
        (21.0975, "2027-02-21", 8, 10, [("long", 10), ("steady", 10), ("race", 10), ("easy", 9), ("easy", 9), ("easy", 8)]),
        (10, "2027-02-07", 10, 13, [("long", 13), ("race", 10), ("fast", 10), ("easy", 13), ("easy", 12), ("easy", 12)]),
        (5, "2027-01-24", 5, 7, [("long", 7), ("race", 5), ("fast", 5), ("easy", 6), ("easy", 6), ("easy", 6)]),
        (10, "2027-02-07", 5, 6, [("long", 6), ("race", 6), ("fast", 6), ("easy", 6), ("easy", 6), ("easy", 5)]),
    ]
    for distance, race_date, daily_km, expected_long, expected_runs in cases:
        plan = build_plan({**HALF, "distance_km": distance, "race_date": race_date},
                          daily_equal_runs(start, end, daily_km), as_of)
        first = plan["weeks"][0]
        assert first["long_km"] == expected_long
        assert runs_of(first) == expected_runs
    # Direct week_targets callers also receive the raised `long_km` matching the first run.
    direct = week_targets({"phase": "build", "km": 56, "long_km": 8}, "steady", 6, 21.0975)
    assert direct["long_km"] == 10 and direct["runs"][0] == {"kind": "long", "km": 10}
    # Long-run suggestions (`long_base_needed_km`) agree with the raised `long_km`.
    short = build_plan({**HALF, "race_date": "2027-02-21", "plan_weeks": 4},
                       daily_equal_runs(start, end, 8), as_of)
    assert short["longest_planned_km"] == 10 and short["long_below_threshold"] is True
    assert short["long_base_needed_km"] is not None
    raised_base = build_plan({**HALF, "race_date": "2027-02-21", "plan_weeks": 4},
                             daily_equal_runs(start, end, short["long_base_needed_km"] / 7), as_of)
    assert raised_base["long_below_threshold"] is False
