"""
Unit tests for mcp_server/main.py's pure helpers - no server process needed.
Covers the exact ".." path-traversal case found during manual testing, and
the rule that a missing X-API-Key header over HTTP must never fall back to
the server's own MCP_API_KEY environment variable (that variable is for
stdio only).
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mcp_server.main import _format_result, _resolve_key, build_url  # noqa: E402

ARTICLE_URL = "http://127.0.0.1:8000/api/v1/articles/{id}"
SEARCH_URL = "http://127.0.0.1:8000/api/v1/articles/search"


def _fake_ctx(request=None):
    return SimpleNamespace(request_context=SimpleNamespace(request=request))


# --- build_url: normal substitution ---------------------------------------


def test_build_url_substitutes_path_placeholder():
    assert build_url(ARTICLE_URL, {"id": "art-001"}) == "http://127.0.0.1:8000/api/v1/articles/art-001"


def test_build_url_appends_query_string_for_non_placeholder_params():
    url = build_url(SEARCH_URL, {"q": "bike lanes"})
    assert url == "http://127.0.0.1:8000/api/v1/articles/search?q=bike+lanes"


def test_build_url_omits_none_query_params():
    assert build_url(SEARCH_URL, {"q": None}) == SEARCH_URL


def test_build_url_raises_on_missing_required_path_param():
    with pytest.raises(ValueError):
        build_url(ARTICLE_URL, {})


# --- build_url: the exact attack found during manual testing ---------------


def test_build_url_rejects_dotdot_path_traversal():
    """The original bug: quote(value, safe="") does not encode "." or "..",
    so a naive implementation let ".." reach /api/v1/ instead of the
    article route. This must now be rejected before the URL is built."""
    with pytest.raises(ValueError):
        build_url(ARTICLE_URL, {"id": ".."})


@pytest.mark.parametrize("bad_value", ["", ".", "..", "../etc/passwd", "a/b", "a\\b", "/etc/passwd"])
def test_build_url_rejects_unsafe_path_values(bad_value):
    with pytest.raises(ValueError):
        build_url(ARTICLE_URL, {"id": bad_value})


def test_build_url_accepts_normal_looking_ids():
    for ok_value in ["art-001", "ABC123", "a.b", "art_030"]:
        assert build_url(ARTICLE_URL, {"id": ok_value}).endswith(ok_value)


# --- _format_result: never crashes on list/dict/error shapes --------------


def test_format_result_dict_with_content_field():
    assert _format_result({"content": "hello"}) == "hello"


def test_format_result_dict_without_content_field():
    result = _format_result({"a": 1, "b": "two"})
    assert "a: 1" in result
    assert "b: two" in result


def test_format_result_list_of_dicts():
    result = _format_result([{"id": "x"}, {"id": "y"}])
    assert "id: x" in result
    assert "id: y" in result


def test_format_result_empty_list():
    assert _format_result([]) == "No results."


def test_format_result_never_raises_on_unexpected_shape():
    assert _format_result(None) == "None"
    assert _format_result(42) == "42"
    assert _format_result("already text") == "already text"


# --- _resolve_key: header vs env var, never cross the streams -------------


def test_resolve_key_reads_header_over_http():
    ctx = _fake_ctx(request=SimpleNamespace(headers={"x-api-key": "the-http-key"}))
    assert _resolve_key(ctx) == "the-http-key"


def test_resolve_key_missing_header_over_http_never_falls_back_to_env_var(monkeypatch):
    monkeypatch.setenv("MCP_API_KEY", "stdio-only-value-must-not-leak-into-http")
    ctx = _fake_ctx(request=SimpleNamespace(headers={}))  # no X-API-Key header at all
    assert _resolve_key(ctx) is None


def test_resolve_key_reads_env_var_over_stdio(monkeypatch):
    monkeypatch.setenv("MCP_API_KEY", "the-stdio-key")
    ctx = _fake_ctx(request=None)
    assert _resolve_key(ctx) == "the-stdio-key"


def test_resolve_key_stdio_with_no_env_var_set(monkeypatch):
    monkeypatch.delenv("MCP_API_KEY", raising=False)
    ctx = _fake_ctx(request=None)
    assert _resolve_key(ctx) is None
