"""Compare the ported private link routes with legacy, and test the private link service."""

import logging
from datetime import datetime, timedelta
from unittest.mock import MagicMock

import pytest

from djehuty.services import private_links
from djehuty.web import validator
from djehuty.web.locks import LockTypes
from tests.unit.my.parity import Request, assert_parity, legacy, new

ITEM = "22222222-2222-4222-8222-222222222222"
CONTAINER = "11111111-1111-4111-8111-111111111111"
LOGGED_IN = {"account_by_session_token": {"uuid": "owner-1", "may_impersonate": False}}
NOT_HTML = {"Accept": "application/json"}
REFERER = {"Referer": f"http://localhost/my/datasets/{ITEM}/private_links"}
FORM = {"whom": "reviewers", "purpose": "review", "expires_date": "7 days"}
LINKS = [
    {"id_string": "past", "purpose": "a", "whom": "b", "expires_date": "2020-01-01T00:00:00"},
    {"id_string": "future", "expires_date": "2999-01-01T00:00:00"},
    {"id_string": "forever"},
]
ITEM_TYPES = ["datasets", "collections"]


def _returns(**overrides):
    item = {"uuid": ITEM, "container_uuid": CONTAINER, "uri": f"item:{ITEM}", "title": "Title"}
    return {
        **LOGGED_IN,
        "datasets": [item],
        "collections": [item],
        "private_links": LINKS,
        "delete_private_links": True,
        **overrides,
    }


def _request(item_type, action, uuid=ITEM, returns=None, **kwargs):
    returns = _returns() if returns is None else returns
    return Request(f"/my/{item_type}/{uuid}/{action}", returns, **kwargs)


def _unknown():
    return _returns(datasets=[], collections=[])


LIST = "private_links"
NEW = "private_link/new"
DELETE = "private_link/abc/delete"

SHARED_CASES = {
    "list": (LIST, {}, 200, []),
    "list-empty": (LIST, {"returns": _returns(private_links=[])}, 200, []),
    "list-without-back": (f"{LIST}?go_back=no", {}, 200, []),
    "list-unknown": (LIST, {"returns": _unknown()}, 403, []),
    "list-anonymous": (LIST, {"returns": {}, "token": None}, 403, []),
    "list-wrong-method": (LIST, {"method": "POST"}, 405, []),
    "list-not-html": (LIST, {"headers": NOT_HTML}, 406, []),
    "list-malformed-uuid": (LIST, {"uuid": "nope"}, 404, []),
    "new-anonymous": (NEW, {"returns": {}, "token": None}, 403, []),
    "new-not-html": (NEW, {"headers": NOT_HTML}, 406, []),
    "new-malformed-uuid": (NEW, {"uuid": "nope"}, 404, []),
    "delete": (DELETE, {"headers": REFERER}, 302, ["delete_private_links"]),
    "delete-without-referer": (DELETE, {}, 302, ["delete_private_links"]),
    "delete-db-failure": (
        DELETE,
        {"returns": _returns(delete_private_links=None)},
        500,
        ["delete_private_links"],
    ),
    "delete-unknown": (DELETE, {"returns": _unknown()}, 500, []),
    "delete-anonymous": (DELETE, {"returns": {}, "token": None}, 403, []),
    "delete-not-html": (DELETE, {"headers": NOT_HTML}, 406, []),
    "delete-malformed-uuid": (DELETE, {"uuid": "nope"}, 404, []),
}


def _assert_parity(monkeypatch, request_, status, writes):
    observed = assert_parity(monkeypatch, request_)
    assert observed.status == status
    assert [name for name, _, _ in observed.writes] == writes


@pytest.mark.parametrize("item_type", ITEM_TYPES)
@pytest.mark.parametrize(
    ("action", "options", "status", "writes"), SHARED_CASES.values(), ids=SHARED_CASES.keys()
)
def test_parity(monkeypatch, item_type, action, options, status, writes):
    _assert_parity(monkeypatch, _request(item_type, action, **options), status, writes)


def _post(**fields):
    return _request("datasets", NEW, method="POST", form={**FORM, **fields})


NEW_CASES = {
    "dataset-form": (_request("datasets", NEW), 200, []),
    "dataset-unknown": (_request("datasets", NEW, returns=_unknown()), 403, []),
    "dataset-wrong-method": (_request("datasets", NEW, method="PUT"), 405, []),
    "dataset-create": (_post(), 302, ["insert_private_link"]),
    "dataset-create-anonymized": (_post(anonymize_link="on"), 302, ["insert_private_link"]),
    "dataset-create-forever": (
        _post(expires_date="indefinitely"),
        302,
        ["insert_private_link"],
    ),
    "dataset-create-bad-expiry": (_post(expires_date="2 days"), 400, []),
    "dataset-create-too-long": (_post(whom="x" * 200), 400, []),
    "dataset-create-without-expiry": (
        _request("datasets", NEW, method="POST", form={"whom": "reviewers"}),
        400,
        [],
    ),
    "collection-create": (_request("collections", NEW), 302, ["insert_private_link"]),
    "collection-create-post": (
        _request("collections", NEW, method="POST"),
        302,
        ["insert_private_link"],
    ),
    "collection-unknown": (_request("collections", NEW, returns=_unknown()), 500, []),
}


@pytest.mark.parametrize(("request_", "status", "writes"), NEW_CASES.values(), ids=NEW_CASES.keys())
def test_new_parity(monkeypatch, request_, status, writes):
    _assert_parity(monkeypatch, request_, status, writes)


AUDITED = {
    "list-dataset": (
        _request("datasets", LIST, returns=_unknown()),
        [f"account:owner-1 attempted to get private links of dataset:{ITEM}."],
    ),
    "list-collection": (
        _request("collections", LIST, returns=_unknown()),
        [f"account:owner-1 attempted to get private links of collection:{ITEM}."],
    ),
    "new-dataset": (
        _request("datasets", NEW, returns=_unknown()),
        [f"account:owner-1 attempted to create private link for dataset:{ITEM}."],
    ),
    "delete-db-failure": (
        _request("datasets", DELETE, returns=_returns(delete_private_links=None)),
        ["An unexpected error has occurred (HTTP 500)."],
    ),
}


@pytest.mark.parametrize("stack", [legacy, new], ids=["legacy", "new"])
@pytest.mark.parametrize(("request_", "expected"), AUDITED.values(), ids=AUDITED.keys())
def test_audit_log(caplog, stack, request_, expected):
    with caplog.at_level(logging.AUDIT):
        stack(request_)
    assert [r.getMessage() for r in caplog.records if r.levelno == logging.AUDIT] == expected


@pytest.mark.parametrize(("option", "days"), [("1 day", 1), ("7 days", 7), ("30 days", 30)])
def test_link_options_expiry(option, days):
    before = datetime.now()
    expires = private_links.link_options({"expires_date": option})["expires_date"]
    assert before <= expires - timedelta(days=days) <= datetime.now()


def test_link_options_without_expiry():
    options = private_links.link_options({"expires_date": "indefinitely", "anonymize_link": "on"})
    assert options == {"whom": None, "purpose": None, "anonymize": True, "expires_date": None}


def test_link_options_requires_an_expiry():
    with pytest.raises(validator.ValidationError):
        private_links.link_options({})


def test_mark_expired():
    links = [dict(link) for link in LINKS]
    private_links.mark_expired(links)
    assert [link["is_expired"] for link in links] == [True, False, False]


def _is_locked():
    return private_links._process_locks.locks[LockTypes.PRIVATE_LINKS].locked()


CHANGES = {
    "create": (private_links.create_private_link, "insert_private_link", "dataset"),
    "delete": (private_links.delete_private_link, "delete_private_links", "link-1"),
}


@pytest.mark.parametrize(("change", "method", "argument"), CHANGES.values(), ids=CHANGES.keys())
def test_lock_is_held_and_released_when_the_db_raises(change, method, argument):
    held = []

    def fail(*args, **kwargs):  # noqa: ARG001
        held.append(_is_locked())
        raise RuntimeError

    db = MagicMock()
    getattr(db, method).side_effect = fail
    with pytest.raises(RuntimeError):
        change(db, ITEM, "owner-1", argument)
    assert held == [True]
    assert not _is_locked()
