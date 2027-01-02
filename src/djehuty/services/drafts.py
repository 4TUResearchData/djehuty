"""Share steps for creating and editing draft items."""

import logging

from rdflib import URIRef

from djehuty.utils.rdf import uuid_to_uri

logger = logging.getLogger(__name__)

# The parent_id was pre-determined by Figshare.
ROOT_GROUP_ID = 28585


def add_self(db, item_uuid, account_uuid, list_name) -> None:
    """Add the author record of the account to the item."""
    try:
        account = db.account_by_uuid(account_uuid)
        author_uri = URIRef(uuid_to_uri(account["author_uuid"], "author"))
        db.update_item_list(item_uuid, account_uuid, [author_uri], list_name)
    except (TypeError, KeyError):
        logger.warning("No author record for account %s.", account_uuid)


def groups_for_account(db, account) -> list | None:
    """Return the group of the account, or all groups with subgroups if it has none."""
    try:
        if "group_id" in account:
            return db.group(group_id=account["group_id"])

        groups = db.group(parent_id=ROOT_GROUP_ID, order_direction="asc", order="id")
        for group in groups:
            group["subgroups"] = db.group(parent_id=group["id"], order_direction="asc", order="id")
        return groups
    except (KeyError, IndexError):
        return None
