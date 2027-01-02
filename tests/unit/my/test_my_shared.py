"""Unit tests for the shared /my auth and response helpers, new stack only."""

import logging
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from djehuty.application import create_app
from djehuty.utils import convenience
from djehuty.views import rendering
from djehuty.views.my.dependencies import depositor_account, request_parameters
from djehuty.views.rendering import register_views_exception_handlers

convenience.add_logging_level("ACCESS", logging.INFO + 5)
convenience.add_logging_level("AUDIT", logging.INFO + 6)


def _get(handler):
    app = FastAPI()
    register_views_exception_handlers(app)

    async def endpoint(request: Request):
        await request_parameters(request)
        return handler(request)

    app.add_api_route("/", endpoint)
    return TestClient(app).get("/", headers={"Accept": "application/json"})


def _audited(caplog):
    return [r.getMessage() for r in caplog.records if r.levelno == logging.AUDIT]


def _depositor_only(db):
    return lambda request: {"account_uuid": depositor_account(request, db)}


def test_depositor_gets_their_account_uuid():
    db = MagicMock()
    db.account_by_session_token.return_value = {"uuid": "owner-1", "may_impersonate": False}
    db.is_depositor.return_value = True

    assert _get(_depositor_only(db)).json() == {"account_uuid": "owner-1"}


def test_non_depositor_is_refused_and_audited(caplog):
    db = MagicMock()
    db.account_by_session_token.return_value = {"uuid": "owner-1", "may_impersonate": False}
    db.is_depositor.return_value = False

    with caplog.at_level(logging.AUDIT):
        response = _get(_depositor_only(db))

    assert response.status_code == 403
    assert _audited(caplog) == ["account:owner-1 didn't pass privilege test 'is_depositor'."]


def test_depositor_without_an_account_is_unauthenticated():
    db = MagicMock()
    db.account_by_session_token.return_value = None
    db.is_depositor.return_value = True

    response = _get(_depositor_only(db))

    assert response.status_code == 403
    assert response.json()["code"] == "InvalidSessionToken"


@pytest.mark.parametrize(
    ("handler", "status", "body"),
    [
        (
            lambda _: rendering.error_405(["GET", "HEAD"]),
            405,
            b"Acceptable methods: ['GET', 'HEAD']",
        ),
        (lambda _: rendering.respond_205(), 205, b""),
        (
            lambda request: rendering.html_error_400(request, None, "nope", "InvalidValue"),
            400,
            b'{"message":"nope","code":"InvalidValue"}',
        ),
    ],
    ids=["405", "205", "400"],
)
def test_response_helpers(handler, status, body):
    response = _get(handler)
    assert (response.status_code, response.content) == (status, body)


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        (
            lambda request: rendering.html_error(request, None, 403, audit_message="denied"),
            ["denied"],
        ),
        (lambda request: rendering.html_error(request, None, 403), []),
        (lambda _: rendering.error_500(audit_message="failed"), ["failed"]),
        (lambda _: rendering.error_500(), []),
    ],
    ids=["403-with-message", "403-without", "500-with-message", "500-without"],
)
def test_audit_log(caplog, handler, expected):
    with caplog.at_level(logging.AUDIT):
        _get(handler)
    assert _audited(caplog) == expected


def _documented_operations():
    paths = create_app(None).openapi()["paths"]
    return {
        (method.upper(), path): operation
        for path, item in paths.items()
        if path.startswith("/my/")
        for method, operation in item.items()
    }


def test_every_documented_operation_explains_itself():
    operations = _documented_operations()

    assert operations
    for operation in operations.values():
        assert operation["summary"]
        assert operation["description"]
        assert operation["tags"][0].startswith("My / ")
        for parameter in operation.get("parameters", []):
            assert parameter["description"]


def test_documented_request_bodies():
    fields = {}
    for key, operation in _documented_operations().items():
        if "requestBody" in operation:
            [(content_type, media)] = operation["requestBody"]["content"].items()
            fields[key] = (content_type, set(media["schema"]["properties"]))

    form = "application/x-www-form-urlencoded"
    assert fields == {
        ("PUT", "/my/sessions/{session_uuid}/edit"): ("application/json", {"name"}),
        ("POST", "/my/sessions/{session_uuid}/activate"): (form, {"mfa-token"}),
        ("POST", "/my/datasets/{dataset_id}/delete-permanently"): (form, {"confirm"}),
        ("POST", "/my/datasets/{dataset_uuid}/private_link/new"): (
            form,
            {"expires_date", "purpose", "whom", "anonymize_link"},
        ),
    }


def test_only_the_2fa_routes_do_not_document_the_token():
    without = {path for (_, path), op in _documented_operations().items() if "security" not in op}
    assert without == {"/my/sessions/{session_uuid}/activate"}
