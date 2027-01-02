"""Tests for the guards in djehuty.views.dependencies.

They only use the new stack. How each admin route answers, compared with
legacy, is tested in test_views_admin.py and test_views_admin_actions.py.
Keep this file when legacy is removed.
"""

import pytest
from fastapi import Depends, FastAPI, Request
from fastapi.testclient import TestClient

from djehuty.views.dependencies import require_accepts, require_method, require_privilege
from djehuty.views.rendering import get_data, register_views_exception_handlers
from djehuty.web.config import config


@pytest.fixture(autouse=True)
def site_name(monkeypatch):
    """The site name is empty in unit tests; give the Server header a value to check."""
    monkeypatch.setattr(config, "site_name", "Test Repository")


class _FakeDB:
    """The token "admin" may administer; "both" may also recalculate statistics.

    ``asked`` lists the privileges asked for, in order.
    """

    def __init__(self):
        self.asked = []

    def account_by_session_token(self, token):
        return None

    def may_administer(self, token, account=None):
        self.asked.append("may_administer")
        return token in ("admin", "both")

    def may_recalculate_statistics(self, token, account=None):
        self.asked.append("may_recalculate_statistics")
        return token == "both"

    def __getattr__(self, name):
        return lambda *args, **kwargs: []


@pytest.fixture()
def app():
    """Routes with guards. A request that gets past them is counted in ``app.state.reached``."""
    app = FastAPI()
    app.state.db = _FakeDB()
    app.state.reached = 0
    register_views_exception_handlers(app)

    def reached():
        app.state.reached += 1
        return {}

    methods = ["GET", "HEAD", "POST", "PUT"]
    app.api_route("/put", methods=methods, dependencies=[Depends(require_method("PUT"))])(reached)
    app.api_route("/get", methods=methods, dependencies=[Depends(require_method("GET"))])(reached)
    app.api_route(
        "/json", methods=methods, dependencies=[Depends(require_accepts("application/json"))]
    )(reached)
    app.api_route(
        "/admin", methods=methods, dependencies=[Depends(require_privilege("may_administer"))]
    )(reached)
    app.api_route(
        "/statistics",
        methods=methods,
        dependencies=[Depends(require_privilege("may_administer", "may_recalculate_statistics"))],
    )(reached)
    app.api_route(
        "/ordered",
        methods=methods,
        dependencies=[
            Depends(require_method("POST")),
            Depends(require_accepts("application/json")),
            Depends(require_privilege("may_administer")),
        ],
    )(reached)

    @app.post("/read", dependencies=[Depends(require_privilege("may_administer"))])
    def read(request: Request):
        return {"read": len(get_data(request))}

    return app


@pytest.fixture()
def client(app):
    client = TestClient(app)
    # The test client sends "Accept: */*" unless told otherwise; send no
    # Accept header unless a test sets one.
    del client.headers["accept"]
    return client


@pytest.mark.parametrize(
    "path, method, status",
    [
        ("/put", "PUT", 200),
        ("/put", "POST", 405),
        ("/put", "GET", 405),
        ("/put", "HEAD", 405),
        ("/get", "GET", 200),
        # HEAD is allowed when GET is.
        ("/get", "HEAD", 200),
        ("/get", "POST", 405),
    ],
)
def test_require_method(client, path, method, status):
    response = client.request(method, path)
    assert response.status_code == status


def test_require_method_needs_a_method():
    with pytest.raises(ValueError):
        require_method()


def test_require_method_lists_the_allowed_methods(client):
    response = client.post("/put")
    assert response.text == "Acceptable methods: ['PUT']"
    assert response.headers["content-type"].startswith("text/plain")
    assert response.headers["server"] == "Test Repository"


@pytest.mark.parametrize(
    "accept, status",
    [
        (None, 200),
        ("*/*", 200),
        ("application/json", 200),
        ("text/html, */*;q=0.8", 200),
        ("", 406),
        ("text/html", 406),
    ],
)
def test_require_accepts(client, accept, status):
    headers = {} if accept is None else {"Accept": accept}
    response = client.get("/json", headers=headers)
    assert response.status_code == status
    if status == 406:
        assert response.text == "Acceptable formats: application/json"


def test_require_privilege_needs_a_privilege():
    with pytest.raises(ValueError):
        require_privilege()


def test_require_privilege_reads_only_the_session_cookie(client):
    assert client.get("/admin", headers={"Cookie": "djehuty_session=admin"}).status_code == 200
    response = client.get("/admin", headers={"Authorization": "token admin"})
    assert response.status_code == 403
    assert response.json() == {"message": "Not allowed."}


def test_require_privilege_answers_with_the_403_page_when_asked(client):
    response = client.get("/admin", headers={"Accept": "text/html"})
    assert response.status_code == 403
    assert response.headers["content-type"].startswith("text/html")


@pytest.mark.parametrize(
    "token, status, asked",
    [
        # The second privilege is only asked for when the caller has the first.
        ("nobody", 403, ["may_administer"]),
        ("admin", 403, ["may_administer", "may_recalculate_statistics"]),
        ("both", 200, ["may_administer", "may_recalculate_statistics"]),
    ],
)
def test_require_privilege_asks_in_order(app, client, token, status, asked):
    response = client.get("/statistics", headers={"Cookie": f"djehuty_session={token}"})
    assert response.status_code == status
    assert app.state.db.asked == asked


@pytest.mark.parametrize(
    "method, accept, token, status",
    [
        # Fails all three checks: the first one answers.
        ("GET", "text/html", None, 405),
        ("POST", "text/html", None, 406),
        ("POST", "application/json", None, 403),
        ("POST", "application/json", "admin", 200),
    ],
)
def test_guards_run_in_the_order_they_are_listed(app, client, method, accept, token, status):
    headers = {"Accept": accept}
    if token is not None:
        headers["Cookie"] = f"djehuty_session={token}"
    response = client.request(method, "/ordered", headers=headers)
    assert response.status_code == status
    assert app.state.reached == (1 if status == 200 else 0)
    # The privilege, a database query, is only asked for after the method and
    # Accept checks pass.
    assert app.state.db.asked == ([] if status in (405, 406) else ["may_administer"])


def test_a_refused_request_body_is_not_read(app):
    """The guards answer before the handler reads the body; legacy never reads
    the body of a request it refuses."""
    read = []

    async def counting_app(scope, receive, send):
        async def counting_receive():
            message = await receive()
            if message["type"] == "http.request":
                read.append(len(message.get("body", b"")))
            return message

        await app(scope, counting_receive, send)

    client = TestClient(counting_app)
    body = b"x" * 100_000
    assert client.post("/read", content=body).status_code == 403
    assert sum(read) == 0

    response = client.post("/read", content=body, headers={"Cookie": "djehuty_session=admin"})
    assert response.json() == {"read": len(body)}
    assert sum(read) == len(body)
