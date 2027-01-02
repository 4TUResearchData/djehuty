"""Compare the ported /my/profile routes with legacy, and test the ORCID service."""

import logging
from unittest.mock import MagicMock

import pytest
import requests

from djehuty.services.auth import connect_orcid, exchange_orcid_code
from djehuty.web.config import config
from tests.unit.my.parity import Request, assert_parity, legacy, new

CONNECT = "/my/profile/connect-with-orcid"
ORCID = "0000-0001-2345-6789"
OWNER = {"uuid": "owner-1", "may_impersonate": False}
LOGGED_IN = {"account_by_session_token": OWNER}
PROFILE = {
    **LOGGED_IN,
    "accounts": [{"account_uuid": "owner-1", "author_uuid": "author-1", "first_name": "Ada"}],
    "categories_tree": [
        {"uuid": "c-1", "title": "Physics", "subcategories": [{"uuid": "c-2", "title": "Optics"}]}
    ],
}
NOT_HTML = {"Accept": "application/json"}
RECORD = {"orcid": ORCID, "name": "Ada Lovelace"}


def _connect(authors=({"uuid": "author-1"},), updated=True, account=OWNER, **kwargs):
    returns = {
        "account_by_session_token": account,
        "authors": list(authors),
        "insert_author": "author-2",
        "update_orcid_for_account": updated,
    }
    return Request(f"{CONNECT}?code=abc123", returns, **kwargs)


@pytest.fixture
def orcid(monkeypatch):
    """Configure ORCID and fake its token endpoint. Return the fake."""
    monkeypatch.setattr(config, "orcid_endpoint", "https://orcid.example/oauth")
    monkeypatch.setattr(config, "orcid_client_id", "client-1")
    monkeypatch.setattr(config, "orcid_client_secret", "test-secret")
    post = MagicMock()
    post.return_value.status_code = 200
    post.return_value.json.return_value = RECORD
    monkeypatch.setattr(requests, "post", post)
    return post


PROFILE_CASES = {
    "profile": (Request("/my/profile", PROFILE), 200),
    "head": (Request("/my/profile", PROFILE, method="HEAD"), 200),
    "unknown-account": (Request("/my/profile", {**PROFILE, "accounts": []}), 403),
    "anonymous": (Request("/my/profile", {}, token=None), 403),
    "not-html": (Request("/my/profile", PROFILE, headers=NOT_HTML), 406),
    "wrong-method": (Request("/my/profile", PROFILE, method="POST"), 405),
    "wrong-method-not-html": (
        Request("/my/profile", PROFILE, method="POST", headers=NOT_HTML),
        405,
    ),
}


@pytest.mark.parametrize(("request_", "status"), PROFILE_CASES.values(), ids=PROFILE_CASES.keys())
def test_profile_parity(monkeypatch, request_, status):
    assert assert_parity(monkeypatch, request_).status == status


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_connect_without_orcid_configured(monkeypatch, method):
    monkeypatch.setattr(config, "orcid_endpoint", None)
    assert assert_parity(monkeypatch, _connect(method=method)).status == 404


CONNECT_CASES = {
    "start": (Request(CONNECT, LOGGED_IN), 302, [], False),
    "start-anonymous": (Request(CONNECT, {}, token=None), 302, [], False),
    "not-html": (_connect(headers=NOT_HTML), 406, [], False),
    "wrong-method": (_connect(method="POST"), 405, [], False),
    "code-too-long": (Request(f"{CONNECT}?code=12345678901", LOGGED_IN), 403, [], False),
    "connect": (_connect(), 302, ["update_orcid_for_account"], True),
    "no-author-record": (_connect(authors=[]), 302, ["update_orcid_for_account"], True),
    "empty-author-record": (
        _connect(authors=[{}]),
        302,
        ["insert_author", "update_orcid_for_account"],
        True,
    ),
    "db-failure": (_connect(updated=False), 500, ["update_orcid_for_account"], True),
    "anonymous": (_connect(account=None), 403, [], True),
}


@pytest.mark.parametrize(
    ("request_", "status", "writes", "exchanged"), CONNECT_CASES.values(), ids=CONNECT_CASES.keys()
)
def test_connect_parity(monkeypatch, orcid, request_, status, writes, exchanged):
    observed = assert_parity(monkeypatch, request_)
    assert observed.status == status
    assert [name for name, _, _ in observed.writes] == writes

    calls = orcid.call_args_list
    assert len(calls) == (2 if exchanged else 0)
    if exchanged:
        assert calls[0] == calls[1]


def test_connect_starts_at_orcid(monkeypatch, orcid):  # noqa: ARG001
    location = assert_parity(monkeypatch, Request(CONNECT, LOGGED_IN)).location
    assert location == (
        "https://orcid.example/oauth/authorize?client_id=client-1&response_type=code"
        f"&scope=/authenticate&redirect_uri=http://127.0.0.1:8080{CONNECT}"
    )


def test_connect_refused_by_orcid(monkeypatch, orcid):
    orcid.return_value.status_code = 401
    observed = assert_parity(monkeypatch, _connect())
    assert (observed.status, observed.writes) == (403, [])


def test_connect_when_orcid_is_unreachable(monkeypatch, orcid):
    orcid.side_effect = requests.ConnectionError
    observed = assert_parity(monkeypatch, _connect())
    assert (observed.status, observed.writes) == (500, [])


AUDITED = {
    "anonymous": (
        _connect(account=None),
        RECORD,
        ["account:None failed to authenticate ORCID."],
    ),
    "no-orcid-in-record": (
        _connect(),
        {"name": "Ada Lovelace"},
        ["account:owner-1 failed to authenticate ORCID."],
    ),
    "db-failure": (_connect(updated=False), RECORD, ["Failed to update ORCID for owner-1"]),
    "connected": (_connect(), RECORD, []),
}


@pytest.mark.parametrize("stack", [legacy, new], ids=["legacy", "new"])
@pytest.mark.parametrize(("request_", "record", "expected"), AUDITED.values(), ids=AUDITED.keys())
def test_audit_log(caplog, orcid, stack, request_, record, expected):
    orcid.return_value.json.return_value = record
    with caplog.at_level(logging.AUDIT):
        stack(request_)
    assert [r.getMessage() for r in caplog.records if r.levelno == logging.AUDIT] == expected


def test_exchange_orcid_code(orcid):
    assert exchange_orcid_code("abc123", CONNECT) == RECORD
    assert orcid.call_args.kwargs["params"]["code"] == "abc123"


@pytest.mark.parametrize("code", [None, "12345678901"])
def test_exchange_rejects_an_invalid_code(orcid, code):
    assert exchange_orcid_code(code, CONNECT) is None
    orcid.assert_not_called()


@pytest.mark.parametrize(
    ("full_name", "first_name", "last_name"),
    [
        ("Ada Lovelace", "Ada", "Lovelace"),
        ("Ada King Lovelace", "Ada", "King Lovelace"),
        ("Ada", None, None),
        (None, None, None),
    ],
)
def test_connect_orcid_splits_the_name(full_name, first_name, last_name):
    db = MagicMock()
    db.authors.return_value = [{}]
    assert connect_orcid(db, "owner-1", ORCID, full_name)

    inserted = db.insert_author.call_args.kwargs
    assert (inserted["first_name"], inserted["last_name"]) == (first_name, last_name)
    db.update_orcid_for_account.assert_called_once_with("owner-1", ORCID)
