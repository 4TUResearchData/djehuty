"""Merging one account into another.

Ported from legacy ``ui_admin_users_merge_preview`` and
``ui_admin_users_merge_execute`` in wsgi.py. The caller checks that the
account may administer and reads the request body. Each web stack turns
``MergeRefusedError`` into its own 400 response and ``MergeFailedError``
into its own 500 response.
"""

import logging
from typing import Any

from djehuty.utils.convenience import value_or_none
from djehuty.web import validator
from djehuty.web.database import SparqlInterface

_log = logging.getLogger(__name__)


class MergeRefusedError(ValueError):
    """Raised when the merge cannot go ahead. The message says why."""


class MergeFailedError(RuntimeError):
    """Raised when the database did not store the merge."""


def _account_by_email(db: SparqlInterface, email: object, role: str) -> dict[str, Any]:
    """Port of legacy ``__lookup_account_for_merge``.

    ROLE is "Source account" or "Target account". It starts the message of the
    MergeRefusedError raised when EMAIL is missing or has no account.
    """
    if not isinstance(email, str) or not email.strip():
        raise MergeRefusedError(f"{role}: E-mail address is required.")
    account = db.account_by_email(email.strip())
    if account is None:
        raise MergeRefusedError(f"{role}: No account found for '{email}'.")
    return account


def _summary(account: dict[str, Any]) -> dict[str, Any]:
    """The account fields the merge preview shows."""
    return {
        "uuid": account["uuid"],
        "email": account.get("email"),
        "first_name": account.get("first_name"),
        "last_name": account.get("last_name"),
    }


def preview_merge(db: SparqlInterface, from_email: object, to_email: object) -> dict[str, Any]:
    """What a merge from the account of FROM_EMAIL to that of TO_EMAIL would move.

    Returns both accounts and the containers of the FROM_EMAIL account.
    Nothing is changed. Raises MergeRefusedError when an e-mail address is
    missing or has no account, or when both belong to the same account.
    """
    from_account = _account_by_email(db, from_email, "Source account")
    to_account = _account_by_email(db, to_email, "Target account")
    if from_account["uuid"] == to_account["uuid"]:
        raise MergeRefusedError("Source and target accounts are the same.")

    containers = db.containers_for_account_merge(from_account["uuid"])
    return {
        "from_account": _summary(from_account),
        "to_account": _summary(to_account),
        "containers": containers,
    }


def merge_accounts(
    db: SparqlInterface, from_uuid: object, to_uuid: object, admin_uuid: str | None
) -> int:
    """Move every container of the FROM_UUID account to the TO_UUID account.

    Returns how many containers moved. Logs the merge with ADMIN_UUID, the
    administrator who asked for it, and clears the whole cache.

    Raises MergeRefusedError when a UUID is not valid, when both are the same
    or when an account does not exist. Nothing is changed then.
    Raises MergeFailedError when the database did not store the merge. That
    is logged, and the cache is not cleared.
    """
    if not validator.is_valid_uuid(from_uuid):
        raise MergeRefusedError("Invalid source account UUID.")
    if not validator.is_valid_uuid(to_uuid):
        raise MergeRefusedError("Invalid target account UUID.")
    if from_uuid == to_uuid:
        raise MergeRefusedError("Source and target accounts are the same.")

    from_account = db.account_by_uuid(from_uuid)
    to_account = db.account_by_uuid(to_uuid)
    if from_account is None:
        raise MergeRefusedError("Source account does not exist.")
    if to_account is None:
        raise MergeRefusedError("Target account does not exist.")

    containers = db.containers_for_account_merge(from_uuid)
    container_uuids = [value_or_none(container, "container_uuid") for container in containers]
    if not db.merge_account_ownership(from_uuid, to_uuid):
        _log.error("Account merge from %s to %s failed.", from_uuid, to_uuid)
        raise MergeFailedError("The database did not store the merge.")

    _log.info(
        "Admin %s merged %s containers from account %s to account %s. Moved containers: %s.",
        admin_uuid,
        len(containers),
        from_uuid,
        to_uuid,
        ", ".join(filter(None, container_uuids)) or "(none)",
    )
    db.cache.invalidate_all()
    return len(containers)
