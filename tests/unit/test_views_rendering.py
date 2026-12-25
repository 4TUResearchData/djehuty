"""Tests for djehuty.views.rendering that only use the new stack.

Some tests compare with the Werkzeug library, which the new stack itself uses;
none of them need legacy. Keep this file when legacy is removed.
"""

import logging

import pytest
from fastapi import Request, Response
from fastapi.testclient import TestClient
from werkzeug.exceptions import BadRequest, UnsupportedMediaType
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request as WerkzeugRequest

from djehuty.application import create_app
from djehuty.utils import convenience
from djehuty.views import rendering
from djehuty.views.rendering import set_cookie
from djehuty.web.config import config

# ui.py adds this level at start-up. Without it, audit lines are WARNING lines.
convenience.add_logging_level("AUDIT", logging.INFO + 6)

URLENCODED = "application/x-www-form-urlencoded"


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


class _FirstIsAdminDB(_FakeDB):
    """Only the token "FIRST" belongs to an account, an administrator."""

    def account_by_session_token(self, token):
        return {"uuid": "a1", "first_name": "A", "last_name": "B"} if token == "FIRST" else None

    def may_administer(self, token, account=None):
        return token == "FIRST"


def _request(path="/", headers=()):
    """A GET request for the helpers, with these (name, value) headers in bytes."""
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": path,
            "query_string": b"",
            "headers": list(headers),
        }
    )


# ---------------------------------------------------------------------------
# Cookies
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "in_production, expected",
    [
        (False, "redirect_to=/admin/users; Path=/"),
        (True, "redirect_to=/admin/users; Secure; Path=/"),
    ],
)
def test_set_cookie(monkeypatch, in_production, expected):
    """No quotes and no SameSite; Secure only in production."""
    monkeypatch.setattr(config, "in_production", in_production)
    response = Response()
    set_cookie(response, "redirect_to", "/admin/users")
    assert response.headers.getlist("set-cookie") == [expected]


def test_set_cookie_adds_a_header_per_cookie(monkeypatch):
    monkeypatch.setattr(config, "in_production", False)
    response = Response()
    set_cookie(response, "first", "1")
    set_cookie(response, "second", "2")
    assert response.headers.getlist("set-cookie") == ["first=1; Path=/", "second=2; Path=/"]


def test_set_cookie_refuses_none(monkeypatch):
    """/admin/impersonate relies on this to answer 500 without cookies."""
    monkeypatch.setattr(config, "in_production", False)
    with pytest.raises(TypeError):
        set_cookie(Response(), "djehuty_session", None)


@pytest.mark.parametrize(
    "headers, expected",
    [
        ([(b"cookie", b"djehuty_session=abc")], "abc"),
        # Of two cookies with the same name, the first counts.
        ([(b"cookie", b"djehuty_session=FIRST; djehuty_session=SECOND")], "FIRST"),
        ([(b"authorization", b"token abc")], None),
        ([(b"authorization", b"abc")], None),
    ],
)
def test_cookie_token_reads_only_the_cookie(headers, expected):
    assert rendering.cookie_token(_request(headers=headers)) == expected


@pytest.mark.parametrize(
    "headers, expected",
    [
        ([(b"cookie", b"djehuty_session=abc")], "abc"),
        # Of two cookies with the same name, the first counts.
        ([(b"cookie", b"djehuty_session=FIRST; djehuty_session=SECOND")], "FIRST"),
        # The cookie counts before the header.
        ([(b"cookie", b"djehuty_session=abc"), (b"authorization", b"token def")], "abc"),
        ([(b"authorization", b"token abc")], "abc"),
        ([(b"authorization", b"abc")], "abc"),
        # The "token " prefix is also removed from the cookie.
        ([(b"cookie", b'djehuty_session="token abc"')], "abc"),
        ([], None),
    ],
)
def test_token_from_request(headers, expected):
    assert rendering.token_from_request(_request(headers=headers)) == expected


def test_one_page_uses_one_session():
    """With two session cookies, the privileges and session_token both come
    from the first."""
    cookie = b"djehuty_session=FIRST; djehuty_session=SECOND"
    context = rendering.build_page_context(
        _request(headers=[(b"cookie", cookie)]), _FirstIsAdminDB()
    )
    assert context["may_administer"] is True
    assert context["session_token"] == "FIRST"


def test_page_header_uses_the_first_cookie():
    """With two session cookies, the page shows the first one's account as
    logged in, with the admin link (on a non-admin page)."""
    cookie = b"djehuty_session=FIRST; djehuty_session=SECOND"
    request = _request("/my/dashboard", [(b"accept", b"text/html"), (b"cookie", cookie)])
    response = rendering.html_error(request, _FirstIsAdminDB(), 403)
    assert b'id="logout-button"' in response.body
    assert b'href="/admin/dashboard"' in response.body


# ---------------------------------------------------------------------------
# Error answers
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("message", [None, "Failed to merge accounts."])
def test_error_500_writes_an_audit_line(caplog, message):
    """Like legacy, the message goes to the log, not to the client."""
    with caplog.at_level(logging.INFO):
        response = rendering.error_500(message)
    assert response.body == b""
    expected = message or "An unexpected error has occurred (HTTP 500)."
    assert [(r.levelname, r.getMessage()) for r in caplog.records] == [("AUDIT", expected)]


def test_error_400_as_a_page():
    """A client that asks for HTML gets the 400 page."""
    request = _request(headers=[(b"accept", b"text/html")])
    response = rendering.error_400(request, _FakeDB(), "Invalid dataset_uuid.", "InvalidUuid")
    assert response.status_code == 400
    assert b"<h1>400 Bad request</h1>" in response.body


# ---------------------------------------------------------------------------
# get_data, get_json and get_parameter, through a real app so the exception
# handlers run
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
def test_malformed_json_gives_a_400(client, caplog, body):
    """Werkzeug's description is the message, and the number 400 the code."""
    with pytest.raises(BadRequest) as werkzeug_error:
        _werkzeug_get_json(body, "application/json")

    with caplog.at_level(logging.INFO):
        response = client.post(
            "/_test/json", content=body, headers={"Content-Type": "application/json"}
        )
    assert response.status_code == 400
    assert response.json() == {"message": werkzeug_error.value.description, "code": 400}
    assert response.headers["server"] == "Test Repository"
    assert f"Received bad request: {werkzeug_error.value}" in caplog.messages


def test_a_handler_can_catch_malformed_json(client):
    """The merge handlers answer with their own message."""
    response = client.post(
        "/_test/json-caught", content=b"{not json", headers={"Content-Type": "application/json"}
    )
    assert response.json() == {"message": "Invalid JSON body.", "code": 400}


@pytest.mark.parametrize(
    "method, query_string, data, content_type, expected",
    [
        ("GET", "export=1&format=csv", None, None, ("1", "csv")),
        # A name sent twice gives the first value.
        ("GET", "format=json&format=csv", None, None, (None, "json")),
        ("GET", "", None, None, (None, None)),
        ("POST", "", {"export": "1", "format": "json"}, URLENCODED, ("1", "json")),
        # A form field comes before the query string.
        ("POST", "format=csv", {"format": "json"}, URLENCODED, (None, "json")),
        ("POST", "", "format=json&format=csv", URLENCODED, (None, "json")),
        ("POST", "", {"export": "1", "format": "csv"}, "multipart/form-data", ("1", "csv")),
        # A JSON body is not a form, so only the query string counts.
        ("POST", "format=csv", '{"format": "json"}', "application/json", (None, "csv")),
    ],
)
def test_get_parameter(counted, method, query_string, data, content_type, expected):
    """EXPECTED is (export, format). The body is only read for a form."""
    client, counter = counted
    environ = EnvironBuilder(
        method=method, query_string=query_string, data=data, content_type=content_type
    ).get_environ()
    body = environ["wsgi.input"].read()
    headers = {"Content-Type": environ["CONTENT_TYPE"]} if environ.get("CONTENT_TYPE") else {}

    counter.read = 0
    response = client.request(
        method, f"/_test/parameter?{query_string}", content=body, headers=headers
    )
    assert response.json() == {"export": expected[0], "format": expected[1]}
    form = content_type in (URLENCODED, "multipart/form-data")
    assert counter.read == (len(body) if form else 0)


def test_a_too_large_multipart_form_gets_werkzeugs_413_page(client):
    """Werkzeug refuses a multipart field over 500 kB."""
    environ = EnvironBuilder(
        method="POST",
        data={"format": "json", "x": "x" * 600_000},
        content_type="multipart/form-data",
    ).get_environ()
    response = client.post(
        "/_test/parameter",
        content=environ["wsgi.input"].read(),
        headers={"Content-Type": environ["CONTENT_TYPE"]},
    )
    assert response.status_code == 413
    assert response.headers["content-type"] == "text/html; charset=utf-8"
