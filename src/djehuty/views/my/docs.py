"""Route registration with OpenAPI descriptions for the ``/my/*`` views.

Most legacy handlers answer on any method. Only the method the UI uses is
documented, the others are registered hidden.
"""

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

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


def route(
    router: APIRouter,
    path: str,
    *,
    method: str,
    summary: str,
    description: str,
    codes: tuple,
    also: tuple = ALL_METHODS,
):
    """Register a handler with one documented method and the rest of ALSO hidden."""

    def register(handler):
        router.add_api_route(
            path,
            handler,
            methods=[method],
            summary=summary,
            description=description,
            response_class=HTMLResponse,
            responses={code: {"description": RESPONSES[code]} for code in codes},
        )
        hidden = [other for other in also if other != method]
        if hidden:
            router.add_api_route(path, handler, methods=hidden, include_in_schema=False)
        return handler

    return register
