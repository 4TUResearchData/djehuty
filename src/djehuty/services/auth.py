"""Authentication flows shared by the HTTP views."""

import logging
from enum import Enum, auto

from djehuty.utils.convenience import parses_to_int

logger = logging.getLogger(__name__)


class ActivationOutcome(Enum):
    ACTIVATED = auto()
    INVALID_MFA = auto()
    UNAUTHENTICATED = auto()
    UPDATE_FAILED = auto()


def _discard_session(db, session_uuid) -> None:
    if db.delete_inactive_session_by_uuid(session_uuid):
        logger.access("Removed session %s due to 2FA mismatch.", session_uuid)
    else:
        logger.error("Failed to remove session %s to protect 2FA.", session_uuid)


def activate_session(db, session_uuid, token, mfa_token) -> ActivationOutcome:
    """Activate the pending session if MFA_TOKEN is right, else remove it."""
    if not parses_to_int(mfa_token):
        _discard_session(db, session_uuid)
        return ActivationOutcome.INVALID_MFA

    account = db.account_by_session_token(token, mfa_token=mfa_token)
    if account is None or "uuid" not in account:
        _discard_session(db, session_uuid)
        return ActivationOutcome.UNAUTHENTICATED

    session = db.sessions(account["uuid"], session_uuid=session_uuid, mfa_token=mfa_token)
    if session is None:
        _discard_session(db, session_uuid)
        return ActivationOutcome.INVALID_MFA

    if db.update_session(account["uuid"], session_uuid, active=True):
        return ActivationOutcome.ACTIVATED
    return ActivationOutcome.UPDATE_FAILED
