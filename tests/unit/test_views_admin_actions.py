"""The admin actions on the new stack answer and act like legacy.

Covers the quota approve and deny links, the account merge, impersonation,
/admin/sparql, the maintenance buttons, and the search, embargo, licence,
retract and remove-files routes of /admin/update-published-dataset. Each
request goes to the legacy WSGI app (djehuty.web.wsgi.WebServer) and to the
new app, each with its own fake database, and the two are compared: the
answer, the database calls, the e-mails sent, the requests to DataCite and
the log lines. Delete this file when the legacy /admin/ handlers are removed
from wsgi.py.
"""

import json
import logging
import re
from datetime import datetime
from types import SimpleNamespace

import pytest
import requests
from fastapi.testclient import TestClient
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Response

from djehuty.application import create_app
from djehuty.utils import convenience
from djehuty.views import admin
from djehuty.web import wsgi
from djehuty.web.config import config
from djehuty.web.wsgi import WebServer

convenience.add_logging_level("ACCESS", logging.INFO + 5)
convenience.add_logging_level("AUDIT", logging.INFO + 6)

ADMIN, QUOTA_REVIEWER, DEPOSITOR = "admin-token", "quota-token", "depositor-token"
# An administrator who may also recalculate the statistics, but may not
# query or impersonate.
STATS_ADMIN = "stats-admin-token"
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
# Non-ASCII and nested, to show the escaping and the indent of the answer.
QUERY_OUTPUT = [{"x": "café", "n": 1}]

# The repair button. The dataset's container has a DOI of its own, so the DOI
# sent to DataCite (10.5074/custom.v2) differs from the DOI saved in the
# database (10.5074/<container uuid>.v2), as in legacy.
DATASET_CONTAINER = "55555555-5555-4555-8555-555555555555"
COLLECTION_CONTAINER = "66666666-6666-4666-8666-666666666666"
MISSING_DOIS = [
    {
        "container_uuid": DATASET_CONTAINER,
        "uuid": "dataset-uuid",
        "item_type": "dataset",
        "version": 2,
    },
    {
        "container_uuid": COLLECTION_CONTAINER,
        "uuid": "collection-uuid",
        "item_type": "collection",
        "version": 1,
    },
]
# A published record for each container: just enough for the DataCite XML.
PUBLISHED = {
    item["container_uuid"]: {
        "uuid": item["uuid"],
        "title": f"A {item['item_type']}",
        "description": "Description",
        "version": item["version"],
        "published_date": "2024-05-01T10:00:00",
    }
    for item in MISSING_DOIS
}
CONTAINER_DOIS = {DATASET_CONTAINER: "10.5074/custom"}
COLLECTION_DOI = f"10.5074/{COLLECTION_CONTAINER}.v1"
# Nothing is published in this container, so its metadata cannot be collected.
UNKNOWN_ITEM = {
    "container_uuid": UNKNOWN_UUID,
    "uuid": "unknown-uuid",
    "item_type": "dataset",
    "version": 1,
}

# The update-published-dataset routes: a dataset with three published
# versions. File A is in every version, B only in version 1 and C only in
# version 2. C has no name, so a message about it gives its UUID instead.
UPDATED_CONTAINER = "77777777-7777-4777-8777-777777777777"
VERSION_1 = "88888888-8888-4888-8888-888888888881"
VERSION_2 = "88888888-8888-4888-8888-888888888882"
VERSION_3 = "88888888-8888-4888-8888-888888888883"
FILE_A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
FILE_B = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
FILE_C = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"
VERSION_RECORDS = {
    dataset_uuid: {
        "uuid": dataset_uuid,
        "container_uuid": UPDATED_CONTAINER,
        "account_uuid": "owner-uuid",
        "title": "Café data",
        "description": "Description",
        "doi": f"10.5074/updated.v{number}",
        "version": number,
        "published_date": f"202{number}-01-01T10:00:00",
        "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "license_name": "CC BY 4.0",
    }
    for number, dataset_uuid in [(1, VERSION_1), (2, VERSION_2), (3, VERSION_3)]
}
# The licence update changes the latest version, 3. In production it sends
# the container DOI to DataCite first, then the version DOI.
UPDATED_CONTAINER_DOI = "10.5074/updated"
LATEST_VERSION_DOI = "10.5074/updated.v3"
CC_BY = "https://creativecommons.org/licenses/by/4.0/"
CC0 = "https://creativecommons.org/publicdomain/zero/1.0/"
LICENSES = [{"url": CC_BY, "name": "CC BY 4.0"}, {"url": CC0, "name": "CC0 1.0"}]
VERSION_RECORDS[VERSION_3].update(
    is_embargoed=True,
    embargo_until_date="2030-01-01",
    embargo_type="file",
    embargo_title="Under embargo",
    embargo_reason="<p>A patent</p>",
    container_doi=UPDATED_CONTAINER_DOI,
)
# As dataset_versions returns them: newest first. The last one has no
# number, no published record and no files.
VERSIONS = [
    {"uuid": VERSION_3, "version": 3, "posted_date": "2023-01-01T10:00:00"},
    {"uuid": VERSION_2, "version": 2, "posted_date": "2022-01-01T10:00:00"},
    {"uuid": VERSION_1, "version": 1, "posted_date": "2021-01-01T10:00:00"},
    {"uuid": UNKNOWN_UUID},
]
FILES = {
    file_uuid: {
        "uuid": file_uuid,
        "name": name,
        "size": size,
        "is_link_only": is_link_only,
        "computed_md5": md5,
    }
    for file_uuid, name, size, is_link_only, md5 in [
        (FILE_A, "a.csv", 10, False, "1"),
        (FILE_B, "b.csv", 20, True, None),
        (FILE_C, "", 30, False, "3"),
    ]
}
VERSION_FILES = {VERSION_1: [FILE_A, FILE_B], VERSION_2: [FILE_A, FILE_C], VERSION_3: [FILE_A]}
# What the search finds: the dataset above, one whose versions cannot be
# looked up, and one without a container.
SEARCH_RESULTS = [
    VERSION_RECORDS[VERSION_3],
    {"uuid": "lost-uuid", "container_uuid": UNKNOWN_UUID, "title": "Lost versions"},
    {"uuid": "orphan-uuid", "title": "No container"},
]
# The retract route refuses a dataset with more than one published version.
# This container has one.
SINGLE_VERSION_CONTAINER = "99999999-9999-4999-8999-999999999999"
SINGLE_VERSION = "99999999-9999-4999-8999-999999999991"


class _Cache:
    def __init__(self, calls):
        self.calls = calls

    def invalidate_all(self):
        self.calls.append(("cache.invalidate_all",))

    def invalidate_by_prefix(self, prefix):
        self.calls.append(("cache.invalidate_by_prefix", prefix))


class _FakeDB:
    """Records every call that reads or changes what the actions work on."""

    def __init__(self):
        self.reset()

    def reset(
        self,
        update_ok=True,
        merge_ok=True,
        quota_record=QUOTA_RECORD,
        missing_dois=(),
        doi_saved_ok=True,
        sessions_ok=True,
        statistics_ok=True,
        search_results=SEARCH_RESULTS,
        embargo_ok=True,
        removal_fails_on=None,
        license_write_ok=True,
        license_undo_ok=True,
        latest_fields=None,
        retract_ok=True,
    ):
        self.calls = []
        self.cache = _Cache(self.calls)
        self.update_ok = update_ok
        self.merge_ok = merge_ok
        self.quota_record = quota_record
        self.missing = missing_dois
        self.doi_saved_ok = doi_saved_ok
        self.sessions_ok = sessions_ok
        self.statistics_ok = statistics_ok
        self.search_results = search_results
        self.embargo_ok = embargo_ok
        # The file the removal stops at, as admin_remove_files_from_version
        # does when the database refuses one.
        self.removal_fails_on = removal_fails_on
        # The result of the first admin_update_license call (the new licence),
        # and of the next one (the undo).
        self.license_write_ok = license_write_ok
        self.license_undo_ok = license_undo_ok
        # Fields to change in the record of the latest version; None removes
        # the field.
        self.latest_fields = latest_fields or {}
        # The result of admin_retract_dataset.
        self.retract_ok = retract_ok

    def _version_record(self, dataset_uuid):
        record = dict(VERSION_RECORDS[dataset_uuid])
        if dataset_uuid == VERSION_3:
            record.update(self.latest_fields)
        return {key: value for key, value in record.items() if value is not None}

    def account_by_session_token(self, token):
        if token not in (ADMIN, QUOTA_REVIEWER, DEPOSITOR, STATS_ADMIN):
            return None
        return {"uuid": f"{token}-uuid", "first_name": token, "last_name": "User"}

    def may_administer(self, token, account=None):
        return token in (ADMIN, STATS_ADMIN)

    def may_recalculate_statistics(self, token, account=None):
        # Recorded, to show it is only asked for an administrator.
        self.calls.append(("may_recalculate_statistics", token))
        return token == STATS_ADMIN

    def may_query(self, token, account=None):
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

    def run_query(self, query, session_token):
        self.calls.append(("run_query", query, session_token))
        return json.loads(json.dumps(QUERY_OUTPUT))

    def delete_all_sessions(self):
        self.calls.append(("delete_all_sessions",))

    def delete_sessions_older_than(self, date, name):
        self.calls.append(("delete_sessions_older_than", date, name))
        return self.sessions_ok

    def update_view_and_download_counts(self):
        self.calls.append(("update_view_and_download_counts",))
        return self.statistics_ok

    def missing_dois(self):
        self.calls.append(("missing_dois",))
        return [dict(item) for item in self.missing]

    def container(self, container_uuid, item_type=None, use_cache=True):
        self.calls.append(("container", container_uuid, item_type, use_cache))
        if container_uuid == UPDATED_CONTAINER:
            return {"doi": UPDATED_CONTAINER_DOI, "latest_published_version_number": 3}
        return {"doi": CONTAINER_DOIS.get(container_uuid)}

    def datasets(self, **kwargs):
        self.calls.append(("datasets", kwargs))
        if "search_for" in kwargs:
            return [dict(record) for record in self.search_results]
        if "dataset_uuid" in kwargs:
            # A version of the updated dataset, also by container when one is
            # given. With is_latest, only version 3 is found.
            dataset_uuid = kwargs["dataset_uuid"]
            container_uuid = kwargs.get("container_uuid", UPDATED_CONTAINER)
            if dataset_uuid not in VERSION_RECORDS or container_uuid != UPDATED_CONTAINER:
                return []
            if kwargs.get("is_latest") and dataset_uuid != VERSION_3:
                return []
            return [self._version_record(dataset_uuid)]
        if kwargs.get("container_uuid") == UPDATED_CONTAINER:
            # The DataCite update reads a version by its number.
            return [
                self._version_record(dataset_uuid)
                for dataset_uuid, record in VERSION_RECORDS.items()
                if record["version"] == kwargs.get("version")
            ]
        record = PUBLISHED.get(kwargs.get("container_uuid"))
        return [dict(record)] if record else []

    def licenses(self):
        self.calls.append(("licenses",))
        return [dict(row) for row in LICENSES]

    def admin_update_license(
        self, container_uuid, dataset_uuid, new_license_url, admin_uuid, owner_account_uuid=None
    ):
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

    def dataset_versions(self, **kwargs):
        self.calls.append(("dataset_versions", kwargs))
        if kwargs.get("container_uri") == f"container:{UPDATED_CONTAINER}":
            return [dict(version) for version in VERSIONS]
        if kwargs.get("container_uri") == f"container:{UNKNOWN_UUID}":
            return None
        if kwargs.get("container_uri") == f"container:{SINGLE_VERSION_CONTAINER}":
            return [{"uuid": SINGLE_VERSION, "version": 1}]
        return []

    def dataset_files(self, **kwargs):
        self.calls.append(("dataset_files", kwargs))
        dataset_uuid = kwargs["dataset_uri"].split(":", 1)[1]
        if dataset_uuid not in VERSION_FILES:
            return None
        return [dict(FILES[file_uuid]) for file_uuid in VERSION_FILES[dataset_uuid]]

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

    def admin_retract_dataset(
        self, container_uuid, dataset_uuid, admin_account_uuid, owner_account_uuid=None
    ):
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

    def collections(self, **kwargs):
        self.calls.append(("collections", kwargs))
        record = PUBLISHED.get(kwargs.get("container_uuid"))
        return [dict(record)] if record else []

    def update_doi_after_publishing(self, item_uuid, item_type, doi):
        self.calls.append(("update_doi_after_publishing", item_uuid, item_type, doi))
        return self.doi_saved_ok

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


class _DataCite:
    """Records the requests to DataCite instead of sending them."""

    def __init__(self):
        self.requests = []
        # DOI -> status code, or an exception to raise. 201 when not listed.
        # A list gives one answer per request to that DOI, then 201.
        self.answers = {}

    def put(self, url, **kwargs):
        self.requests.append((url, kwargs))
        answer = self.answers.get(url.split("/dois/", 1)[1], 201)
        if isinstance(answer, list):
            attempt = sum(1 for sent_url, _ in self.requests if sent_url == url)
            answer = answer[attempt - 1] if attempt <= len(answer) else 201
        if isinstance(answer, Exception):
            raise answer
        return SimpleNamespace(status_code=answer, text="DataCite's answer")


class _FixedDateTime(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 3, 4, 0, 30)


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


@pytest.fixture
def datacite_api(monkeypatch):
    """Both stacks call requests.put, so no test reaches the real DataCite."""
    api = _DataCite()
    monkeypatch.setattr(requests, "put", api.put)
    monkeypatch.setattr(config, "datacite_url", "https://datacite.example.org")
    monkeypatch.setattr(config, "datacite_prefix", "10.5074")
    return api


@pytest.fixture
def fixed_clock(monkeypatch):
    """The same "now" for both stacks, so the session expiry date is known."""
    monkeypatch.setattr(wsgi, "datetime", _FixedDateTime)
    monkeypatch.setattr(admin, "datetime", _FixedDateTime)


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
def compare(legacy, new, legacy_db, new_db, emails, datacite_api, caplog):
    """Send one request to both stacks and check that they did the same."""
    caplog.set_level(logging.INFO)

    def _compare(method, path, body=b"", db_options=None, **headers):
        sent = _headers(**headers)
        for db in (legacy_db, new_db):
            db.reset(**(db_options or {}))

        caplog.clear()
        datacite_api.requests.clear()
        environ = EnvironBuilder(path=path, method=method, headers=sent, data=body).get_environ()
        old = Response.from_app(legacy, environ)
        old_log = _log_lines(caplog)
        old_datacite = list(datacite_api.requests)

        caplog.clear()
        datacite_api.requests.clear()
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
        assert datacite_api.requests == old_datacite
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
@pytest.mark.parametrize("token", TOKENS + [STATS_ADMIN])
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


# ---------------------------------------------------------------------------
# SPARQL
# ---------------------------------------------------------------------------

SPARQL = "/admin/sparql"
QUERY = b'SELECT ?x WHERE { VALUES ?x { "contract-test" } }'


@pytest.mark.parametrize("method", OTHER_METHODS + ["POST"])
@pytest.mark.parametrize("token", [None, DEPOSITOR, ADMIN, STATS_ADMIN])
@pytest.mark.parametrize("accept", ACCEPTS)
def test_sparql(compare, method, token, accept):
    """The privilege first, then the method: GET shows the page (no HTML
    check), POST runs the query, every other method gives 500."""
    compare(method, SPARQL, QUERY, token=token, accept=accept)


@pytest.mark.parametrize(
    "body, content_type",
    [
        (QUERY, "application/sparql-update"),
        (b"query=SELECT", "application/x-www-form-urlencoded"),
        (b"", None),
        ('SELECT ?x WHERE { ?x ?y "é" }'.encode(), "text/plain"),
    ],
    ids=["sparql-update", "form", "empty", "non-ascii"],
)
def test_sparql_runs_the_raw_body(compare, body, content_type):
    """The whole body is the query, whatever the Content-Type: not even a
    form is parsed."""
    compare("POST", SPARQL, body, token=ADMIN, content_type=content_type)


def test_sparql_answers_with_indented_json(compare):
    """A check that the comparison above really compares the body."""
    response = compare("POST", SPARQL, QUERY, token=ADMIN)
    assert response.content == json.dumps(QUERY_OUTPUT, indent=True).encode()


def test_a_sparql_body_that_is_not_utf8_crashes(legacy, new, legacy_db, new_db):
    """decode("utf-8") raises. Legacy's error reaches the server, which
    answers 500; the new stack answers 500 itself. No query runs."""
    headers = _headers(token=ADMIN)
    for db in (legacy_db, new_db):
        db.reset()

    builder = EnvironBuilder(path=SPARQL, method="POST", headers=headers, data=b"\xff")
    with pytest.raises(UnicodeDecodeError):
        Response.from_app(legacy, builder.get_environ())

    response = new.post(SPARQL, headers=headers, content=b"\xff")
    assert response.status_code == 500
    assert new_db.calls == legacy_db.calls == []


# ---------------------------------------------------------------------------
# Maintenance buttons
# ---------------------------------------------------------------------------

MAINTENANCE = [
    "/admin/maintenance/clear-cache",
    "/admin/maintenance/clear-sessions",
    "/admin/maintenance/remove-website-sessions",
    "/admin/maintenance/recalculate-statistics",
    "/admin/maintenance/repair-doi-registrations",
]
REPAIR = "/admin/maintenance/repair-doi-registrations"


@pytest.mark.parametrize("path", MAINTENANCE)
@pytest.mark.parametrize("token", TOKENS + [STATS_ADMIN])
@pytest.mark.parametrize("accept", ACCEPTS)
def test_maintenance(compare, fixed_clock, path, token, accept):
    """Only the privilege is checked (no HTML check). Recalculating the
    statistics also needs may_recalculate_statistics."""
    compare("GET", path, token=token, accept=accept)


@pytest.mark.parametrize("path", MAINTENANCE)
@pytest.mark.parametrize("method", OTHER_METHODS + ["POST"])
def test_maintenance_answers_every_method(compare, fixed_clock, path, method):
    compare(method, path, token=STATS_ADMIN)


@pytest.mark.parametrize(
    "path, db_options",
    [
        ("/admin/maintenance/remove-website-sessions", {"sessions_ok": False}),
        ("/admin/maintenance/recalculate-statistics", {"statistics_ok": False}),
    ],
    ids=["remove-website-sessions", "recalculate-statistics"],
)
@pytest.mark.parametrize("accept", ACCEPTS)
def test_a_failed_maintenance_action_gives_500(compare, fixed_clock, path, db_options, accept):
    compare("GET", path, db_options=db_options, token=STATS_ADMIN, accept=accept)


def test_website_sessions_older_than_two_days_are_removed(compare, fixed_clock, new_db):
    """A check that the clock is fixed and the date is compared."""
    compare("GET", "/admin/maintenance/remove-website-sessions", token=ADMIN)
    assert new_db.calls == [("delete_sessions_older_than", "2026-03-02", "Website login")]


REPAIR_CASES = {
    "repaired": ({}, {}),
    "already-active": ({COLLECTION_DOI: 200}, {}),
    "refused": ({COLLECTION_DOI: 422}, {}),
    "unreachable": ({COLLECTION_DOI: requests.ConnectionError("down")}, {}),
    "no-metadata": ({}, {"missing_dois": [UNKNOWN_ITEM, *MISSING_DOIS]}),
    "not-saved": ({}, {"doi_saved_ok": False}),
}


@pytest.mark.parametrize("answers, db_options", REPAIR_CASES.values(), ids=REPAIR_CASES.keys())
@pytest.mark.parametrize("accept", ACCEPTS)
def test_repair_doi_registrations(compare, datacite_api, answers, db_options, accept):
    """DataCite's answer decides whether an item is saved; any failure gives
    500 and keeps the datasets and collections caches."""
    datacite_api.answers.update(answers)
    compare(
        "GET",
        REPAIR,
        db_options={"missing_dois": MISSING_DOIS, **db_options},
        token=ADMIN,
        accept=accept,
    )


def test_repair_sends_the_metadata_and_saves_the_doi(compare, datacite_api, new_db):
    """A check that the comparison above really compares the requests to
    DataCite and the saved DOIs."""
    compare("GET", REPAIR, db_options={"missing_dois": MISSING_DOIS}, token=ADMIN)
    assert [url for url, _ in datacite_api.requests] == [
        "https://datacite.example.org/dois/10.5074/custom.v2",
        f"https://datacite.example.org/dois/{COLLECTION_DOI}",
    ]
    saved = [call[1:] for call in new_db.calls if call[0] == "update_doi_after_publishing"]
    assert saved == [
        ("dataset-uuid", "dataset", f"10.5074/{DATASET_CONTAINER}.v2"),
        ("collection-uuid", "collection", COLLECTION_DOI),
    ]


# ---------------------------------------------------------------------------
# Update published dataset: the search, embargos, licences, retracting and
# removing files
# ---------------------------------------------------------------------------

UPDATE = "/admin/update-published-dataset"
SEARCH = f"{UPDATE}/search"
EMBARGO_UPDATE = f"{UPDATE}/embargos/update"
LICENSE_UPDATE = f"{UPDATE}/license/update"
RETRACT = f"{UPDATE}/retract/execute"
VERSIONS_LOOKUP = f"{UPDATE}/remove-files/versions"
FILES_LOOKUP = f"{UPDATE}/remove-files/files"
REMOVE_FILES = f"{UPDATE}/remove-files/execute"
# Each route with the method it answers: the lookups POST, the changes PUT.
UPDATE_ROUTES = {
    SEARCH: "POST",
    VERSIONS_LOOKUP: "POST",
    FILES_LOOKUP: "POST",
    EMBARGO_UPDATE: "PUT",
    LICENSE_UPDATE: "PUT",
    RETRACT: "PUT",
    REMOVE_FILES: "PUT",
}
# "text/html" alone gives 406 before the body is read. A client that accepts
# both gets the HTML page for a 400.
UPDATE_ACCEPTS = [None, "application/json", "text/html, application/json"]


@pytest.mark.parametrize("path", UPDATE_ROUTES)
@pytest.mark.parametrize("method", OTHER_METHODS + ["POST"])
@pytest.mark.parametrize("token", TOKENS)
@pytest.mark.parametrize("accept", ACCEPTS + ["", "*/*"])
def test_update_published_dataset_checks(compare, path, method, token, accept):
    """The lookups check the method, then Accept, then the privilege. The
    changes check the privilege, then the method, then Accept."""
    compare(method, path, _json({}), token=token, accept=accept, content_type=JSON)


@pytest.mark.parametrize("path, method", UPDATE_ROUTES.items())
@pytest.mark.parametrize(
    "body, content_type",
    [
        (b"{", JSON),
        (b"", JSON),
        (_json({}), "text/plain"),
        (b"", None),
        (_json({}), "application/vnd.api+json"),
    ],
    ids=["malformed", "empty", "text-plain", "no-content-type", "api-json"],
)
@pytest.mark.parametrize("accept", UPDATE_ACCEPTS)
def test_update_published_dataset_reads_the_body_like_werkzeug(
    compare, path, method, body, content_type, accept
):
    """Malformed JSON gives 400 with Werkzeug's message and a log line; no
    JSON Content-Type gives Werkzeug's 415 page."""
    compare(method, path, body, token=ADMIN, accept=accept, content_type=content_type)


SEARCH_BODIES = {
    "words": {"search_for": "Café data"},
    "phrases": {"search_for": '"exact phrase" (in brackets) "unclosed'},
    "allowed-html": {"search_for": "<strong>bold</strong> title"},
    "disallowed-html": {"search_for": "<b>bold</b>"},
    "empty": {"search_for": ""},
    "spaces": {"search_for": "   "},
    "missing": {},
    "number": {"search_for": 5},
    "too-long": {"search_for": "x" * 1025},
    "list": [],
    "null": None,
}


@pytest.mark.parametrize("body", SEARCH_BODIES.values(), ids=SEARCH_BODIES.keys())
@pytest.mark.parametrize("accept", UPDATE_ACCEPTS)
def test_search(compare, body, accept):
    compare("POST", SEARCH, _json(body), token=ADMIN, accept=accept, content_type=JSON)


def test_a_search_that_finds_nothing(compare):
    compare(
        "POST",
        SEARCH,
        _json({"search_for": "x"}),
        db_options={"search_results": []},
        token=ADMIN,
        content_type=JSON,
    )


EMBARGO_BODIES = {
    "updated": {"dataset_uuid": VERSION_3, "embargo_until_date": "2030-01-01"},
    # Neither the dataset nor the date is checked.
    "unknown-dataset": {"dataset_uuid": UNKNOWN_UUID, "embargo_until_date": "2030-01-01"},
    "not-a-date": {"dataset_uuid": VERSION_3, "embargo_until_date": "soon"},
    # Allowed HTML is removed before the date is saved, but counts towards
    # the 10 characters.
    "html-in-date": {"dataset_uuid": VERSION_3, "embargo_until_date": "<em>1</em>"},
    "html-makes-the-date-too-long": {
        "dataset_uuid": VERSION_3,
        "embargo_until_date": "<em>2030</em>",
    },
    "no-date": {"dataset_uuid": VERSION_3},
    "no-dataset": {"embargo_until_date": "2030-01-01"},
    "invalid-uuid": {"dataset_uuid": "not-a-uuid", "embargo_until_date": "2030-01-01"},
    "long-date": {"dataset_uuid": VERSION_3, "embargo_until_date": "2030-01-01T00:00"},
    "number-as-date": {"dataset_uuid": VERSION_3, "embargo_until_date": 2030},
    "list": [],
    "null": None,
}


@pytest.mark.parametrize("body", EMBARGO_BODIES.values(), ids=EMBARGO_BODIES.keys())
@pytest.mark.parametrize("accept", UPDATE_ACCEPTS)
def test_embargo_update(compare, body, accept):
    compare("PUT", EMBARGO_UPDATE, _json(body), token=ADMIN, accept=accept, content_type=JSON)


def test_a_failed_embargo_update_still_gives_204(compare):
    response = compare(
        "PUT",
        EMBARGO_UPDATE,
        _json(EMBARGO_BODIES["updated"]),
        db_options={"embargo_ok": False},
        token=ADMIN,
        content_type=JSON,
    )
    assert response.status_code == 204


# Change the licence of the latest version from CC BY to CC0.
LICENSE_CHANGE = {
    "container_uuid": UPDATED_CONTAINER,
    "dataset_uuid": VERSION_3,
    "new_license_url": CC0,
}
LICENSE_BODIES = {
    "changed": LICENSE_CHANGE,
    "with-owner": {**LICENSE_CHANGE, "owner_account_uuid": FROM["uuid"]},
    "same-licence": {**LICENSE_CHANGE, "new_license_url": CC_BY},
    # Allowed HTML is removed before the URL is checked.
    "html-around-the-url": {**LICENSE_CHANGE, "new_license_url": f"<em>{CC0}</em>"},
    "unknown-licence": {**LICENSE_CHANGE, "new_license_url": "https://example.org/licence"},
    "disallowed-html": {**LICENSE_CHANGE, "new_license_url": f"<b>{CC0}</b>"},
    "long-url": {**LICENSE_CHANGE, "new_license_url": f"{CC0}?{'x' * 1024}"},
    "number-as-url": {**LICENSE_CHANGE, "new_license_url": 5},
    "no-url": {key: value for key, value in LICENSE_CHANGE.items() if key != "new_license_url"},
    "no-dataset": {key: value for key, value in LICENSE_CHANGE.items() if key != "dataset_uuid"},
    "empty-body": {},
    "invalid-container": {**LICENSE_CHANGE, "container_uuid": "x"},
    "invalid-dataset": {**LICENSE_CHANGE, "dataset_uuid": "x"},
    "invalid-owner": {**LICENSE_CHANGE, "owner_account_uuid": "x"},
    "too-long-uuid": {**LICENSE_CHANGE, "container_uuid": f"{UPDATED_CONTAINER}0"},
    "older-version": {**LICENSE_CHANGE, "dataset_uuid": VERSION_2},
    "unknown-dataset": {**LICENSE_CHANGE, "dataset_uuid": UNKNOWN_UUID},
    "other-container": {**LICENSE_CHANGE, "container_uuid": DATASET_CONTAINER},
    "list": [],
    "null": None,
}


@pytest.mark.parametrize("body", LICENSE_BODIES.values(), ids=LICENSE_BODIES.keys())
@pytest.mark.parametrize("accept", UPDATE_ACCEPTS)
def test_license_update(compare, body, accept):
    """Outside production only the database is changed."""
    compare("PUT", LICENSE_UPDATE, _json(body), token=ADMIN, accept=accept, content_type=JSON)


@pytest.mark.parametrize("accept", UPDATE_ACCEPTS)
def test_a_failed_license_update_gives_500(compare, accept):
    compare(
        "PUT",
        LICENSE_UPDATE,
        _json(LICENSE_CHANGE),
        db_options={"license_write_ok": False},
        token=ADMIN,
        accept=accept,
        content_type=JSON,
    )


@pytest.fixture
def in_production(monkeypatch):
    """The licence update only sends the DOI records to DataCite in production."""
    monkeypatch.setattr(config, "in_production", True)
    monkeypatch.setattr(config, "in_preproduction", False)


# DataCite's answers per DOI (see _DataCite) and the fake database's options.
LICENSE_DATACITE_CASES = {
    "both-accepted": ({}, {}),
    "already-active": ({UPDATED_CONTAINER_DOI: 200}, {}),
    "container-refused": ({UPDATED_CONTAINER_DOI: [422]}, {}),
    "version-refused": ({LATEST_VERSION_DOI: [422]}, {}),
    "version-unreachable": ({LATEST_VERSION_DOI: [requests.ConnectionError("down")]}, {}),
    # The container record is accepted, then refused when it is sent again.
    "resend-refused": ({UPDATED_CONTAINER_DOI: [201, 422], LATEST_VERSION_DOI: [422]}, {}),
    "undo-fails": ({UPDATED_CONTAINER_DOI: [422]}, {"license_undo_ok": False}),
    "write-fails": ({}, {"license_write_ok": False}),
    "no-container-doi": ({}, {"latest_fields": {"container_doi": None}}),
    "no-container-doi-refused": (
        {LATEST_VERSION_DOI: [422]},
        {"latest_fields": {"container_doi": None}},
    ),
    # The undo writes None, which clears the licence again.
    "no-previous-licence": (
        {LATEST_VERSION_DOI: [422]},
        {"latest_fields": {"license_url": None}},
    ),
}


@pytest.mark.parametrize(
    "answers, db_options", LICENSE_DATACITE_CASES.values(), ids=LICENSE_DATACITE_CASES.keys()
)
@pytest.mark.parametrize("accept", UPDATE_ACCEPTS)
def test_license_update_in_production(
    compare, datacite_api, in_production, answers, db_options, accept
):
    """Both DOI records are sent; if DataCite refuses one, the change is
    undone in the database and in the records DataCite already accepted."""
    datacite_api.answers.update(answers)
    compare(
        "PUT",
        LICENSE_UPDATE,
        _json(LICENSE_BODIES["with-owner"]),
        db_options=db_options,
        token=ADMIN,
        accept=accept,
        content_type=JSON,
    )


def test_license_update_in_preproduction(compare, datacite_api, in_production, monkeypatch):
    monkeypatch.setattr(config, "in_preproduction", True)
    compare("PUT", LICENSE_UPDATE, _json(LICENSE_CHANGE), token=ADMIN, content_type=JSON)
    assert datacite_api.requests == []


def test_a_refused_version_record_is_undone(compare, datacite_api, in_production, new_db, caplog):
    """A check that the comparison above really compares the requests to
    DataCite, the licence writes and the audit line."""
    datacite_api.answers[LATEST_VERSION_DOI] = [422]
    response = compare("PUT", LICENSE_UPDATE, _json(LICENSE_CHANGE), token=ADMIN, content_type=JSON)
    assert response.status_code == 502
    assert [url for url, _ in datacite_api.requests] == [
        f"https://datacite.example.org/dois/{UPDATED_CONTAINER_DOI}",
        f"https://datacite.example.org/dois/{LATEST_VERSION_DOI}",
        f"https://datacite.example.org/dois/{UPDATED_CONTAINER_DOI}",
    ]
    writes = [call[3] for call in new_db.calls if call[0] == "admin_update_license"]
    assert writes == [CC0, CC_BY]
    assert (
        f"Undid the licence change for {VERSION_3} because DOI record "
        "version 3 could not be updated."
    ) in caplog.messages


# Retract the only published version of a container. The two DOIs only have to
# be the same: the dataset is not looked up.
RETRACTION = {
    "container_uuid": SINGLE_VERSION_CONTAINER,
    "dataset_uuid": SINGLE_VERSION,
    "confirm_doi": "10.5074/single",
    "expected_doi": "10.5074/single",
}
RETRACT_BODIES = {
    "retracted": RETRACTION,
    "with-owner": {**RETRACTION, "owner_account_uuid": FROM["uuid"]},
    "spaces-around-the-doi": {
        **RETRACTION,
        "confirm_doi": " 10.5074/single ",
        "expected_doi": "10.5074/single ",
    },
    # Allowed HTML is removed before the DOIs are compared.
    "html-around-the-doi": {**RETRACTION, "confirm_doi": "<em>10.5074/single</em>"},
    "disallowed-html": {**RETRACTION, "confirm_doi": "<b>10.5074/single</b>"},
    "several-versions": {**RETRACTION, "container_uuid": UPDATED_CONTAINER},
    "no-versions": {**RETRACTION, "container_uuid": DATASET_CONTAINER},
    "versions-unknown": {**RETRACTION, "container_uuid": UNKNOWN_UUID},
    "unknown-dataset": {**RETRACTION, "dataset_uuid": UNKNOWN_UUID},
    "empty-body": {},
    "no-confirm-doi": {key: value for key, value in RETRACTION.items() if key != "confirm_doi"},
    "no-expected-doi": {key: value for key, value in RETRACTION.items() if key != "expected_doi"},
    "no-container": {key: value for key, value in RETRACTION.items() if key != "container_uuid"},
    "no-dataset": {key: value for key, value in RETRACTION.items() if key != "dataset_uuid"},
    "invalid-container": {**RETRACTION, "container_uuid": "x"},
    "invalid-dataset": {**RETRACTION, "dataset_uuid": "x"},
    "invalid-owner": {**RETRACTION, "owner_account_uuid": "x"},
    "number-as-container": {**RETRACTION, "container_uuid": 5},
    "too-long-uuid": {**RETRACTION, "container_uuid": f"{SINGLE_VERSION_CONTAINER}0"},
    "doi-not-confirmed": {**RETRACTION, "confirm_doi": "10.5074/other"},
    "long-doi": {**RETRACTION, "confirm_doi": "x" * 256},
    "list": [],
    "null": None,
}


@pytest.mark.parametrize("body", RETRACT_BODIES.values(), ids=RETRACT_BODIES.keys())
@pytest.mark.parametrize("accept", UPDATE_ACCEPTS)
def test_retract_execute(compare, body, accept):
    compare("PUT", RETRACT, _json(body), token=ADMIN, accept=accept, content_type=JSON)


@pytest.mark.parametrize("accept", UPDATE_ACCEPTS)
def test_a_failed_retraction_gives_500(compare, accept):
    compare(
        "PUT",
        RETRACT,
        _json(RETRACTION),
        db_options={"retract_ok": False},
        token=ADMIN,
        accept=accept,
        content_type=JSON,
    )


def test_a_retraction_calls_the_database(compare, new_db):
    """A check that the comparison above really compares the calls."""
    response = compare(
        "PUT", RETRACT, _json(RETRACT_BODIES["with-owner"]), token=ADMIN, content_type=JSON
    )
    assert response.status_code == 204
    assert new_db.calls == [
        ("dataset_versions", {"container_uri": f"container:{SINGLE_VERSION_CONTAINER}"}),
        (
            "admin_retract_dataset",
            SINGLE_VERSION_CONTAINER,
            SINGLE_VERSION,
            f"{ADMIN}-uuid",
            FROM["uuid"],
        ),
    ]


LOOKUP_BODIES = {
    "version-2": {"container_uuid": UPDATED_CONTAINER, "dataset_uuid": VERSION_2},
    "version-1": {"container_uuid": UPDATED_CONTAINER, "dataset_uuid": VERSION_1},
    "version-without-files": {"container_uuid": UPDATED_CONTAINER, "dataset_uuid": UNKNOWN_UUID},
    "no-versions": {"container_uuid": DATASET_CONTAINER, "dataset_uuid": VERSION_2},
    "versions-unknown": {"container_uuid": UNKNOWN_UUID, "dataset_uuid": VERSION_2},
    "no-container": {"dataset_uuid": VERSION_2},
    "no-dataset": {"container_uuid": UPDATED_CONTAINER},
    "invalid-container": {"container_uuid": "x", "dataset_uuid": VERSION_2},
    "invalid-dataset": {"container_uuid": UPDATED_CONTAINER, "dataset_uuid": "x"},
    "number": {"container_uuid": 5, "dataset_uuid": VERSION_2},
    "too-long": {"container_uuid": f"{UPDATED_CONTAINER}0", "dataset_uuid": VERSION_2},
    "list": [],
    "null": None,
}


@pytest.mark.parametrize("path", [VERSIONS_LOOKUP, FILES_LOOKUP])
@pytest.mark.parametrize("body", LOOKUP_BODIES.values(), ids=LOOKUP_BODIES.keys())
@pytest.mark.parametrize("accept", UPDATE_ACCEPTS)
def test_remove_files_lookups(compare, path, body, accept):
    """The versions lookup only reads container_uuid."""
    compare("POST", path, _json(body), token=ADMIN, accept=accept, content_type=JSON)


# Remove file A from version 2.
REMOVAL = {
    "container_uuid": UPDATED_CONTAINER,
    "dataset_uuid": VERSION_2,
    "confirm_doi": "10.5074/updated.v2",
    "expected_doi": "10.5074/updated.v2",
    "file_uuids": [FILE_A],
}
REMOVAL_BODIES = {
    "removed": REMOVAL,
    "with-owner": {**REMOVAL, "owner_account_uuid": FROM["uuid"]},
    "two-files": {**REMOVAL, "file_uuids": [FILE_A, FILE_C]},
    "spaces-around-the-doi": {
        **REMOVAL,
        "confirm_doi": " 10.5074/updated.v2 ",
        "expected_doi": "10.5074/updated.v2 ",
    },
    # file_uuids is read before the other fields are checked.
    "empty-body": {},
    "no-file-list": {key: value for key, value in REMOVAL.items() if key != "file_uuids"},
    "file-list-not-a-list": {**REMOVAL, "file_uuids": FILE_A},
    "no-confirm-doi": {key: value for key, value in REMOVAL.items() if key != "confirm_doi"},
    "no-expected-doi": {key: value for key, value in REMOVAL.items() if key != "expected_doi"},
    "no-container": {key: value for key, value in REMOVAL.items() if key != "container_uuid"},
    "no-dataset": {key: value for key, value in REMOVAL.items() if key != "dataset_uuid"},
    "invalid-container": {**REMOVAL, "container_uuid": "x"},
    "invalid-dataset": {**REMOVAL, "dataset_uuid": "x"},
    "invalid-owner": {**REMOVAL, "owner_account_uuid": "x"},
    "no-files": {**REMOVAL, "file_uuids": []},
    "invalid-file": {**REMOVAL, "file_uuids": [FILE_A, "x"]},
    "number-as-file": {**REMOVAL, "file_uuids": [5]},
    "doi-not-confirmed": {**REMOVAL, "confirm_doi": "10.5074/updated.v1"},
    "long-doi": {**REMOVAL, "confirm_doi": "x" * 256},
    "unknown-dataset": {**REMOVAL, "dataset_uuid": UNKNOWN_UUID},
    "other-container": {**REMOVAL, "container_uuid": DATASET_CONTAINER},
    # Confirmed, but it is no longer the DOI of the version.
    "doi-changed": {**REMOVAL, "confirm_doi": "10.5074/old", "expected_doi": "10.5074/old"},
    "file-of-another-version": {**REMOVAL, "file_uuids": [FILE_B]},
    "list": [],
    "null": None,
}


@pytest.mark.parametrize("body", REMOVAL_BODIES.values(), ids=REMOVAL_BODIES.keys())
@pytest.mark.parametrize("accept", UPDATE_ACCEPTS)
def test_remove_files_execute(compare, body, accept):
    compare("PUT", REMOVE_FILES, _json(body), token=ADMIN, accept=accept, content_type=JSON)


@pytest.mark.parametrize("fails_on", [FILE_A, FILE_C], ids=["named-file", "file-without-a-name"])
@pytest.mark.parametrize("accept", UPDATE_ACCEPTS)
def test_a_partial_removal_gives_500(compare, fails_on, accept):
    """The answer and the audit line name the file the removal stopped at,
    or give its UUID when it has no name."""
    compare(
        "PUT",
        REMOVE_FILES,
        _json(REMOVAL_BODIES["two-files"]),
        db_options={"removal_fails_on": fails_on},
        token=ADMIN,
        accept=accept,
        content_type=JSON,
    )


def test_a_partial_removal_is_logged(compare, new_db, caplog):
    """A check that the comparison above really compares the calls and the
    audit line."""
    response = compare(
        "PUT",
        REMOVE_FILES,
        _json(REMOVAL_BODIES["two-files"]),
        db_options={"removal_fails_on": FILE_C},
        token=ADMIN,
        content_type=JSON,
    )
    assert response.status_code == 500
    assert new_db.calls[-1] == (
        "admin_remove_files_from_version",
        UPDATED_CONTAINER,
        VERSION_2,
        [FILE_A, FILE_C],
        "admin-token-uuid",
        None,
    )
    assert (
        f"Removed 1 of 2 file(s), then failed on {FILE_C}. The removed files are "
        "detached; the rest were left in place."
    ) in caplog.messages
