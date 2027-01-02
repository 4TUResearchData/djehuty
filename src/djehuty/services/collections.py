"""Find collections and create collection drafts."""

import logging

from djehuty.services.drafts import add_self
from djehuty.utils.convenience import parses_to_int
from djehuty.web import validator

logger = logging.getLogger(__name__)


def collection_by_id_or_uuid(
    db, identifier, account_uuid, is_published, use_cache=True
) -> dict | None:
    """Return a collection of the account by numeric ID or container UUID, or None."""
    if parses_to_int(identifier):
        key = {"collection_id": int(identifier)}
    elif validator.is_valid_uuid(identifier):
        key = {"container_uuid": identifier}
    else:
        return None

    try:
        return db.collections(
            **key,
            account_uuid=account_uuid,
            is_published=is_published,
            use_cache=use_cache,
            limit=1,
        )[0]
    except IndexError:
        return None


def add_item_counts(db, collections: list) -> None:
    """Set the number of datasets and physical samples on each collection."""
    uris = [collection["uri"] for collection in collections]
    dataset_counts = db.collections_dataset_counts(uris)
    sample_counts = db.collections_physical_sample_counts(uris)
    for collection in collections:
        collection["number_of_datasets"] = dataset_counts.get(collection["uri"], 0)
        collection["number_of_physical_samples"] = sample_counts.get(collection["uri"], 0)


def new_collection(db, account_uuid) -> str | None:
    """Create a draft collection and return its container UUID, or None on failure."""
    container_uuid, collection_uuid = db.insert_collection(
        title="Untitled collection", account_uuid=account_uuid
    )
    if container_uuid is None or collection_uuid is None:
        return None
    add_self(db, collection_uuid, account_uuid, "authors")
    return container_uuid


def new_collection_version(db, collection_id, container_uuid, account_uuid) -> bool:
    """Create a draft from the published collection unless there is one already.

    Return whether the collection has a draft afterwards.
    """
    draft = collection_by_id_or_uuid(
        db, collection_id, account_uuid, is_published=False, use_cache=False
    )
    if draft is not None:
        logger.info("Refusing to create two drafts for one collection.")
        return True
    if db.create_draft_from_published_collection(container_uuid) is None:
        logger.info("There is no draft collection.")
        return False
    return True
