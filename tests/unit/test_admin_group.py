"""The admin group is registered and mounted (djehuty.route_groups + umbrella).

Checks that paths under /admin/ go to the new stack, that an instance can pin
them to legacy, and that the umbrella app serves the admin routes. What the
routes answer is covered by the e2e contract suite
(tests/e2e/tests/test_admin_contract.py).
"""

import pytest
from fastapi.testclient import TestClient

from djehuty.application import create_app
from djehuty.route_groups import group_for_path, target_for_path


def test_admin_paths_resolve_to_new_by_default():
    assert group_for_path("/admin/dashboard").name == "admin"
    assert target_for_path("/admin/dashboard", default="new", overrides={}) == "new"


def test_admin_can_be_pinned_to_legacy():
    assert (
        target_for_path("/admin/dashboard", default="new", overrides={"admin": "legacy"})
        == "legacy"
    )


@pytest.mark.parametrize("path", ["/admin", "/administration"])
def test_paths_outside_admin_stay_on_legacy(path):
    """The group owns the paths under /admin/ only. Legacy answers /admin with
    its 404; the new stack would redirect it to /admin/."""
    assert group_for_path(path) is None
    assert target_for_path(path, default="new", overrides={}) == "legacy"


class _FakeDB:
    def account_by_session_token(self, token):
        return None

    def __getattr__(self, name):
        return lambda *a, **k: []


def test_umbrella_mounts_the_admin_routes():
    client = TestClient(create_app(_FakeDB()))
    response = client.get("/admin/dashboard", headers={"Accept": "text/html"})
    # A visitor gets the 403 page, not the API's JSON 404.
    assert response.status_code == 403
    assert response.headers["content-type"].startswith("text/html")


def test_admin_routes_are_not_in_the_openapi_spec():
    spec = TestClient(create_app(_FakeDB())).get("/api/openapi.json").json()
    assert not [path for path in spec["paths"] if path.startswith("/admin")]
