"""
Role access follows the use case design:
- Guidance Admin actor = main admin and counselors (FR8–FR14)
- MIS Office manages accounts of every role, the activity log and model
  bundles (FR5–FR7), but never its own account.
"""
from __future__ import annotations

import pytest

import services.auth_service as auth
from services.auth_service import AuthService
from services import roles


@pytest.fixture
def as_role(monkeypatch):
    def _set(role: str, user_id: str = "1"):
        monkeypatch.setattr(auth, "_SESSION",
                            {"role": role, "user_id": user_id})
    return _set


@pytest.mark.parametrize("role", ["admin", "counselor"])
def test_guidance_roles(as_role, role):
    as_role(role)
    assert AuthService.is_guidance()
    assert not AuthService.is_mis()


@pytest.mark.parametrize("role", ["mis", "sao", "registrar"])
def test_office_roles_are_not_guidance(as_role, role):
    as_role(role)
    assert not AuthService.is_guidance()


def test_mis_can_assign_every_role():
    assert set(roles.ASSIGNABLE_ROLES) == set(roles.ALL_ROLES)


@pytest.mark.parametrize("role", roles.ALL_ROLES)
def test_mis_creates_any_role(as_role, mock_conn, role):
    as_role("mis")
    ok, err = AuthService.create_user(mock_conn, "new", "hash", "New", None,
                                      role, None)
    assert ok, err


@pytest.mark.parametrize("caller", ["admin", "counselor", "sao", "registrar"])
def test_only_mis_creates_accounts(as_role, mock_conn, caller):
    as_role(caller)
    ok, err = AuthService.create_user(mock_conn, "new", "hash", "New", None,
                                      "sao", None)
    assert not ok and "MIS" in err


def test_mis_can_manage_a_guidance_admin(as_role, mock_conn):
    as_role("mis", user_id="1")
    cur = mock_conn.cursor.return_value.__enter__.return_value
    cur.fetchone.return_value = ("admin",)
    ok, err = AuthService.check_can_manage(mock_conn, 2)
    assert ok, err


def test_mis_cannot_manage_own_account(as_role, mock_conn):
    as_role("mis", user_id="1")
    ok, err = AuthService.check_can_manage(mock_conn, 1)
    assert not ok and "own account" in err


def test_password_reset_needs_mis(as_role, mock_conn):
    as_role("admin")
    ok, err = AuthService.admin_reset_password(mock_conn, 2, "longenough1")
    assert not ok and "MIS" in err


def test_model_registry_is_mis_only(as_role, mock_conn):
    from services import model_bundle
    as_role("admin")
    with pytest.raises(PermissionError):
        model_bundle.list_versions(mock_conn)
    rep = model_bundle.inspect_bundle("missing.joblib")
    assert not rep.ok


@pytest.mark.parametrize("role", ["admin", "counselor"])
def test_guidance_uploads_to_guidance_portal(as_role, role):
    from services import submission_service
    as_role(role)
    assert submission_service.can_submit("guidance")
    assert not submission_service.can_submit("mis")
