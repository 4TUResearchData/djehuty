"""Exporting the admin reports, ported from legacy wsgi.py.

The caller fetches the rows of the report. It turns ``ReportRefusedError``
into a 400.
"""

import csv
import json
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from io import StringIO
from typing import Any

_log = logging.getLogger(__name__)


class ReportRefusedError(ValueError):
    """Raised when the report cannot be exported. The message says why."""


@dataclass(frozen=True)
class ExportedReport:
    """The text of an exported report, its media type and, for a download, its file name."""

    content: str
    media_type: str
    file_name: str | None = None


def export_report(report_name: str, rows: Sequence[Any], report_format: str) -> ExportedReport:
    """Port of legacy ``__export_report_in_format``: ROWS as CSV or as JSON.

    A CSV export is a download, named after the time and REPORT_NAME. Raises
    ReportRefusedError when there are no rows, when the rows of a CSV export
    are not records, or for another format; that last one is also logged.
    """
    if not rows:
        raise ReportRefusedError("Report data is empty")

    if report_format == "csv":
        if not (isinstance(rows, list) and isinstance(rows[0], dict)):
            raise ReportRefusedError("Report data's format is unknown")
        # The rows can have different keys, so collect all of them.
        keys: set[str] = set()
        for row in rows:
            keys.update(row.keys())
        text = StringIO()
        writer = csv.DictWriter(text, fieldnames=sorted(keys))
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
        file_name = f"{datetime.now().strftime('%Y%m%d%H%M%S')}-{report_name}.csv"
        return ExportedReport(text.getvalue(), "text/csv", file_name)

    if report_format == "json":
        return ExportedReport(json.dumps(rows), "application/json")

    _log.error("Unknown report format '%s'.", report_format)
    raise ReportRefusedError("Unknown report format.")
