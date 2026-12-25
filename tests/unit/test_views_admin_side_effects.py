"""Tests for what the admin routes do that the e2e tests cannot see.

The e2e tests cannot see e-mails, requests to DataCite, the cache, the log
lines or what is sent to the database, and cannot make a database call fail.
Their admin account may not recalculate statistics, their server has the
second login step turned off, and their seed datasets have a single version
and no embargo. These tests cover those cases on the new stack only, with a
fake database. The log lines matter: for admin actions, the log is the only
record of who did what.

The expected values come from legacy: they are the AS-IS contract, so only
change them when the contract changes. The one exception is the logger name:
the lines name djehuty.views.admin, or the service in djehuty.services that
does the work, not legacy's djehuty.web.wsgi.
"""

import logging
from collections.abc import Callable, Sequence
from datetime import datetime, tzinfo
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from httpx import Response

from djehuty.application import create_app
from djehuty.services import datacite
from djehuty.utils import convenience
from djehuty.views import admin
from djehuty.web.config import config

# ui.py adds this level at start-up. Without it, audit lines are WARNING lines.
convenience.add_logging_level("AUDIT", logging.INFO + 6)

# A database record, and a call the fake database records.
_Record = dict[str, Any]
_Call = tuple[Any, ...]

ADMIN = "admin-token"
ADMIN_UUID = "admin-uuid"
FROM_UUID = "11111111-1111-4111-8111-111111111111"
TO_UUID = "22222222-2222-4222-8222-222222222222"
QUOTA_UUID = "44444444-4444-4444-8444-444444444444"
QUOTA_RECORD = {"email": "ada@example.org", "first_name": "Ada", "requested_size": 5_000_000_000}
MERGE = "/admin/users/merge/execute"
MERGE_BODY = {"from_account_uuid": FROM_UUID, "to_account_uuid": TO_UUID}
REPAIR = "/admin/maintenance/repair-doi-registrations"
ITEMS = [
    {"container_uuid": "c1", "uuid": "d1", "item_type": "dataset", "version": 2},
    {"container_uuid": "c2", "uuid": "k1", "item_type": "collection", "version": 1},
]

UPDATE = "/admin/update-published-dataset"
CONTAINER_UUID = "77777777-7777-4777-8777-777777777777"
OWNER_UUID = "55555555-5555-4555-8555-555555555555"
# A dataset with three published versions, under embargo: the database only
# gives their files with private_view. File A is in every version, B only in
# version 1 and C only in version 2. C has no name.
VERSION_1 = "88888888-8888-4888-8888-888888888881"
VERSION_2 = "88888888-8888-4888-8888-888888888882"
VERSION_3 = "88888888-8888-4888-8888-888888888883"
VERSIONS = [  # newest first, as dataset_versions returns them
    {"uuid": VERSION_3, "version": 3},
    {"uuid": VERSION_2, "version": 2},
    {"uuid": VERSION_1, "version": 1},
]
VERSION_RECORDS = [
    {"uuid": VERSION_3, "doi": "10.5074/d.v3"},
    {"uuid": VERSION_2, "doi": "10.5074/d.v2"},
    {"uuid": VERSION_1, "doi": "10.5074/d.v1"},
]
FILE_A = {"uuid": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa", "name": "a.csv"}
FILE_B = {"uuid": "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb", "name": "b.csv"}
FILE_C = {"uuid": "cccccccc-cccc-4ccc-8ccc-cccccccccccc", "name": ""}
VERSION_FILES = {VERSION_1: [FILE_A, FILE_B], VERSION_2: [FILE_A, FILE_C], VERSION_3: [FILE_A]}
# Remove file A from version 2.
REMOVAL = {
    "container_uuid": CONTAINER_UUID,
    "dataset_uuid": VERSION_2,
    "confirm_doi": "10.5074/d.v2",
    "expected_doi": "10.5074/d.v2",
    "file_uuids": [FILE_A["uuid"]],
}
# Change the licence of the latest version (3) from CC BY to CC0. The
# container has a DOI of its own, so DataCite gets two records: the container
# DOI first, then the version DOI.
CC_BY = "https://creativecommons.org/licenses/by/4.0/"
CC0 = "https://creativecommons.org/publicdomain/zero/1.0/"
CONTAINER_DOI = "10.5074/d"
LATEST_RECORD = {
    "uuid": VERSION_3,
    "version": 3,
    "container_doi": CONTAINER_DOI,
    "license_url": CC_BY,
}
LICENSE_CHANGE = {
    "container_uuid": CONTAINER_UUID,
    "dataset_uuid": VERSION_3,
    "new_license_url": CC0,
    "owner_account_uuid": OWNER_UUID,
}
# The calls to datacite.update_item_doi for the two records.
SEND_CONTAINER_DOI = ("update_item_doi", CONTAINER_UUID, "dataset", None, False, CONTAINER_DOI)
SEND_VERSION_DOI = ("update_item_doi", CONTAINER_UUID, "dataset", 3, False, None)
# Retract version 1. The two DOIs only have to be the same: the dataset is not
# looked up.
RETRACT = f"{UPDATE}/retract/execute"
RETRACTION = {
    "container_uuid": CONTAINER_UUID,
    "dataset_uuid": VERSION_1,
    "confirm_doi": "10.5074/d.v1",
    "expected_doi": "10.5074/d.v1",
}
ONLY_VERSION_1 = [{"uuid": VERSION_1, "version": 1}]


class _Cache:
    def __init__(self, calls: list[_Call]) -> None:
        self.calls = calls

    def invalidate_all(self) -> None:
        self.calls.append(("cache.invalidate_all",))

    def invalidate_by_prefix(self, prefix: str) -> None:
        self.calls.append(("cache.invalidate_by_prefix", prefix))


class _FakeDB:
    """Records the calls that change something. The options make a call fail
    or return other data."""

    def __init__(
        self,
        dataset_rows: Sequence[_Record] = (),
        update_ok: bool = True,
        quota_record: _Record | None = QUOTA_RECORD,
        containers: Sequence[_Record] = (),
        merge_ok: bool = True,
        items: Sequence[_Record] = (),
        doi_saved_ok: bool = True,
        sessions_ok: bool = True,
        statistics_ok: bool = True,
        versions: Sequence[_Record] = (),
        files: dict[str, list[_Record]] | None = None,
        embargo_ok: bool = True,
        removal_fails_on: str | None = None,
        license_write_ok: bool = True,
        license_undo_ok: bool = True,
        retract_ok: bool = True,
    ) -> None:
        self.dataset_rows = dataset_rows
        self.update_ok = update_ok
        self.quota_record = quota_record
        self.containers = containers
        self.merge_ok = merge_ok
        self.items = items
        self.doi_saved_ok = doi_saved_ok
        self.sessions_ok = sessions_ok
        self.statistics_ok = statistics_ok
        self.versions = versions
        self.files = files or {}
        self.embargo_ok = embargo_ok
        # The file the removal stops at, as admin_remove_files_from_version
        # does when the database refuses one.
        self.removal_fails_on = removal_fails_on
        # The result of the first admin_update_license call (the new licence),
        # and of the next one (the undo).
        self.license_write_ok = license_write_ok
        self.license_undo_ok = license_undo_ok
        self.retract_ok = retract_ok
        self.calls: list[_Call] = []
        self.cache = _Cache(self.calls)
        # The arguments of each datasets() call: the search sends its query there.
        self.dataset_queries: list[dict[str, Any]] = []
        # The arguments of each dataset_versions() call.
        self.version_queries: list[dict[str, Any]] = []

    def account_by_session_token(self, token: str | None) -> _Record | None:
        # The merge log line names the administrator.
        return {"uuid": ADMIN_UUID} if token == ADMIN else None

    def may_administer(self, token: str | None, account: _Record | None = None) -> bool:
        return token == ADMIN

    def may_review_quotas(self, token: str | None, account: _Record | None = None) -> bool:
        return token == ADMIN

    def may_recalculate_statistics(self, token: str | None, account: _Record | None = None) -> bool:
        return token == ADMIN

    def may_impersonate(self, token: str | None, account: _Record | None = None) -> bool:
        return token == ADMIN

    def may_receive_email_notifications(self, email_address: str) -> bool:
        return True

    def datasets(self, **kwargs: Any) -> list[_Record]:
        self.dataset_queries.append(kwargs)
        rows = [dict(row) for row in self.dataset_rows]
        if "dataset_uuid" in kwargs:
            rows = [row for row in rows if row["uuid"] == kwargs["dataset_uuid"]]
        return rows

    def dataset_versions(self, **kwargs: Any) -> list[_Record]:
        self.version_queries.append(kwargs)
        return [dict(version) for version in self.versions]

    def dataset_files(self, **kwargs: Any) -> list[_Record]:
        if not kwargs.get("private_view"):
            return []  # the versions are under embargo
        dataset_uuid = kwargs["dataset_uri"].split(":", 1)[1]
        return [dict(file) for file in self.files.get(dataset_uuid, [])]

    def admin_update_embargo(self, dataset_uuid: str, new_embargo_until_date: str) -> bool:
        self.calls.append(("admin_update_embargo", dataset_uuid, new_embargo_until_date))
        return self.embargo_ok

    def licenses(self) -> list[_Record]:
        return [{"url": CC_BY}, {"url": CC0}]

    def admin_update_license(
        self,
        container_uuid: str,
        dataset_uuid: str,
        new_license_url: str | None,
        admin_uuid: str | None,
        owner_account_uuid: str | None = None,
    ) -> bool:
        is_undo = any(call[0] == "admin_update_license" for call in self.calls)
        self.calls.append(
            (
                "admin_update_license",
                container_uuid,
                dataset_uuid,
                new_license_url,
                admin_uuid,
                owner_account_uuid,
            )
        )
        return self.license_undo_ok if is_undo else self.license_write_ok

    def admin_remove_files_from_version(
        self,
        container_uuid: str,
        dataset_uuid: str,
        file_uuids: list[str],
        admin_account_uuid: str | None,
        owner_account_uuid: str | None = None,
    ) -> tuple[int, str | None]:
        self.calls.append(
            (
                "admin_remove_files_from_version",
                container_uuid,
                dataset_uuid,
                file_uuids,
                admin_account_uuid,
                owner_account_uuid,
            )
        )
        if self.removal_fails_on in file_uuids:
            return file_uuids.index(self.removal_fails_on), self.removal_fails_on
        return len(file_uuids), None

    def admin_retract_dataset(
        self,
        container_uuid: str,
        dataset_uuid: str,
        admin_account_uuid: str | None,
        owner_account_uuid: str | None = None,
    ) -> bool:
        self.calls.append(
            (
                "admin_retract_dataset",
                container_uuid,
                dataset_uuid,
                admin_account_uuid,
                owner_account_uuid,
            )
        )
        return self.retract_ok

    def update_quota_request(self, quota_request_uuid: str, status: str | None = None) -> bool:
        self.calls.append(("update_quota_request", quota_request_uuid, status))
        return self.update_ok

    def quota_requests(self, **kwargs: Any) -> list[_Record]:
        return [] if self.quota_record is None else [dict(self.quota_record)]

    def account_by_uuid(self, account_uuid: str) -> _Record | None:
        return {"uuid": account_uuid} if account_uuid in (FROM_UUID, TO_UUID) else None

    def containers_for_account_merge(self, account_uuid: str) -> list[_Record]:
        return [dict(container) for container in self.containers]

    def merge_account_ownership(self, from_uuid: str, to_uuid: str) -> bool:
        self.calls.append(("merge_account_ownership", from_uuid, to_uuid))
        return self.merge_ok

    def missing_dois(self) -> list[_Record]:
        return [dict(item) for item in self.items]

    def update_doi_after_publishing(self, item_uuid: str, item_type: str, doi: str) -> bool:
        self.calls.append(("update_doi_after_publishing", item_uuid, item_type, doi))
        return self.doi_saved_ok

    def delete_sessions_older_than(self, date: str, name: str) -> bool:
        self.calls.append(("delete_sessions_older_than", date, name))
        return self.sessions_ok

    def update_view_and_download_counts(self) -> bool:
        self.calls.append(("update_view_and_download_counts",))
        return self.statistics_ok

    def delete_all_sessions(self) -> None:
        self.calls.append(("delete_all_sessions",))

    def insert_session(
        self,
        account_uuid: str,
        name: str | None = None,
        token: str | None = None,
        editable: bool = False,
        override_mfa: bool = False,
    ) -> tuple[str, None, str]:
        options = {"name": name, "token": token, "editable": editable, "override_mfa": override_mfa}
        self.calls.append(("insert_session", account_uuid, options))
        return "impersonation-token", None, "session-uuid"

    def __getattr__(self, name: str) -> Callable[..., list[Any]]:
        # Everything else the page context asks for.
        return lambda *args, **kwargs: []


class _Outbox:
    """Records the e-mails instead of sending them."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []
        # The text and HTML of each e-mail, in the same order as sent.
        self.bodies: list[tuple[str, str]] = []

    def is_properly_configured(self) -> bool:
        return True

    def send_email(self, recipient: str, subject: str, plaintext: str, html: str) -> bool:
        self.sent.append((recipient, subject))
        self.bodies.append((plaintext, html))
        return True


@pytest.fixture(autouse=True)
def capture_info_lines(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)


@pytest.fixture
def outbox(monkeypatch: pytest.MonkeyPatch) -> _Outbox:
    outbox = _Outbox()
    monkeypatch.setattr(config, "email_interface", outbox)
    return outbox


@pytest.fixture
def datacite_updates(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Replaces the DataCite update. Records each call, and fails for the
    containers in ``failing``."""
    updates = SimpleNamespace(calls=[], failing=set())

    def _update(
        db: object,
        item_id: str,
        version: int | None = None,
        item_type: str = "dataset",
        from_draft: bool = True,
        doi: str | None = None,
    ) -> bool:
        updates.calls.append((item_id, item_type, version, from_draft, doi))
        return item_id not in updates.failing

    monkeypatch.setattr(datacite, "update_item_doi", _update)
    monkeypatch.setattr(config, "datacite_prefix", "10.5074")
    return updates


@pytest.fixture
def license_datacite(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Replaces the DataCite update for the licence tests, in production.
    Each call is added to the fake database's calls, so a test sees the order
    of the licence writes and the DataCite updates. DataCite refuses the
    calls whose number is in ``refused`` (1 is the first call)."""
    updates = SimpleNamespace(refused=set())

    def _update(
        db: _FakeDB,
        item_id: str,
        version: int | None = None,
        item_type: str = "dataset",
        from_draft: bool = True,
        doi: str | None = None,
    ) -> bool:
        db.calls.append(("update_item_doi", item_id, item_type, version, from_draft, doi))
        number = sum(1 for call in db.calls if call[0] == "update_item_doi")
        return number not in updates.refused

    monkeypatch.setattr(datacite, "update_item_doi", _update)
    monkeypatch.setattr(config, "in_production", True)
    monkeypatch.setattr(config, "in_preproduction", False)
    return updates


def _license_write(url: str | None, owner: str | None = OWNER_UUID) -> _Call:
    """The admin_update_license call that writes URL."""
    return ("admin_update_license", CONTAINER_UUID, VERSION_3, url, ADMIN_UUID, owner)


def _get(db: _FakeDB, path: str) -> Response:
    client = TestClient(create_app(db), follow_redirects=False)
    return client.get(path, headers={"Cookie": f"djehuty_session={ADMIN}"})


def _post_json(db: _FakeDB, path: str, body: dict[str, Any]) -> Response:
    client = TestClient(create_app(db), follow_redirects=False)
    return client.post(path, json=body, headers={"Cookie": f"djehuty_session={ADMIN}"})


def _put_json(db: _FakeDB, path: str, body: dict[str, Any]) -> Response:
    client = TestClient(create_app(db), follow_redirects=False)
    return client.put(path, json=body, headers={"Cookie": f"djehuty_session={ADMIN}"})


_ADMIN_LOGGERS = (
    "djehuty.views",
    "djehuty.services.quotas",
    "djehuty.services.account_merge",
    "djehuty.services.published_datasets",
    "djehuty.services.doi_repair",
    "djehuty.services.reports",
)


def _log_lines(caplog: pytest.LogCaptureFixture) -> list[tuple[str, str]]:
    """The lines the admin routes write, as (level, message)."""
    return [
        (record.levelname, record.getMessage())
        for record in caplog.records
        if record.name.startswith(_ADMIN_LOGGERS)
    ]


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------


def test_an_unknown_report_format_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    db = _FakeDB(dataset_rows=[{"uuid": "d1"}])
    response = _get(db, "/admin/reports/restricted_datasets?export=1&format=xml")
    assert response.status_code == 400
    assert _log_lines(caplog) == [("ERROR", "Unknown report format 'xml'.")]
    assert [r.name for r in caplog.records if r.levelname == "ERROR"] == [
        "djehuty.services.reports"
    ]


# ---------------------------------------------------------------------------
# Quota requests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "action, status, emails",
    [
        ("approve", "approved", [("ada@example.org", "Quota request approved")]),
        ("deny", "denied", []),
    ],
)
def test_a_quota_request_is_resolved(
    outbox: _Outbox,
    caplog: pytest.LogCaptureFixture,
    action: str,
    status: str,
    emails: list[tuple[str, str]],
) -> None:
    """Approving e-mails the requester; denying does not."""
    db = _FakeDB()
    response = _get(db, f"/admin/{action}-quota-request/{QUOTA_UUID}")
    assert response.status_code == 302
    assert db.calls == [("update_quota_request", QUOTA_UUID, status)]
    assert outbox.sent == emails
    assert _log_lines(caplog) == []


def test_the_approval_email(outbox: _Outbox, monkeypatch: pytest.MonkeyPatch) -> None:
    """The quota_approved template, with the requester's first name, the
    requested size in gigabytes, and where to ask questions."""
    monkeypatch.setattr(config, "base_url", "https://data.example.org")
    monkeypatch.setattr(config, "support_email_address", "support@example.org")
    db = _FakeDB()
    assert _get(db, f"/admin/approve-quota-request/{QUOTA_UUID}").status_code == 302
    [(text, html)] = outbox.bodies
    for body in (text, html):
        assert "Dear Ada," in body
        assert "Your quota request of 5 gigabytes has been approved" in body
        assert "support@example.org" in body
        assert "https://data.example.org/feedback" in body


@pytest.mark.parametrize(
    "quota_record",
    [None, {"first_name": "Ada", "requested_size": 5_000_000_000}],
    ids=["no-record", "no-email"],
)
def test_an_email_that_cannot_be_prepared_is_only_logged(
    outbox: _Outbox,
    caplog: pytest.LogCaptureFixture,
    quota_record: dict[str, str | int] | None,
) -> None:
    """The request is still approved."""
    db = _FakeDB(quota_record=quota_record)
    response = _get(db, f"/admin/approve-quota-request/{QUOTA_UUID}")
    assert response.status_code == 302
    assert db.calls == [("update_quota_request", QUOTA_UUID, "approved")]
    assert outbox.sent == []
    assert _log_lines(caplog) == [
        ("ERROR", f"Unable to send e-mail for quota request {QUOTA_UUID}.")
    ]
    assert [r.name for r in caplog.records if r.levelname == "ERROR"] == ["djehuty.services.quotas"]


@pytest.mark.parametrize("action", ["approve", "deny"])
def test_a_failed_quota_update_gives_500(
    outbox: _Outbox, caplog: pytest.LogCaptureFixture, action: str
) -> None:
    """No e-mail is sent."""
    db = _FakeDB(update_ok=False)
    response = _get(db, f"/admin/{action}-quota-request/{QUOTA_UUID}")
    assert response.status_code == 500
    assert outbox.sent == []
    assert _log_lines(caplog) == [("AUDIT", "An unexpected error has occurred (HTTP 500).")]


# ---------------------------------------------------------------------------
# Merging accounts
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "containers, count, named",
    [
        ([{"container_uuid": "c1"}, {"title": "No UUID"}], 2, "c1"),
        ([], 0, "(none)"),
    ],
    ids=["moved", "nothing-moved"],
)
def test_a_merge_clears_the_cache_and_is_logged(
    caplog: pytest.LogCaptureFixture, containers: list[_Record], count: int, named: str
) -> None:
    """The log line names the administrator and the moved containers. A
    container without a UUID is counted, but not named."""
    db = _FakeDB(containers=containers)
    response = _post_json(db, MERGE, MERGE_BODY)
    assert response.status_code == 200
    assert response.json() == {
        "moved_containers": count,
        "from_account_uuid": FROM_UUID,
        "to_account_uuid": TO_UUID,
    }
    assert db.calls == [("merge_account_ownership", FROM_UUID, TO_UUID), ("cache.invalidate_all",)]
    assert _log_lines(caplog) == [
        (
            "INFO",
            f"Admin {ADMIN_UUID} merged {count} containers from account {FROM_UUID} "
            f"to account {TO_UUID}. Moved containers: {named}.",
        )
    ]
    assert [r.name for r in caplog.records if r.name.startswith(_ADMIN_LOGGERS)] == [
        "djehuty.services.account_merge"
    ]


def test_a_failed_merge_gives_500(caplog: pytest.LogCaptureFixture) -> None:
    """The cache is not cleared."""
    db = _FakeDB(containers=[{"container_uuid": "c1"}], merge_ok=False)
    response = _post_json(db, MERGE, MERGE_BODY)
    assert response.status_code == 500
    assert db.calls == [("merge_account_ownership", FROM_UUID, TO_UUID)]
    assert _log_lines(caplog) == [
        ("ERROR", f"Account merge from {FROM_UUID} to {TO_UUID} failed."),
        ("AUDIT", "Failed to merge accounts."),
    ]
    assert [r.name for r in caplog.records if r.levelname == "ERROR"] == [
        "djehuty.services.account_merge"
    ]


# ---------------------------------------------------------------------------
# Impersonation
# ---------------------------------------------------------------------------


def test_impersonation_starts_a_session_without_a_second_login_step(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The new session skips the second login step of accounts that have one
    (override_mfa). The e2e server turns the second login step off
    (disable-2fa), so the e2e tests cannot see this; they check the rest of
    the session."""
    db = _FakeDB()
    assert _get(db, f"/admin/impersonate/{TO_UUID}").status_code == 302
    options = {"name": "Impersonation", "token": None, "editable": False, "override_mfa": True}
    assert db.calls == [("insert_session", TO_UUID, options)]
    assert _log_lines(caplog) == []


# ---------------------------------------------------------------------------
# Maintenance buttons
# ---------------------------------------------------------------------------


def test_clear_cache(caplog: pytest.LogCaptureFixture) -> None:
    db = _FakeDB()
    assert _get(db, "/admin/maintenance/clear-cache").status_code == 204
    assert db.calls == [("cache.invalidate_all",)]
    assert _log_lines(caplog) == [("INFO", "Invalidating caches.")]


def test_nothing_to_repair(
    datacite_updates: SimpleNamespace, caplog: pytest.LogCaptureFixture
) -> None:
    db = _FakeDB()
    assert _get(db, REPAIR).status_code == 204
    assert datacite_updates.calls == []
    assert db.calls == []
    assert _log_lines(caplog) == []


def test_every_item_is_repaired(
    datacite_updates: SimpleNamespace, caplog: pytest.LogCaptureFixture
) -> None:
    """Each item: the published metadata to DataCite, the DOI saved, its
    cache cleared. Then the datasets and collections caches."""
    db = _FakeDB(items=ITEMS)
    assert _get(db, REPAIR).status_code == 204
    assert datacite_updates.calls == [
        ("c1", "dataset", 2, False, None),
        ("c2", "collection", 1, False, None),
    ]
    assert db.calls == [
        ("update_doi_after_publishing", "d1", "dataset", "10.5074/c1.v2"),
        ("cache.invalidate_by_prefix", "datasets_d1"),
        ("update_doi_after_publishing", "k1", "collection", "10.5074/c2.v1"),
        ("cache.invalidate_by_prefix", "collections_k1"),
        ("cache.invalidate_by_prefix", "datasets"),
        ("cache.invalidate_by_prefix", "collections"),
    ]
    assert _log_lines(caplog) == [("INFO", "Repairing 2 missing DOI registrations.")]
    assert [r.name for r in caplog.records if r.name.startswith(_ADMIN_LOGGERS)] == [
        "djehuty.services.doi_repair"
    ]


def test_an_item_datacite_refuses_is_skipped(
    datacite_updates: SimpleNamespace, caplog: pytest.LogCaptureFixture
) -> None:
    """The other items are still repaired, but the answer is 500 and the
    datasets and collections caches are kept."""
    datacite_updates.failing.add("c1")
    db = _FakeDB(items=ITEMS)
    assert _get(db, REPAIR).status_code == 500
    assert db.calls == [
        ("update_doi_after_publishing", "k1", "collection", "10.5074/c2.v1"),
        ("cache.invalidate_by_prefix", "collections_k1"),
    ]
    assert _log_lines(caplog) == [
        ("INFO", "Repairing 2 missing DOI registrations."),
        ("ERROR", "Registering DOI for publication of c1 failed."),
        ("AUDIT", "An unexpected error has occurred (HTTP 500)."),
    ]


def test_a_doi_that_cannot_be_saved_does_not_stop_the_repair(
    datacite_updates: SimpleNamespace, caplog: pytest.LogCaptureFixture
) -> None:
    """The failure is only logged: each item's cache and the datasets and
    collections caches are still cleared, and the answer is still 204."""
    db = _FakeDB(items=ITEMS, doi_saved_ok=False)
    assert _get(db, REPAIR).status_code == 204
    assert db.calls == [
        ("update_doi_after_publishing", "d1", "dataset", "10.5074/c1.v2"),
        ("cache.invalidate_by_prefix", "datasets_d1"),
        ("update_doi_after_publishing", "k1", "collection", "10.5074/c2.v1"),
        ("cache.invalidate_by_prefix", "collections_k1"),
        ("cache.invalidate_by_prefix", "datasets"),
        ("cache.invalidate_by_prefix", "collections"),
    ]
    assert _log_lines(caplog) == [
        ("INFO", "Repairing 2 missing DOI registrations."),
        ("ERROR", "Updating the DOI '10.5074/c1.v2' in the database failed for d1."),
        ("ERROR", "Updating the DOI '10.5074/c2.v1' in the database failed for k1."),
    ]


def test_website_sessions_older_than_two_days_are_removed(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    class _FixedDateTime(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> "_FixedDateTime":
            return cls(2026, 3, 4, 0, 30)

    monkeypatch.setattr(admin, "datetime", _FixedDateTime)
    db = _FakeDB()
    assert _get(db, "/admin/maintenance/remove-website-sessions").status_code == 204
    assert db.calls == [("delete_sessions_older_than", "2026-03-02", "Website login")]
    assert _log_lines(caplog) == [("INFO", "Removed website login sessions before 2026-03-02.")]


def test_a_failed_session_removal_gives_500(caplog: pytest.LogCaptureFixture) -> None:
    db = _FakeDB(sessions_ok=False)
    assert _get(db, "/admin/maintenance/remove-website-sessions").status_code == 500
    assert _log_lines(caplog) == [("AUDIT", "Failed to remove website login sessions.")]


@pytest.mark.parametrize(
    "statistics_ok, status, log_line",
    [
        (True, 204, ("INFO", "Recalculated statistics.")),
        (False, 500, ("AUDIT", "Failed to recalculate statistics.")),
    ],
)
def test_recalculate_statistics(
    caplog: pytest.LogCaptureFixture, statistics_ok: bool, status: int, log_line: tuple[str, str]
) -> None:
    """The fake admin has both privileges, so the recount runs."""
    db = _FakeDB(statistics_ok=statistics_ok)
    assert _get(db, "/admin/maintenance/recalculate-statistics").status_code == status
    assert db.calls == [("update_view_and_download_counts",)]
    assert _log_lines(caplog) == [log_line]


def test_clear_sessions(caplog: pytest.LogCaptureFixture) -> None:
    """Logs everyone out, the administrator too."""
    db = _FakeDB()
    assert _get(db, "/admin/maintenance/clear-sessions").status_code == 302
    assert db.calls == [("delete_all_sessions",)]
    assert _log_lines(caplog) == [("INFO", "Invalidating sessions.")]


# ---------------------------------------------------------------------------
# Update published dataset: the search, embargos, licences, retracting and
# removing files
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "body, search_query, raw_text",
    [
        (
            {"search_for": '"exact phrase" title'},
            {"operator": "AND", "search_for": ["exact phrase", "title"], "scope": ["title"]},
            '"exact phrase" title',
        ),
        (
            {"search_for": "<strong>bold</strong> title"},
            {
                "operator": "AND",
                "search_for": ["<strong>bold</strong>", "title"],
                "scope": ["title"],
            },
            "bold title",
        ),
        ({}, None, None),
    ],
    ids=["phrase", "html", "no-search"],
)
def test_the_search_query(
    body: dict[str, str], search_query: dict[str, Any] | None, raw_text: str | None
) -> None:
    """Each word is a search term, and so is a quoted phrase. Only titles are
    searched, in the latest published versions, at most 50 results. The raw
    text has no HTML."""
    db = _FakeDB()
    assert _post_json(db, f"{UPDATE}/search", body).status_code == 200
    assert db.dataset_queries == [
        {
            "search_for": search_query,
            "search_for_raw": raw_text,
            "is_latest": True,
            "is_published": True,
            "limit": 50,
        }
    ]


def test_the_remove_files_lookups_with_several_versions() -> None:
    """Only the newest version is the latest. A file that is also in other
    versions lists them in order: removing it here leaves it there."""
    db = _FakeDB(dataset_rows=VERSION_RECORDS, versions=VERSIONS, files=VERSION_FILES)
    response = _post_json(db, f"{UPDATE}/remove-files/versions", {"container_uuid": CONTAINER_UUID})
    assert [
        (version["version"], version["doi"], version["file_count"], version["is_latest"])
        for version in response.json()
    ] == [
        (3, "10.5074/d.v3", 1, True),
        (2, "10.5074/d.v2", 2, False),
        (1, "10.5074/d.v1", 2, False),
    ]

    response = _post_json(
        db,
        f"{UPDATE}/remove-files/files",
        {"container_uuid": CONTAINER_UUID, "dataset_uuid": VERSION_1},
    )
    assert [(file["name"], file["also_in_versions"]) for file in response.json()] == [
        ("a.csv", [2, 3]),
        ("b.csv", []),
    ]


@pytest.mark.parametrize("embargo_ok", [True, False])
def test_the_embargo_update_always_gives_204(embargo_ok: bool) -> None:
    """The result of the database call is not checked, as in legacy."""
    db = _FakeDB(embargo_ok=embargo_ok)
    response = _put_json(
        db,
        f"{UPDATE}/embargos/update",
        {"dataset_uuid": VERSION_2, "embargo_until_date": "2030-01-01"},
    )
    assert response.status_code == 204
    assert db.calls == [("admin_update_embargo", VERSION_2, "2030-01-01")]


@pytest.mark.usefixtures("license_datacite")
def test_a_licence_change_looks_up_the_latest_version_in_its_container() -> None:
    """The database only changes the latest published version, so the lookup
    asks for that version. It is not read from the cache."""
    db = _FakeDB(dataset_rows=[LATEST_RECORD])
    assert _put_json(db, f"{UPDATE}/license/update", LICENSE_CHANGE).status_code == 204
    assert db.dataset_queries == [
        {
            "dataset_uuid": VERSION_3,
            "container_uuid": CONTAINER_UUID,
            "is_published": True,
            "is_latest": True,
            "use_cache": False,
            "limit": 1,
        }
    ]


@pytest.mark.usefixtures("license_datacite")
@pytest.mark.parametrize(
    "record, sent",
    [
        (LATEST_RECORD, [SEND_CONTAINER_DOI, SEND_VERSION_DOI]),
        ({**LATEST_RECORD, "container_doi": None}, [SEND_VERSION_DOI]),
    ],
    ids=["container-doi", "no-container-doi"],
)
@pytest.mark.parametrize("owner", [OWNER_UUID, None], ids=["owner", "no-owner"])
def test_a_licence_change_updates_the_doi_records(
    caplog: pytest.LogCaptureFixture, record: _Record, sent: list[_Call], owner: str | None
) -> None:
    """In production, the licence is written, then both DOI records are
    updated from the published version: the container DOI first, because the
    approval e-mail cites it. A dataset without a container DOI only has the
    version DOI. The database is told who made the change and whose dataset
    it is (None when the request names no owner)."""
    body = {key: value for key, value in LICENSE_CHANGE.items() if key != "owner_account_uuid"}
    if owner is not None:
        body["owner_account_uuid"] = owner
    db = _FakeDB(dataset_rows=[record])
    assert _put_json(db, f"{UPDATE}/license/update", body).status_code == 204
    assert db.calls == [_license_write(CC0, owner), *sent]
    assert _log_lines(caplog) == []


@pytest.mark.usefixtures("license_datacite")
@pytest.mark.parametrize(
    "in_production, in_preproduction",
    [(False, False), (True, True)],
    ids=["development", "preproduction"],
)
def test_a_licence_change_outside_production_only_changes_the_database(
    monkeypatch: pytest.MonkeyPatch, in_production: bool, in_preproduction: bool
) -> None:
    monkeypatch.setattr(config, "in_production", in_production)
    monkeypatch.setattr(config, "in_preproduction", in_preproduction)
    db = _FakeDB(dataset_rows=[LATEST_RECORD])
    assert _put_json(db, f"{UPDATE}/license/update", LICENSE_CHANGE).status_code == 204
    assert db.calls == [_license_write(CC0)]


@pytest.mark.usefixtures("license_datacite")
def test_a_licence_change_of_an_unknown_version_changes_nothing() -> None:
    """The version is looked up before anything is written."""
    db = _FakeDB(dataset_rows=[])
    assert _put_json(db, f"{UPDATE}/license/update", LICENSE_CHANGE).status_code == 404
    assert db.calls == []


@pytest.mark.usefixtures("license_datacite")
def test_a_failed_licence_write_sends_nothing_to_datacite(caplog: pytest.LogCaptureFixture) -> None:
    db = _FakeDB(dataset_rows=[LATEST_RECORD], license_write_ok=False)
    assert _put_json(db, f"{UPDATE}/license/update", LICENSE_CHANGE).status_code == 500
    assert db.calls == [_license_write(CC0)]
    assert _log_lines(caplog) == [("AUDIT", "An unexpected error has occurred (HTTP 500).")]


@pytest.mark.parametrize(
    "record, refused, calls, failed_name",
    [
        # Nothing was accepted, so nothing is sent again.
        (
            LATEST_RECORD,
            {1},
            [_license_write(CC0), SEND_CONTAINER_DOI, _license_write(CC_BY)],
            CONTAINER_DOI,
        ),
        # The container record was accepted, so it is sent again after the
        # undo, to state the previous licence.
        (
            LATEST_RECORD,
            {2},
            [
                _license_write(CC0),
                SEND_CONTAINER_DOI,
                SEND_VERSION_DOI,
                _license_write(CC_BY),
                SEND_CONTAINER_DOI,
            ],
            "version 3",
        ),
        # The dataset had no licence: the undo writes None, which clears it.
        (
            {**LATEST_RECORD, "license_url": None},
            {2},
            [
                _license_write(CC0),
                SEND_CONTAINER_DOI,
                SEND_VERSION_DOI,
                _license_write(None),
                SEND_CONTAINER_DOI,
            ],
            "version 3",
        ),
    ],
    ids=["container-refused", "version-refused", "no-previous-licence"],
)
def test_a_refused_doi_record_undoes_the_licence_change(
    license_datacite: SimpleNamespace,
    caplog: pytest.LogCaptureFixture,
    record: _Record,
    refused: set[int],
    calls: list[_Call],
    failed_name: str,
) -> None:
    """The previous licence is written back before the accepted records are
    sent again, so they are built from it. The answer is 502 and the audit
    line names the record DataCite refused."""
    license_datacite.refused = refused
    db = _FakeDB(dataset_rows=[record])
    response = _put_json(db, f"{UPDATE}/license/update", LICENSE_CHANGE)
    assert response.status_code == 502
    assert response.json() == {
        "message": (
            "The DOI record could not be updated, so nothing was changed. Please try again later."
        ),
        "code": "DoiUpdateFailed",
    }
    assert db.calls == calls
    assert _log_lines(caplog) == [
        (
            "ERROR",
            f"Updating DOI record {failed_name} failed; reverting the licence change for "
            f"{VERSION_3}.",
        ),
        (
            "AUDIT",
            f"Undid the licence change for {VERSION_3} because DOI record {failed_name} "
            "could not be updated.",
        ),
    ]
    assert [r.name for r in caplog.records if r.levelname == "AUDIT"] == [
        "djehuty.services.published_datasets"
    ]


@pytest.mark.parametrize(
    "refused, undo_ok, calls, failed_name, audit_line",
    [
        # Rare (DataCite goes down partway): it refuses the version record,
        # then the container record when it is sent again. The container
        # record keeps the new licence.
        (
            {2, 3},
            True,
            [
                _license_write(CC0),
                SEND_CONTAINER_DOI,
                SEND_VERSION_DOI,
                _license_write(CC_BY),
                SEND_CONTAINER_DOI,
            ],
            "version 3",
            f"The licence for {VERSION_3} was reverted, but DOI record {CONTAINER_DOI} still "
            "states the new licence; they are now out of step.",
        ),
        # The database cannot write the previous licence back: the database
        # keeps the new licence.
        (
            {1},
            False,
            [_license_write(CC0), SEND_CONTAINER_DOI, _license_write(CC_BY)],
            CONTAINER_DOI,
            f"Reverting the licence for {VERSION_3} ALSO failed; the licence and the DOI "
            "records are now out of step.",
        ),
    ],
    ids=["resend-refused", "undo-not-written"],
)
def test_a_failed_undo_gives_500(
    license_datacite: SimpleNamespace,
    caplog: pytest.LogCaptureFixture,
    refused: set[int],
    undo_ok: bool,
    calls: list[_Call],
    failed_name: str,
    audit_line: str,
) -> None:
    """The database and DataCite now state different licences. The answer is
    500, not 502, because 502 tells the administrator nothing was changed."""
    license_datacite.refused = refused
    db = _FakeDB(dataset_rows=[LATEST_RECORD], license_undo_ok=undo_ok)
    assert _put_json(db, f"{UPDATE}/license/update", LICENSE_CHANGE).status_code == 500
    assert db.calls == calls
    assert _log_lines(caplog) == [
        (
            "ERROR",
            f"Updating DOI record {failed_name} failed; reverting the licence change for "
            f"{VERSION_3}.",
        ),
        ("AUDIT", audit_line),
    ]
    assert [r.name for r in caplog.records if r.levelname == "AUDIT"] == [
        "djehuty.services.published_datasets"
    ]


@pytest.mark.parametrize("owner", [None, OWNER_UUID])
def test_a_dataset_is_retracted(caplog: pytest.LogCaptureFixture, owner: str | None) -> None:
    """The route counts the container's published versions, then tells the
    database which administrator retracted the dataset and whose dataset it
    is (to clear that account's cache). The route logs nothing: the database
    logs the retraction itself."""
    db = _FakeDB(versions=ONLY_VERSION_1)
    body = RETRACTION if owner is None else {**RETRACTION, "owner_account_uuid": owner}
    assert _put_json(db, RETRACT, body).status_code == 204
    assert db.version_queries == [{"container_uri": f"container:{CONTAINER_UUID}"}]
    assert db.calls == [("admin_retract_dataset", CONTAINER_UUID, VERSION_1, ADMIN_UUID, owner)]
    assert _log_lines(caplog) == []


def test_a_container_without_versions_is_still_sent_to_the_database() -> None:
    """Only more than one published version stops a retraction. The database
    also gives an empty list when it cannot read the versions, so a failed
    lookup does not stop a retraction either."""
    db = _FakeDB(versions=())
    assert _put_json(db, RETRACT, RETRACTION).status_code == 204
    assert db.calls == [("admin_retract_dataset", CONTAINER_UUID, VERSION_1, ADMIN_UUID, None)]


def test_a_failed_retraction_gives_500(caplog: pytest.LogCaptureFixture) -> None:
    db = _FakeDB(versions=ONLY_VERSION_1, retract_ok=False)
    assert _put_json(db, RETRACT, RETRACTION).status_code == 500
    assert db.calls == [("admin_retract_dataset", CONTAINER_UUID, VERSION_1, ADMIN_UUID, None)]
    assert _log_lines(caplog) == [("AUDIT", "An unexpected error has occurred (HTTP 500).")]


@pytest.mark.parametrize("owner", [None, OWNER_UUID])
def test_files_are_removed(caplog: pytest.LogCaptureFixture, owner: str | None) -> None:
    """The database is told which administrator removed the files and whose
    dataset it is (to clear that account's cache). The route logs nothing:
    the database logs the removal itself."""
    db = _FakeDB(dataset_rows=VERSION_RECORDS, files=VERSION_FILES)
    body = REMOVAL if owner is None else {**REMOVAL, "owner_account_uuid": owner}
    response = _put_json(db, f"{UPDATE}/remove-files/execute", body)
    assert response.status_code == 204
    assert db.calls == [
        (
            "admin_remove_files_from_version",
            CONTAINER_UUID,
            VERSION_2,
            [FILE_A["uuid"]],
            ADMIN_UUID,
            owner,
        )
    ]
    assert _log_lines(caplog) == []


def test_a_removal_looks_up_the_version_in_its_container() -> None:
    """The version must belong to the container in the request. It is not
    read from the cache, so the DOI check sees the current DOI."""
    db = _FakeDB(dataset_rows=VERSION_RECORDS, files=VERSION_FILES)
    assert _put_json(db, f"{UPDATE}/remove-files/execute", REMOVAL).status_code == 204
    assert db.dataset_queries == [
        {
            "dataset_uuid": VERSION_2,
            "container_uuid": CONTAINER_UUID,
            "is_published": True,
            "use_cache": False,
            "limit": 1,
        }
    ]


@pytest.mark.parametrize(
    "fails_on, removed, named",
    [(FILE_A, 0, "a.csv"), (FILE_C, 1, FILE_C["uuid"])],
    ids=["named-file", "file-without-a-name"],
)
def test_a_partial_removal_gives_500_and_an_audit_line(
    caplog: pytest.LogCaptureFixture, fails_on: dict[str, str], removed: int, named: str
) -> None:
    """The removal stops at the file the database refuses. The answer and the
    audit line say how many files were removed, and name the file it stopped
    at, or give its UUID when the file has no name."""
    db = _FakeDB(
        dataset_rows=VERSION_RECORDS, files=VERSION_FILES, removal_fails_on=fails_on["uuid"]
    )
    body = {**REMOVAL, "file_uuids": [FILE_A["uuid"], FILE_C["uuid"]]}
    response = _put_json(db, f"{UPDATE}/remove-files/execute", body)
    message = (
        f"Removed {removed} of 2 file(s), then failed on {named}. The removed files "
        "are detached; the rest were left in place."
    )
    assert response.status_code == 500
    assert response.json() == {"message": message, "code": "PartialRemoval"}
    assert _log_lines(caplog) == [("AUDIT", message)]
    assert [r.name for r in caplog.records if r.levelname == "AUDIT"] == [
        "djehuty.services.published_datasets"
    ]
