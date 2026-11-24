"""Tests for what the admin routes do that the e2e tests cannot see.

The e2e tests cannot see e-mails, requests to DataCite, the cache, the log
lines or what is sent to the database, and cannot make a database call fail.
Their admin account may not recalculate statistics, and their seed datasets
have a single version and no embargo. These tests cover those cases on the
new stack only, with a fake database. The log lines matter: for admin
actions, the log is the only record of who did what.

The expected values come from legacy: they are the AS-IS contract, so only
change them when the contract changes. The one exception is the logger name:
the lines name djehuty.views.admin, not legacy's djehuty.web.wsgi.
"""

import logging
from datetime import datetime
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from djehuty.application import create_app
from djehuty.services import datacite
from djehuty.utils import convenience
from djehuty.views import admin
from djehuty.web.config import config

# ui.py adds this level at start-up. Without it, audit lines are WARNING lines.
convenience.add_logging_level("AUDIT", logging.INFO + 6)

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


class _Cache:
    def __init__(self, calls):
        self.calls = calls

    def invalidate_all(self):
        self.calls.append(("cache.invalidate_all",))

    def invalidate_by_prefix(self, prefix):
        self.calls.append(("cache.invalidate_by_prefix", prefix))


class _FakeDB:
    """Records the calls that change something. The options make a call fail
    or return other data."""

    def __init__(
        self,
        dataset_rows=(),
        update_ok=True,
        quota_record=QUOTA_RECORD,
        containers=(),
        merge_ok=True,
        items=(),
        doi_saved_ok=True,
        sessions_ok=True,
        statistics_ok=True,
        versions=(),
        files=None,
        embargo_ok=True,
        removal_fails_on=None,
    ):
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
        self.calls = []
        self.cache = _Cache(self.calls)
        # The arguments of each datasets() call: the search sends its query there.
        self.dataset_queries = []

    def account_by_session_token(self, token):
        # The merge log line names the administrator.
        return {"uuid": ADMIN_UUID} if token == ADMIN else None

    def may_administer(self, token, account=None):
        return token == ADMIN

    def may_review_quotas(self, token, account=None):
        return token == ADMIN

    def may_recalculate_statistics(self, token, account=None):
        return token == ADMIN

    def may_receive_email_notifications(self, email_address):
        return True

    def datasets(self, **kwargs):
        self.dataset_queries.append(kwargs)
        rows = [dict(row) for row in self.dataset_rows]
        if "dataset_uuid" in kwargs:
            rows = [row for row in rows if row["uuid"] == kwargs["dataset_uuid"]]
        return rows

    def dataset_versions(self, **kwargs):
        return [dict(version) for version in self.versions]

    def dataset_files(self, **kwargs):
        if not kwargs.get("private_view"):
            return []  # the versions are under embargo
        dataset_uuid = kwargs["dataset_uri"].split(":", 1)[1]
        return [dict(file) for file in self.files.get(dataset_uuid, [])]

    def admin_update_embargo(self, dataset_uuid, new_embargo_until_date):
        self.calls.append(("admin_update_embargo", dataset_uuid, new_embargo_until_date))
        return self.embargo_ok

    def admin_remove_files_from_version(
        self, container_uuid, dataset_uuid, file_uuids, admin_account_uuid, owner_account_uuid=None
    ):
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

    def update_quota_request(self, quota_request_uuid, status=None):
        self.calls.append(("update_quota_request", quota_request_uuid, status))
        return self.update_ok

    def quota_requests(self, **kwargs):
        return [] if self.quota_record is None else [dict(self.quota_record)]

    def account_by_uuid(self, account_uuid):
        return {"uuid": account_uuid} if account_uuid in (FROM_UUID, TO_UUID) else None

    def containers_for_account_merge(self, account_uuid):
        return [dict(container) for container in self.containers]

    def merge_account_ownership(self, from_uuid, to_uuid):
        self.calls.append(("merge_account_ownership", from_uuid, to_uuid))
        return self.merge_ok

    def missing_dois(self):
        return [dict(item) for item in self.items]

    def update_doi_after_publishing(self, item_uuid, item_type, doi):
        self.calls.append(("update_doi_after_publishing", item_uuid, item_type, doi))
        return self.doi_saved_ok

    def delete_sessions_older_than(self, date, name):
        self.calls.append(("delete_sessions_older_than", date, name))
        return self.sessions_ok

    def update_view_and_download_counts(self):
        self.calls.append(("update_view_and_download_counts",))
        return self.statistics_ok

    def delete_all_sessions(self):
        self.calls.append(("delete_all_sessions",))

    def __getattr__(self, name):
        # Everything else the page context asks for.
        return lambda *args, **kwargs: []


class _Outbox:
    """Records the e-mails instead of sending them."""

    def __init__(self):
        self.sent = []

    def is_properly_configured(self):
        return True

    def send_email(self, recipient, subject, plaintext, html):
        self.sent.append((recipient, subject))
        return True


@pytest.fixture(autouse=True)
def capture_info_lines(caplog):
    caplog.set_level(logging.INFO)


@pytest.fixture
def outbox(monkeypatch):
    outbox = _Outbox()
    monkeypatch.setattr(config, "email_interface", outbox)
    return outbox


@pytest.fixture
def datacite_updates(monkeypatch):
    """Replaces the DataCite update. Records each call, and fails for the
    containers in ``failing``."""
    updates = SimpleNamespace(calls=[], failing=set())

    def _update(db, item_id, version=None, item_type="dataset", from_draft=True, doi=None):
        updates.calls.append((item_id, item_type, version, from_draft, doi))
        return item_id not in updates.failing

    monkeypatch.setattr(datacite, "update_item_doi", _update)
    monkeypatch.setattr(config, "datacite_prefix", "10.5074")
    return updates


def _get(db, path):
    client = TestClient(create_app(db), follow_redirects=False)
    return client.get(path, headers={"Cookie": f"djehuty_session={ADMIN}"})


def _post_json(db, path, body):
    client = TestClient(create_app(db), follow_redirects=False)
    return client.post(path, json=body, headers={"Cookie": f"djehuty_session={ADMIN}"})


def _put_json(db, path, body):
    client = TestClient(create_app(db), follow_redirects=False)
    return client.put(path, json=body, headers={"Cookie": f"djehuty_session={ADMIN}"})


def _log_lines(caplog):
    """The lines the admin routes write, as (level, message). Lines from the
    services they call, such as the e-mail service, are left out."""
    return [
        (record.levelname, record.getMessage())
        for record in caplog.records
        if record.name.startswith("djehuty.views")
    ]


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------


def test_an_unknown_report_format_is_logged(caplog):
    db = _FakeDB(dataset_rows=[{"uuid": "d1"}])
    response = _get(db, "/admin/reports/restricted_datasets?export=1&format=xml")
    assert response.status_code == 400
    assert _log_lines(caplog) == [("ERROR", "Unknown report format 'xml'.")]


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
def test_a_quota_request_is_resolved(outbox, caplog, action, status, emails):
    """Approving e-mails the requester; denying does not."""
    db = _FakeDB()
    response = _get(db, f"/admin/{action}-quota-request/{QUOTA_UUID}")
    assert response.status_code == 302
    assert db.calls == [("update_quota_request", QUOTA_UUID, status)]
    assert outbox.sent == emails
    assert _log_lines(caplog) == []


@pytest.mark.parametrize(
    "quota_record",
    [None, {"first_name": "Ada", "requested_size": 5_000_000_000}],
    ids=["no-record", "no-email"],
)
def test_an_email_that_cannot_be_prepared_is_only_logged(outbox, caplog, quota_record):
    """The request is still approved."""
    db = _FakeDB(quota_record=quota_record)
    response = _get(db, f"/admin/approve-quota-request/{QUOTA_UUID}")
    assert response.status_code == 302
    assert db.calls == [("update_quota_request", QUOTA_UUID, "approved")]
    assert outbox.sent == []
    assert _log_lines(caplog) == [
        ("ERROR", f"Unable to send e-mail for quota request {QUOTA_UUID}.")
    ]


@pytest.mark.parametrize("action", ["approve", "deny"])
def test_a_failed_quota_update_gives_500(outbox, caplog, action):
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
def test_a_merge_clears_the_cache_and_is_logged(caplog, containers, count, named):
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


def test_a_failed_merge_gives_500(caplog):
    """The cache is not cleared."""
    db = _FakeDB(containers=[{"container_uuid": "c1"}], merge_ok=False)
    response = _post_json(db, MERGE, MERGE_BODY)
    assert response.status_code == 500
    assert db.calls == [("merge_account_ownership", FROM_UUID, TO_UUID)]
    assert _log_lines(caplog) == [
        ("ERROR", f"Account merge from {FROM_UUID} to {TO_UUID} failed."),
        ("AUDIT", "Failed to merge accounts."),
    ]


# ---------------------------------------------------------------------------
# Maintenance buttons
# ---------------------------------------------------------------------------


def test_clear_cache(caplog):
    db = _FakeDB()
    assert _get(db, "/admin/maintenance/clear-cache").status_code == 204
    assert db.calls == [("cache.invalidate_all",)]
    assert _log_lines(caplog) == [("INFO", "Invalidating caches.")]


def test_nothing_to_repair(datacite_updates, caplog):
    db = _FakeDB()
    assert _get(db, REPAIR).status_code == 204
    assert datacite_updates.calls == []
    assert db.calls == []
    assert _log_lines(caplog) == []


def test_every_item_is_repaired(datacite_updates, caplog):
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


def test_an_item_datacite_refuses_is_skipped(datacite_updates, caplog):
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


def test_a_doi_that_cannot_be_saved_does_not_stop_the_repair(datacite_updates, caplog):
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


def test_website_sessions_older_than_two_days_are_removed(monkeypatch, caplog):
    class _FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 3, 4, 0, 30)

    monkeypatch.setattr(admin, "datetime", _FixedDateTime)
    db = _FakeDB()
    assert _get(db, "/admin/maintenance/remove-website-sessions").status_code == 204
    assert db.calls == [("delete_sessions_older_than", "2026-03-02", "Website login")]
    assert _log_lines(caplog) == [("INFO", "Removed website login sessions before 2026-03-02.")]


def test_a_failed_session_removal_gives_500(caplog):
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
def test_recalculate_statistics(caplog, statistics_ok, status, log_line):
    """The fake admin has both privileges, so the recount runs."""
    db = _FakeDB(statistics_ok=statistics_ok)
    assert _get(db, "/admin/maintenance/recalculate-statistics").status_code == status
    assert db.calls == [("update_view_and_download_counts",)]
    assert _log_lines(caplog) == [log_line]


def test_clear_sessions(caplog):
    """Logs everyone out, the administrator too."""
    db = _FakeDB()
    assert _get(db, "/admin/maintenance/clear-sessions").status_code == 302
    assert db.calls == [("delete_all_sessions",)]
    assert _log_lines(caplog) == [("INFO", "Invalidating sessions.")]


# ---------------------------------------------------------------------------
# Update published dataset: the search, embargos and removing files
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
def test_the_search_query(body, search_query, raw_text):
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


def test_the_remove_files_lookups_with_several_versions():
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
def test_the_embargo_update_always_gives_204(embargo_ok):
    """The result of the database call is not checked, as in legacy."""
    db = _FakeDB(embargo_ok=embargo_ok)
    response = _put_json(
        db,
        f"{UPDATE}/embargos/update",
        {"dataset_uuid": VERSION_2, "embargo_until_date": "2030-01-01"},
    )
    assert response.status_code == 204
    assert db.calls == [("admin_update_embargo", VERSION_2, "2030-01-01")]


@pytest.mark.parametrize("owner", [None, OWNER_UUID])
def test_files_are_removed(caplog, owner):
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


def test_a_removal_looks_up_the_version_in_its_container():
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
def test_a_partial_removal_gives_500_and_an_audit_line(caplog, fails_on, removed, named):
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
    # The log names the admin module, as for the other admin lines.
    assert [r.name for r in caplog.records if r.levelname == "AUDIT"] == ["djehuty.views.admin"]
