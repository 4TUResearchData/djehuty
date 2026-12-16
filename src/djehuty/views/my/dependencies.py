"""Account resolution for the ``/my/*`` views.

These are called from inside the handlers instead of being injected, because
the order of 405, 406, 404 and authentication differs per legacy handler.
"""

import json
import logging

from fastapi import Request
from starlette.datastructures import FormData

from djehuty.api.dependencies import get_token
from djehuty.utils.convenience import value_or_none
from djehuty.views.rendering import ViewError, html_authorization_failed, html_error

logger = logging.getLogger(__name__)


async def request_parameters(request: Request) -> None:
    """Parse the form or JSON body, so the sync handlers can read it."""
    request.state.form = FormData()
    request.state.json = None
    request.state.json_error = None
    content_type = request.headers.get("Content-Type", "")
    if content_type.startswith(("application/x-www-form-urlencoded", "multipart/form-data")):
        request.state.form = await request.form()
    elif "application/json" in content_type:
        try:
            request.state.json = json.loads(await request.body())
        except ValueError as error:
            request.state.json_error = f"Failed to decode JSON object: {error}"


def get_form_value(request: Request, name: str):
    """Return the first value of NAME from the form."""
    values = request.state.form.getlist(name)
    return values[0] if values else None


def get_parameter(request: Request, name: str):
    """Return the first value of NAME from the form, else from the query string."""
    if name in request.state.form:
        return get_form_value(request, name)
    values = request.query_params.getlist(name)
    return values[0] if values else None


def impersonated_account_uuid(request: Request, db, account: dict):
    """Return the UUID of the impersonated account, else that of ACCOUNT."""
    try:
        if account["may_impersonate"]:
            impersonate = get_parameter(request, "impersonate")
            if impersonate is None:
                impersonate = value_or_none(request.state.json, "impersonate")
            if impersonate is not None:
                target = db.accounts(id_lte=impersonate, id_gte=impersonate)[0]["uuid"]
                logger.access("Account %s impersonating account %s.", account["uuid"], target)
                return target
    except (KeyError, IndexError, TypeError):
        pass
    return account["uuid"]


def account_uuid_from_request(request: Request, db) -> str | None:
    """Return the acting account UUID, or None without a valid session."""
    account = db.account_by_session_token(get_token(request))
    if account is None:
        return None
    try:
        return impersonated_account_uuid(request, db, account)
    except KeyError:
        return None


def session_account(request: Request, db) -> str:
    """Return the acting account UUID, or raise the legacy 403."""
    account_uuid = account_uuid_from_request(request, db)
    if account_uuid is None:
        raise ViewError(html_authorization_failed(request, db))
    return account_uuid


def depositor_account(request: Request, db) -> str:
    """Return the acting account UUID of a depositor, or raise the legacy 403."""
    account_uuid = account_uuid_from_request(request, db)
    if not db.is_depositor(get_token(request)):
        message = f"account:{account_uuid} didn't pass privilege test 'is_depositor'."
        raise ViewError(html_error(request, db, 403, audit_message=message))
    if account_uuid is None:
        raise ViewError(html_authorization_failed(request, db))
    return account_uuid
