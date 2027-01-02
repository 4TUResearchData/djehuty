"""Unit tests for what clears the cached public collections and physical samples

The counterpart of ``test_published_datasets_cache.py``: saving a draft must
leave the public lists alone, and changing a published record must clear them.
"""

import tempfile
import uuid

import pytest
from rdflib import RDFS, Graph

from djehuty.utils import rdf
from djehuty.web.config import config
from djehuty.web.database import SparqlInterface


@pytest.fixture
def db():
    config.endpoint = "memory://test"
    config.update_endpoint = None
    config.state_graph = "https://data.4tu.nl/portal/test"
    interface = SparqlInterface()
    interface.setup_sparql_endpoint()
    interface.cache.storage = tempfile.mkdtemp()
    graph = Graph()
    for container in ("CollectionContainer", "PhysicalSampleContainer"):
        graph.add((rdf.DJHT[container], RDFS.subClassOf, rdf.DJHT["Container"]))
    interface.add_triples_from_graph(graph)
    return interface


@pytest.fixture
def owner(db):
    return db.insert_account(email="o@4tu.nl", first_name="O", last_name="W")


@pytest.fixture
def queries(db, monkeypatch):
    """The read queries that reached the store instead of the cache."""
    sent = []
    original = db.sparql.query

    def query(text, *args, **kwargs):
        sent.append(text)
        return original(text, *args, **kwargs)

    monkeypatch.setattr(db.sparql, "query", query)
    return sent


def _collection_draft(db, owner, title="Draft"):
    return db.insert_collection(title=title, account_uuid=owner)


def _sample_draft(db, owner, title="Draft"):
    return db.insert_physical_sample(title=title, account_uuid=owner)


def _publish_collection(db, owner, title="Published"):
    container_uuid, collection_uuid = _collection_draft(db, owner, title)
    assert db.publish_collection(container_uuid, owner, 1)
    return container_uuid, collection_uuid


def _submit_sample(db, owner, title):
    container_uuid, sample_uuid = _sample_draft(db, owner, title)
    assert db.insert_review(f"physical-sample:{sample_uuid}")
    return container_uuid, sample_uuid


def _publish_sample(db, owner, title="Published"):
    container_uuid, sample_uuid = _submit_sample(db, owner, title)
    assert db.publish_physical_sample(container_uuid, owner)
    return container_uuid, sample_uuid


def _public_collections(db, **parameters):
    return db.collections(is_published=True, is_latest=True, **parameters)


def _public_samples(db, **parameters):
    return db.physical_samples(is_published=True, is_latest=True, **parameters)


def _titles(records):
    return sorted(record["title"] for record in records)


def _save_collection_draft(db, owner):
    _, collection_uuid = _collection_draft(db, owner)
    assert db.update_collection(collection_uuid, owner, title="Saved draft")


def _delete_collection_draft(db, owner):
    container_uuid, _ = _collection_draft(db, owner)
    assert db.delete_collection_draft(container_uuid, owner)


def _save_sample_draft(db, owner):
    container_uuid, sample_uuid = _sample_draft(db, owner)
    assert db.update_physical_sample("Saved draft", sample_uuid, owner, container_uuid)


def _delete_sample_draft(db, owner):
    _, sample_uuid = _sample_draft(db, owner)
    assert db.delete_physical_sample(owner, sample_uuid)


def _decline_sample(db, owner):
    container_uuid, _ = _submit_sample(db, owner, "Declined")
    assert db.decline_physical_sample(container_uuid, owner)


def _update_published_sample(db, owner):
    container_uuid, _ = _publish_sample(db, owner)
    _public_samples(db)
    assert db.create_draft_from_published_physical_sample(container_uuid, owner)


@pytest.mark.parametrize(
    "change_draft", [_collection_draft, _save_collection_draft, _delete_collection_draft]
)
def test_draft_changes_keep_the_public_collections_cached(db, owner, queries, change_draft):
    _publish_collection(db, owner)
    _public_collections(db)
    change_draft(db, owner)

    queries.clear()
    assert _titles(_public_collections(db)) == ["Published"]
    assert queries == []


@pytest.mark.parametrize(
    "change_draft",
    [_sample_draft, _save_sample_draft, _delete_sample_draft, _decline_sample],
)
def test_draft_changes_keep_the_public_samples_cached(db, owner, queries, change_draft):
    _publish_sample(db, owner)
    _public_samples(db)
    change_draft(db, owner)

    queries.clear()
    assert _titles(_public_samples(db)) == ["Published"]
    assert queries == []


def test_drafting_an_update_keeps_the_public_samples_cached(db, owner, queries):
    _update_published_sample(db, owner)

    queries.clear()
    assert _titles(_public_samples(db)) == ["Published"]
    assert queries == []


def test_saved_collection_draft_is_visible_to_its_owner(db, owner):
    container_uuid, collection_uuid = _collection_draft(db, owner)
    lookups = ({"account_uuid": owner}, {})
    for lookup in lookups:
        records = db.collections(container_uuid=container_uuid, is_published=False, **lookup)
        assert _titles(records) == ["Draft"]

    assert db.update_collection(collection_uuid, owner, title="Saved draft")
    for lookup in lookups:
        records = db.collections(container_uuid=container_uuid, is_published=False, **lookup)
        assert _titles(records) == ["Saved draft"]


def test_saved_sample_draft_is_visible_to_its_owner(db, owner):
    container_uuid, sample_uuid = _sample_draft(db, owner)
    draft = {"container_uuid": container_uuid, "is_published": False, "is_latest": False}
    lookups = ({"account_uuid": owner}, {})
    for lookup in lookups:
        assert _titles(db.physical_samples(**draft, **lookup)) == ["Draft"]

    assert db.update_physical_sample("Saved draft", sample_uuid, owner, container_uuid)
    for lookup in lookups:
        assert _titles(db.physical_samples(**draft, **lookup)) == ["Saved draft"]


def test_changing_a_collection_doi_shows_up_at_once(db, owner):
    _, collection_uuid = _publish_collection(db, owner)
    assert "doi" not in _public_collections(db)[0]

    assert db.update_doi_after_publishing(collection_uuid, "collection", "10.5072/new")
    assert _public_collections(db)[0]["doi"] == "10.5072/new"


def test_changing_a_sample_doi_shows_up_at_once(db, owner):
    _, sample_uuid = _publish_sample(db, owner)
    lookups = ({}, {"account_uuid": owner})
    for lookup in lookups:
        assert "doi" not in _public_samples(db, **lookup)[0]

    assert db.update_doi_after_publishing(sample_uuid, "physical-sample", "10.5072/new")
    for lookup in lookups:
        assert _public_samples(db, **lookup)[0]["doi"] == "10.5072/new"


def test_reserving_a_container_doi_shows_up_at_once(db, owner):
    """The container DOI is saved through a draft, but published versions show it too."""
    container_uuid, _ = _publish_collection(db, owner)
    record = _public_collections(db)[0]
    assert "container_doi" not in record
    assert "timeline_first_online" not in record

    draft_uuid = db.create_draft_from_published_collection(container_uuid)
    assert db.update_collection(
        draft_uuid, owner, container_doi="10.5072/container", is_first_online=True
    )

    record = _public_collections(db)[0]
    assert record["container_doi"] == "10.5072/container"
    assert "timeline_first_online" in record


def test_publishing_an_update_replaces_the_public_sample(db, owner):
    container_uuid, _ = _publish_sample(db, owner)
    assert _titles(_public_samples(db)) == ["Published"]

    draft_uuid = db.create_draft_from_published_physical_sample(container_uuid, owner)
    assert db.update_physical_sample("Updated", draft_uuid, owner, container_uuid)
    assert db.insert_review(f"physical-sample:{draft_uuid}")
    assert db.publish_physical_sample(container_uuid, owner)
    assert _titles(_public_samples(db)) == ["Updated"]


def _visit_before_each_update(db, monkeypatch, visit):
    """Read and cache a public list just before every update lands."""
    update = db.sparql.update

    def update_after_a_visit(*args, **kwargs):
        visit(db)
        return update(*args, **kwargs)

    monkeypatch.setattr(db.sparql, "update", update_after_a_visit)


def test_a_visitor_while_publishing_does_not_keep_the_old_collections(db, owner, monkeypatch):
    _publish_collection(db, owner, "First")
    container_uuid, _ = _collection_draft(db, owner, "Second")

    _visit_before_each_update(db, monkeypatch, _public_collections)
    assert db.publish_collection(container_uuid, owner, 1)
    assert _titles(_public_collections(db)) == ["First", "Second"]


def test_a_visitor_while_publishing_does_not_keep_the_old_samples(db, owner, monkeypatch):
    _publish_sample(db, owner, "First")
    container_uuid, _ = _submit_sample(db, owner, "Second")

    _visit_before_each_update(db, monkeypatch, _public_samples)
    assert db.publish_physical_sample(container_uuid, owner)
    assert _titles(_public_samples(db)) == ["First", "Second"]


@pytest.mark.parametrize(
    ("read", "family", "parameters"),
    [
        (_public_collections, "collections", {"private_link_id_string": "abc"}),
        (_public_samples, "physical-samples", {"private_link_id_string": "abc"}),
        (
            _public_samples,
            "physical-samples",
            {"collection_uri": f"collection:{uuid.uuid4()}"},
        ),
    ],
)
def test_collection_contents_and_private_links_follow_the_draft_changes(
    db, queries, read, family, parameters
):
    """These change without anything being published."""
    read(db, **parameters)
    db.cache.invalidate_by_prefix(family)

    queries.clear()
    read(db, **parameters)
    assert len(queries) == 1
