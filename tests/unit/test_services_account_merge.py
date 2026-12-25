"""Unit tests for djehuty.services.account_merge."""

import logging
from typing import Any, cast

import pytest

from djehuty.services import account_merge
from djehuty.services.account_merge import MergeFailedError, MergeRefusedError
from djehuty.web.database import SparqlInterface

_Record = dict[str, Any]

ADMIN_UUID = "99999999-9999-4999-8999-999999999999"
UNKNOWN_UUID = "00000000-0000-4000-8000-000000000000"
# The preview shows only the UUID, the e-mail address and the names.
FROM: _Record = {
    "uuid": "11111111-1111-4111-8111-111111111111",
    "email": "from@example.org",
    "first_name": "Ada",
    "last_name": "Lovelace",
    "quota": 5,
}
# Without names: the preview shows None for them.
TO: _Record = {"uuid": "22222222-2222-4222-8222-222222222222", "email": "to@example.org"}
# One container without a UUID: the log line leaves it out.
CONTAINERS: list[_Record] = [{"container_uuid": "c1"}, {"title": "No UUID"}]


class _FakeCache:
    def __init__(self, calls: list[tuple[object, ...]]) -> None:
        self.calls = calls

    def invalidate_all(self) -> None:
        self.calls.append(("cache.invalidate_all",))


class _FakeDB:
    """Stores nothing; ``calls`` lists what was asked for, in order."""

    def __init__(self, containers: list[_Record] = CONTAINERS, merge_ok: bool = True) -> None:
        self.calls: list[tuple[object, ...]] = []
        self.cache = _FakeCache(self.calls)
        self.containers = containers
        self.merge_ok = merge_ok

    def account_by_email(self, email: str) -> _Record | None:
        self.calls.append(("account_by_email", email))
        return next((a for a in (FROM, TO) if a["email"] == email), None)

    def account_by_uuid(self, account_uuid: str) -> _Record | None:
        self.calls.append(("account_by_uuid", account_uuid))
        return next((a for a in (FROM, TO) if a["uuid"] == account_uuid), None)

    def containers_for_account_merge(self, account_uuid: str) -> list[_Record]:
        self.calls.append(("containers_for_account_merge", account_uuid))
        return self.containers

    def merge_account_ownership(self, from_account_uuid: str, to_account_uuid: str) -> bool:
        self.calls.append(("merge_account_ownership", from_account_uuid, to_account_uuid))
        return self.merge_ok


def _as_database(db: _FakeDB) -> SparqlInterface:
    """The fake, typed as the database it stands in for."""
    return cast(SparqlInterface, db)


# ---------------------------------------------------------------------------
# Preview
# ---------------------------------------------------------------------------


def test_the_preview_shows_both_accounts_and_what_would_move() -> None:
    """The e-mail addresses are looked up without the spaces around them."""
    db = _FakeDB()
    preview = account_merge.preview_merge(_as_database(db), f"  {FROM['email']} ", TO["email"])
    assert preview == {
        "from_account": {
            "uuid": FROM["uuid"],
            "email": FROM["email"],
            "first_name": "Ada",
            "last_name": "Lovelace",
        },
        "to_account": {
            "uuid": TO["uuid"],
            "email": TO["email"],
            "first_name": None,
            "last_name": None,
        },
        "containers": CONTAINERS,
    }
    assert db.calls == [
        ("account_by_email", FROM["email"]),
        ("account_by_email", TO["email"]),
        ("containers_for_account_merge", FROM["uuid"]),
    ]


@pytest.mark.parametrize(
    "from_email, to_email, message, looked_up",
    [
        (None, None, "Source account: E-mail address is required.", []),
        ("   ", TO["email"], "Source account: E-mail address is required.", []),
        (5, TO["email"], "Source account: E-mail address is required.", []),
        (
            " nobody@example.org",
            TO["email"],
            "Source account: No account found for ' nobody@example.org'.",
            ["nobody@example.org"],
        ),
        (FROM["email"], None, "Target account: E-mail address is required.", [FROM["email"]]),
        (
            FROM["email"],
            "nobody@example.org",
            "Target account: No account found for 'nobody@example.org'.",
            [FROM["email"], "nobody@example.org"],
        ),
        (
            FROM["email"],
            FROM["email"],
            "Source and target accounts are the same.",
            [FROM["email"], FROM["email"]],
        ),
    ],
    ids=["none", "blank-from", "number-from", "unknown-from", "no-to", "unknown-to", "same"],
)
def test_the_preview_refuses(
    from_email: object, to_email: object, message: str, looked_up: list[str]
) -> None:
    """The source account is checked first. The message quotes the e-mail
    address as it was sent, with its spaces."""
    db = _FakeDB()
    with pytest.raises(MergeRefusedError) as refusal:
        account_merge.preview_merge(_as_database(db), from_email, to_email)
    assert str(refusal.value) == message
    assert db.calls == [("account_by_email", email) for email in looked_up]


# ---------------------------------------------------------------------------
# Merge
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "containers, named",
    [(CONTAINERS, "c1"), ([], "(none)")],
    ids=["moved", "nothing-moved"],
)
def test_a_merge_moves_the_containers_and_clears_the_cache(
    caplog: pytest.LogCaptureFixture, containers: list[_Record], named: str
) -> None:
    """The log line names the administrator and the moved containers. A
    container without a UUID is counted, but not named."""
    db = _FakeDB(containers=containers)
    with caplog.at_level(logging.INFO, logger=account_merge.__name__):
        moved = account_merge.merge_accounts(_as_database(db), FROM["uuid"], TO["uuid"], ADMIN_UUID)
    assert moved == len(containers)
    assert db.calls == [
        ("account_by_uuid", FROM["uuid"]),
        ("account_by_uuid", TO["uuid"]),
        ("containers_for_account_merge", FROM["uuid"]),
        ("merge_account_ownership", FROM["uuid"], TO["uuid"]),
        ("cache.invalidate_all",),
    ]
    assert caplog.record_tuples == [
        (
            account_merge.__name__,
            logging.INFO,
            f"Admin {ADMIN_UUID} merged {len(containers)} containers from account "
            f"{FROM['uuid']} to account {TO['uuid']}. Moved containers: {named}.",
        )
    ]


@pytest.mark.parametrize(
    "from_uuid, to_uuid, message, looked_up",
    [
        ("x", "y", "Invalid source account UUID.", False),
        (None, TO["uuid"], "Invalid source account UUID.", False),
        (FROM["uuid"], "y", "Invalid target account UUID.", False),
        (FROM["uuid"], FROM["uuid"], "Source and target accounts are the same.", False),
        (UNKNOWN_UUID, UNKNOWN_UUID[:-1] + "1", "Source account does not exist.", True),
        (FROM["uuid"], UNKNOWN_UUID, "Target account does not exist.", True),
    ],
    ids=[
        "invalid-both",
        "no-from",
        "invalid-to",
        "same",
        "unknown-both",
        "unknown-to",
    ],
)
def test_a_merge_is_refused_without_changes(
    caplog: pytest.LogCaptureFixture,
    from_uuid: object,
    to_uuid: object,
    message: str,
    looked_up: bool,
) -> None:
    """The source account is checked first. Both accounts are looked up
    before either is checked, as legacy does."""
    db = _FakeDB()
    with caplog.at_level(logging.INFO, logger=account_merge.__name__):
        with pytest.raises(MergeRefusedError) as refusal:
            account_merge.merge_accounts(_as_database(db), from_uuid, to_uuid, ADMIN_UUID)
    assert str(refusal.value) == message
    lookups = [("account_by_uuid", from_uuid), ("account_by_uuid", to_uuid)]
    assert db.calls == (lookups if looked_up else [])
    assert caplog.record_tuples == []


def test_a_merge_the_database_did_not_store_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    """The cache is not cleared."""
    db = _FakeDB(merge_ok=False)
    with caplog.at_level(logging.INFO, logger=account_merge.__name__):
        with pytest.raises(MergeFailedError):
            account_merge.merge_accounts(_as_database(db), FROM["uuid"], TO["uuid"], ADMIN_UUID)
    assert db.calls[-1] == ("merge_account_ownership", FROM["uuid"], TO["uuid"])
    assert ("cache.invalidate_all",) not in db.calls
    assert caplog.record_tuples == [
        (
            account_merge.__name__,
            logging.ERROR,
            f"Account merge from {FROM['uuid']} to {TO['uuid']} failed.",
        )
    ]
