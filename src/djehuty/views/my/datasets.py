"""Serve the dataset pages under ``/my/datasets``."""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse

from djehuty.api.dependencies import get_db, get_token
from djehuty.services.datacite import standard_doi
from djehuty.services.datasets import (
    VersionOutcome,
    add_storage_usage,
    dataset_by_id_or_uuid,
    new_dataset,
    new_dataset_version,
)
from djehuty.services.drafts import groups_for_account
from djehuty.services.git import add_or_update_git_uuid_for_dataset
from djehuty.services.permissions import account_can_use_igsn, permission_record
from djehuty.utils.convenience import value_or_none
from djehuty.views.my.dependencies import depositor_account, session_account
from djehuty.views.my.docs import route
from djehuty.views.rendering import accepts_html, error_406, error_500, html_error, render_page
from djehuty.web.config import config

router = APIRouter()

HTTP_500_AUDIT = "An unexpected error has occurred (HTTP 500)."


@route(
    router,
    "/my/datasets",
    method="GET",
    summary="Datasets of the account",
    description=(
        "List the drafts, the datasets under review, the published datasets and the deleted "
        "drafts of the logged-in account."
    ),
    codes=(200, 403, 406),
)
def my_datasets(request: Request, db=Depends(get_db)):
    if not accepts_html(request):
        return error_406("text/html")
    account_uuid = session_account(request, db)

    mine = {"account_uuid": account_uuid, "limit": 10000}
    drafts = db.datasets(**mine, is_published=False, is_under_review=False)
    in_review = db.datasets(**mine, is_published=False, is_under_review=True)
    published = db.datasets(**mine, is_latest=True, is_under_review=False)
    deleted = db.datasets(**mine, is_published=False, is_under_review=None, is_deleted=True)
    for datasets in (drafts, in_review, published, deleted):
        add_storage_usage(db, datasets)
    return render_page(
        request,
        db,
        "depositor/my-data.html",
        draft_datasets=drafts,
        review_datasets=in_review,
        published_datasets=published,
        deleted_datasets=deleted,
        can_use_igsn=account_can_use_igsn(db, account_uuid),
    )


@route(
    router,
    "/my/datasets/new",
    method="GET",
    summary="Create a dataset",
    description=(
        "Create an empty draft with the logged-in account as author and redirect to its edit page."
    ),
    codes=(302, 403, 406, 500),
)
def create_dataset(request: Request, db=Depends(get_db)):
    if not accepts_html(request):
        return error_406("text/html")
    account_uuid = depositor_account(request, db)

    container_uuid = new_dataset(db, account_uuid)
    if container_uuid is None:
        return error_500(HTTP_500_AUDIT)
    return RedirectResponse(f"/my/datasets/{container_uuid}/edit", status_code=302)


@route(
    router,
    "/my/datasets/submitted-for-review",
    method="GET",
    summary="Dataset submitted",
    description="Confirm that a dataset was submitted for review.",
    codes=(200, 403, 406),
)
def dataset_submitted(request: Request, db=Depends(get_db)):
    if not accepts_html(request):
        return error_406("text/html")
    depositor_account(request, db)
    return render_page(request, db, "depositor/submitted-for-review.html")


@route(
    router,
    "/my/datasets/{dataset_id}/edit",
    method="GET",
    summary="Edit a dataset",
    description=(
        "Show the edit form of a draft dataset. Collaborators need the `metadata_read` permission."
    ),
    codes=(200, 403, 406, 500),
)
def edit_dataset(dataset_id: str, request: Request, db=Depends(get_db)):
    if not accepts_html(request):
        return error_406("text/html")
    account_uuid = session_account(request, db)

    dataset = dataset_by_id_or_uuid(
        db, dataset_id, account_uuid, is_published=False, use_cache=False
    )
    if dataset is None:
        # NOTE: Kept as is for legacy parity, should be 404.
        message = f"account:{account_uuid} attempted to access dataset:{dataset_id}."
        return html_error(request, db, 403, audit_message=message)

    allowed, permissions = permission_record(db, account_uuid, dataset, "dataset", "metadata_read")
    if not allowed:
        message = (
            f"account:{account_uuid} attempted action requiring 'metadata_read' "
            f"on {dataset['uuid']}."
        )
        return html_error(request, db, 403, audit_message=message)

    if "git_uuid" not in dataset and not add_or_update_git_uuid_for_dataset(
        db, dataset, account_uuid
    ):
        return error_500(HTTP_500_AUDIT)

    derived_from = db.derived_from(dataset["uri"], limit=1)
    if derived_from:
        dataset["derived_from"] = derived_from[0]
    dataset["doi"] = standard_doi(
        dataset["container_uuid"], container_doi=value_or_none(dataset, "container_doi")
    )
    return render_page(
        request,
        db,
        "depositor/edit-dataset.html",
        container_uuid=dataset["container_uuid"],
        disable_collaboration=config.disable_collaboration,
        article=dataset,
        permissions=permissions,
        account=db.account_by_uuid(dataset["account_uuid"]),
        categories=db.categories_tree(),
        groups=groups_for_account(db, dataset["account_uuid"]),
        show_codecheck=config.enable_codecheck,
        allow_full_embargo=config.allow_full_embargo,
        file_deposit_notice=config.file_deposit_notice,
        minimum_keywords_count=config.minimum_keywords_count,
        api_token=get_token(request),
    )


@route(
    router,
    "/my/datasets/{dataset_id}/new-version-draft",
    method="GET",
    summary="Create a new version of a dataset",
    description=(
        "Create a draft from the published dataset and redirect to its edit page. Redirect to "
        "the existing draft if there is one, or to the list if that draft is deleted."
    ),
    codes=(302, 403, 406, 500),
)
def create_dataset_version(dataset_id: str, request: Request, db=Depends(get_db)):
    if not accepts_html(request):
        return error_406("text/html")
    account_uuid = depositor_account(request, db)

    dataset = dataset_by_id_or_uuid(db, dataset_id, account_uuid, is_published=True)
    container_uuid = value_or_none(dataset, "container_uuid")
    if container_uuid is None:
        # NOTE: Kept as is for legacy parity, should be 404.
        message = f"account:{account_uuid} attempted to create new version of dataset:{dataset_id}."
        return html_error(request, db, 403, audit_message=message)

    outcome = new_dataset_version(db, container_uuid, account_uuid)
    if outcome is VersionOutcome.FAILED:
        return error_500(HTTP_500_AUDIT)
    if outcome is VersionOutcome.DELETED_DRAFT_EXISTS:
        return RedirectResponse("/my/datasets", status_code=302)
    return RedirectResponse(f"/my/datasets/{container_uuid}/edit", status_code=302)
