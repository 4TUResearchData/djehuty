"""Find datasets and create dataset drafts."""

import logging
from enum import Enum, auto

from djehuty.services.drafts import add_self
from djehuty.utils.convenience import parses_to_int, pretty_print_size, value_or, value_or_none
from djehuty.web import validator

logger = logging.getLogger(__name__)


class VersionOutcome(Enum):
    DRAFT_READY = auto()
    DELETED_DRAFT_EXISTS = auto()
    FAILED = auto()


def dataset_by_id_or_uuid(
    db, identifier, account_uuid, is_published, is_deleted=False, use_cache=True
) -> dict | None:
    """Return a dataset of the account by numeric ID or container UUID, or None.

    Pass ``is_deleted=None`` to include soft-deleted drafts.
    """
    if parses_to_int(identifier):
        key = {"dataset_id": int(identifier)}
    elif validator.is_valid_uuid(identifier):
        key = {"container_uuid": identifier}
    else:
        return None

    try:
        return db.datasets(
            **key,
            account_uuid=account_uuid,
            is_published=is_published,
            is_deleted=is_deleted,
            use_cache=use_cache,
            limit=1,
        )[0]
    except IndexError:
        return None


def add_storage_usage(db, datasets: list) -> None:
    """Set the storage used by the files of each dataset, as readable text."""
    for dataset in datasets:
        used = 0
        if not value_or(dataset, "is_metadata_record", False):
            used = db.dataset_storage_used(dataset["uuid"])
        dataset["storage_used"] = pretty_print_size(used)


def new_dataset(db, account_uuid) -> str | None:
    """Create a draft dataset and return its container UUID, or None on failure."""
    account = db.account_by_uuid(account_uuid)
    container_uuid, dataset_uuid = db.insert_dataset(
        title="Untitled item",
        account_uuid=account_uuid,
        group_id=value_or_none(account, "group_id"),
    )
    if container_uuid is None or dataset_uuid is None:
        return None
    add_self(db, dataset_uuid, account_uuid, "authors")
    return container_uuid


def new_dataset_version(db, container_uuid, account_uuid) -> VersionOutcome:
    """Create a draft from the published dataset unless there is one already."""
    draft = dataset_by_id_or_uuid(
        db, container_uuid, account_uuid, is_published=False, is_deleted=None, use_cache=False
    )
    if value_or(draft, "is_deleted", False):
        logger.info("Refusing to create a draft while a deleted one exists.")
        return VersionOutcome.DELETED_DRAFT_EXISTS
    if draft is not None:
        logger.info("Refusing to create two drafts for one dataset.")
        return VersionOutcome.DRAFT_READY
    if db.create_draft_from_published_dataset(container_uuid, account_uuid=account_uuid) is None:
        logger.info("There is no draft dataset.")
        return VersionOutcome.FAILED
    return VersionOutcome.DRAFT_READY
