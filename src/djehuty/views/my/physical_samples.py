"""Serve the physical sample pages under ``/my``."""

import logging
from datetime import datetime

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse

from djehuty.api.dependencies import get_db
from djehuty.services.drafts import groups_for_account
from djehuty.services.permissions import account_can_use_igsn
from djehuty.services.physical_samples import (
    draft_of_container,
    editable_draft,
    new_physical_sample,
)
from djehuty.views.my.dependencies import depositor_account, session_account
from djehuty.views.my.docs import route
from djehuty.views.rendering import (
    accepts_html,
    error_405,
    error_406,
    error_500,
    html_error,
    render_page,
)
from djehuty.web import validator
from djehuty.web.config import config

logger = logging.getLogger(__name__)

router = APIRouter()

HTTP_500_AUDIT = "An unexpected error has occurred (HTTP 500)."


@route(
    router,
    "/my/physical-samples",
    method="GET",
    summary="Physical samples of the account",
    description=(
        "List the drafts, the samples under review and the published samples of the logged-in "
        "account. Needs IGSN to be enabled for the account."
    ),
    codes=(200, 403, 406),
)
def my_physical_samples(request: Request, db=Depends(get_db)):
    if not accepts_html(request):
        return error_406("text/html")
    account_uuid = depositor_account(request, db)
    if not account_can_use_igsn(db, account_uuid):
        return html_error(request, db, 403)

    unpublished = {
        "account_uuid": account_uuid,
        "limit": 10000,
        "is_published": False,
        "is_latest": False,
    }
    return render_page(
        request,
        db,
        "depositor/my-physical-samples.html",
        drafts=db.physical_samples(**unpublished, is_under_review=False),
        review_samples=db.physical_samples(**unpublished, is_under_review=True),
        published_samples=db.physical_samples(
            account_uuid=account_uuid, limit=10000, is_latest=True, is_under_review=False
        ),
    )


@route(
    router,
    "/my/physical-samples/new",
    method="GET",
    summary="Create a physical sample",
    description=(
        "Create an empty draft with the logged-in account as creator and redirect to its edit "
        "page. Needs IGSN to be enabled for the account."
    ),
    codes=(302, 403, 406, 500),
)
def create_physical_sample(request: Request, db=Depends(get_db)):
    if not accepts_html(request):
        return error_406("text/html")
    account_uuid = depositor_account(request, db)
    if not account_can_use_igsn(db, account_uuid):
        return html_error(request, db, 403)

    container_uuid = new_physical_sample(db, account_uuid)
    if container_uuid is None:
        return error_500(HTTP_500_AUDIT)
    return RedirectResponse(f"/my/physical-samples/{container_uuid}/edit", status_code=302)


@route(
    router,
    "/my/physical-samples/submitted-for-review",
    method="GET",
    summary="Physical sample submitted",
    description="Confirm that a physical sample was submitted for review.",
    codes=(200, 403, 406),
)
def physical_sample_submitted(request: Request, db=Depends(get_db)):
    if not accepts_html(request):
        return error_406("text/html")
    depositor_account(request, db)
    return render_page(request, db, "depositor/physical-sample-submitted-for-review.html")


@route(
    router,
    "/my/physical-samples/{container_uuid}/edit",
    method="GET",
    summary="Edit a physical sample",
    description=(
        "Show the edit form of a draft. A sample with only a published version first gets a new "
        "draft. Needs IGSN to be enabled for the account."
    ),
    codes=(200, 403, 404, 405, 406),
)
def edit_physical_sample(container_uuid: str, request: Request, db=Depends(get_db)):
    if request.method not in ("GET", "HEAD"):
        return error_405(["GET"])
    if not accepts_html(request):
        return error_406("text/html")
    account_uuid = session_account(request, db)
    if not account_can_use_igsn(db, account_uuid):
        return html_error(request, db, 403)
    if not validator.is_valid_uuid(container_uuid):
        return html_error(request, db, 404)

    sample = editable_draft(db, container_uuid, account_uuid)
    if sample is None:
        # NOTE: Kept as is for legacy parity, should be 404.
        return html_error(request, db, 403)

    return render_page(
        request,
        db,
        "depositor/edit-physical-sample.html",
        object=sample,
        account=db.account_by_uuid(sample["account_uuid"]),
        # NOTE: Should be the account record. As in legacy, the UUID always gives every group.
        groups=groups_for_account(db, sample["account_uuid"]),
        categories=db.categories_tree(),
        draft_doi=f"{config.igsn_prefix}/{container_uuid}",
        current_year=datetime.now().strftime("%Y"),
    )


@route(
    router,
    "/my/physical-samples/{container_uuid}/delete",
    method="GET",
    summary="Delete a physical sample draft",
    description="Delete the draft of a physical sample and redirect to the list.",
    codes=(303, 403, 404, 405, 406, 500),
)
def delete_physical_sample(container_uuid: str, request: Request, db=Depends(get_db)):
    if request.method not in ("GET", "HEAD"):
        return error_405(["GET"])
    if not accepts_html(request):
        return error_406("text/html")
    account_uuid = session_account(request, db)
    if not validator.is_valid_uuid(container_uuid):
        return html_error(request, db, 404)

    # NOTE: Should check IGSN access like the other routes. Legacy does not.
    sample = draft_of_container(db, container_uuid, account_uuid)
    if sample is None:
        # NOTE: Kept as is for legacy parity, should be 404.
        return html_error(request, db, 403)
    if not db.delete_physical_sample(account_uuid, sample["sample_uuid"]):
        logger.error("Failed to delete physical sample draft.")
        return error_500(HTTP_500_AUDIT)
    return RedirectResponse("/my/physical-samples", status_code=303)
