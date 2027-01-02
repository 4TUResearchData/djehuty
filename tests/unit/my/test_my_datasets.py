"""Compare the dataset routes with legacy and test their services."""

import logging

import pytest

from djehuty.services.datasets import (
    VersionOutcome,
    add_storage_usage,
    dataset_by_id_or_uuid,
    new_dataset_version,
)
from djehuty.services.permissions import is_permitted, permission_record
from tests.unit.my.parity import RecordingDb, Request, assert_parity, legacy, new

CONTAINER = "11111111-1111-4111-8111-111111111111"
DATASET = "22222222-2222-4222-8222-222222222222"
AUTHOR = "44444444-4444-4444-8444-444444444444"
NOT_HTML = {"Accept": "application/json"}
CREATE_DRAFT = "create_draft_from_published_dataset"
DRAFT = {
    "uuid": DATASET,
    "container_uuid": CONTAINER,
    "account_uuid": "owner-1",
    "uri": f"dataset:{DATASET}",
    "git_uuid": "55555555-5555-4555-8555-555555555555",
    "title": "Draft dataset",
    "created_date": "2026-01-02T03:04:05",
}
PUBLISHED = {**DRAFT, "title": "Published dataset"}
SHARED = {**DRAFT, "account_uuid": "owner-2", "is_shared_with_me": True}
WITHOUT_GIT = {key: value for key, value in DRAFT.items() if key != "git_uuid"}


def _datasets(is_published=True, is_under_review=None, is_deleted=False, **_):
    """Return a different dataset for each list on the overview page."""
    if is_deleted:
        return [{**DRAFT, "title": "Deleted dataset", "deleted_date": "2026-03-04T05:06:07"}]
    if is_under_review:
        return [{**DRAFT, "title": "Reviewed", "review_submit_date": "2026-02-03T04:05:06"}]
    return [dict(PUBLISHED if is_published else DRAFT)]


def _only_published(is_published=True, **_):
    """Return the published dataset and no draft."""
    return [dict(PUBLISHED)] if is_published else []


def _deleted_draft(is_published=True, is_deleted=False, **_):
    """Return the published dataset, and the deleted draft unless it is filtered out."""
    if is_published:
        return [dict(PUBLISHED)]
    return [] if is_deleted is False else [{**DRAFT, "is_deleted": True}]


def _group(group_id=None, parent_id=None, **_):
    """Return the group with that ID, or the children of a parent group."""
    if group_id is not None:
        return [{"id": group_id, "name": "Own group"}]
    if parent_id == 28585:
        return [{"id": 1, "name": "Delft"}]
    return [{"id": parent_id * 10, "name": f"Faculty {parent_id}"}]


def _returns(**overrides):
    """Return the fake db answers, with overrides."""
    return {
        "account_by_session_token": {"uuid": "owner-1", "may_impersonate": False},
        "is_depositor": True,
        "account_by_uuid": {"uuid": "owner-1", "author_uuid": AUTHOR, "group_id": 10},
        "datasets": _datasets,
        "dataset_storage_used": 1500,
        "derived_from": [],
        "group": _group,
        "categories_tree": [
            {"uuid": "c1", "title": "Earth", "subcategories": [{"uuid": "c2", "title": "Rock"}]}
        ],
        "insert_dataset": (CONTAINER, DATASET),
        "update_item_list": True,
        "update_dataset_git_uuid": (True, "66666666-6666-4666-8666-666666666666"),
        CREATE_DRAFT: DATASET,
        **overrides,
    }


def _request(path="", returns=None, **kwargs):
    return Request(f"/my/datasets{path}", _returns() if returns is None else returns, **kwargs)


def _shared(**record):
    """Return the db answers for a collaborator with these permissions."""
    return _returns(datasets=[SHARED], item_collaborative_permissions=record)


NEW = "/new"
SUBMITTED = "/submitted-for-review"
EDIT = f"/{CONTAINER}/edit"
VERSION = f"/{CONTAINER}/new-version-draft"
INSERTED = ["insert_dataset", "update_item_list"]
NOTHING = _returns(datasets=[])
GIT_FAILURE = _returns(datasets=[WITHOUT_GIT], update_dataset_git_uuid=(False, None))
VERSION_FAILURE = _returns(datasets=_only_published, **{CREATE_DRAFT: None})

CASES = {
    "list": (_request(), 200, []),
    "list-empty": (_request(returns=NOTHING), 200, []),
    "list-metadata-record": (
        _request(returns=_returns(datasets=[{**DRAFT, "is_metadata_record": True}])),
        200,
        [],
    ),
    "list-not-depositor": (_request(returns=_returns(is_depositor=False)), 200, []),
    "new": (_request(NEW), 302, INSERTED),
    "new-without-author-and-group": (
        _request(NEW, _returns(account_by_uuid={"uuid": "owner-1"})),
        302,
        ["insert_dataset"],
    ),
    "new-db-failure": (
        _request(NEW, _returns(insert_dataset=(None, None))),
        500,
        ["insert_dataset"],
    ),
    "submitted": (_request(SUBMITTED), 200, []),
    "edit": (_request(EDIT), 200, []),
    "edit-numeric-id": (_request("/7/edit"), 200, []),
    "edit-container-doi": (
        _request(EDIT, _returns(datasets=[{**DRAFT, "container_doi": "10.5/abc"}])),
        200,
        [],
    ),
    "edit-derived-from": (_request(EDIT, _returns(derived_from=["10.5/source"])), 200, []),
    "edit-without-git-uuid": (
        _request(EDIT, _returns(datasets=[WITHOUT_GIT])),
        200,
        ["update_dataset_git_uuid"],
    ),
    "edit-git-uuid-failure": (_request(EDIT, GIT_FAILURE), 500, ["update_dataset_git_uuid"]),
    "edit-collaborator": (
        _request(EDIT, _shared(metadata_read=True, metadata_edit=True)),
        200,
        [],
    ),
    "edit-collaborator-read-only": (_request(EDIT, _shared(metadata_read=True)), 200, []),
    "edit-collaborator-denied": (_request(EDIT, _shared(data_read=True)), 403, []),
    "edit-unknown": (_request(EDIT, NOTHING), 403, []),
    "edit-malformed-id": (_request("/nope/edit"), 403, []),
    "edit-not-depositor": (_request(EDIT, _returns(is_depositor=False)), 200, []),
    "version": (_request(VERSION, _returns(datasets=_only_published)), 302, [CREATE_DRAFT]),
    "version-existing-draft": (_request(VERSION), 302, []),
    "version-deleted-draft": (_request(VERSION, _returns(datasets=_deleted_draft)), 302, []),
    "version-unknown": (_request(VERSION, NOTHING), 403, []),
    "version-malformed-id": (_request("/nope/new-version-draft"), 403, []),
    "version-db-failure": (_request(VERSION, VERSION_FAILURE), 500, [CREATE_DRAFT]),
}
PATHS = {
    "list": ("", 200, []),
    "new": (NEW, 302, INSERTED),
    "submitted": (SUBMITTED, 200, []),
    "edit": (EDIT, 200, []),
    "version": (VERSION, 302, []),
}
for _name, (_path, _status, _writes) in PATHS.items():
    CASES[f"{_name}-anonymous"] = (_request(_path, {}, token=None), 403, [])
    CASES[f"{_name}-not-html"] = (_request(_path, headers=NOT_HTML), 406, [])
    CASES[f"{_name}-post"] = (_request(_path, method="POST"), _status, _writes)
for _name in ("new", "submitted", "version"):
    _path = PATHS[_name][0]
    CASES[f"{_name}-not-depositor"] = (_request(_path, _returns(is_depositor=False)), 403, [])


@pytest.mark.parametrize(("request_", "status", "writes"), CASES.values(), ids=CASES.keys())
def test_parity(monkeypatch, request_, status, writes):
    observed = assert_parity(monkeypatch, request_)
    assert observed.status == status
    assert [name for name, _, _ in observed.writes] == writes


def test_list_page_shows_every_kind_of_dataset(monkeypatch):
    body = assert_parity(monkeypatch, _request()).body.decode()
    for title in ("Draft dataset", "Reviewed", "Published dataset", "Deleted dataset"):
        assert title in body


def test_edit_page_offers_every_group(monkeypatch):
    body = assert_parity(monkeypatch, _request(EDIT)).body.decode()
    assert "Delft" in body
    assert "Own group" not in body


@pytest.mark.parametrize(
    ("datasets", "location"),
    [(_datasets, f"/my/datasets/{CONTAINER}/edit"), (_deleted_draft, "/my/datasets")],
    ids=["draft", "deleted-draft"],
)
def test_new_version_redirect(monkeypatch, datasets, location):
    observed = assert_parity(monkeypatch, _request(VERSION, _returns(datasets=datasets)))
    assert observed.location == location


UNEXPECTED = ["An unexpected error has occurred (HTTP 500)."]
AUDITED = {
    "edit-unknown": (
        _request(EDIT, NOTHING),
        [f"account:owner-1 attempted to access dataset:{CONTAINER}."],
    ),
    "edit-collaborator-denied": (
        _request(EDIT, _shared(data_read=True)),
        [f"account:owner-1 attempted action requiring 'metadata_read' on {DATASET}."],
    ),
    "version-unknown": (
        _request(VERSION, NOTHING),
        [f"account:owner-1 attempted to create new version of dataset:{CONTAINER}."],
    ),
    "new-db-failure": (_request(NEW, _returns(insert_dataset=(None, None))), UNEXPECTED),
    "edit-git-uuid-failure": (_request(EDIT, GIT_FAILURE), UNEXPECTED),
    "version-db-failure": (_request(VERSION, VERSION_FAILURE), UNEXPECTED),
}


@pytest.mark.parametrize("stack", [legacy, new], ids=["legacy", "new"])
@pytest.mark.parametrize(("request_", "expected"), AUDITED.values(), ids=AUDITED.keys())
def test_audit_log(caplog, stack, request_, expected):
    with caplog.at_level(logging.AUDIT):
        stack(request_)
    assert [r.getMessage() for r in caplog.records if r.levelno == logging.AUDIT] == expected


@pytest.mark.parametrize("stack", [legacy, new], ids=["legacy", "new"])
def test_edit_skips_the_cache(stack):
    asked = []

    def datasets(**filters):
        asked.append(filters["use_cache"])
        return [dict(DRAFT)]

    stack(_request(EDIT, _returns(datasets=datasets)))
    assert asked == [False]


@pytest.mark.parametrize(
    ("identifier", "expected"),
    [("7", {"dataset_id": 7}), (CONTAINER, {"container_uuid": CONTAINER})],
)
def test_lookup_by_id_or_uuid(identifier, expected):
    asked = []

    def datasets(**filters):
        asked.append(filters)
        return [DRAFT]

    db = RecordingDb({"datasets": datasets})
    assert dataset_by_id_or_uuid(db, identifier, "owner-1", is_published=False) == DRAFT
    assert expected.items() <= asked[0].items()
    assert asked[0]["account_uuid"] == "owner-1"
    assert asked[0]["is_published"] is False
    assert asked[0]["is_deleted"] is False


def test_lookup_ignores_a_malformed_id():
    db = RecordingDb({"datasets": [DRAFT]})
    assert dataset_by_id_or_uuid(db, "nope", "owner-1", is_published=False) is None


@pytest.mark.parametrize(
    ("returns", "outcome"),
    [
        (_returns(), VersionOutcome.DRAFT_READY),
        (_returns(datasets=_only_published), VersionOutcome.DRAFT_READY),
        (_returns(datasets=_deleted_draft), VersionOutcome.DELETED_DRAFT_EXISTS),
        (VERSION_FAILURE, VersionOutcome.FAILED),
    ],
    ids=["existing-draft", "created", "deleted-draft", "db-failure"],
)
def test_new_version_outcome(returns, outcome):
    assert new_dataset_version(RecordingDb(returns), CONTAINER, "owner-1") is outcome


def test_new_version_skips_the_cache():
    asked = []

    def datasets(**filters):
        asked.append(filters["use_cache"])
        return [DRAFT]

    new_dataset_version(RecordingDb({"datasets": datasets}), CONTAINER, "owner-1")
    assert asked == [False]


def test_storage_usage_of_a_metadata_record_is_zero():
    datasets = [dict(DRAFT), {**DRAFT, "is_metadata_record": True}]
    add_storage_usage(RecordingDb(_returns()), datasets)
    assert [dataset["storage_used"] for dataset in datasets] == ["1.50KB", "0B"]


RECORD = {"metadata_read": True, "metadata_edit": False}


@pytest.mark.parametrize(
    ("item", "permissions", "expected"),
    [
        (DRAFT, "metadata_read", (True, None)),
        (SHARED, "metadata_read", (True, RECORD)),
        (SHARED, "metadata_edit", (False, None)),
        (SHARED, ["metadata_read", "metadata_edit"], (False, None)),
        (SHARED, [], (False, None)),
        ({"is_shared_with_me": True}, "metadata_read", (False, None)),
    ],
    ids=["owner", "granted", "denied", "one-denied", "no-permission-asked", "without-uuid"],
)
def test_permission_record(item, permissions, expected):
    db = RecordingDb({"item_collaborative_permissions": RECORD})
    assert permission_record(db, "owner-1", item, "dataset", permissions) == expected
    assert is_permitted(db, "owner-1", item, "dataset", permissions) is expected[0]
