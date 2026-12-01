"""
AS-IS contract tests for the /admin/ routes.

These tests pin what the legacy handlers in wsgi.py answer today: status
codes, error bodies, the order of the checks, redirects and cookies. They are
written before the /admin/ routes move to the new HTTP stack, so they describe
legacy, and the port must keep them green. See
docs/http-migration-admin-side-effects.md.

Not covered here:
    - Anything that calls DataCite, which only happens in production: the
      success path of repair-doi-registrations, and the DataCite part of
      license/update (see tests/unit/test_views_admin_side_effects.py).
"""

import json
import re
import uuid
from pathlib import Path

import pytest
from config import ADMIN_EMAIL, BASE_URL
from helpers.accounts import get_account_uuid, get_non_admin_account
from helpers.dataset import create_draft_dataset, get_container_uuid_from_url
from helpers.publish import fill_required_fields_and_publish
from helpers.quota import create_quota_request
from pages.dataset_editor_page import DatasetEditorPage
from playwright.sync_api import Page

UPDATE = "/admin/update-published-dataset"

# Every /admin/ route that shows a page, with the heading of its template.
PAGES = {
    "/admin/dashboard": "<h1>Administration dashboard</h1>",
    "/admin/users": "<h1>Manage users",
    "/admin/users/merge": "<h1>Merge accounts</h1>",
    "/admin/exploratory": "<h1>Data model explorer",
    "/admin/quota-requests": "<h1>Quota requests</h1>",
    "/admin/reports": "<h1>The List of Reports</h1>",
    "/admin/reports/restricted_datasets": "<h1>REPORT: Restricted Datasets</h1>",
    "/admin/reports/embargoed_datasets": "<h1>REPORT: Embargoed Datasets</h1>",
    UPDATE: "<h1>Update Published Dataset</h1>",
    f"{UPDATE}/embargos": "<h1>Embargo management</h1>",
    f"{UPDATE}/license": "<h1>Change dataset license</h1>",
    f"{UPDATE}/retract": "<h1>Retract dataset</h1>",
    f"{UPDATE}/remove-files": "<h1>Remove files from a version</h1>",
}

MAINTENANCE = [
    "/admin/maintenance/clear-cache",
    "/admin/maintenance/clear-sessions",
    "/admin/maintenance/remove-website-sessions",
    "/admin/maintenance/recalculate-statistics",
    "/admin/maintenance/repair-doi-registrations",
]

JSON_HEADERS = {"Accept": "application/json"}

# Seed data (docker/sparql-init/002-seed-test-data.sql).
SEARCH_SEED_CONTAINER = "a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d"
SEARCH_SEED_DATASET = "b2c3d4e5-f6a7-4b8c-9d0e-1f2a3b4c5d6e"

# Two licences from the configured catalogue. The seed dataset starts with the
# first; test_admin_license.py changes it to the second.
CC_BY_NC = "https://creativecommons.org/licenses/by-nc/4.0/"
CC_BY = "https://creativecommons.org/licenses/by/4.0/"
FILES_SEED_CONTAINER = "c0ffee00-0000-4000-8000-000000000001"
FILES_SEED_DATASET = "c0ffee00-0000-4000-8000-000000000002"
FILES_SEED_DOI = f"10.4121/remove-files-seed-{FILES_SEED_CONTAINER}"

SEARCH_FIELDS = {
    "uuid",
    "container_uuid",
    "account_uuid",
    "title",
    "doi",
    "version",
    "published_date",
    "version_count",
    "is_embargoed",
    "embargo_until_date",
    "embargo_type",
    "embargo_title",
    "embargo_reason",
    "license_url",
    "license_name",
}


def _random_uuid() -> str:
    return str(uuid.uuid4())


def _admin_token(page: Page) -> str:
    """The admin's session token, read from the browser's cookie."""
    cookies = {cookie["name"]: cookie["value"] for cookie in page.context.cookies()}
    return cookies["djehuty_session"]


def _set_cookies(response) -> list[str]:
    """All Set-Cookie headers of a response, in order."""
    return [h["value"] for h in response.headers_array if h["name"].lower() == "set-cookie"]


def _pending_quota_requests(page: Page) -> list[str]:
    """UUIDs of the unresolved quota requests, read from the admin page."""
    html = page.request.get("/admin/quota-requests").text()
    return re.findall(r"/admin/approve-quota-request/([0-9a-f-]{36})", html)


def _app_server(response) -> list[str]:
    """The Server headers the application added. (Werkzeug's development
    server adds its own, "Werkzeug/<version> ...", which is left out.)"""
    return [
        h["value"]
        for h in response.headers_array
        if h["name"].lower() == "server" and not h["value"].startswith("Werkzeug/")
    ]


def _assert_405(response, allowed: str):
    """Legacy 405: plain text that prints the Python list of methods."""
    assert response.status == 405
    assert response.headers["content-type"].startswith("text/plain")
    assert response.text() == f"Acceptable methods: ['{allowed}']"


def _assert_406(response, acceptable: str):
    assert response.status == 406
    assert response.headers["content-type"].startswith("text/plain")
    assert response.text() == f"Acceptable formats: {acceptable}"


def _assert_415(response):
    """Werkzeug's own error page for a body without a JSON Content-Type."""
    assert response.status == 415
    assert response.headers["content-type"].startswith("text/html")
    assert "Did not attempt to load JSON data" in response.text()


def _assert_400(response, message: str, code):
    assert response.status == 400
    assert response.json() == {"message": message, "code": code}


@pytest.fixture()
def restricted_dataset(authenticated_page: Page, tmp_path: Path) -> str:
    """Publish a restricted dataset, so the restricted report has a row."""
    test_file = tmp_path / "admin-contract.txt"
    test_file.write_bytes(b"Admin contract test file.\n")

    container_uuid = get_container_uuid_from_url(create_draft_dataset(authenticated_page))
    editor = DatasetEditorPage(authenticated_page)
    editor.wait_for_ready()
    editor.upload_file(str(test_file))
    editor.save()
    fill_required_fields_and_publish(
        authenticated_page,
        container_uuid,
        title="Restricted Dataset for Admin Contract",
        is_restricted=True,
    )

    authenticated_page.goto("/login")
    authenticated_page.wait_for_url("**/my/dashboard**")
    return container_uuid


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------


@pytest.mark.admin
class TestAdminPages:
    @pytest.mark.parametrize("path, heading", PAGES.items())
    def test_page_answers_every_method(self, admin_page: Page, path, heading):
        """Legacy routes have no method list: every method shows the same
        page as GET (the right template, no redirect)."""
        for method in ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]:
            response = admin_page.request.fetch(path, method=method, max_redirects=0)
            assert response.status == 200, f"{method} {path}"
            assert response.headers["content-type"].startswith("text/html")
            assert heading in response.text(), f"{method} {path}"
        # HEAD has no body, so only the status can be checked.
        assert admin_page.request.fetch(path, method="HEAD", max_redirects=0).status == 200

    @pytest.mark.parametrize("path", PAGES)
    def test_page_refuses_visitors(self, page: Page, path):
        """Without a session: 403 with the legacy JSON body (the client does
        not ask for HTML)."""
        response = page.request.get(path)
        assert response.status == 403
        assert response.json() == {"message": "Not allowed."}

    @pytest.mark.parametrize("path", PAGES)
    def test_page_checks_html_before_privilege(self, page: Page, path):
        """A client that does not accept HTML gets 406, even without a
        session: the HTML check comes before the privilege check."""
        _assert_406(page.request.get(path, headers=JSON_HEADERS), "text/html")

    def test_403_is_a_page_for_browsers(self, page: Page):
        response = page.request.get("/admin/dashboard", headers={"Accept": "text/html"})
        assert response.status == 403
        assert response.headers["content-type"].startswith("text/html")
        assert "This action is not allowed." in response.text()

    def test_server_header(self, admin_page: Page, playwright):
        """Legacy's own responses carry the site name in a Server header.
        Werkzeug's error pages and redirects do not."""
        site = _app_server(admin_page.request.get("/admin/dashboard"))
        assert len(site) == 1

        visitor = playwright.request.new_context(base_url=BASE_URL)
        try:
            own = {
                "403": visitor.get("/admin/dashboard"),
                "406": visitor.get("/admin/dashboard", headers=JSON_HEADERS),
                "405": visitor.get("/admin/users/merge/preview"),
                "400": admin_page.request.get("/admin/approve-quota-request/not-a-uuid"),
                "204": admin_page.request.get("/admin/maintenance/clear-cache"),
                "500": admin_page.request.fetch("/admin/sparql", method="PUT"),
            }
            for status, response in own.items():
                assert str(response.status) == status
                assert _app_server(response) == site, status

            werkzeug = {
                "415": admin_page.request.post(
                    f"{UPDATE}/search", data=b"{}", headers={"Content-Type": "text/plain"}
                ),
                "302": admin_page.request.get(
                    f"/admin/approve-quota-request/{_random_uuid()}", max_redirects=0
                ),
            }
            for status, response in werkzeug.items():
                assert str(response.status) == status
                assert _app_server(response) == [], status
        finally:
            visitor.dispose()

    def test_session_header_is_ignored(self, admin_page: Page, playwright):
        """Legacy /admin/ routes only read the session cookie. The admin's
        token in the Authorization header, without the cookie, is refused."""
        context = playwright.request.new_context(
            base_url=BASE_URL,
            extra_http_headers={"Authorization": f"token {_admin_token(admin_page)}"},
        )
        try:
            # Control: the token and the header work on an API route that
            # reads the header, so a 403 below really comes from ignoring it.
            assert context.get("/v3/admin/accounts/clear-cache").ok

            assert context.get("/admin/dashboard").status == 403
            assert context.get("/admin/maintenance/clear-cache").status == 403
        finally:
            context.dispose()

    def test_report_exports(self, admin_page: Page, restricted_dataset):
        """With at least one row, the report exports as JSON or CSV, and an
        unknown format is a 400 with the number 400 as code."""
        url = "/admin/reports/restricted_datasets?export=1&format="

        response = admin_page.request.get(f"{url}json")
        assert response.status == 200
        assert response.headers["content-type"].startswith("application/json")
        assert restricted_dataset in [row["container_uuid"] for row in response.json()]

        response = admin_page.request.get(f"{url}csv")
        assert response.status == 200
        assert response.headers["content-type"].startswith("text/csv")
        assert re.fullmatch(
            r"attachment; filename=\d{14}-restricted_datasets\.csv",
            response.headers["content-disposition"],
        )
        header = response.text().splitlines()[0].split(",")
        assert header == sorted(header)
        assert restricted_dataset in response.text()

        _assert_400(admin_page.request.get(f"{url}xml"), "Unknown report format.", 400)


# ---------------------------------------------------------------------------
# Unknown paths
# ---------------------------------------------------------------------------

# Paths under /admin/ that no route has: a made-up one, known paths with a
# trailing slash, a known path without its last part, and paths with doubled
# slashes that have no route once the slashes are merged.
UNKNOWN_PATHS = [
    "/admin/",
    "/admin/no-such-page",
    "/admin/dashboard/",
    f"{UPDATE}/search/",
    "/admin/impersonate/",
    "/admin//no-such-page",
    "/admin/dashboard//",
]

# Paths with doubled slashes that have a route once the slashes are merged,
# and where legacy's URL map redirects them.
DOUBLED_SLASHES = {
    "/admin//dashboard?a=1": "/admin/dashboard?a=1",
    # The client sends these characters raw; the Location quotes them.
    "/admin//dashboard?a={x}|^": "/admin/dashboard?a=%7Bx%7D%7C%5E",
    "/admin///users///merge": "/admin/users/merge",
    f"{UPDATE}//search": f"{UPDATE}/search",
}


@pytest.mark.admin
class TestAdminUnknownPaths:
    @pytest.mark.parametrize("path", UNKNOWN_PATHS)
    def test_gives_the_404_page(self, admin_page: Page, path):
        """Every method gets the 404 page, and a trailing slash is not
        redirected."""
        for method in ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]:
            response = admin_page.request.fetch(
                path, method=method, headers={"Accept": "text/html"}, max_redirects=0
            )
            assert response.status == 404, f"{method} {path}"
            assert "Oops! This page cannot be found." in response.text(), f"{method} {path}"

    @pytest.mark.parametrize("path", UNKNOWN_PATHS)
    def test_gives_json_to_other_clients(self, page: Page, path):
        """A client that does not ask for HTML, here without a session, gets
        legacy's JSON, spacing included."""
        response = page.request.get(path, max_redirects=0)
        assert response.status == 404
        assert response.text() == '{"message": "This resource does not exist."}'

    @pytest.mark.parametrize("path, merged", DOUBLED_SLASHES.items())
    def test_redirects_doubled_slashes(self, page: Page, path, merged):
        """Every method, here without a session, is redirected to the merged
        path, as an absolute URL with the host the client asked for."""
        for method in ["GET", "POST", "PUT", "DELETE"]:
            response = page.request.fetch(path, method=method, max_redirects=0)
            assert response.status == 308, f"{method} {path}"
            assert response.headers["location"] == f"{BASE_URL}{merged}", f"{method} {path}"


# ---------------------------------------------------------------------------
# CORS
# ---------------------------------------------------------------------------

# What a browser adds to a request from a page on another site, and to the
# OPTIONS "preflight" it sends first for a request it may not send unasked.
ORIGIN = {"Origin": "https://elsewhere.example"}
PREFLIGHTS = [
    {"Access-Control-Request-Method": "POST"},
    {
        "Access-Control-Request-Method": "PATCH",
        "Access-Control-Request-Headers": "X-Requested-With",
    },
]


def _cors_headers(response) -> list:
    return [name for name in response.headers if name.startswith("access-control-")]


@pytest.mark.admin
class TestAdminCors:
    """Legacy sends no CORS headers on /admin/, and runs the route for a CORS
    preflight like for any other OPTIONS request."""

    @pytest.mark.parametrize("path, heading", PAGES.items())
    def test_sends_no_cors_headers(self, admin_page: Page, path, heading):
        for method in ["GET", "POST"]:
            response = admin_page.request.fetch(
                path, method=method, headers=ORIGIN, max_redirects=0
            )
            assert response.status == 200, f"{method} {path}"
            assert heading in response.text(), f"{method} {path}"
            assert _cors_headers(response) == [], f"{method} {path}"

    @pytest.mark.parametrize("preflight", PREFLIGHTS)
    def test_a_preflight_gets_the_page(self, admin_page: Page, preflight):
        response = admin_page.request.fetch(
            "/admin/dashboard", method="OPTIONS", headers={**ORIGIN, **preflight}, max_redirects=0
        )
        assert response.status == 200
        assert PAGES["/admin/dashboard"] in response.text()
        assert _cors_headers(response) == []

    def test_a_preflight_without_a_session_gets_the_403(self, page: Page):
        """A browser sends no cookies with a preflight."""
        response = page.request.fetch(
            "/admin/maintenance/clear-cache",
            method="OPTIONS",
            headers={**ORIGIN, "Access-Control-Request-Method": "POST"},
            max_redirects=0,
        )
        assert response.status == 403
        assert _cors_headers(response) == []


# ---------------------------------------------------------------------------
# SPARQL
# ---------------------------------------------------------------------------


@pytest.mark.admin
class TestAdminSparql:
    def test_refuses_visitors(self, page: Page):
        assert page.request.get("/admin/sparql").status == 403

    @pytest.mark.parametrize("method", ["POST", "PUT"])
    def test_privilege_before_method(self, page: Page, method):
        """A visitor gets 403 for every method: no query runs, and PUT does
        not give the 500 an administrator gets."""
        assert page.request.fetch("/admin/sparql", method=method).status == 403

    def test_page_has_no_html_check(self, admin_page: Page):
        """A JSON-only client still gets the page, not a 406."""
        response = admin_page.request.get("/admin/sparql", headers=JSON_HEADERS)
        assert response.status == 200
        assert response.headers["content-type"].startswith("text/html")
        assert "<h1>SPARQL Query</h1>" in response.text()

    def test_post_runs_the_query(self, admin_page: Page):
        """The call shape of query-editor.js. The query has a known answer,
        so this proves it really ran."""
        response = admin_page.request.post(
            "/admin/sparql",
            data='SELECT ?x WHERE { VALUES ?x { "contract-test" } }',
            headers={"Accept": "application/json", "Content-Type": "application/sparql-update"},
        )
        assert response.status == 200
        assert response.json() == [{"x": "contract-test"}]
        assert response.text() == '[\n {\n  "x": "contract-test"\n }\n]'

    @pytest.mark.parametrize("method", ["HEAD", "PUT", "DELETE"])
    def test_other_methods_give_500(self, admin_page: Page, method):
        response = admin_page.request.fetch("/admin/sparql", method=method)
        assert response.status == 500
        assert response.text() == ""


# ---------------------------------------------------------------------------
# Quota requests
# ---------------------------------------------------------------------------


@pytest.mark.admin
class TestAdminQuotaRequests:
    @pytest.mark.parametrize("action", ["approve", "deny"])
    def test_privilege_before_uuid(self, page: Page, action):
        """Without a session, even an invalid UUID gives 403."""
        response = page.request.get(f"/admin/{action}-quota-request/not-a-uuid")
        assert response.status == 403

    @pytest.mark.parametrize("action", ["approve", "deny"])
    def test_invalid_uuid(self, admin_page: Page, action):
        """The typo in the error code is part of the contract."""
        response = admin_page.request.get(f"/admin/{action}-quota-request/not-a-uuid")
        _assert_400(response, "Invalid quota request UUID.", "InvalidQuotaRequestUUIError")

    @pytest.mark.parametrize("action", ["approve", "deny"])
    def test_resolves_and_redirects(self, admin_page: Page, action):
        """The request leaves the list of unresolved requests, and the admin
        is sent back to that list."""
        create_quota_request(admin_page)
        pending = _pending_quota_requests(admin_page)
        assert pending, "the new quota request should be listed"
        quota_request_uuid = pending[0]

        response = admin_page.request.get(
            f"/admin/{action}-quota-request/{quota_request_uuid}", max_redirects=0
        )
        assert response.status == 302
        assert response.headers["location"] == "/admin/quota-requests"
        assert quota_request_uuid not in _pending_quota_requests(admin_page)

    @pytest.mark.parametrize("action", ["approve", "deny"])
    def test_unknown_request_also_redirects(self, admin_page: Page, action):
        """Legacy does not check that the request exists: the update changes
        nothing, and the admin is still sent back to the list."""
        response = admin_page.request.get(
            f"/admin/{action}-quota-request/{_random_uuid()}", max_redirects=0
        )
        assert response.status == 302
        assert response.headers["location"] == "/admin/quota-requests"


# ---------------------------------------------------------------------------
# Merging accounts (admin-merge-accounts.js)
# ---------------------------------------------------------------------------


@pytest.mark.admin
class TestAdminMergeAccounts:
    @pytest.mark.parametrize("action", ["preview", "execute"])
    def test_method_before_privilege(self, page: Page, action):
        _assert_405(page.request.get(f"/admin/users/merge/{action}"), "POST")

    @pytest.mark.parametrize("action", ["preview", "execute"])
    def test_refuses_visitors(self, page: Page, action):
        response = page.request.post(f"/admin/users/merge/{action}", data={})
        assert response.status == 403

    @pytest.mark.parametrize("action", ["preview", "execute"])
    def test_privilege_before_body(self, page: Page, action):
        """A visitor gets 403 even when the body is not valid JSON."""
        response = page.request.post(
            f"/admin/users/merge/{action}",
            data=b"{not json",
            headers={"Content-Type": "application/json"},
        )
        assert response.status == 403

    def test_malformed_json(self, admin_page: Page):
        """Sent as bytes: Playwright would turn a str into a valid JSON string."""
        response = admin_page.request.post(
            "/admin/users/merge/preview",
            data=b"{not json",
            headers={"Content-Type": "application/json"},
        )
        _assert_400(response, "Invalid JSON body.", 400)

    def test_body_without_json_content_type(self, admin_page: Page):
        """Werkzeug answers 415 itself; the handler's own 400 for bad JSON
        does not catch it."""
        response = admin_page.request.post(
            "/admin/users/merge/preview",
            data=b'{"from_email": "a@b.c"}',
            headers={"Content-Type": "text/plain"},
        )
        _assert_415(response)

    def test_preview_errors(self, admin_page: Page):
        url = "/admin/users/merge/preview"
        _assert_400(
            admin_page.request.post(url, data={}),
            "Source account: E-mail address is required.",
            400,
        )
        _assert_400(
            admin_page.request.post(url, data={"from_email": "nobody@example.com"}),
            "Source account: No account found for 'nobody@example.com'.",
            400,
        )
        _assert_400(
            admin_page.request.post(url, data={"from_email": ADMIN_EMAIL, "to_email": ADMIN_EMAIL}),
            "Source and target accounts are the same.",
            400,
        )

    def test_preview(self, admin_page: Page):
        """The preview changes nothing; it shows both accounts and what
        would move."""
        other = get_non_admin_account()
        response = admin_page.request.post(
            "/admin/users/merge/preview",
            data={"from_email": other["email"], "to_email": ADMIN_EMAIL},
        )
        assert response.status == 200
        body = response.json()
        assert set(body) == {"from_account", "to_account", "containers"}
        assert set(body["from_account"]) == {"uuid", "email", "first_name", "last_name"}
        assert body["from_account"]["uuid"] == other["uuid"]
        assert body["to_account"]["uuid"] == get_account_uuid(ADMIN_EMAIL)
        assert isinstance(body["containers"], list)

    def test_execute_errors(self, admin_page: Page):
        url = "/admin/users/merge/execute"
        _assert_400(
            admin_page.request.post(url, data={"from_account_uuid": "x"}),
            "Invalid source account UUID.",
            400,
        )
        _assert_400(
            admin_page.request.post(
                url,
                data={"from_account_uuid": _random_uuid(), "to_account_uuid": _random_uuid()},
            ),
            "Source account does not exist.",
            400,
        )


# ---------------------------------------------------------------------------
# Update published dataset (admin-embargo.js, admin-remove-files.js, ...)
# ---------------------------------------------------------------------------


@pytest.mark.admin
class TestAdminUpdatePublishedDataset:
    def test_search_checks_method_and_accept_first(self, page: Page):
        """Without a session: first the method (405), then Accept (406)."""
        _assert_405(page.request.get(f"{UPDATE}/search"), "POST")
        response = page.request.post(f"{UPDATE}/search", data={}, headers={"Accept": "text/html"})
        _assert_406(response, "application/json")
        assert page.request.post(f"{UPDATE}/search", data={}).status == 403

    def test_search(self, admin_page: Page):
        """The seed dataset is found, with every field the admin pages use;
        a title that matches nothing gives an empty list."""
        response = admin_page.request.post(
            f"{UPDATE}/search", data={"search_for": "Search Test Seed Dataset"}
        )
        assert response.status == 200
        assert response.text() == json.dumps(response.json())
        rows = [r for r in response.json() if r["container_uuid"] == SEARCH_SEED_CONTAINER]
        assert len(rows) == 1
        assert set(rows[0]) == SEARCH_FIELDS
        assert rows[0]["uuid"] == SEARCH_SEED_DATASET
        assert rows[0]["title"] == "Search Test Seed Dataset"
        assert rows[0]["version_count"] == 1

        response = admin_page.request.post(
            f"{UPDATE}/search", data={"search_for": f"no-match-{_random_uuid()}"}
        )
        assert response.status == 200
        assert response.json() == []

    def test_search_malformed_json(self, admin_page: Page):
        """Werkzeug's BadRequest becomes a 400 with Werkzeug's message and the
        number 400 as code. Sent as bytes: Playwright would turn a str into a
        valid JSON string."""
        with pytest.raises(ValueError) as error:
            json.loads("{not json")
        message = f"Failed to decode JSON object: {error.value}"

        response = admin_page.request.post(
            f"{UPDATE}/search",
            data=b"{not json",
            headers={"Content-Type": "application/json"},
        )
        _assert_400(response, message, 400)

    def test_search_without_json_content_type(self, admin_page: Page):
        response = admin_page.request.post(
            f"{UPDATE}/search", data=b"{}", headers={"Content-Type": "text/plain"}
        )
        _assert_415(response)

    def test_search_checks_the_field(self, admin_page: Page):
        """search_for must be text of at most 1024 characters, without HTML
        that is not allowed."""
        url = f"{UPDATE}/search"
        _assert_400(
            admin_page.request.post(url, data={"search_for": 5}),
            "Expected a string for 'search_for'.",
            "WrongValueType",
        )
        _assert_400(
            admin_page.request.post(url, data={"search_for": "x" * 1025}),
            "The value for 'search_for' is longer than 1024.",
            "ValueTooLong",
        )
        _assert_400(
            admin_page.request.post(url, data={"search_for": "<b>x</b>"}),
            "The value for 'search_for' contains a disallowed pattern.",
            "DisallowedPattern",
        )

    def test_embargo_update_checks_privilege_before_method(self, page: Page):
        assert page.request.get(f"{UPDATE}/embargos/update").status == 403

    def test_embargo_update(self, admin_page: Page):
        url = f"{UPDATE}/embargos/update"
        _assert_405(admin_page.request.get(url), "PUT")
        _assert_400(
            admin_page.request.put(url, data={}),
            "Missing dataset_uuid or embargo_until_date.",
            "MissingRequiredField",
        )
        _assert_400(
            admin_page.request.put(
                url, data={"dataset_uuid": "not-a-uuid", "embargo_until_date": "2030-01-01"}
            ),
            "Invalid dataset_uuid.",
            "InvalidUuid",
        )
        _assert_400(
            admin_page.request.put(
                url, data={"dataset_uuid": _random_uuid(), "embargo_until_date": "2030-01-01T00"}
            ),
            "The value for 'embargo_until_date' is longer than 10.",
            "ValueTooLong",
        )

    def test_embargo_update_does_not_check_the_dataset(self, admin_page: Page):
        """Legacy never checks that the dataset exists, and does not look at
        the result of the update: an unknown dataset also gives 204."""
        response = admin_page.request.put(
            f"{UPDATE}/embargos/update",
            data={"dataset_uuid": _random_uuid(), "embargo_until_date": "2030-01-01"},
        )
        assert response.status == 204

    @pytest.mark.parametrize("action", ["versions", "files"])
    def test_remove_files_lookups_check_method_first(self, page: Page, action):
        _assert_405(page.request.get(f"{UPDATE}/remove-files/{action}"), "POST")

    def test_remove_files_lookups(self, admin_page: Page):
        """The seed dataset's version and files, with every field the page
        uses; unknown UUIDs give empty lists."""
        _assert_400(
            admin_page.request.post(f"{UPDATE}/remove-files/versions", data={}),
            "Missing container_uuid.",
            "MissingRequiredField",
        )

        response = admin_page.request.post(
            f"{UPDATE}/remove-files/files",
            data={"container_uuid": FILES_SEED_CONTAINER, "dataset_uuid": FILES_SEED_DATASET},
        )
        files = response.json()
        assert response.text() == json.dumps(files)
        assert "keep-me.txt" in [file["name"] for file in files]

        response = admin_page.request.post(
            f"{UPDATE}/remove-files/versions", data={"container_uuid": FILES_SEED_CONTAINER}
        )
        versions = response.json()
        assert response.text() == json.dumps(versions)
        assert len(versions) == 1
        assert versions[0]["posted_date"].startswith("2026-03-01")
        assert versions == [
            {
                "dataset_uuid": FILES_SEED_DATASET,
                "version": 1,
                "posted_date": versions[0]["posted_date"],
                "doi": FILES_SEED_DOI,
                "title": "Remove Files Test Seed Dataset",
                "account_uuid": get_account_uuid(ADMIN_EMAIL),
                "file_count": len(files),
                "is_latest": True,
            }
        ]
        for file in files:
            assert set(file) == {
                "uuid",
                "name",
                "size",
                "is_link_only",
                "computed_md5",
                "also_in_versions",
            }

        unknown = {"container_uuid": _random_uuid(), "dataset_uuid": _random_uuid()}
        for action in ["versions", "files"]:
            response = admin_page.request.post(f"{UPDATE}/remove-files/{action}", data=unknown)
            assert response.status == 200, action
            assert response.json() == [], action

    def test_remove_files_execute_checks_privilege_before_method(self, page: Page):
        assert page.request.get(f"{UPDATE}/remove-files/execute").status == 403

    def test_remove_files_execute(self, admin_page: Page):
        url = f"{UPDATE}/remove-files/execute"
        _assert_405(admin_page.request.get(url), "PUT")

        # The list of files is read before the other fields are checked.
        _assert_400(
            admin_page.request.put(url, data={}),
            "Missing required value for 'file_uuids'.",
            "MissingRequiredField",
        )

        body = {
            "container_uuid": _random_uuid(),
            "dataset_uuid": _random_uuid(),
            "confirm_doi": "10.4121/example",
            "expected_doi": "10.4121/example",
            "file_uuids": [],
        }
        _assert_400(
            admin_page.request.put(url, data=body),
            "No files selected.",
            "MissingRequiredField",
        )

        body["file_uuids"] = [_random_uuid()]
        _assert_400(
            admin_page.request.put(url, data={**body, "confirm_doi": "10.4121/other"}),
            "Confirmation DOI does not match the dataset DOI.",
            "ConfirmationMismatch",
        )

        response = admin_page.request.put(url, data=body)
        assert response.status == 404
        assert response.json() == {"message": "This resource does not exist."}

    def test_remove_files_execute_checks_the_version(self, admin_page: Page):
        """On the seed dataset: a DOI that is confirmed but is not the
        version's DOI, a file that is not in the version, and the version
        sent with another container. Spaces around the DOIs are ignored."""
        url = f"{UPDATE}/remove-files/execute"
        body = {
            "container_uuid": FILES_SEED_CONTAINER,
            "dataset_uuid": FILES_SEED_DATASET,
            "confirm_doi": "10.4121/another-dataset",
            "expected_doi": "10.4121/another-dataset",
            "file_uuids": [_random_uuid()],
        }
        _assert_400(
            admin_page.request.put(url, data=body),
            "The dataset DOI has changed; reload and try again.",
            "ConfirmationMismatch",
        )
        body["confirm_doi"] = f" {FILES_SEED_DOI}"
        body["expected_doi"] = f"{FILES_SEED_DOI} "
        _assert_400(
            admin_page.request.put(url, data=body),
            "One or more selected files are not part of this version.",
            "UnknownFile",
        )
        body["container_uuid"] = _random_uuid()
        response = admin_page.request.put(url, data=body)
        assert response.status == 404
        assert response.json() == {"message": "This resource does not exist."}


# ---------------------------------------------------------------------------
# Licence update (admin-license.js). test_admin_license.py covers the page
# flow; these test the details of the endpoint.
# ---------------------------------------------------------------------------

LICENSE_UPDATE = f"{UPDATE}/license/update"


def _seed_license(page: Page) -> str:
    """The seed dataset's current licence, as the admin search shows it."""
    rows = page.request.post(
        f"{UPDATE}/search", data={"search_for": "Search Test Seed Dataset"}
    ).json()
    return next(r["license_url"] for r in rows if r["container_uuid"] == SEARCH_SEED_CONTAINER)


def _set_seed_license(page: Page, url: str):
    return page.request.put(
        LICENSE_UPDATE,
        data={
            "container_uuid": SEARCH_SEED_CONTAINER,
            "dataset_uuid": SEARCH_SEED_DATASET,
            "new_license_url": url,
        },
    )


@pytest.mark.admin
class TestAdminLicenseUpdate:
    def test_checks_privilege_before_method(self, page: Page):
        assert page.request.get(LICENSE_UPDATE).status == 403

    def test_checks_method_then_accept(self, admin_page: Page):
        _assert_405(admin_page.request.get(LICENSE_UPDATE), "PUT")
        response = admin_page.request.put(LICENSE_UPDATE, data={}, headers={"Accept": "text/html"})
        _assert_406(response, "application/json")

    def test_validation(self, admin_page: Page):
        _assert_400(
            admin_page.request.put(LICENSE_UPDATE, data={}),
            "Missing container_uuid, dataset_uuid or new_license_url.",
            "MissingRequiredField",
        )
        valid = {
            "container_uuid": _random_uuid(),
            "dataset_uuid": _random_uuid(),
            "new_license_url": CC_BY,
        }
        _assert_400(
            admin_page.request.put(LICENSE_UPDATE, data={**valid, "new_license_url": 5}),
            "Expected a string for 'new_license_url'.",
            "WrongValueType",
        )
        _assert_400(
            admin_page.request.put(
                LICENSE_UPDATE, data={**valid, "new_license_url": f"{CC_BY}?{'x' * 1024}"}
            ),
            "The value for 'new_license_url' is longer than 1024.",
            "ValueTooLong",
        )
        _assert_400(
            admin_page.request.put(LICENSE_UPDATE, data={**valid, "dataset_uuid": "x"}),
            "Invalid dataset_uuid.",
            "InvalidUuid",
        )
        _assert_400(
            admin_page.request.put(LICENSE_UPDATE, data={**valid, "container_uuid": "x"}),
            "Invalid container_uuid.",
            "InvalidUuid",
        )
        _assert_400(
            admin_page.request.put(LICENSE_UPDATE, data={**valid, "owner_account_uuid": "x"}),
            "Invalid owner_account_uuid.",
            "InvalidUuid",
        )
        _assert_400(
            admin_page.request.put(
                LICENSE_UPDATE,
                data={**valid, "new_license_url": "https://example.invalid/not-a-licence/"},
            ),
            "new_license_url is not in the configured license catalogue.",
            "UnknownLicense",
        )

    def test_unknown_dataset_gives_404(self, admin_page: Page):
        """Valid input, but no latest published version with these UUIDs: an
        unknown dataset, or the seed dataset sent with another container."""
        for dataset_uuid in [_random_uuid(), SEARCH_SEED_DATASET]:
            response = admin_page.request.put(
                LICENSE_UPDATE,
                data={
                    "container_uuid": _random_uuid(),
                    "dataset_uuid": dataset_uuid,
                    "new_license_url": CC_BY,
                },
            )
            assert response.status == 404, dataset_uuid
            assert response.json() == {"message": "This resource does not exist."}, dataset_uuid

    def test_changes_the_licence(self, admin_page: Page):
        """Outside production only the database changes: 204, and the admin
        search shows the new licence. The original licence is put back, as
        test_admin_license.py expects it."""
        original = _seed_license(admin_page)
        new = CC_BY if original != CC_BY else CC_BY_NC
        try:
            response = _set_seed_license(admin_page, new)
            assert response.status == 204
            assert response.text() == ""
            assert _seed_license(admin_page) == new
        finally:
            assert _set_seed_license(admin_page, original).status == 204
        assert _seed_license(admin_page) == original


# ---------------------------------------------------------------------------
# Retract (admin-retract.js). test_admin_retract.py covers the page flow on
# the retract seed dataset; these test the details of the endpoint.
# ---------------------------------------------------------------------------

RETRACT = f"{UPDATE}/retract/execute"


def _search(page: Page, text: str) -> list[dict]:
    """The published datasets the admin search finds for TEXT."""
    return page.request.post(f"{UPDATE}/search", data={"search_for": text}).json()


def _publish(page: Page, container_uuid: str, title: str):
    """Publish the container's draft as a metadata record, so it needs no
    file."""
    fill_required_fields_and_publish(page, container_uuid, title=title, is_metadata_record=True)
    # Publishing goes through /review/goto-dataset, which leaves the browser
    # in the review session: log in again as the admin.
    page.goto("/login")
    page.wait_for_url("**/my/dashboard**")


@pytest.fixture()
def published_dataset(authenticated_page: Page) -> dict:
    """Publish a new dataset and return its row from the admin search. The
    retract seed dataset is left for test_admin_retract.py."""
    container_uuid = get_container_uuid_from_url(create_draft_dataset(authenticated_page))
    title = f"Retract Contract Dataset {container_uuid}"
    _publish(authenticated_page, container_uuid, title)
    [row] = _search(authenticated_page, title)
    return row


@pytest.mark.admin
class TestAdminRetract:
    def test_checks_privilege_before_method(self, page: Page):
        assert page.request.get(RETRACT).status == 403

    def test_checks_method_then_accept(self, admin_page: Page):
        _assert_405(admin_page.request.get(RETRACT), "PUT")
        response = admin_page.request.put(RETRACT, data={}, headers={"Accept": "text/html"})
        _assert_406(response, "application/json")

    def test_validation(self, admin_page: Page):
        _assert_400(
            admin_page.request.put(RETRACT, data={}),
            "Missing container_uuid, dataset_uuid, confirm_doi or expected_doi.",
            "MissingRequiredField",
        )
        valid = {
            "container_uuid": _random_uuid(),
            "dataset_uuid": _random_uuid(),
            "confirm_doi": "10.4121/example",
            "expected_doi": "10.4121/example",
        }
        _assert_400(
            admin_page.request.put(
                RETRACT, data={key: value for key, value in valid.items() if key != "confirm_doi"}
            ),
            "Missing container_uuid, dataset_uuid, confirm_doi or expected_doi.",
            "MissingRequiredField",
        )
        _assert_400(
            admin_page.request.put(RETRACT, data={**valid, "container_uuid": 5}),
            "Expected a string for 'container_uuid'.",
            "WrongValueType",
        )
        _assert_400(
            admin_page.request.put(RETRACT, data={**valid, "confirm_doi": "1" * 256}),
            "The value for 'confirm_doi' is longer than 255.",
            "ValueTooLong",
        )
        for field in ["container_uuid", "dataset_uuid", "owner_account_uuid"]:
            _assert_400(
                admin_page.request.put(RETRACT, data={**valid, field: "x"}),
                f"Invalid {field}.",
                "InvalidUuid",
            )
        _assert_400(
            admin_page.request.put(RETRACT, data={**valid, "confirm_doi": "10.4121/other"}),
            "Confirmation DOI does not match the dataset DOI.",
            "ConfirmationMismatch",
        )

    def test_unknown_dataset_gives_204(self, admin_page: Page):
        """The route does not check that the dataset exists: the database finds
        nothing to change, and the answer is 204. Allowed HTML is removed from
        the DOIs, and spaces around them are ignored."""
        response = admin_page.request.put(
            RETRACT,
            data={
                "container_uuid": _random_uuid(),
                "dataset_uuid": _random_uuid(),
                "confirm_doi": " <em>10.4121/example</em>",
                "expected_doi": "10.4121/example ",
            },
        )
        assert response.status == 204
        assert response.text() == ""

    def test_refuses_a_dataset_with_several_versions(
        self, admin_page: Page, published_dataset: dict
    ):
        """After a second version is published, the route refuses, and the
        admin search still finds the dataset, unchanged."""
        container_uuid = published_dataset["container_uuid"]
        admin_page.goto(f"/my/datasets/{container_uuid}/new-version-draft")
        admin_page.wait_for_url("**/my/datasets/*/edit")
        _publish(admin_page, container_uuid, published_dataset["title"])
        [row] = _search(admin_page, published_dataset["title"])
        assert row["version_count"] == 2

        response = admin_page.request.put(
            RETRACT,
            data={
                "container_uuid": container_uuid,
                "dataset_uuid": row["uuid"],
                "confirm_doi": "10.4121/example",
                "expected_doi": "10.4121/example",
            },
        )
        _assert_400(
            response,
            "This dataset has more than one published version and cannot be retracted "
            "via this tool.",
            "MultipleVersions",
        )
        assert _search(admin_page, published_dataset["title"]) == [row]

    def test_retracts_the_dataset(self, admin_page: Page, published_dataset: dict):
        """204 without a body, and the admin search no longer finds the
        dataset. The two DOIs are only compared with each other: neither is
        this dataset's DOI."""
        response = admin_page.request.put(
            RETRACT,
            data={
                "container_uuid": published_dataset["container_uuid"],
                "dataset_uuid": published_dataset["uuid"],
                "owner_account_uuid": published_dataset["account_uuid"],
                "confirm_doi": "10.4121/not-this-dataset",
                "expected_doi": "10.4121/not-this-dataset",
            },
        )
        assert response.status == 204
        assert response.text() == ""
        assert _search(admin_page, published_dataset["title"]) == []


# ---------------------------------------------------------------------------
# Impersonation
# ---------------------------------------------------------------------------


@pytest.mark.admin
class TestAdminImpersonate:
    def test_checks_html_before_uuid(self, page: Page):
        """An invalid UUID from a JSON-only client gives 406, not 404."""
        response = page.request.get("/admin/impersonate/not-a-uuid", headers=JSON_HEADERS)
        _assert_406(response, "text/html")

    def test_checks_uuid_before_privilege(self, page: Page):
        """Without a session, an invalid UUID gives 404, not 403."""
        assert page.request.get("/admin/impersonate/not-a-uuid").status == 404
        assert page.request.get(f"/admin/impersonate/{_random_uuid()}").status == 403

    def test_unknown_account_gives_500(self, admin_page: Page):
        """For an account that does not exist, insert_session writes nothing
        and returns no token, and legacy crashes setting the cookie (500)."""
        response = admin_page.request.get(f"/admin/impersonate/{_random_uuid()}", max_redirects=0)
        assert response.status == 500
        assert _set_cookies(response) == []
        # Still the admin
        assert admin_page.request.get("/admin/dashboard").status == 200

    def test_redirect_and_cookies(self, admin_page: Page):
        """The redirect, the three cookies, and the session the browser now
        holds."""
        admin_token = _admin_token(admin_page)
        other = get_non_admin_account()

        response = admin_page.request.get(f"/admin/impersonate/{other['uuid']}", max_redirects=0)
        assert response.status == 302
        assert response.headers["location"] == "/my/dashboard"

        cookies = _set_cookies(response)
        names = [cookie.split("=", 1)[0] for cookie in cookies]
        assert names == ["impersonator_djehuty_session", "redirect_to", "djehuty_session"]
        assert cookies[0].startswith(f"impersonator_djehuty_session={admin_token};")
        # No quotes around the value (Starlette's set_cookie would add them).
        assert cookies[1].startswith("redirect_to=/admin/users;")
        assert not cookies[2].startswith(f"djehuty_session={admin_token};")

        # Werkzeug's defaults
        for cookie in cookies:
            attributes = cookie.lower()
            assert "path=/" in attributes
            assert "httponly" not in attributes
            assert "samesite" not in attributes
            assert "secure" not in attributes

        # The browser now holds the other account's session, which is not an
        # administrator.
        assert admin_page.request.get("/admin/dashboard").status == 403

        # The other account's dashboard lists its sessions by name. It marks
        # the browser's own session as "Current session", but only when the
        # session cannot be edited.
        dashboard = admin_page.request.get("/my/dashboard")
        assert dashboard.status == 200
        assert 'Impersonation <span class="active-badge">Current session</span>' in dashboard.text()


# ---------------------------------------------------------------------------
# Maintenance buttons (admin-dashboard.js)
# ---------------------------------------------------------------------------


@pytest.mark.admin
class TestAdminMaintenance:
    @pytest.mark.parametrize("path", MAINTENANCE)
    def test_refuses_visitors_without_html_check(self, page: Page, path):
        """No Accept check: even a JSON-only client gets 403, not 406."""
        response = page.request.get(path, headers=JSON_HEADERS)
        assert response.status == 403

    def test_clear_cache_answers_every_method(self, admin_page: Page):
        for method in ["GET", "POST", "DELETE"]:
            response = admin_page.request.fetch("/admin/maintenance/clear-cache", method=method)
            assert response.status == 204, method

    def test_remove_website_sessions(self, admin_page: Page):
        """Only removes sessions older than two days: the admin's new
        session survives."""
        response = admin_page.request.get("/admin/maintenance/remove-website-sessions")
        assert response.status == 204
        assert admin_page.request.get("/admin/dashboard").status == 200

    def test_recalculate_statistics_needs_its_own_privilege(self, admin_page: Page):
        """The dev account may administer, but lacks
        may-recalculate-statistics, so legacy refuses it."""
        assert admin_page.request.get("/admin/dashboard").status == 200
        response = admin_page.request.get("/admin/maintenance/recalculate-statistics")
        assert response.status == 403

    def test_clear_sessions_logs_everyone_out(self, admin_page: Page):
        """Deletes every session, the admin's own included."""
        assert admin_page.request.get("/admin/dashboard").status == 200
        response = admin_page.request.get("/admin/maintenance/clear-sessions", max_redirects=0)
        assert response.status == 302
        assert response.headers["location"] == "/"
        assert admin_page.request.get("/admin/dashboard").status == 403
