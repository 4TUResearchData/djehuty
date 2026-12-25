"""Deciding on quota requests (framework-neutral).

Ported from legacy ``__process_quota_request`` in wsgi.py.
The caller checks that the account may review quota requests
and that the UUID is valid, and turns the result into an answer.
"""

import logging

from djehuty.services import email as email_service
from djehuty.web.config import config
from djehuty.web.database import SparqlInterface

_log = logging.getLogger(__name__)


def approve_quota_request(db: SparqlInterface, quota_request_uuid: str) -> bool:
    """Approve the quota request and e-mail the account that asked for it.

    Returns False when the database did not store the approval; no e-mail is
    sent then. When the e-mail cannot be prepared, because the request or one
    of its fields is not found, that is logged. The request stays approved and
    the function still returns True.
    """
    if not db.update_quota_request(quota_request_uuid, status="approved"):
        return False

    try:
        record = db.quota_requests(quota_request_uuid=quota_request_uuid)[0]
        subject = "Quota request approved"
        requested_size = int(record["requested_size"] / 1000000000)
        email_service.send_templated_email(
            db,
            [record["email"]],
            subject,
            "quota_approved",
            title=subject,
            email_address=record["email"],
            first_name=record["first_name"],
            requested_size=requested_size,
            base_url=config.base_url,
            support_email=config.support_email_address,
        )
    except (IndexError, KeyError):
        _log.error("Unable to send e-mail for quota request %s.", quota_request_uuid)
    return True


def deny_quota_request(db: SparqlInterface, quota_request_uuid: str) -> bool:
    """Deny the quota request. No e-mail is sent.

    Returns False when the database did not store the denial.
    """
    return bool(db.update_quota_request(quota_request_uuid, status="denied"))
