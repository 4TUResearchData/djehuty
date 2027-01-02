"""Compare the collection routes with legacy and test their services."""

import logging

import pytest

from djehuty.services.collections import (
    add_item_counts,
    collection_by_id_or_uuid,
    new_collection_version,
)
from tests.unit.my.parity import RecordingDb, Request, assert_parity, legacy, new

CONTAINER = "11111111-1111-4111-8111-111111111111"
COLLECTION = "22222222-2222-4222-8222-222222222222"
AUTHOR = "44444444-4444-4444-8444-444444444444"
NOT_HTML = {"Accept": "application/json"}
CREATE_DRAFT = "create_draft_from_published_collection"
DRAFT = {
    "uuid": COLLECTION,
    "container_uuid": CONTAINER,
    "uri": f"collection:{COLLECTION}",
    "title": "Draft collection",
    "created_date": "2026-01-02T03:04:05",
}
PUBLISHED = {
    **DRAFT,
    "uri": "collection:published",
    "title": "Published collection",
    "published_date": "2026-02-03T04:05:06",
}


def _collections(is_published=True, **_):
    """Return the published or the draft collection, depending on the filter."""
    return [dict(PUBLISHED if is_published else DRAFT)]


def _only_published(is_published=True, **_):
    """Return the published collection and no draft."""
    return [dict(PUBLISHED)] if is_published else []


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
        "collections": _collections,
        "collections_dataset_counts": {DRAFT["uri"]: 3},
        "collections_physical_sample_counts": {DRAFT["uri"]: 4, PUBLISHED["uri"]: 5},
        "group": _group,
        "categories_tree": [
            {"uuid": "c1", "title": "Earth", "subcategories": [{"uuid": "c2", "title": "Rock"}]}
        ],
        "insert_collection": (CONTAINER, COLLECTION),
        "update_item_list": True,
        "delete_collection_draft": True,
        CREATE_DRAFT: COLLECTION,
        **overrides,
    }


def _request(path="", returns=None, **kwargs):
    return Request(f"/my/collections{path}", _returns() if returns is None else returns, **kwargs)


NEW = "/new"
PUBLISHED_PAGE = f"/published/{CONTAINER}"
EDIT = f"/{CONTAINER}/edit"
VERSION = f"/{CONTAINER}/new-version-draft"
DELETE = f"/{CONTAINER}/delete"
INSERTED = ["insert_collection", "update_item_list"]
NOTHING = _returns(collections=[])

CASES = {
    "list": (_request(), 200, []),
    "list-empty": (_request(returns=NOTHING), 200, []),
    "list-not-depositor": (_request(returns=_returns(is_depositor=False)), 200, []),
    "new": (_request(NEW), 302, INSERTED),
    "new-without-author": (
        _request(NEW, _returns(account_by_uuid={"uuid": "owner-1"})),
        302,
        ["insert_collection"],
    ),
    "new-db-failure": (
        _request(NEW, _returns(insert_collection=(None, None))),
        500,
        ["insert_collection"],
    ),
    "published": (_request(PUBLISHED_PAGE), 200, []),
    "published-before-edit": (_request("/published/edit"), 200, []),
    "published-before-private-links": (_request("/published/private_links"), 200, []),
    "edit": (_request(EDIT), 200, []),
    "edit-numeric-id": (_request("/7/edit"), 200, []),
    "edit-container-doi": (
        _request(EDIT, _returns(collections=[{**DRAFT, "container_doi": "10.5/abc"}])),
        200,
        [],
    ),
    "edit-without-group": (
        _request(EDIT, _returns(account_by_uuid={"uuid": "owner-1"})),
        200,
        [],
    ),
    "edit-without-account": (_request(EDIT, _returns(account_by_uuid=None)), 500, []),
    "edit-unknown": (_request(EDIT, NOTHING), 403, []),
    "edit-malformed-id": (_request("/nope/edit"), 403, []),
    "edit-not-depositor": (_request(EDIT, _returns(is_depositor=False)), 200, []),
    "version": (_request(VERSION, _returns(collections=_only_published)), 302, [CREATE_DRAFT]),
    "version-existing-draft": (_request(VERSION), 302, []),
    "version-unknown": (_request(VERSION, NOTHING), 403, []),
    "version-malformed-id": (_request("/nope/new-version-draft"), 403, []),
    "version-db-failure": (
        _request(VERSION, _returns(collections=_only_published, **{CREATE_DRAFT: None})),
        500,
        [CREATE_DRAFT],
    ),
    "delete": (_request(DELETE), 303, ["delete_collection_draft"]),
    "delete-unknown": (_request(DELETE, NOTHING), 403, []),
    "delete-malformed-id": (_request("/nope/delete"), 403, []),
    "delete-db-failure": (
        _request(DELETE, _returns(delete_collection_draft=None)),
        500,
        ["delete_collection_draft"],
    ),
}
PATHS = {
    "list": ("", 200, []),
    "new": (NEW, 302, INSERTED),
    "published": (PUBLISHED_PAGE, 200, []),
    "edit": (EDIT, 200, []),
    "version": (VERSION, 302, []),
    "delete": (DELETE, 303, ["delete_collection_draft"]),
}
for _name, (_path, _status, _writes) in PATHS.items():
    CASES[f"{_name}-anonymous"] = (_request(_path, {}, token=None), 403, [])
    CASES[f"{_name}-not-html"] = (_request(_path, headers=NOT_HTML), 406, [])
    CASES[f"{_name}-post"] = (_request(_path, method="POST"), _status, _writes)
for _name in ("new", "published", "version", "delete"):
    _path = PATHS[_name][0]
    CASES[f"{_name}-not-depositor"] = (_request(_path, _returns(is_depositor=False)), 403, [])


@pytest.mark.parametrize(("request_", "status", "writes"), CASES.values(), ids=CASES.keys())
def test_parity(monkeypatch, request_, status, writes):
    observed = assert_parity(monkeypatch, request_)
    assert observed.status == status
    assert [name for name, _, _ in observed.writes] == writes


def test_edit_page_offers_only_the_own_group(monkeypatch):
    body = assert_parity(monkeypatch, _request(EDIT)).body.decode()
    assert "Own group" in body
    assert "Delft" not in body


UNEXPECTED = ["An unexpected error has occurred (HTTP 500)."]
AUDITED = {
    "edit-unknown": (
        _request(EDIT, NOTHING),
        [f"account:owner-1 attempted to edit collection:{CONTAINER}."],
    ),
    "version-unknown": (
        _request(VERSION, NOTHING),
        [f"account:owner-1 attempted to create new version of collection:{CONTAINER}."],
    ),
    "delete-unknown": (
        _request(DELETE, NOTHING),
        [f"account:owner-1 attempted to delete collection:{CONTAINER}."],
    ),
    "new-db-failure": (_request(NEW, _returns(insert_collection=(None, None))), UNEXPECTED),
    "version-db-failure": (
        _request(VERSION, _returns(collections=_only_published, **{CREATE_DRAFT: None})),
        UNEXPECTED,
    ),
    "delete-db-failure": (_request(DELETE, _returns(delete_collection_draft=None)), UNEXPECTED),
}


@pytest.mark.parametrize("stack", [legacy, new], ids=["legacy", "new"])
@pytest.mark.parametrize(("request_", "expected"), AUDITED.values(), ids=AUDITED.keys())
def test_audit_log(caplog, stack, request_, expected):
    with caplog.at_level(logging.AUDIT):
        stack(request_)
    assert [r.getMessage() for r in caplog.records if r.levelno == logging.AUDIT] == expected


@pytest.mark.parametrize(
    ("identifier", "expected"),
    [
        ("7", {"collection_id": 7}),
        (CONTAINER, {"container_uuid": CONTAINER}),
    ],
)
def test_lookup_by_id_or_uuid(identifier, expected):
    asked = []

    def collections(**filters):
        asked.append(filters)
        return [DRAFT]

    db = RecordingDb({"collections": collections})
    assert collection_by_id_or_uuid(db, identifier, "owner-1", is_published=False) == DRAFT
    assert expected.items() <= asked[0].items()
    assert asked[0]["account_uuid"] == "owner-1"
    assert asked[0]["is_published"] is False


def test_lookup_ignores_a_malformed_id():
    db = RecordingDb({"collections": [DRAFT]})
    assert collection_by_id_or_uuid(db, "nope", "owner-1", is_published=False) is None


def test_new_version_skips_the_cache():
    asked = []

    def collections(**filters):
        asked.append(filters["use_cache"])
        return [DRAFT]

    db = RecordingDb({"collections": collections})
    assert new_collection_version(db, CONTAINER, CONTAINER, "owner-1")
    assert asked == [False]
    assert db.writes == []


def test_item_counts_default_to_zero():
    collections = [dict(DRAFT), dict(PUBLISHED)]
    add_item_counts(RecordingDb(_returns()), collections)
    counts = [(c["number_of_datasets"], c["number_of_physical_samples"]) for c in collections]
    assert counts == [(3, 4), (0, 5)]
