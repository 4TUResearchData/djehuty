"""Check the parity harness against legacy alone, before any /my route is ported.

Running legacy twice has to give identical observations, otherwise a later
legacy-versus-new comparison proves nothing. The status and writes are asserted
as well, so a wrong fake db cannot pass by failing the same way twice.
"""

import re
from dataclasses import replace

import pytest

from djehuty.application import create_app
from djehuty.web.wsgi import WebServer
from tests.unit.my.parity import Request, assert_same, legacy

CONTAINER = "11111111-1111-4111-8111-111111111111"
DATASET = "22222222-2222-4222-8222-222222222222"
SESSION = "33333333-3333-4333-8333-333333333333"
AUTHOR = "44444444-4444-4444-8444-444444444444"

LOGGED_IN = {"account_by_session_token": {"uuid": "owner-1", "may_impersonate": False}}
DEPOSITOR = {**LOGGED_IN, "is_depositor": True}

NEW_DATASET = Request(
    "/my/datasets/new",
    {
        **DEPOSITOR,
        "account_by_uuid": {"author_uuid": AUTHOR},
        "insert_dataset": (CONTAINER, DATASET),
        "update_item_list": True,
    },
)

CASES = {
    "dashboard-anonymous": (Request("/my/dashboard", {}, token=None), 403, []),
    "dashboard-logged-in": (
        Request(
            "/my/dashboard",
            {
                **LOGGED_IN,
                "account_by_uuid": {"uuid": "owner-1", "quota": 1000},
                "account_storage_used": 10,
                "quota_requests": [],
                "sessions": [],
            },
        ),
        200,
        [],
    ),
    "dashboard-not-html": (
        Request("/my/dashboard", LOGGED_IN, headers={"Accept": "application/json"}),
        406,
        [],
    ),
    "new-dataset": (NEW_DATASET, 302, ["insert_dataset", "update_item_list"]),
    "new-dataset-not-depositor": (
        Request("/my/datasets/new", {**LOGGED_IN, "is_depositor": False}),
        403,
        [],
    ),
    "delete-dataset-db-failure": (
        Request(
            f"/my/datasets/{CONTAINER}/delete",
            {
                **DEPOSITOR,
                "datasets": [
                    {"uuid": DATASET, "container_uuid": CONTAINER, "account_uuid": "owner-1"}
                ],
                "soft_delete_dataset_draft": False,
            },
        ),
        404,
        ["soft_delete_dataset_draft"],
    ),
    "restore-wrong-method": (Request(f"/my/datasets/{CONTAINER}/restore", DEPOSITOR), 405, []),
    "session-rename": (
        Request(
            f"/my/sessions/{SESSION}/edit",
            {**LOGGED_IN, "update_session": True},
            method="PUT",
            json={"name": "laptop"},
        ),
        205,
        ["update_session"],
    ),
    "session-rename-too-long": (
        Request(
            f"/my/sessions/{SESSION}/edit",
            LOGGED_IN,
            method="PUT",
            json={"name": "x" * 300},
        ),
        400,
        [],
    ),
    "session-malformed-uuid": (Request("/my/sessions/nope/edit", LOGGED_IN), 404, []),
    "private-link-create": (
        Request(
            f"/my/datasets/{DATASET}/private_link/new",
            {**LOGGED_IN, "datasets": [{"uuid": DATASET}]},
            method="POST",
            form={"whom": "reviewers", "purpose": "review", "expires_date": "7 days"},
        ),
        302,
        ["insert_private_link"],
    ),
    "private-link-unknown-collection": (
        Request(f"/my/collections/{CONTAINER}/private_link/new", {**LOGGED_IN, "collections": []}),
        500,
        [],
    ),
}


@pytest.mark.parametrize(("request_", "status", "writes"), CASES.values(), ids=CASES.keys())
def test_legacy_is_deterministic(monkeypatch, request_, status, writes):
    observed = assert_same(monkeypatch, request_, legacy, legacy)
    assert observed.status == status
    assert [name for name, _, _ in observed.writes] == writes


def test_a_missing_db_write_is_detected(monkeypatch):
    def without_author(request):
        return legacy(replace(request, returns={**request.returns, "account_by_uuid": {}}))

    with pytest.raises(AssertionError):
        assert_same(monkeypatch, NEW_DATASET, legacy, without_author)


def test_every_legacy_route_is_ported():
    legacy_paths = {
        re.sub(r"<[^>]+>", "*", rule.rule)
        for rule in WebServer().url_map.iter_rules()
        if rule.rule.startswith("/my/")
    }
    new_paths = {
        re.sub(r"{[^}]+}", "*", path)
        for path in create_app(None).openapi()["paths"]
        if path.startswith("/my/")
    }
    assert new_paths == legacy_paths
