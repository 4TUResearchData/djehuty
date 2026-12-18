"""Authenticated /v2/account/articles files endpoints."""

from fastapi import APIRouter, Depends, Response
from fastapi.responses import JSONResponse

from djehuty.api.dependencies import get_db, get_token, require_auth
from djehuty.api.exceptions import ForbiddenError, InvalidInputError, NotFoundError
from djehuty.api.permissions import enforce_collaborative_permissions
from djehuty.api.services.article_service import ArticleService
from djehuty.api.v2.account.articles._shared import _ok, require_article_permission
from djehuty.services import file_names
from djehuty.web import formatter
from djehuty.web.config import config

router = APIRouter(prefix="/account", tags=["V2 / Account / Articles / Files"])


_FILE_EXAMPLE = {
    "id": None,
    "uuid": "d112d0cd-bc15-4f8e-9013-930750fc017a",
    "name": "README.md",
    "size": 3696,
    "is_link_only": False,
    "is_incomplete": False,
    "download_url": "https://data.4tu.nl/file/d7b3daa5-45e2-47b0-9910-0f7fa6a995b1/d112d0cd-bc15-4f8e-9013-930750fc017a",
    "supplied_md5": None,
    "computed_md5": "c5b36584a0d62d28e9bf9e6892d9ebac",
}


@router.get(
    "/articles/{dataset_id}/files",
    summary="List article files",
    responses={200: _ok("List of files", [_FILE_EXAMPLE])},
)
def list_private_article_files(
    dataset=Depends(require_article_permission("data_read")),
    account=Depends(require_auth),
    db=Depends(get_db),
):
    files = db.dataset_files(dataset_uri=dataset["uri"], account_uuid=account["uuid"])
    return JSONResponse(
        content=[
            formatter.format_file_for_dataset_record({**f, "base_url": config.base_url})
            for f in files
        ]
    )


@router.get(
    "/articles/{dataset_id}/files/{file_id}",
    summary="Get file details",
    responses={200: _ok("File details", _FILE_EXAMPLE)},
)
def get_private_article_file(
    file_id: str,
    dataset=Depends(require_article_permission("data_read")),
    account=Depends(require_auth),
    db=Depends(get_db),
):
    files = db.dataset_files(
        dataset_uri=dataset["uri"], file_uuid=file_id, account_uuid=account["uuid"]
    )
    if not files:
        # AS-IS: legacy dereferences a missing file (None) -> TypeError -> HTTP 500.
        return Response(status_code=500)
    return JSONResponse(
        content=formatter.format_file_details_record({**files[0], "base_url": config.base_url})
    )


@router.post(
    "/articles/{dataset_id}/files",
    summary="Register a file or link",
    description=(
        "Record a file or a link in a draft article (dataset). This only "
        "records the file's details: it does not upload the file's content.\n\n"
        "To record a file, send:\n"
        "- ``name``: the file's name (required)\n"
        "- ``size``: the file's size in bytes (required)\n"
        "- ``md5``: the file's MD5 checksum (optional). djehuty also "
        "calculates its own checksum from the file's content.\n\n"
        "To record a link instead, send only ``link``: the web address of "
        "the file.\n\n"
        "The response gives the address of the new record in ``location``.\n\n"
        "The ``name`` may include folders, separated by ``/``, such as "
        "``raw/microscopy/image1.tif``. A Windows path with ``\\`` works too: "
        "``raw\\microscopy\\image1.tif`` is stored as "
        "``raw/microscopy/image1.tif``. Each folder and file name can be up to "
        "255 characters long, and the whole name, folders included, up to 1024. "
        "djehuty removes empty and ``.`` folders, so ``/raw//./image1.tif`` is "
        "stored as ``raw/image1.tif``.\n\n"
        "The request is refused with ``InvalidFileName`` when the name:\n"
        "- is empty\n"
        "- ends with a folder instead of a file, such as ``raw/``\n"
        "- has ``..`` as a folder or file name, such as ``../image1.tif``\n"
        "- contains control characters, such as a line break or a tab\n"
        "- has a folder or file name longer than 255 characters\n"
        "- is longer than 1024 characters, folders included\n\n"
        "A name sent with more than 4096 characters is refused with "
        "``ValueTooLong`` instead.\n\n"
        "The request is refused with ``FileNameConflict`` when a file and a "
        "folder in the dataset would have the same name. For example, a file "
        "called ``raw`` and a file called ``raw/image1.tif`` cannot both "
        "exist, because ``raw`` would be both a file and a folder."
    ),
)
def create_article_file(
    dataset_id: str,
    body: dict,
    account=Depends(require_auth),
    db=Depends(get_db),
    token: str | None = Depends(get_token),
):
    from djehuty.web import validator

    try:
        link = validator.string_value(body, "link", 0, 1000, False)
        dataset = ArticleService(db)._resolve_dataset(
            dataset_id, account_uuid=account["uuid"], is_published=False
        )
        if dataset is None:
            raise ForbiddenError()
        enforce_collaborative_permissions(db, account["uuid"], dataset, "dataset", "data_edit")

        if link is not None:
            file_id = file_names.add_file(
                db,
                dataset["uri"],
                account["uuid"],
                None,
                is_link_only=True,
                download_url=link,
            )
        else:
            supplied_md5 = validator.string_value(body, "md5", 32, 32)
            name = file_names.normalize(
                validator.string_value(body, "name", 0, file_names.MAX_SENT_LENGTH, True)
            )
            size = validator.integer_value(body, "size", 0, pow(2, 63), True)
            file_id = file_names.add_file(
                db,
                dataset["uri"],
                account["uuid"],
                name,
                is_link_only=False,
                upload_token=token,
                supplied_md5=supplied_md5,
                size=size,
            )

        if file_id is None:
            return Response(status_code=500)

        return JSONResponse(
            status_code=201,
            content={
                "location": f"{config.base_url}/v2/account/articles/{dataset_id}/files/{file_id}"
            },
        )
    except validator.ValidationError as error:
        raise InvalidInputError(error.message, error.code) from error
    except file_names.InvalidFileNameError as error:
        raise InvalidInputError(str(error), error.code) from error


@router.delete(
    "/articles/{dataset_id}/files",
    summary="Remove all files",
)
def delete_all_article_files(
    dataset_id: str, body: dict, account=Depends(require_auth), db=Depends(get_db)
):
    from djehuty.web import validator

    try:
        remove_all = validator.boolean_value(body, "remove_all", when_none=False)
    except validator.ValidationError as error:
        raise InvalidInputError(error.message, error.code) from error
    if remove_all is False:
        raise InvalidInputError("Expected a 'remove_all' field.", "400")

    service = ArticleService(db)
    dataset = service._resolve_dataset(dataset_id, account_uuid=account["uuid"], is_published=False)
    if dataset is None:
        raise ForbiddenError()
    enforce_collaborative_permissions(db, account["uuid"], dataset, "dataset", "data_remove")

    if db.delete_items_all_from_list(dataset["uri"], "files"):
        db.cache.invalidate_by_prefix(f"{account['uuid']}_storage")
        db.cache.invalidate_by_prefix(f"{dataset['uuid']}_dataset_storage")
        return Response(status_code=204)
    return Response(status_code=500)


@router.delete(
    "/articles/{dataset_id}/files/{file_id}",
    summary="Delete a file",
)
def delete_private_article_file(
    file_id: str,
    dataset=Depends(require_article_permission("data_remove")),
    account=Depends(require_auth),
    db=Depends(get_db),
):
    from rdflib import URIRef

    from djehuty.utils.rdf import uuid_to_uri

    files = db.dataset_files(
        dataset_uri=dataset["uri"], file_uuid=file_id, account_uuid=account["uuid"]
    )
    if not files:
        raise NotFoundError()
    db.delete_item_from_list(dataset["uri"], "files", URIRef(uuid_to_uri(files[0]["uuid"], "file")))
    db.cache.invalidate_by_prefix(f"{account['uuid']}_storage")
    db.cache.invalidate_by_prefix(f"{dataset['uuid']}_dataset_storage")
    return Response(status_code=204)
