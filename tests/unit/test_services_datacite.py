"""Unit tests for services.datacite.update_item_doi.

The metadata export, the XML builder and the DataCite request are replaced by
fakes, so nothing is sent.
"""

import pytest
import requests

from djehuty.services import datacite
from djehuty.web.config import config

CONTAINER_UUID = "f0e1d2c3-b4a5-6789-a123-456789abcdef"
CONTAINER_DOI = f"10.4121/{CONTAINER_UUID}"
VERSION_DOI = "10.4121/x.v2"


def _export_metadata(monkeypatch, exported_doi):
    """The metadata export returns EXPORTED_DOI, or None when it is None."""

    def export(*args, **kwargs):
        return None if exported_doi is None else {"doi": exported_doi}

    monkeypatch.setattr(datacite, "metadata_export_parameters", export)


def _capture_doi_call(monkeypatch, raises=None, status_code=201):
    """Record the identifier in the XML and the URL the update is sent to.

    DataCite answers with STATUS_CODE, or the request raises RAISES.
    """
    captured = {}
    _export_metadata(monkeypatch, VERSION_DOI)

    def fake_datacite(parameters, **kwargs):
        captured["identifier"] = parameters["doi"]
        return b"<?xml version='1.0'?><resource/>"

    monkeypatch.setattr(datacite.xml_formatter, "datacite", fake_datacite)
    for attribute in ("datacite_url", "datacite_id", "datacite_password", "base_url"):
        monkeypatch.setattr(config, attribute, "x")

    def fake_put(url, **kwargs):
        captured["url"] = url
        if raises is not None:
            raise raises
        return type("_Response", (), {"status_code": status_code, "text": ""})()

    monkeypatch.setattr(datacite.requests, "put", fake_put)
    return captured


def test_the_doi_override_also_sets_the_xml_identifier(monkeypatch):
    """Sending the container record puts the container DOI in both the URL and
    the XML <identifier>. Otherwise the container record would be sent XML
    that names the version DOI."""
    captured = _capture_doi_call(monkeypatch)
    assert datacite.update_item_doi(
        None, CONTAINER_UUID, version=None, from_draft=False, doi=CONTAINER_DOI
    )
    assert captured["identifier"] == CONTAINER_DOI
    assert captured["url"].endswith(f"/dois/{CONTAINER_DOI}")


def test_the_exported_identifier_is_kept_without_an_override(monkeypatch):
    """Without a DOI override, the version DOI is used in both the URL and the XML."""
    captured = _capture_doi_call(monkeypatch)
    assert datacite.update_item_doi(None, CONTAINER_UUID, version=2, from_draft=False)
    assert captured["identifier"] == VERSION_DOI
    assert captured["url"].endswith(f"/dois/{VERSION_DOI}")


@pytest.mark.parametrize(
    "status_code, accepted",
    [(201, True), (200, True), (422, False), (500, False)],
)
def test_the_datacite_answer_decides_the_result(monkeypatch, status_code, accepted):
    """201 (updated) and 200 (already active) count as success; any other
    answer counts as a failed send."""
    _capture_doi_call(monkeypatch, status_code=status_code)
    assert datacite.update_item_doi(None, CONTAINER_UUID, version=2, from_draft=False) is accepted


@pytest.mark.parametrize(
    "error",
    [
        requests.exceptions.ReadTimeout("too slow"),
        requests.exceptions.ConnectionError("no connection"),
    ],
    ids=["read-timeout", "connection-error"],
)
def test_a_request_error_is_reported_as_a_failure(monkeypatch, error):
    """A timeout or a lost connection counts as a failed send instead of
    escaping as an exception."""
    _capture_doi_call(monkeypatch, raises=error)
    assert datacite.update_item_doi(None, CONTAINER_UUID, version=2, from_draft=False) is False


def test_missing_metadata_is_reported_as_a_failure(monkeypatch):
    """If the dataset's metadata cannot be collected, the send counts as failed."""
    _export_metadata(monkeypatch, None)
    assert datacite.update_item_doi(None, CONTAINER_UUID, version=2, from_draft=False) is False
