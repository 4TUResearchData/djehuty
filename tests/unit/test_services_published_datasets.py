"""Unit tests for djehuty.services.published_datasets."""

import copy
import logging
import pickle
from collections.abc import Callable, Sequence
from typing import Any, cast

import pytest

from djehuty.services import published_datasets
from djehuty.services.published_datasets import (
    ChangeFailedError,
    ChangeRefusedError,
    DatasetNotFoundError,
    PartialRemovalError,
)
from djehuty.utils import convenience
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
    ) -> None:
        self.calls: list[_Call] = []
        self.versions = versions
        self.embargo_ok = embargo_ok
        self.retract_ok = retract_ok
        self.records = list(records)
        self.files = files
        self.removal_fails_on = removal_fails_on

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
