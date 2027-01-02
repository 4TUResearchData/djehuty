"""Register the ``/my`` routes with their OpenAPI descriptions."""

from typing import Annotated

from fastapi import APIRouter, Depends, Path
from fastapi.responses import HTMLResponse

from djehuty.api.dependencies import session_token_header

ALL_METHODS = ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE")

RESPONSES = {
    200: "HTML page.",
    205: "Saved.",
    302: "Redirect.",
    303: "Redirect after a delete or restore.",
    400: "Invalid input.",
    403: "Not logged in, not allowed, or the item does not exist for this account.",
    404: "Malformed UUID, or the feature is not configured.",
    405: "Method not allowed.",
    406: "The client does not accept text/html.",
    415: "The request body is not JSON.",
    500: "The operation failed.",
}

DatasetId = Annotated[
    str, Path(description="The dataset's numeric ID or container UUID, as in its edit page URL.")
]
CollectionId = Annotated[
    str,
    Path(description="The collection's numeric ID or container UUID, as in its edit page URL."),
]
DatasetVersionId = Annotated[
    str,
    Path(
        description=(
            "The UUID of one version of the dataset, as in its private links URL. "
            "This is not the container UUID of the edit page."
        )
    ),
]
CollectionVersionId = Annotated[
    str,
    Path(
        description=(
            "The UUID of one version of the collection, as in its private links URL. "
            "This is not the container UUID of the edit page."
        )
    ),
]
PhysicalSampleId = Annotated[
    str, Path(description="The physical sample's container UUID, as in its edit page URL.")
]
SessionId = Annotated[str, Path(description="The session's UUID, as in its edit page URL.")]
LinkId = Annotated[
    str, Path(description="The private link's ID, as in its delete link on the private links page.")
]


def request_body(content_type: str, properties: dict, required: tuple = ()) -> dict:
    """Return the OpenAPI description of a request body with PROPERTIES."""
    schema = {"type": "object", "properties": properties}
    if required:
        schema["required"] = list(required)
    return {"required": True, "content": {content_type: {"schema": schema}}}


def query_parameter(name: str, description: str) -> dict:
    """Return the OpenAPI description of an optional query parameter."""
    return {
        "name": name,
        "in": "query",
        "required": False,
        "description": description,
        "schema": {"type": "string"},
    }


def route(
    router: APIRouter,
    path: str,
    *,
    method: str,
    summary: str,
    description: str,
    codes: tuple,
    also: tuple = ALL_METHODS,
    body: dict | None = None,
    query: tuple = (),
    accepts_token: bool = True,
):
    """Register a handler with one documented method and the rest of ALSO hidden.

    BODY and QUERY only document the request. The handler reads it itself.
    """
    extra = {}
    if body:
        extra["requestBody"] = body
    if query:
        extra["parameters"] = list(query)

    def register(handler):
        router.add_api_route(
            path,
            handler,
            methods=[method],
            summary=summary,
            description=description,
            response_class=HTMLResponse,
            responses={code: {"description": RESPONSES[code]} for code in codes},
            dependencies=[Depends(session_token_header)] if accepts_token else None,
            openapi_extra=extra or None,
        )
        hidden = [other for other in also if other != method]
        if hidden:
            router.add_api_route(path, handler, methods=hidden, include_in_schema=False)
        return handler

    return register
