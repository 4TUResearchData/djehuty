"""Create, delete and expire private links to datasets and collections."""

from contextlib import contextmanager
from datetime import datetime, timedelta

from djehuty.web import validator
from djehuty.web.locks import Locks, LockTypes

_process_locks = Locks()

LIFETIMES = {
    "1 day": timedelta(days=1),
    "7 days": timedelta(days=7),
    "30 days": timedelta(days=30),
    "indefinitely": None,
}


# Inserting reads the existing links and appends to them, so two at once could lose a link.
@contextmanager
def _private_links_lock():
    _process_locks.lock(LockTypes.PRIVATE_LINKS)
    try:
        yield
    finally:
        _process_locks.unlock(LockTypes.PRIVATE_LINKS)


def link_options(form: dict) -> dict:
    """Return the ``insert_private_link`` options in FORM, or raise a ValidationError."""
    whom = validator.string_value(form, "whom", 0, 128)
    purpose = validator.string_value(form, "purpose", 0, 128)
    anonymize = validator.string_value(form, "anonymize_link", 0, 2) == "on"
    lifetime = LIFETIMES[
        validator.options_value(form, "expires_date", list(LIFETIMES), required=True)
    ]
    return {
        "whom": whom,
        "purpose": purpose,
        "anonymize": anonymize,
        "expires_date": None if lifetime is None else datetime.now() + lifetime,
    }


def create_private_link(db, item_uuid, account_uuid, item_type, **options) -> None:
    """Add a private link to an item."""
    with _private_links_lock():
        db.insert_private_link(item_uuid, account_uuid, item_type=item_type, **options)


def delete_private_link(db, container_uuid, account_uuid, link_id) -> bool:
    """Delete a private link. Return whether that succeeded."""
    with _private_links_lock():
        return db.delete_private_links(container_uuid, account_uuid, link_id) is not None


def mark_expired(links: list) -> None:
    """Set ``is_expired`` on each of LINKS."""
    now = datetime.now()
    for link in links:
        link["is_expired"] = (
            "expires_date" in link and datetime.fromisoformat(link["expires_date"]) < now
        )
