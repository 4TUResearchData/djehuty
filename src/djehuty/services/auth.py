"""Authentication flows shared by the HTTP views."""

import logging
from enum import Enum, auto

import requests

from djehuty.utils.convenience import parses_to_int, value_or
from djehuty.web import validator
from djehuty.web.config import config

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


def orcid_authorize_url(redirect_path: str) -> str:
    """Return the ORCID page where the user grants access."""
    return (
        f"{config.orcid_endpoint}/authorize?client_id={config.orcid_client_id}"
        "&response_type=code&scope=/authenticate"
        f"&redirect_uri={config.base_url}{redirect_path}"
    )


def exchange_orcid_code(code, redirect_path: str) -> dict | None:
    """Exchange CODE for an ORCID record. Return None if CODE is invalid or refused."""
    try:
        code = validator.string_value(code, None, 0, 10, required=True)
    except validator.ValidationError:
        logger.error("ORCID parameter validation error")
        return None

    response = requests.post(
        f"{config.orcid_endpoint}/token",
        params={
            "client_id": config.orcid_client_id,
            "client_secret": config.orcid_client_secret,
            "grant_type": "authorization_code",
            "redirect_uri": f"{config.base_url}{redirect_path}",
            "code": code,
        },
        headers={
            "Accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        timeout=10,
    )
    if response.status_code == 200:
        return response.json()

    logger.error("ORCID response was %d", response.status_code)
    return None


def connect_orcid(db, account_uuid, orcid, full_name) -> bool:
    """Store ORCID on the author record of the account. Return whether that succeeded."""
    try:
        first_name, last_name = full_name.split(" ", 1)
    except (AttributeError, ValueError):
        first_name = last_name = None

    authors = db.authors(account_uuid=account_uuid, limit=1)
    # As in legacy, an empty list does not count as a missing author.
    if not value_or(authors, 0, True):
        author_uuid = db.insert_author(
            account_uuid=account_uuid,
            orcid_id=orcid,
            first_name=first_name,
            last_name=last_name,
            full_name=full_name,
            is_active=True,
            is_public=True,
        )
        logger.info("Created author record %s for account %s.", author_uuid, account_uuid)

    return bool(db.update_orcid_for_account(account_uuid, orcid))
