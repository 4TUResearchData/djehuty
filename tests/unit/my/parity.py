"""Compare how the legacy and the new HTTP stack answer the same request.

The database is a fake that answers from a dict and records every write, so an
observation is the status, the redirect target, the body and the writes.
"""

import copy
import json
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime

from fastapi.testclient import TestClient
from werkzeug.test import Client

from djehuty.application import create_app
from djehuty.utils import convenience
from djehuty.web.config import config
from djehuty.web.wsgi import WebServer

convenience.add_logging_level("ACCESS", logging.INFO + 5)
convenience.add_logging_level("AUDIT", logging.INFO + 6)

WRITES = ("insert_", "update_", "delete_", "create_", "soft_delete_", "restore_")
SESSION_COOKIE = "djehuty_session"


@dataclass(frozen=True)
class Request:
    path: str
    returns: dict
    method: str = "GET"
    token: str | None = "test-token"
    headers: dict = field(default_factory=dict)
    form: dict | None = None
    json: dict | None = None
    raw: bytes | None = None


@dataclass(frozen=True)
class Observation:
    status: int
    location: str | None
    body: bytes | None
    writes: list


def _stable(value):
    if isinstance(value, datetime):
        return "<datetime>"
    if isinstance(value, dict):
        return {key: _stable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_stable(item) for item in value]
    return value


class RecordingDb:
    """Answer db calls from ``returns`` and record every write."""

    def __init__(self, returns):
        self.returns = returns
        self.writes = []

    def __getattr__(self, name):
        def call(*args, **kwargs):
            if name.startswith(WRITES):
                self.writes.append((name, _stable(args), _stable(kwargs)))
            value = self.returns.get(name)
            return value(*args, **kwargs) if callable(value) else copy.deepcopy(value)

        # Legacy puts the privilege test's __name__ in its audit messages.
        call.__name__ = name
        return call


def _observation(status, headers, body, db):
    # Redirect and 415 bodies are framework boilerplate and 5xx bodies are not a contract.
    if 300 <= status < 400 or status == 415 or status >= 500:
        body = None
    elif body and headers.get("Content-Type", "").startswith("application/json"):
        body = json.dumps(json.loads(body), sort_keys=True).encode()
    return Observation(status, headers.get("Location"), body, db.writes)


def legacy(request: Request) -> Observation:
    db = RecordingDb(request.returns)
    server = WebServer()
    server.db = db
    client = Client(server)
    if request.token is not None:
        # The werkzeug client drops a raw Cookie header in favour of its cookie jar.
        client.set_cookie(SESSION_COOKIE, request.token, domain="localhost")
    try:
        response = client.open(
            request.path,
            method=request.method,
            headers={"Accept": "text/html", **request.headers},
            data=request.raw if request.raw is not None else request.form,
            json=request.json,
        )
    except Exception:  # noqa: BLE001
        # Legacy lets some exceptions escape, which a real server answers with a 500.
        return _observation(500, {}, None, db)
    return _observation(response.status_code, response.headers, response.get_data(), db)


def new(request: Request) -> Observation:
    db = RecordingDb(request.returns)
    cookies = {} if request.token is None else {SESSION_COOKIE: request.token}
    client = TestClient(
        create_app(db),
        base_url="http://localhost",
        cookies=cookies,
        follow_redirects=False,
        raise_server_exceptions=False,
    )
    response = client.request(
        request.method,
        request.path,
        headers={"Accept": "text/html", **request.headers},
        data=request.form,
        json=request.json,
        content=request.raw,
    )
    return _observation(response.status_code, response.headers, response.content, db)


def assert_same(monkeypatch, request: Request, first, second) -> Observation:
    """Assert FIRST and SECOND answer REQUEST identically. Return the first observation."""
    monkeypatch.setattr(uuid, "uuid4", lambda: uuid.UUID(int=0))
    # WebServer() assigns base_url; this makes pytest restore it afterwards.
    monkeypatch.setattr(config, "base_url", "http://127.0.0.1:8080")
    expected = first(request)
    assert second(request) == expected
    return expected


def assert_parity(monkeypatch, request: Request) -> Observation:
    """Assert the new stack answers REQUEST like legacy. Return the legacy observation."""
    return assert_same(monkeypatch, request, legacy, new)
