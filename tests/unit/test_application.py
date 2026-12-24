"""The umbrella app serves its OpenAPI docs."""

from fastapi.testclient import TestClient

from djehuty.application import create_app


class _DB:
    def account_by_session_token(self, token):
        return None


def test_umbrella_serves_openapi_docs():
    client = TestClient(create_app(_DB()))
    assert client.get("/api/docs").status_code == 200
    assert client.get("/api/openapi.json").status_code == 200


def test_the_admin_routes_are_not_in_the_openapi_schema():
    """The admin pages and actions belong to the website, not to the API docs."""
    app = create_app(_DB())
    # The routes exist...
    assert app.url_path_for("admin_dashboard") == "/admin/dashboard"
    assert app.url_path_for("admin_impersonate", account_uuid="x") == "/admin/impersonate/x"
    # ...but the schema leaves them out.
    assert [path for path in app.openapi()["paths"] if path.startswith("/admin")] == []


def test_the_app_starts_and_stops() -> None:
    """Start and stop events have no path, so the /admin/ check must skip them."""
    with TestClient(create_app(_DB())) as client:
        assert client.get("/api/openapi.json").status_code == 200
