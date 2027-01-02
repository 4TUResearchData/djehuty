"""Unit tests for djehuty.services.published_datasets."""

import copy
import logging
import pickle
from collections.abc import Callable, Sequence
from types import SimpleNamespace
from typing import Any, cast

import pytest

from djehuty.services import datacite, published_datasets
from djehuty.services.published_datasets import (
    ChangeFailedError,
    ChangeRefusedError,
    ChangeUndoneError,
    DatasetNotFoundError,
    PartialRemovalError,
    UndoFailedError,
)
from djehuty.utils import convenience
from djehuty.web.config import config
from djehuty.web.database import SparqlInterface

convenience.add_logging_level("AUDIT", logging.INFO + 6)

_Record = dict[str, Any]
_Call = tuple[object, ...]

ADMIN_UUID = "99999999-9999-4999-8999-999999999999"
OWNER_UUID = "55555555-5555-4555-8555-555555555555"
CONTAINER_UUID = "77777777-7777-4777-8777-777777777777"
DATASET_UUID = "88888888-8888-4888-8888-888888888881"
DOI = "10.5074/d.v1"
ONE_VERSION: list[_Record] = [{"uuid": DATASET_UUID, "version": 1}]
TWO_VERSIONS: list[_Record] = [{"uuid": "v2", "version": 2}, *ONE_VERSION]
VERSIONS_LOOKUP: _Call = ("dataset_versions", f"container:{CONTAINER_UUID}")
FILE_A: _Record = {"uuid": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa", "name": "a.csv"}
FILE_B: _Record = {"uuid": "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb", "name": ""}
FILES: list[_Record] = [FILE_A, FILE_B]
VERSION_RECORD: _Record = {"uuid": DATASET_UUID, "doi": DOI}
VERSION_LOOKUP: _Call = (
    "datasets",
    {
        "dataset_uuid": DATASET_UUID,
        "container_uuid": CONTAINER_UUID,
        "is_published": True,
        "use_cache": False,
        "limit": 1,
    },
)
FILES_LOOKUP: _Call = ("dataset_files", f"dataset:{DATASET_UUID}", True, None)
# The licence change: version 3 is the latest published version, with CC BY.
# The container has a DOI of its own, so DataCite gets two records: the
# container DOI first, then the version DOI.
CC_BY = "https://creativecommons.org/licenses/by/4.0/"
CC0 = "https://creativecommons.org/publicdomain/zero/1.0/"
CONTAINER_DOI = "10.5074/d"
LATEST_RECORD: _Record = {
    "uuid": DATASET_UUID,
    "version": 3,
    "container_doi": CONTAINER_DOI,
    "license_url": CC_BY,
}
LATEST_LOOKUP: _Call = (
    "datasets",
    {
        "dataset_uuid": DATASET_UUID,
        "container_uuid": CONTAINER_UUID,
        "is_published": True,
        "is_latest": True,
        "use_cache": False,
        "limit": 1,
    },
)
SEND_CONTAINER_DOI: _Call = (
    "update_item_doi",
    CONTAINER_UUID,
    "dataset",
    None,
    False,
    CONTAINER_DOI,
)
SEND_VERSION_DOI: _Call = ("update_item_doi", CONTAINER_UUID, "dataset", 3, False, None)


class _FakeDB:
    """Stores nothing; ``calls`` lists what was asked for, in order."""

    def __init__(
        self,
        versions: list[_Record] | None = ONE_VERSION,
        embargo_ok: bool = True,
        retract_ok: bool = True,
        records: Sequence[_Record] = (VERSION_RECORD,),
        files: list[_Record] | None = FILES,
        removal_fails_on: str | None = None,
        license_write_ok: bool = True,
        license_undo_ok: bool = True,
    ) -> None:
        self.calls: list[_Call] = []
        self.versions = versions
        self.embargo_ok = embargo_ok
        self.retract_ok = retract_ok
        self.records = list(records)
        self.files = files
        self.removal_fails_on = removal_fails_on
        # The result of the first admin_update_license call (the new licence),
        # and of the next one (the undo).
        self.license_write_ok = license_write_ok
        self.license_undo_ok = license_undo_ok

    def admin_update_embargo(self, dataset_uuid: str, new_embargo_until_date: str) -> bool:
        self.calls.append(("admin_update_embargo", dataset_uuid, new_embargo_until_date))
        return self.embargo_ok

    def dataset_versions(self, container_uri: str) -> list[_Record] | None:
        self.calls.append(("dataset_versions", container_uri))
        return self.versions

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

    def datasets(self, **kwargs: Any) -> list[_Record]:
        self.calls.append(("datasets", kwargs))
        return self.records

    def dataset_files(
        self, dataset_uri: str, private_view: bool = False, limit: int | None = 10
    ) -> list[_Record] | None:
        self.calls.append(("dataset_files", dataset_uri, private_view, limit))
        return self.files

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

    def licenses(self) -> list[_Record]:
        self.calls.append(("licenses",))
        return [{"url": CC_BY}, {"url": CC0}]

    def admin_update_license(
        self,
        container_uuid: str,
        dataset_uuid: str,
        new_license_url: str | None,
        admin_account_uuid: str | None,
        owner_account_uuid: str | None = None,
    ) -> bool:
        is_undo = any(call[0] == "admin_update_license" for call in self.calls)
        self.calls.append(
            (
                "admin_update_license",
                container_uuid,
                dataset_uuid,
                new_license_url,
                admin_account_uuid,
                owner_account_uuid,
            )
        )
        return self.license_undo_ok if is_undo else self.license_write_ok


def _as_database(db: _FakeDB) -> SparqlInterface:
    """The fake, typed as the database it stands in for."""
    return cast(SparqlInterface, db)


def _pickled(error: ChangeRefusedError) -> ChangeRefusedError:
    """ERROR after a round trip through pickle."""
    return cast(ChangeRefusedError, pickle.loads(pickle.dumps(error)))


@pytest.mark.parametrize("remake", [copy.copy, _pickled], ids=["copy", "pickle"])
def test_a_refusal_can_be_copied(
    remake: Callable[[ChangeRefusedError], ChangeRefusedError],
) -> None:
    """Its message and code survive a copy or pickling."""
    error = remake(ChangeRefusedError("Invalid dataset_uuid.", "InvalidUuid"))
    assert (str(error), error.code) == ("Invalid dataset_uuid.", "InvalidUuid")


# ---------------------------------------------------------------------------
# Embargo
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("embargo_ok", [True, False])
def test_the_embargo_is_changed(embargo_ok: bool) -> None:
    """The dataset is not looked up, and the result is not checked: a failed
    change raises nothing, as in legacy."""
    db = _FakeDB(embargo_ok=embargo_ok)
    published_datasets.change_embargo(
        _as_database(db), dataset_uuid=DATASET_UUID, embargo_until_date="2030-01-01"
    )
    assert db.calls == [("admin_update_embargo", DATASET_UUID, "2030-01-01")]


@pytest.mark.parametrize(
    "dataset_uuid, embargo_until_date, message, code",
    [
        (None, "2030-01-01", "Missing dataset_uuid or embargo_until_date.", "MissingRequiredField"),
        (DATASET_UUID, None, "Missing dataset_uuid or embargo_until_date.", "MissingRequiredField"),
        ("x", None, "Missing dataset_uuid or embargo_until_date.", "MissingRequiredField"),
        ("x", "2030-01-01", "Invalid dataset_uuid.", "InvalidUuid"),
    ],
    ids=["no-dataset", "no-date", "invalid-dataset-and-no-date", "invalid-dataset"],
)
def test_the_embargo_change_is_refused(
    dataset_uuid: str | None, embargo_until_date: str | None, message: str, code: str
) -> None:
    """A missing value is checked before the UUID. Nothing is changed."""
    db = _FakeDB()
    with pytest.raises(ChangeRefusedError) as refusal:
        published_datasets.change_embargo(
            _as_database(db), dataset_uuid=dataset_uuid, embargo_until_date=embargo_until_date
        )
    assert (str(refusal.value), refusal.value.code) == (message, code)
    assert db.calls == []


# ---------------------------------------------------------------------------
# Retraction
# ---------------------------------------------------------------------------

# A retraction the service accepts, as keyword arguments.
RETRACTION: dict[str, str | None] = {
    "container_uuid": CONTAINER_UUID,
    "dataset_uuid": DATASET_UUID,
    "confirm_doi": DOI,
    "expected_doi": DOI,
}


def _retract(db: _FakeDB, **changes: str | None) -> None:
    """Retract with the values of RETRACTION, CHANGES replacing some."""
    values = {**RETRACTION, **changes}
    published_datasets.retract_dataset(
        _as_database(db),
        container_uuid=values["container_uuid"],
        dataset_uuid=values["dataset_uuid"],
        confirm_doi=values["confirm_doi"],
        expected_doi=values["expected_doi"],
        admin_uuid=ADMIN_UUID,
        owner_account_uuid=values.get("owner_account_uuid"),
    )


@pytest.mark.parametrize("owner", [None, OWNER_UUID], ids=["no-owner", "owner"])
@pytest.mark.parametrize(
    "versions",
    [ONE_VERSION, [], None],
    ids=["one-version", "no-versions", "versions-unknown"],
)
def test_a_dataset_is_retracted(versions: list[_Record] | None, owner: str | None) -> None:
    """Only more than one published version stops a retraction. The database
    is told who retracted the dataset, and whose dataset it is."""
    db = _FakeDB(versions=versions)
    _retract(db, owner_account_uuid=owner)
    assert db.calls == [
        VERSIONS_LOOKUP,
        ("admin_retract_dataset", CONTAINER_UUID, DATASET_UUID, ADMIN_UUID, owner),
    ]


def test_spaces_around_the_dois_do_not_count() -> None:
    db = _FakeDB()
    _retract(db, confirm_doi=f" {DOI} ", expected_doi=f"{DOI} ")
    assert db.calls[-1][0] == "admin_retract_dataset"


_MISSING = "Missing container_uuid, dataset_uuid, confirm_doi or expected_doi."


@pytest.mark.parametrize(
    "changes, message, code",
    [
        ({"container_uuid": None}, _MISSING, "MissingRequiredField"),
        ({"dataset_uuid": None}, _MISSING, "MissingRequiredField"),
        ({"confirm_doi": None}, _MISSING, "MissingRequiredField"),
        ({"expected_doi": None}, _MISSING, "MissingRequiredField"),
        ({"container_uuid": "x", "dataset_uuid": None}, _MISSING, "MissingRequiredField"),
        ({"container_uuid": "x"}, "Invalid container_uuid.", "InvalidUuid"),
        ({"container_uuid": "x", "dataset_uuid": "x"}, "Invalid container_uuid.", "InvalidUuid"),
        ({"dataset_uuid": "x"}, "Invalid dataset_uuid.", "InvalidUuid"),
        ({"owner_account_uuid": "x"}, "Invalid owner_account_uuid.", "InvalidUuid"),
        (
            {"owner_account_uuid": "x", "confirm_doi": "10.5074/other"},
            "Invalid owner_account_uuid.",
            "InvalidUuid",
        ),
        (
            {"confirm_doi": "10.5074/other"},
            "Confirmation DOI does not match the dataset DOI.",
            "ConfirmationMismatch",
        ),
    ],
    ids=[
        "no-container",
        "no-dataset",
        "no-confirm-doi",
        "no-expected-doi",
        "invalid-container-and-no-dataset",
        "invalid-container",
        "invalid-container-and-dataset",
        "invalid-dataset",
        "invalid-owner",
        "invalid-owner-and-other-doi",
        "other-doi",
    ],
)
def test_a_retraction_is_refused_before_the_lookup(
    changes: dict[str, str | None], message: str, code: str
) -> None:
    """Missing values first, then the UUIDs, then the DOIs. Nothing is
    looked up or changed."""
    db = _FakeDB(versions=TWO_VERSIONS)
    with pytest.raises(ChangeRefusedError) as refusal:
        _retract(db, **changes)
    assert (str(refusal.value), refusal.value.code) == (message, code)
    assert db.calls == []


def test_a_dataset_with_several_versions_is_not_retracted() -> None:
    db = _FakeDB(versions=TWO_VERSIONS)
    with pytest.raises(ChangeRefusedError) as refusal:
        _retract(db)
    assert (str(refusal.value), refusal.value.code) == (
        "This dataset has more than one published version and cannot be retracted via this tool.",
        "MultipleVersions",
    )
    assert db.calls == [VERSIONS_LOOKUP]


def test_a_retraction_the_database_did_not_store() -> None:
    db = _FakeDB(retract_ok=False)
    with pytest.raises(ChangeFailedError):
        _retract(db)
    assert db.calls[-1] == ("admin_retract_dataset", CONTAINER_UUID, DATASET_UUID, ADMIN_UUID, None)


# ---------------------------------------------------------------------------
# Removing files
# ---------------------------------------------------------------------------

REMOVAL: dict[str, Any] = {
    "container_uuid": CONTAINER_UUID,
    "dataset_uuid": DATASET_UUID,
    "confirm_doi": DOI,
    "expected_doi": DOI,
    "file_uuids": [FILE_A["uuid"]],
}


def _remove(db: _FakeDB, **changes: Any) -> None:
    """Remove files with the values of REMOVAL, CHANGES replacing some."""
    values = {**REMOVAL, **changes}
    published_datasets.remove_files(
        _as_database(db),
        container_uuid=values["container_uuid"],
        dataset_uuid=values["dataset_uuid"],
        confirm_doi=values["confirm_doi"],
        expected_doi=values["expected_doi"],
        file_uuids=values["file_uuids"],
        admin_uuid=ADMIN_UUID,
        owner_account_uuid=values.get("owner_account_uuid"),
    )


@pytest.mark.parametrize("owner", [None, OWNER_UUID], ids=["no-owner", "owner"])
def test_files_are_removed(caplog: pytest.LogCaptureFixture, owner: str | None) -> None:
    """The version is looked up in its container, not from the cache, then
    its files. The database is told who removed the files, and whose dataset
    it is. Nothing is logged: the database logs the removal itself."""
    db = _FakeDB()
    with caplog.at_level(logging.INFO, logger=published_datasets.__name__):
        _remove(db, owner_account_uuid=owner)
    assert db.calls == [
        VERSION_LOOKUP,
        FILES_LOOKUP,
        (
            "admin_remove_files_from_version",
            CONTAINER_UUID,
            DATASET_UUID,
            [FILE_A["uuid"]],
            ADMIN_UUID,
            owner,
        ),
    ]
    assert caplog.record_tuples == []


def test_spaces_around_the_dois_do_not_count_for_a_removal() -> None:
    """Also not when the DOI is compared with the version's DOI."""
    db = _FakeDB()
    _remove(db, confirm_doi=f" {DOI} ", expected_doi=f"{DOI} ")
    assert db.calls[-1][0] == "admin_remove_files_from_version"


_OTHER_DOI = "10.5074/other"


@pytest.mark.parametrize(
    "changes, message, code",
    [
        ({"container_uuid": None}, _MISSING, "MissingRequiredField"),
        ({"dataset_uuid": None}, _MISSING, "MissingRequiredField"),
        ({"confirm_doi": None}, _MISSING, "MissingRequiredField"),
        ({"expected_doi": None}, _MISSING, "MissingRequiredField"),
        ({"container_uuid": "x", "file_uuids": []}, "Invalid container_uuid.", "InvalidUuid"),
        ({"dataset_uuid": "x"}, "Invalid dataset_uuid.", "InvalidUuid"),
        (
            {"owner_account_uuid": "x", "file_uuids": []},
            "Invalid owner_account_uuid.",
            "InvalidUuid",
        ),
        (
            {"file_uuids": [], "confirm_doi": _OTHER_DOI},
            "No files selected.",
            "MissingRequiredField",
        ),
        (
            {"file_uuids": [FILE_A["uuid"], "x"], "confirm_doi": _OTHER_DOI},
            "Invalid file uuid in selection.",
            "InvalidUuid",
        ),
        ({"file_uuids": [5]}, "Invalid file uuid in selection.", "InvalidUuid"),
        (
            {"confirm_doi": _OTHER_DOI},
            "Confirmation DOI does not match the dataset DOI.",
            "ConfirmationMismatch",
        ),
    ],
    ids=[
        "no-container",
        "no-dataset",
        "no-confirm-doi",
        "no-expected-doi",
        "invalid-container-and-no-files",
        "invalid-dataset",
        "invalid-owner-and-no-files",
        "no-files-and-other-doi",
        "invalid-file-and-other-doi",
        "number-as-file",
        "other-doi",
    ],
)
def test_a_removal_is_refused_before_the_lookup(
    changes: dict[str, Any], message: str, code: str
) -> None:
    """Missing values first, then the UUIDs, then the files, then the DOIs.
    Nothing is looked up or changed."""
    db = _FakeDB()
    with pytest.raises(ChangeRefusedError) as refusal:
        _remove(db, **changes)
    assert (str(refusal.value), refusal.value.code) == (message, code)
    assert db.calls == []


def test_a_version_that_is_not_found() -> None:
    """Not a published version of this container: nothing more is done."""
    db = _FakeDB(records=[])
    with pytest.raises(DatasetNotFoundError):
        _remove(db)
    assert db.calls == [VERSION_LOOKUP]


def test_a_version_whose_doi_has_changed() -> None:
    """The administrator confirmed another DOI than the version has now."""
    db = _FakeDB(records=[{**VERSION_RECORD, "doi": "10.5074/d.v9"}])
    with pytest.raises(ChangeRefusedError) as refusal:
        _remove(db)
    assert (str(refusal.value), refusal.value.code) == (
        "The dataset DOI has changed; reload and try again.",
        "ConfirmationMismatch",
    )
    assert db.calls == [VERSION_LOOKUP]


@pytest.mark.parametrize(
    "files, file_uuids",
    [
        (FILES, [FILE_A["uuid"], "cccccccc-cccc-4ccc-8ccc-cccccccccccc"]),
        (None, [FILE_A["uuid"]]),
    ],
    ids=["one-unknown", "version-without-files"],
)
def test_only_files_of_the_version_are_removed(
    files: list[_Record] | None, file_uuids: list[str]
) -> None:
    """A version the database gives no files for has none to remove."""
    db = _FakeDB(files=files)
    with pytest.raises(ChangeRefusedError) as refusal:
        _remove(db, file_uuids=file_uuids)
    assert (str(refusal.value), refusal.value.code) == (
        "One or more selected files are not part of this version.",
        "UnknownFile",
    )
    assert db.calls == [VERSION_LOOKUP, FILES_LOOKUP]


@pytest.mark.parametrize(
    "fails_on, removed, named",
    [(FILE_A, 0, "a.csv"), (FILE_B, 1, FILE_B["uuid"])],
    ids=["named-file", "file-without-a-name"],
)
def test_a_partial_removal_is_audited(
    caplog: pytest.LogCaptureFixture, fails_on: _Record, removed: int, named: str
) -> None:
    """The removal stops at the file the database refuses. The audit line and
    the error say how many files were removed, and name the file it stopped
    at, or give its UUID when the file has no name."""
    db = _FakeDB(removal_fails_on=fails_on["uuid"])
    with caplog.at_level(logging.INFO, logger=published_datasets.__name__):
        with pytest.raises(PartialRemovalError) as failure:
            _remove(db, file_uuids=[FILE_A["uuid"], FILE_B["uuid"]])
    message = (
        f"Removed {removed} of 2 file(s), then failed on {named}. The removed files "
        "are detached; the rest were left in place."
    )
    assert str(failure.value) == message
    assert isinstance(failure.value, ChangeFailedError)
    assert caplog.record_tuples == [(published_datasets.__name__, logging.INFO + 6, message)]


# ---------------------------------------------------------------------------
# Licence
# ---------------------------------------------------------------------------


@pytest.fixture
def doi_records(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Replaces the DataCite update, in production. Each call is added to the
    fake database's calls, so a test sees the order of the licence writes and
    the DataCite updates. DataCite refuses the calls whose number is in
    ``refused`` (1 is the first call)."""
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


def _license_write(url: str | None, owner: str | None = None) -> _Call:
    """The admin_update_license call that writes URL."""
    return ("admin_update_license", CONTAINER_UUID, DATASET_UUID, url, ADMIN_UUID, owner)


# A licence change the service accepts, as keyword arguments.
LICENSE_CHANGE: dict[str, str | None] = {
    "container_uuid": CONTAINER_UUID,
    "dataset_uuid": DATASET_UUID,
    "new_license_url": CC0,
}


def _change_license(db: _FakeDB, **changes: str | None) -> None:
    """Change the licence with the values of LICENSE_CHANGE, CHANGES replacing some."""
    values = {**LICENSE_CHANGE, **changes}
    published_datasets.change_license(
        _as_database(db),
        container_uuid=values["container_uuid"],
        dataset_uuid=values["dataset_uuid"],
        new_license_url=values["new_license_url"],
        admin_uuid=ADMIN_UUID,
        owner_account_uuid=values.get("owner_account_uuid"),
    )


@pytest.mark.usefixtures("doi_records")
@pytest.mark.parametrize(
    "record, sent",
    [
        (LATEST_RECORD, [SEND_CONTAINER_DOI, SEND_VERSION_DOI]),
        ({**LATEST_RECORD, "container_doi": None}, [SEND_VERSION_DOI]),
    ],
    ids=["container-doi", "no-container-doi"],
)
@pytest.mark.parametrize("owner", [None, OWNER_UUID], ids=["no-owner", "owner"])
def test_the_licence_and_the_doi_records_are_changed(
    caplog: pytest.LogCaptureFixture, record: _Record, sent: list[_Call], owner: str | None
) -> None:
    """The catalogue is checked, the latest published version is looked up,
    the licence is written, then the DOI records are updated from the
    published version: the container DOI first. Nothing is logged."""
    db = _FakeDB(records=[record])
    with caplog.at_level(logging.INFO, logger=published_datasets.__name__):
        _change_license(db, owner_account_uuid=owner)
    assert db.calls == [("licenses",), LATEST_LOOKUP, _license_write(CC0, owner), *sent]
    assert caplog.record_tuples == []


@pytest.mark.usefixtures("doi_records")
@pytest.mark.parametrize(
    "in_production, in_preproduction",
    [(False, False), (True, True)],
    ids=["development", "preproduction"],
)
def test_outside_production_only_the_licence_is_written(
    monkeypatch: pytest.MonkeyPatch, in_production: bool, in_preproduction: bool
) -> None:
    monkeypatch.setattr(config, "in_production", in_production)
    monkeypatch.setattr(config, "in_preproduction", in_preproduction)
    db = _FakeDB(records=[LATEST_RECORD])
    _change_license(db)
    assert db.calls == [("licenses",), LATEST_LOOKUP, _license_write(CC0)]


_MISSING_LICENSE = "Missing container_uuid, dataset_uuid or new_license_url."
_UNKNOWN_LICENSE = "new_license_url is not in the configured license catalogue."


@pytest.mark.parametrize(
    "changes, message, code, looked_up",
    [
        ({"container_uuid": None}, _MISSING_LICENSE, "MissingRequiredField", []),
        ({"dataset_uuid": None}, _MISSING_LICENSE, "MissingRequiredField", []),
        ({"new_license_url": None}, _MISSING_LICENSE, "MissingRequiredField", []),
        (
            {"container_uuid": "x", "new_license_url": None},
            _MISSING_LICENSE,
            "MissingRequiredField",
            [],
        ),
        ({"container_uuid": "x"}, "Invalid container_uuid.", "InvalidUuid", []),
        ({"dataset_uuid": "x"}, "Invalid dataset_uuid.", "InvalidUuid", []),
        (
            {"owner_account_uuid": "x", "new_license_url": "https://example.org/l"},
            "Invalid owner_account_uuid.",
            "InvalidUuid",
            [],
        ),
        (
            {"new_license_url": "https://example.org/l"},
            _UNKNOWN_LICENSE,
            "UnknownLicense",
            [("licenses",)],
        ),
    ],
    ids=[
        "no-container",
        "no-dataset",
        "no-licence",
        "invalid-container-and-no-licence",
        "invalid-container",
        "invalid-dataset",
        "invalid-owner-and-unknown-licence",
        "unknown-licence",
    ],
)
def test_the_licence_change_is_refused(
    changes: dict[str, str | None], message: str, code: str, looked_up: list[_Call]
) -> None:
    """Missing values first, then the UUIDs, then the licence catalogue.
    Nothing is changed."""
    db = _FakeDB(records=[LATEST_RECORD])
    with pytest.raises(ChangeRefusedError) as refusal:
        _change_license(db, **changes)
    assert (str(refusal.value), refusal.value.code) == (message, code)
    assert db.calls == looked_up


def test_a_version_that_is_not_the_latest_published_one() -> None:
    db = _FakeDB(records=[])
    with pytest.raises(DatasetNotFoundError):
        _change_license(db)
    assert db.calls == [("licenses",), LATEST_LOOKUP]


@pytest.mark.usefixtures("doi_records")
def test_a_licence_the_database_did_not_store() -> None:
    """Nothing is sent to DataCite, and there is nothing to undo."""
    db = _FakeDB(records=[LATEST_RECORD], license_write_ok=False)
    with pytest.raises(ChangeFailedError) as failure:
        _change_license(db)
    assert type(failure.value) is ChangeFailedError
    assert db.calls == [("licenses",), LATEST_LOOKUP, _license_write(CC0)]


def _undo_lines(failed_name: str) -> list[tuple[str, int, str]]:
    """The log lines of an undo that worked."""
    return [
        (
            published_datasets.__name__,
            logging.ERROR,
            f"Updating DOI record {failed_name} failed; reverting the licence change for "
            f"{DATASET_UUID}.",
        ),
        (
            published_datasets.__name__,
            logging.INFO + 6,
            f"Undid the licence change for {DATASET_UUID} because DOI record {failed_name} "
            "could not be updated.",
        ),
    ]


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
    doi_records: SimpleNamespace,
    caplog: pytest.LogCaptureFixture,
    record: _Record,
    refused: set[int],
    calls: list[_Call],
    failed_name: str,
) -> None:
    """The previous licence is written back before the accepted records are
    sent again, so they are built from it. The log names the record DataCite
    refused."""
    doi_records.refused = refused
    db = _FakeDB(records=[record])
    with caplog.at_level(logging.INFO, logger=published_datasets.__name__):
        with pytest.raises(ChangeUndoneError):
            _change_license(db)
    assert db.calls == [("licenses",), LATEST_LOOKUP, *calls]
    assert caplog.record_tuples == _undo_lines(failed_name)


@pytest.mark.parametrize(
    "refused, undo_ok, calls, failed_name, message",
    [
        # DataCite refuses the version record, then the container record when
        # it is sent again: that record keeps the new licence.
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
            f"The licence for {DATASET_UUID} was reverted, but DOI record {CONTAINER_DOI} still "
            "states the new licence; they are now out of step.",
        ),
        # The database cannot write the previous licence back.
        (
            {1},
            False,
            [_license_write(CC0), SEND_CONTAINER_DOI, _license_write(CC_BY)],
            CONTAINER_DOI,
            f"Reverting the licence for {DATASET_UUID} ALSO failed; the licence and the DOI "
            "records are now out of step.",
        ),
    ],
    ids=["resend-refused", "undo-not-written"],
)
def test_a_failed_undo(
    doi_records: SimpleNamespace,
    caplog: pytest.LogCaptureFixture,
    refused: set[int],
    undo_ok: bool,
    calls: list[_Call],
    failed_name: str,
    message: str,
) -> None:
    """The database and DataCite now state different licences. The audit
    line and the error say which."""
    doi_records.refused = refused
    db = _FakeDB(records=[LATEST_RECORD], license_undo_ok=undo_ok)
    with caplog.at_level(logging.INFO, logger=published_datasets.__name__):
        with pytest.raises(UndoFailedError) as failure:
            _change_license(db)
    assert str(failure.value) == message
    assert db.calls == [("licenses",), LATEST_LOOKUP, *calls]
    assert caplog.record_tuples == [
        _undo_lines(failed_name)[0],
        (published_datasets.__name__, logging.INFO + 6, message),
    ]


# ---------------------------------------------------------------------------
# Lookups
# ---------------------------------------------------------------------------

VERSION_1 = DATASET_UUID
VERSION_2 = "88888888-8888-4888-8888-888888888882"
VERSION_3 = "88888888-8888-4888-8888-888888888883"
OTHER_CONTAINER = "66666666-6666-4666-8666-666666666666"


class _LookupDB:
    """Gives VERSIONS for CONTAINER_UUID only, and records and files by dataset
    UUID. A version that is not in FILES gives None, as an unreadable one."""

    def __init__(
        self,
        found: Sequence[_Record] = (),
        versions: Sequence[_Record] | None = (),
        records: dict[str, _Record] | None = None,
        files: dict[str, list[_Record]] | None = None,
    ) -> None:
        self.found = found
        self.versions = versions
        self.records = records or {}
        self.files = files or {}
        self.queries: list[dict[str, Any]] = []
        self.containers: list[str] = []

    def datasets(self, **kwargs: Any) -> list[_Record]:
        self.queries.append(kwargs)
        if "dataset_uuid" in kwargs:
            record = self.records.get(kwargs["dataset_uuid"])
            return [] if record is None else [record]
        return list(self.found)

    def dataset_versions(self, container_uri: str) -> list[_Record] | None:
        self.containers.append(container_uri)
        if container_uri != f"container:{CONTAINER_UUID}" or self.versions is None:
            return None
        return list(self.versions)

    def dataset_files(
        self, dataset_uri: str, private_view: bool = False, limit: int | None = 10
    ) -> list[_Record] | None:
        assert private_view and limit is None
        return self.files.get(dataset_uri.removeprefix("dataset:"))


@pytest.mark.parametrize(
    "search_for, terms, raw",
    [
        ("Café data", ["Café", "data"], "Café data"),
        ('"exact phrase" title', ["exact phrase", "title"], '"exact phrase" title'),
        ('an "unclosed phrase', ["an", "unclosed", "phrase"], 'an "unclosed phrase'),
        ("(in brackets)", ["(in", "brackets)"], "(in brackets)"),
        ("<strong>bold</strong>", ["<strong>bold</strong>"], "bold"),
        ("   ", [], "   "),
        ("", [], None),
    ],
    ids=["words", "phrase", "unclosed-phrase", "brackets", "html", "spaces", "empty"],
)
def test_the_search_terms(search_for: str, terms: list[str], raw: str | None) -> None:
    """The latest published versions, at most 50, with every term in the title."""
    db = _LookupDB()
    assert published_datasets.search_datasets(cast(SparqlInterface, db), search_for) == []
    [query] = db.queries
    assert query["search_for"] == {"operator": "AND", "search_for": terms, "scope": ["title"]}
    assert query["search_for_raw"] == raw
    assert (query["is_latest"], query["is_published"], query["limit"]) == (True, True, 50)


def test_a_search_without_text_finds_any_dataset() -> None:
    db = _LookupDB()
    published_datasets.search_datasets(cast(SparqlInterface, db), None)
    assert (db.queries[0]["search_for"], db.queries[0]["search_for_raw"]) == (None, None)


def test_what_the_search_gives() -> None:
    """Each dataset with its number of versions: None when the versions cannot
    be read, or when it has no container. A field it does not have is None."""
    found = [
        {"uuid": VERSION_2, "container_uuid": CONTAINER_UUID, "title": "Found", "secret": "x"},
        {"uuid": "lost", "container_uuid": OTHER_CONTAINER},
        {"uuid": "orphan"},
    ]
    db = _LookupDB(found=found, versions=[{"uuid": VERSION_2}, {"uuid": VERSION_1}])
    rows = published_datasets.search_datasets(cast(SparqlInterface, db), "found")
    assert [(row["uuid"], row["version_count"]) for row in rows] == [
        (VERSION_2, 2),
        ("lost", None),
        ("orphan", None),
    ]
    # Without a container there is nothing to look up.
    assert db.containers == [f"container:{CONTAINER_UUID}", f"container:{OTHER_CONTAINER}"]
    assert (rows[0]["title"], rows[0]["license_url"]) == ("Found", None)
    assert "secret" not in rows[0]


def test_the_versions_with_their_files() -> None:
    """Only the highest number is the latest, whatever the order. A version
    without a record, without a number or with unreadable files still shows."""
    db = _LookupDB(
        versions=[
            {"uuid": VERSION_1, "version": 1, "posted_date": "2021-01-01"},
            {"uuid": VERSION_3, "version": 3},
            {"uuid": VERSION_2},
        ],
        records={VERSION_1: {"doi": DOI, "title": "First", "account_uuid": OWNER_UUID}},
        files={VERSION_1: [FILE_A, FILE_B], VERSION_3: []},
    )
    rows = published_datasets.versions_with_files(cast(SparqlInterface, db), CONTAINER_UUID)
    assert rows[0] == {
        "dataset_uuid": VERSION_1,
        "version": 1,
        "posted_date": "2021-01-01",
        "doi": DOI,
        "title": "First",
        "account_uuid": OWNER_UUID,
        "file_count": 2,
        "is_latest": False,
    }
    assert [(r["version"], r["doi"], r["file_count"], r["is_latest"]) for r in rows[1:]] == [
        (3, None, 0, True),
        (None, None, 0, False),
    ]
    # Not from the cache: the DOI is what the administrator confirms.
    assert all(query["use_cache"] is False for query in db.queries)


def test_the_files_of_a_version() -> None:
    """A file that other versions have too lists them in order. A file that is
    only in another version is left out."""
    only_in_3 = {"uuid": "cccccccc-cccc-4ccc-8ccc-cccccccccccc", "name": "c.csv"}
    db = _LookupDB(
        versions=[
            {"uuid": VERSION_3, "version": 3},
            {"uuid": VERSION_2, "version": 2},
            {"uuid": VERSION_1, "version": 1},
        ],
        files={VERSION_1: [FILE_A], VERSION_2: [FILE_A, FILE_B], VERSION_3: [FILE_A, only_in_3]},
    )
    rows = published_datasets.files_of_version(
        cast(SparqlInterface, db), container_uuid=CONTAINER_UUID, dataset_uuid=VERSION_2
    )
    assert [(row["uuid"], row["also_in_versions"]) for row in rows] == [
        (FILE_A["uuid"], [1, 3]),
        (FILE_B["uuid"], []),
    ]
    assert (rows[0]["name"], rows[0]["size"]) == ("a.csv", None)


@pytest.mark.parametrize("versions", [[], None], ids=["no-versions", "versions-unknown"])
def test_lookups_in_a_container_without_versions(versions: list[_Record] | None) -> None:
    db = cast(SparqlInterface, _LookupDB(versions=versions))
    assert published_datasets.versions_with_files(db, CONTAINER_UUID) == []
    assert (
        published_datasets.files_of_version(
            db, container_uuid=CONTAINER_UUID, dataset_uuid=VERSION_1
        )
        == []
    )


@pytest.mark.parametrize(
    "container_uuid, message, code",
    [
        (None, "Missing container_uuid.", "MissingRequiredField"),
        ("x", "Invalid container_uuid.", "InvalidUuid"),
    ],
    ids=["no-container", "invalid-container"],
)
def test_the_versions_lookup_is_refused(
    container_uuid: str | None, message: str, code: str
) -> None:
    with pytest.raises(ChangeRefusedError) as refusal:
        published_datasets.versions_with_files(cast(SparqlInterface, _LookupDB()), container_uuid)
    assert (str(refusal.value), refusal.value.code) == (message, code)


@pytest.mark.parametrize(
    "container_uuid, dataset_uuid, message, code",
    [
        ("x", None, "Missing container_uuid or dataset_uuid.", "MissingRequiredField"),
        (None, VERSION_1, "Missing container_uuid or dataset_uuid.", "MissingRequiredField"),
        ("x", "x", "Invalid container_uuid.", "InvalidUuid"),
        (CONTAINER_UUID, "x", "Invalid dataset_uuid.", "InvalidUuid"),
    ],
    ids=["no-dataset", "no-container", "invalid-both", "invalid-dataset"],
)
def test_the_files_lookup_is_refused(
    container_uuid: str | None, dataset_uuid: str | None, message: str, code: str
) -> None:
    """A missing value first, then the container, then the dataset."""
    with pytest.raises(ChangeRefusedError) as refusal:
        published_datasets.files_of_version(
            cast(SparqlInterface, _LookupDB()),
            container_uuid=container_uuid,
            dataset_uuid=dataset_uuid,
        )
    assert (str(refusal.value), refusal.value.code) == (message, code)
