"""WSGI dispatcher: send each request to the new FastAPI app or to legacy.

Never imports djehuty.web.wsgi; the legacy app is passed in.
"""

import json
import logging
from collections.abc import Iterable
from typing import Any
from urllib.parse import quote

from werkzeug.wrappers import Request

from djehuty.route_groups import group_for_path, target_for_path
from djehuty.storage_seal import is_sealed_storage_path
from djehuty.web.config import config

_log = logging.getLogger(__name__)
# The ACCESS level that djehuty.web.ui registers; keep the two the same.
_ACCESS = logging.INFO + 5
_ACCESS_LINE_GROUPS = ("admin",)

_STORAGE_SEALED_BODY = json.dumps(
    {"message": "Storage is temporarily unavailable for maintenance.", "code": "StorageMaintenance"}
).encode("utf-8")


class WebServiceDispatcher:
    def __init__(self, legacy, new, default="new", overrides=None):
        self.legacy = legacy
        self.new = new
        self.default = default
        self.overrides = overrides or {}

    def __call__(self, environ, start_response):
        path = environ.get("PATH_INFO", "")
        if config.storage_maintenance and is_sealed_storage_path(path):
            # Seal every byte-backed route (both stacks) before it is served.
            start_response(
                "503 Service Unavailable",
                [
                    ("Content-Type", "application/json"),
                    ("Content-Length", str(len(_STORAGE_SEALED_BODY))),
                    ("Retry-After", str(config.storage_maintenance_retry_after)),
                ],
            )
            if environ.get("REQUEST_METHOD") == "HEAD":
                return []
            return [_STORAGE_SEALED_BODY]
        if target_for_path(path, self.default, self.overrides) == "new":
            if group_for_path(path).name in _ACCESS_LINE_GROUPS:
                _log_access(environ)
            environ = _decodable(environ)
            if environ.get("REQUEST_METHOD") == "HEAD":
                return _without_body(self.new(environ, start_response))
            return self.new(environ, start_response)
        return self.legacy(environ, start_response)


def _log_access(environ: dict[str, Any]) -> None:
    """Write legacy's access line, ``<address> requested <method> <path>?<query>.``

    As legacy's WebServer.log_access_directly, or log_access_using_x_forwarded_for
    when use-x-forwarded-for is set. Like legacy, it is written before the route runs.
    """
    request = Request(environ)
    if config.use_x_forwarded_for:
        address = request.headers.get("X-Forwarded-For")
        if address is None:
            _log.error("Missing X-Forwarded-For header.")
            return
    else:
        address = request.remote_addr
    # Werkzeug's full_path, which legacy logs ("?" even without a query).
    full_path = f"{request.path}?{request.query_string.decode('utf-8', 'replace')}"
    _log.log(_ACCESS, "%s requested %s %s.", address, request.method, full_path)


def _decodable(environ: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of ENVIRON that a2wsgi can decode.

    a2wsgi crashes on a path that is not UTF-8 (/admin/%ff) and on a query
    string that is not ASCII (?q=é). In the path, the bad bytes become U+FFFD,
    as in Werkzeug. In the query string, they are percent-encoded.
    """
    path = environ.get("PATH_INFO", "").encode("latin-1").decode("utf-8", "replace")
    query = environ.get("QUERY_STRING", "").encode("latin-1")
    return {
        **environ,
        "PATH_INFO": path.encode("utf-8").decode("latin-1"),
        "QUERY_STRING": quote(query, safe=bytes(range(128))),
    }


def _without_body(app_iter: Iterable[bytes]) -> list[bytes]:
    """Run the new app to the end, but send no body: the answer to HEAD.

    Legacy's Werkzeug ``Response`` leaves out the body for HEAD; the new
    stack's answers come through a2wsgi, which does not. The headers stay,
    ``Content-Length`` included, as in legacy. A streamed answer is still read
    to the end (Starlette's ``FileResponse`` skips the body for HEAD itself).
    """
    try:
        for _ in app_iter:
            pass
    finally:
        close = getattr(app_iter, "close", None)
        if close is not None:
            close()
    return []


def build_wsgi_app(legacy_app, db, default="new", overrides=None):
    """Wrap the umbrella app + legacy in the dispatcher; fall back to legacy if
    the new stack cannot be imported."""
    try:
        from a2wsgi import ASGIMiddleware

        from djehuty.application import create_app

        new_app = ASGIMiddleware(create_app(db, email=getattr(legacy_app, "email", None)))
    except ImportError as error:
        if config.storage_maintenance:
            raise RuntimeError(
                "storage-maintenance requires the new HTTP stack, which is unavailable; "
                "refusing to serve legacy-only with the storage seal off."
            ) from error
        _log.warning("New HTTP stack unavailable (%s); serving legacy only.", error)
        return legacy_app
    except Exception as error:
        if config.storage_maintenance:
            raise RuntimeError(
                "storage-maintenance requires the new HTTP stack, which failed to build; "
                "refusing to serve legacy-only with the storage seal off."
            ) from error
        _log.error(
            "New HTTP stack failed to build (%s); serving legacy only.", error, exc_info=True
        )
        return legacy_app

    _log.info(
        "Web service: FastAPI dispatcher active (default=%s, overrides=%s).",
        default,
        overrides or {},
    )
    return WebServiceDispatcher(legacy_app, new_app, default, overrides)
