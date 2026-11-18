"""Tests for the legacy response helpers in djehuty.views.rendering.

Most tests give the same input to a new helper and to the legacy method it
copies (djehuty.web.wsgi.WebServer), and check that both answer the same:
status, body, Content-Type and the Server header.
"""

import json
import logging
import re
from io import BytesIO

import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from werkzeug.exceptions import BadRequest, UnsupportedMediaType
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request as WerkzeugRequest

from djehuty.application import create_app
from djehuty.utils import convenience
from djehuty.views import rendering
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


@pytest.mark.parametrize("message", [None, "Failed to merge accounts."])
def test_error_500_writes_an_audit_line(caplog, message):
    """Like legacy, the message goes to the log, not to the client."""
    with caplog.at_level(logging.INFO):
        response = rendering.error_500(message)
    assert response.body == b""
    expected = message or "An unexpected error has occurred (HTTP 500)."
    assert [(r.levelname, r.getMessage()) for r in caplog.records] == [("AUDIT", expected)]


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
def test_default_error_handling(legacy, methods, method, accept):
    new, old = _requests(method=method, accept=accept)
    new_result = rendering.default_error_handling(new, methods, "application/json")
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
# get_data and get_json, through a real app so the exception handlers run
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

    @app.post("/_test/data")
    def data(request: Request):
        return {"data": rendering.get_data(request).decode("utf-8")}

    @app.post("/_test/refused")
    def refused(request: Request):
        return rendering.html_error(request, _FakeDB(), 403)

    @app.post("/_test/json-caught")
    def caught(request: Request):
        try:
            rendering.get_json(request)
        except rendering.MalformedJsonError:
            return rendering.error_400(request, _FakeDB(), "Invalid JSON body.", 400)
        return {}

    @app.api_route("/_test/parameter", methods=["GET", "POST"])
    def parameter(request: Request):
        return {name: rendering.get_parameter(request, name) for name in ("export", "format")}

    counter = _CountBody(app)
    return TestClient(counter), counter


@pytest.fixture()
def client(counted):
    return counted[0]


def test_the_body_is_only_read_when_asked_for(counted):
    """A request refused before get_json/get_data never has its body read,
    as in legacy; a request that reads it gets all of it."""
    client, counter = counted
    body = b'{"search_for": "' + b"x" * 100_000 + b'"}'
    headers = {"Content-Type": "application/json"}

    counter.read = 0
    assert client.post("/_test/refused", content=body, headers=headers).status_code == 403
    assert counter.read == 0

    counter.read = 0
    assert client.post("/_test/json", content=body, headers=headers).status_code == 200
    assert counter.read == len(body)

    counter.read = 0
    response = client.post("/_test/json", content=body, headers={"Content-Type": "text/plain"})
    assert response.status_code == 415
    assert counter.read == 0


def test_get_data_returns_the_raw_body(client):
    """The call shape of query-editor.js: a SPARQL query as the body."""
    query = 'SELECT ?x WHERE { VALUES ?x { "é" } }'
    response = client.post(
        "/_test/data",
        content=query.encode("utf-8"),
        headers={"Content-Type": "application/sparql-update"},
    )
    assert response.json() == {"data": query}


def _werkzeug_get_json(body: bytes, content_type: str):
    """What legacy's request.get_json() does with the same body."""
    request = WerkzeugRequest(
        EnvironBuilder(method="POST", data=body, content_type=content_type).get_environ()
    )
    return request.get_json()


@pytest.mark.parametrize(
    "content_type",
    [
        "application/json",
        "application/json; charset=utf-8",
        "Application/JSON",
        "application/vnd.api+json",
    ],
)
def test_get_json_parses_json(client, content_type):
    body = b'{"search_for": "x"}'
    response = client.post("/_test/json", content=body, headers={"Content-Type": content_type})
    assert response.json() == {"parsed": _werkzeug_get_json(body, content_type)}


@pytest.mark.parametrize("content_type", ["text/plain", "application/xml", None])
def test_get_json_gives_werkzeugs_415_page(client, caplog, content_type):
    """A body with another Content-Type, or none, gets Werkzeug's 415 page."""
    with pytest.raises(UnsupportedMediaType) as legacy_error:
        _werkzeug_get_json(b"{}", content_type)

    headers = {} if content_type is None else {"Content-Type": content_type}
    with caplog.at_level(logging.INFO):
        response = client.post("/_test/json", content=b"{}", headers=headers)
    assert response.status_code == 415
    assert response.content == legacy_error.value.get_body().encode()
    assert response.headers["content-type"] == "text/html; charset=utf-8"
    assert "server" not in response.headers
    assert f"Unknown error in dispatch_request: {legacy_error.value}" in caplog.messages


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


def test_a_handler_can_catch_malformed_json(client):
    """The merge handlers answer with their own message."""
    response = client.post(
        "/_test/json-caught", content=b"{not json", headers={"Content-Type": "application/json"}
    )
    assert response.json() == {"message": "Invalid JSON body.", "code": 400}
