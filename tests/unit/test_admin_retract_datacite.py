"""Unit tests for the DataCite requests made after an admin retract.

requests.put is mocked, so these prove the requests we build, not that DataCite accepts them."""

import base64
import json
import logging
from types import SimpleNamespace

import pytest
import requests

from djehuty.services import datacite, retraction
from djehuty.web import database
from djehuty.web.config import config
from djehuty.web.wsgi import WebServer

CONTAINER = "a4b15000-0009-4000-8000-010000000000"
CONTAINER_DOI = "10.4121/x"
VERSION_DOIS = {1: "10.4121/x.v1", 2: "10.4121/x.v2", 3: "10.4121/x.v3"}
VERSION_UUIDS = {
    1: "a4b15000-0009-4000-8000-020000000001",
    2: "a4b15000-0009-4000-8000-020000000002",
}
BASE_URL = "https://data.test"


def _version(number):
    return {"version": number, "uuid": VERSION_UUIDS.get(number, str(number))}


def _plan(selected, remaining):
    return {
        "selected": [_version(number) for number in selected],
        "remaining": [_version(number) for number in remaining],
    }


def _parameters(doi, version):
    return {
        "doi": doi,
        "item": {"title": "Penguins", "version": version, "description": "Text", "doi": doi},
        "published_date": "2026-04-0%d" % version,
        "published_year": "2026",
    }


class FakeResponse:
    def __init__(self, status_code=200):
        self.status_code = status_code
        self.text = "body"


class Puts(list):
    """The recorded PUTs, plus the status code the fake DataCite answers with."""

    status = None


@pytest.fixture
def puts(monkeypatch):
    """Records every requests.put as (doi, attributes)."""
    recorded = Puts()
    status = {"code": 200}

    def fake_put(url, json=None, **_):
        recorded.append((url.rsplit("/dois/", 1)[1], json["data"]["attributes"]))
        return FakeResponse(status["code"])

    monkeypatch.setattr(requests, "put", fake_put)
    recorded.status = status
    return recorded


@pytest.fixture
def settings(monkeypatch):
    for name, value in {
        "in_production": True,
        "in_preproduction": False,
        "datacite_url": "https://datacite.test",
        "datacite_id": "id",
        "datacite_password": "password",
        "base_url": BASE_URL,
        "site_name": "test",
    }.items():
        monkeypatch.setattr(config, name, value, raising=False)


@pytest.fixture
def server(settings, monkeypatch):
    instance = WebServer.__new__(WebServer)
    instance.db = SimpleNamespace(container=lambda uuid, **_: {"doi": CONTAINER_DOI})

    def export(db, container_uuid, version=None, item_type="dataset", from_draft=False):
        doi = VERSION_DOIS[version or 3]
        return _parameters(doi, version or 3)

    monkeypatch.setattr(datacite, "metadata_export_parameters", export)
    return instance


def _decoded_xml(attributes):
    return base64.b64decode(attributes["xml"]).decode("utf-8")


def _sync(server, snapshot_versions, plan):
    snapshot = datacite.retract_snapshot(server.db, CONTAINER, plan)
    assert sorted(snapshot) == sorted(snapshot_versions)
    return datacite.sync_after_retract(server.db, CONTAINER, snapshot, plan)


class TestSyncAfterRetract:
    def test_retract_subset_hides_only_selected_dois(self, server, puts):
        plan = _plan(selected=[1], remaining=[2, 3])
        _sync(server, [1], plan)

        hidden = [(doi, a["event"]) for doi, a in puts if a["event"] == "hide"]
        assert hidden == [(VERSION_DOIS[1], "hide")]

    def test_hide_sends_tombstone_url_and_withdrawn_date(self, server, puts):
        _sync(server, [1], _plan(selected=[1], remaining=[2, 3]))

        doi, attributes = puts[0]
        assert doi == VERSION_DOIS[1]
        assert attributes["url"] == f"{BASE_URL}/datasets/{CONTAINER}/1"
        xml = _decoded_xml(attributes)
        assert 'dateType="Withdrawn"' in xml
        assert 'dateInformation="Retracted."' in xml
        assert 'dateType="Issued"' in xml

    def test_container_doi_refreshed_when_versions_remain(self, server, puts):
        _sync(server, [1], _plan(selected=[1], remaining=[2, 3]))

        container_puts = [(doi, a) for doi, a in puts if doi == CONTAINER_DOI]
        assert len(container_puts) == 1
        attributes = container_puts[0][1]
        assert attributes["event"] == "publish"
        assert attributes["url"] == f"{BASE_URL}/datasets/{CONTAINER}"
        xml = _decoded_xml(attributes)
        assert f">{CONTAINER_DOI}</identifier>" in xml
        assert "Withdrawn" not in xml

    def test_container_doi_is_not_read_from_the_cache(self, server, puts):
        server.db.container = lambda uuid, use_cache=True: (
            {} if use_cache else {"doi": CONTAINER_DOI}
        )
        _sync(server, [1], _plan(selected=[1], remaining=[2, 3]))

        assert [doi for doi, _ in puts] == [VERSION_DOIS[1], CONTAINER_DOI]

    def test_container_doi_hidden_when_everything_is_retracted(self, server, puts):
        _sync(server, [1, 2, 3], _plan(selected=[1, 2, 3], remaining=[]))

        container_puts = [a for doi, a in puts if doi == CONTAINER_DOI]
        assert [a["event"] for a in container_puts] == ["hide"]
        assert container_puts[0]["url"] == f"{BASE_URL}/datasets/{CONTAINER}"
        assert f">{CONTAINER_DOI}</identifier>" in _decoded_xml(container_puts[0])

    def test_failures_become_warnings(self, server, puts):
        puts.status["code"] = 500
        warnings = _sync(server, [1], _plan(selected=[1], remaining=[2, 3]))

        assert warnings == [
            f"{VERSION_DOIS[1]} was not hidden: DataCite update failed",
            f"{CONTAINER_DOI} was not updated: DataCite update failed",
        ]

    def test_failure_is_logged_for_replay(self, server, puts, caplog):
        puts.status["code"] = 500
        with caplog.at_level(logging.ERROR, logger="djehuty.services.datacite"):
            _sync(server, [1], _plan(selected=[1], remaining=[2, 3]))

        assert (
            f"doi={VERSION_DOIS[1]} event=hide url={BASE_URL}/datasets/{CONTAINER}/1" in caplog.text
        )

    @pytest.mark.parametrize(
        "error", [requests.exceptions.ConnectionError, requests.exceptions.ReadTimeout]
    )
    def test_request_error_is_a_warning(self, server, monkeypatch, error):
        def fail(*_, **__):
            raise error

        monkeypatch.setattr(requests, "put", fail)
        warnings = _sync(server, [1], _plan(selected=[1], remaining=[2, 3]))

        assert warnings[0] == f"{VERSION_DOIS[1]} was not hidden: DataCite update failed"
        assert len(warnings) == 2

    def test_versions_without_a_doi_are_skipped(self, server, puts, monkeypatch):
        monkeypatch.setattr(
            datacite,
            "metadata_export_parameters",
            lambda *args, **kwargs: {"item": {"title": "t"}, "doi": "10.4121/predicted.v1"},
        )
        snapshot = datacite.retract_snapshot(
            server.db, CONTAINER, _plan(selected=[1], remaining=[2])
        )
        assert snapshot == {}

    def test_unreadable_versions_become_warnings(self, server, puts, monkeypatch):
        monkeypatch.setattr(datacite, "metadata_export_parameters", lambda *args, **kwargs: None)
        warnings = _sync(server, [1], _plan(selected=[1], remaining=[]))

        assert warnings == [
            "Version 1 DOI was not hidden: version could not be read",
            f"{CONTAINER_DOI} was not hidden: DataCite update failed",
        ]
        assert puts == []


def test_publish_update_sends_url_and_xml(server, puts):
    assert datacite.update_item_doi(server.db, CONTAINER, version=2)

    doi, attributes = puts[0]
    assert doi == VERSION_DOIS[2]
    assert attributes["event"] == "publish"
    assert attributes["url"] == f"{BASE_URL}/datasets/{CONTAINER}/2"
    assert f">{VERSION_DOIS[2]}</identifier>" in _decoded_xml(attributes)


class FakeRequest:
    method = "PUT"

    def __init__(self, confirm_doi=CONTAINER_DOI):
        self.confirm_doi = confirm_doi

    def get_json(self):
        return {
            "container_uuid": CONTAINER,
            "confirm_doi": self.confirm_doi,
            "version_uuids": [VERSION_UUIDS[1]],
        }


def _execute(server, plan, success=True, confirm_doi=CONTAINER_DOI):
    calls = []
    server.token_from_cookie = lambda request: "token"
    server.default_error_handling = lambda *args: None
    server.db.may_administer = lambda token: True
    server.db.account_by_session_token = lambda token: {"uuid": "a"}
    server.db.plan_retract = lambda container, versions: plan
    server.db.admin_retract_dataset = lambda *args, **kwargs: calls.append("retract") or success
    return WebServer.api_admin_retract_execute(server, FakeRequest(confirm_doi)), calls


class TestExecuteEndpoint:
    def test_datacite_failure_does_not_undo_the_retract(self, server, puts):
        puts.status["code"] = 500
        response, calls = _execute(server, _plan(selected=[1], remaining=[2, 3]))

        assert calls == ["retract"]
        assert response.status_code == 200
        assert json.loads(response.get_data())["warnings"]

    def test_crash_in_the_sync_is_reported_after_the_retract(self, server, monkeypatch, caplog):
        def crash(*_):
            raise KeyError("title")

        monkeypatch.setattr(datacite, "sync_after_retract", crash)
        with caplog.at_level(logging.ERROR, logger="djehuty.services.retraction"):
            response, calls = _execute(server, _plan(selected=[1], remaining=[2, 3]))

        assert calls == ["retract"]
        assert response.status_code == 200
        assert "old information" in json.loads(response.get_data())["warnings"][0]
        assert "DataCiteSyncFailed: retract saved" in caplog.text
        assert f"container={CONTAINER} versions=[1]" in caplog.text
        assert "KeyError" in caplog.text

    def test_success_without_warnings_is_204(self, server, puts):
        response, _ = _execute(server, _plan(selected=[1], remaining=[2, 3]))
        assert response.status_code == 204

    def test_not_called_outside_production(self, server, puts, monkeypatch):
        monkeypatch.setattr(config, "in_production", False)
        snapshots = []
        monkeypatch.setattr(datacite, "retract_snapshot", lambda *args: snapshots.append(args))

        response, calls = _execute(server, _plan(selected=[1], remaining=[2, 3]))

        assert response.status_code == 204
        assert calls == ["retract"]
        assert puts == []
        assert snapshots == []

    def test_preproduction_is_not_called(self, server, puts, monkeypatch):
        monkeypatch.setattr(config, "in_preproduction", True)
        response, _ = _execute(server, _plan(selected=[1], remaining=[2, 3]))
        assert response.status_code == 204
        assert puts == []

    @pytest.mark.parametrize(
        ("container", "confirm_doi", "code"),
        [
            (None, CONTAINER, "UnknownContainer"),
            ({}, CONTAINER_DOI, "ConfirmationMismatch"),
            ({"doi": "10.4121/other"}, CONTAINER_DOI, "ConfirmationMismatch"),
            ({"doi": CONTAINER_DOI}, CONTAINER, "ConfirmationMismatch"),
        ],
    )
    def test_wrong_confirmation_is_refused(self, server, puts, container, confirm_doi, code):
        server.db.container = lambda uuid, **_: container
        server.error_400 = lambda request, message, code: SimpleNamespace(code=code)

        response, calls = _execute(
            server, _plan(selected=[1], remaining=[2, 3]), confirm_doi=confirm_doi
        )

        assert response.code == code
        assert calls == []
        assert puts == []

    def test_uuid_confirms_a_dataset_without_a_container_doi(self, server, puts):
        server.db.container = lambda uuid, **_: {}
        response, calls = _execute(
            server, _plan(selected=[1], remaining=[2, 3]), confirm_doi=CONTAINER
        )

        assert calls == ["retract"]
        assert [(doi, a["event"]) for doi, a in puts] == [(VERSION_DOIS[1], "hide")]
        assert json.loads(response.get_data())["warnings"] == [
            "DataCite was not updated: no container DOI"
        ]

    def test_refused_retract_never_reaches_datacite(self, server, puts):
        def refuse(container, versions):
            raise database.RetractRefused("UnknownVersion", "unknown")

        server.error_400 = lambda request, message, code: SimpleNamespace(status_code=400)
        server.db.plan_retract = refuse
        server.token_from_cookie = lambda request: "token"
        server.default_error_handling = lambda *args: None
        server.db.may_administer = lambda token: True
        server.db.account_by_session_token = lambda token: {"uuid": "a"}

        response = WebServer.api_admin_retract_execute(server, FakeRequest())

        assert response.status_code == 400
        assert puts == []


def test_snapshot_is_taken_before_the_retract(server, puts, monkeypatch):
    calls = []
    monkeypatch.setattr(datacite, "retract_snapshot", lambda *args: calls.append("snapshot") or {})
    server.db.plan_retract = lambda container, versions: _plan(selected=[1], remaining=[2, 3])
    server.db.admin_retract_dataset = lambda *args, **kwargs: calls.append("retract") or True

    retraction.retract(server.db, CONTAINER, [VERSION_UUIDS[1]])

    assert calls == ["snapshot", "retract"]


def test_the_same_plan_is_saved_and_synced(server, puts, monkeypatch):
    plan = _plan(selected=[1], remaining=[2, 3])
    used = []
    server.db.plan_retract = lambda container, versions: plan
    server.db.admin_retract_dataset = lambda container, admin, plan, **_: used.append(plan) or True
    monkeypatch.setattr(datacite, "sync_after_retract", lambda *args: used.append(args[-1]) or [])

    retraction.retract(server.db, CONTAINER, [VERSION_UUIDS[1]])

    assert [used_plan is plan for used_plan in used] == [True, True]
