"""Admin routes (``/admin/*``) on the new FastAPI stack.

Ports of the legacy ``ui_admin_*`` and ``api_admin_*`` handlers: the same
checks in the same order, and the same answers. The checks that legacy does
first (method, Accept, privilege, and the UUID of /admin/impersonate/<id>)
are guards in each route's decorator, in legacy's order; the checks after
them stay in the handler. The guards are in ``djehuty.views.dependencies``,
apart from ``_valid_account_uuid`` below. What each route changes is listed in
docs/http-migration-admin-side-effects.md. These routes are kept out of the
OpenAPI schema.
"""

import csv
import json
import logging
import re
from collections.abc import Callable
from datetime import datetime, timedelta
from io import StringIO
from typing import Any, cast
from urllib.parse import quote

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import RedirectResponse
from fastapi.routing import APIRoute
from werkzeug.routing import Map, RequestRedirect
from werkzeug.sansio.utils import get_host

from djehuty.api.dependencies import get_db
from djehuty.services import datacite, quotas
from djehuty.utils.convenience import html_to_plaintext, value_or_none
from djehuty.utils.rdf import uuid_to_uri
from djehuty.views.dependencies import require_accepts, require_method, require_privilege
from djehuty.views.rendering import (
    MalformedJsonError,
    ViewError,
    audit,
    cookie_token,
    error_400,
    error_500,
    get_data,
    get_json,
    get_parameter,
    html_error,
    legacy_response,
    render_page,
    respond_204,
    set_cookie,
    werkzeug_response,
)
from djehuty.web import validator
from djehuty.web.config import config
from djehuty.web.database import SparqlInterface

_log = logging.getLogger(__name__)

router = APIRouter(tags=["Admin"], include_in_schema=False)

# Legacy routes have no method list, so a handler answers every method unless
# it checks the method itself. FastAPI needs a list: these are the standard
# methods (CONNECT and non-standard methods get a 405 here).
ANY_METHOD = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE"]


def _export_report_in_format(
    request: Request,
    db: SparqlInterface,
    report_name: str,
    report_data: list[Any],
    report_format: str,
) -> Response:
    """Port of legacy ``__export_report_in_format``."""
    if not report_data:
        return error_400(request, db, "Report data is empty", 400)

    if report_format == "csv":
        if isinstance(report_data, list) and isinstance(report_data[0], dict):
            # The rows can have different keys, so collect all of them.
            keys = set()
            for row in report_data:
                keys.update(row.keys())
            fieldnames = sorted(keys)
        else:
            return error_400(request, db, "Report data's format is unknown", 400)

        inmemory_file = StringIO()
        writer = csv.DictWriter(inmemory_file, fieldnames=fieldnames)
        writer.writeheader()
        for row in report_data:
            writer.writerow(row)

        report_name = f"{datetime.now().strftime('%Y%m%d%H%M%S')}-{report_name}"
        output = legacy_response(inmemory_file.getvalue(), media_type="text/csv")
        output.headers["Content-disposition"] = f"attachment; filename={report_name}.csv"
        return output

    if report_format == "json":
        return legacy_response(json.dumps(report_data))

    _log.error("Unknown report format '%s'.", report_format)
    return error_400(request, db, "Unknown report format.", 400)


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------


@router.api_route(
    "/admin/quota-requests",
    methods=ANY_METHOD,
    dependencies=[
        Depends(require_accepts("text/html")),
        Depends(require_privilege("may_review_quotas")),
    ],
)
def admin_quota_requests(request: Request, db: SparqlInterface = Depends(get_db)) -> Response:
    """Implements /admin/quota-requests."""
    quota_requests = db.quota_requests(status="unresolved")
    return render_page(request, db, "admin/quota_requests.html", quota_requests=quota_requests)


@router.api_route(
    "/admin/dashboard",
    methods=ANY_METHOD,
    dependencies=[
        Depends(require_accepts("text/html")),
        Depends(require_privilege("may_administer")),
    ],
)
def admin_dashboard(request: Request, db: SparqlInterface = Depends(get_db)) -> Response:
    """Implements /admin/dashboard."""
    missing_doi_items = db.missing_dois()
    return render_page(request, db, "admin/dashboard.html", missing_dois=len(missing_doi_items))


@router.api_route(
    "/admin/users",
    methods=ANY_METHOD,
    dependencies=[
        Depends(require_accepts("text/html")),
        Depends(require_privilege("may_administer")),
    ],
)
def admin_users(request: Request, db: SparqlInterface = Depends(get_db)) -> Response:
    """Implements /admin/users."""
    accounts = db.accounts()
    return render_page(request, db, "admin/users.html", accounts=accounts)


@router.api_route(
    "/admin/users/merge",
    methods=ANY_METHOD,
    dependencies=[
        Depends(require_accepts("text/html")),
        Depends(require_privilege("may_administer")),
    ],
)
def admin_users_merge(request: Request, db: SparqlInterface = Depends(get_db)) -> Response:
    """Implements /admin/users/merge."""
    return render_page(request, db, "admin/merge_accounts.html")


@router.api_route(
    "/admin/exploratory",
    methods=ANY_METHOD,
    dependencies=[
        Depends(require_accepts("text/html")),
        Depends(require_privilege("may_administer")),
    ],
)
def admin_exploratory(request: Request, db: SparqlInterface = Depends(get_db)) -> Response:
    """Implements /admin/exploratory."""
    return render_page(request, db, "admin/exploratory.html")


@router.api_route(
    "/admin/update-published-dataset",
    methods=ANY_METHOD,
    dependencies=[
        Depends(require_accepts("text/html")),
        Depends(require_privilege("may_administer")),
    ],
)
def admin_update_published_dataset(
    request: Request, db: SparqlInterface = Depends(get_db)
) -> Response:
    """Implements /admin/update-published-dataset."""
    return render_page(request, db, "admin/update_published_dataset/dashboard.html")


@router.api_route(
    "/admin/update-published-dataset/embargos",
    methods=ANY_METHOD,
    dependencies=[
        Depends(require_accepts("text/html")),
        Depends(require_privilege("may_administer")),
    ],
)
def admin_embargo(request: Request, db: SparqlInterface = Depends(get_db)) -> Response:
    """Implements /admin/update-published-dataset/embargos."""
    return render_page(request, db, "admin/update_published_dataset/embargos.html")


@router.api_route(
    "/admin/update-published-dataset/license",
    methods=ANY_METHOD,
    dependencies=[
        Depends(require_accepts("text/html")),
        Depends(require_privilege("may_administer")),
    ],
)
def admin_license(request: Request, db: SparqlInterface = Depends(get_db)) -> Response:
    """Implements /admin/update-published-dataset/license."""
    licenses = db.licenses()
    return render_page(
        request, db, "admin/update_published_dataset/license.html", licenses=licenses
    )


@router.api_route(
    "/admin/update-published-dataset/retract",
    methods=ANY_METHOD,
    dependencies=[
        Depends(require_accepts("text/html")),
        Depends(require_privilege("may_administer")),
    ],
)
def admin_retract(request: Request, db: SparqlInterface = Depends(get_db)) -> Response:
    """Implements /admin/update-published-dataset/retract."""
    return render_page(request, db, "admin/update_published_dataset/retract.html")


@router.api_route(
    "/admin/update-published-dataset/remove-files",
    methods=ANY_METHOD,
    dependencies=[
        Depends(require_accepts("text/html")),
        Depends(require_privilege("may_administer")),
    ],
)
def admin_remove_files(request: Request, db: SparqlInterface = Depends(get_db)) -> Response:
    """Implements /admin/update-published-dataset/remove-files."""
    return render_page(request, db, "admin/update_published_dataset/remove_files.html")


@router.api_route(
    "/admin/reports",
    methods=ANY_METHOD,
    dependencies=[
        Depends(require_accepts("text/html")),
        Depends(require_privilege("may_administer")),
    ],
)
def admin_reports(request: Request, db: SparqlInterface = Depends(get_db)) -> Response:
    """Implements /admin/reports."""
    return render_page(request, db, "admin/reports/dashboard.html")


@router.api_route(
    "/admin/reports/restricted_datasets",
    methods=ANY_METHOD,
    dependencies=[
        Depends(require_accepts("text/html")),
        Depends(require_privilege("may_administer")),
    ],
)
def admin_reports_restricted_datasets(
    request: Request, db: SparqlInterface = Depends(get_db)
) -> Response:
    """Implements /admin/reports/restricted_datasets."""
    restricted_datasets = db.datasets(
        is_restricted=True, limit=10000, is_latest=True, use_cache=False
    )

    export = get_parameter(request, "export")
    fileformat = get_parameter(request, "format")

    if export and fileformat:
        return _export_report_in_format(
            request, db, "restricted_datasets", restricted_datasets, fileformat
        )

    return render_page(
        request, db, "admin/reports/restricted_datasets.html", datasets=restricted_datasets
    )


@router.api_route(
    "/admin/reports/embargoed_datasets",
    methods=ANY_METHOD,
    dependencies=[
        Depends(require_accepts("text/html")),
        Depends(require_privilege("may_administer")),
    ],
)
def admin_reports_embargoed_datasets(
    request: Request, db: SparqlInterface = Depends(get_db)
) -> Response:
    """Implements /admin/reports/embargoed_datasets."""
    embargoed_datasets = db.datasets(
        is_embargoed=True, limit=10000, is_latest=True, use_cache=False
    )

    export = get_parameter(request, "export")
    fileformat = get_parameter(request, "format")

    if export and fileformat:
        return _export_report_in_format(
            request, db, "embargoed_datasets", embargoed_datasets, fileformat
        )

    return render_page(
        request, db, "admin/reports/embargoed_datasets.html", datasets=embargoed_datasets
    )


# ---------------------------------------------------------------------------
# Quota requests
# ---------------------------------------------------------------------------


def _process_quota_request(
    request: Request,
    db: SparqlInterface,
    quota_request_uuid: str,
    decide: Callable[[SparqlInterface, str], bool],
) -> Response:
    """Port of legacy ``__process_quota_request``.

    DECIDE is ``quotas.approve_quota_request`` or ``quotas.deny_quota_request``.
    Each route that calls this must have the guard
    ``require_privilege("may_review_quotas")``.
    """
    if not validator.is_valid_uuid(quota_request_uuid):
        return error_400(request, db, "Invalid quota request UUID.", "InvalidQuotaRequestUUIError")

    if decide(db, quota_request_uuid):
        return RedirectResponse("/admin/quota-requests", status_code=302)

    return error_500()


@router.api_route(
    "/admin/approve-quota-request/{quota_request_uuid}",
    methods=ANY_METHOD,
    dependencies=[Depends(require_privilege("may_review_quotas"))],
)
def admin_approve_quota_request(
    quota_request_uuid: str, request: Request, db: SparqlInterface = Depends(get_db)
) -> Response:
    """Implements /admin/approve-quota-request/<id>."""
    return _process_quota_request(request, db, quota_request_uuid, quotas.approve_quota_request)


@router.api_route(
    "/admin/deny-quota-request/{quota_request_uuid}",
    methods=ANY_METHOD,
    dependencies=[Depends(require_privilege("may_review_quotas"))],
)
def admin_deny_quota_request(
    quota_request_uuid: str, request: Request, db: SparqlInterface = Depends(get_db)
) -> Response:
    """Implements /admin/deny-quota-request/<id>."""
    return _process_quota_request(request, db, quota_request_uuid, quotas.deny_quota_request)


# ---------------------------------------------------------------------------
# Merging accounts
# ---------------------------------------------------------------------------


def _lookup_account_for_merge(
    db: SparqlInterface, email: object
) -> tuple[dict[str, Any] | None, str | None]:
    """Port of legacy ``__lookup_account_for_merge``.

    Returns (account, error_message). Exactly one of the two is None.
    """
    if not isinstance(email, str) or not email.strip():
        return None, "E-mail address is required."
    account = db.account_by_email(email.strip())
    if account is None:
        return None, f"No account found for '{email}'."
    return account, None


def _merge_summary(account: dict[str, Any]) -> dict[str, Any]:
    """The account fields the merge preview shows."""
    return {
        "uuid": account["uuid"],
        "email": account.get("email"),
        "first_name": account.get("first_name"),
        "last_name": account.get("last_name"),
    }


@router.api_route(
    "/admin/users/merge/preview",
    methods=ANY_METHOD,
    dependencies=[
        Depends(require_method("POST")),
        Depends(require_privilege("may_administer")),
    ],
)
def admin_users_merge_preview(request: Request, db: SparqlInterface = Depends(get_db)) -> Response:
    """Implements /admin/users/merge/preview."""
    try:
        parameters = get_json(request)
    except MalformedJsonError:
        return error_400(request, db, "Invalid JSON body.", 400)

    from_email = value_or_none(parameters, "from_email")
    to_email = value_or_none(parameters, "to_email")

    from_account, error = _lookup_account_for_merge(db, from_email)
    if from_account is None:
        return error_400(request, db, f"Source account: {error}", 400)

    to_account, error = _lookup_account_for_merge(db, to_email)
    if to_account is None:
        return error_400(request, db, f"Target account: {error}", 400)

    if from_account["uuid"] == to_account["uuid"]:
        return error_400(request, db, "Source and target accounts are the same.", 400)

    containers = db.containers_for_account_merge(from_account["uuid"])

    return legacy_response(
        json.dumps(
            {
                "from_account": _merge_summary(from_account),
                "to_account": _merge_summary(to_account),
                "containers": containers,
            }
        )
    )


@router.api_route(
    "/admin/users/merge/execute",
    methods=ANY_METHOD,
    dependencies=[
        Depends(require_method("POST")),
        Depends(require_privilege("may_administer")),
    ],
)
def admin_users_merge_execute(request: Request, db: SparqlInterface = Depends(get_db)) -> Response:
    """Implements /admin/users/merge/execute."""
    admin_account = db.account_by_session_token(cookie_token(request))
    admin_uuid = value_or_none(admin_account, "uuid")

    try:
        parameters = get_json(request)
    except MalformedJsonError:
        return error_400(request, db, "Invalid JSON body.", 400)

    from_uuid = value_or_none(parameters, "from_account_uuid")
    to_uuid = value_or_none(parameters, "to_account_uuid")

    if not validator.is_valid_uuid(from_uuid):
        return error_400(request, db, "Invalid source account UUID.", 400)
    if not validator.is_valid_uuid(to_uuid):
        return error_400(request, db, "Invalid target account UUID.", 400)
    if from_uuid == to_uuid:
        return error_400(request, db, "Source and target accounts are the same.", 400)

    from_account = db.account_by_uuid(from_uuid)
    to_account = db.account_by_uuid(to_uuid)
    if from_account is None:
        return error_400(request, db, "Source account does not exist.", 400)
    if to_account is None:
        return error_400(request, db, "Target account does not exist.", 400)

    containers = db.containers_for_account_merge(from_uuid)
    container_uuids = [value_or_none(container, "container_uuid") for container in containers]
    container_count = len(containers)
    if not db.merge_account_ownership(from_uuid, to_uuid):
        _log.error("Account merge from %s to %s failed.", from_uuid, to_uuid)
        return error_500("Failed to merge accounts.")

    _log.info(
        "Admin %s merged %s containers from account %s to account %s. Moved containers: %s.",
        admin_uuid,
        container_count,
        from_uuid,
        to_uuid,
        ", ".join(filter(None, container_uuids)) or "(none)",
    )
    db.cache.invalidate_all()

    return legacy_response(
        json.dumps(
            {
                "moved_containers": container_count,
                "from_account_uuid": from_uuid,
                "to_account_uuid": to_uuid,
            }
        )
    )


# ---------------------------------------------------------------------------
# Impersonation
# ---------------------------------------------------------------------------


def _valid_account_uuid(
    account_uuid: str, request: Request, db: SparqlInterface = Depends(get_db)
) -> None:
    """Guard: 404 for an ACCOUNT_UUID that is not a UUID.

    Legacy checks it between the Accept check and the privilege check, so
    it is a guard too.
    """
    if not validator.is_valid_uuid(account_uuid):
        raise ViewError(html_error(request, db, 404))


@router.api_route(
    "/admin/impersonate/{account_uuid}",
    methods=ANY_METHOD,
    dependencies=[
        Depends(require_accepts("text/html")),
        Depends(_valid_account_uuid),
        Depends(require_privilege("may_impersonate")),
    ],
)
def admin_impersonate(
    account_uuid: str, request: Request, db: SparqlInterface = Depends(get_db)
) -> Response:
    """Implements /admin/impersonate/<id>."""
    token = cast(str, cookie_token(request))
    response = RedirectResponse("/my/dashboard", status_code=302)
    # /logout uses these two cookies to switch back to the administrator's
    # own session and to send them back to /admin/users.
    set_cookie(response, "impersonator_djehuty_session", token)
    set_cookie(response, "redirect_to", "/admin/users")

    # A new session for the account to impersonate. For an account that does
    # not exist, new_token is None and set_cookie raises TypeError: a 500
    new_token, _, _ = db.insert_session(account_uuid, name="Impersonation", override_mfa=True)
    set_cookie(response, "djehuty_session", new_token)  # type: ignore[arg-type]
    return response


# ---------------------------------------------------------------------------
# SPARQL
# ---------------------------------------------------------------------------


@router.api_route(
    "/admin/sparql",
    methods=ANY_METHOD,
    dependencies=[Depends(require_privilege("may_query"))],
)
def admin_sparql(request: Request, db: SparqlInterface = Depends(get_db)) -> Response:
    """Implements /admin/sparql."""
    # No "accepts HTML" check, as in legacy.
    if request.method == "GET":
        return render_page(request, db, "admin/sparql.html")

    if request.method == "POST":
        query = get_data(request).decode("utf-8")
        output = db.run_query(query, cookie_token(request))
        return legacy_response(json.dumps(output, indent=True))

    return error_500()


# ---------------------------------------------------------------------------
# Maintenance buttons
# ---------------------------------------------------------------------------


@router.api_route(
    "/admin/maintenance/clear-cache",
    methods=ANY_METHOD,
    dependencies=[Depends(require_privilege("may_administer"))],
)
def admin_clear_cache(db: SparqlInterface = Depends(get_db)) -> Response:
    """Implements /admin/maintenance/clear-cache."""
    _log.info("Invalidating caches.")
    db.cache.invalidate_all()
    return respond_204()


@router.api_route(
    "/admin/maintenance/repair-doi-registrations",
    methods=ANY_METHOD,
    dependencies=[Depends(require_privilege("may_administer"))],
)
def admin_repair_doi_registrations(db: SparqlInterface = Depends(get_db)) -> Response:
    """Implements /admin/maintenance/repair-doi-registrations."""
    items = db.missing_dois()
    if not items:
        return respond_204()

    _log.info("Repairing %s missing DOI registrations.", len(items))
    error_count = 0
    for item in items:
        if not datacite.update_item_doi(
            db,
            item["container_uuid"],
            item_type=item["item_type"],
            version=item["version"],
            from_draft=False,
        ):
            error_count += 1
            _log.error("Registering DOI for publication of %s failed.", item["container_uuid"])
            continue

        # Legacy leaves out the container DOI here, so this DOI can differ
        # from the one just sent to DataCite. Kept as it is.
        doi = datacite.standard_doi(item["container_uuid"], version=item["version"])
        if not db.update_doi_after_publishing(item["uuid"], item["item_type"], doi):
            _log.error("Updating the DOI '%s' in the database failed for %s.", doi, item["uuid"])
        db.cache.invalidate_by_prefix(f"{item['item_type']}s_{item['uuid']}")

    if error_count > 0:
        return error_500()

    db.cache.invalidate_by_prefix("datasets")
    db.cache.invalidate_by_prefix("collections")
    return respond_204()


@router.api_route(
    "/admin/maintenance/remove-website-sessions",
    methods=ANY_METHOD,
    dependencies=[Depends(require_privilege("may_administer"))],
)
def admin_remove_website_sessions(db: SparqlInterface = Depends(get_db)) -> Response:
    """Implements /admin/maintenance/remove-website-sessions."""
    expiry_date = (datetime.now() - timedelta(days=2)).strftime("%Y-%m-%d")
    if not db.delete_sessions_older_than(expiry_date, "Website login"):
        return error_500("Failed to remove website login sessions.")

    _log.info("Removed website login sessions before %s.", expiry_date)
    return respond_204()


@router.api_route(
    "/admin/maintenance/recalculate-statistics",
    methods=ANY_METHOD,
    dependencies=[Depends(require_privilege("may_administer", "may_recalculate_statistics"))],
)
def admin_recalculate_statistics(db: SparqlInterface = Depends(get_db)) -> Response:
    """Implements /admin/maintenance/recalculate-statistics."""
    if not db.update_view_and_download_counts():
        return error_500("Failed to recalculate statistics.")

    _log.info("Recalculated statistics.")
    return respond_204()


@router.api_route(
    "/admin/maintenance/clear-sessions",
    methods=ANY_METHOD,
    dependencies=[Depends(require_privilege("may_administer"))],
)
def admin_clear_sessions(db: SparqlInterface = Depends(get_db)) -> Response:
    """Implements /admin/maintenance/clear-sessions."""
    # Logs everyone out, the administrator too.
    _log.info("Invalidating sessions.")
    db.delete_all_sessions()
    return RedirectResponse("/", status_code=302)


# ---------------------------------------------------------------------------
# Update published dataset: the search, embargos, licences, retracting and
# removing files
# ---------------------------------------------------------------------------


@router.api_route(
    "/admin/update-published-dataset/search",
    methods=ANY_METHOD,
    dependencies=[
        Depends(require_method("POST")),
        Depends(require_accepts("application/json")),
        Depends(require_privilege("may_administer")),
    ],
)
def admin_update_published_dataset_search(
    request: Request, db: SparqlInterface = Depends(get_db)
) -> Response:
    """Implements /admin/update-published-dataset/search.

    The search of the embargo, licence, retract and remove-files pages: the
    latest published version of each dataset whose title matches, at most 50.
    """
    try:
        parameters = get_json(request)
        search_for = validator.string_value(
            parameters, "search_for", maximum_length=1024, strip_html=False
        )
    except validator.ValidationError as error:
        return error_400(request, db, error.message, error.code)

    search_query = None
    if search_for is not None:
        # Split on spaces, but keep a "quoted phrase" together, without the
        # quotes. Brackets do not group words: the first part of the pattern
        # already takes the "(", so the last part never matches, as in legacy.
        search_terms = re.findall(r'[^" ]+|"[^"]+"|\([^)]+\)', search_for)
        search_query = {
            "operator": "AND",
            "search_for": [term.strip('"') for term in search_terms],
            "scope": ["title"],
        }
    records = db.datasets(
        search_for=search_query,
        search_for_raw=html_to_plaintext(search_for) if search_for else None,
        is_latest=True,
        is_published=True,
        limit=50,
    )
    output = []
    for dataset in records:
        container_uuid = dataset.get("container_uuid")
        version_count = None
        if container_uuid is not None:
            versions = db.dataset_versions(container_uri=uuid_to_uri(container_uuid, "container"))
            version_count = len(versions) if versions is not None else None
        output.append(
            {
                "uuid": dataset.get("uuid"),
                "container_uuid": container_uuid,
                "account_uuid": dataset.get("account_uuid"),
                "title": dataset.get("title"),
                "doi": dataset.get("doi"),
                "version": dataset.get("version"),
                "published_date": dataset.get("published_date"),
                "version_count": version_count,
                "is_embargoed": dataset.get("is_embargoed"),
                "embargo_until_date": dataset.get("embargo_until_date"),
                "embargo_type": dataset.get("embargo_type"),
                "embargo_title": dataset.get("embargo_title"),
                "embargo_reason": dataset.get("embargo_reason"),
                "license_url": dataset.get("license_url"),
                "license_name": dataset.get("license_name"),
            }
        )
    return legacy_response(json.dumps(output))


@router.api_route(
    "/admin/update-published-dataset/embargos/update",
    methods=ANY_METHOD,
    dependencies=[
        Depends(require_privilege("may_administer")),
        Depends(require_method("PUT")),
        Depends(require_accepts("application/json")),
    ],
)
def admin_embargo_update(request: Request, db: SparqlInterface = Depends(get_db)) -> Response:
    """Implements /admin/update-published-dataset/embargos/update."""
    try:
        parameters = get_json(request)
        dataset_uuid = validator.string_value(parameters, "dataset_uuid", maximum_length=36)
        embargo_until_date = validator.string_value(
            parameters, "embargo_until_date", maximum_length=10
        )
    except validator.ValidationError as error:
        return error_400(request, db, error.message, error.code)

    if dataset_uuid is None or embargo_until_date is None:
        return error_400(
            request, db, "Missing dataset_uuid or embargo_until_date.", "MissingRequiredField"
        )
    if not validator.is_valid_uuid(dataset_uuid):
        return error_400(request, db, "Invalid dataset_uuid.", "InvalidUuid")

    # As in legacy, the dataset is not looked up and the result is not
    # checked: this answers 204 even when nothing was changed.
    db.admin_update_embargo(dataset_uuid, embargo_until_date)
    return respond_204()


_DoiTarget = tuple[int | None, str | None]


def _doi_target_name(target: _DoiTarget) -> str:
    """Port of legacy ``__doi_target_name``."""
    doi_version, doi_override = target
    return doi_override or f"version {doi_version}"


def _send_license_doi_records(
    db: SparqlInterface, container_uuid: str, version: int | None, container_doi: str | None
) -> tuple[list[_DoiTarget], _DoiTarget | None]:
    """Port of legacy ``__send_license_doi_records``.

    Both DOI records of a published dataset state its licence: the container
    DOI, if the dataset has one, and the version DOI. They are sent in that
    order. Each target is (version, DOI): the container DOI is sent with no
    version and its own DOI, the version DOI with its version and no DOI.
    The container DOI must be passed: the metadata of a published version
    names the version DOI, so without it the version DOI would be updated
    twice.

    Returns (sent, first_failed): the targets DataCite accepted, and the
    first one it refused, or None when it accepted all of them.
    """
    targets: list[_DoiTarget] = [(version, None)]
    if container_doi:
        targets.insert(0, (None, container_doi))

    sent: list[_DoiTarget] = []
    for target in targets:
        doi_version, doi_override = target
        if not datacite.update_item_doi(
            db,
            container_uuid,
            item_type="dataset",
            version=doi_version,
            from_draft=False,
            doi=doi_override,
        ):
            return sent, target
        sent.append(target)

    return sent, None


def _undo_license_change(
    db: SparqlInterface,
    container_uuid: str,
    dataset_uuid: str,
    previous_license_url: str | None,
    admin_account_uuid: str | None,
    owner_account_uuid: str | None,
    sent: list[_DoiTarget],
    first_failed: _DoiTarget,
) -> Response:
    """Port of legacy ``__undo_license_change``.

    Writes the previous licence back, then sends the records DataCite already
    accepted again, so they state the previous licence too. Returns the
    answer: 502 when the undo worked, 500 when it did not.
    """
    failed_name = _doi_target_name(first_failed)
    _log.error(
        "Updating DOI record %s failed; reverting the licence change for %s.",
        failed_name,
        dataset_uuid,
    )

    # previous_license_url is None for a dataset that had no licence: writing
    # None clears the new licence again.
    if not db.admin_update_license(
        container_uuid,
        dataset_uuid,
        previous_license_url,
        admin_account_uuid,
        owner_account_uuid=owner_account_uuid,
    ):
        return error_500(
            f"Reverting the licence for {dataset_uuid} ALSO failed; "
            "the licence and the DOI records are now out of step."
        )

    for target in sent:
        doi_version, doi_override = target
        if not datacite.update_item_doi(
            db,
            container_uuid,
            item_type="dataset",
            version=doi_version,
            from_draft=False,
            doi=doi_override,
        ):
            return error_500(
                f"The licence for {dataset_uuid} was reverted, but DOI record "
                f"{_doi_target_name(target)} still states the new "
                "licence; they are now out of step."
            )

    audit(
        f"Undid the licence change for {dataset_uuid} because DOI "
        f"record {failed_name} could not be updated.",
        _log,
    )
    body = {
        "message": (
            "The DOI record could not be updated, so nothing was changed. Please try again later."
        ),
        "code": "DoiUpdateFailed",
    }
    return legacy_response(json.dumps(body), status_code=502)


@router.api_route(
    "/admin/update-published-dataset/license/update",
    methods=ANY_METHOD,
    dependencies=[
        Depends(require_privilege("may_administer")),
        Depends(require_method("PUT")),
        Depends(require_accepts("application/json")),
    ],
)
def admin_license_update(request: Request, db: SparqlInterface = Depends(get_db)) -> Response:
    """Implements /admin/update-published-dataset/license/update."""
    try:
        parameters = get_json(request)
        container_uuid = validator.string_value(parameters, "container_uuid", maximum_length=36)
        dataset_uuid = validator.string_value(parameters, "dataset_uuid", maximum_length=36)
        new_license_url = validator.string_value(parameters, "new_license_url", maximum_length=1024)
        owner_account_uuid = validator.string_value(
            parameters, "owner_account_uuid", maximum_length=36, required=False
        )
    except validator.ValidationError as error:
        return error_400(request, db, error.message, error.code)

    if container_uuid is None or dataset_uuid is None or new_license_url is None:
        return error_400(
            request,
            db,
            "Missing container_uuid, dataset_uuid or new_license_url.",
            "MissingRequiredField",
        )
    if not validator.is_valid_uuid(container_uuid):
        return error_400(request, db, "Invalid container_uuid.", "InvalidUuid")
    if not validator.is_valid_uuid(dataset_uuid):
        return error_400(request, db, "Invalid dataset_uuid.", "InvalidUuid")
    if owner_account_uuid is not None and not validator.is_valid_uuid(owner_account_uuid):
        return error_400(request, db, "Invalid owner_account_uuid.", "InvalidUuid")

    allowed_urls = {row.get("url") for row in (db.licenses() or [])}
    if new_license_url not in allowed_urls:
        return error_400(
            request,
            db,
            "new_license_url is not in the configured license catalogue.",
            "UnknownLicense",
        )

    admin_account_uuid = value_or_none(db.account_by_session_token(cookie_token(request)), "uuid")

    # admin_update_license only changes the latest published version, so the
    # lookup asks for that version too.
    records = db.datasets(
        dataset_uuid=dataset_uuid,
        container_uuid=container_uuid,
        is_published=True,
        is_latest=True,
        use_cache=False,
        limit=1,
    )
    if not records:
        return html_error(request, db, 404)
    previous_license_url = value_or_none(records[0], "license_url")
    version = value_or_none(records[0], "version")
    container_doi = value_or_none(records[0], "container_doi")

    if not db.admin_update_license(
        container_uuid,
        dataset_uuid,
        new_license_url,
        admin_account_uuid,
        owner_account_uuid=owner_account_uuid,
    ):
        return error_500()

    # DataCite is only updated in production, as in legacy.
    if config.in_production and not config.in_preproduction:
        sent, first_failed = _send_license_doi_records(db, container_uuid, version, container_doi)
        if first_failed is not None:
            return _undo_license_change(
                db,
                container_uuid,
                dataset_uuid,
                previous_license_url,
                admin_account_uuid,
                owner_account_uuid,
                sent,
                first_failed,
            )

    return respond_204()


@router.api_route(
    "/admin/update-published-dataset/retract/execute",
    methods=ANY_METHOD,
    dependencies=[
        Depends(require_privilege("may_administer")),
        Depends(require_method("PUT")),
        Depends(require_accepts("application/json")),
    ],
)
def admin_retract_execute(request: Request, db: SparqlInterface = Depends(get_db)) -> Response:
    """Implements /admin/update-published-dataset/retract/execute."""
    try:
        parameters = get_json(request)
        container_uuid = validator.string_value(parameters, "container_uuid", maximum_length=36)
        dataset_uuid = validator.string_value(parameters, "dataset_uuid", maximum_length=36)
        confirm_doi = validator.string_value(parameters, "confirm_doi", maximum_length=255)
        expected_doi = validator.string_value(parameters, "expected_doi", maximum_length=255)
        owner_account_uuid = validator.string_value(
            parameters, "owner_account_uuid", maximum_length=36, required=False
        )
    except validator.ValidationError as error:
        return error_400(request, db, error.message, error.code)

    if (
        container_uuid is None
        or dataset_uuid is None
        or confirm_doi is None
        or expected_doi is None
    ):
        return error_400(
            request,
            db,
            "Missing container_uuid, dataset_uuid, confirm_doi or expected_doi.",
            "MissingRequiredField",
        )
    if not validator.is_valid_uuid(container_uuid):
        return error_400(request, db, "Invalid container_uuid.", "InvalidUuid")
    if not validator.is_valid_uuid(dataset_uuid):
        return error_400(request, db, "Invalid dataset_uuid.", "InvalidUuid")
    if owner_account_uuid is not None and not validator.is_valid_uuid(owner_account_uuid):
        return error_400(request, db, "Invalid owner_account_uuid.", "InvalidUuid")

    # The two DOIs are only compared with each other. Unlike the removal of
    # files, the dataset is not looked up.
    if confirm_doi.strip() != expected_doi.strip():
        return error_400(
            request, db, "Confirmation DOI does not match the dataset DOI.", "ConfirmationMismatch"
        )

    # Only a dataset with at most one published version can be retracted.
    versions = db.dataset_versions(container_uri=uuid_to_uri(container_uuid, "container"))
    if versions is not None and len(versions) > 1:
        return error_400(
            request,
            db,
            "This dataset has more than one published version and cannot be retracted "
            "via this tool.",
            "MultipleVersions",
        )

    admin_uuid = value_or_none(db.account_by_session_token(cookie_token(request)), "uuid")
    if not db.admin_retract_dataset(
        container_uuid, dataset_uuid, admin_uuid, owner_account_uuid=owner_account_uuid
    ):
        return error_500()
    return respond_204()


@router.api_route(
    "/admin/update-published-dataset/remove-files/versions",
    methods=ANY_METHOD,
    dependencies=[
        Depends(require_method("POST")),
        Depends(require_accepts("application/json")),
        Depends(require_privilege("may_administer")),
    ],
)
def admin_remove_files_versions(
    request: Request, db: SparqlInterface = Depends(get_db)
) -> Response:
    """Implements /admin/update-published-dataset/remove-files/versions.

    The published versions of a dataset, each with its DOI and number of
    files, so the administrator can pick the version to remove files from.
    """
    try:
        parameters = get_json(request)
        container_uuid = validator.string_value(parameters, "container_uuid", maximum_length=36)
    except validator.ValidationError as error:
        return error_400(request, db, error.message, error.code)

    if container_uuid is None:
        return error_400(request, db, "Missing container_uuid.", "MissingRequiredField")
    if not validator.is_valid_uuid(container_uuid):
        return error_400(request, db, "Invalid container_uuid.", "InvalidUuid")

    versions = db.dataset_versions(container_uri=uuid_to_uri(container_uuid, "container")) or []
    version_numbers = [v.get("version") for v in versions if v.get("version") is not None]
    latest_version = max(version_numbers, default=None)

    output = []
    for version in versions:
        dataset_uuid = version.get("uuid")
        records = db.datasets(
            dataset_uuid=dataset_uuid, is_published=True, use_cache=False, limit=1
        )
        record = records[0] if records else {}
        files = db.dataset_files(
            dataset_uri=uuid_to_uri(dataset_uuid, "dataset"), private_view=True, limit=None
        )
        output.append(
            {
                "dataset_uuid": dataset_uuid,
                "version": version.get("version"),
                "posted_date": version.get("posted_date"),
                "doi": record.get("doi"),
                "title": record.get("title"),
                "account_uuid": record.get("account_uuid"),
                "file_count": len(files) if files is not None else 0,
                "is_latest": version.get("version") == latest_version,
            }
        )
    return legacy_response(json.dumps(output))


@router.api_route(
    "/admin/update-published-dataset/remove-files/files",
    methods=ANY_METHOD,
    dependencies=[
        Depends(require_method("POST")),
        Depends(require_accepts("application/json")),
        Depends(require_privilege("may_administer")),
    ],
)
def admin_remove_files_files(request: Request, db: SparqlInterface = Depends(get_db)) -> Response:
    """Implements /admin/update-published-dataset/remove-files/files.

    The files of one published version. For each file, also_in_versions
    lists the other versions that have the same file: removing it here leaves
    it there.
    """
    try:
        parameters = get_json(request)
        container_uuid = validator.string_value(parameters, "container_uuid", maximum_length=36)
        dataset_uuid = validator.string_value(parameters, "dataset_uuid", maximum_length=36)
    except validator.ValidationError as error:
        return error_400(request, db, error.message, error.code)

    if container_uuid is None or dataset_uuid is None:
        return error_400(
            request, db, "Missing container_uuid or dataset_uuid.", "MissingRequiredField"
        )
    if not validator.is_valid_uuid(container_uuid):
        return error_400(request, db, "Invalid container_uuid.", "InvalidUuid")
    if not validator.is_valid_uuid(dataset_uuid):
        return error_400(request, db, "Invalid dataset_uuid.", "InvalidUuid")

    versions = db.dataset_versions(container_uri=uuid_to_uri(container_uuid, "container"))

    # The files of the chosen version, and for every file the other versions it is in.
    target_files = []
    shared: dict[str, list[int]] = {}
    for version in versions or []:
        version_dataset_uuid = version.get("uuid")
        files = db.dataset_files(
            dataset_uri=uuid_to_uri(version_dataset_uuid, "dataset"), private_view=True, limit=None
        )
        for file in files or []:
            if version_dataset_uuid == dataset_uuid:
                target_files.append(file)
            else:
                shared.setdefault(file.get("uuid"), []).append(version.get("version"))

    output = [
        {
            "uuid": file.get("uuid"),
            "name": file.get("name"),
            "size": file.get("size"),
            "is_link_only": file.get("is_link_only"),
            "computed_md5": file.get("computed_md5"),
            "also_in_versions": sorted(shared.get(file.get("uuid"), [])),
        }
        for file in target_files
    ]
    return legacy_response(json.dumps(output))


@router.api_route(
    "/admin/update-published-dataset/remove-files/execute",
    methods=ANY_METHOD,
    dependencies=[
        Depends(require_privilege("may_administer")),
        Depends(require_method("PUT")),
        Depends(require_accepts("application/json")),
    ],
)
def admin_remove_files_execute(request: Request, db: SparqlInterface = Depends(get_db)) -> Response:
    """Implements /admin/update-published-dataset/remove-files/execute."""
    try:
        parameters = get_json(request)
        container_uuid = validator.string_value(parameters, "container_uuid", maximum_length=36)
        dataset_uuid = validator.string_value(parameters, "dataset_uuid", maximum_length=36)
        confirm_doi = validator.string_value(parameters, "confirm_doi", maximum_length=255)
        expected_doi = validator.string_value(parameters, "expected_doi", maximum_length=255)
        owner_account_uuid = validator.string_value(
            parameters, "owner_account_uuid", maximum_length=36, required=False
        )
        file_uuids = validator.array_value(parameters, "file_uuids", required=True)
    except validator.ValidationError as error:
        return error_400(request, db, error.message, error.code)

    if (
        container_uuid is None
        or dataset_uuid is None
        or confirm_doi is None
        or expected_doi is None
    ):
        return error_400(
            request,
            db,
            "Missing container_uuid, dataset_uuid, confirm_doi or expected_doi.",
            "MissingRequiredField",
        )
    if not validator.is_valid_uuid(container_uuid):
        return error_400(request, db, "Invalid container_uuid.", "InvalidUuid")
    if not validator.is_valid_uuid(dataset_uuid):
        return error_400(request, db, "Invalid dataset_uuid.", "InvalidUuid")
    if owner_account_uuid is not None and not validator.is_valid_uuid(owner_account_uuid):
        return error_400(request, db, "Invalid owner_account_uuid.", "InvalidUuid")
    if not file_uuids:
        return error_400(request, db, "No files selected.", "MissingRequiredField")
    for file_uuid in file_uuids:
        if not validator.is_valid_uuid(file_uuid):
            return error_400(request, db, "Invalid file uuid in selection.", "InvalidUuid")

    if confirm_doi.strip() != expected_doi.strip():
        return error_400(
            request, db, "Confirmation DOI does not match the dataset DOI.", "ConfirmationMismatch"
        )

    # The version must be a published version of this container, and its DOI
    # must still be the one the administrator confirmed.
    records = db.datasets(
        dataset_uuid=dataset_uuid,
        container_uuid=container_uuid,
        is_published=True,
        use_cache=False,
        limit=1,
    )
    if not records:
        return html_error(request, db, 404)
    if value_or_none(records[0], "doi") != expected_doi.strip():
        return error_400(
            request,
            db,
            "The dataset DOI has changed; reload and try again.",
            "ConfirmationMismatch",
        )

    # Only files of this version can be removed.
    version_files = db.dataset_files(
        dataset_uri=uuid_to_uri(dataset_uuid, "dataset"), private_view=True, limit=None
    )
    known_uuids = {file.get("uuid") for file in version_files or []}
    if any(file_uuid not in known_uuids for file_uuid in file_uuids):
        return error_400(
            request,
            db,
            "One or more selected files are not part of this version.",
            "UnknownFile",
        )

    admin_uuid = value_or_none(db.account_by_session_token(cookie_token(request)), "uuid")
    removed, failed_file_uuid = db.admin_remove_files_from_version(
        container_uuid,
        dataset_uuid,
        file_uuids,
        admin_uuid,
        owner_account_uuid=owner_account_uuid,
    )
    if failed_file_uuid is not None:
        # The files before the failed one are removed; the failed one and the
        # rest are not. Name the failed file, or give its UUID.
        failed_name = failed_file_uuid
        for file in version_files or []:
            if file.get("uuid") == failed_file_uuid:
                failed_name = file.get("name") or failed_file_uuid
                break
        message = (
            f"Removed {removed} of {len(file_uuids)} file(s), then failed on {failed_name}. "
            "The removed files are detached; the rest were left in place."
        )
        audit(message, _log)
        return legacy_response(
            json.dumps({"message": message, "code": "PartialRemoval"}), status_code=500
        )

    return respond_204()


# ---------------------------------------------------------------------------
# Unknown paths
# ---------------------------------------------------------------------------


def _merged_slashes_url(request: Request, path: str) -> str | None:
    """Port of ``merge_slashes`` in legacy's Werkzeug URL map.

    For a PATH with doubled slashes, such as /admin//dashboard, Werkzeug merges
    the slashes. When the merged path has a route, it redirects there: this
    returns that URL, which Werkzeug builds from the Host header, as in legacy.
    Otherwise it returns None.
    """
    merged = re.sub("/{2,}", "/", path)
    if merged == path or not any(
        route.path_regex.match(merged)
        for route in router.routes
        if isinstance(route, APIRoute) and route.endpoint is not admin_unknown_path
    ):
        return None
    scheme = request.scope["scheme"]
    host = get_host(scheme, request.headers.get("host"), request.scope.get("server"))
    adapter = Map().bind(host, request.scope.get("root_path", ""), url_scheme=scheme)
    # The path quoted as in MapAdapter.match, the query string decoded as
    # Werkzeug decodes QUERY_STRING.
    return adapter.make_redirect_url(
        quote(merged, safe="!$&'()*+,/:;=@"),
        request.scope["query_string"].decode("utf-8", "replace"),
    )


# Keep this route last: it matches every path under /admin/, so the routes
# above it must be tried first.
@router.api_route("/admin/{path:path}", methods=ANY_METHOD)
def admin_unknown_path(
    request: Request, path: str, db: SparqlInterface = Depends(get_db)
) -> Response:
    """Port of legacy's answer for a path under /admin/ that no route has.

    A path with doubled slashes that has a route once they are merged is
    redirected there (308), with Werkzeug's own page. Every other path gets
    legacy's 404, also a known path with a trailing slash, such as
    /admin/dashboard/. Without this route, the new stack would answer with the
    API's JSON 404, and would redirect a trailing slash to the path without it.
    """
    url = _merged_slashes_url(request, f"/admin/{path}")
    if url is not None:
        return werkzeug_response(RequestRedirect(url))
    return html_error(request, db, 404)
