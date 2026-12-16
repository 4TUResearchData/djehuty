"""
AS-IS contract tests for the /my/* routes.

They pin the status codes the legacy handlers return, including wrong ones, so
the same suite can be run against the new HTTP stack once the group is
switched on. The e2e configuration has neither IGSN nor ORCID configured.

Run with:
    just test -m my
"""

import re

import pytest
from config import BASE_URL
from helpers.contract import assert_status
from playwright.sync_api import Page

pytestmark = pytest.mark.my

UNKNOWN = "00000000-0000-4000-8000-000000000000"
UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"

BEHIND_A_SESSION = [
    ("GET", "/my/dashboard"),
    ("GET", "/my/datasets"),
    ("GET", "/my/datasets/new"),
    ("GET", f"/my/datasets/{UNKNOWN}/edit"),
    ("GET", f"/my/datasets/{UNKNOWN}/delete"),
    ("POST", f"/my/datasets/{UNKNOWN}/restore"),
    ("GET", f"/my/datasets/{UNKNOWN}/delete-permanently"),
    ("GET", f"/my/datasets/{UNKNOWN}/private_links"),
    ("GET", f"/my/datasets/{UNKNOWN}/private_link/new"),
    ("GET", f"/my/datasets/{UNKNOWN}/private_link/none/delete"),
    ("GET", f"/my/datasets/{UNKNOWN}/new-version-draft"),
    ("GET", "/my/datasets/submitted-for-review"),
    ("GET", "/my/collections"),
    ("GET", "/my/collections/new"),
    ("GET", f"/my/collections/{UNKNOWN}/edit"),
    ("GET", f"/my/collections/{UNKNOWN}/delete"),
    ("GET", f"/my/collections/{UNKNOWN}/private_links"),
    ("GET", f"/my/collections/{UNKNOWN}/private_link/new"),
    ("GET", f"/my/collections/{UNKNOWN}/private_link/none/delete"),
    ("GET", f"/my/collections/{UNKNOWN}/new-version-draft"),
    ("GET", f"/my/collections/published/{UNKNOWN}"),
    ("GET", "/my/sessions/new"),
    ("GET", f"/my/sessions/{UNKNOWN}/edit"),
    ("GET", f"/my/sessions/{UNKNOWN}/delete"),
    ("GET", "/my/profile"),
    ("GET", "/my/physical-samples"),
    ("GET", "/my/physical-samples/new"),
    ("GET", f"/my/physical-samples/{UNKNOWN}/edit"),
    ("GET", f"/my/physical-samples/{UNKNOWN}/delete"),
    ("GET", "/my/physical-samples/submitted-for-review"),
]

ACTIVATE = ("GET", f"/my/sessions/{UNKNOWN}/activate")


def _fetch(page: Page, method: str, path: str, **options):
    return page.request.fetch(path, method=method, max_redirects=0, **options)


def _statuses(page: Page, routes: list, **options) -> dict:
    return {path: _fetch(page, method, path, **options).status for method, path in routes}


def _create(page: Page, item_type: str) -> str:
    """Create a draft through /my/<item_type>/new and return its container UUID."""
    response = _fetch(page, "GET", f"/my/{item_type}/new")
    assert_status(response, expected=302)
    match = re.search(f"/my/{item_type}/({UUID})/edit", response.headers["location"])
    assert match
    return match.group(1)


def _item_uuid(page: Page, item_type: str, container_uuid: str) -> str:
    """Return the version UUID that the private link routes take, read from the list page."""
    html = page.request.get(f"/my/{item_type}").text()
    pattern = f"/my/{item_type}/{container_uuid}/edit.*?/my/{item_type}/({UUID})/private_links"
    match = re.search(pattern, html, re.DOTALL)
    assert match
    return match.group(1)


def _first_link_id(page: Page, item_type: str, item_uuid: str) -> str:
    html = page.request.get(f"/my/{item_type}/{item_uuid}/private_links").text()
    match = re.search(f'/my/{item_type}/{item_uuid}/private_link/([^/"]+)/delete', html)
    assert match
    return match.group(1)


class TestAnonymous:
    @pytest.mark.parametrize(
        ("method", "path"), BEHIND_A_SESSION, ids=[path for _, path in BEHIND_A_SESSION]
    )
    def test_requires_a_session(self, page: Page, method: str, path: str):
        assert_status(
            _fetch(page, method, path),
            expected=401,
            current_bug=403,
            bug="/my routes answer 403 instead of 401 without a session",
        )

    def test_activation_form_is_public(self, page: Page):
        assert_status(_fetch(page, *ACTIVATE), expected=200)

    def test_orcid_is_a_404_when_not_configured(self, page: Page):
        assert_status(_fetch(page, "GET", "/my/profile/connect-with-orcid"), expected=404)


class TestLoggedIn:
    def test_json_only_clients_get_a_406(self, authenticated_page: Page):
        routes = [*BEHIND_A_SESSION, ACTIVATE]
        statuses = _statuses(authenticated_page, routes, headers={"Accept": "application/json"})
        assert statuses == {path: 406 for _, path in routes}

    def test_pages_without_an_item(self, authenticated_page: Page):
        paths = [
            "/my/dashboard",
            "/my/datasets",
            "/my/datasets/submitted-for-review",
            "/my/collections",
            f"/my/collections/published/{UNKNOWN}",
            "/my/profile",
            "/my/physical-samples/submitted-for-review",
            ACTIVATE[1],
        ]
        statuses = _statuses(authenticated_page, [("GET", path) for path in paths])
        assert statuses == dict.fromkeys(paths, 200)

    @pytest.mark.parametrize(
        ("method", "path"),
        [
            ("GET", f"/my/datasets/{UNKNOWN}/edit"),
            ("GET", f"/my/datasets/{UNKNOWN}/delete"),
            ("POST", f"/my/datasets/{UNKNOWN}/restore"),
            ("GET", f"/my/datasets/{UNKNOWN}/delete-permanently"),
            ("GET", f"/my/datasets/{UNKNOWN}/private_links"),
            ("GET", f"/my/datasets/{UNKNOWN}/private_link/new"),
            ("GET", f"/my/datasets/{UNKNOWN}/new-version-draft"),
            ("GET", f"/my/collections/{UNKNOWN}/edit"),
            ("GET", f"/my/collections/{UNKNOWN}/delete"),
            ("GET", f"/my/collections/{UNKNOWN}/private_links"),
            ("GET", f"/my/collections/{UNKNOWN}/new-version-draft"),
            ("GET", f"/my/sessions/{UNKNOWN}/edit"),
            ("GET", f"/my/physical-samples/{UNKNOWN}/delete"),
        ],
    )
    def test_unknown_item(self, authenticated_page: Page, method: str, path: str):
        assert_status(
            _fetch(authenticated_page, method, path),
            expected=404,
            current_bug=403,
            bug="/my routes answer 403 instead of 404 for an item that does not exist",
        )

    @pytest.mark.parametrize(
        "path",
        [
            f"/my/collections/{UNKNOWN}/private_link/new",
            f"/my/datasets/{UNKNOWN}/private_link/none/delete",
            f"/my/collections/{UNKNOWN}/private_link/none/delete",
        ],
    )
    def test_unknown_item_unhandled(self, authenticated_page: Page, path: str):
        assert_status(
            _fetch(authenticated_page, "GET", path),
            expected=404,
            current_bug=500,
            bug="private link routes answer 500 for an item that does not exist",
        )

    @pytest.mark.parametrize(
        "path",
        [
            "/my/datasets/nope/private_links",
            "/my/datasets/nope/private_link/new",
            "/my/datasets/nope/private_link/none/delete",
            "/my/collections/nope/private_links",
            "/my/collections/nope/private_link/new",
            "/my/collections/nope/private_link/none/delete",
            "/my/sessions/nope/edit",
            "/my/sessions/nope/delete",
            "/my/sessions/nope/activate",
            "/my/physical-samples/nope/delete",
        ],
    )
    def test_malformed_uuid(self, authenticated_page: Page, path: str):
        assert_status(_fetch(authenticated_page, "GET", path), expected=404)

    @pytest.mark.parametrize(
        "path",
        [
            "/my/physical-samples",
            "/my/physical-samples/new",
            f"/my/physical-samples/{UNKNOWN}/edit",
        ],
    )
    def test_physical_samples_without_igsn(self, authenticated_page: Page, path: str):
        assert_status(_fetch(authenticated_page, "GET", path), expected=403)

    def test_orcid_is_a_404_when_not_configured(self, authenticated_page: Page):
        response = _fetch(authenticated_page, "GET", "/my/profile/connect-with-orcid")
        assert_status(response, expected=404)


class TestLifecycles:
    def test_dataset(self, authenticated_page: Page):
        page = authenticated_page
        container = _create(page, "datasets")
        base = f"/my/datasets/{container}"
        assert_status(_fetch(page, "GET", f"{base}/edit"), expected=200)

        dataset = _item_uuid(page, "datasets", container)
        links = f"/my/datasets/{dataset}/private_links"
        new_link = f"/my/datasets/{dataset}/private_link/new"
        assert_status(_fetch(page, "GET", links), expected=200)
        assert_status(_fetch(page, "GET", new_link), expected=200)
        assert_status(_fetch(page, "PUT", new_link), expected=405)
        assert_status(_fetch(page, "POST", new_link, form={"expires_date": "never"}), expected=400)

        response = _fetch(page, "POST", new_link, form={"expires_date": "7 days"})
        assert_status(response, expected=302)
        assert response.headers["location"].endswith(links)

        link_id = _first_link_id(page, "datasets", dataset)
        response = _fetch(
            page,
            "GET",
            f"/my/datasets/{dataset}/private_link/{link_id}/delete",
            headers={"Referer": f"{BASE_URL}{links}"},
        )
        assert_status(response, expected=302)

        response = _fetch(page, "GET", f"{base}/delete")
        assert_status(response, expected=303)
        assert response.headers["location"].endswith("/my/datasets")

        assert_status(_fetch(page, "GET", f"{base}/restore"), expected=405)
        assert_status(_fetch(page, "POST", f"{base}/restore"), expected=303)
        assert_status(_fetch(page, "GET", f"{base}/edit"), expected=200)

        assert_status(_fetch(page, "GET", f"{base}/delete"), expected=303)
        assert_status(_fetch(page, "GET", f"{base}/delete-permanently"), expected=200)
        assert_status(_fetch(page, "POST", f"{base}/delete-permanently"), expected=200)
        response = _fetch(page, "POST", f"{base}/delete-permanently", form={"confirm": "yes"})
        assert_status(response, expected=303)
        assert _fetch(page, "GET", f"{base}/delete-permanently").status == 403

    def test_collection(self, authenticated_page: Page):
        page = authenticated_page
        container = _create(page, "collections")
        base = f"/my/collections/{container}"
        assert_status(_fetch(page, "GET", f"{base}/edit"), expected=200)

        collection = _item_uuid(page, "collections", container)
        links = f"/my/collections/{collection}/private_links"
        assert_status(_fetch(page, "GET", links), expected=200)

        response = _fetch(page, "GET", f"/my/collections/{collection}/private_link/new")
        assert_status(response, expected=302)
        assert response.headers["location"].endswith(links)

        link_id = _first_link_id(page, "collections", collection)
        response = _fetch(
            page,
            "GET",
            f"/my/collections/{collection}/private_link/{link_id}/delete",
            headers={"Referer": f"{BASE_URL}{links}"},
        )
        assert_status(response, expected=302)

        response = _fetch(page, "GET", f"{base}/delete")
        assert_status(response, expected=303)
        assert response.headers["location"].endswith("/my/collections")
        assert _fetch(page, "GET", f"{base}/edit").status == 403

    def test_session(self, authenticated_page: Page):
        page = authenticated_page
        response = _fetch(page, "GET", "/my/sessions/new")
        assert_status(response, expected=302)
        match = re.search(f"/my/sessions/({UUID})/edit", response.headers["location"])
        assert match
        base = f"/my/sessions/{match.group(1)}"

        assert_status(_fetch(page, "GET", f"{base}/edit"), expected=200)
        assert_status(_fetch(page, "POST", f"{base}/edit"), expected=405)
        assert_status(_fetch(page, "PUT", f"{base}/edit", data={"name": "x" * 300}), expected=400)
        assert_status(_fetch(page, "PUT", f"{base}/edit", data={"name": "contract"}), expected=205)

        response = _fetch(
            page, "GET", f"{base}/delete", headers={"Referer": f"{BASE_URL}/my/dashboard"}
        )
        assert_status(response, expected=302)
        assert response.headers["location"].endswith("/my/dashboard")
        assert _fetch(page, "GET", f"{base}/edit").status == 403
