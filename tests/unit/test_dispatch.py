"""Unit tests for the WSGI dispatcher (djehuty.dispatch).

Confirms requests route to the new stack or legacy per their group toggle, and
that a missing new stack degrades to legacy instead of failing.
"""

import sys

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
