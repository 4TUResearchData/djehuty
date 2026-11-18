"""Admin routes (``/admin/*``) on the new FastAPI stack.

Ports of the legacy ``ui_admin_*`` and ``api_admin_*`` handlers: the same
checks in the same order, and the same answers. What each route changes is
listed in docs/http-migration-admin-side-effects.md. These routes are kept
out of the OpenAPI schema.
"""

import csv
import json
import logging
from datetime import datetime
from io import StringIO

from fastapi import APIRouter, Depends, Request, Response

from djehuty.api.dependencies import get_db
from djehuty.views.rendering import (
    accepts_html,
    cookie_token,
    error_400,
    error_406,
    get_parameter,
    html_error,
    legacy_response,
    render_page,
)

_log = logging.getLogger(__name__)

router = APIRouter(tags=["Admin"])

# Legacy routes have no method list, so a handler answers every method unless
# it checks the method itself. FastAPI needs a list: these are the standard
# methods (CONNECT and non-standard methods get a 405 here).
ANY_METHOD = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE"]


def _export_report_in_format(
    request: Request, db, report_name: str, report_data: list, report_format: str
) -> Response:
    """Port of legacy ``__export_report_in_format``."""
    if not report_data:
        return error_400(request, db, "Report data is empty", 400)

    if report_format == "csv":
        if isinstance(report_data, list) and isinstance(report_data[0], dict):
            # The rows can have different keys, so collect all of them.
            fieldnames = set()
            for row in report_data:
                fieldnames.update(row.keys())
            fieldnames = sorted(fieldnames)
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


@router.api_route("/admin/quota-requests", methods=ANY_METHOD, include_in_schema=False)
def admin_quota_requests(request: Request, db=Depends(get_db)):
    """Implements /admin/quota-requests."""
    if not accepts_html(request):
        return error_406("text/html")

    token = cookie_token(request)
    if not db.may_review_quotas(token):
        return html_error(request, db, 403)

    quota_requests = db.quota_requests(status="unresolved")
    return render_page(request, db, "admin/quota_requests.html", quota_requests=quota_requests)


@router.api_route("/admin/dashboard", methods=ANY_METHOD, include_in_schema=False)
def admin_dashboard(request: Request, db=Depends(get_db)):
    """Implements /admin/dashboard."""
    if not accepts_html(request):
        return error_406("text/html")

    token = cookie_token(request)
    if not db.may_administer(token):
        return html_error(request, db, 403)

    missing_doi_items = db.missing_dois()
    return render_page(request, db, "admin/dashboard.html", missing_dois=len(missing_doi_items))


@router.api_route("/admin/users", methods=ANY_METHOD, include_in_schema=False)
def admin_users(request: Request, db=Depends(get_db)):
    """Implements /admin/users."""
    if not accepts_html(request):
        return error_406("text/html")

    token = cookie_token(request)
    if not db.may_administer(token):
        return html_error(request, db, 403)

    accounts = db.accounts()
    return render_page(request, db, "admin/users.html", accounts=accounts)


@router.api_route("/admin/users/merge", methods=ANY_METHOD, include_in_schema=False)
def admin_users_merge(request: Request, db=Depends(get_db)):
    """Implements /admin/users/merge."""
    if not accepts_html(request):
        return error_406("text/html")

    token = cookie_token(request)
    if not db.may_administer(token):
        return html_error(request, db, 403)

    return render_page(request, db, "admin/merge_accounts.html")


@router.api_route("/admin/exploratory", methods=ANY_METHOD, include_in_schema=False)
def admin_exploratory(request: Request, db=Depends(get_db)):
    """Implements /admin/exploratory."""
    if not accepts_html(request):
        return error_406("text/html")

    token = cookie_token(request)
    if not db.may_administer(token):
        return html_error(request, db, 403)

    return render_page(request, db, "admin/exploratory.html")


@router.api_route("/admin/update-published-dataset", methods=ANY_METHOD, include_in_schema=False)
def admin_update_published_dataset(request: Request, db=Depends(get_db)):
    """Implements /admin/update-published-dataset."""
    if not accepts_html(request):
        return error_406("text/html")

    token = cookie_token(request)
    if not db.may_administer(token):
        return html_error(request, db, 403)

    return render_page(request, db, "admin/update_published_dataset/dashboard.html")


@router.api_route(
    "/admin/update-published-dataset/embargos", methods=ANY_METHOD, include_in_schema=False
)
def admin_embargo(request: Request, db=Depends(get_db)):
    """Implements /admin/update-published-dataset/embargos."""
    if not accepts_html(request):
        return error_406("text/html")

    token = cookie_token(request)
    if not db.may_administer(token):
        return html_error(request, db, 403)

    return render_page(request, db, "admin/update_published_dataset/embargos.html")


@router.api_route(
    "/admin/update-published-dataset/license", methods=ANY_METHOD, include_in_schema=False
)
def admin_license(request: Request, db=Depends(get_db)):
    """Implements /admin/update-published-dataset/license."""
    if not accepts_html(request):
        return error_406("text/html")

    token = cookie_token(request)
    if not db.may_administer(token):
        return html_error(request, db, 403)

    licenses = db.licenses()
    return render_page(
        request, db, "admin/update_published_dataset/license.html", licenses=licenses
    )


@router.api_route(
    "/admin/update-published-dataset/retract", methods=ANY_METHOD, include_in_schema=False
)
def admin_retract(request: Request, db=Depends(get_db)):
    """Implements /admin/update-published-dataset/retract."""
    if not accepts_html(request):
        return error_406("text/html")

    token = cookie_token(request)
    if not db.may_administer(token):
        return html_error(request, db, 403)

    return render_page(request, db, "admin/update_published_dataset/retract.html")


@router.api_route(
    "/admin/update-published-dataset/remove-files", methods=ANY_METHOD, include_in_schema=False
)
def admin_remove_files(request: Request, db=Depends(get_db)):
    """Implements /admin/update-published-dataset/remove-files."""
    if not accepts_html(request):
        return error_406("text/html")

    token = cookie_token(request)
    if not db.may_administer(token):
        return html_error(request, db, 403)

    return render_page(request, db, "admin/update_published_dataset/remove_files.html")


@router.api_route("/admin/reports", methods=ANY_METHOD, include_in_schema=False)
def admin_reports(request: Request, db=Depends(get_db)):
    """Implements /admin/reports."""
    if not accepts_html(request):
        return error_406("text/html")

    token = cookie_token(request)
    if not db.may_administer(token):
        return html_error(request, db, 403)

    return render_page(request, db, "admin/reports/dashboard.html")


@router.api_route("/admin/reports/restricted_datasets", methods=ANY_METHOD, include_in_schema=False)
def admin_reports_restricted_datasets(request: Request, db=Depends(get_db)):
    """Implements /admin/reports/restricted_datasets."""
    if not accepts_html(request):
        return error_406("text/html")

    token = cookie_token(request)
    if not db.may_administer(token):
        return html_error(request, db, 403)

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


@router.api_route("/admin/reports/embargoed_datasets", methods=ANY_METHOD, include_in_schema=False)
def admin_reports_embargoed_datasets(request: Request, db=Depends(get_db)):
    """Implements /admin/reports/embargoed_datasets."""
    if not accepts_html(request):
        return error_406("text/html")

    token = cookie_token(request)
    if not db.may_administer(token):
        return html_error(request, db, 403)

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
