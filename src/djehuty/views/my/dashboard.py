"""The depositor dashboard (``/my/dashboard``). AS-IS port of legacy ``ui_dashboard``."""

from fastapi import APIRouter, Depends, Request

from djehuty.api.dependencies import get_db
from djehuty.api.v3.physical_samples._shared import _account_can_use_igsn
from djehuty.utils.convenience import pretty_print_size
from djehuty.views.my.dependencies import session_account
from djehuty.views.my.docs import route
from djehuty.views.rendering import accepts_html, error_406, render_page

router = APIRouter()


@route(
    router,
    "/my/dashboard",
    method="GET",
    summary="Depositor dashboard",
    description=(
        "Show the storage use and quota of the logged-in account, any pending quota request, "
        "and its sessions and API tokens."
    ),
    codes=(200, 403, 406),
)
def dashboard(request: Request, db=Depends(get_db)):
    if not accepts_html(request):
        return error_406("text/html")

    account_uuid = session_account(request, db)
    account = db.account_by_uuid(account_uuid)
    storage_used = db.account_storage_used(account_uuid)
    pending_quota_requests = db.quota_requests(status="unresolved", account_uuid=account_uuid)

    account_quota = 0
    percentage_used = 0
    requested_quota = None
    try:
        account_quota = account["quota"]
        if account_quota > 0:
            percentage_used = round(storage_used / account_quota * 100, 2)

        if pending_quota_requests:
            requested_bytes = int(pending_quota_requests[0]["requested_size"])
            requested_quota = pretty_print_size(requested_bytes)
    except (TypeError, KeyError):
        pass

    return render_page(
        request,
        db,
        "depositor/dashboard.html",
        storage_used=pretty_print_size(storage_used),
        quota=pretty_print_size(account_quota),
        requested_quota=requested_quota,
        percentage_used=percentage_used,
        sessions=db.sessions(account_uuid),
        can_use_igsn=_account_can_use_igsn(db, account_uuid),
    )
