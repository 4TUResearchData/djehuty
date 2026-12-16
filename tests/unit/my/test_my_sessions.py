"""Compare the ported /my/sessions routes with legacy, and test session activation."""

import logging
from unittest.mock import MagicMock

import pytest

from djehuty.services.auth import ActivationOutcome, activate_session
from tests.unit.my.parity import Request, assert_parity, legacy, new

SESSION = "33333333-3333-4333-8333-333333333333"
OWNER = {"uuid": "owner-1", "may_impersonate": False}
LOGGED_IN = {"account_by_session_token": OWNER}
JSON = {"Content-Type": "application/json"}


def _edit(sessions, **kwargs):
    return Request(f"/my/sessions/{SESSION}/edit", {**LOGGED_IN, "sessions": sessions}, **kwargs)


def _rename(updated=True, **kwargs):
    returns = {**LOGGED_IN, "update_session": updated}
    return Request(f"/my/sessions/{SESSION}/edit", returns, method="PUT", **kwargs)


def _delete(**kwargs):
    return Request(f"/my/sessions/{SESSION}/delete", LOGGED_IN, **kwargs)


def _activate(code, account=OWNER, sessions=(), updated=True):
    returns = {
        "account_by_session_token": account,
        "sessions": sessions,
        "update_session": updated,
        "delete_inactive_session_by_uuid": True,
    }
    return Request(
        f"/my/sessions/{SESSION}/activate", returns, method="POST", form={"mfa-token": code}
    )


EDITABLE = [{"uuid": SESSION, "name": "laptop", "token": "secret", "editable": True}]
FIXED = [{"uuid": SESSION, "name": "login", "editable": False}]
FOUND = [{"uuid": SESSION}]

CASES = {
    "new": (
        Request("/my/sessions/new", {**LOGGED_IN, "insert_session": ("token", None, SESSION)}),
        302,
    ),
    "new-db-failure": (
        Request("/my/sessions/new", {**LOGGED_IN, "insert_session": (None, None, None)}),
        500,
    ),
    "new-anonymous": (Request("/my/sessions/new", {}, token=None), 403),
    "new-not-html": (
        Request("/my/sessions/new", LOGGED_IN, headers={"Accept": "application/json"}),
        406,
    ),
    "edit-form": (_edit(EDITABLE), 200),
    "edit-not-editable": (_edit(FIXED), 403),
    "edit-unknown": (_edit([]), 403),
    "edit-not-html": (_edit(EDITABLE, headers={"Accept": "application/json"}), 406),
    "edit-wrong-method": (_edit(EDITABLE, method="DELETE"), 405),
    "edit-anonymous": (Request(f"/my/sessions/{SESSION}/edit", {}, token=None), 403),
    "edit-anonymous-malformed-uuid": (Request("/my/sessions/nope/edit", {}, token=None), 403),
    "edit-malformed-uuid": (Request("/my/sessions/nope/edit", LOGGED_IN), 404),
    "rename": (_rename(json={"name": "laptop"}), 205),
    "rename-without-name": (_rename(json={}), 205),
    "rename-db-failure": (_rename(updated=False, json={"name": "laptop"}), 500),
    "rename-too-long": (_rename(json={"name": "x" * 300}), 400),
    "rename-not-a-string": (_rename(json={"name": 7}), 400),
    "rename-malformed-json": (_rename(headers=JSON, raw=b"{"), 400),
    "rename-not-json": (_rename(form={"name": "laptop"}), 415),
    "delete": (_delete(headers={"Referer": "http://localhost/my/dashboard"}), 302),
    "delete-without-referer": (_delete(), 302),
    "delete-anonymous": (Request(f"/my/sessions/{SESSION}/delete", {}, token=None), 403),
    "delete-malformed-uuid": (Request("/my/sessions/nope/delete", LOGGED_IN), 404),
    "activate-form": (Request(f"/my/sessions/{SESSION}/activate", {}, token=None), 200),
    "activate-malformed-uuid": (Request("/my/sessions/nope/activate", {}), 404),
    "activate-wrong-method": (Request(f"/my/sessions/{SESSION}/activate", {}, method="PUT"), 405),
    "activate": (_activate("123456", sessions=FOUND), 302),
    "activate-not-a-number": (_activate("abc"), 403),
    "activate-unknown-account": (_activate("123456", account=None), 403),
    "activate-unknown-session": (_activate("123456", sessions=None), 403),
    "activate-update-failure": (_activate("123456", sessions=FOUND, updated=False), 405),
}


@pytest.mark.parametrize(("request_", "status"), CASES.values(), ids=CASES.keys())
def test_parity(monkeypatch, request_, status):
    assert assert_parity(monkeypatch, request_).status == status


AUDITED = {
    "not-editable": (
        _edit(FIXED),
        [f"account:owner-1 attempted to edit non-editable session:{SESSION}."],
    ),
    "unknown": (
        _edit([]),
        [f"account:owner-1 attempted to edit non-existing session:{SESSION}."],
    ),
    "wrong-mfa": (_activate("abc"), [f"session:{SESSION} invalidated due to wrong MFA."]),
    "new-db-failure": (
        CASES["new-db-failure"][0],
        ["An unexpected error has occurred (HTTP 500)."],
    ),
    "rename-db-failure": (
        CASES["rename-db-failure"][0],
        ["An unexpected error has occurred (HTTP 500)."],
    ),
}


@pytest.mark.parametrize("stack", [legacy, new], ids=["legacy", "new"])
@pytest.mark.parametrize(("request_", "expected"), AUDITED.values(), ids=AUDITED.keys())
def test_audit_log(caplog, stack, request_, expected):
    with caplog.at_level(logging.AUDIT):
        stack(request_)
    assert [r.getMessage() for r in caplog.records if r.levelno == logging.AUDIT] == expected


def _db(account=OWNER, sessions=FOUND, updated=True):
    db = MagicMock()
    db.account_by_session_token.return_value = account
    db.sessions.return_value = sessions
    db.update_session.return_value = updated
    return db


OUTCOMES = {
    "activated": ("123456", _db(), ActivationOutcome.ACTIVATED, False),
    "not-a-number": ("abc", _db(), ActivationOutcome.INVALID_MFA, True),
    "no-code": (None, _db(), ActivationOutcome.INVALID_MFA, True),
    "unknown-account": ("123456", _db(account=None), ActivationOutcome.UNAUTHENTICATED, True),
    "account-without-uuid": ("123456", _db(account={}), ActivationOutcome.UNAUTHENTICATED, True),
    "unknown-session": ("123456", _db(sessions=None), ActivationOutcome.INVALID_MFA, True),
    "update-failed": ("123456", _db(updated=False), ActivationOutcome.UPDATE_FAILED, False),
}


@pytest.mark.parametrize(
    ("code", "db", "outcome", "removed"), OUTCOMES.values(), ids=OUTCOMES.keys()
)
def test_activate_session(caplog, code, db, outcome, removed):
    with caplog.at_level(logging.ACCESS):
        assert activate_session(db, SESSION, "token", code) is outcome

    assert db.delete_inactive_session_by_uuid.called == removed
    logged = [r.getMessage() for r in caplog.records if r.levelno == logging.ACCESS]
    message = f"Removed session {SESSION} due to 2FA mismatch."
    assert (message in logged) == removed
