"""Serve the collection pages under ``/my/collections``."""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse

from djehuty.api.dependencies import get_db
from djehuty.services.collections import (
    add_item_counts,
    collection_by_id_or_uuid,
    new_collection,
    new_collection_version,
)
from djehuty.services.datacite import standard_doi
from djehuty.services.drafts import groups_for_account
from djehuty.services.permissions import account_can_use_igsn
from djehuty.utils.convenience import value_or_none
from djehuty.views.my.dependencies import depositor_account, session_account
from djehuty.views.my.docs import CollectionId, route
from djehuty.views.rendering import accepts_html, error_406, error_500, html_error, render_page

router = APIRouter(tags=["My / Collections"])

HTTP_500_AUDIT = "An unexpected error has occurred (HTTP 500)."


@route(
    router,
    "/my/collections",
    method="GET",
    summary="Collections of the account",
    description="List the draft and published collections of the logged-in account.",
    codes=(200, 403, 406),
)
def my_collections(request: Request, db=Depends(get_db)):
    if not accepts_html(request):
        return error_406("text/html")
    account_uuid = session_account(request, db)

    drafts = db.collections(account_uuid=account_uuid, is_published=False, limit=10000)
    published = db.collections(
        account_uuid=account_uuid, is_published=True, is_latest=True, limit=10000
    )
    add_item_counts(db, drafts + published)
    return render_page(
        request,
        db,
        "depositor/my-collections.html",
        draft_collections=drafts,
        published_collections=published,
        can_use_igsn=account_can_use_igsn(db, account_uuid),
    )


@route(
    router,
    "/my/collections/new",
    method="GET",
    summary="Create a collection",
    description=(
        "Create an empty draft with the logged-in account as author and redirect to its edit page."
    ),
    codes=(302, 403, 406, 500),
)
def create_collection(request: Request, db=Depends(get_db)):
    if not accepts_html(request):
        return error_406("text/html")
    account_uuid = depositor_account(request, db)

    container_uuid = new_collection(db, account_uuid)
    if container_uuid is None:
        return error_500(HTTP_500_AUDIT)
    return RedirectResponse(f"/my/collections/{container_uuid}/edit", status_code=302)


@route(
    router,
    "/my/collections/published/{collection_id}",
    method="GET",
    summary="Collection published",
    description="Confirm that a collection was published and link to its public page.",
    codes=(200, 403, 406),
)
def collection_published(collection_id: CollectionId, request: Request, db=Depends(get_db)):
    if not accepts_html(request):
        return error_406("text/html")
    depositor_account(request, db)
    return render_page(
        request, db, "depositor/published-collection.html", collection_id=collection_id
    )


@route(
    router,
    "/my/collections/{collection_id}/edit",
    method="GET",
    summary="Edit a collection",
    description="Show the edit form of a draft collection of the logged-in account.",
    codes=(200, 403, 406),
)
def edit_collection(collection_id: CollectionId, request: Request, db=Depends(get_db)):
    if not accepts_html(request):
        return error_406("text/html")
    account_uuid = session_account(request, db)

    collection = collection_by_id_or_uuid(db, collection_id, account_uuid, is_published=False)
    if collection is None:
        # NOTE: Kept as is for legacy parity, should be 404.
        message = f"account:{account_uuid} attempted to edit collection:{collection_id}."
        return html_error(request, db, 403, audit_message=message)

    account = db.account_by_uuid(account_uuid)
    collection["doi"] = standard_doi(
        collection["container_uuid"], container_doi=value_or_none(collection, "container_doi")
    )
    return render_page(
        request,
        db,
        "depositor/edit-collection.html",
        collection=collection,
        account=account,
        categories=db.categories_tree(),
        groups=groups_for_account(db, account),
    )


@route(
    router,
    "/my/collections/{collection_id}/new-version-draft",
    method="GET",
    summary="Create a new version of a collection",
    description=(
        "Create a draft from the published collection and redirect to its edit page. "
        "Redirect to the existing draft if there is one."
    ),
    codes=(302, 403, 406, 500),
)
def create_collection_version(collection_id: CollectionId, request: Request, db=Depends(get_db)):
    if not accepts_html(request):
        return error_406("text/html")
    account_uuid = depositor_account(request, db)

    collection = collection_by_id_or_uuid(db, collection_id, account_uuid, is_published=True)
    container_uuid = value_or_none(collection, "container_uuid")
    if container_uuid is None:
        # NOTE: Kept as is for legacy parity, should be 404.
        message = (
            f"account:{account_uuid} attempted to create new version of collection:{collection_id}."
        )
        return html_error(request, db, 403, audit_message=message)

    if not new_collection_version(db, collection_id, container_uuid, account_uuid):
        return error_500(HTTP_500_AUDIT)
    return RedirectResponse(f"/my/collections/{container_uuid}/edit", status_code=302)


@route(
    router,
    "/my/collections/{collection_id}/delete",
    method="GET",
    summary="Delete a collection draft",
    description="Delete the draft of a collection and redirect to the list.",
    codes=(303, 403, 406, 500),
)
def delete_collection(collection_id: CollectionId, request: Request, db=Depends(get_db)):
    if not accepts_html(request):
        return error_406("text/html")
    account_uuid = depositor_account(request, db)

    collection = collection_by_id_or_uuid(db, collection_id, account_uuid, is_published=False)
    if collection is None:
        # NOTE: Kept as is for legacy parity, should be 404.
        message = f"account:{account_uuid} attempted to delete collection:{collection_id}."
        return html_error(request, db, 403, audit_message=message)

    deleted = db.delete_collection_draft(
        container_uuid=collection["container_uuid"], account_uuid=account_uuid
    )
    if deleted is None:
        return error_500(HTTP_500_AUDIT)
    return RedirectResponse("/my/collections", status_code=303)
