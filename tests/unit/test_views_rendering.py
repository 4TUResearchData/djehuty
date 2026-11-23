"""Tests for djehuty.views.rendering that only use the new stack.

Keep this file when legacy is removed.
"""

import pytest
from fastapi import Response

from djehuty.views.rendering import set_cookie
from djehuty.web.config import config


@pytest.mark.parametrize(
    "in_production, expected",
    [
        (False, "redirect_to=/admin/users; Path=/"),
        (True, "redirect_to=/admin/users; Secure; Path=/"),
    ],
)
def test_set_cookie(monkeypatch, in_production, expected):
    """No quotes and no SameSite; Secure only in production."""
    monkeypatch.setattr(config, "in_production", in_production)
    response = Response()
    set_cookie(response, "redirect_to", "/admin/users")
    assert response.headers.getlist("set-cookie") == [expected]


def test_set_cookie_adds_a_header_per_cookie(monkeypatch):
    monkeypatch.setattr(config, "in_production", False)
    response = Response()
    set_cookie(response, "first", "1")
    set_cookie(response, "second", "2")
    assert response.headers.getlist("set-cookie") == ["first=1; Path=/", "second=2; Path=/"]


def test_set_cookie_refuses_none(monkeypatch):
    """/admin/impersonate relies on this to answer 500 without cookies."""
    monkeypatch.setattr(config, "in_production", False)
    with pytest.raises(TypeError):
        set_cookie(Response(), "djehuty_session", None)
