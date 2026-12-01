"""Unit tests for validator.required_with."""

import pytest

from djehuty.web import validator

TITLE = "resource_title"
DOI = "resource_doi"


@pytest.mark.parametrize(
    "record",
    [
        {TITLE: "A paper", DOI: "10.1234/abc"},
        {TITLE: "A paper", DOI: None},
        {TITLE: "A paper", DOI: ""},
        {TITLE: "A paper"},
        {TITLE: None, DOI: None},
        {TITLE: "", DOI: ""},
        {},
    ],
)
def test_doi_with_title_or_no_doi_is_accepted(record):
    errors = []
    assert validator.required_with(record, DOI, TITLE, errors) is True
    assert errors == []


@pytest.mark.parametrize(
    "record",
    [
        {TITLE: None, DOI: "10.1234/abc"},
        {TITLE: "", DOI: "10.1234/abc"},
        {DOI: "10.1234/abc"},
    ],
)
def test_doi_without_title_reports_the_title(record):
    errors = []
    assert validator.required_with(record, DOI, TITLE, errors) is False
    assert [e["field_name"] for e in errors] == [TITLE]


def test_without_an_error_list_it_raises():
    with pytest.raises(validator.MissingRequiredFieldError):
        validator.required_with({DOI: "10.1234/abc"}, DOI, TITLE)
