"""Unit tests for djehuty.services.reports."""

import json
import logging
import re
from collections.abc import Sequence
from typing import Any

import pytest

from djehuty.services import reports
from djehuty.services.reports import ExportedReport, ReportRefusedError

# Rows with different keys, as the CSV export collects all of them.
ROWS: list[dict[str, Any]] = [
    {"title": "First, with a comma", "container_uuid": "c1"},
    {"container_uuid": "c2", "embargo_type": "restricted"},
]


def test_a_csv_export_is_a_download() -> None:
    """The columns are every key of every row, sorted; a missing value is
    empty. The file name starts with the time."""
    report = reports.export_report("restricted_datasets", ROWS, "csv")
    assert (report.content, report.media_type) == (
        'container_uuid,embargo_type,title\r\nc1,,"First, with a comma"\r\nc2,restricted,\r\n',
        "text/csv",
    )
    assert report.file_name is not None
    assert re.fullmatch(r"\d{14}-restricted_datasets\.csv", report.file_name)


def test_a_json_export_is_the_rows() -> None:
    assert reports.export_report("restricted_datasets", ROWS, "json") == ExportedReport(
        json.dumps(ROWS), "application/json"
    )


@pytest.mark.parametrize("report_format", ["csv", "json", "xml"])
def test_no_rows_is_refused_first(caplog: pytest.LogCaptureFixture, report_format: str) -> None:
    """Whatever the format; an unknown one is then not logged."""
    with caplog.at_level(logging.INFO, logger=reports.__name__):
        with pytest.raises(ReportRefusedError) as refusal:
            reports.export_report("embargoed_datasets", [], report_format)
    assert str(refusal.value) == "Report data is empty"
    assert caplog.record_tuples == []


@pytest.mark.parametrize(
    "rows",
    [["not a record"], tuple(ROWS)],
    ids=["no-records", "not-a-list"],
)
def test_a_csv_export_needs_a_list_of_records(rows: Sequence[Any]) -> None:
    """As in legacy, also a tuple of records is refused."""
    with pytest.raises(ReportRefusedError) as refusal:
        reports.export_report("restricted_datasets", rows, "csv")
    assert str(refusal.value) == "Report data's format is unknown"


def test_a_json_export_takes_other_rows() -> None:
    assert reports.export_report("x", ["not a record"], "json").content == '["not a record"]'


def test_an_unknown_format_is_refused_and_logged(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger=reports.__name__):
        with pytest.raises(ReportRefusedError) as refusal:
            reports.export_report("restricted_datasets", ROWS, "xml")
    assert str(refusal.value) == "Unknown report format."
    assert caplog.record_tuples == [
        (reports.__name__, logging.ERROR, "Unknown report format 'xml'.")
    ]
