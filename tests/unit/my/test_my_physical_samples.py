"""Compare the physical sample routes with legacy and test their services."""

import logging
from unittest.mock import MagicMock

import pytest

from djehuty.services.drafts import groups_for_account
from djehuty.services.permissions import account_can_use_igsn
from djehuty.services.physical_samples import editable_draft
from djehuty.web.config import config
from tests.unit.my.parity import RecordingDb, Request, assert_parity, legacy, new

CONTAINER = "11111111-1111-4111-8111-111111111111"
SAMPLE = "22222222-2222-4222-8222-222222222222"
AUTHOR = "44444444-4444-4444-8444-444444444444"
NOT_HTML = {"Accept": "application/json"}
DRAFT = {
    "container_uuid": CONTAINER,
    "sample_uuid": SAMPLE,
    "account_uuid": "owner-1",
    "title": "Basalt core",
    "created_date": "2026-01-02T03:04:05",
}
CREATE_DRAFT = "create_draft_from_published_physical_sample"


@pytest.fixture(autouse=True)
def igsn(monkeypatch):
    monkeypatch.setattr(config, "igsn_prefix", "10.1234")
    monkeypatch.setattr(config, "igsn_enabled", True)
    monkeypatch.setattr(config, "igsn_allowed_domains", [])


def _samples(**filters):
    """Return a different sample for each list on the overview page."""
    if "container_uuid" in filters:
        return [dict(DRAFT)]
    if filters["is_under_review"]:
        return [{**DRAFT, "title": "Reviewed", "is_under_review": True}]
    if filters.get("is_published", True):
        return [{**DRAFT, "title": "Published"}]
    return [dict(DRAFT)]


def _group(group_id=None, parent_id=None, **_):
    if group_id is not None:
        return [{"id": group_id, "name": "Own group"}]
    if parent_id == 28585:
        return [{"id": 1, "name": "Delft"}, {"id": 2, "name": "Twente"}]
    return [{"id": parent_id * 10, "name": f"Faculty {parent_id}"}]


def _returns(**overrides):
    return {
        "account_by_session_token": {"uuid": "owner-1", "may_impersonate": False},
        "is_depositor": True,
        "account_by_uuid": {"uuid": "owner-1", "author_uuid": AUTHOR, "group_id": 10},
        "physical_samples": _samples,
        "group": _group,
        "categories_tree": [
            {"uuid": "c1", "title": "Earth", "subcategories": [{"uuid": "c2", "title": "Rock"}]}
        ],
        "insert_physical_sample": (CONTAINER, SAMPLE),
        "update_item_list": True,
        "delete_physical_sample": True,
        **overrides,
    }


def _only_published():
    """Return db answers where the draft only exists after its creation."""
    state = {"calls": 0}

    def physical_samples(**_):
        state["calls"] += 1
        # Each stack looks twice: before and after creating the draft.
        return [] if state["calls"] % 2 else [dict(DRAFT)]

    return _returns(physical_samples=physical_samples, **{CREATE_DRAFT: SAMPLE})


def _request(path="", returns=None, **kwargs):
    return Request(
        f"/my/physical-samples{path}", _returns() if returns is None else returns, **kwargs
    )


NEW = "/new"
SUBMITTED = "/submitted-for-review"
EDIT = f"/{CONTAINER}/edit"
DELETE = f"/{CONTAINER}/delete"
INSERTED = ["insert_physical_sample", "update_item_list"]

CASES = {
    "list": (_request(), 200, []),
    "list-empty": (_request(returns=_returns(physical_samples=[])), 200, []),
    "list-post": (_request(method="POST"), 200, []),
    "new": (_request(NEW), 302, INSERTED),
    "new-post": (_request(NEW, method="POST"), 302, INSERTED),
    "new-without-author": (
        _request(NEW, _returns(account_by_uuid={"uuid": "owner-1"})),
        302,
        ["insert_physical_sample"],
    ),
    "new-without-account": (
        _request(NEW, _returns(account_by_uuid=None)),
        302,
        ["insert_physical_sample"],
    ),
    "new-db-failure": (
        _request(NEW, _returns(insert_physical_sample=(None, None))),
        500,
        ["insert_physical_sample"],
    ),
    "submitted": (_request(SUBMITTED), 200, []),
    "submitted-post": (_request(SUBMITTED, method="POST"), 200, []),
    "edit-draft": (_request(EDIT), 200, []),
    "edit-head": (_request(EDIT, method="HEAD"), 200, []),
    "edit-only-published": (_request(EDIT, _only_published()), 200, [CREATE_DRAFT]),
    "edit-unknown": (
        _request(EDIT, _returns(physical_samples=[])),
        403,
        [CREATE_DRAFT],
    ),
    "edit-not-depositor": (_request(EDIT, _returns(is_depositor=False)), 200, []),
    "edit-wrong-method": (_request(EDIT, method="POST"), 405, []),
    "edit-malformed-uuid": (_request("/nope/edit"), 404, []),
    "delete": (_request(DELETE), 303, ["delete_physical_sample"]),
    "delete-unknown": (_request(DELETE, _returns(physical_samples=[])), 403, []),
    "delete-db-failure": (
        _request(DELETE, _returns(delete_physical_sample=False)),
        500,
        ["delete_physical_sample"],
    ),
    "delete-wrong-method": (_request(DELETE, method="DELETE"), 405, []),
    "delete-malformed-uuid": (_request("/nope/delete"), 404, []),
}
for _name, _path in {
    "list": "",
    "new": NEW,
    "submitted": SUBMITTED,
    "edit": EDIT,
    "delete": DELETE,
}.items():
    CASES[f"{_name}-anonymous"] = (_request(_path, {}, token=None), 403, [])
    CASES[f"{_name}-not-html"] = (_request(_path, headers=NOT_HTML), 406, [])
for _name, _path in {"list": "", "new": NEW, "submitted": SUBMITTED}.items():
    CASES[f"{_name}-not-depositor"] = (_request(_path, _returns(is_depositor=False)), 403, [])


def _assert_parity(monkeypatch, request_, status, writes):
    observed = assert_parity(monkeypatch, request_)
    assert observed.status == status
    assert [name for name, _, _ in observed.writes] == writes
    return observed


@pytest.mark.parametrize(("request_", "status", "writes"), CASES.values(), ids=CASES.keys())
def test_parity(monkeypatch, request_, status, writes):
    _assert_parity(monkeypatch, request_, status, writes)


WITHOUT_IGSN = {
    "list": (_request(), 403, []),
    "new": (_request(NEW), 403, []),
    "submitted": (_request(SUBMITTED), 200, []),
    "edit": (_request(EDIT), 403, []),
    "edit-malformed-uuid": (_request("/nope/edit"), 403, []),
    "delete": (_request(DELETE), 303, ["delete_physical_sample"]),
}


@pytest.mark.parametrize(
    ("request_", "status", "writes"), WITHOUT_IGSN.values(), ids=WITHOUT_IGSN.keys()
)
def test_parity_without_igsn(monkeypatch, request_, status, writes):
    monkeypatch.setattr(config, "igsn_prefix", None)
    _assert_parity(monkeypatch, request_, status, writes)


def test_edit_page_offers_every_group(monkeypatch):
    body = _assert_parity(monkeypatch, _request(EDIT), 200, []).body.decode()
    assert all(name in body for name in ("Delft", "Twente", "Faculty 1", "Faculty 2"))
    assert f"10.1234/{CONTAINER}" in body


UNEXPECTED = ["An unexpected error has occurred (HTTP 500)."]
AUDITED = {
    "list-not-depositor": (
        _request(returns=_returns(is_depositor=False)),
        ["account:owner-1 didn't pass privilege test 'is_depositor'."],
    ),
    "edit-unknown": (_request(EDIT, _returns(physical_samples=[])), []),
    "delete-unknown": (_request(DELETE, _returns(physical_samples=[])), []),
    "new-db-failure": (
        _request(NEW, _returns(insert_physical_sample=(None, None))),
        UNEXPECTED,
    ),
    "delete-db-failure": (_request(DELETE, _returns(delete_physical_sample=False)), UNEXPECTED),
}


@pytest.mark.parametrize("stack", [legacy, new], ids=["legacy", "new"])
@pytest.mark.parametrize(("request_", "expected"), AUDITED.values(), ids=AUDITED.keys())
def test_audit_log(caplog, stack, request_, expected):
    with caplog.at_level(logging.AUDIT):
        stack(request_)
    assert [r.getMessage() for r in caplog.records if r.levelno == logging.AUDIT] == expected


@pytest.mark.parametrize(
    ("account", "allowed"),
    [
        ({"domain": "tudelft.nl"}, True),
        ({"domain": "student.tudelft.nl"}, True),
        ({"domain": "nottudelft.nl"}, False),
        ({}, False),
        (None, False),
    ],
)
def test_igsn_allow_list(monkeypatch, account, allowed):
    monkeypatch.setattr(config, "igsn_allowed_domains", ["tudelft.nl"])
    assert account_can_use_igsn(RecordingDb({"account_by_uuid": account}), "owner-1") is allowed


def test_igsn_can_be_switched_off(monkeypatch):
    assert account_can_use_igsn(RecordingDb({}), "owner-1")
    monkeypatch.setattr(config, "igsn_enabled", False)
    assert not account_can_use_igsn(RecordingDb({}), "owner-1")


def test_editable_draft_prefers_the_existing_draft():
    db = RecordingDb({"physical_samples": [DRAFT]})
    assert editable_draft(db, CONTAINER, "owner-1") == DRAFT
    assert db.writes == []


def test_editable_draft_copies_the_published_sample():
    db = RecordingDb(_only_published())
    assert editable_draft(db, CONTAINER, "owner-1") == DRAFT
    assert db.writes == [(CREATE_DRAFT, [CONTAINER, "owner-1"], {})]


def test_editable_draft_without_a_sample():
    db = RecordingDb({"physical_samples": []})
    assert editable_draft(db, CONTAINER, "owner-1") is None


def test_groups_of_an_account_with_a_group():
    groups = groups_for_account(RecordingDb({"group": _group}), {"group_id": 10})
    assert groups == [{"id": 10, "name": "Own group"}]


def test_groups_of_an_account_without_a_group():
    groups = groups_for_account(RecordingDb({"group": _group}), {})
    assert [(g["id"], [s["id"] for s in g["subgroups"]]) for g in groups] == [(1, [10]), (2, [20])]


def test_groups_of_an_unusable_record():
    db = MagicMock()
    db.group.return_value = [{"name": "without an id"}]
    assert groups_for_account(db, {}) is None
