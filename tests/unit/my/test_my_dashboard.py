"""Compare the ported /my/dashboard with legacy, including its access and audit logs."""

import logging

import pytest

from tests.unit.my.parity import Request, assert_parity, legacy, new

OWNER = {"uuid": "owner-1", "may_impersonate": False}
ADMIN = {"uuid": "admin-1", "may_impersonate": True}
TARGET = "target-1"


def _returns(account, **overrides):
    return {
        "account_by_session_token": account,
        "accounts": [{"uuid": TARGET}],
        "account_by_uuid": {"uuid": "owner-1", "quota": 1000},
        "account_storage_used": 10,
        "quota_requests": [],
        "sessions": [],
        **overrides,
    }


CASES = {
    "anonymous": (Request("/my/dashboard", {}, token=None), 403),
    "anonymous-json": (
        Request("/my/dashboard", {}, token=None, headers={"Accept": "*/*"}),
        403,
    ),
    "not-html": (
        Request("/my/dashboard", _returns(OWNER), headers={"Accept": "application/json"}),
        406,
    ),
    "logged-in": (Request("/my/dashboard", _returns(OWNER)), 200),
    "pending-quota-request": (
        Request("/my/dashboard", _returns(OWNER, quota_requests=[{"requested_size": 5000}])),
        200,
    ),
    "no-quota": (Request("/my/dashboard", _returns(OWNER, account_by_uuid={})), 200),
    "post": (Request("/my/dashboard", _returns(OWNER), method="POST"), 200),
}


@pytest.mark.parametrize(("request_", "status"), CASES.values(), ids=CASES.keys())
def test_parity(monkeypatch, request_, status):
    assert assert_parity(monkeypatch, request_).status == status


IMPERSONATION = {
    "query": (ADMIN, Request("/my/dashboard?impersonate=7", {}), TARGET),
    "form": (ADMIN, Request("/my/dashboard", {}, method="POST", form={"impersonate": "7"}), TARGET),
    "json": (ADMIN, Request("/my/dashboard", {}, method="POST", json={"impersonate": "7"}), TARGET),
    "without-privilege": (OWNER, Request("/my/dashboard?impersonate=7", {}), "owner-1"),
}


@pytest.mark.parametrize("stack", [legacy, new], ids=["legacy", "new"])
@pytest.mark.parametrize(
    ("account", "template", "expected"), IMPERSONATION.values(), ids=IMPERSONATION.keys()
)
def test_impersonation(caplog, stack, account, template, expected):
    asked_for = []

    def sessions(account_uuid):
        asked_for.append(account_uuid)
        return []

    returns = _returns(account, sessions=sessions)
    request = Request(
        template.path, returns, method=template.method, form=template.form, json=template.json
    )
    with caplog.at_level(logging.ACCESS):
        assert stack(request).status == 200

    assert asked_for == [expected]
    logged = [r.getMessage() for r in caplog.records if r.levelno == logging.ACCESS]
    message = f"Account admin-1 impersonating account {TARGET}."
    assert (message in logged) == (expected == TARGET)
