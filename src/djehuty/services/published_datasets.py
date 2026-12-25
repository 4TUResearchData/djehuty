"""Finding and changing published datasets, ported from legacy wsgi.py.

The caller checks the privilege and reads the request body. It turns
``ChangeRefusedError`` into a 400 with its code, ``DatasetNotFoundError`` into a
404, ``ChangeUndoneError`` into a 502 and ``ChangeFailedError`` into a 500.
"""

import logging
import re
from typing import Any, NoReturn

from djehuty.services import datacite
from djehuty.utils.convenience import audit, html_to_plaintext, value_or_none
from djehuty.utils.rdf import uuid_to_uri
from djehuty.web import validator
from djehuty.web.config import config
from djehuty.web.database import SparqlInterface

_log = logging.getLogger(__name__)


class ChangeRefusedError(ValueError):
    """Raised when a change or a lookup cannot go ahead. The message says why."""

    def __init__(self, message: str, code: str) -> None:
        super().__init__(message, code)
        self.message = message
        self.code = code

    def __str__(self) -> str:
        return self.message


class ChangeFailedError(RuntimeError):
    """Raised when the database did not store the change."""


class PartialRemovalError(ChangeFailedError):
    """Raised when the database stopped partway through a removal. The message says how far."""


class UndoFailedError(ChangeFailedError):
    """Raised, after an audit line, when undoing a change failed too."""


class ChangeUndoneError(RuntimeError):
    """Raised when DataCite refused a DOI record, so the change was undone."""


class DatasetNotFoundError(LookupError):
    """Raised when the dataset is not a published version of the container."""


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


def remove_files(
    db: SparqlInterface,
    *,
    container_uuid: str | None,
    dataset_uuid: str | None,
    confirm_doi: str | None,
    expected_doi: str | None,
    file_uuids: list[object],
    admin_uuid: str | None,
    owner_account_uuid: str | None = None,
) -> None:
    """Remove FILE_UUIDS from the published version DATASET_UUID of CONTAINER_UUID.

    Raises ChangeRefusedError when a check fails, DatasetNotFoundError when the
    version is not found, and PartialRemovalError, after an audit line, when
    the database stopped partway.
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
    if not file_uuids:
        raise ChangeRefusedError("No files selected.", "MissingRequiredField")
    if not all(validator.is_valid_uuid(file_uuid) for file_uuid in file_uuids):
        raise ChangeRefusedError("Invalid file uuid in selection.", "InvalidUuid")
    if confirm_doi.strip() != expected_doi.strip():
        raise ChangeRefusedError(
            "Confirmation DOI does not match the dataset DOI.", "ConfirmationMismatch"
        )

    records = db.datasets(
        dataset_uuid=dataset_uuid,
        container_uuid=container_uuid,
        is_published=True,
        use_cache=False,
        limit=1,
    )
    if not records:
        raise DatasetNotFoundError(dataset_uuid)
    if value_or_none(records[0], "doi") != expected_doi.strip():
        raise ChangeRefusedError(
            "The dataset DOI has changed; reload and try again.", "ConfirmationMismatch"
        )

    version_files = (
        db.dataset_files(
            dataset_uri=uuid_to_uri(dataset_uuid, "dataset"), private_view=True, limit=None
        )
        or []
    )
    known_uuids = {file.get("uuid") for file in version_files}
    if any(file_uuid not in known_uuids for file_uuid in file_uuids):
        raise ChangeRefusedError(
            "One or more selected files are not part of this version.", "UnknownFile"
        )

    removed, failed_file_uuid = db.admin_remove_files_from_version(
        container_uuid, dataset_uuid, file_uuids, admin_uuid, owner_account_uuid=owner_account_uuid
    )
    if failed_file_uuid is None:
        return

    failed_name = failed_file_uuid
    for file in version_files:
        if file.get("uuid") == failed_file_uuid:
            failed_name = file.get("name") or failed_file_uuid
            break
    message = (
        f"Removed {removed} of {len(file_uuids)} file(s), then failed on {failed_name}. "
        "The removed files are detached; the rest were left in place."
    )
    audit(message, _log)
    raise PartialRemovalError(message)


_DoiTarget = tuple[int | None, str | None]


def _doi_target_name(target: _DoiTarget) -> str:
    """Port of legacy ``__doi_target_name``."""
    doi_version, doi_override = target
    return doi_override or f"version {doi_version}"


def _send_license_doi_records(
    db: SparqlInterface, container_uuid: str, version: int | None, container_doi: str | None
) -> tuple[list[_DoiTarget], _DoiTarget | None]:
    """Port of legacy ``__send_license_doi_records``.

    Sends the container DOI record, if the dataset has one, then the version
    DOI record. The container DOI must be passed, or the version DOI would be
    sent twice. Returns the records DataCite accepted, and the first one it
    refused (None when it accepted all).
    """
    targets: list[_DoiTarget] = [(version, None)]
    if container_doi:
        targets.insert(0, (None, container_doi))

    sent: list[_DoiTarget] = []
    for target in targets:
        doi_version, doi_override = target
        if not datacite.update_item_doi(
            db,
            container_uuid,
            item_type="dataset",
            version=doi_version,
            from_draft=False,
            doi=doi_override,
        ):
            return sent, target
        sent.append(target)

    return sent, None


def _undo_license_change(
    db: SparqlInterface,
    container_uuid: str,
    dataset_uuid: str,
    previous_license_url: str | None,
    admin_uuid: str | None,
    owner_account_uuid: str | None,
    sent: list[_DoiTarget],
    first_failed: _DoiTarget,
) -> NoReturn:
    """Port of legacy ``__undo_license_change``.

    Writes the previous licence back, then sends the records DataCite already
    accepted again. Raises ChangeUndoneError when that worked, and
    UndoFailedError when it did not.
    """
    failed_name = _doi_target_name(first_failed)
    _log.error(
        "Updating DOI record %s failed; reverting the licence change for %s.",
        failed_name,
        dataset_uuid,
    )

    # previous_license_url is None for a dataset that had no licence: writing
    # None clears the new licence again.
    if not db.admin_update_license(
        container_uuid,
        dataset_uuid,
        previous_license_url,
        admin_uuid,
        owner_account_uuid=owner_account_uuid,
    ):
        message = (
            f"Reverting the licence for {dataset_uuid} ALSO failed; "
            "the licence and the DOI records are now out of step."
        )
        audit(message, _log)
        raise UndoFailedError(message)

    for target in sent:
        doi_version, doi_override = target
        if not datacite.update_item_doi(
            db,
            container_uuid,
            item_type="dataset",
            version=doi_version,
            from_draft=False,
            doi=doi_override,
        ):
            message = (
                f"The licence for {dataset_uuid} was reverted, but DOI record "
                f"{_doi_target_name(target)} still states the new "
                "licence; they are now out of step."
            )
            audit(message, _log)
            raise UndoFailedError(message)

    audit(
        f"Undid the licence change for {dataset_uuid} because DOI "
        f"record {failed_name} could not be updated.",
        _log,
    )
    raise ChangeUndoneError(f"DOI record {failed_name} could not be updated.")


def change_license(
    db: SparqlInterface,
    *,
    container_uuid: str | None,
    dataset_uuid: str | None,
    new_license_url: str | None,
    admin_uuid: str | None,
    owner_account_uuid: str | None = None,
) -> None:
    """Change the licence of DATASET_UUID, the latest published version of CONTAINER_UUID.

    In production, its DOI records are updated too, and the change is undone
    when DataCite refuses one. Raises ChangeRefusedError when a check fails,
    DatasetNotFoundError when the version is not found, ChangeFailedError
    when the database did not store the licence, ChangeUndoneError when the
    change was undone, and UndoFailedError, after an audit line, when the undo
    failed too.
    """
    if container_uuid is None or dataset_uuid is None or new_license_url is None:
        raise ChangeRefusedError(
            "Missing container_uuid, dataset_uuid or new_license_url.", "MissingRequiredField"
        )
    if not validator.is_valid_uuid(container_uuid):
        raise ChangeRefusedError("Invalid container_uuid.", "InvalidUuid")
    if not validator.is_valid_uuid(dataset_uuid):
        raise ChangeRefusedError("Invalid dataset_uuid.", "InvalidUuid")
    if owner_account_uuid is not None and not validator.is_valid_uuid(owner_account_uuid):
        raise ChangeRefusedError("Invalid owner_account_uuid.", "InvalidUuid")

    allowed_urls = {row.get("url") for row in (db.licenses() or [])}
    if new_license_url not in allowed_urls:
        raise ChangeRefusedError(
            "new_license_url is not in the configured license catalogue.", "UnknownLicense"
        )

    records = db.datasets(
        dataset_uuid=dataset_uuid,
        container_uuid=container_uuid,
        is_published=True,
        is_latest=True,
        use_cache=False,
        limit=1,
    )
    if not records:
        raise DatasetNotFoundError(dataset_uuid)
    previous_license_url = value_or_none(records[0], "license_url")
    version = value_or_none(records[0], "version")
    container_doi = value_or_none(records[0], "container_doi")

    if not db.admin_update_license(
        container_uuid,
        dataset_uuid,
        new_license_url,
        admin_uuid,
        owner_account_uuid=owner_account_uuid,
    ):
        raise ChangeFailedError("The database did not store the licence.")

    if config.in_production and not config.in_preproduction:
        sent, first_failed = _send_license_doi_records(db, container_uuid, version, container_doi)
        if first_failed is not None:
            _undo_license_change(
                db,
                container_uuid,
                dataset_uuid,
                previous_license_url,
                admin_uuid,
                owner_account_uuid,
                sent,
                first_failed,
            )


def search_datasets(db: SparqlInterface, search_for: str | None) -> list[dict[str, Any]]:
    """The latest published version of each dataset whose title matches, at most 50.

    SEARCH_FOR is split into words and "quoted phrases", which must all be in
    the title. None finds any dataset.
    """
    search_query = None
    if search_for is not None:
        # Split on spaces, but keep a "quoted phrase" together, without the
        # quotes. Brackets do not group words: the first part of the pattern
        # already takes the "(", so the last part never matches, as in legacy.
        search_terms = re.findall(r'[^" ]+|"[^"]+"|\([^)]+\)', search_for)
        search_query = {
            "operator": "AND",
            "search_for": [term.strip('"') for term in search_terms],
            "scope": ["title"],
        }
    records = db.datasets(
        search_for=search_query,
        search_for_raw=html_to_plaintext(search_for) if search_for else None,
        is_latest=True,
        is_published=True,
        limit=50,
    )

    output = []
    for dataset in records:
        container_uuid = dataset.get("container_uuid")
        version_count = None
        if container_uuid is not None:
            versions = db.dataset_versions(container_uri=uuid_to_uri(container_uuid, "container"))
            version_count = len(versions) if versions is not None else None
        output.append(
            {
                "uuid": dataset.get("uuid"),
                "container_uuid": container_uuid,
                "account_uuid": dataset.get("account_uuid"),
                "title": dataset.get("title"),
                "doi": dataset.get("doi"),
                "version": dataset.get("version"),
                "published_date": dataset.get("published_date"),
                "version_count": version_count,
                "is_embargoed": dataset.get("is_embargoed"),
                "embargo_until_date": dataset.get("embargo_until_date"),
                "embargo_type": dataset.get("embargo_type"),
                "embargo_title": dataset.get("embargo_title"),
                "embargo_reason": dataset.get("embargo_reason"),
                "license_url": dataset.get("license_url"),
                "license_name": dataset.get("license_name"),
            }
        )
    return output


def versions_with_files(db: SparqlInterface, container_uuid: str | None) -> list[dict[str, Any]]:
    """The published versions of CONTAINER_UUID, each with its DOI and number of files.

    Raises ChangeRefusedError for a missing or an invalid UUID.
    """
    if container_uuid is None:
        raise ChangeRefusedError("Missing container_uuid.", "MissingRequiredField")
    if not validator.is_valid_uuid(container_uuid):
        raise ChangeRefusedError("Invalid container_uuid.", "InvalidUuid")

    versions = db.dataset_versions(container_uri=uuid_to_uri(container_uuid, "container")) or []
    version_numbers = [v.get("version") for v in versions if v.get("version") is not None]
    latest_version = max(version_numbers, default=None)

    output = []
    for version in versions:
        dataset_uuid = version.get("uuid")
        records = db.datasets(
            dataset_uuid=dataset_uuid, is_published=True, use_cache=False, limit=1
        )
        record = records[0] if records else {}
        files = db.dataset_files(
            dataset_uri=uuid_to_uri(dataset_uuid, "dataset"), private_view=True, limit=None
        )
        output.append(
            {
                "dataset_uuid": dataset_uuid,
                "version": version.get("version"),
                "posted_date": version.get("posted_date"),
                "doi": record.get("doi"),
                "title": record.get("title"),
                "account_uuid": record.get("account_uuid"),
                "file_count": len(files) if files is not None else 0,
                "is_latest": version.get("version") == latest_version,
            }
        )
    return output


def files_of_version(
    db: SparqlInterface, *, container_uuid: str | None, dataset_uuid: str | None
) -> list[dict[str, Any]]:
    """The files of the published version DATASET_UUID of CONTAINER_UUID.

    For each file, ``also_in_versions`` lists the other versions that have
    it: removing it from this version leaves it there. Raises
    ChangeRefusedError for a missing or an invalid UUID.
    """
    if container_uuid is None or dataset_uuid is None:
        raise ChangeRefusedError("Missing container_uuid or dataset_uuid.", "MissingRequiredField")
    if not validator.is_valid_uuid(container_uuid):
        raise ChangeRefusedError("Invalid container_uuid.", "InvalidUuid")
    if not validator.is_valid_uuid(dataset_uuid):
        raise ChangeRefusedError("Invalid dataset_uuid.", "InvalidUuid")

    versions = db.dataset_versions(container_uri=uuid_to_uri(container_uuid, "container"))

    target_files = []
    shared: dict[str, list[int]] = {}
    for version in versions or []:
        version_dataset_uuid = version.get("uuid")
        files = db.dataset_files(
            dataset_uri=uuid_to_uri(version_dataset_uuid, "dataset"), private_view=True, limit=None
        )
        for file in files or []:
            if version_dataset_uuid == dataset_uuid:
                target_files.append(file)
            else:
                shared.setdefault(file.get("uuid"), []).append(version.get("version"))

    return [
        {
            "uuid": file.get("uuid"),
            "name": file.get("name"),
            "size": file.get("size"),
            "is_link_only": file.get("is_link_only"),
            "computed_md5": file.get("computed_md5"),
            "also_in_versions": sorted(shared.get(file.get("uuid"), [])),
        }
        for file in target_files
    ]
