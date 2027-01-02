"""Create and find physical sample drafts."""

from djehuty.services.drafts import add_self


def new_physical_sample(db, account_uuid) -> str | None:
    """Create a draft physical sample and return its container UUID, or None on failure."""
    container_uuid, sample_uuid = db.insert_physical_sample(
        title="Untitled item", account_uuid=account_uuid
    )
    if container_uuid is None or sample_uuid is None:
        return None
    add_self(db, sample_uuid, account_uuid, "creators")
    return container_uuid


def draft_of_container(db, container_uuid, account_uuid) -> dict | None:
    """Return the draft in the container, or None if there is none."""
    try:
        return db.physical_samples(
            container_uuid=container_uuid,
            account_uuid=account_uuid,
            is_published=False,
            is_latest=False,
        )[0]
    except IndexError:
        return None


def editable_draft(db, container_uuid, account_uuid) -> dict | None:
    """Return the draft in the container, or None if there is no sample.

    Create the draft from the published sample if only that exists.
    """
    draft = draft_of_container(db, container_uuid, account_uuid)
    if draft is not None:
        return draft
    if db.create_draft_from_published_physical_sample(container_uuid, account_uuid) is None:
        return None
    return draft_of_container(db, container_uuid, account_uuid)
