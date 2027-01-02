"""Unit tests for the WSGI dispatcher (djehuty.dispatch).

Confirms requests route to the new stack or legacy per their group toggle, and
that a missing new stack degrades to legacy instead of failing.
"""

import logging
import sys

import pytest

import djehuty.route_groups as rg
from djehuty.dispatch import WebServiceDispatcher, build_wsgi_app
from djehuty.route_groups import RouteGroup


def _legacy(environ, start_response):
    return [b"LEGACY"]


def _new(environ, start_response):
    return [b"NEW"]


def _call(app, path):
    return app({"PATH_INFO": path}, None)


def test_unregistered_path_goes_to_legacy():
    app = WebServiceDispatcher(_legacy, _new, default="new", overrides={})
    assert _call(app, "/not-a-registered-group/x") == [b"LEGACY"]


def test_registered_group_default_new_goes_to_new(monkeypatch):
    monkeypatch.setattr(rg, "ROUTE_GROUPS", (RouteGroup("api-v3", prefixes=("/v3/",)),))
    app = WebServiceDispatcher(_legacy, _new, default="new", overrides={})
    assert _call(app, "/v3/x") == [b"NEW"]


def test_group_pinned_to_legacy(monkeypatch):
    monkeypatch.setattr(rg, "ROUTE_GROUPS", (RouteGroup("api-v3", prefixes=("/v3/",)),))
    app = WebServiceDispatcher(_legacy, _new, default="new", overrides={"api-v3": "legacy"})
    assert _call(app, "/v3/x") == [b"LEGACY"]


def test_build_wsgi_app_returns_dispatcher_that_serves_legacy_by_default():
    # No groups registered: the dispatcher forwards everything to legacy.
    app = build_wsgi_app(_legacy, db=object(), default="new", overrides={})
    assert isinstance(app, WebServiceDispatcher)
    assert _call(app, "/anything") == [b"LEGACY"]


def test_build_wsgi_app_falls_back_when_new_stack_missing(monkeypatch):
    """A missing a2wsgi/fastapi degrades to legacy rather than failing."""
    monkeypatch.setitem(sys.modules, "a2wsgi", None)
    assert build_wsgi_app(_legacy, db=object()) is _legacy


def test_build_wsgi_app_falls_back_when_umbrella_app_fails(monkeypatch):
    """A router that raises at registration must not take the legacy stack down."""

    def _boom(db):
        raise RuntimeError("router registration failed")

    monkeypatch.setattr("djehuty.application.create_app", _boom)
    assert build_wsgi_app(_legacy, db=object()) is _legacy


# ---------------------------------------------------------------------------
# HEAD: no body from the new stack
# ---------------------------------------------------------------------------


class _Body:
    """A WSGI body that records whether it was read to the end and closed."""

    def __init__(self):
        self.read = False
        self.closed = False

    def __iter__(self):
        yield b"NEW"
        self.read = True

    def close(self):
        self.closed = True


def test_head_to_new_sends_no_body(monkeypatch):
    """The new app still runs to the end (and is closed); only the body goes."""
    monkeypatch.setattr(rg, "ROUTE_GROUPS", (RouteGroup("api-v3", prefixes=("/v3/",)),))
    body = _Body()
    app = WebServiceDispatcher(_legacy, lambda environ, start_response: body, default="new")
    assert app({"PATH_INFO": "/v3/x", "REQUEST_METHOD": "HEAD"}, None) == []
    assert body.read and body.closed


def test_head_to_new_takes_a_body_without_close(monkeypatch: pytest.MonkeyPatch) -> None:
    """WSGI does not require close(): a plain list has none."""
    monkeypatch.setattr(rg, "ROUTE_GROUPS", (RouteGroup("api-v3", prefixes=("/v3/",)),))
    app = WebServiceDispatcher(_legacy, lambda environ, start_response: [b"NEW"], default="new")
    assert app({"PATH_INFO": "/v3/x", "REQUEST_METHOD": "HEAD"}, None) == []


def test_other_methods_and_legacy_keep_the_body(monkeypatch):
    monkeypatch.setattr(rg, "ROUTE_GROUPS", (RouteGroup("api-v3", prefixes=("/v3/",)),))
    app = WebServiceDispatcher(_legacy, _new, default="new")
    assert app({"PATH_INFO": "/v3/x", "REQUEST_METHOD": "GET"}, None) == [b"NEW"]
    # Legacy's Werkzeug Response handles HEAD itself.
    assert app({"PATH_INFO": "/x", "REQUEST_METHOD": "HEAD"}, None) == [b"LEGACY"]


def test_head_through_the_real_new_stack(monkeypatch):
    """A review route through a2wsgi: same status and headers as GET, no body."""
    from werkzeug.test import EnvironBuilder
    from werkzeug.wrappers import Response

    class _FakeDB:
        def __getattr__(self, name):
            return lambda *args, **kwargs: None

    monkeypatch.setattr(rg, "ROUTE_GROUPS", (RouteGroup("review", prefixes=("/review/",)),))
    app = build_wsgi_app(_legacy, db=_FakeDB(), default="new", overrides={})

    def send(method):
        environ = EnvironBuilder(path="/review/overview", method=method).get_environ()
        return Response.from_app(app, environ)

    get, head = send("GET"), send("HEAD")
    assert get.get_data() != b""
    assert head.get_data() == b""
    assert head.status_code == get.status_code
    assert head.headers["Content-Length"] == get.headers["Content-Length"]


def test_head_to_the_storage_seal_sends_no_body(monkeypatch):
    """The dispatcher's own 503 during storage maintenance: headers, no body."""
    from djehuty.web.config import config

    monkeypatch.setattr(config, "storage_maintenance", True)
    captured = {}

    def start_response(status, headers):
        captured["status"] = status
        captured["headers"] = dict(headers)

    app = WebServiceDispatcher(_legacy, _new, default="new")
    assert app({"PATH_INFO": "/file/abc", "REQUEST_METHOD": "HEAD"}, start_response) == []
    assert captured["status"].startswith("503")
    assert int(captured["headers"]["Content-Length"]) > 0


# ---------------------------------------------------------------------------
# Malformed URLs
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("path", "query", "new_path", "new_query"),
    [
        ("/v3/x", "", "/v3/x", ""),
        ("/v3/cafÃ©", "a=%C3%A9&b=1+2&c={x}|^", "/v3/cafÃ©", "a=%C3%A9&b=1+2&c={x}|^"),
        ("/v3/x", "q=cafÃ©", "/v3/x", "q=caf%C3%A9"),
        ("/v3/x", "q=\xff", "/v3/x", "q=%FF"),
        # The bad byte becomes U+FFFD
        ("/v3/\xff", "", "/v3/\xef\xbf\xbd", ""),
    ],
)
def test_new_gets_a_path_and_query_it_can_decode(
    monkeypatch: pytest.MonkeyPatch, path: str, query: str, new_path: str, new_query: str
) -> None:
    monkeypatch.setattr(rg, "ROUTE_GROUPS", (RouteGroup("api-v3", prefixes=("/v3/",)),))
    received = {}

    def _record(environ, start_response):
        received.update(environ)
        return [b"NEW"]

    app = WebServiceDispatcher(_legacy, _record, default="new")
    sent = {"PATH_INFO": path, "QUERY_STRING": query, "REMOTE_ADDR": "10.0.0.1"}
    assert app(sent, None) == [b"NEW"]
    assert received == {**sent, "PATH_INFO": new_path, "QUERY_STRING": new_query}
    assert (sent["PATH_INFO"], sent["QUERY_STRING"]) == (path, query)


def test_legacy_gets_the_path_and_query_unchanged() -> None:
    received = []

    def _record(environ, start_response):
        received.append(environ)
        return [b"LEGACY"]

    environ = {"PATH_INFO": "/x/\xff", "QUERY_STRING": "q=\xff"}
    WebServiceDispatcher(_record, _new, default="new")(environ, None)
    assert received == [{"PATH_INFO": "/x/\xff", "QUERY_STRING": "q=\xff"}]


@pytest.mark.parametrize("method", ["GET", "HEAD"])
@pytest.mark.parametrize(
    ("path", "query", "status"),
    [
        ("/admin/dashboard", "q=cafÃ©", 403),
        ("/admin/dashboard", "q=\xff", 403),
        ("/admin/\xff", "", 404),
        ("/review/overview", "q=cafÃ©", 403),
    ],
)
def test_malformed_urls_through_the_real_new_stack(
    path: str, query: str, status: int, method: str
) -> None:
    from werkzeug.test import EnvironBuilder
    from werkzeug.wrappers import Response

    class _FakeDB:
        def __getattr__(self, name):
            return lambda *args, **kwargs: None

    app = build_wsgi_app(_legacy, db=_FakeDB(), default="new", overrides={})
    environ = EnvironBuilder(method=method).get_environ()
    environ.update(PATH_INFO=path, QUERY_STRING=query)
    assert Response.from_app(app, environ).status_code == status


# ---------------------------------------------------------------------------
# The access line: written for the admin group on the new stack
# ---------------------------------------------------------------------------

_ACCESS = logging.INFO + 5
_ADDRESS = {"REMOTE_ADDR": "10.0.0.1"}


@pytest.fixture
def access_log(monkeypatch, caplog):
    """Admin and review registered; the dispatcher's log lines, as (level, message)."""
    monkeypatch.setattr(
        rg,
        "ROUTE_GROUPS",
        (RouteGroup("review", prefixes=("/review/",)), RouteGroup("admin", prefixes=("/admin/",))),
    )
    caplog.set_level(logging.DEBUG, logger="djehuty.dispatch")
    return lambda: [
        (record.levelno, record.getMessage())
        for record in caplog.records
        if record.name == "djehuty.dispatch"
    ]


@pytest.mark.parametrize(
    ("environ", "line"),
    [
        ({"PATH_INFO": "/admin/dashboard"}, "10.0.0.1 requested GET /admin/dashboard?."),
        (
            {"PATH_INFO": "/admin/users", "QUERY_STRING": "q=a%20b", "REQUEST_METHOD": "POST"},
            "10.0.0.1 requested POST /admin/users?q=a%20b.",
        ),
        ({"PATH_INFO": "/admin/cafÃ©"}, "10.0.0.1 requested GET /admin/café?."),
        # A query that is not UTF-8 still gets its line.
        (
            {"PATH_INFO": "/admin/dashboard", "QUERY_STRING": "a=\xff"},
            "10.0.0.1 requested GET /admin/dashboard?a=�.",
        ),
    ],
)
def test_admin_requests_get_the_access_line(access_log, environ, line):
    app = WebServiceDispatcher(_legacy, _new, default="new")
    assert app({**_ADDRESS, **environ}, None) == [b"NEW"]
    assert access_log() == [(_ACCESS, line)]


def test_the_access_line_comes_before_the_route(access_log):
    def _crash(environ, start_response):
        raise RuntimeError("the route failed")

    app = WebServiceDispatcher(_legacy, _crash, default="new")
    with pytest.raises(RuntimeError):
        app({**_ADDRESS, "PATH_INFO": "/admin/dashboard"}, None)
    assert access_log() == [(_ACCESS, "10.0.0.1 requested GET /admin/dashboard?.")]


def test_the_access_line_uses_x_forwarded_for_when_set(access_log, monkeypatch):
    from djehuty.web.config import config

    monkeypatch.setattr(config, "use_x_forwarded_for", True)
    app = WebServiceDispatcher(_legacy, _new, default="new")
    environ = {**_ADDRESS, "PATH_INFO": "/admin/dashboard"}
    app({**environ, "HTTP_X_FORWARDED_FOR": "203.0.113.5, 10.0.0.1"}, None)
    app(environ, None)
    assert access_log() == [
        (_ACCESS, "203.0.113.5, 10.0.0.1 requested GET /admin/dashboard?."),
        (logging.ERROR, "Missing X-Forwarded-For header."),
    ]


@pytest.mark.parametrize(
    ("path", "overrides"),
    [
        # Legacy writes its own line.
        ("/dashboard", {}),
        ("/admin/dashboard", {"admin": "legacy"}),
        # Not written for the other groups on the new stack yet.
        ("/review/overview", {}),
    ],
)
def test_no_access_line_from_the_dispatcher(access_log, path, overrides):
    app = WebServiceDispatcher(_legacy, _new, default="new", overrides=overrides)
    app({**_ADDRESS, "PATH_INFO": path}, None)
    assert access_log() == []
