"""Admin retraction of published dataset versions.

Owns the order of the retract steps.  Never imports djehuty.web.wsgi.
"""

import logging

from djehuty.services import datacite

_log = logging.getLogger(__name__)


def retract(db, container_uuid, version_uuids, admin_account_uuid=None, owner_account_uuid=None):
    """Retract VERSION_UUIDS and bring DataCite in line.

    Returns the DataCite warnings, or None when the store update failed.
    Raises RetractRefused when nothing was changed.
    """
    plan = db.plan_retract(container_uuid, version_uuids)
    # Before the retract, which strips what the DataCite XML is built from.
    snapshot = {}
    if datacite.is_enabled():
        snapshot = datacite.retract_snapshot(db, container_uuid, plan)

    if not db.admin_retract_dataset(
        container_uuid,
        admin_account_uuid,
        version_uuids=version_uuids,
        owner_account_uuid=owner_account_uuid,
    ):
        return None

    if not datacite.is_enabled():
        return []
    try:
        return datacite.sync_after_retract(db, container_uuid, snapshot, plan)
    except Exception:
        _log.exception(
            "DataCiteSyncFailed: retract saved, DOIs may be out of date: container=%s versions=%s",
            container_uuid,
            [version["version"] for version in plan["selected"]],
        )
        return ["Some DOIs may still show the old information."]
