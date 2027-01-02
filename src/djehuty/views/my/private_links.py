"""Serve the private link pages of datasets and collections."""

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import RedirectResponse

from djehuty.api.dependencies import get_db
from djehuty.services.private_links import (
    LIFETIMES,
    create_private_link,
    delete_private_link,
    link_options,
    mark_expired,
)
from djehuty.views.my.dependencies import get_form_value, get_parameter, session_account
from djehuty.views.my.docs import (
    CollectionVersionId,
    DatasetVersionId,
    LinkId,
    query_parameter,
    request_body,
    route,
)
from djehuty.views.rendering import (
    ViewError,
    accepts_html,
    error_405,
    error_406,
    error_500,
    html_error,
    html_error_400,
    render_page,
)
from djehuty.web import validator

router = APIRouter(tags=["My / Private links"])

FORM_FIELDS = ("whom", "purpose", "anonymize_link", "expires_date")
GO_BACK = query_parameter("go_back", "Use `no` to hide the back link.")
LINK_BODY = request_body(
    "application/x-www-form-urlencoded",
    {
        "expires_date": {"type": "string", "enum": list(LIFETIMES), "default": "1 day"},
        "purpose": {
            "type": "string",
            "maxLength": 128,
            "example": "Share with manuscript reviewer",
        },
        "whom": {
            "type": "string",
            "maxLength": 128,
            "example": "Peer-reviewers of a journal",
        },
        "anonymize_link": {
            "type": "string",
            "enum": ["no", "on"],
            "default": "no",
            "description": "Use `on` to hide the authors and their affiliations.",
        },
    },
    required=("expires_date",),
)


def _checked_account(request: Request, db, item_uuid) -> str:
    """Return the acting account UUID, or raise a 406, 403 or 404 response."""
    if not accepts_html(request):
        raise ViewError(error_406("text/html"))
    account_uuid = session_account(request, db)
    if not validator.is_valid_uuid(item_uuid):
        raise ViewError(html_error(request, db, 404))
    return account_uuid


def _dataset(db, dataset_uuid, account_uuid) -> dict:
    """Return a dataset of the account in any state, or raise an IndexError."""
    return db.datasets(
        dataset_uuid=dataset_uuid,
        account_uuid=account_uuid,
        is_published=None,
        is_latest=None,
        limit=1,
    )[0]


def _collection(db, collection_uuid, account_uuid, **options) -> dict:
    """Return a collection of the account in any state, or raise an IndexError."""
    return db.collections(
        collection_uuid=collection_uuid,
        account_uuid=account_uuid,
        is_published=None,
        is_latest=None,
        limit=1,
        **options,
    )[0]


def _show_back(request: Request) -> bool:
    return get_parameter(request, "go_back") != "no"


def _delete(request: Request, db, item, account_uuid, link_id) -> Response:
    if not delete_private_link(db, item["container_uuid"], account_uuid, link_id):
        return error_500("An unexpected error has occurred (HTTP 500).")
    # Legacy stringifies a missing Referer into the Location header.
    return RedirectResponse(str(request.headers.get("Referer")), status_code=302)


@route(
    router,
    "/my/datasets/{dataset_uuid}/private_links",
    method="GET",
    summary="Private links of a dataset",
    description="List the private links of a dataset of the logged-in account.",
    codes=(200, 403, 404, 405, 406),
    query=(GO_BACK,),
)
def dataset_private_links(dataset_uuid: DatasetVersionId, request: Request, db=Depends(get_db)):
    if request.method not in ("GET", "HEAD"):
        return error_405(["GET"])

    account_uuid = _checked_account(request, db, dataset_uuid)
    try:
        dataset = _dataset(db, dataset_uuid, account_uuid)
    except IndexError:
        message = (
            f"account:{account_uuid} attempted to get private links of dataset:{dataset_uuid}."
        )
        return html_error(request, db, 403, audit_message=message)

    links = db.private_links(item_uri=dataset["uri"], account_uuid=account_uuid)
    mark_expired(links)
    return render_page(
        request,
        db,
        "depositor/dataset-private-links.html",
        dataset=dataset,
        show_back=_show_back(request),
        private_links=links,
    )


@route(
    router,
    "/my/datasets/{dataset_uuid}/private_link/new",
    method="POST",
    summary="Create a private link to a dataset",
    description="Create a private link and redirect to the list.",
    codes=(302, 400, 403, 404, 406),
    also=(),
    body=LINK_BODY,
)
@route(
    router,
    "/my/datasets/{dataset_uuid}/private_link/new",
    method="GET",
    summary="Private link form",
    description="Show the form to create a private link to a dataset of the logged-in account.",
    codes=(200, 403, 404, 405, 406),
    also=("HEAD", "PUT", "PATCH", "DELETE"),
)
def new_dataset_private_link(dataset_uuid: DatasetVersionId, request: Request, db=Depends(get_db)):
    account_uuid = _checked_account(request, db, dataset_uuid)
    try:
        dataset = _dataset(db, dataset_uuid, account_uuid)
    except IndexError:
        message = (
            f"account:{account_uuid} attempted to create private link for dataset:{dataset_uuid}."
        )
        return html_error(request, db, 403, audit_message=message)

    if request.method in ("GET", "HEAD"):
        return render_page(
            request, db, "depositor/new_private_link.html", dataset_uuid=dataset_uuid
        )

    if request.method == "POST":
        try:
            options = link_options({name: get_form_value(request, name) for name in FORM_FIELDS})
        except validator.ValidationError as error:
            return html_error_400(request, db, error.message, error.code)
        create_private_link(db, dataset["uuid"], account_uuid, "dataset", **options)
        return RedirectResponse(f"/my/datasets/{dataset_uuid}/private_links", status_code=302)

    return error_405(["GET", "HEAD", "POST"])


@route(
    router,
    "/my/datasets/{dataset_uuid}/private_link/{link_id}/delete",
    method="GET",
    summary="Delete a private link to a dataset",
    description="Delete a private link and redirect to the referring page.",
    codes=(302, 403, 404, 406, 500),
)
def delete_dataset_private_link(
    dataset_uuid: DatasetVersionId, link_id: LinkId, request: Request, db=Depends(get_db)
):
    account_uuid = _checked_account(request, db, dataset_uuid)
    # NOTE: Should be 404. As in legacy, an unknown dataset raises IndexError and answers 500.
    dataset = _dataset(db, dataset_uuid, account_uuid)
    return _delete(request, db, dataset, account_uuid, link_id)


@route(
    router,
    "/my/collections/{collection_uuid}/private_links",
    method="GET",
    summary="Private links of a collection",
    description="List the private links of a collection of the logged-in account.",
    codes=(200, 403, 404, 405, 406),
    query=(GO_BACK,),
)
def collection_private_links(
    collection_uuid: CollectionVersionId, request: Request, db=Depends(get_db)
):
    if request.method not in ("GET", "HEAD"):
        return error_405(["GET"])

    account_uuid = _checked_account(request, db, collection_uuid)
    try:
        collection = _collection(db, collection_uuid, account_uuid, use_cache=False)
    except IndexError:
        message = (
            f"account:{account_uuid} attempted to get private links of "
            f"collection:{collection_uuid}."
        )
        return html_error(request, db, 403, audit_message=message)

    return render_page(
        request,
        db,
        "depositor/collection-private-links.html",
        collection=collection,
        show_back=_show_back(request),
        private_links=db.private_links(item_uri=collection["uri"], account_uuid=account_uuid),
    )


@route(
    router,
    "/my/collections/{collection_uuid}/private_link/new",
    method="GET",
    summary="Create a private link to a collection",
    description="Create a private link that does not expire and redirect to the list.",
    codes=(302, 403, 404, 406, 500),
)
def new_collection_private_link(
    collection_uuid: CollectionVersionId, request: Request, db=Depends(get_db)
):
    account_uuid = _checked_account(request, db, collection_uuid)
    # NOTE: Should be 404. As in legacy, an unknown collection raises IndexError and answers 500.
    collection = _collection(db, collection_uuid, account_uuid)
    create_private_link(db, collection["uuid"], account_uuid, "collection")
    return RedirectResponse(f"/my/collections/{collection_uuid}/private_links", status_code=302)


@route(
    router,
    "/my/collections/{collection_uuid}/private_link/{link_id}/delete",
    method="GET",
    summary="Delete a private link to a collection",
    description="Delete a private link and redirect to the referring page.",
    codes=(302, 403, 404, 406, 500),
)
def delete_collection_private_link(
    collection_uuid: CollectionVersionId, link_id: LinkId, request: Request, db=Depends(get_db)
):
    account_uuid = _checked_account(request, db, collection_uuid)
    # NOTE: Should be 404. As in legacy, an unknown collection raises IndexError and answers 500.
    collection = _collection(db, collection_uuid, account_uuid)
    return _delete(request, db, collection, account_uuid, link_id)
