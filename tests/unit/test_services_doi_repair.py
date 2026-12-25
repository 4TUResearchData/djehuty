"""Unit tests for djehuty.services.doi_repair."""

import logging
from collections.abc import Sequence
from types import SimpleNamespace
from typing import Any, cast

import pytest

from djehuty.services import datacite, doi_repair
from djehuty.services.doi_repair import RepairIncompleteError
from djehuty.web.config import config
from djehuty.web.database import SparqlInterface

_Record = dict[str, Any]
_Call = tuple[object, ...]

# A dataset and a collection whose DOI registration is missing.
ITEMS: list[_Record] = [
    {"container_uuid": "c1", "uuid": "d1", "item_type": "dataset", "version": 2},
    {"container_uuid": "c2", "uuid": "k1", "item_type": "collection", "version": 1},
]
# What a repair that works does for each item: send it to DataCite, save the
# DOI, clear its cache.
REPAIR_D1: list[_Call] = [
    ("update_item_doi", "c1", "dataset", 2, False, None),
    ("update_doi_after_publishing", "d1", "dataset", "10.5074/c1.v2"),
    ("cache.invalidate_by_prefix", "datasets_d1"),
]
REPAIR_K1: list[_Call] = [
    ("update_item_doi", "c2", "collection", 1, False, None),
    ("update_doi_after_publishing", "k1", "collection", "10.5074/c2.v1"),
    ("cache.invalidate_by_prefix", "collections_k1"),
]
CLEAR_LISTS: list[_Call] = [
    ("cache.invalidate_by_prefix", "datasets"),
    ("cache.invalidate_by_prefix", "collections"),
]
STARTED = (doi_repair.__name__, logging.INFO, "Repairing 2 missing DOI registrations.")


class _FakeCache:
    def __init__(self, calls: list[_Call]) -> None:
        self.calls = calls

    def invalidate_by_prefix(self, prefix: str) -> None:
        self.calls.append(("cache.invalidate_by_prefix", prefix))


class _FakeDB:
    """Stores nothing; ``calls`` lists what was asked for, in order."""

    def __init__(self, items: Sequence[_Record] | None = ITEMS, doi_saved_ok: bool = True) -> None:
        self.calls: list[_Call] = []
        self.cache = _FakeCache(self.calls)
        self.items = items
        self.doi_saved_ok = doi_saved_ok

    def missing_dois(self) -> list[_Record] | None:
        return None if self.items is None else [dict(item) for item in self.items]

    def update_doi_after_publishing(self, item_uuid: str, item_type: str, doi: str) -> bool:
        self.calls.append(("update_doi_after_publishing", item_uuid, item_type, doi))
        return self.doi_saved_ok


def _as_database(db: _FakeDB) -> SparqlInterface:
    """The fake, typed as the database it stands in for."""
    return cast(SparqlInterface, db)


@pytest.fixture
def datacite_updates(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Replaces the DataCite update. Each call is added to the fake database's
    calls; DataCite refuses the containers in ``failing``."""
    updates = SimpleNamespace(failing=set())

    def _update(
        db: _FakeDB,
        item_id: str,
        version: int | None = None,
        item_type: str = "dataset",
        from_draft: bool = True,
        doi: str | None = None,
    ) -> bool:
        db.calls.append(("update_item_doi", item_id, item_type, version, from_draft, doi))
        return item_id not in updates.failing

    monkeypatch.setattr(datacite, "update_item_doi", _update)
    monkeypatch.setattr(config, "datacite_prefix", "10.5074")
    return updates


@pytest.mark.usefixtures("datacite_updates")
@pytest.mark.parametrize("items", [[], None], ids=["empty", "none"])
def test_nothing_to_repair(
    caplog: pytest.LogCaptureFixture, items: Sequence[_Record] | None
) -> None:
    """Nothing is sent, saved, cleared or logged."""
    db = _FakeDB(items=items)
    with caplog.at_level(logging.INFO, logger=doi_repair.__name__):
        doi_repair.repair_missing_dois(_as_database(db))
    assert db.calls == []
    assert caplog.record_tuples == []


@pytest.mark.usefixtures("datacite_updates")
def test_every_item_is_repaired(caplog: pytest.LogCaptureFixture) -> None:
    """The published metadata goes to DataCite, then the DOI is saved, built
    from the container UUID. The lists are cleared at the end."""
    db = _FakeDB()
    with caplog.at_level(logging.INFO, logger=doi_repair.__name__):
        doi_repair.repair_missing_dois(_as_database(db))
    assert db.calls == [*REPAIR_D1, *REPAIR_K1, *CLEAR_LISTS]
    assert caplog.record_tuples == [STARTED]


@pytest.mark.parametrize(
    "failing, calls, message",
    [
        ({"c1"}, [REPAIR_D1[0], *REPAIR_K1], "DataCite refused 1 of 2 items."),
        ({"c1", "c2"}, [REPAIR_D1[0], REPAIR_K1[0]], "DataCite refused 2 of 2 items."),
    ],
    ids=["one-refused", "all-refused"],
)
def test_an_item_datacite_refuses_is_skipped(
    datacite_updates: SimpleNamespace,
    caplog: pytest.LogCaptureFixture,
    failing: set[str],
    calls: list[_Call],
    message: str,
) -> None:
    """Its DOI is not saved, the other items are still repaired, and the
    lists are not cleared."""
    datacite_updates.failing = failing
    db = _FakeDB()
    with caplog.at_level(logging.INFO, logger=doi_repair.__name__):
        with pytest.raises(RepairIncompleteError) as failure:
            doi_repair.repair_missing_dois(_as_database(db))
    assert str(failure.value) == message
    assert db.calls == calls
    assert caplog.record_tuples == [
        STARTED,
        *[
            (doi_repair.__name__, logging.ERROR, f"Registering DOI for publication of {c} failed.")
            for c in sorted(failing)
        ],
    ]


@pytest.mark.usefixtures("datacite_updates")
def test_a_doi_that_cannot_be_saved_is_only_logged(caplog: pytest.LogCaptureFixture) -> None:
    """Each item's cache and the lists are still cleared."""
    db = _FakeDB(doi_saved_ok=False)
    with caplog.at_level(logging.INFO, logger=doi_repair.__name__):
        doi_repair.repair_missing_dois(_as_database(db))
    assert db.calls == [*REPAIR_D1, *REPAIR_K1, *CLEAR_LISTS]
    assert caplog.record_tuples == [
        STARTED,
        (
            doi_repair.__name__,
            logging.ERROR,
            "Updating the DOI '10.5074/c1.v2' in the database failed for d1.",
        ),
        (
            doi_repair.__name__,
            logging.ERROR,
            "Updating the DOI '10.5074/c2.v1' in the database failed for k1.",
        ),
    ]
