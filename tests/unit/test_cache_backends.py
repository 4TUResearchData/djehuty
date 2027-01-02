"""Backend-contract tests for the cache layer.

The same assertions run against every CacheBackend implementation so the file
and shared backends cannot drift. The Valkey backend (via fakeredis) is added to
the ``backend`` fixture's params where it lives; these tests are the single
definition of the behaviour both must honour.
"""

import json
import os
import time
from types import SimpleNamespace

import fakeredis
import pytest

from djehuty.web.cache import (
    PREFIX_MAX_AGE_SECONDS,
    PUBLISHED_COLLECTIONS,
    PUBLISHED_DATASETS,
    PUBLISHED_PHYSICAL_SAMPLES,
    FileCacheBackend,
)
from djehuty.web.cache_valkey import ValkeyCacheBackend


def _file_backend(tmp_path):
    backend = FileCacheBackend(str(tmp_path / "cache"))
    assert backend.cache_is_ready()
    return backend


def valkey_config(**overrides):
    """A minimal config object exposing the attributes ValkeyCacheBackend reads."""
    defaults = {
        "cache_backend_host": "localhost",
        "cache_backend_port": 6379,
        "cache_backend_db": 0,
        "cache_backend_password": None,
        "cache_backend_tls": False,
        "cache_ttl": None,
        "cache_coarse_invalidation": False,
        "cache_deployment": "test",
        "work_dir": "/tmp/djehuty-work",
    }
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def valkey_backend(server=None, **overrides):
    """A ValkeyCacheBackend wired to an in-memory fakeredis (no container)."""
    backend = ValkeyCacheBackend(valkey_config(**overrides))
    backend._redis = fakeredis.FakeRedis(server=server, decode_responses=True)
    return backend


@pytest.fixture(params=["file", "valkey"])
def backend(request, tmp_path):
    """Yield a ready-to-use cache backend for each supported implementation."""
    if request.param == "file":
        return _file_backend(tmp_path)
    if request.param == "valkey":
        return valkey_backend()
    raise ValueError(f"Unknown backend param: {request.param}")


def test_make_key_is_stable_and_cross_backend(backend):
    # md5 of "abc"; pinned so every backend produces identical keys.
    assert backend.make_key("abc") == "900150983cd24fb0d6963f7d28e17f72"
    assert backend.make_key("abc") == backend.make_key("abc")
    assert backend.make_key("abc") != backend.make_key("abd")
    assert backend.make_key(None) is None


def test_miss_returns_none(backend):
    assert backend.cached_value("datasets", "missing") is None
    assert backend.cached_value("datasets", "missing", is_raw=True) is None


@pytest.mark.parametrize(
    "value",
    [
        {"a": 1, "b": [1, 2, 3]},
        [{"uuid": "x"}, {"uuid": "y"}],
        True,
        False,
        "a plain string",
        42,
    ],
)
def test_json_round_trip(backend, value):
    key = backend.make_key("some-query")
    assert backend.cache_value("datasets", key, value) == value
    assert backend.cached_value("datasets", key) == value


def test_is_raw_round_trip(backend):
    key = backend.make_key("raw-query")
    backend.cache_value("iiif_manifest", key, "raw-bytes-as-string", is_raw=True)
    assert backend.cached_value("iiif_manifest", key, is_raw=True) == "raw-bytes-as-string"


def test_git_languages_double_encoded_shape(backend):
    # services/git.py stores an already-json.dumps'd string with is_raw=False, so
    # the backend json.dumps it again; reading it back json.loads once, yielding
    # the original JSON string (not the decoded object). Pin that exact shape.
    summary = json.dumps({"Python": 10, "C": 3})
    key = backend.make_key("git-languages")
    backend.cache_value("git_languages", key, summary)
    assert backend.cached_value("git_languages", key) == summary


def test_invalidate_by_prefix_isolates_other_bases(backend):
    d_key = backend.make_key("d")
    c_key = backend.make_key("c")
    backend.cache_value("datasets", d_key, {"v": 1})
    backend.cache_value("collections", c_key, {"v": 2})

    backend.invalidate_by_prefix("datasets")

    assert backend.cached_value("datasets", d_key) is None
    assert backend.cached_value("collections", c_key) == {"v": 2}


def test_invalidate_base_also_clears_children(backend):
    # Reproduces the file glob: invalidate_by_prefix("datasets") also clears
    # datasets_{uuid}_* (the depth-2 family).
    base_key = backend.make_key("base")
    child_key = backend.make_key("child")
    backend.cache_value("datasets", base_key, {"v": "base"})
    backend.cache_value("datasets_ACCOUNT", child_key, {"v": "child"})

    backend.invalidate_by_prefix("datasets")

    assert backend.cached_value("datasets", base_key) is None
    assert backend.cached_value("datasets_ACCOUNT", child_key) is None


def test_invalidate_child_leaves_base_and_siblings(backend):
    base_key = backend.make_key("base")
    child_key = backend.make_key("child")
    sibling_key = backend.make_key("sibling")
    backend.cache_value("datasets", base_key, {"v": "base"})
    backend.cache_value("datasets_ACCOUNT", child_key, {"v": "child"})
    backend.cache_value("datasets_OTHER", sibling_key, {"v": "sibling"})

    backend.invalidate_by_prefix("datasets_ACCOUNT")

    assert backend.cached_value("datasets_ACCOUNT", child_key) is None
    assert backend.cached_value("datasets", base_key) == {"v": "base"}
    assert backend.cached_value("datasets_OTHER", sibling_key) == {"v": "sibling"}


def test_invalidate_all_clears_everything(backend):
    d_key = backend.make_key("d")
    c_key = backend.make_key("c")
    backend.cache_value("datasets", d_key, {"v": 1})
    backend.cache_value("collections", c_key, {"v": 2})

    backend.invalidate_all()

    assert backend.cached_value("datasets", d_key) is None
    assert backend.cached_value("collections", c_key) is None


@pytest.mark.parametrize(
    ("drafts", "published"),
    [
        ("datasets", PUBLISHED_DATASETS),
        ("collections", PUBLISHED_COLLECTIONS),
        ("physical-samples", PUBLISHED_PHYSICAL_SAMPLES),
    ],
)
def test_draft_changes_leave_published_records_cached(backend, drafts, published):
    key = backend.make_key("public-list")
    backend.cache_value(published, key, {"v": "public"})
    backend.invalidate_by_prefix(drafts)
    assert backend.cached_value(published, key) == {"v": "public"}

    backend.invalidate_by_prefix(published)
    assert backend.cached_value(published, key) is None


def test_file_backend_expires_published_datasets(tmp_path):
    backend = _file_backend(tmp_path)
    key = backend.make_key("q")
    expired = time.time() - PREFIX_MAX_AGE_SECONDS[PUBLISHED_DATASETS] - 1
    for prefix in (PUBLISHED_DATASETS, "datasets"):
        backend.cache_value(prefix, key, {"v": "old"})
        os.utime(os.path.join(backend.storage, f"{prefix}_{key}"), (expired, expired))

    assert backend.cached_value(PUBLISHED_DATASETS, key) is None
    assert backend.cached_value("datasets", key) == {"v": "old"}

    backend.cache_value(PUBLISHED_DATASETS, key, {"v": "new"})
    assert backend.cached_value(PUBLISHED_DATASETS, key) == {"v": "new"}


def _expired_file(backend, prefix, name):
    """Cache a value under PREFIX and make its file older than the maximum age."""
    key = backend.make_key(name)
    backend.cache_value(prefix, key, {"v": name})
    path = os.path.join(backend.storage, f"{prefix}_{key}")
    expired = time.time() - PREFIX_MAX_AGE_SECONDS[PUBLISHED_DATASETS] - 1
    os.utime(path, (expired, expired))
    return path


def test_file_backend_removes_expired_files_of_other_queries(tmp_path):
    """A query that is never asked again must not leave its file behind."""
    old = _file_backend(tmp_path)
    expired = [_expired_file(old, PUBLISHED_DATASETS, f"search {n}") for n in range(3)]
    draft = _expired_file(old, "datasets", "draft")
    collection = _expired_file(old, PUBLISHED_COLLECTIONS, "collection")

    backend = _file_backend(tmp_path)
    key = backend.make_key("new search")
    backend.cache_value(PUBLISHED_DATASETS, key, {"v": "new"})

    assert not any(os.path.exists(path) for path in expired)
    assert os.path.exists(draft)
    assert os.path.exists(collection)
    assert backend.cached_value(PUBLISHED_DATASETS, key) == {"v": "new"}


def test_file_backend_removes_expired_files_once_per_maximum_age(tmp_path, monkeypatch):
    """Going through all files on every write would slow down each visitor."""
    now = time.monotonic()
    monkeypatch.setattr("djehuty.web.cache.time.monotonic", lambda: now)
    backend = _file_backend(tmp_path)
    backend.cache_value(PUBLISHED_DATASETS, backend.make_key("first"), {"v": 1})
    expired = _expired_file(backend, PUBLISHED_DATASETS, "search")

    backend.cache_value(PUBLISHED_DATASETS, backend.make_key("second"), {"v": 2})
    assert os.path.exists(expired)

    now += PREFIX_MAX_AGE_SECONDS[PUBLISHED_DATASETS]
    backend.cache_value(PUBLISHED_DATASETS, backend.make_key("third"), {"v": 3})
    assert not os.path.exists(expired)
