"""The admin actions on the new stack answer and act like legacy.

Covers the quota approve and deny links, the account merge, and
impersonation. Each request goes to the legacy WSGI app
(djehuty.web.wsgi.WebServer) and to the new app, each with its own fake
database, and the two are compared: the answer, the database calls, the
e-mails sent and the log lines. Delete this file when legacy is removed.
"""

import json
import logging
import re

import pytest
from fastapi.testclient import TestClient
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Response

from djehuty.application import create_app
from djehuty.utils import convenience
from djehuty.web.config import config
from djehuty.web.wsgi import WebServer

convenience.add_logging_level("ACCESS", logging.INFO + 5)
convenience.add_logging_level("AUDIT", logging.INFO + 6)

ADMIN, QUOTA_REVIEWER, DEPOSITOR = "admin-token", "quota-token", "depositor-token"
TOKENS = [None, DEPOSITOR, QUOTA_REVIEWER, ADMIN]
ACCEPTS = [None, "text/html", "application/json"]
OTHER_METHODS = ["GET", "HEAD", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE"]

FROM = {
    "uuid": "11111111-1111-4111-8111-111111111111",
    "email": "from@example.org",
    "first_name": "From",
    "last_name": "Account",
}
TO = {
    "uuid": "22222222-2222-4222-8222-222222222222",
    "email": "to@example.org",
    "first_name": "To",
}
ACCOUNTS = [FROM, TO]
UNKNOWN_UUID = "33333333-3333-4333-8333-333333333333"
QUOTA_UUID = "44444444-4444-4444-8444-444444444444"
QUOTA_RECORD = {"email": "ada@example.org", "first_name": "Ada", "requested_size": 5_000_000_000}
# One container without a UUID: the merge log line leaves it out.
CONTAINERS = [{"container_uuid": "c1", "title": "First"}, {"title": "No UUID"}]


class _Cache:
    def __init__(self, calls):
        self.calls = calls

    def invalidate_all(self):
        self.calls.append(("cache.invalidate_all",))


class _FakeDB:
    """Records every call that reads or changes what the actions work on."""

    def __init__(self):
        self.reset()

    def reset(self, update_ok=True, merge_ok=True, quota_record=QUOTA_RECORD):
        self.calls = []
        self.cache = _Cache(self.calls)
        self.update_ok = update_ok
        self.merge_ok = merge_ok
        self.quota_record = quota_record

    def account_by_session_token(self, token):
        if token not in (ADMIN, QUOTA_REVIEWER, DEPOSITOR):
            return None
        return {"uuid": f"{token}-uuid", "first_name": token, "last_name": "User"}

    def may_administer(self, token, account=None):
        return token == ADMIN

    def may_impersonate(self, token, account=None):
        return token == ADMIN

    def may_review_quotas(self, token, account=None):
        return token in (ADMIN, QUOTA_REVIEWER)

    def may_receive_email_notifications(self, email_address):
        return True

    def update_quota_request(self, quota_request_uuid, status=None):
        self.calls.append(("update_quota_request", quota_request_uuid, status))
        return self.update_ok

    def quota_requests(self, **kwargs):
        self.calls.append(("quota_requests", kwargs))
        return [] if self.quota_record is None else [dict(self.quota_record)]

    def account_by_email(self, email):
        self.calls.append(("account_by_email", email))
        return next((dict(a) for a in ACCOUNTS if a["email"] == email), None)

    def account_by_uuid(self, account_uuid):
        self.calls.append(("account_by_uuid", account_uuid))
        return next((dict(a) for a in ACCOUNTS if a["uuid"] == account_uuid), None)

    def containers_for_account_merge(self, account_uuid):
        self.calls.append(("containers_for_account_merge", account_uuid))
        return [dict(c) for c in CONTAINERS]

    def merge_account_ownership(self, from_uuid, to_uuid):
        self.calls.append(("merge_account_ownership", from_uuid, to_uuid))
        return self.merge_ok

    def insert_session(self, account_uuid, name=None, override_mfa=False):
        self.calls.append(("insert_session", account_uuid, name, override_mfa))
        if any(a["uuid"] == account_uuid for a in ACCOUNTS):
            return "new-session-token", None, "session-uuid"
        return None, None, None

    def __getattr__(self, name):
        # Everything else the error pages ask for.
        return lambda *args, **kwargs: []


class _Email:
    """Records the e-mails instead of sending them."""

    def __init__(self):
        self.sent = []

    def is_properly_configured(self):
        return True

    def send_email(self, recipient, subject, plaintext, html):
        self.sent.append((recipient, subject, plaintext, html))
        return True


@pytest.fixture(scope="module")
def legacy_db():
    return _FakeDB()


@pytest.fixture(scope="module")
def new_db():
    return _FakeDB()


@pytest.fixture(scope="module")
def legacy(legacy_db):
    server = WebServer()
    server.db = legacy_db
    return server


@pytest.fixture(scope="module")
def new(new_db):
    # Legacy crashes for an unknown account; see the 500 instead of the error.
    # Compare the redirects themselves, not the pages they lead to.
    client = TestClient(create_app(new_db), raise_server_exceptions=False, follow_redirects=False)
    # httpx sends "Accept: */*" by default; send Accept only when a test sets it.
    del client.headers["accept"]
    return client


@pytest.fixture(autouse=True)
def site_name(monkeypatch):
    """The site name is empty in unit tests; give the Server header a value to check."""
    monkeypatch.setattr(config, "site_name", "Test Repository")


@pytest.fixture
def emails(legacy, monkeypatch):
    """Legacy sends through its own EmailInterface, the new stack through config."""
    legacy_email, new_email = _Email(), _Email()
    monkeypatch.setattr(legacy, "email", legacy_email)
    monkeypatch.setattr(config, "email_interface", new_email)
    return legacy_email, new_email


def _headers(token=None, accept=None, content_type=None):
    headers = {}
    if token is not None:
        headers["Cookie"] = f"djehuty_session={token}"
    if accept is not None:
        headers["Accept"] = accept
    if content_type is not None:
        headers["Content-Type"] = content_type
    return headers


def _without_nonce(body: bytes) -> bytes:
    """Every page gets a new random nonce; blank out every copy."""
    match = re.search(rb"'nonce-([0-9a-f]+)'", body)
    return body.replace(match.group(1), b"NONCE") if match else body


def _log_lines(caplog):
    """djehuty's log lines, without the ACCESS line legacy writes for every request."""
    return [
        (record.levelname, record.getMessage())
        for record in caplog.records
        if record.name.startswith("djehuty") and record.levelname != "ACCESS"
    ]


@pytest.fixture
def compare(legacy, new, legacy_db, new_db, emails, caplog):
    """Send one request to both stacks and check that they did the same."""
    caplog.set_level(logging.INFO)

    def _compare(method, path, body=b"", db_options=None, **headers):
        sent = _headers(**headers)
        for db in (legacy_db, new_db):
            db.reset(**(db_options or {}))

        caplog.clear()
        environ = EnvironBuilder(path=path, method=method, headers=sent, data=body).get_environ()
        old = Response.from_app(legacy, environ)
        old_log = _log_lines(caplog)

        caplog.clear()
        response = new.request(method, path, headers=sent, content=body)
        new.cookies.clear()
        new_log = _log_lines(caplog)

        assert response.status_code == old.status_code
        assert response.headers.get("location") == old.headers.get("Location")
        assert response.headers.get_list("set-cookie") == old.headers.getlist("Set-Cookie")
        assert response.headers.get("server") == old.headers.get("Server")
        if old.status_code == 302:
            # Werkzeug's redirect() adds a short HTML page; RedirectResponse
            # has no body and no Content-Type, as in the review port.
            assert response.content == b""
            assert "content-type" not in response.headers
        else:
            assert _without_nonce(response.content) == _without_nonce(old.get_data())
            assert response.headers.get("content-type") == old.headers.get("Content-Type")

        assert new_db.calls == legacy_db.calls
        legacy_email, new_email = emails
        assert new_email.sent == legacy_email.sent
        assert new_log == old_log
        return response

    return _compare


# ---------------------------------------------------------------------------
# Quota requests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("action", ["approve", "deny"])
@pytest.mark.parametrize("quota_uuid", [QUOTA_UUID, "not-a-uuid"])
@pytest.mark.parametrize("token", TOKENS)
@pytest.mark.parametrize("accept", ACCEPTS)
def test_quota_request(compare, action, quota_uuid, token, accept):
    """Approve sends an e-mail and deny does not; both redirect."""
    compare("GET", f"/admin/{action}-quota-request/{quota_uuid}", token=token, accept=accept)


def test_approving_sends_one_email(compare, emails):
    """A check that the comparison above really compares e-mails."""
    compare("GET", f"/admin/approve-quota-request/{QUOTA_UUID}", token=QUOTA_REVIEWER)
    assert [email[:2] for email in emails[1].sent] == [
        ("ada@example.org", "Quota request approved")
    ]


@pytest.mark.parametrize("action", ["approve", "deny"])
@pytest.mark.parametrize("method", OTHER_METHODS + ["POST"])
def test_quota_request_answers_every_method(compare, action, method):
    compare(method, f"/admin/{action}-quota-request/{QUOTA_UUID}", token=ADMIN)


@pytest.mark.parametrize("action", ["approve", "deny"])
@pytest.mark.parametrize("accept", ACCEPTS)
def test_a_failed_quota_update_gives_500(compare, action, accept):
    compare(
        "GET",
        f"/admin/{action}-quota-request/{QUOTA_UUID}",
        db_options={"update_ok": False},
        token=ADMIN,
        accept=accept,
    )


@pytest.mark.parametrize(
    "quota_record",
    [None, {"first_name": "Ada", "requested_size": 5_000_000_000}],
    ids=["no-record", "no-email"],
)
def test_an_email_that_cannot_be_prepared_is_logged(compare, quota_record):
    """IndexError and KeyError are logged, and the approval still redirects."""
    compare(
        "GET",
        f"/admin/approve-quota-request/{QUOTA_UUID}",
        db_options={"quota_record": quota_record},
        token=ADMIN,
    )


# ---------------------------------------------------------------------------
# Merging accounts
# ---------------------------------------------------------------------------

MERGE = ["/admin/users/merge/preview", "/admin/users/merge/execute"]
JSON = "application/json"


def _json(value) -> bytes:
    return json.dumps(value).encode("utf-8")


@pytest.mark.parametrize("path", MERGE)
@pytest.mark.parametrize("method", OTHER_METHODS)
@pytest.mark.parametrize("token", [None, ADMIN])
def test_merge_checks_the_method_first(compare, path, method, token):
    compare(method, path, token=token, accept="application/json")


@pytest.mark.parametrize("path", MERGE)
@pytest.mark.parametrize("token", [None, DEPOSITOR, QUOTA_REVIEWER])
@pytest.mark.parametrize("accept", ACCEPTS)
@pytest.mark.parametrize(
    "body, content_type",
    [(_json({}), JSON), (b"{", JSON), (_json({}), "text/plain")],
    ids=["valid", "malformed", "text-plain"],
)
def test_merge_refuses_non_administrators(compare, path, token, accept, body, content_type):
    """The privilege is checked before the body is read: always 403."""
    compare("POST", path, body, token=token, accept=accept, content_type=content_type)


@pytest.mark.parametrize("path", MERGE)
@pytest.mark.parametrize(
    "body, content_type",
    [
        (b"{", JSON),
        (b"", JSON),
        (_json({}), "text/plain"),
        (b"", None),
        (_json({"from_email": FROM["email"]}), "application/vnd.api+json"),
    ],
    ids=["malformed", "empty", "text-plain", "no-content-type", "api-json"],
)
@pytest.mark.parametrize("accept", ACCEPTS)
def test_merge_reads_the_body_like_werkzeug(compare, path, body, content_type, accept):
    """Malformed JSON gives "Invalid JSON body."; no JSON Content-Type gives
    Werkzeug's 415 page; an application/...+json type counts as JSON."""
    compare("POST", path, body, token=ADMIN, accept=accept, content_type=content_type)


PREVIEW_BODIES = {
    "found": {"from_email": FROM["email"], "to_email": TO["email"]},
    "spaces": {"from_email": f"  {FROM['email']} ", "to_email": TO["email"]},
    "no-from": {"to_email": TO["email"]},
    "blank-from": {"from_email": "   ", "to_email": TO["email"]},
    "number-from": {"from_email": 5, "to_email": TO["email"]},
    "unknown-from": {"from_email": "nobody@example.org", "to_email": TO["email"]},
    "unknown-to": {"from_email": FROM["email"], "to_email": "nobody@example.org"},
    "same": {"from_email": FROM["email"], "to_email": FROM["email"]},
    "list": [],
    "null": None,
}


@pytest.mark.parametrize("body", PREVIEW_BODIES.values(), ids=PREVIEW_BODIES.keys())
@pytest.mark.parametrize("accept", ACCEPTS)
def test_merge_preview(compare, body, accept):
    compare("POST", MERGE[0], _json(body), token=ADMIN, accept=accept, content_type=JSON)


EXECUTE_BODIES = {
    "merged": {"from_account_uuid": FROM["uuid"], "to_account_uuid": TO["uuid"]},
    "invalid-from": {"from_account_uuid": "x", "to_account_uuid": TO["uuid"]},
    "invalid-to": {"from_account_uuid": FROM["uuid"], "to_account_uuid": "x"},
    "same": {"from_account_uuid": FROM["uuid"], "to_account_uuid": FROM["uuid"]},
    "unknown-from": {"from_account_uuid": UNKNOWN_UUID, "to_account_uuid": TO["uuid"]},
    "unknown-to": {"from_account_uuid": FROM["uuid"], "to_account_uuid": UNKNOWN_UUID},
    "list": [],
    "null": None,
}


@pytest.mark.parametrize("body", EXECUTE_BODIES.values(), ids=EXECUTE_BODIES.keys())
@pytest.mark.parametrize("accept", ACCEPTS)
def test_merge_execute(compare, body, accept):
    """A merge clears the cache and logs the moved containers."""
    compare("POST", MERGE[1], _json(body), token=ADMIN, accept=accept, content_type=JSON)


@pytest.mark.parametrize("accept", ACCEPTS)
def test_a_failed_merge_gives_500(compare, accept):
    compare(
        "POST",
        MERGE[1],
        _json(EXECUTE_BODIES["merged"]),
        db_options={"merge_ok": False},
        token=ADMIN,
        accept=accept,
        content_type=JSON,
    )


def test_a_merge_clears_the_cache_and_logs(compare, new_db, caplog):
    """A check that the comparison above really compares calls and log lines."""
    compare("POST", MERGE[1], _json(EXECUTE_BODIES["merged"]), token=ADMIN, content_type=JSON)
    assert new_db.calls[-1] == ("cache.invalidate_all",)
    assert (
        "Admin admin-token-uuid merged 2 containers from account "
        f"{FROM['uuid']} to account {TO['uuid']}. Moved containers: c1."
    ) in caplog.messages


# ---------------------------------------------------------------------------
# Impersonation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("account_uuid", [TO["uuid"], "not-a-uuid"])
@pytest.mark.parametrize("token", TOKENS)
@pytest.mark.parametrize("accept", ACCEPTS + ["", "*/*"])
def test_impersonate(compare, account_uuid, token, accept):
    """The order of the checks, and the three cookies."""
    compare("GET", f"/admin/impersonate/{account_uuid}", token=token, accept=accept)


@pytest.mark.parametrize("method", OTHER_METHODS + ["POST"])
def test_impersonate_answers_every_method(compare, method):
    compare(method, f"/admin/impersonate/{TO['uuid']}", token=ADMIN)


def test_impersonation_cookies_are_secure_in_production(compare, monkeypatch):
    monkeypatch.setattr(config, "in_production", True)
    response = compare("GET", f"/admin/impersonate/{TO['uuid']}", token=ADMIN)
    assert response.headers.get_list("set-cookie") == [
        "impersonator_djehuty_session=admin-token; Secure; Path=/",
        "redirect_to=/admin/users; Secure; Path=/",
        "djehuty_session=new-session-token; Secure; Path=/",
    ]


def test_impersonating_an_unknown_account_crashes(legacy, new, legacy_db, new_db):
    """insert_session returns no token, and setting the cookie raises
    TypeError. Legacy's error reaches the server, which answers 500; the new
    stack answers 500 itself. No cookies either way."""
    path = f"/admin/impersonate/{UNKNOWN_UUID}"
    headers = _headers(token=ADMIN)
    for db in (legacy_db, new_db):
        db.reset()

    environ = EnvironBuilder(path=path, headers=headers).get_environ()
    with pytest.raises(TypeError):
        Response.from_app(legacy, environ)

    response = new.get(path, headers=headers)
    new.cookies.clear()
    assert response.status_code == 500
    assert response.headers.get_list("set-cookie") == []
    assert (
        new_db.calls == legacy_db.calls == [("insert_session", UNKNOWN_UUID, "Impersonation", True)]
    )
