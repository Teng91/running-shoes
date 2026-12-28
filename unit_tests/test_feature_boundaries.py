"""SPEC-023 application use cases; SPEC-183 the shoe nickname is gone."""
import pytest

from backend import credentials, models, schemas
from backend.services import accounts, goals
from backend.services.errors import CapacityExceeded, Conflict, Invalid, Unauthorized


def test_account_services_enforce_capacity_credentials_and_revocation(db):
    user = accounts.register(db, "  service-user ", "first-pass", max_users=1)
    assert user.username == "service-user"
    with pytest.raises(CapacityExceeded):
        accounts.register(db, "second-user", "second-pass", max_users=1)
    with pytest.raises(Invalid):
        accounts.register(db, "service-user", "second-pass", max_users=1)
    with pytest.raises(Unauthorized):
        accounts.login(db, user.username, "wrong", secret_key="synthetic-service-key" * 2)
    token = accounts.login(db, user.username, "first-pass", secret_key="synthetic-service-key" * 2)
    claims = credentials.decode_access_token(token["access_token"], secret_key="synthetic-service-key" * 2)
    accounts.change_password(db, user.username, "first-pass", "second-pass")
    db.refresh(user)
    assert user.token_version == claims["token_version"] + 1
    assert credentials.verify_password("second-pass", user.hashed_password)
    with pytest.raises(Unauthorized):
        accounts.change_password(db, user.username, "first-pass", "third-pass")


def test_goal_service_is_user_scoped_rejects_stale_versions_and_rolls_back(db, monkeypatch):
    first = models.User(username="goal-first", hashed_password="synthetic")
    second = models.User(username="goal-second", hashed_password="synthetic")
    db.add_all([first, second])
    db.commit()
    initial = goals.update_goal(db, first.id, schemas.RunningGoalUpdate(start_year=2026, monthly_km=100))
    goals.update_goal(db, second.id, schemas.RunningGoalUpdate(start_year=2026, monthly_km=180))
    with pytest.raises(Conflict):
        goals.update_goal(db, first.id, schemas.RunningGoalUpdate(
            start_year=2026, monthly_km=300, expected_version=initial['version'] - 1))
    assert db.query(models.RunningGoal).filter_by(user_id=first.id).one().monthly_km == 100
    assert db.query(models.RunningGoal).filter_by(user_id=second.id).one().monthly_km == 180
    with monkeypatch.context() as patch:
        patch.setattr(db, 'commit', lambda: (_ for _ in ()).throw(RuntimeError('synthetic commit failure')))
        with pytest.raises(RuntimeError):
            goals.update_goal(db, first.id, schemas.RunningGoalUpdate(
                start_year=2026, monthly_km=200, expected_version=initial['version']))
    assert db.query(models.RunningGoal).filter_by(user_id=first.id).one().monthly_km == 100
