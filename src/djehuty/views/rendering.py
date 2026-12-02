"""Shared page renderer for HTML views on the new stack.

Reproduces the legacy ``WebServer.__render_template`` /
``__base_template_parameters`` context so ``layout.html`` and everything that
extends it renders identically whether served new or legacy. The Jinja
environment mirrors the legacy one (same template roots, autoescape, and the
``css_string`` filter); the per-request context is read straight off the shared
``config`` singleton plus ``db`` permission checks -- no ``djehuty.web.wsgi``.

It also has ports of legacy's response helpers (``error_400``, ``error_405``,
...), of legacy's ``get_parameter``, and of Werkzeug's ``get_data`` and
``get_json``.
"""

import json
import logging
import uuid
from io import BytesIO
from pathlib import Path

import anyio
from fastapi import FastAPI, Request, Response
from fastapi.responses import PlainTextResponse
from fastapi.templating import Jinja2Templates
from jinja2 import Environment, FileSystemLoader
from werkzeug.exceptions import HTTPException, UnsupportedMediaType
from werkzeug.http import dump_cookie, parse_cookie
from werkzeug.urls import iri_to_uri
from werkzeug.wrappers import Request as WerkzeugRequest

from djehuty.api.dependencies import get_db
from djehuty.utils.convenience import css_string
from djehuty.web.config import config

_log = logging.getLogger(__name__)


_TEMPLATE_DIR = Path(__file__).resolve().parents[1] / "web" / "resources" / "html_templates"
_env = Environment(loader=FileSystemLoader([str(_TEMPLATE_DIR), "/"]), autoescape=True)
_env.filters["css_string"] = css_string

templates = Jinja2Templates(env=_env)


class ViewError(Exception):
    """Raise this to answer with RESPONSE straight away.

    Used by the guards in ``djehuty.views.dependencies``, by the review
    dependencies, and by ``get_json`` and ``get_parameter``. The handler in
    ``register_views_exception_handlers`` sends the response.
    """

    def __init__(self, response: Response):
        self.response = response


def accepts_content_type(request: Request, content_type: str, strict: bool = True) -> bool:
    """Faithful port of legacy ``accepts_content_type``.

    A missing ``Accept`` header counts as ``*/*`` (so ``not strict``); an empty
    one accepts nothing.
    """
    acceptable = request.headers.get("Accept")
    if acceptable is None:
        return not strict
    if not acceptable:
        return False
    exact_match = content_type in acceptable
    if strict:
        return exact_match
    return "*/*" in acceptable or exact_match


def accepts_html(request: Request, strict: bool = False) -> bool:
    """Port of legacy ``accepts_html``."""
    return accepts_content_type(request, "text/html", strict=strict)


def _cookie(request: Request, name: str) -> str | None:
    """Cookie NAME, read with Werkzeug's parser like legacy.

    If NAME is sent twice, legacy uses the first value; Starlette's
    ``request.cookies`` would use the last.
    """
    return parse_cookie(request.headers.get("cookie")).get(name)


def cookie_token(request: Request) -> str | None:
    """Port of legacy ``token_from_cookie``: never reads the ``Authorization`` header."""
    return _cookie(request, "djehuty_session")


def token_from_request(request: Request) -> str | None:
    """Port of legacy ``token_from_request``.

    The session cookie (its first value, as in ``cookie_token``), else the
    ``Authorization`` header. A ``token `` prefix is removed from either.
    """
    token = cookie_token(request)
    if token is None:
        token = request.headers.get("Authorization")
    if token is not None and token.startswith("token "):
        token = token[6:]
    return token


def set_cookie(response: Response, key: str, value: str) -> None:
    """Port of legacy ``response.set_cookie(key, value, secure=config.in_production)``.

    Werkzeug writes the header, so it is the same as legacy's. Starlette's
    ``set_cookie`` would add ``SameSite=lax``, put quotes around a value with
    a ``/``, and write ``Secure`` after ``Path``. A VALUE of None raises
    ``TypeError``, as in legacy.
    """
    response.headers.append("set-cookie", dump_cookie(key, value, secure=config.in_production))


def audit(message: str, logger: logging.Logger = _log) -> None:
    """Log MESSAGE at the AUDIT level, like legacy's ``self.log.audit``.

    The log shows the name of LOGGER with the line, so a route passes its own
    module's logger. ``ui.py`` adds the AUDIT level at start-up; without it,
    WARNING is used.
    """
    level = logging.getLevelName("AUDIT")
    logger.log(level if isinstance(level, int) else logging.WARNING, message)


def build_page_context(request: Request, db) -> dict:
    """Build the ``layout.html`` context for a request, matching legacy.

    A plain function (not just a dependency) so error helpers can build the
    context without the dependency-injection machinery. Reproduces
    ``__render_template`` field-for-field, including the quirk that
    ``is_reviewing``/``session_token`` derive from different token sources than
    the ``may_*`` privilege flags.
    """
    token = cookie_token(request)
    account = db.account_by_session_token(token) if token else None

    context = {
        "nonce": uuid.uuid4().hex,
        "custom_stylesheets": config.custom_stylesheets,
        "djehuty_version": config.djehuty_version,
        "large_footer": config.large_footer,
        "small_footer": config.small_footer,
        "maintenance_mode": config.maintenance_mode,
        "storage_maintenance": config.storage_maintenance,
        "path": request.url.path,
        "sandbox_message": config.sandbox_message,
        "site_description": config.site_description,
        "site_name": config.site_name,
        "site_shorttag": config.site_shorttag,
        "startup_timestamp": config.startup_timestamp,
        "base_url": config.base_url,
        "identity_provider": config.identity_provider,
        "in_production": config.in_production,
        "is_logged_in": account is not None,
        "may_deposit": db.is_depositor(token, account),
        "menu": config.menu,
        "orcid_client_id": config.orcid_client_id,
        "orcid_endpoint": config.orcid_endpoint,
        "publisher_rors": config.publisher_rors,
        "support_email_address": config.support_email_address,
    }

    if account is None:
        context.update(session_token=None, impersonating_account=None, is_reviewing=None)
        return context

    impersonator_token = _cookie(request, "impersonator_djehuty_session")
    is_reviewing = db.may_review(impersonator_token)
    if not is_reviewing:
        is_reviewing = db.may_review_institution(impersonator_token)
    context.update(
        impersonating_account=account if impersonator_token else None,
        is_reviewing=is_reviewing,
        may_administer=db.may_administer(token, account),
        may_impersonate=db.may_impersonate(token, account),
        may_query=db.may_query(token, account),
        may_review=db.may_review(token, account),
        may_review_institution=db.may_review_institution(token, account),
        may_review_integrity=db.may_review_integrity(token, account),
        may_review_quotas=db.may_review_quotas(token, account),
        session_token=token_from_request(request),
    )
    return context


def render_page(
    request: Request, db, template_name: str, status_code: int = 200, **context
) -> Response:
    """Render a template with the full page context.

    The base context overrides page-specific keys on collision, matching legacy
    ``template.render({**context, **parameters})``. Rendered pages carry the
    legacy ``Server`` header (raw redirects do not).
    """
    merged = {**context, **build_page_context(request, db)}
    response = templates.TemplateResponse(request, template_name, merged, status_code=status_code)
    response.headers["Server"] = config.site_name
    return response


def legacy_response(
    content: str | bytes, media_type: str = "application/json", status_code: int = 200
) -> Response:
    """Port of legacy ``WebServer.response``: CONTENT plus the ``Server`` header.

    Pass JSON as a ``json.dumps`` string, like legacy. ``JSONResponse`` writes
    other bytes: no spaces after ``:`` and ``,``, and non-ASCII not escaped.
    """
    response = Response(content=content, media_type=media_type, status_code=status_code)
    response.headers["Server"] = config.site_name
    return response


def html_error(request: Request, db, status_code: int) -> Response:
    """Port of legacy ``error_403``/``error_404``: HTML page or JSON by Accept."""
    if accepts_content_type(request, "text/html", strict=True):
        template = "404.html" if status_code == 404 else "403.html"
        return render_page(request, db, template, status_code=status_code)
    message = "This resource does not exist." if status_code == 404 else "Not allowed."
    return legacy_response(json.dumps({"message": message}), status_code=status_code)


def html_authorization_failed(request: Request, db) -> Response:
    """Port of legacy ``error_authorization_failed`` (403)."""
    if accepts_content_type(request, "text/html", strict=True):
        return render_page(request, db, "403.html", status_code=403)
    body = {"message": "Invalid or unknown session token", "code": "InvalidSessionToken"}
    return legacy_response(json.dumps(body), status_code=403)


def error_406(allowed_formats: str = "text/html") -> Response:
    """Port of legacy ``error_406``."""
    response = PlainTextResponse(f"Acceptable formats: {allowed_formats}", status_code=406)
    response.headers["Server"] = config.site_name
    return response


def error_500(audit_log_message: str | None = None) -> Response:
    """Port of legacy ``error_500``: an empty 500, and AUDIT_LOG_MESSAGE in the log."""
    if audit_log_message is None:
        audit_log_message = "An unexpected error has occurred (HTTP 500)."
    audit(audit_log_message)
    return legacy_response(b"", status_code=500)


def respond_204() -> Response:
    """Port of legacy ``respond_204``."""
    return legacy_response(b"", media_type="text/plain", status_code=204)


def error_400(request: Request, db, message: str, code: str | int) -> Response:
    """Port of legacy ``error_400``: the 400 page if the client asks for HTML, else JSON.

    CODE is a name such as ``"InvalidUuid"``, or the number 400 (some handlers).
    """
    errors = {"message": message, "code": code}
    if accepts_content_type(request, "text/html", strict=True):
        return render_page(request, db, "400.html", status_code=400, message=errors)
    return legacy_response(json.dumps(errors), status_code=400)


def error_405(allowed_methods: list[str] | str) -> Response:
    """Port of legacy ``error_405``. A list is printed as it is: ``['PUT']``."""
    return legacy_response(
        f"Acceptable methods: {allowed_methods}", media_type="text/plain", status_code=405
    )


def default_error_handling(
    request: Request, methods: list[str] | str, content_type: str
) -> Response | None:
    """Port of legacy ``default_error_handling``.

    Returns a 405 if the method is not in METHODS, else a 406 if the client
    does not accept CONTENT_TYPE, else None.
    """
    if isinstance(methods, str):
        methods = [methods]
    if request.method not in methods and not ("GET" in methods and request.method == "HEAD"):
        return error_405(methods)
    if not accepts_content_type(request, content_type, strict=False):
        return error_406(content_type)
    return None


class MalformedJsonError(Exception):
    """Raised by ``get_json`` for a body that is not valid JSON.

    If the handler does not catch it (the merge handlers do), it becomes
    ``error_400(description, 400)``, like legacy's ``BadRequest``.
    """

    def __init__(self, description: str):
        super().__init__(description)
        self.description = description


def get_data(request: Request) -> bytes:
    """Port of Werkzeug's ``get_data``: the raw request body.

    The body is read only now, so a request refused earlier (say, with a 403)
    is never read, as in legacy. Call it from a plain ``def`` handler only:
    ``anyio.from_thread.run`` needs the worker thread FastAPI runs those in.
    """
    return anyio.from_thread.run(request.body)


def werkzeug_response(error: HTTPException) -> Response:
    """Werkzeug's own answer for ERROR, as legacy's dispatcher logs and sends it."""
    _log.error("Unknown error in dispatch_request: %s", error)
    answer = error.get_response()
    headers = dict(answer.headers)
    if "Location" in headers:
        # Werkzeug quotes the URL only when it sends the answer
        # (Response.get_wsgi_headers), so the log line keeps it as it was.
        headers["Location"] = iri_to_uri(headers["Location"])
    return Response(content=answer.get_data(), status_code=answer.status_code, headers=headers)


def _werkzeug_error(error: HTTPException) -> ViewError:
    """``werkzeug_response`` as an exception, for the helpers below to raise."""
    return ViewError(werkzeug_response(error))


def get_json(request: Request):
    """Port of Werkzeug's ``get_json``. Call it from a plain ``def`` handler only.

    Without a JSON ``Content-Type``: Werkzeug's own 415 page (Werkzeug builds
    it, so it is legacy's exact page), and the body is not read.
    Malformed JSON: raises ``MalformedJsonError``.
    """
    mimetype = request.headers.get("content-type", "").split(";")[0].strip().lower()
    is_json = mimetype == "application/json" or (
        mimetype.startswith("application/") and mimetype.endswith("+json")
    )
    if not is_json:
        raise _werkzeug_error(
            UnsupportedMediaType(
                "Did not attempt to load JSON data because the request Content-Type"
                " was not 'application/json'."
            )
        )
    try:
        return json.loads(get_data(request))
    except ValueError as error:
        raise MalformedJsonError(f"Failed to decode JSON object: {error}") from error


_FORM_MIMETYPES = ("application/x-www-form-urlencoded", "multipart/form-data")


def get_parameter(request: Request, name: str) -> str | None:
    """Port of legacy ``get_parameter``: a form field first, else the query string.

    Werkzeug parses both, so a name sent twice gives the first value, as in
    legacy (Starlette would give the last), and a too-large multipart form gets
    Werkzeug's 413 page. The body is only read for a form ``Content-Type``.
    Call it from a plain ``def`` handler only.
    """
    content_type = request.headers.get("content-type", "")
    body = b""
    if content_type.split(";")[0].strip().lower() in _FORM_MIMETYPES:
        body = get_data(request)
    werkzeug_request = WerkzeugRequest(
        {
            "REQUEST_METHOD": request.method,
            "QUERY_STRING": request.scope["query_string"].decode("latin-1"),
            "CONTENT_TYPE": content_type,
            "CONTENT_LENGTH": str(len(body)),
            "wsgi.input": BytesIO(body),
        }
    )
    try:
        form = werkzeug_request.form
    except HTTPException as error:
        raise _werkzeug_error(error) from error
    try:
        return form[name]
    except KeyError:
        return werkzeug_request.args.get(name)


def register_views_exception_handlers(app: FastAPI) -> None:
    """Register the handlers for ``ViewError`` and ``MalformedJsonError``."""

    @app.exception_handler(ViewError)
    async def _handle_view_error(request: Request, exc: ViewError):  # noqa: ARG001
        return exc.response

    @app.exception_handler(MalformedJsonError)
    def _handle_malformed_json(request: Request, exc: MalformedJsonError):
        _log.error("Received bad request: 400 Bad Request: %s", exc.description)
        return error_400(request, get_db(request), exc.description, 400)
