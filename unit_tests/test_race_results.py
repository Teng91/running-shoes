"""SPEC-155: finished races keep their result and plan after the next goal is set."""

import json
import uuid
from datetime import date, timedelta

import pytest

from backend import schemas
from backend.clock import local_today
from backend.models import RaceGoal, RaceResult, Run
from backend.read_models import race_results as finished
from backend.read_models.race_plan import build_plan, training_runs
from backend.read_models.race_readiness import predict_seconds
from backend.retention import RACE_RESULTS_PER_USER
from backend.services import race_goals
from backend.services import race_results as results
from backend.services.errors import Invalid
from backend.tools import db_tools
from unit_tests.test_run_pace import client, headers, owner

__all__ = ["client"]

HALF = {"race_name": "示範半馬", "race_date": "2027-02-21", "distance_km": 21.0975, "target_seconds": 7200,
        "reference_distance_km": 10.0, "reference_seconds": 3120, "reference_temperature_c": None, "plan_weeks": 4}


def goal_on(day: date, **changes) -> dict:
    return {**HALF, "race_date": day.isoformat(), **changes}


def save_goal(client, user, day: date, **changes):
    response = client.put("/api/race-goal", headers=headers(user), json=goal_on(day, **changes))
    assert response.status_code == 200, response.text
    return response.json()


def kept(db, user) -> list[tuple[str, int | None]]:
    db.expire_all()
    return [(row.race_date, row.finish_seconds) for row in
            db.query(RaceResult).filter_by(user_id=user.id).order_by(RaceResult.race_date).all()]


def test_a_result_is_recorded_from_race_day_and_compared_with_the_goal_and_prediction(client, db):
    """AC-1: race day or later only; gaps against the target and the Riegel prediction; user-scoped."""
    user, shoe = owner(db, "result-owner")
    other, _ = owner(db, "result-other")
    today = local_today()
    goal = save_goal(client, user, today + timedelta(days=1))
    early = client.post("/api/race-results", headers=headers(user), json={"finish_seconds": 7050})
    assert early.status_code == 400 and "比賽當天之後" in early.json()["detail"]

    goal = save_goal(client, user, today, expected_version=goal["version"])
    db.add(Run(user_id=user.id, shoe_id=shoe.id, date=today.isoformat(), km=21.3, duration_seconds=7050))
    db.add(Run(user_id=user.id, shoe_id=shoe.id, date=today.isoformat(), km=3, duration_seconds=1200))
    db.commit()
    listed = client.get("/api/race-results", headers=headers(user)).json()
    assert listed["races"] == []
    assert listed["current"] == {"race_date": today.isoformat(), "goal_version": goal["version"], "recorded": None,
                                 "race_day_run": {"km": 21.3, "seconds": 7050}}

    stale = client.post("/api/race-results", headers=headers(user),
                        json={"finish_seconds": 7050, "expected_goal_version": goal["version"] + 1})
    assert stale.status_code == 409
    absurd = client.post("/api/race-results", headers=headers(user), json={"finish_seconds": 600})
    assert absurd.status_code == 400, "a pace under 1:00/km is refused"
    response = client.post("/api/race-results", headers=headers(user),
                           json={"finish_seconds": 7050, "expected_goal_version": goal["version"]})
    assert response.status_code == 200, response.text
    race = response.json()
    predicted = predict_seconds(3120, 10.0, 21.0975)
    assert {key: race[key] for key in ("race_date", "version", "finish_seconds", "finish_pace", "target_gap_seconds",
                                       "predicted_seconds", "predicted_gap_seconds")} == {
        "race_date": today.isoformat(), "version": 1, "finish_seconds": 7050, "finish_pace": round(7050 / 21.0975),
        "target_gap_seconds": -150, "predicted_seconds": predicted, "predicted_gap_seconds": 7050 - predicted}
    assert race["plan"]["weeks_total"] == 4

    again = client.post("/api/race-results", headers=headers(user), json={"finish_seconds": 7040}).json()
    assert (again["id"], again["version"], again["finish_seconds"]) == (race["id"], 2, 7040), "one race per day"
    listed = client.get("/api/race-results", headers=headers(user)).json()
    assert listed["current"]["recorded"]["finish_seconds"] == 7040 and len(listed["races"]) == 1
    assert client.get("/api/race-results", headers=headers(other)).json() == {"current": None, "races": []}
    assert client.post("/api/race-results", headers=headers(other), json={"finish_seconds": 7000}).status_code == 404


def test_a_finished_race_is_kept_when_the_next_goal_replaces_it_or_the_goal_is_deleted(client, db):
    """AC-2: only a race that is over is kept, a kept race keeps its time, and edits of a goal keep nothing."""
    user, _ = owner(db, "result-archive")
    today = local_today()
    past, later = today - timedelta(days=10), today - timedelta(days=3)
    goal = save_goal(client, user, past)
    goal = save_goal(client, user, today + timedelta(days=60), expected_version=goal["version"])
    assert kept(db, user) == [(past.isoformat(), None)], "the race that is over is kept without a time"

    goal = save_goal(client, user, today + timedelta(days=60), target_seconds=7000, expected_version=goal["version"])
    goal = save_goal(client, user, today + timedelta(days=90), expected_version=goal["version"])
    assert len(kept(db, user)) == 1, "editing or moving a race that has not happened keeps nothing"

    goal = save_goal(client, user, later, expected_version=goal["version"])
    assert client.post("/api/race-results", headers=headers(user), json={"finish_seconds": 7100}).status_code == 200
    assert client.delete(f"/api/race-goal?expected_version={goal['version']}", headers=headers(user)).status_code == 200
    assert kept(db, user) == [(past.isoformat(), None), (later.isoformat(), 7100)]
    assert client.get("/api/race-goal", headers=headers(user)).json() is None

    goal = save_goal(client, user, later, target_seconds=7300)
    save_goal(client, user, today + timedelta(days=30), expected_version=goal["version"])
    assert kept(db, user)[1] == (later.isoformat(), 7100), "a kept race and its time stay as they were"


def four_weeks_of_runs(db, user, shoe, race_day: date) -> None:
    """Five weeks of 30 km before a Sunday race, then the race itself."""
    day = race_day - timedelta(weeks=5)
    while day < race_day:
        if day.weekday() in (1, 3, 6):
            db.add(Run(user_id=user.id, shoe_id=shoe.id, date=day.isoformat(), km=10, duration_seconds=3600))
        day += timedelta(days=1)
    db.add(Run(user_id=user.id, shoe_id=shoe.id, date=race_day.isoformat(), km=21.2, duration_seconds=7100))
    db.commit()


def test_a_finished_race_shows_its_plan_as_it_stood_after_the_race(client, db):
    """AC-3: the plan of a kept race is rebuilt from the runs and never moves; another account cannot read it."""
    user, shoe = owner(db, "result-plan")
    other, _ = owner(db, "result-plan-other")
    race_day = date(2026, 3, 29)
    four_weeks_of_runs(db, user, shoe, race_day)
    goal = {"version": 1, **goal_on(race_day)}
    db.add(RaceResult(user_id=user.id, version=1, finish_seconds=7100, **goal_on(race_day)))
    db.commit()
    row = db.query(RaceResult).filter_by(user_id=user.id).one()
    runs, timed = training_runs(db, user.id, race_day + timedelta(days=1))
    after_race = build_plan(goal, runs, race_day + timedelta(days=1), timed)

    db.add(Run(user_id=user.id, shoe_id=shoe.id, date="2026-06-02", km=30, duration_seconds=10000))
    db.commit()
    months_later = finished.finished_race_plan(db, user.id, row.id, date(2026, 7, 1))
    assert months_later["plan"]["weeks"] == after_race["weeks"] and months_later["plan"]["race_over"] is True
    assert months_later["goal"]["race_date"] == "2026-03-29" and len(months_later["zones"]) == 4
    summary = finished.finished_races(db, user.id, date(2026, 7, 1))[0]["plan"]
    statuses = [week["status"] for week in after_race["weeks"]]
    assert summary == {"weeks_total": 4, "weeks_done": statuses.count("done"),
                       "weeks_partial": statuses.count("partial"), "weeks_missed": statuses.count("missed")}
    assert summary["weeks_done"] >= 3

    assert client.get(f"/api/race-results/{row.id}/plan", headers=headers(user)).json()["plan"]["weeks_total"] == 4
    assert client.get(f"/api/race-results/{row.id}/plan", headers=headers(other)).status_code == 404
    assert client.get("/api/race-results/0/plan", headers=headers(user)).status_code == 422


def restore(client, user, event_id):
    return client.post("/api/operations", headers=headers(user), json={
        "operation_id": uuid.uuid4().hex, "kind": "history.restore", "entity_id": event_id})


def result_events(client, user):
    rows = client.get("/api/history?limit=50", headers=headers(user)).json()["rows"]
    return [row for row in rows if row["entity"] == "race_results"]


def test_a_kept_race_can_be_corrected_deleted_and_recovered_from_history(client, db):
    """AC-4: versioned edits, user-scoped deletes, and recovery unless that race day was kept again."""
    user, _ = owner(db, "result-edit")
    other, _ = owner(db, "result-edit-other")
    race_day = local_today() - timedelta(days=5)
    goal = save_goal(client, user, race_day)
    race = client.post("/api/race-results", headers=headers(user), json={"finish_seconds": 7100}).json()
    path = f"/api/race-results/{race['id']}"

    assert client.put(path, headers=headers(other), json={"finish_seconds": 7000}).status_code == 404
    assert client.put(path, headers=headers(user), json={"finish_seconds": 7000, "expected_version": 0}).status_code == 409
    corrected = client.put(path, headers=headers(user), json={"finish_seconds": 7000, "expected_version": 1}).json()
    assert (corrected["version"], corrected["finish_seconds"], corrected["target_gap_seconds"]) == (2, 7000, -200)
    cleared = client.put(path, headers=headers(user), json={"finish_seconds": None}).json()
    assert (cleared["finish_seconds"], cleared["target_gap_seconds"], cleared["finish_pace"]) == (None, None, None)

    assert client.delete(path, headers=headers(other)).status_code == 404
    assert client.delete(f"{path}?expected_version=1", headers=headers(user)).status_code == 409
    assert client.delete(f"{path}?expected_version=3", headers=headers(user)).status_code == 200
    assert client.get("/api/race-results", headers=headers(user)).json()["races"] == []
    deleted = result_events(client, user)[0]
    assert (deleted["action"], deleted["reason"], deleted["can_restore"]) == ("delete", "race_result.delete", True)
    assert "user_id" not in deleted["before"]
    assert restore(client, user, deleted["id"]).status_code == 200
    back = client.get("/api/race-results", headers=headers(user)).json()["races"]
    assert [(race["race_date"], race["finish_seconds"], race["version"]) for race in back] == [(race_day.isoformat(), None, 4)]

    # Deleted again, then the race day is kept again: the old deletion no longer comes back.
    client.delete(f"/api/race-results/{back[0]['id']}", headers=headers(user))
    second = result_events(client, user)[0]
    save_goal(client, user, local_today() + timedelta(days=40), expected_version=goal["version"])
    response = restore(client, user, second["id"])
    assert response.status_code == 409 and "已經有紀錄" in response.json()["detail"]


def test_the_history_keeps_at_most_two_hundred_races(db):
    """AC-5: a full history refuses a new result and keeps no more replaced goals; it never prunes."""
    user, _ = owner(db, "result-full")
    first = date(2000, 1, 2)
    db.add_all(RaceResult(user_id=user.id, version=1, **goal_on(first + timedelta(weeks=index)))
               for index in range(RACE_RESULTS_PER_USER))
    db.commit()
    today = date(2026, 11, 30)
    race_goals.save_race_goal(db, user.id, schemas.RaceGoalUpdate(**goal_on(today)), today)
    with pytest.raises(Invalid, match="最多保留"):
        results.record_result(db, user.id, schemas.RaceResultCreate(finish_seconds=7100), today)
    race_goals.save_race_goal(db, user.id, schemas.RaceGoalUpdate(**goal_on(today + timedelta(days=60))),
                              today + timedelta(days=1))
    assert db.query(RaceResult).filter_by(user_id=user.id).count() == RACE_RESULTS_PER_USER
    assert db.query(RaceResult).filter_by(user_id=user.id, race_date=first.isoformat()).count() == 1


def test_the_race_plan_tool_lists_finished_races_with_and_without_a_goal(db):
    """AC-6: the AI coach reads the same finished races, gaps and plan completion."""
    user, _ = owner(db, "result-tool")
    race_day = date(2026, 3, 29)
    db.add(RaceResult(user_id=user.id, version=1, finish_seconds=7100, **goal_on(race_day)))
    db.commit()
    expected = finished.finished_races(db, user.id, local_today())[0]
    without_goal = json.loads(db_tools.race_training_plan(db, user.id))
    assert without_goal["goal"] is None and len(without_goal["finished_races"]) == 1
    race = without_goal["finished_races"][0]
    assert (race["race_date"], race["finish_seconds"], race["target_gap_seconds"]) == ("2026-03-29", 7100, -100)
    assert race["plan"] == expected["plan"] and "reference_seconds" not in race
    assert "finished_races.target_gap_seconds" in without_goal["field_definitions"]

    db.add(RaceGoal(user_id=user.id, version=1, **goal_on(local_today() + timedelta(weeks=8))))
    db.commit()
    with_goal = json.loads(db_tools.race_training_plan(db, user.id))
    assert with_goal["plan"] is not None and with_goal["finished_races"] == without_goal["finished_races"]


def test_a_race_is_kept_on_race_day_and_follows_edits_of_its_goal(client, db):
    """SPEC-157 AC-1, AC-2: race day counts for keeping, and the recorded race follows the goal's edits."""
    user, _ = owner(db, "result-race-day")
    today = local_today()
    goal = save_goal(client, user, today)
    race = client.post("/api/race-results", headers=headers(user), json={"finish_seconds": 7100}).json()
    assert race["version"] == 1

    goal = save_goal(client, user, today, race_name="改名半馬", target_seconds=7000, expected_version=goal["version"])
    listed = client.get("/api/race-results", headers=headers(user)).json()["races"]
    assert [(row["race_name"], row["target_seconds"], row["finish_seconds"], row["version"]) for row in listed] == [
        ("改名半馬", 7000, 7100, 2)], "the edit reaches the recorded race; its time stays"
    goal = save_goal(client, user, today, race_name="改名半馬", target_seconds=7000, expected_version=goal["version"])
    assert client.get("/api/race-results", headers=headers(user)).json()["races"][0]["version"] == 2, \
        "an edit that changes nothing leaves the race's version"

    other, _ = owner(db, "result-race-day-unrecorded")
    unrecorded = save_goal(client, other, today)
    save_goal(client, other, today + timedelta(days=60), expected_version=unrecorded["version"])
    assert kept(db, other) == [(today.isoformat(), None)], "moving on from race day keeps the race without a time"
    third, _ = owner(db, "result-race-day-deleted")
    deleted = save_goal(client, third, today)
    assert client.delete(f"/api/race-goal?expected_version={deleted['version']}", headers=headers(third)).status_code == 200
    assert kept(db, third) == [(today.isoformat(), None)], "deleting the goal on race day keeps the race"

    tomorrow, _ = owner(db, "result-not-yet")
    upcoming = save_goal(client, tomorrow, today + timedelta(days=1))
    save_goal(client, tomorrow, today + timedelta(days=60), expected_version=upcoming["version"])
    assert kept(db, tomorrow) == [], "a race whose day has not come is never kept"


def test_a_same_day_distance_change_clears_a_time_it_makes_implausible(client, db):
    """A 5K time cannot stay on a marathon: the edit clears it, so the account still exports."""
    user, _ = owner(db, "result-distance-change")
    today = local_today()
    goal = save_goal(client, user, today, distance_km=5.0, target_seconds=1380, plan_weeks=None,
                     reference_distance_km=None, reference_seconds=None)
    assert client.post("/api/race-results", headers=headers(user), json={"finish_seconds": 1380}).status_code == 200
    goal = save_goal(client, user, today, distance_km=10.0, target_seconds=2700, plan_weeks=None,
                     reference_distance_km=None, reference_seconds=None, expected_version=goal["version"])
    assert kept(db, user) == [(today.isoformat(), 1380)], "a time still plausible over the new distance stays"
    save_goal(client, user, today, distance_km=42.195, target_seconds=12600, plan_weeks=None,
              reference_distance_km=None, reference_seconds=None, expected_version=goal["version"])
    assert kept(db, user) == [(today.isoformat(), None)]
    assert client.get("/api/export/account", headers=headers(user)).status_code == 200


def test_a_full_history_refuses_to_recover_a_deleted_race(client, db):
    """SPEC-157 AC-3: recovering a deleted race never goes past the 200-race limit."""
    user, _ = owner(db, "result-recover-full")
    race_day = local_today() - timedelta(days=5)
    save_goal(client, user, race_day)
    race = client.post("/api/race-results", headers=headers(user), json={"finish_seconds": 7100}).json()
    assert client.delete(f"/api/race-results/{race['id']}", headers=headers(user)).status_code == 200
    deleted = result_events(client, user)[0]
    first = date(2000, 1, 2)
    db.add_all(RaceResult(user_id=user.id, version=1, **goal_on(first + timedelta(weeks=index)))
               for index in range(RACE_RESULTS_PER_USER))
    db.commit()

    response = restore(client, user, deleted["id"])
    assert response.status_code == 400 and "最多保留" in response.json()["detail"]
    assert db.query(RaceResult).filter_by(user_id=user.id).count() == RACE_RESULTS_PER_USER
    db.query(RaceResult).filter_by(user_id=user.id, race_date=first.isoformat()).delete()
    db.commit()
    assert restore(client, user, deleted["id"]).status_code == 200, "with room again the race comes back"


def test_a_deleted_races_id_is_never_given_to_another_race(client, db):
    """SPEC-170 AC-6: a form left open on a deleted race cannot write its time into the next one."""
    user, _ = owner(db, "result-ids")
    send = {"headers": headers(user)}
    today = local_today()
    save_goal(client, user, today - timedelta(days=30))
    first = client.post("/api/race-results", **send, json={"finish_seconds": 7050}).json()
    assert client.delete(f"/api/race-results/{first['id']}?expected_version={first['version']}", **send).status_code == 200

    save_goal(client, user, today - timedelta(days=10))  # keeps the first race again, under a new id
    ids = [race["id"] for race in client.get("/api/race-results", **send).json()["races"]]
    assert len(ids) == 1 and ids[0] > first["id"]
    client.post("/api/race-results", **send, json={"finish_seconds": 7100})
    stale = client.put(f"/api/race-results/{first['id']}", **send,
                       json={"finish_seconds": 7200, "expected_version": first["version"]})
    assert stale.status_code == 404
    assert [seconds for _, seconds in kept(db, user)] == [None, 7100]

    # Deleting the newest race and recovering it from history gives it a new id too.
    newest = client.get("/api/race-results", **send).json()["races"][0]
    assert client.delete(f"/api/race-results/{newest['id']}", **send).status_code == 200
    rows = client.get("/api/history?limit=50", **send).json()["rows"]
    deleted = next(row for row in rows if row["entity"] == "race_results" and row["can_restore"])
    assert client.post("/api/operations", **send, json={
        "operation_id": uuid.uuid4().hex, "kind": "history.restore", "entity_id": deleted["id"]}).status_code == 200
    assert client.get("/api/race-results", **send).json()["races"][0]["id"] > newest["id"]


def test_a_race_day_run_the_result_form_would_refuse_is_not_offered(client, db):
    """SPEC-193: the run's time must be a plausible finish of the goal distance, like a typed one."""
    user, shoe = owner(db, "result-implausible-run")
    today = local_today()
    save_goal(client, user, today)
    run = Run(user_id=user.id, shoe_id=shoe.id, date=today.isoformat(), km=21.3, duration_seconds=900)
    db.add(run)
    db.commit()
    url = "/api/race-results"
    assert client.get(url, headers=headers(user)).json()["current"]["race_day_run"] is None
    assert client.post(url, headers=headers(user), json={"finish_seconds": 900}).status_code == 400
    run.duration_seconds = 7050
    db.commit()
    assert client.get(url, headers=headers(user)).json()["current"]["race_day_run"] == {"km": 21.3, "seconds": 7050}
