from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse

from djehuty.api.dependencies import get_db
from djehuty.services.auth import connect_orcid, exchange_orcid_code, orcid_authorize_url
from djehuty.utils.convenience import value_or_none
from djehuty.views.my.dependencies import (
    account_uuid_from_request,
    get_parameter,
    session_account,
)
from djehuty.views.my.docs import query_parameter, route
from djehuty.views.rendering import (
    accepts_html,
    error_405,
    error_406,
    error_500,
    html_error,
    render_page,
)
from djehuty.web.config import config

router = APIRouter(tags=["My / Profile"])

CONNECT_PATH = "/my/profile/connect-with-orcid"


@route(
    router,
    "/my/profile",
    method="GET",
    summary="Profile form",
    description="Show the form to edit the public profile of the logged-in account.",
    codes=(200, 403, 405, 406),
)
def profile(request: Request, db=Depends(get_db)):
    if request.method not in ("GET", "HEAD"):
        return error_405(["GET"])
    if not accepts_html(request):
        return error_406("text/html")

    account_uuid = session_account(request, db)
    accounts = db.accounts(account_uuid=account_uuid)
    if not accounts:
        return html_error(request, db, 403)

    return render_page(
        request,
        db,
        "depositor/profile.html",
        account=accounts[0],
        categories=db.categories_tree(),
    )


@route(
    router,
    CONNECT_PATH,
    method="GET",
    summary="Connect an ORCID iD",
    description=(
        "Without a `code`, redirect to ORCID to ask for access. ORCID sends the user back with a "
        "`code`, which is exchanged for their ORCID iD. The iD is stored on the author record of "
        "the logged-in account, and the user is redirected to the profile page."
    ),
    codes=(302, 403, 404, 405, 406, 500),
    query=(query_parameter("code", "The authorisation code that ORCID adds."),),
)
def connect_with_orcid(request: Request, db=Depends(get_db)):
    if config.orcid_endpoint is None:
        return html_error(request, db, 404)
    if request.method not in ("GET", "HEAD"):
        return error_405(["GET"])
    if not accepts_html(request):
        return error_406("text/html")

    code = get_parameter(request, "code")
    if code is None:
        return RedirectResponse(orcid_authorize_url(CONNECT_PATH), status_code=302)

    record = exchange_orcid_code(code, CONNECT_PATH)
    if record is None:
        return html_error(request, db, 403)

    orcid = value_or_none(record, "orcid")
    account_uuid = account_uuid_from_request(request, db)
    if orcid is None or account_uuid is None:
        message = f"account:{account_uuid} failed to authenticate ORCID."
        return html_error(request, db, 403, audit_message=message)

    if not connect_orcid(db, account_uuid, orcid, value_or_none(record, "name")):
        return error_500(f"Failed to update ORCID for {account_uuid}")
    return RedirectResponse("/my/profile", status_code=302)
