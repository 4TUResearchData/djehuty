"""Unit tests for djehuty.services.quotas.

The database and the mail server are fakes, so nothing is stored or sent.
How the admin routes answer, compared with legacy, is tested in
test_views_admin_actions.py.
"""

import logging
from collections.abc import Callable
from typing import cast

import pytest

from djehuty.services import quotas
from djehuty.web.config import config
from djehuty.web.database import SparqlInterface

QUOTA_UUID = "44444444-4444-4444-8444-444444444444"
# Just under 6 GB, to show the size in the e-mail is rounded down.
RECORD: dict[str, str | int] = {
    "email": "ada@example.org",
    "first_name": "Ada",
    "requested_size": 5_999_999_999,
}


class _FakeDB:
    """Stores nothing; ``calls`` lists what was asked for, in order."""

    def __init__(
        self, update_ok: bool = True, record: dict[str, str | int] | None = RECORD
    ) -> None:
        self.calls: list[tuple[object, ...]] = []
        self.update_ok = update_ok
        self.record = record

    def update_quota_request(self, quota_request_uuid: str, status: str | None = None) -> bool:
        self.calls.append(("update_quota_request", quota_request_uuid, status))
        return self.update_ok

    def quota_requests(self, **kwargs: str | None) -> list[dict[str, str | int]]:
        self.calls.append(("quota_requests", kwargs))
        return [] if self.record is None else [dict(self.record)]

    def may_receive_email_notifications(self, email_address: str) -> bool:
        return True


def _as_database(db: _FakeDB) -> SparqlInterface:
    """The fake, typed as the database it stands in for."""
    return cast(SparqlInterface, db)


class _Email:
    """Records the e-mails instead of sending them."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []

    def is_properly_configured(self) -> bool:
        return True

    def send_email(self, recipient: str, subject: str, plaintext: str, html: str) -> bool:
        self.sent.append((recipient, subject, plaintext))
        return True


@pytest.fixture
def email(monkeypatch: pytest.MonkeyPatch) -> _Email:
    email = _Email()
    monkeypatch.setattr(config, "email_interface", email)
    monkeypatch.setattr(config, "base_url", "https://data.example.org")
    monkeypatch.setattr(config, "support_email_address", "support@example.org")
    return email


def test_approve_stores_the_approval_and_sends_an_email(email: _Email) -> None:
    db = _FakeDB()
    assert quotas.approve_quota_request(_as_database(db), QUOTA_UUID) is True
    assert db.calls == [
        ("update_quota_request", QUOTA_UUID, "approved"),
        ("quota_requests", {"quota_request_uuid": QUOTA_UUID}),
    ]
    [(recipient, subject, text)] = email.sent
    assert (recipient, subject) == ("ada@example.org", "Quota request approved")
    assert "Dear Ada," in text
    assert "5 gigabytes" in text
    assert "support@example.org" in text
    assert "https://data.example.org/feedback" in text


def test_deny_stores_the_denial_and_sends_no_email(email: _Email) -> None:
    db = _FakeDB()
    assert quotas.deny_quota_request(_as_database(db), QUOTA_UUID) is True
    assert db.calls == [("update_quota_request", QUOTA_UUID, "denied")]
    assert email.sent == []


@pytest.mark.parametrize(
    "decide",
    [quotas.approve_quota_request, quotas.deny_quota_request],
    ids=["approve", "deny"],
)
def test_a_refused_update_returns_false_and_sends_no_email(
    email: _Email, decide: Callable[[SparqlInterface, str], bool]
) -> None:
    db = _FakeDB(update_ok=False)
    assert decide(_as_database(db), QUOTA_UUID) is False
    assert [call[0] for call in db.calls] == ["update_quota_request"]
    assert email.sent == []


@pytest.mark.parametrize(
    "record",
    [None, {"first_name": "Ada", "requested_size": 5_000_000_000}],
    ids=["no-record", "no-email"],
)
def test_an_email_that_cannot_be_prepared_is_logged(
    email: _Email, caplog: pytest.LogCaptureFixture, record: dict[str, str | int] | None
) -> None:
    """The request stays approved: the approval is already stored."""
    db = _FakeDB(record=record)
    with caplog.at_level(logging.ERROR, logger=quotas.__name__):
        assert quotas.approve_quota_request(_as_database(db), QUOTA_UUID) is True
    assert email.sent == []
    assert caplog.messages == [f"Unable to send e-mail for quota request {QUOTA_UUID}."]


def test_an_email_that_is_not_sent_does_not_undo_the_approval(
    email: _Email, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(email, "send_email", lambda *args: False)
    assert quotas.approve_quota_request(_as_database(_FakeDB()), QUOTA_UUID) is True
