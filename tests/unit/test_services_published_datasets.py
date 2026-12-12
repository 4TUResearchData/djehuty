"""Unit tests for djehuty.services.published_datasets."""

import copy
import pickle
from collections.abc import Callable
from typing import Any, cast

import pytest

from djehuty.services import published_datasets
from djehuty.services.published_datasets import ChangeFailedError, ChangeRefusedError
from djehuty.web.database import SparqlInterface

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


class _FakeDB:
    """Stores nothing; ``calls`` lists what was asked for, in order."""

    def __init__(
        self,
        versions: list[_Record] | None = ONE_VERSION,
        embargo_ok: bool = True,
        retract_ok: bool = True,
    ) -> None:
        self.calls: list[_Call] = []
        self.versions = versions
        self.embargo_ok = embargo_ok
        self.retract_ok = retract_ok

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
