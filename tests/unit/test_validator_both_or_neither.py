"""Unit tests for validator.both_or_neither."""

import pytest

from djehuty.web import validator

TITLE = "resource_title"
DOI = "resource_doi"


@pytest.mark.parametrize(
    "record",
    [
        {TITLE: "A paper", DOI: "10.1234/abc"},
        {TITLE: None, DOI: None},
        {TITLE: "", DOI: ""},
        {},
    ],
)
def test_both_or_neither_is_accepted(record):
    errors = []
    assert validator.both_or_neither(record, TITLE, DOI, errors) is True
    assert errors == []


@pytest.mark.parametrize(
    ("record", "missing"),
    [
        ({TITLE: None, DOI: "10.1234/abc"}, TITLE),
        ({TITLE: "A paper", DOI: ""}, DOI),
        ({TITLE: "A paper"}, DOI),
    ],
)
def test_only_one_reports_the_empty_field(record, missing):
    errors = []
    assert validator.both_or_neither(record, TITLE, DOI, errors) is False
    assert [e["field_name"] for e in errors] == [missing]


def test_without_an_error_list_it_raises():
    with pytest.raises(validator.MissingRequiredFieldError):
        validator.both_or_neither({DOI: "10.1234/abc"}, TITLE, DOI)
