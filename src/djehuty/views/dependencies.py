"""Guards for the HTML views: the checks a route runs before its handler.

Each guard is a FastAPI dependency that answers the request itself when its
check fails: it raises ``ViewError`` with legacy's answer. A route lists its
guards in its decorator, in the order legacy runs the checks:

    @router.api_route(
        "/admin/dashboard",
        methods=ANY_METHOD,
        dependencies=[
            Depends(require_accepts("text/html")),
            Depends(require_privilege("may_administer")),
        ],
    )

FastAPI runs the ``dependencies`` of a route before the handler, in the order
they are listed, so a request that fails two checks gets the error of the
first one, as in legacy.

A guarded route reads the request body in its handler only, with
``get_json``, ``get_data`` or ``get_parameter``. A ``Body``, ``Form`` or
``File`` parameter would make FastAPI read the body before the guards run,
and legacy never reads the body of a request it refuses.
"""

from collections.abc import Callable

from fastapi import Depends, Request

from djehuty.api.dependencies import get_db
from djehuty.views.rendering import (
    ViewError,
    accepts_content_type,
    cookie_token,
    error_405,
    error_406,
    html_error,
)
from djehuty.web.database import SparqlInterface


def require_method(*methods: str) -> Callable[[Request], None]:
    """405 unless the request method is one of METHODS.

    The method check of legacy's ``default_error_handling``: HEAD is allowed
    when GET is, and the 405 lists the methods as a Python list
    (``Acceptable methods: ['PUT']``). Legacy handlers that call ``error_405``
    with a string, such as ``error_405("GET")``, answer
    ``Acceptable methods: GET`` and refuse HEAD; this guard does not copy them.
    """
    if not methods:
        raise ValueError("require_method needs at least one method.")
    allowed = list(methods)

    def dependency(request: Request) -> None:
        if request.method not in allowed and not ("GET" in allowed and request.method == "HEAD"):
            raise ViewError(error_405(allowed))

    return dependency


def require_accepts(content_type: str) -> Callable[[Request], None]:
    """406 unless the client accepts CONTENT_TYPE.

    As legacy's ``accepts_content_type`` with ``strict=False``: no ``Accept``
    header, or one with ``*/*``, is enough. An empty one is not.
    """

    def dependency(request: Request) -> None:
        if not accepts_content_type(request, content_type, strict=False):
            raise ViewError(error_406(content_type))

    return dependency


def require_privilege(*privileges: str) -> Callable[..., None]:
    """403 unless the caller has all PRIVILEGES.

    Each privilege is the name of a ``db.may_*`` method. They are asked in
    order, and the next one only when the caller has the one before. The
    token is read from the session cookie only (legacy's ``token_from_cookie``),
    never from the ``Authorization`` header.
    """
    # Without a privilege, all() would let every caller in.
    if not privileges:
        raise ValueError("require_privilege needs at least one privilege.")

    def dependency(request: Request, db: SparqlInterface = Depends(get_db)) -> None:
        token = cookie_token(request)
        if not all(getattr(db, privilege)(token) for privilege in privileges):
            raise ViewError(html_error(request, db, 403))

    return dependency
