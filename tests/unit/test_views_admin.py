"""The admin pages on the new stack answer like legacy.

Each request goes to the legacy WSGI app (djehuty.web.wsgi.WebServer) and to
the new app, with the same fake database, and the answers are compared:
status, body (apart from the random nonce), Content-Type, Location, the
Server header and the CORS headers.
Delete this file when the legacy /admin/ handlers are removed from wsgi.py.
"""

import logging
import re

import pytest
from a2wsgi import ASGIMiddleware
from fastapi.testclient import TestClient
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Response

from djehuty.application import create_app
from djehuty.utils import convenience
from djehuty.web.config import config
from djehuty.web.wsgi import WebServer

convenience.add_logging_level("ACCESS", logging.INFO + 5)
convenience.add_logging_level("AUDIT", logging.INFO + 6)


@pytest.fixture(autouse=True)
def site_name(monkeypatch):
    """The site name is empty in unit tests; give the Server header a value to check."""
    monkeypatch.setattr(config, "site_name", "Test Repository")


ADMIN, QUOTA_REVIEWER, DEPOSITOR = "admin-token", "quota-token", "depositor-token"

PAGES = [
    "/admin/dashboard",
    "/admin/users",
    "/admin/users/merge",
    "/admin/exploratory",
    "/admin/quota-requests",
    "/admin/reports",
    "/admin/reports/restricted_datasets",
    "/admin/reports/embargoed_datasets",
    "/admin/update-published-dataset",
    "/admin/update-published-dataset/embargos",
    "/admin/update-published-dataset/license",
    "/admin/update-published-dataset/retract",
    "/admin/update-published-dataset/remove-files",
]

# Rows with different keys, as the CSV export collects all of them.
RESTRICTED_DATASETS = [
    {"container_uuid": "c1", "title": "First", "published_date": "2026-01-01"},
    {"container_uuid": "c2", "title": "Second", "embargo_type": "restricted"},
]


class _FakeDB:
    """An administrator, a quota reviewer and a depositor, with some data."""

    def account_by_session_token(self, token):
        names = {ADMIN: "Admin", QUOTA_REVIEWER: "Quota", DEPOSITOR: "Depositor"}
        if token not in names:
            return None
        return {"uuid": f"{token}-uuid", "first_name": names[token], "last_name": "User"}

    def may_administer(self, token, account=None):
        return token == ADMIN

    def may_review_quotas(self, token, account=None):
        return token in (ADMIN, QUOTA_REVIEWER)

    def accounts(self, **kwargs):
        return [{"uuid": "a1", "first_name": "Ada", "email": "ada@example.org", "group_id": 1}]

    def missing_dois(self):
        return [{"uuid": "d1"}, {"uuid": "d2"}]

    def quota_requests(self, **kwargs):
        return [
            {
                "uuid": "q1",
                "first_name": "Ada",
                "email": "ada@example.org",
                "requested_size": 5000000000,
                "created_date": "2026-11-01",
                "reason": "More <b>space</b>",
                "status": "unresolved",
            }
        ]

    def licenses(self):
        return [{"url": "https://creativecommons.org/licenses/by/4.0/", "name": "CC BY 4.0"}]

    def datasets(self, **kwargs):
        # The embargoed report stays empty, to cover "Report data is empty".
        return RESTRICTED_DATASETS if kwargs.get("is_restricted") else []

    def __getattr__(self, name):
        return lambda *args, **kwargs: []


@pytest.fixture(scope="module")
def legacy():
    server = WebServer()
    server.db = _FakeDB()
    return server


@pytest.fixture(scope="module")
def new():
    client = TestClient(create_app(_FakeDB()), base_url="http://localhost", follow_redirects=False)
    # httpx sends "Accept: */*" by default; send Accept only when a test sets it.
    del client.headers["accept"]
    return client


def _headers(token=None, accept=None, content_type=None, host=None, extra=None):
    headers = dict(extra or {})
    if host is not None:
        headers["Host"] = host
    if token is not None:
        headers["Cookie"] = f"djehuty_session={token}"
    if accept is not None:
        headers["Accept"] = accept
    if content_type is not None:
        headers["Content-Type"] = content_type
    return headers


def _without_nonce(body: bytes) -> bytes:
    """Every page gets a new random nonce. Find it in the Content-Security-Policy
    and blank out every copy (on script tags, in ?cache= URLs, ...)."""
    match = re.search(rb"'nonce-([0-9a-f]+)'", body)
    return body.replace(match.group(1), b"NONCE") if match else body


def _both(legacy, new, method, path, body=b"", **headers):
    """Send the same request to legacy and to the new stack.

    Legacy's app is called directly: Werkzeug's test Client would replace the
    Cookie header with its own (empty) cookie jar.
    """
    sent = _headers(**headers)
    environ = EnvironBuilder(path=path, method=method, headers=sent, data=body).get_environ()
    return (
        Response.from_app(legacy, environ),
        new.request(method, path, headers=sent, content=body),
    )


def _cors_headers(headers) -> dict:
    """The CORS headers (Access-Control-*), and Vary, which CORS can set."""
    return {
        key.lower(): value
        for key, value in headers.items()
        if key.lower().startswith("access-control-") or key.lower() == "vary"
    }


def _assert_same(old, response):
    assert response.status_code == old.status_code
    assert _without_nonce(response.content) == _without_nonce(old.get_data())
    assert response.headers.get("content-type") == old.headers.get("Content-Type")
    assert response.headers.get("location") == old.headers.get("Location")
    assert response.headers.get("server") == old.headers.get("Server")
    assert _cors_headers(response.headers) == _cors_headers(old.headers)


@pytest.mark.parametrize("path", PAGES)
@pytest.mark.parametrize("token", [None, DEPOSITOR, QUOTA_REVIEWER, ADMIN])
@pytest.mark.parametrize("accept", [None, "", "*/*", "text/html", "application/json"])
def test_page(legacy, new, path, token, accept):
    """Every page, for every kind of visitor and Accept header."""
    _assert_same(*_both(legacy, new, "GET", path, token=token, accept=accept))


# A visitor who gets the page, the 403 page, the 403 JSON and the 406.
VISITORS = [
    (ADMIN, "text/html"),
    (DEPOSITOR, "text/html"),
    (None, None),
    (ADMIN, "application/json"),
]


@pytest.mark.parametrize("path", PAGES)
@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE"])
@pytest.mark.parametrize("token, accept", VISITORS)
def test_page_answers_every_method(legacy, new, path, method, token, accept):
    _assert_same(*_both(legacy, new, method, path, token=token, accept=accept))


@pytest.mark.parametrize("path", PAGES)
@pytest.mark.parametrize("token, accept", VISITORS)
def test_head(legacy, new, path, token, accept):
    """The same status and headers. The dispatcher leaves out the body."""
    old, response = _both(legacy, new, "HEAD", path, token=token, accept=accept)
    assert response.status_code == old.status_code
    assert response.headers.get("content-type") == old.headers.get("Content-Type")
    assert response.headers.get("server") == old.headers.get("Server")
    assert _cors_headers(response.headers) == _cors_headers(old.headers)


# Paths under /admin/ that no route has: a made-up one, known paths with a
# trailing slash, and known paths without their last part.
UNKNOWN_PATHS = [
    "/admin/",
    "/admin/no-such-page",
    "/admin/dashboard/",
    "/admin/update-published-dataset/search/",
    "/admin/impersonate/",
    "/admin/impersonate/00000000-0000-4000-8000-000000000000/",
    "/admin/approve-quota-request/",
]


@pytest.mark.parametrize("path", UNKNOWN_PATHS)
@pytest.mark.parametrize("method", ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE"])
@pytest.mark.parametrize("token", [None, ADMIN])
@pytest.mark.parametrize("accept", [None, "*/*", "text/html", "application/json"])
def test_unknown_path(legacy, new, path, method, token, accept):
    """Legacy's 404 page, or its JSON for a client that does not ask for HTML,
    with no redirect for a trailing slash."""
    _assert_same(*_both(legacy, new, method, path, token=token, accept=accept))


# Paths with doubled slashes. Legacy's URL map merges them: a path that has a
# route once they are merged is redirected there (308), any other gets a 404.
DOUBLED_SLASHES = [
    "/admin//dashboard",
    "/admin///users///merge",
    "/admin/update-published-dataset//search",
    "/admin//impersonate//00000000-0000-4000-8000-000000000000",
    "/admin//dashboard?a=1&b=%2F&c=%C3%A9",
    # Werkzeug quotes the merged path again.
    "/admin//impersonate//a%20b:c@d%C3%A9%25",
    "/admin//impersonate//a%2Fb",
    "/admin//no-such-page",
    "/admin/dashboard//",
    "/admin//",
    "/admin//impersonate//",
]


@pytest.mark.parametrize("path", DOUBLED_SLASHES)
@pytest.mark.parametrize("method", ["GET", "POST", "PUT", "DELETE", "OPTIONS"])
@pytest.mark.parametrize("token", [None, ADMIN])
@pytest.mark.parametrize("accept", [None, "text/html"])
def test_doubled_slashes(legacy, new, path, method, token, accept):
    _assert_same(*_both(legacy, new, method, path, token=token, accept=accept))


@pytest.mark.parametrize(
    "host", ["Example.ORG", "example.org:80", "example.org:8080", "[::1]:8080", "bad host"]
)
def test_doubled_slashes_redirect_to_the_host_asked_for(legacy, new, host):
    """Werkzeug lowercases the host and leaves out the standard port."""
    _assert_same(*_both(legacy, new, "GET", "/admin//dashboard", host=host))


@pytest.mark.parametrize("query", ["a={x}|^`\\", 'a="b"&c=<d> e', "q=%C3%A9&r=%7B"])
def test_doubled_slashes_quote_the_query_like_legacy(legacy, query, caplog):
    """A browser sends some of these characters raw, and Werkzeug quotes them
    in the Location, but not in the log line.

    Through a2wsgi, as in production: httpx would quote them before sending.
    """

    def environ():
        built = EnvironBuilder(path="/admin//dashboard").get_environ()
        built["QUERY_STRING"] = query
        return built

    with caplog.at_level(logging.ERROR):
        old = Response.from_app(legacy, environ())
        response = Response.from_app(ASGIMiddleware(create_app(_FakeDB())), environ())
    assert response.status_code == old.status_code == 308
    assert response.headers["Location"] == old.headers["Location"]
    logged = [r.getMessage() for r in caplog.records if r.getMessage().startswith("Unknown")]
    assert len(logged) == 2
    assert logged[0] == logged[1]


def test_doubled_slashes_are_logged(legacy, new, caplog):
    """Legacy's dispatcher logs Werkzeug's redirect as an unknown error."""
    with caplog.at_level(logging.ERROR):
        _both(legacy, new, "GET", "/admin//dashboard")
    logged = [r.getMessage() for r in caplog.records if r.getMessage().startswith("Unknown")]
    message = "Unknown error in dispatch_request: 308 Permanent Redirect: http://localhost/admin/dashboard"
    assert logged == [message, message]


# ---------------------------------------------------------------------------
# CORS
# ---------------------------------------------------------------------------

# A browser adds Origin to a request a page on another site makes. Before a
# request it may not send unasked, it first sends an OPTIONS "preflight" with
# Access-Control-Request-Method (and -Headers). Legacy sends no CORS headers
# on /admin/, and runs the route for a preflight like for any OPTIONS request.
ORIGIN = {"Origin": "https://elsewhere.example"}
CORS_REQUESTS = [
    ("GET", ORIGIN),
    ("POST", ORIGIN),
    ("OPTIONS", ORIGIN),
    ("OPTIONS", {**ORIGIN, "Access-Control-Request-Method": "POST"}),
    # A method and a header the API's CORS policy does not allow.
    (
        "OPTIONS",
        {
            **ORIGIN,
            "Access-Control-Request-Method": "PATCH",
            "Access-Control-Request-Headers": "X-Requested-With",
        },
    ),
]


@pytest.mark.parametrize("path", PAGES)
@pytest.mark.parametrize("method, extra", CORS_REQUESTS)
@pytest.mark.parametrize("token", [None, ADMIN])
def test_cors_on_a_page(legacy, new, path, method, extra, token):
    _assert_same(*_both(legacy, new, method, path, token=token, accept="text/html", extra=extra))


@pytest.mark.parametrize(
    "path",
    [
        "/admin/maintenance/clear-cache",
        "/admin/impersonate/00000000-0000-4000-8000-000000000000",
        "/admin/no-such-page",
        "/admin//dashboard",
    ],
)
@pytest.mark.parametrize("method, extra", CORS_REQUESTS)
def test_cors_on_other_paths(legacy, new, path, method, extra):
    """An action, an unknown path and a doubled slash, without a session (a
    browser sends no cookies with a preflight)."""
    _assert_same(*_both(legacy, new, method, path, accept="text/html", extra=extra))


# ---------------------------------------------------------------------------
# Report exports
# ---------------------------------------------------------------------------


def _assert_same_export(old, response):
    """Like _assert_same, apart from the timestamp in the file name."""
    _assert_same(old, response)
    timestamp = re.compile(r"filename=\d{14}-")
    assert timestamp.sub("filename=X-", response.headers.get("content-disposition", "")) == (
        timestamp.sub("filename=X-", old.headers.get("Content-Disposition", ""))
    )


@pytest.mark.parametrize(
    "query_string",
    [
        "export=1&format=csv",
        "export=1&format=json",
        "export=1&format=xml",  # unknown format
        "export=1&format=json&format=csv",  # first value, like legacy
        "export=&format=csv",  # export not set: the page
        "format=csv",  # no export: the page
    ],
)
@pytest.mark.parametrize("report", ["restricted_datasets", "embargoed_datasets"])
@pytest.mark.parametrize("accept", ["text/html", "application/json"])
def test_report_export(legacy, new, query_string, report, accept):
    """The embargoed report is empty, which gives "Report data is empty"."""
    path = f"/admin/reports/{report}?{query_string}"
    _assert_same_export(*_both(legacy, new, "GET", path, token=ADMIN, accept=accept))


@pytest.mark.parametrize(
    "data, content_type",
    [
        ({"export": "1", "format": "json"}, "application/x-www-form-urlencoded"),
        ({"export": "1", "format": "csv"}, "multipart/form-data"),
        # Werkzeug refuses a multipart field over 500 kB with its own 413 page.
        ({"export": "1", "format": "json", "x": "x" * 600_000}, "multipart/form-data"),
    ],
    ids=["urlencoded", "multipart", "multipart-too-large"],
)
def test_report_export_from_a_form(legacy, new, data, content_type):
    """Legacy reads a form field before the query string."""
    environ = EnvironBuilder(method="POST", data=data, content_type=content_type).get_environ()
    body = environ["wsgi.input"].read()
    path = "/admin/reports/restricted_datasets?format=xml"
    _assert_same_export(
        *_both(
            legacy,
            new,
            "POST",
            path,
            body,
            token=ADMIN,
            accept="text/html",
            content_type=environ["CONTENT_TYPE"],
        )
    )
