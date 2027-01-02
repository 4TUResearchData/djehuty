"""Repairing missing DOI registrations, ported from legacy wsgi.py.

The caller checks the privilege. It turns ``RepairIncompleteError`` into a 500.
"""

import logging

from djehuty.services import datacite
from djehuty.web.database import SparqlInterface

_log = logging.getLogger(__name__)


class RepairIncompleteError(RuntimeError):
    """Raised when DataCite refused one or more items. The others were repaired."""


def repair_missing_dois(db: SparqlInterface) -> None:
    """Register each item from ``missing_dois`` at DataCite, and save its DOI.

    An item DataCite refuses is logged and skipped. RepairIncompleteError is
    then raised at the end, and the datasets and collections caches are kept.
    A DOI the database does not save is only logged.
    """
    items = db.missing_dois()
    if not items:
        return

    _log.info("Repairing %s missing DOI registrations.", len(items))
    refused = 0
    for item in items:
        if not datacite.update_item_doi(
            db,
            item["container_uuid"],
            item_type=item["item_type"],
            version=item["version"],
            from_draft=False,
        ):
            refused += 1
            _log.error("Registering DOI for publication of %s failed.", item["container_uuid"])
            continue

        # Legacy leaves out the container DOI here, so this DOI can differ
        # from the one just sent to DataCite. Kept as it is.
        doi = datacite.standard_doi(item["container_uuid"], version=item["version"])
        if not db.update_doi_after_publishing(item["uuid"], item["item_type"], doi):
            _log.error("Updating the DOI '%s' in the database failed for %s.", doi, item["uuid"])
        db.cache.invalidate_by_prefix(f"{item['item_type']}s_{item['uuid']}")

    if refused > 0:
        raise RepairIncompleteError(f"DataCite refused {refused} of {len(items)} items.")

    db.cache.invalidate_by_prefix("datasets")
    db.cache.invalidate_by_prefix("collections")
