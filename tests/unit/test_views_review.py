"""Tests for djehuty.views.review that only use the new stack.

When a browser sends the session cookie twice, the review routes use the
first value, as legacy does, and so does the page header they render. Keep
this file when legacy is removed.
"""

from fastapi import Request
from fastapi.testclient import TestClient

from djehuty.application import create_app
from djehuty.views import review

TWO_SESSIONS = "djehuty_session=FIRST; djehuty_session=SECOND"


class _FirstIsReviewerDB:
    """Only the token "FIRST" belongs to an account: a reviewer who may
    impersonate. Every other method returns an empty list."""

    def account_by_session_token(self, token):
        if token == "FIRST":
            return {"uuid": "first-uuid", "first_name": "A", "last_name": "B"}
        return None

    def may_review(self, token, account=None):
        return token == "FIRST"

    def may_impersonate(self, token, account=None):
        return token == "FIRST"

    def __getattr__(self, name):
        return lambda *args, **kwargs: []


def _request(headers):
    """A GET request with these (name, value) headers in bytes."""
    return Request(
        {"type": "http", "method": "GET", "path": "/", "query_string": b"", "headers": headers}
    )


def test_the_reviewer_check_uses_the_first_cookie():
    request = _request([(b"cookie", TWO_SESSIONS.encode())])
    assert review.require_reviewer(request, _FirstIsReviewerDB()) == "first-uuid"


def test_the_impersonation_check_uses_the_first_cookie():
    request = _request([(b"accept", b"text/html"), (b"cookie", TWO_SESSIONS.encode())])
    assert review.require_impersonator(request, _FirstIsReviewerDB()) == ("first-uuid", "FIRST")


def test_the_overview_uses_the_first_cookie():
    """The first session is a reviewer's, so the page opens, and its header
    shows that reviewer as logged in."""
    client = TestClient(create_app(_FirstIsReviewerDB()))
    response = client.get(
        "/review/overview", headers={"Accept": "text/html", "Cookie": TWO_SESSIONS}
    )
    assert response.status_code == 200
    assert 'id="logout-button"' in response.text
