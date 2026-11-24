"""The admin pages on the new stack answer like legacy.

Each request goes to the legacy WSGI app (djehuty.web.wsgi.WebServer) and to
the new app, with the same fake database, and the answers are compared:
status, body (apart from the random nonce), Content-Type and the Server header.
Delete this file when the legacy /admin/ handlers are removed from wsgi.py.
"""

import logging
import re

import pytest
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
    client = TestClient(create_app(_FakeDB()))
    # httpx sends "Accept: */*" by default; send Accept only when a test sets it.
    del client.headers["accept"]
    return client


def _headers(token=None, accept=None, content_type=None):
    headers = {}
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


def _assert_same(old, response):
    assert response.status_code == old.status_code
    assert _without_nonce(response.content) == _without_nonce(old.get_data())
    assert response.headers.get("content-type") == old.headers.get("Content-Type")
    assert response.headers.get("server") == old.headers.get("Server")


@pytest.mark.parametrize("path", PAGES)
@pytest.mark.parametrize("token", [None, DEPOSITOR, QUOTA_REVIEWER, ADMIN])
@pytest.mark.parametrize("accept", [None, "", "*/*", "text/html", "application/json"])
def test_page(legacy, new, path, token, accept):
    """Every page, for every kind of visitor and Accept header."""
    _assert_same(*_both(legacy, new, "GET", path, token=token, accept=accept))


@pytest.mark.parametrize("path", PAGES)
@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE"])
def test_page_answers_every_method(legacy, new, path, method):
    _assert_same(*_both(legacy, new, method, path, token=ADMIN, accept="text/html"))


@pytest.mark.parametrize("path", PAGES)
def test_head(legacy, new, path):
    old, response = _both(legacy, new, "HEAD", path, token=ADMIN, accept="text/html")
    assert response.status_code == old.status_code == 200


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
