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
from djehuty.services.permissions import account_can_use_igsn, is_permitted, permission_record
from djehuty.utils.convenience import value_or_none
from djehuty.views.my.dependencies import depositor_account, get_form_value, session_account
from djehuty.views.my.docs import DatasetId, request_body, route
from djehuty.views.rendering import (
    ViewError,
    accepts_html,
    error_405,
    error_406,
    error_500,
    html_error,
    render_page,
)
from djehuty.web.config import config

router = APIRouter(tags=["My / Datasets"])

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
def edit_dataset(dataset_id: DatasetId, request: Request, db=Depends(get_db)):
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
def create_dataset_version(dataset_id: DatasetId, request: Request, db=Depends(get_db)):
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


def _removable_draft(
    request: Request, db, account_uuid, dataset_id, action: str, is_deleted: bool
) -> dict:
    """Return the draft if the account may remove it, or raise a 403 response."""
    dataset = dataset_by_id_or_uuid(
        db, dataset_id, account_uuid, is_published=False, is_deleted=is_deleted
    )
    if dataset is None:
        # NOTE: Kept as is for legacy parity, should be 404.
        message = f"account:{account_uuid} attempted to {action} dataset:{dataset_id}."
        raise ViewError(html_error(request, db, 403, audit_message=message))
    if not is_permitted(db, account_uuid, dataset, "dataset", "metadata_remove"):
        message = (
            f"account:{account_uuid} attempted action requiring 'metadata_remove' "
            f"on {dataset['uuid']}."
        )
        raise ViewError(html_error(request, db, 403, audit_message=message))
    return dataset


@route(
    router,
    "/my/datasets/{dataset_id}/delete",
    method="GET",
    summary="Delete a dataset draft",
    description=(
        "Move a draft to the deleted drafts and redirect to the list. Collaborators need the "
        "`metadata_remove` permission."
    ),
    codes=(303, 403, 404, 406),
)
def delete_dataset(dataset_id: DatasetId, request: Request, db=Depends(get_db)):
    if not accepts_html(request):
        return error_406("text/html")
    account_uuid = depositor_account(request, db)

    dataset = _removable_draft(request, db, account_uuid, dataset_id, "delete", is_deleted=False)
    if not db.soft_delete_dataset_draft(
        dataset["container_uuid"], dataset["uuid"], account_uuid, dataset["account_uuid"]
    ):
        # NOTE: Kept as is for legacy parity, should be 500.
        return html_error(request, db, 404)
    return RedirectResponse("/my/datasets", status_code=303)


@route(
    router,
    "/my/datasets/{dataset_id}/restore",
    method="POST",
    summary="Restore a deleted dataset draft",
    description=(
        "Restore a deleted draft and redirect to the list. Collaborators need the "
        "`metadata_remove` permission."
    ),
    codes=(303, 403, 405, 406, 500),
)
def restore_dataset(dataset_id: DatasetId, request: Request, db=Depends(get_db)):
    if request.method != "POST":
        return error_405("POST")
    if not accepts_html(request):
        return error_406("text/html")
    account_uuid = depositor_account(request, db)

    dataset = _removable_draft(request, db, account_uuid, dataset_id, "restore", is_deleted=True)
    if not db.restore_dataset_draft(
        dataset["container_uuid"], dataset["uuid"], account_uuid, dataset["account_uuid"]
    ):
        return error_500(HTTP_500_AUDIT)
    return RedirectResponse("/my/datasets", status_code=303)


@route(
    router,
    "/my/datasets/{dataset_id}/delete-permanently",
    method="POST",
    summary="Permanently delete a dataset draft",
    description=(
        "Permanently delete a deleted draft and redirect to the list. Show the confirmation page "
        "again unless `confirm` is `yes`. Collaborators need the `metadata_remove` permission."
    ),
    codes=(200, 303, 403, 406, 500),
    also=(),
    body=request_body(
        "application/x-www-form-urlencoded",
        {
            "confirm": {
                "type": "string",
                "enum": ["no", "yes"],
                "default": "no",
                "description": "Use `yes` to delete the draft.",
            }
        },
    ),
)
@route(
    router,
    "/my/datasets/{dataset_id}/delete-permanently",
    method="GET",
    summary="Permanent delete confirmation",
    description=(
        "Show the confirmation page to permanently delete a deleted draft. Collaborators need the "
        "`metadata_remove` permission."
    ),
    codes=(200, 403, 406),
    also=("HEAD", "PUT", "PATCH", "DELETE"),
)
def delete_dataset_permanently(dataset_id: DatasetId, request: Request, db=Depends(get_db)):
    if not accepts_html(request):
        return error_406("text/html")
    account_uuid = depositor_account(request, db)

    dataset = _removable_draft(
        request, db, account_uuid, dataset_id, "permanently delete", is_deleted=True
    )
    template = "depositor/delete-dataset-permanently.html"
    if request.method != "POST":
        return render_page(request, db, template, dataset=dataset)
    if get_form_value(request, "confirm") != "yes":
        error = "Please tick the confirmation box. Nothing was deleted."
        return render_page(request, db, template, dataset=dataset, error=error)

    if not db.delete_dataset_draft(
        dataset["container_uuid"], dataset["uuid"], account_uuid, dataset["account_uuid"]
    ):
        return error_500(HTTP_500_AUDIT)
    return RedirectResponse("/my/datasets", status_code=303)
