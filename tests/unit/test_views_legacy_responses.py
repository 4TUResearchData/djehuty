"""Tests for the legacy response helpers in djehuty.views.rendering, and for
the guards in djehuty.views.dependencies.

Each test gives the same input to a new helper and to the legacy method it
copies (djehuty.web.wsgi.WebServer), and checks that both answer the same:
status, body, Content-Type and the Server header. The tests that do not need
legacy are in test_views_rendering.py and test_views_dependencies.py. Delete
this file when legacy is removed.
"""

import json
import logging
import re
from io import BytesIO

import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from werkzeug.exceptions import BadRequest
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request as WerkzeugRequest

from djehuty.application import create_app
from djehuty.utils import convenience
from djehuty.views import rendering
from djehuty.views.dependencies import require_accepts, require_method
from djehuty.views.rendering import ViewError
from djehuty.web.config import config
from djehuty.web.wsgi import WebServer

convenience.add_logging_level("ACCESS", logging.INFO + 5)
convenience.add_logging_level("AUDIT", logging.INFO + 6)


@pytest.fixture(autouse=True)
def site_name(monkeypatch):
    """The site name is empty in unit tests; give the Server header a value to check."""
    monkeypatch.setattr(config, "site_name", "Test Repository")


class _FakeDB:
    """No account behind any token; every other method returns an empty list."""

    def account_by_session_token(self, token):
        return None

    def __getattr__(self, name):
        return lambda *args, **kwargs: []


@pytest.fixture(scope="module")
def legacy():
    server = WebServer()
    server.db = _FakeDB()
    return server


def _requests(method="GET", accept=None):
    """The same request, for the new helpers and for legacy."""
    headers = {} if accept is None else {"Accept": accept}
    new = Request(
        {
            "type": "http",
            "method": method,
            "path": "/",
            "query_string": b"",
            "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
        }
    )
    old = WerkzeugRequest(EnvironBuilder(method=method, headers=headers).get_environ())
    return new, old


def _assert_same(new, old):
    assert new.status_code == old.status_code
    assert new.body == old.get_data()
    assert new.headers.get("content-type") == old.headers.get("Content-Type")
    assert new.headers.get("server") == old.headers.get("Server")


def _without_nonce(page: bytes) -> bytes:
    """Every page gets a random nonce in its Content-Security-Policy."""
    return re.sub(rb"'nonce-[0-9a-f]+'", b"'nonce-X'", page)


def _assert_same_page(new, old):
    """Like _assert_same, apart from the random nonce."""
    assert new.status_code == old.status_code
    assert _without_nonce(new.body) == _without_nonce(old.get_data())
    assert new.headers.get("content-type") == old.headers.get("Content-Type")
    assert new.headers.get("server") == old.headers.get("Server")


# ---------------------------------------------------------------------------
# Simple responses
# ---------------------------------------------------------------------------


def test_error_405_prints_the_list(legacy):
    _assert_same(rendering.error_405(["PUT"]), legacy.error_405(["PUT"]))
    assert rendering.error_405(["PUT"]).body == b"Acceptable methods: ['PUT']"


def test_error_406(legacy):
    _assert_same(rendering.error_406("application/json"), legacy.error_406("application/json"))


def test_respond_204(legacy):
    _assert_same(rendering.respond_204(), legacy.respond_204())


def test_error_500(legacy):
    _assert_same(rendering.error_500(), legacy.error_500())


def test_legacy_response_keeps_the_json_spacing(legacy):
    body = json.dumps({"moved_containers": 1, "from_account_uuid": "a"})
    _assert_same(rendering.legacy_response(body), legacy.response(body))


@pytest.mark.parametrize("code", ["InvalidUuid", 400])
def test_error_400_as_json(legacy, code):
    new, old = _requests(accept="application/json")
    _assert_same(
        rendering.error_400(new, _FakeDB(), "Invalid dataset_uuid.", code),
        legacy.error_400(old, "Invalid dataset_uuid.", code),
    )


def test_error_400_as_a_page(legacy):
    """A client that asks for HTML gets the 400 page."""
    new, old = _requests(accept="text/html")
    response = rendering.error_400(new, _FakeDB(), "Invalid dataset_uuid.", "InvalidUuid")
    _assert_same_page(response, legacy.error_400(old, "Invalid dataset_uuid.", "InvalidUuid"))
    assert b"<h1>400 Bad request</h1>" in response.body


@pytest.mark.parametrize("accept", ["application/json", "text/html"])
def test_error_403_404_and_authorization_failed(legacy, accept):
    """JSON with legacy's spacing, or the legacy page."""
    new, old = _requests(accept=accept)
    pairs = [
        (rendering.html_error(new, _FakeDB(), 403), legacy.error_403(old)),
        (rendering.html_error(new, _FakeDB(), 404), legacy.error_404(old)),
        (
            rendering.html_authorization_failed(new, _FakeDB()),
            legacy.error_authorization_failed(old),
        ),
    ]
    for response, legacy_response in pairs:
        _assert_same_page(response, legacy_response)


# ---------------------------------------------------------------------------
# Method and Accept checks
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("methods", ["POST", ["PUT"], ["GET"]])
@pytest.mark.parametrize("method", ["GET", "HEAD", "POST", "PUT"])
@pytest.mark.parametrize("accept", [None, "", "*/*", "text/html", "application/json"])
def test_method_and_accept_guards(legacy, methods, method, accept):
    """require_method and then require_accepts answer as legacy's
    default_error_handling, which does both checks in that order."""
    new, old = _requests(method=method, accept=accept)
    allowed = [methods] if isinstance(methods, str) else methods
    try:
        require_method(*allowed)(new)
        require_accepts("application/json")(new)
        new_result = None
    except ViewError as error:
        new_result = error.response
    old_result = legacy.default_error_handling(old, methods, "application/json")
    if old_result is None:
        assert new_result is None
    else:
        _assert_same(new_result, old_result)


@pytest.mark.parametrize(
    "headers, expected",
    [
        ([(b"cookie", b"djehuty_session=abc")], "abc"),
        # Werkzeug keeps the first of two cookies with the same name.
        ([(b"cookie", b"djehuty_session=FIRST; djehuty_session=SECOND")], "FIRST"),
        ([(b"authorization", b"token abc")], None),
        ([(b"authorization", b"abc")], None),
    ],
)
def test_cookie_token_reads_only_the_cookie(legacy, headers, expected):
    request = Request(
        {"type": "http", "method": "GET", "path": "/", "query_string": b"", "headers": headers}
    )
    environ_headers = {name.decode().title(): value.decode() for name, value in headers}
    old = WerkzeugRequest(EnvironBuilder(headers=environ_headers).get_environ())
    assert rendering.cookie_token(request) == expected == legacy.token_from_cookie(old)


@pytest.mark.parametrize(
    "headers, expected",
    [
        ([(b"cookie", b"djehuty_session=abc")], "abc"),
        ([(b"cookie", b"djehuty_session=FIRST; djehuty_session=SECOND")], "FIRST"),
        ([(b"cookie", b"djehuty_session=abc"), (b"authorization", b"token def")], "abc"),
        ([(b"authorization", b"token abc")], "abc"),
        ([(b"authorization", b"abc")], "abc"),
        ([(b"cookie", b'djehuty_session="token abc"')], "abc"),
        ([], None),
    ],
)
def test_token_from_request(legacy, headers, expected):
    request = Request(
        {"type": "http", "method": "GET", "path": "/", "query_string": b"", "headers": headers}
    )
    environ_headers = {name.decode().title(): value.decode() for name, value in headers}
    old = WerkzeugRequest(EnvironBuilder(headers=environ_headers).get_environ())
    assert rendering.token_from_request(request) == expected == legacy.token_from_request(old)


class _FirstIsAdminDB(_FakeDB):
    """Only the token "FIRST" belongs to an account, an administrator."""

    def account_by_session_token(self, token):
        return {"uuid": "a1", "first_name": "A", "last_name": "B"} if token == "FIRST" else None

    def may_administer(self, token, account=None):
        return token == "FIRST"


def test_page_header_uses_the_first_cookie(legacy):
    """With two session cookies, the page shows the first one's account, as
    legacy does: logged in, with the admin link (on a non-admin page)."""
    cookie = "djehuty_session=FIRST; djehuty_session=SECOND"
    new = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/my/dashboard",
            "query_string": b"",
            "headers": [(b"accept", b"text/html"), (b"cookie", cookie.encode())],
        }
    )
    old = WerkzeugRequest(
        EnvironBuilder(
            path="/my/dashboard", headers={"Accept": "text/html", "Cookie": cookie}
        ).get_environ()
    )
    legacy.db = _FirstIsAdminDB()
    try:
        expected = legacy.error_403(old)
    finally:
        legacy.db = _FakeDB()

    response = rendering.html_error(new, _FirstIsAdminDB(), 403)
    _assert_same_page(response, expected)
    assert b'id="logout-button"' in response.body
    assert b'href="/admin/dashboard"' in response.body


# ---------------------------------------------------------------------------
# get_json and get_parameter, through a real app so the exception handlers run
# ---------------------------------------------------------------------------


class _CountBody:
    """ASGI middleware that counts the body bytes the app reads."""

    def __init__(self, app):
        self.app = app
        self.read = 0

    async def __call__(self, scope, receive, send):
        async def counting_receive():
            message = await receive()
            if message["type"] == "http.request":
                self.read += len(message.get("body", b""))
            return message

        await self.app(scope, counting_receive, send)


@pytest.fixture(scope="module")
def counted():
    app = create_app(_FakeDB())

    @app.post("/_test/json")
    def echo(request: Request):
        return {"parsed": rendering.get_json(request)}

    @app.api_route("/_test/parameter", methods=["GET", "POST"])
    def parameter(request: Request):
        return {name: rendering.get_parameter(request, name) for name in ("export", "format")}

    counter = _CountBody(app)
    return TestClient(counter), counter


@pytest.fixture()
def client(counted):
    return counted[0]


def _werkzeug_get_json(body: bytes, content_type: str):
    """What legacy's request.get_json() does with the same body."""
    request = WerkzeugRequest(
        EnvironBuilder(method="POST", data=body, content_type=content_type).get_environ()
    )
    return request.get_json()


@pytest.mark.parametrize("body", [b"{not json", b""])
def test_malformed_json_gives_the_dispatchers_400(legacy, client, caplog, body):
    """Legacy's dispatcher answers Werkzeug's BadRequest with error_400 and
    the number 400 as code."""
    with pytest.raises(BadRequest) as legacy_error:
        _werkzeug_get_json(body, "application/json")
    _, old = _requests(accept="*/*")
    expected = legacy.error_400(old, legacy_error.value.description, 400)

    with caplog.at_level(logging.INFO):
        response = client.post(
            "/_test/json", content=body, headers={"Content-Type": "application/json"}
        )
    assert response.status_code == expected.status_code
    assert response.content == expected.get_data()
    assert response.headers["content-type"] == expected.headers["Content-Type"]
    assert response.headers["server"] == expected.headers["Server"]
    assert f"Received bad request: {legacy_error.value}" in caplog.messages


@pytest.mark.parametrize(
    "method, query_string, data, content_type",
    [
        ("GET", "export=1&format=csv", None, None),
        ("GET", "format=json&format=csv", None, None),  # first value, like legacy
        ("GET", "", None, None),
        ("POST", "", {"export": "1", "format": "json"}, "application/x-www-form-urlencoded"),
        ("POST", "format=csv", {"format": "json"}, "application/x-www-form-urlencoded"),
        ("POST", "", "format=json&format=csv", "application/x-www-form-urlencoded"),
        ("POST", "", {"export": "1", "format": "csv"}, "multipart/form-data"),
        ("POST", "format=csv", '{"format": "json"}', "application/json"),
    ],
)
def test_get_parameter(legacy, counted, method, query_string, data, content_type):
    """A form field first, else the query string, parsed like legacy."""
    client, counter = counted
    builder = EnvironBuilder(
        method=method, query_string=query_string, data=data, content_type=content_type
    )
    environ = builder.get_environ()
    body = environ["wsgi.input"].read()
    old = WerkzeugRequest({**environ, "wsgi.input": BytesIO(body)})
    expected = {name: legacy.get_parameter(old, name) for name in ("export", "format")}

    headers = {"Content-Type": environ["CONTENT_TYPE"]} if environ.get("CONTENT_TYPE") else {}
    counter.read = 0
    response = client.request(
        method, f"/_test/parameter?{query_string}", content=body, headers=headers
    )
    assert response.json() == expected
    # The body is only read for a form, as in legacy.
    form = (content_type or "").startswith(("application/x-www", "multipart/"))
    assert counter.read == (len(body) if form else 0)
