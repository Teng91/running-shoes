from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend import models, schemas
from backend.app_factory import create_app
from backend.services.errors import Conflict
from backend.services.operations import execute_operation
from unit_tests.token_helpers import token_for_name
from unit_tests.workspace_helpers import workspace as workspace


def shoe_command(**values):
    return schemas.MutationCommand(operation_id="operation-shoe-0001", kind="shoe.create",
                                    payload={"brand": "Test", "model": "Runner", "date": "2026-01-01", **values})


def test_operation_receipt_replays_and_rejects_changed_payload(workspace):
    with workspace.sessions() as db:
        result = execute_operation(db, 1, shoe_command(), workspace.config)
        assert execute_operation(db, 1, shoe_command(), workspace.config) == result
        with pytest.raises(Conflict):
            execute_operation(db, 1, shoe_command(mileage=20), workspace.config)
        execute_operation(db, 2, shoe_command(), workspace.config)
        assert db.query(models.Shoe).count() == 2


def test_concurrent_operation_key_commits_once(workspace):
    def create(_):
        with workspace.sessions() as db:
            return execute_operation(db, 1, shoe_command(), workspace.config)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(create, range(2)))
    assert results[0] == results[1]
    with workspace.sessions() as db:
        assert db.query(models.Shoe).count() == 1
        assert db.query(models.MutationReceipt).count() == 1
        assert db.query(models.AuditEvent).count() == 1


def test_canonical_and_legacy_http_contracts_are_isolated(workspace):
    app = create_app(workspace.config, db_engine=workspace.engine, session_factory=workspace.sessions)
    headers = {"Authorization": "Bearer " + token_for_name(workspace.sessions, "one", secret_key=workspace.config.secret_key or None)}
    with TestClient(app) as client:
        response = client.post("/api/operations", headers=headers, json=shoe_command().model_dump())
        assert response.status_code == 200
        shoe = response.json()
        versionless = {"operation_id": "operation-update-1", "kind": "shoe.update", "entity_id": shoe["id"], "payload": {"mileage": 20}}
        assert client.post("/api/operations", headers=headers, json=versionless).status_code == 422
        def keyed(name):
            return {**headers, 'Idempotency-Key': name}
        assert client.put(f'/api/shoes/{shoe["id"]}', headers=keyed('legacy-shoe-key-1'), json={"mileage": 10}).status_code == 200
        goal = {'monthly_km': 180, 'start_year': 2026}
        assert client.put('/api/running-goal', headers=keyed('legacy-shoe-key-1'), json=goal).status_code == 409
        assert client.put('/api/running-goal', headers=keyed('legacy-goal-key-1'), json=goal).status_code == 200
        conflict = client.post("/api/operations", headers=headers, json={**versionless, "expected_version": 0})
        assert conflict.status_code == 409 and conflict.json()["error"]["code"] == "conflict"
        assert client.get("/api/history").status_code in (401, 403)
        assert client.post("/api/account-restore/preview", headers=headers, content=b'{"password":"private"}').status_code == 400
        assert client.post("/api/account-restore/preview", headers={**headers, "Content-Length": str(21 * 1024 * 1024)}, content=b'{}').status_code == 413


def test_receipt_and_audit_roll_back_on_commit_error(workspace, monkeypatch):
    with workspace.sessions() as db:
        def fail():
            raise RuntimeError("commit failed")
        monkeypatch.setattr(db, "commit", fail)
        with pytest.raises(RuntimeError):
            execute_operation(db, 1, shoe_command(), workspace.config)
    with workspace.sessions() as db:
        assert db.query(models.MutationReceipt).count() == db.query(models.Shoe).count() == db.query(models.AuditEvent).count() == 0


# The browser sends every edit and deletion with a key and a version, through the legacy routes.
KEY = "keyed-operation-0001"
GOAL_URL = "/api/running-goal"
KEYED_ENTITIES = {
    "run": ("/api/runs", {"date": "2026-01-02", "km": 5}, {"km": 8}, {"km": 9}),
    "shoe": ("/api/shoes", {"brand": "Test", "model": "Runner", "date": "2026-01-01"}, {"mileage": 20}, {"mileage": 30}),
    "monthly": ("/api/monthly-mileage", {"year": 2025, "month": 3, "km": 40}, {"km": 50}, {"km": 60}),
}
GOAL_EDITS = ({"monthly_km": 180, "start_year": 2026}, {"monthly_km": 200, "start_year": 2026})
AUDITED_ENTITY = {"run": "runs", "shoe": "shoes", "monthly": "monthly_mileages", "goal": "running_goals"}


@pytest.fixture
def keyed(workspace):
    """Two signed-in accounts over HTTP, and everything a write may leave in the database."""
    app = create_app(workspace.config, db_engine=workspace.engine, session_factory=workspace.sessions)
    tokens = {name: token_for_name(workspace.sessions, name, secret_key=workspace.config.secret_key or None)
              for name in ("one", "two")}
    with TestClient(app) as client:
        def send(method, url, *, key=None, user="one", **kwargs):
            headers = {"Authorization": "Bearer " + tokens[user], **({"Idempotency-Key": key} if key else {})}
            return client.request(method, url, headers=headers, **kwargs)

        yield SimpleNamespace(send=send, sessions=workspace.sessions, stored=lambda: stored_rows(workspace.sessions))


def stored_rows(sessions):
    tables = (models.Run, models.Shoe, models.MonthlyMileage, models.RunningGoal,
              models.AuditEvent, models.MutationReceipt)
    with sessions() as db:
        return {table.__tablename__: [tuple(row) for row in db.execute(select(table.__table__))] for table in tables}


def create_entity(keyed, entity):
    """Create one row through its keyed route and return its URL and version."""
    url, values, _, _ = KEYED_ENTITIES[entity]
    if entity == "run":
        shoe = keyed.send("POST", "/api/shoes", key="keyed-create-shoe-1", json=KEYED_ENTITIES["shoe"][1])
        values = {**values, "shoe_id": shoe.json()["id"]}
    response = keyed.send("POST", url, key="keyed-create-row-01", json=values)
    assert response.status_code == 200
    row = response.json()
    return f"{url}/{row['id']}", row["version"]


def assert_recorded_once(keyed, kind):
    """The operation left one receipt and one audit event for the row it names."""
    entity = AUDITED_ENTITY[kind.split(".")[0]]
    with keyed.sessions() as db:
        assert db.query(models.MutationReceipt).filter_by(operation_id=KEY).count() == 1
        events = db.query(models.AuditEvent).filter_by(operation_id=KEY, entity=entity).all()
        assert [event.reason for event in events] == [kind]


@pytest.mark.parametrize("entity", KEYED_ENTITIES)
def test_keyed_delete_with_a_stale_version_keeps_the_row(keyed, entity):
    url, version = create_entity(keyed, entity)
    assert keyed.send("PUT", url, json=KEYED_ENTITIES[entity][2]).status_code == 200
    before = keyed.stored()
    assert keyed.send("DELETE", url, key=KEY, params={"expected_version": version}).status_code == 409
    assert keyed.stored() == before


@pytest.mark.parametrize("entity", KEYED_ENTITIES)
def test_keyed_update_with_a_stale_version_changes_nothing(keyed, entity):
    url, version = create_entity(keyed, entity)
    _, _, first, second = KEYED_ENTITIES[entity]
    assert keyed.send("PUT", url, json=first).status_code == 200
    before = keyed.stored()
    assert keyed.send("PUT", url, key=KEY, json={**second, "expected_version": version}).status_code == 409
    assert keyed.stored() == before


def test_keyed_goal_update_with_a_stale_version_changes_nothing(keyed):
    first, second = GOAL_EDITS
    version = keyed.send("PUT", GOAL_URL, json=first).json()["version"]
    assert keyed.send("PUT", GOAL_URL, json=first).json()["version"] == version + 1
    before = keyed.stored()
    assert keyed.send("PUT", GOAL_URL, key=KEY, json={**second, "expected_version": version}).status_code == 409
    assert keyed.stored() == before


@pytest.mark.parametrize("entity", [*KEYED_ENTITIES, "goal"])
def test_keyed_update_replays_once_and_rejects_other_content(keyed, entity):
    if entity == "goal":
        url, (first, second) = GOAL_URL, GOAL_EDITS
        version = keyed.send("PUT", url, json=second).json()["version"]
    else:
        url, version = create_entity(keyed, entity)
        _, _, first, second = KEYED_ENTITIES[entity]
    edit = {**first, "expected_version": version}
    saved = keyed.send("PUT", url, key=KEY, json=edit)
    assert saved.status_code == 200
    assert saved.json().items() >= {**first, "version": version + 1}.items()
    assert_recorded_once(keyed, f"{entity}.update")
    after = keyed.stored()

    replayed = keyed.send("PUT", url, key=KEY, json=edit)
    assert (replayed.status_code, replayed.json()) == (200, saved.json())
    assert keyed.stored() == after

    # The version is current, so only the key's own check can refuse this edit.
    reused = keyed.send("PUT", url, key=KEY, json={**second, "expected_version": version + 1})
    assert reused.status_code == 409
    assert keyed.stored() == after


@pytest.mark.parametrize("entity", KEYED_ENTITIES)
def test_keyed_delete_replays_once(keyed, entity):
    url, version = create_entity(keyed, entity)
    request = {"key": KEY, "params": {"expected_version": version}}
    deleted = keyed.send("DELETE", url, **request)
    assert (deleted.status_code, deleted.json()) == (200, {"ok": True})
    assert_recorded_once(keyed, f"{entity}.delete")
    after = keyed.stored()

    replayed = keyed.send("DELETE", url, **request)
    assert (replayed.status_code, replayed.json()) == (200, {"ok": True})
    assert keyed.stored() == after
    assert keyed.send("DELETE", url, key="keyed-operation-0002", params=request["params"]).status_code == 404


@pytest.mark.parametrize("entity", KEYED_ENTITIES)
def test_keyed_writes_never_reach_another_account(keyed, entity):
    url, version = create_entity(keyed, entity)
    before = keyed.stored()
    edit = {**KEYED_ENTITIES[entity][2], "expected_version": version}
    assert keyed.send("PUT", url, key=KEY, user="two", json=edit).status_code == 404
    assert keyed.send("DELETE", url, key=KEY, user="two", params={"expected_version": version}).status_code == 404
    assert keyed.stored() == before


@pytest.mark.parametrize("entity", [*KEYED_ENTITIES, "goal"])
def test_a_keyed_update_without_a_version_replays_after_the_row_changed(keyed, entity):
    """SPEC-193: a key counts without `expected_version` too, so a retry never repeats the write."""
    if entity == "goal":
        url, (first, second) = GOAL_URL, GOAL_EDITS
    else:
        url, _ = create_entity(keyed, entity)
        _, _, first, second = KEYED_ENTITIES[entity]
    saved = keyed.send("PUT", url, key=KEY, json=first)
    assert saved.status_code == 200
    assert_recorded_once(keyed, f"{entity}.update")
    assert keyed.send("PUT", url, json=second).status_code == 200
    after = keyed.stored()

    replayed = keyed.send("PUT", url, key=KEY, json=first)
    assert (replayed.status_code, replayed.json()) == (200, saved.json())
    assert keyed.send("PUT", url, key=KEY, json=second).status_code == 409
    assert keyed.stored() == after


@pytest.mark.parametrize("entity", KEYED_ENTITIES)
def test_a_keyed_delete_without_a_version_replays_once(keyed, entity):
    url, _ = create_entity(keyed, entity)
    assert keyed.send("DELETE", url, key=KEY).json() == {"ok": True}
    after = keyed.stored()
    assert keyed.send("DELETE", url, key=KEY).json() == {"ok": True}
    assert keyed.send("DELETE", url, key="keyed-operation-0002").status_code == 404
    assert keyed.send("DELETE", url, key=KEY, user="two").status_code == 404
    assert keyed.stored() == after


@pytest.mark.parametrize("entity", KEYED_ENTITIES)
def test_a_keyed_write_to_an_impossible_id_is_not_found(keyed, entity):
    """SPEC-193: like the same request without a key, never a 400 about the operation's format."""
    collection, _, edit, _ = KEYED_ENTITIES[entity]
    before = keyed.stored()
    for row_id in (0, -1):
        for version in ({}, {"expected_version": 1}):
            assert keyed.send("PUT", f"{collection}/{row_id}", key=KEY, json={**edit, **version}).status_code == 404
            assert keyed.send("DELETE", f"{collection}/{row_id}", key=KEY, params=version).status_code == 404
    assert keyed.stored() == before


@pytest.mark.parametrize("key", [None, KEY])
def test_the_first_goal_refuses_a_version_that_never_existed(keyed, key):
    """SPEC-193: another device deleted or never had the goal, so a version above 0 is out of date."""
    before = keyed.stored()
    assert keyed.send("PUT", GOAL_URL, key=key, json={**GOAL_EDITS[0], "expected_version": 3}).status_code == 409
    assert keyed.stored() == before
    assert keyed.send("PUT", GOAL_URL, key=key, json={**GOAL_EDITS[0], "expected_version": 0}).status_code == 200
