"""The dispatcher writes the same access line as legacy.

Each request goes to the dispatcher (djehuty.dispatch) and to the legacy
method it copies (djehuty.web.wsgi.WebServer.log_access_directly, or
log_access_using_x_forwarded_for when use-x-forwarded-for is set), and the
log records are compared: level and message. The logger name differs on
purpose (see "Log lines" in docs/http-migration-admin-side-effects.md).
Delete this file when legacy is removed!
"""

import logging
from types import SimpleNamespace

import pytest
from werkzeug.wrappers import Request

import djehuty.route_groups as rg
from djehuty.dispatch import WebServiceDispatcher
from djehuty.route_groups import RouteGroup
from djehuty.utils.convenience import add_logging_level
from djehuty.web import wsgi
from djehuty.web.config import config

_BASE = {
    "REQUEST_METHOD": "GET",
    "REMOTE_ADDR": "10.0.0.1",
    "SERVER_NAME": "localhost",
    "SERVER_PORT": "80",
    "wsgi.url_scheme": "http",
}

REQUESTS = {
    "plain": {"PATH_INFO": "/admin/dashboard"},
    "query": {"PATH_INFO": "/admin/users", "QUERY_STRING": "q=a%20b&x={y}|^"},
    "utf-8 path": {"PATH_INFO": "/admin/cafÃ©"},
    "utf-8 query": {"PATH_INFO": "/admin/users", "QUERY_STRING": "q=cafÃ©"},
    "doubled slashes": {"PATH_INFO": "/admin//dashboard/"},
    "script name": {"SCRIPT_NAME": "/repo", "PATH_INFO": "/admin/dashboard"},
    "made-up method": {"PATH_INFO": "/admin/dashboard", "REQUEST_METHOD": "FOO"},
    "no address": {"PATH_INFO": "/admin/dashboard", "REMOTE_ADDR": None},
    "forwarded": {
        "PATH_INFO": "/admin/dashboard",
        "HTTP_X_FORWARDED_FOR": "203.0.113.5, 10.0.0.1",
    },
    "empty forwarded": {"PATH_INFO": "/admin/dashboard", "HTTP_X_FORWARDED_FOR": ""},
}


@pytest.fixture(autouse=True)
def _setup(monkeypatch, caplog):
    # djehuty.web.ui registers the level at startup; legacy's log.access needs it.
    add_logging_level("ACCESS", logging.INFO + 5)
    monkeypatch.setattr(rg, "ROUTE_GROUPS", (RouteGroup("admin", prefixes=("/admin/",)),))
    caplog.set_level(logging.DEBUG)


def _records(caplog, call):
    caplog.clear()
    call()
    return [
        (record.levelno, record.getMessage())
        for record in caplog.records
        if record.name in (wsgi.__name__, "djehuty.dispatch")
    ]


@pytest.mark.parametrize("forwarded", [False, True], ids=["direct", "x-forwarded-for"])
@pytest.mark.parametrize("name", REQUESTS)
def test_same_line_as_legacy(name, forwarded, monkeypatch, caplog):
    monkeypatch.setattr(config, "use_x_forwarded_for", forwarded)
    changes = {**_BASE, **REQUESTS[name]}
    environ = {key: value for key, value in changes.items() if value is not None}

    legacy_server = SimpleNamespace(log=logging.getLogger(wsgi.__name__))
    if forwarded:
        log_access = wsgi.WebServer.log_access_using_x_forwarded_for
    else:
        log_access = wsgi.WebServer.log_access_directly
    legacy = _records(caplog, lambda: log_access(legacy_server, Request(dict(environ))))

    app = WebServiceDispatcher(lambda e, s: [], lambda e, s: [], default="new")
    new = _records(caplog, lambda: app(dict(environ), None))

    assert len(legacy) == 1
    assert new == legacy
