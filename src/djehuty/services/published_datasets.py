"""Changing published datasets, ported from legacy wsgi.py.

The caller checks the privilege and reads the request body. It turns
``ChangeRefusedError`` into a 400 with its code, ``ChangeFailedError`` into a 500.
"""

from djehuty.utils.rdf import uuid_to_uri
from djehuty.web import validator
from djehuty.web.database import SparqlInterface


class ChangeRefusedError(ValueError):
    """Raised when the change cannot go ahead. The message says why."""

    def __init__(self, message: str, code: str) -> None:
        super().__init__(message, code)
        self.message = message
        self.code = code

    def __str__(self) -> str:
        return self.message


class ChangeFailedError(RuntimeError):
    """Raised when the database did not store the change."""


def change_embargo(
    db: SparqlInterface, *, dataset_uuid: str | None, embargo_until_date: str | None
) -> None:
    """Set the embargo end date of DATASET_UUID.

    Raises ChangeRefusedError for a missing value or an invalid UUID. As in
    legacy, the result is not checked.
    """
    if dataset_uuid is None or embargo_until_date is None:
        raise ChangeRefusedError(
            "Missing dataset_uuid or embargo_until_date.", "MissingRequiredField"
        )
    if not validator.is_valid_uuid(dataset_uuid):
        raise ChangeRefusedError("Invalid dataset_uuid.", "InvalidUuid")

    db.admin_update_embargo(dataset_uuid, embargo_until_date)


def retract_dataset(
    db: SparqlInterface,
    *,
    container_uuid: str | None,
    dataset_uuid: str | None,
    confirm_doi: str | None,
    expected_doi: str | None,
    admin_uuid: str | None,
    owner_account_uuid: str | None = None,
) -> None:
    """Retract DATASET_UUID of CONTAINER_UUID.

    Raises ChangeRefusedError when a check fails, and ChangeFailedError when
    the database did not store the retraction.
    """
    if (
        container_uuid is None
        or dataset_uuid is None
        or confirm_doi is None
        or expected_doi is None
    ):
        raise ChangeRefusedError(
            "Missing container_uuid, dataset_uuid, confirm_doi or expected_doi.",
            "MissingRequiredField",
        )
    if not validator.is_valid_uuid(container_uuid):
        raise ChangeRefusedError("Invalid container_uuid.", "InvalidUuid")
    if not validator.is_valid_uuid(dataset_uuid):
        raise ChangeRefusedError("Invalid dataset_uuid.", "InvalidUuid")
    if owner_account_uuid is not None and not validator.is_valid_uuid(owner_account_uuid):
        raise ChangeRefusedError("Invalid owner_account_uuid.", "InvalidUuid")
    if confirm_doi.strip() != expected_doi.strip():
        raise ChangeRefusedError(
            "Confirmation DOI does not match the dataset DOI.", "ConfirmationMismatch"
        )

    # A failed lookup gives an empty list, which does not stop the retraction.
    versions = db.dataset_versions(container_uri=uuid_to_uri(container_uuid, "container"))
    if versions is not None and len(versions) > 1:
        raise ChangeRefusedError(
            "This dataset has more than one published version and cannot be retracted "
            "via this tool.",
            "MultipleVersions",
        )

    if not db.admin_retract_dataset(
        container_uuid, dataset_uuid, admin_uuid, owner_account_uuid=owner_account_uuid
    ):
        raise ChangeFailedError("The database did not store the retraction.")
