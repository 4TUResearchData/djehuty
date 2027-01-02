"""Serve the session and API token pages under ``/my/sessions``."""

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import PlainTextResponse, RedirectResponse

from djehuty.api.dependencies import get_db
from djehuty.services.auth import ActivationOutcome, activate_session
from djehuty.views.my.dependencies import get_form_value, session_account
from djehuty.views.my.docs import SessionId, request_body, route
from djehuty.views.rendering import (
    accepts_html,
    error_405,
    error_406,
    error_500,
    html_authorization_failed,
    html_error,
    html_error_400,
    render_page,
    respond_205,
)
from djehuty.web import validator
from djehuty.web.config import config

router = APIRouter(tags=["My / Sessions"])


@route(
    router,
    "/my/sessions/new",
    method="GET",
    summary="Create an API token",
    description=(
        "Create an active session named 'Untitled' for the logged-in account and redirect to "
        "its edit page, where the token is shown."
    ),
    codes=(302, 403, 406, 500),
)
def new_session(request: Request, db=Depends(get_db)):
    if not accepts_html(request):
        return error_406("text/html")

    account_uuid = session_account(request, db)
    _, _, session_uuid = db.insert_session(
        account_uuid, name="Untitled", editable=True, override_mfa=True
    )
    if session_uuid is None:
        return error_500("An unexpected error has occurred (HTTP 500).")
    return RedirectResponse(f"/my/sessions/{session_uuid}/edit", status_code=302)


@route(
    router,
    "/my/sessions/{session_uuid}/edit",
    method="PUT",
    summary="Rename an API token",
    description="Set the name of a session.",
    codes=(205, 400, 403, 404, 415, 500),
    also=(),
    body=request_body(
        "application/json",
        {"name": {"type": "string", "maxLength": 255, "example": "Upload script"}},
    ),
)
@route(
    router,
    "/my/sessions/{session_uuid}/edit",
    method="GET",
    summary="API token form",
    description="Show the form to name an editable session of the logged-in account.",
    codes=(200, 403, 404, 405, 406),
    also=("HEAD", "POST", "PATCH", "DELETE"),
)
def edit_session(session_uuid: SessionId, request: Request, db=Depends(get_db)):
    account_uuid = session_account(request, db)
    if not validator.is_valid_uuid(session_uuid):
        return html_error(request, db, 404)

    if request.method in ("GET", "HEAD"):
        if not accepts_html(request):
            return error_406("text/html")
        return _edit_form(request, db, account_uuid, session_uuid)

    if request.method == "PUT":
        return _rename(request, db, account_uuid, session_uuid)

    return error_405(["GET", "PUT"])


def _edit_form(request: Request, db, account_uuid, session_uuid) -> Response:
    try:
        session = db.sessions(account_uuid, session_uuid=session_uuid)[0]
    except IndexError:
        message = f"account:{account_uuid} attempted to edit non-existing session:{session_uuid}."
        return html_error(request, db, 403, audit_message=message)

    if not session["editable"]:
        message = f"account:{account_uuid} attempted to edit non-editable session:{session_uuid}."
        return html_error(request, db, 403, audit_message=message)

    return render_page(request, db, "depositor/edit-session.html", session=session)


def _rename(request: Request, db, account_uuid, session_uuid) -> Response:
    if "application/json" not in request.headers.get("Content-Type", ""):
        response = PlainTextResponse(
            "Did not attempt to load JSON data because the request"
            " Content-Type was not 'application/json'.",
            status_code=415,
        )
        response.headers["Server"] = config.site_name
        return response

    if request.state.json_error is not None:
        return html_error_400(request, db, request.state.json_error, 400)

    try:
        name = validator.string_value(request.state.json, "name", 0, 255)
    except validator.ValidationError as error:
        return html_error_400(request, db, error.message, error.code)

    if db.update_session(account_uuid, session_uuid, name):
        return respond_205()
    return error_500("An unexpected error has occurred (HTTP 500).")


@route(
    router,
    "/my/sessions/{session_uuid}/delete",
    method="GET",
    summary="Delete a session",
    description="Delete a session of the logged-in account and redirect to the referring page.",
    codes=(302, 403, 404, 406),
)
def delete_session(session_uuid: SessionId, request: Request, db=Depends(get_db)):
    if not accepts_html(request):
        return error_406("text/html")

    if not validator.is_valid_uuid(session_uuid):
        return html_error(request, db, 404)

    account_uuid = session_account(request, db)
    db.delete_session_by_uuid(account_uuid, session_uuid)
    # Legacy stringifies a missing Referer into the Location header.
    return RedirectResponse(str(request.headers.get("Referer")), status_code=302)


@route(
    router,
    "/my/sessions/{session_uuid}/activate",
    method="POST",
    summary="Activate a session with a 2FA code",
    description=(
        "Activate the pending session of the session cookie with a 2FA code, then redirect to the "
        "dashboard. A wrong code removes the pending session."
    ),
    codes=(302, 403, 404, 405, 406),
    also=(),
    body=request_body(
        "application/x-www-form-urlencoded",
        {"mfa-token": {"type": "string", "description": "The 2FA code."}},
        required=("mfa-token",),
    ),
    accepts_token=False,
)
@route(
    router,
    "/my/sessions/{session_uuid}/activate",
    method="GET",
    summary="2FA code form",
    description="Show the form to enter the 2FA code for a pending session.",
    codes=(200, 404, 405, 406),
    also=("HEAD", "PUT", "PATCH", "DELETE"),
    accepts_token=False,
)
def activate(session_uuid: SessionId, request: Request, db=Depends(get_db)):
    if not accepts_html(request):
        return error_406("text/html")

    if not validator.is_valid_uuid(session_uuid):
        return html_error(request, db, 404)

    if request.method == "GET":
        return render_page(request, db, "activate_2fa_session.html", session_uuid=session_uuid)

    if request.method == "POST":
        outcome = activate_session(
            db,
            session_uuid,
            token=request.cookies.get("djehuty_session"),
            mfa_token=get_form_value(request, "mfa-token"),
        )
        if outcome is ActivationOutcome.ACTIVATED:
            return RedirectResponse("/my/dashboard", status_code=302)
        if outcome is ActivationOutcome.UNAUTHENTICATED:
            return html_authorization_failed(request, db)
        if outcome is ActivationOutcome.INVALID_MFA:
            message = f"session:{session_uuid} invalidated due to wrong MFA."
            return html_error(request, db, 403, audit_message=message)

    # NOTE: Should be 500 for a failed update. As in legacy, UPDATE_FAILED also answers 405.
    return error_405(["GET", "POST"])
